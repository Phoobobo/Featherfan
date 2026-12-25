import { randomBytes } from 'node:crypto'
import { UserError } from '../core/errors.js'
import type { Store } from '../store.js'
import { ChuanmenRefusal, chuanmenCli, type Chuanmen, type Destination, type TargetStatus } from './chuanmen.js'

export type OrderActor = 'operator' | 'dot'
export type OrderState = 'draft' | 'planned' | 'dispatching' | 'dispatched' | 'dispatch_unknown' | 'review' | 'completed'

export interface OrderAssignment extends Destination {
  id: string
  orderId: string
  owner: OrderActor
  target: string
  revision: number
  phase: 'plan' | 'execute'
  at: string
}

export interface OrderResult extends Omit<OrderAssignment, 'id'> {
  assignmentId: string
  text: string
}

interface Observation extends Pick<TargetStatus, 'state' | 'ready'> {
  at: string
  detail?: string
}

type Event = 'created' | 'plan' | 'note' | 'handoff' | 'proposal_requested' | 'approved' | 'dispatched' | 'dispatch_unknown' | 'dispatch_refused' | 'proposal_received' | 'result_received' | 'accepted'

interface HistoryEntry {
  event: Event
  at: string
  actor: OrderActor
  revision: number
  detail?: string
  data?: { plan?: string; assignment?: OrderAssignment; result?: OrderResult; from?: string; target?: string }
}

export interface Order {
  id: string
  owner: OrderActor
  target: string
  brief: string
  revision: number
  state: OrderState
  plan?: string
  assignment?: OrderAssignment
  result?: OrderResult
  observation?: Observation
  history: HistoryEntry[]
}

export type OrderWatchEventKind = 'proposal_received' | 'result_received' | 'order_blocked' | 'order_stalled'

export interface OrderWatchEvent {
  kind: OrderWatchEventKind
  owner: OrderActor
  orderId: string
  target: string
  revision: number
  state: OrderState
  assignmentId: string
  phase: OrderAssignment['phase']
  at: string
  detail?: string
  plan?: string
  result?: OrderResult
  observation?: Observation
}

export interface OrderOptions {
  targets?: readonly string[]
  bridgeTargets?: readonly string[]
  bin?: string
  transport?: Chuanmen
  allowLive?: boolean
}

const idPattern = /^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$/
const aliasPattern = /^[A-Za-z0-9][A-Za-z0-9._-]{0,39}$/
const pending = new Set<OrderState>(['dispatching', 'dispatched', 'dispatch_unknown'])
const editable = new Set<OrderState>(['draft', 'planned', 'review'])
const maxPlan = 4_000
const maxResult = 16_000

export class Orders {
  private readonly transport: Chuanmen
  private readonly targets: ReadonlySet<string>
  private readonly bridgeTargets: ReadonlySet<string>
  private readonly allowLive: boolean

  constructor(private readonly store: Store, private readonly now: () => Date, options: OrderOptions = {}) {
    this.targets = new Set(options.targets)
    this.bridgeTargets = new Set(options.bridgeTargets)
    this.transport = options.transport ?? chuanmenCli(options.bin ?? 'chuanmen')
    this.allowLive = options.allowLive === true
  }

  create(actor: OrderActor, body: Record<string, unknown>): Order {
    const id = validId(body.id)
    const brief = requiredText(body.brief, 'brief', 2_000)
    return this.store.atomic(() => {
      const target = this.allowedTarget(actor, body.target)
      const key = orderKey(actor, id)
      const existing = this.store.get<Order>('order', key)
      if (existing) {
        this.checkCurrentGrant(existing)
        if (existing.history[0]?.data?.target === target && existing.brief === brief) return existing
        throw new UserError('order-exists', 'Order id already belongs to a different brief or original target')
      }
      const order: Order = { id, owner: actor, target, brief, revision: 0, state: 'draft', history: [] }
      return this.record(order, 'created', undefined, { target })
    })
  }

  get(actor: OrderActor, id: string): Order {
    const order = this.store.get<Order>('order', orderKey(actor, validId(id)))
    if (!order) throw new UserError('order-not-found', 'Order not found')
    this.checkCurrentGrant(order)
    return order
  }

  list(actor: OrderActor, options: { pendingOnly?: boolean } = {}): Order[] {
    return this.store.list<Order>('order').filter((order) => {
      if (order.owner !== actor) return false
      if (!this.hasCurrentGrant(order)) return false
      if (options.pendingOnly && !pending.has(order.state)) return false
      return true
    })
  }

  async watchPending(options: { stalledAfterMs?: number } = {}): Promise<OrderWatchEvent[]> {
    const stalledAfterMs = options.stalledAfterMs ?? 5 * 60 * 1000
    const candidates = this.store.list<Order>('order').filter(
      (order) => pending.has(order.state) && order.assignment && this.hasCurrentGrant(order),
    )
    const events: OrderWatchEvent[] = []
    for (const candidate of candidates) {
      const assignment = candidate.assignment
      if (!assignment) continue
      let updated: Order
      try {
        updated = await this.collect(candidate.owner, candidate.id)
      } catch {
        continue
      }
      const event = this.classifyWatchEvent(updated, assignment, stalledAfterMs)
      if (!event) continue
      const dedupeKey = `${event.owner}:${event.orderId}:${event.assignmentId}:${event.kind}`
      if (this.markWatchEventNotified(dedupeKey, event.at)) {
        events.push(event)
      }
    }
    return events
  }

  plan(actor: OrderActor, id: string, body: Record<string, unknown>): Order {
    const plan = requiredText(body.plan, 'plan', maxPlan)
    return this.store.atomic(() => {
      const order = this.get(actor, id)
      checkRevision(order, body.revision)
      checkEditable(order)
      this.setPlan(order, plan)
      return this.record(order, 'plan', undefined, { plan })
    })
  }

  note(actor: OrderActor, id: string, body: Record<string, unknown>): Order {
    const note = requiredText(body.note, 'note', 2_000)
    return this.store.atomic(() => this.record(this.get(actor, id), 'note', note))
  }

  handoff(actor: OrderActor, id: string, body: Record<string, unknown>): Order {
    const reason = requiredText(body.reason, 'reason', 2_000)
    return this.store.atomic(() => {
      const order = this.get(actor, id)
      const target = this.allowedTarget(actor, body.target)
      checkRevision(order, body.revision)
      checkEditable(order)
      if (target === order.target) throw new UserError('same-target', 'Choose a different target for handoff')
      const from = order.target
      order.target = target
      order.revision += 1
      order.state = 'draft'
      delete order.plan
      this.clearAssignment(order)
      return this.record(order, 'handoff', reason, { from, target })
    })
  }

  async dispatch(actor: OrderActor, id: string, body: Record<string, unknown>, phase: OrderAssignment['phase']): Promise<Order> {
    const first = this.get(actor, id)
    checkRevision(first, body.revision)
    if (first.assignment?.phase === phase && (pending.has(first.state) || phase === 'execute')) return first
    this.checkDispatch(first, phase)

    const target = this.allowedTarget(actor, first.target)
    const reviewedDestination = phase === 'execute' ? proposalDestination(first) : undefined
    const observed = await this.dispatchStatus(target, reviewedDestination)
    if (!observed.ready || !settled(observed)) {
      throw new UserError('target-not-ready', `Target is ${observed.state} and is unavailable for dispatch`)
    }

    const claim = this.store.atomic(() => {
      const order = this.get(actor, id)
      checkRevision(order, body.revision)
      if (order.assignment?.phase === phase && (pending.has(order.state) || phase === 'execute')) return { order }
      this.checkDispatch(order, phase)
      if (this.store.list<Order>('order').some((row) =>
        pending.has(row.state) && row.assignment && (row.target === target || sameDestination(row.assignment, observed)))) {
        throw new UserError('target-in-use', 'The target already has a pending Zhangluo assignment')
      }

      const previous = { state: order.state, assignment: order.assignment, result: order.result, observation: order.observation }
      this.clearAssignment(order)
      const { backend, pane_id } = reviewedDestination ?? observed
      const assignment: OrderAssignment = {
        id: randomBytes(16).toString('hex'),
        orderId: order.id,
        owner: actor,
        target,
        revision: order.revision,
        phase,
        backend,
        pane_id,
        at: this.timestamp(),
      }
      const prompt = promptFor(order, assignment)
      order.assignment = assignment
      order.state = 'dispatching'
      order.observation = this.observation(observed)
      this.record(order, phase === 'plan' ? 'proposal_requested' : 'approved', undefined, { assignment })
      return { order, assignment, prompt, previous }
    })

    if (!claim.assignment) return claim.order
    const assignment = claim.assignment
    let destination: Destination | undefined
    let refused: ChuanmenRefusal | undefined
    try {
      destination = await this.transport.send(target, claim.prompt, assignment)
    } catch (error) {
      if (error instanceof ChuanmenRefusal) refused = error
    }

    let refusalRecorded = false
    const order = this.store.atomic(() => {
      const order = this.get(actor, id)
      if (order.state !== 'dispatching' || order.assignment?.id !== assignment.id) return order
      if (refused) {
        Object.assign(order, claim.previous)
        refusalRecorded = true
        return this.record(order, 'dispatch_refused', refused.message, { assignment })
      }
      if (!destination) {
        return this.markUnknown(order, 'Chuanmen did not confirm delivery. Poll for the matching receipt before further work.')
      }
      if (!sameDestination(assignment, destination)) {
        return this.markUnknown(order, 'Chuanmen reported a different pane when submitting. Verify target routing locally.')
      }
      order.state = 'dispatched'
      return this.record(order, 'dispatched', undefined, { assignment })
    })
    if (refusalRecorded) throw refused
    return order
  }

  async collect(actor: OrderActor, id: string): Promise<Order> {
    const order = this.get(actor, id)
    const assignment = order.assignment
    if (!assignment || !pending.has(order.state)) return order
    const target = this.allowedTarget(actor, assignment.target)
    const status = await this.transport.status(target, assignment)
    this.checkDestination(assignment, status)
    const observation = this.observation(status)
    let text: string | undefined
    if (settled(status)) {
      const read = await this.transport.read(target, assignment)
      this.checkDestination(assignment, read)
      text = receiveBlock(read.text, assignment.id, assignment.phase === 'plan' ? maxPlan : maxResult)
      if (!text) observation.detail = order.state === 'dispatching'
        ? 'Waiting for submission confirmation or a complete worker receipt'
        : 'Waiting for a complete worker receipt'
    }

    return this.store.atomic(() => {
      const current = this.get(actor, id)
      if (current.assignment?.id !== assignment.id || !pending.has(current.state)) {
        return current
      }
      current.observation = observation
      if (!text) return this.save(current)
      const { id: assignmentId, ...identity } = assignment
      const result: OrderResult = { ...identity, assignmentId, text, at: this.timestamp() }
      if (assignment.phase === 'plan') {
        this.setPlan(current, text)
        current.observation = observation
        return this.record(current, 'proposal_received', undefined, { plan: text, assignment, result })
      }
      current.result = result
      current.state = 'review'
      return this.record(current, 'result_received', undefined, { assignment, result })
    })
  }

  accept(actor: OrderActor, id: string, body: Record<string, unknown>): Order {
    return this.store.atomic(() => {
      const order = this.get(actor, id)
      checkRevision(order, body.revision)
      if (order.state === 'completed') return order
      if (order.state !== 'review' || !order.result) {
        throw new UserError('no-review-result', 'Collect an execution result before accepting the order')
      }
      order.state = 'completed'
      return this.record(order, 'accepted')
    })
  }

  private checkDispatch(order: Order, phase: OrderAssignment['phase']): void {
    if (!this.allowLive) throw new UserError('live-required', 'Start Zhangluo with --live to dispatch orders')
    if (this.store.paused()) throw new UserError('paused', 'Zhangluo dispatch is paused')
    if (phase === 'plan') checkEditable(order)
    else if (order.state !== 'planned' || !order.plan) {
      throw new UserError('plan-required', 'Provide or collect a plan before approving execution')
    }
  }

  private async dispatchStatus(target: string, reviewedDestination?: Destination): Promise<TargetStatus> {
    let observed: TargetStatus
    try {
      observed = await this.transport.status(target, reviewedDestination)
    } catch (error) {
      if (reviewedDestination && error instanceof ChuanmenRefusal && error.code === 'target_changed') {
        throw proposalTargetChanged()
      }
      throw error
    }
    if (reviewedDestination && !sameDestination(reviewedDestination, observed)) throw proposalTargetChanged()
    return observed
  }

  private checkDestination(assignment: OrderAssignment, actual: Destination): void {
    if (!sameDestination(assignment, actual)) {
      throw new UserError('target-changed', 'The configured target no longer resolves to the assigned pane')
    }
  }

  private setPlan(order: Order, plan: string): void {
    order.plan = plan
    order.revision += 1
    order.state = 'planned'
    this.clearAssignment(order)
  }

  private clearAssignment(order: Order): void {
    delete order.assignment
    delete order.result
    delete order.observation
  }

  private markUnknown(order: Order, detail: string): Order {
    order.state = 'dispatch_unknown'
    order.observation = { state: 'unknown', ready: false, at: this.timestamp(), detail }
    return this.record(order, 'dispatch_unknown', detail)
  }

  private observation(status: TargetStatus): Observation {
    return { state: status.state, ready: status.ready, at: this.timestamp() }
  }

  private record(order: Order, event: Event, detail?: string, data?: HistoryEntry['data']): Order {
    order.history.push({ event, at: this.timestamp(), actor: order.owner, revision: order.revision, detail, data })
    return this.save(order)
  }

  private save(order: Order): Order {
    this.store.put('order', orderKey(order.owner, order.id), order)
    return order
  }

  private checkCurrentGrant(order: Order): void {
    if (order.owner === 'dot') this.allowedTarget(order.owner, order.target)
  }

  private hasCurrentGrant(order: Order): boolean {
    if (order.owner === 'dot') {
      return aliasPattern.test(order.target) && this.targets.has(order.target) && this.bridgeTargets.has(order.target)
    }
    return aliasPattern.test(order.target) && this.targets.has(order.target)
  }

  private classifyWatchEvent(
    updated: Order,
    assignment: OrderAssignment,
    stalledAfterMs: number,
  ): OrderWatchEvent | undefined {
    const at = this.timestamp()
    if (assignment.phase === 'plan' && updated.state === 'planned' && updated.plan) {
      const matched = updated.history.some(
        (entry) =>
          entry.event === 'proposal_received'
          && entry.revision === updated.revision
          && entry.data?.assignment?.id === assignment.id,
      )
      if (matched) {
        return {
          kind: 'proposal_received',
          owner: updated.owner,
          orderId: updated.id,
          target: updated.target,
          revision: updated.revision,
          state: updated.state,
          assignmentId: assignment.id,
          phase: assignment.phase,
          at,
          plan: updated.plan,
          observation: updated.observation,
        }
      }
    }
    if (
      assignment.phase === 'execute'
      && updated.state === 'review'
      && updated.result?.assignmentId === assignment.id
    ) {
      return {
        kind: 'result_received',
        owner: updated.owner,
        orderId: updated.id,
        target: updated.target,
        revision: updated.revision,
        state: updated.state,
        assignmentId: assignment.id,
        phase: assignment.phase,
        at,
        result: updated.result,
        observation: updated.observation,
      }
    }
    if (!pending.has(updated.state) || updated.assignment?.id !== assignment.id) {
      return undefined
    }
    if (updated.observation?.state === 'blocked') {
      return {
        kind: 'order_blocked',
        owner: updated.owner,
        orderId: updated.id,
        target: updated.target,
        revision: updated.revision,
        state: updated.state,
        assignmentId: assignment.id,
        phase: assignment.phase,
        at,
        detail: updated.observation.detail ?? 'Worker pane reported blocked (check approval dialog or input state)',
        observation: updated.observation,
      }
    }
    const dispatchedAt = Date.parse(assignment.at)
    if (stalledAfterMs > 0 && Number.isFinite(dispatchedAt) && this.now().getTime() - dispatchedAt >= stalledAfterMs) {
      return {
        kind: 'order_stalled',
        owner: updated.owner,
        orderId: updated.id,
        target: updated.target,
        revision: updated.revision,
        state: updated.state,
        assignmentId: assignment.id,
        phase: assignment.phase,
        at,
        detail: updated.observation?.detail ?? `No matching worker receipt after ${Math.round(stalledAfterMs / 1000)}s`,
        observation: updated.observation,
      }
    }
    return undefined
  }

  private markWatchEventNotified(key: string, at: string): boolean {
    return this.store.atomic(() => {
      const seen = { ...(this.store.meta<Record<string, string>>('order-watch-notified') ?? {}) }
      if (key in seen) return false
      seen[key] = at
      const entries = Object.entries(seen)
      const trimmed = entries.length > 500 ? Object.fromEntries(entries.slice(-500)) : seen
      this.store.setMeta('order-watch-notified', trimmed)
      return true
    })
  }

  private allowedTarget(actor: OrderActor, value: unknown): string {
    if (
      typeof value !== 'string' || !aliasPattern.test(value) || !this.targets.has(value)
      || (actor === 'dot' && !this.bridgeTargets.has(value))
    ) {
      throw new UserError('target-not-allowed', 'Choose a configured Zhangluo target alias')
    }
    return value
  }

  private timestamp(): string {
    return this.now().toISOString()
  }
}

function validId(value: unknown): string {
  if (typeof value !== 'string' || !idPattern.test(value)) {
    throw new UserError('bad-order-id', 'Order id must be 1–64 letters, digits, dots, underscores or hyphens, starting with a letter or digit')
  }
  return value
}

function requiredText(value: unknown, field: string, limit: number): string {
  if (typeof value !== 'string' || value.length > limit) {
    throw new UserError('bad-order-text', `${field} must be nonempty plain text of at most ${limit} characters`)
  }
  const normalized = value.replace(/\r\n?/g, '\n').replaceAll('\t', ' ').trim()
  if (!normalized || hasControlCharacters(normalized)) {
    throw new UserError('bad-order-text', `${field} must be nonempty plain text`)
  }
  return normalized
}

function hasControlCharacters(value: string): boolean {
  return /[\p{Cc}\p{Cs}\p{Zl}\p{Zp}]/u.test(value.replaceAll('\n', ''))
}

function orderKey(actor: OrderActor, id: string): string {
  return `${actor}:${id}`
}

function checkRevision(order: Order, revision: unknown): void {
  if (revision !== order.revision) throw new UserError('stale-revision', `Use current order revision ${order.revision}`)
}

function checkEditable(order: Order): void {
  if (!editable.has(order.state)) {
    throw new UserError('order-state', `The order cannot be changed in state ${order.state}`)
  }
}

function settled(status: TargetStatus): boolean {
  return status.state === 'idle' || status.state === 'done'
}

function sameDestination(a: Destination, b: Destination): boolean {
  return a.backend === b.backend && a.pane_id === b.pane_id
}

function proposalDestination(order: Order): Destination | undefined {
  const proposal = order.history.find((entry) => entry.revision === order.revision && entry.event === 'proposal_received')
  if (!proposal) return undefined
  const assignment = proposal.data?.assignment ?? proposal.data?.result
  if (
    !assignment?.backend || !assignment.pane_id || assignment.phase !== 'plan'
    || assignment.orderId !== order.id || assignment.owner !== order.owner
    || assignment.target !== order.target || assignment.revision !== order.revision - 1
  ) {
    throw new UserError('proposal-destination-missing', 'Save or collect a new plan before approving this revision')
  }
  return { backend: assignment.backend, pane_id: assignment.pane_id }
}

function proposalTargetChanged(): UserError {
  return new UserError('target-changed', 'The target no longer resolves to the pane that proposed this revision. Review a new plan or hand off the order.')
}

function promptFor(order: Order, assignment: OrderAssignment): string {
  const planOnly = assignment.phase === 'plan'
  const notes = order.history.filter(({ event }) => event === 'note' || event === 'handoff').slice(-5)
    .map(({ event, detail }) => `${event}: ${detail}`).join(' / ')
  const discussion = Array.from(notes).slice(-1_000).join('')
  return [
    `Featherfan order ${order.id}, revision ${assignment.revision}.`,
    planOnly
      ? 'Propose a plan for the brief and current discussion. Inspect as needed. Do not make changes or start execution.'
      : 'Execute only the approved plan below. Report what actually happened, evidence from the work, and any remaining issues.',
    `Brief: ${order.brief}`,
    order.plan ? `${planOnly ? 'Current' : 'Approved'} plan: ${order.plan}` : '',
    planOnly && discussion ? `Recent discussion: ${discussion}` : '',
    'Finish your reply with a plain text receipt. On its own line write FEATHERFAN-RESULT, one space, and the receipt id below.',
    'Write the substantive ' + (planOnly ? 'proposed plan' : 'result summary') + ' on the next lines, using up to 30 lines.',
    'On its own line write FEATHERFAN-END, one space, and the same id. Keep both marker lines outside code fences.',
    `Receipt id: ${assignment.id}`,
  ].filter(Boolean).join(' | ').replaceAll('\n', ' ')
}

function receiveBlock(screen: string, id: string, limit: number): string | undefined {
  const start = `FEATHERFAN-RESULT ${id}`
  const end = `FEATHERFAN-END ${id}`
  const lines = screen.split(/\r?\n/)
  let first = -1
  let text: string | undefined
  for (const [index, line] of lines.entries()) {
    const marker = line.trim().replace(/^[•●]\s+/, '')
    if (marker === start) first = index
    if (marker === end && first >= 0) {
      const candidate = lines.slice(first + 1, index).join('\n').trim()
      if (candidate && candidate.length <= limit && !hasControlCharacters(candidate)) text = candidate
      first = -1
    }
  }
  return text
}
