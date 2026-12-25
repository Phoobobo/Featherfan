import fs from 'node:fs'
import path from 'node:path'
import { describe, expect, it } from 'vitest'
import { startHttp } from '../src/http.js'
import type { Destination } from '../src/orders/chuanmen.js'
import type { Order } from '../src/orders/service.js'
import { Runtime } from '../src/runtime.js'
import { doneEvent } from './bac-event.js'
import { baseRequest, openRuntime, tempDir } from './helpers.js'

const operatorToken = 'fixture-operator'
const bridgeToken = 'fixture-bridge'
const operator = { authorization: `Bearer ${operatorToken}` }
const dot = { authorization: `Bearer ${bridgeToken}`, 'x-superbot-actor': 'dot' }

async function request(url: string, endpoint: string, body?: Record<string, unknown>, identity: Record<string, string> = dot) {
  const response = await fetch(`${url}${endpoint}`, {
    method: body ? 'POST' : 'GET',
    headers: { ...identity, 'content-type': 'application/json' },
    body: body ? JSON.stringify(body) : undefined,
  })
  return {
    status: response.status,
    data: await response.json() as { order?: Order; error?: { code: string } },
  }
}

function fixtureTransport(dir: string) {
  const bin = path.join(dir, 'chuanmen')
  const sentFile = path.join(dir, 'sent.json')
  const captureFile = path.join(dir, 'capture.txt')
  const stateFile = path.join(dir, 'process-state')
  const destinationsFile = path.join(dir, 'destinations.json')
  const refusalFile = path.join(dir, 'send-refusal')
  const destinations: Record<string, Destination> = {
    alpha: { backend: 'rex', pane_id: 'pane-alpha' },
    beta: { backend: 'herdr', pane_id: 'w1:p1' },
  }
  fs.writeFileSync(destinationsFile, JSON.stringify(destinations))
  fs.writeFileSync(refusalFile, '')
  fs.writeFileSync(bin, `#!${process.execPath}
const fs = require('node:fs')
const [command, target, ...args] = process.argv.slice(2)
const { backend, pane_id } = JSON.parse(fs.readFileSync(${JSON.stringify(destinationsFile)}, 'utf8'))[target]
const response = { ok: true, target, backend, pane_id }
function refuse(code) {
  const address = ['unknown_target', 'invalid_config'].includes(code) ? { backend: null, pane_id: null } : { backend, pane_id }
  fs.writeSync(1, JSON.stringify({ target, ...address, ok: false, error: { code } }))
  process.exit(1)
}
if (command !== 'status' || args.length) {
  if (args[args.indexOf('--expect-backend') + 1] !== backend || args[args.indexOf('--expect-pane') + 1] !== pane_id) {
    refuse('target_changed')
  }
}
if (command === 'status') {
  response.state = fs.readFileSync(${JSON.stringify(stateFile)}, 'utf8')
  response.ready = response.state === 'idle'
}
if (command === 'send') {
  const refusal = fs.readFileSync(${JSON.stringify(refusalFile)}, 'utf8')
  if (refusal) refuse(refusal)
  if (Array.from(args[0]).length > 8192 || args[0].includes('\\n')) process.exit(1)
  fs.appendFileSync(${JSON.stringify(sentFile)}, JSON.stringify({ target, text: args[0] }) + '\\n')
}
if (command === 'read') response.text = fs.readFileSync(${JSON.stringify(captureFile)}, 'utf8')
process.stdout.write(JSON.stringify(response))
`, { mode: 0o700 })
  fs.writeFileSync(stateFile, 'idle')
  return {
    bin,
    state: (value: string) => fs.writeFileSync(stateFile, value),
    capture: (value: string) => fs.writeFileSync(captureFile, value),
    route: (alias: string, destination: Destination) => {
      destinations[alias] = destination
      fs.writeFileSync(destinationsFile, JSON.stringify(destinations))
    },
    refuseSend: (code: string) => fs.writeFileSync(refusalFile, code),
    sent: () => fs.existsSync(sentFile) ? fs.readFileSync(sentFile, 'utf8').trim().split('\n')
      .map((line) => JSON.parse(line) as { target: string; text: string }) : [],
  }
}

function receipt(assignmentId: string | undefined, text: string): string {
  return `• FEATHERFAN-RESULT ${assignmentId}\n  ${text}\n  FEATHERFAN-END ${assignmentId}\n`
}

describe('Zhangluo orders', () => {
  it('returns an agent proposal and approved result from the assigned pane, then archives the handoff and completion', async () => {
    const dir = tempDir()
    const singleOrder = '/v1/orders/review-42'
    const fixture = fixtureTransport(dir)
    const runtime = new Runtime({
      dir,
      adapter: 'fake',
      allowLive: true,
      orders: { targets: ['alpha', 'beta', 'operator-only'], bridgeTargets: ['alpha', 'beta'], bin: fixture.bin },
    })
    const server = await startHttp(runtime, 0, { operatorToken, bridgeToken })
    const send = (endpoint: string, body?: Record<string, unknown>, identity?: Record<string, string>) =>
      request(server.url, endpoint, body, identity)

    try {
      expect(await send('/v1/orders', { id: 'review-42', target: 'alpha', brief: 'Check the local fixture' }))
        .toMatchObject({ status: 200, data: { order: { owner: 'dot', state: 'draft', revision: 0 } } })
      expect((await send(singleOrder, undefined, operator)).status).toBe(404)
      expect((await send(singleOrder, undefined, { 'x-superbot-actor': 'dot' })).status).toBe(401)
      expect((await send(singleOrder, undefined, { authorization: `Bearer ${bridgeToken}` })).status).toBe(401)
      expect((await send('/v1/requests', {}, dot)).status).toBe(401)
      expect((await fetch(`${server.url}${singleOrder}/note`, {
        method: 'POST', headers: { ...dot, 'content-type': 'text/plain' }, body: '{"note":"fixture"}',
      })).status).toBe(415)
      expect((await send('/v1/orders', { id: 'off-target', target: 'http://127.0.0.1', brief: 'fixture' })).data.error?.code)
        .toBe('target-not-allowed')
      expect((await send('/v1/orders', { id: 'operator-target', target: 'operator-only', brief: 'fixture' })).data.error?.code)
        .toBe('target-not-allowed')
      expect((await send(`${singleOrder}/note`, { note: 'Inspect before changing', actor: 'operator' })).data.error?.code)
        .toBe('actor-mismatch')
      await send(`${singleOrder}/note`, { note: 'Inspect before changing\nKeep the scope narrow.' })
      expect((await send(`${singleOrder}/approve`, { revision: 0 })).data.error?.code).toBe('plan-required')
      expect(fixture.sent()).toEqual([])

      const proposal = (await send(`${singleOrder}/propose`, { revision: 0 })).data.order
      expect(proposal).toMatchObject({
        state: 'dispatched',
        assignment: { phase: 'plan', owner: 'dot', orderId: 'review-42', backend: 'rex', pane_id: 'pane-alpha' },
      })
      const [proposalPrompt] = fixture.sent()
      expect(proposalPrompt?.text).toContain('Inspect before changing')
      expect(proposalPrompt?.text).toContain('Do not make changes')
      expect(proposalPrompt?.text).not.toContain(`FEATHERFAN-RESULT ${proposal?.assignment?.id}`)
      fixture.capture(proposalPrompt?.text ?? '')
      expect((await send(`${singleOrder}/result`, {})).data.order).toMatchObject({ revision: 0, state: 'dispatched' })
      fixture.capture(receipt(proposal?.assignment?.id, 'Inspect the fixture, then run the bounded check.'))
      expect((await send(`${singleOrder}/result`, {})).data.order).toMatchObject({
        state: 'planned', revision: 1, plan: 'Inspect the fixture, then run the bounded check.',
      })

      const plan = 'Run the approved bounded check and return its observed outcome.'
      await send(`${singleOrder}/plan`, { revision: 1, plan })
      expect((await send(`${singleOrder}/approve`, { revision: 1 })).data.error?.code).toBe('stale-revision')
      const execution = (await send(`${singleOrder}/approve`, { revision: 2 })).data.order
      expect(execution).toMatchObject({ state: 'dispatched', assignment: { phase: 'execute', revision: 2 } })
      expect((await send(`${singleOrder}/approve`, { revision: 2 })).data.order?.assignment?.id).toBe(execution?.assignment?.id)
      expect(fixture.sent()).toHaveLength(2)
      expect(fixture.sent()[1]?.text).toContain(plan)
      fixture.state('working')
      expect((await send(`${singleOrder}/result`, {})).data.order?.observation).toMatchObject({ state: 'working', ready: false })
      fixture.state('done')
      fixture.capture(receipt(proposal?.assignment?.id, 'An earlier result'))
      expect((await send(`${singleOrder}/result`, {})).data.order?.state).toBe('dispatched')
      fixture.capture(receipt(execution?.assignment?.id, 'The check printed fixture-ok.'))
      const review = (await send(`${singleOrder}/result`, {})).data.order
      expect(review).toMatchObject({
        state: 'review',
        result: { assignmentId: execution?.assignment?.id, revision: 2, owner: 'dot', text: 'The check printed fixture-ok.' },
      })

      expect((await send(`${singleOrder}/handoff`, {
        target: 'operator-only', revision: 2, reason: 'Choose an unauthorized target',
      })).data.error?.code).toBe('target-not-allowed')
      const handoff = (await send(`${singleOrder}/handoff`, {
        target: 'beta', revision: 2, reason: 'Use the dedicated review pane',
      })).data.order
      expect(handoff).toMatchObject({ state: 'draft', target: 'beta', revision: 3 })
      expect(handoff?.assignment).toBeUndefined()
      expect(handoff?.result).toBeUndefined()
      expect(handoff?.history).toEqual(expect.arrayContaining([
        expect.objectContaining({ event: 'result_received', data: expect.objectContaining({ result: review?.result }) }),
        expect.objectContaining({ event: 'handoff', data: { from: 'alpha', target: 'beta' } }),
      ]))

      await send(`${singleOrder}/plan`, { revision: 3, plan: 'Check the review fixture.' })
      fixture.state('idle')
      const final = (await send(`${singleOrder}/approve`, { revision: 4 })).data.order
      expect(final?.assignment).toMatchObject({ backend: 'herdr', pane_id: 'w1:p1', target: 'beta' })
      fixture.capture(receipt(final?.assignment?.id, 'Review fixture confirmed.'))
      expect((await send(`${singleOrder}/result`, {})).data.order?.state).toBe('review')
      expect((await send(`${singleOrder}/accept`, { revision: 4 })).data.order?.state).toBe('completed')
    } finally {
      await server.close()
      runtime.close()
    }

    const reopened = new Runtime({
      dir, adapter: 'fake', orders: { targets: ['alpha', 'beta'], bridgeTargets: ['alpha', 'beta'] },
    })
    try {
      expect(reopened.orders.get('dot', 'review-42')).toMatchObject({
        state: 'completed', result: { text: 'Review fixture confirmed.', target: 'beta' },
      })
    } finally {
      reopened.close()
    }

    const revoked = new Runtime({
      dir, adapter: 'fake', orders: { targets: ['alpha', 'beta'], bridgeTargets: ['alpha'] },
    })
    const restricted = await startHttp(revoked, 0, { operatorToken, bridgeToken })
    try {
      expect((await request(restricted.url, singleOrder)).data.error?.code).toBe('target-not-allowed')
      expect((await request(restricted.url, `${singleOrder}/result`, {})).data.error?.code).toBe('target-not-allowed')
      expect((await request(restricted.url, `${singleOrder}/handoff`, {
        target: 'alpha', revision: 4, reason: 'Try to reopen a revoked target',
      })).data.error?.code).toBe('target-not-allowed')
      expect((await request(restricted.url, '/v1/orders', {
        id: 'review-42', target: 'alpha', brief: 'Check the local fixture',
      })).data.error?.code).toBe('target-not-allowed')
    } finally {
      await restricted.close()
      revoked.close()
      fs.rmSync(dir, { recursive: true, force: true })
    }
  })

  it('does not dispatch an order when the service was opened without live acceptance', async () => {
    const dir = tempDir()
    const fixture = fixtureTransport(dir)
    const runtime = new Runtime({ dir, adapter: 'fake', orders: { targets: ['alpha'], bin: fixture.bin } })
    try {
      runtime.orders.create('operator', { id: 'local', target: 'alpha', brief: 'Check fixture' })
      runtime.orders.plan('operator', 'local', { revision: 0, plan: 'Read fixture' })
      await expect(runtime.orders.dispatch('operator', 'local', { revision: 1 }, 'execute'))
        .rejects.toMatchObject({ code: 'live-required' })
      expect(fixture.sent()).toEqual([])
      expect(runtime.orders.get('operator', 'local').state).toBe('planned')
    } finally {
      runtime.close()
      fs.rmSync(dir, { recursive: true, force: true })
    }
  })

  it('pins a persisted worker proposal to its backend and pane until a new plan is reviewed', async () => {
    const dir = tempDir()
    const fixture = fixtureTransport(dir)
    const opts = { dir, adapter: 'fake' as const, allowLive: true, orders: { targets: ['alpha', 'beta'], bin: fixture.bin } }
    const operator = 'operator'
    const id = 'pinned-proposal'
    const original = new Runtime(opts)
    try {
      original.orders.create(operator, { id, target: 'alpha', brief: 'Check the fixture' })
      const proposal = await original.orders.dispatch(operator, id, { revision: 0 }, 'plan')
      fixture.capture(receipt(proposal.assignment?.id, 'Read the fixture in the planning workspace.'))
      expect(await original.orders.collect(operator, id)).toMatchObject({ state: 'planned', revision: 1 })
      original.orders.note(operator, id, { note: 'Reviewed the proposed scope' })
    } finally {
      original.close()
    }

    const reopened = new Runtime(opts)
    try {
      fixture.route('alpha', { backend: 'herdr', pane_id: 'pane-alpha' })
      await expect(reopened.orders.dispatch(operator, id, { revision: 1 }, 'execute'))
        .rejects.toMatchObject({ code: 'target-changed' })
      fixture.route('alpha', { backend: 'rex', pane_id: 'pane-new' })
      await expect(reopened.orders.dispatch(operator, id, { revision: 1 }, 'execute'))
        .rejects.toMatchObject({ code: 'target-changed' })
      expect(fixture.sent()).toHaveLength(1)
      expect(reopened.orders.get(operator, id)).toMatchObject({ state: 'planned', revision: 1 })

      reopened.orders.plan(operator, id, { revision: 1, plan: 'Read the fixture in the newly selected workspace.' })
      const manual = await reopened.orders.dispatch(operator, id, { revision: 2 }, 'execute')
      expect(manual.assignment).toMatchObject({ phase: 'execute', backend: 'rex', pane_id: 'pane-new' })
      fixture.capture(receipt(manual.assignment?.id, 'Fixture checked.'))
      expect(await reopened.orders.collect(operator, id)).toMatchObject({ state: 'review' })

      reopened.orders.handoff(operator, id, { revision: 2, target: 'beta', reason: 'Ask the review worker for a follow-up plan' })
      const nextProposal = await reopened.orders.dispatch(operator, id, { revision: 3 }, 'plan')
      fixture.capture(receipt(nextProposal.assignment?.id, 'Confirm the checked fixture.'))
      expect(await reopened.orders.collect(operator, id)).toMatchObject({ state: 'planned', revision: 4 })
      const approved = await reopened.orders.dispatch(operator, id, { revision: 4 }, 'execute')
      expect(approved.assignment).toMatchObject({ phase: 'execute', backend: 'herdr', pane_id: 'w1:p1' })
    } finally {
      reopened.close()
      fs.rmSync(dir, { recursive: true, force: true })
    }
  })

  it('restores the approved plan after a definitive Chuanmen prewrite refusal', async () => {
    const dir = tempDir()
    const fixture = fixtureTransport(dir)
    const runtime = new Runtime({ dir, adapter: 'fake', allowLive: true, orders: { targets: ['alpha'], bin: fixture.bin } })
    try {
      runtime.orders.create('operator', { id: 'local', target: 'alpha', brief: 'Check the fixture' })
      runtime.orders.plan('operator', 'local', { revision: 0, plan: 'Read the fixture' })
      for (const code of ['unknown_target', 'invalid_config', 'target_unavailable', 'agent_mismatch', 'self_target']) {
        fixture.refuseSend(code)
        await expect(runtime.orders.dispatch('operator', 'local', { revision: 1 }, 'execute'))
          .rejects.toMatchObject({ code })
        const order = runtime.orders.get('operator', 'local')
        expect(order).toMatchObject({ state: 'planned', revision: 1, plan: 'Read the fixture' })
        expect(order.assignment).toBeUndefined()
        expect(order.history.at(-1)?.event).toBe('dispatch_refused')
      }
      expect(fixture.sent()).toHaveLength(0)
      fixture.refuseSend('')
      expect(await runtime.orders.dispatch('operator', 'local', { revision: 1 }, 'execute'))
        .toMatchObject({ state: 'dispatched' })
      expect(fixture.sent()).toHaveLength(1)
    } finally {
      runtime.close()
      fs.rmSync(dir, { recursive: true, force: true })
    }
  })

  it.each(['backend_timeout', 'submission_unconfirmed'])('keeps the claim when Chuanmen reports %s', async (code) => {
    const dir = tempDir()
    const fixture = fixtureTransport(dir)
    const runtime = new Runtime({ dir, adapter: 'fake', allowLive: true, orders: { targets: ['alpha'], bin: fixture.bin } })
    try {
      runtime.orders.create('operator', { id: 'uncertain', target: 'alpha', brief: 'Check the fixture' })
      runtime.orders.plan('operator', 'uncertain', { revision: 0, plan: 'Read the fixture' })
      fixture.refuseSend(code)
      const order = await runtime.orders.dispatch('operator', 'uncertain', { revision: 1 }, 'execute')
      expect(order).toMatchObject({ state: 'dispatch_unknown', assignment: { target: 'alpha', revision: 1 } })
      fixture.refuseSend('')
      expect(await runtime.orders.dispatch('operator', 'uncertain', { revision: 1 }, 'execute'))
        .toMatchObject({ state: 'dispatch_unknown', assignment: { id: order.assignment?.id } })
      expect(fixture.sent()).toHaveLength(0)
    } finally {
      runtime.close()
      fs.rmSync(dir, { recursive: true, force: true })
    }
  })

  it('keeps the admitted BAC request owner and validates the concrete pane before accepting or deduplicating a callback', async () => {
    const dir = tempDir()
    const runtime = openRuntime({
      dir,
      adapter: 'real',
      mode: 'live',
      allowLive: true,
      spawn: async () => ({ code: 0, timedOut: false, stdout: '{"ok":true,"pane_id":"t9"}' }),
    })
    try {
      const preference = runtime.currentPreference()
      runtime.store.put('preference', String(preference.version), { ...preference, allowedActors: ['grok-bot', 'admitted-bot'] })
      const first = await baseRequest(runtime, 'same-request', { phases: ['design'] })
      const second = await baseRequest(runtime, 'same-request', { phases: ['design'], actor: 'admitted-bot' })
      expect(second.ticketId).not.toBe(first.ticketId)
      const view = runtime.view(second.ticketId ?? '')
      expect(view.ticket.owner).toBe('admitted-bot')
      const assignment = view.assignments[0]
      expect(assignment?.paneId).toBe('t9')
      const valid = doneEvent(assignment?.gbbTaskId, 1, 'admitted-bot', 't9')
      expect(await runtime.callback(doneEvent(assignment?.gbbTaskId, 1, 'admitted-bot', 't10')))
        .toMatchObject({ rejected: 'pane_mismatch' })
      expect(await runtime.callback(valid)).toMatchObject({ duplicate: false, matched: true })
      expect(await runtime.callback({ ...valid, owner: 'grok-bot' })).toMatchObject({ rejected: 'owner_mismatch' })
      expect(runtime.view(second.ticketId ?? '').assignments[0]?.status).toBe('claimed')
    } finally {
      runtime.close()
      fs.rmSync(dir, { recursive: true, force: true })
    }
  })

  it('lists actor-scoped orders and proactively pushes GrokBot notifications on proposal, result, blocked, and stalled states', async () => {
    const dir = tempDir()
    const fixture = fixtureTransport(dir)
    let nowMs = Date.parse('2026-12-20T10:00:00.000Z')
    const clock = { now: () => new Date(nowMs), ms: () => nowMs }
    const pushed: Record<string, unknown>[] = []
    const fetchImpl: typeof fetch = async (_input, init) => {
      pushed.push(JSON.parse(String(init?.body ?? '{}')) as Record<string, unknown>)
      return new Response('{}', { status: 200 })
    }
    const runtime = new Runtime({
      dir,
      adapter: 'fake',
      allowLive: true,
      clock,
      orderStallMs: 60_000,
      bot: { url: 'http://127.0.0.1:49999/bot-hook', token: 'grok-secret' },
      fetchImpl,
      orders: { targets: ['alpha', 'beta'], bridgeTargets: ['beta'], bin: fixture.bin },
    })
    const server = await startHttp(runtime, 0, { operatorToken, bridgeToken })
    try {
      const opOrder = runtime.orders.create('operator', { id: 'grok-1', target: 'alpha', brief: 'Build check' })
      const dotOrder = runtime.orders.create('dot', { id: 'dot-1', target: 'beta', brief: 'Dot check' })
      expect(opOrder.state).toBe('draft')
      expect(dotOrder.state).toBe('draft')

      const opListRes = await fetch(`${server.url}/v1/orders`, { headers: operator })
      const opList = (await opListRes.json()) as { orders: Order[] }
      expect(opList.orders.map((item) => item.id)).toEqual(['grok-1'])

      const dotListRes = await fetch(`${server.url}/v1/orders`, { headers: dot })
      const dotList = (await dotListRes.json()) as { orders: Order[] }
      expect(dotList.orders.map((item) => item.id)).toEqual(['dot-1'])

      const proposed = await runtime.orders.dispatch('operator', 'grok-1', { revision: 0 }, 'plan')
      const dotProposed = await runtime.orders.dispatch('dot', 'dot-1', { revision: 0 }, 'plan')

      const pendingRes = await fetch(`${server.url}/v1/orders?pending=1`, { headers: operator })
      const pendingList = (await pendingRes.json()) as { orders: Order[] }
      expect(pendingList.orders.map((item) => item.id)).toEqual(['grok-1'])

      // Still working, past stall threshold -> operator gets one order_stalled push; dot does not push to GrokBot.
      fixture.state('working')
      nowMs += 65_000
      await runtime.tick()
      expect(pushed).toHaveLength(1)
      expect(pushed[0]?.data).toMatchObject({ source: 'zhangluo', kind: 'order_stalled', orderId: 'grok-1' })

      // Duplicate tick stays deduplicated.
      await runtime.tick()
      expect(pushed).toHaveLength(1)

      // Pane becomes blocked -> operator gets one order_blocked push.
      fixture.state('blocked')
      await runtime.tick()
      expect(pushed).toHaveLength(2)
      expect(pushed[1]?.data).toMatchObject({ source: 'zhangluo', kind: 'order_blocked', orderId: 'grok-1' })

      // Worker emits proposal receipts -> operator receives proposal_received; dot order advances silently without hitting GrokBot hook.
      fixture.state('idle')
      fixture.capture(
        `${receipt(proposed.assignment?.id, 'Plan A for Grok')}\n${receipt(dotProposed.assignment?.id, 'Plan B for Dot')}`,
      )
      await runtime.tick()
      expect(pushed).toHaveLength(3)
      expect(pushed[2]?.data).toMatchObject({
        source: 'zhangluo',
        kind: 'proposal_received',
        orderId: 'grok-1',
        revision: 1,
        plan: 'Plan A for Grok',
      })
      expect(runtime.orders.get('dot', 'dot-1')).toMatchObject({ state: 'planned', revision: 1, plan: 'Plan B for Dot' })

      // Operator approves -> worker emits execution receipt -> operator receives result_received.
      const execOrder = await runtime.orders.dispatch('operator', 'grok-1', { revision: 1 }, 'execute')
      fixture.capture(receipt(execOrder.assignment?.id, 'All checks green.'))
      await runtime.tick()
      expect(pushed).toHaveLength(4)
      expect(pushed[3]?.data).toMatchObject({
        source: 'zhangluo',
        kind: 'result_received',
        orderId: 'grok-1',
        revision: 1,
        state: 'review',
      })
    } finally {
      await server.close()
      runtime.close()
      fs.rmSync(dir, { recursive: true, force: true })
    }
  })
})
