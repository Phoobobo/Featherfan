import { createHash, timingSafeEqual } from 'node:crypto'
import { createServer, type IncomingMessage, type ServerResponse } from 'node:http'
import type { Runtime } from './runtime.js'
import { UserError } from './core/errors.js'
import { ROLES, type PreferencePatch, type Role, type WorkflowKind } from './core/model.js'
import { isWorkflowKind } from './workflow/protocol.js'
import { parseSnapshot } from './takeover/snapshot.js'
import type { OrderActor } from './orders/service.js'

function tokenDigest(value: string): Buffer {
  return createHash('sha256').update(value, 'utf8').digest()
}

function bearerMatches(authHeader: string | undefined, expected: string | undefined): boolean {
  if (!authHeader || !expected) return false
  return timingSafeEqual(tokenDigest(authHeader), tokenDigest(`Bearer ${expected}`))
}

function safeDecode(segment: string): string {
  try {
    return decodeURIComponent(segment)
  } catch {
    throw new UserError('bad-uri', '请求路径编码无效')
  }
}

interface HttpOptions {
  operatorToken?: string
  bridgeToken?: string
}

export async function startHttp(runtime: Runtime, port: number, options: HttpOptions = {}): Promise<{ port: number; url: string; close: () => Promise<void> }> {
  const token = options.operatorToken !== undefined ? options.operatorToken : process.env.SUPERBOT_TOKEN
  const bridgeToken = options.bridgeToken !== undefined ? options.bridgeToken : process.env.FEATHERFAN_BRIDGE_TOKEN
  if (token !== undefined && !token.trim()) {
    throw new UserError('invalid-token', 'SUPERBOT_TOKEN must be non-empty when configured')
  }
  if (bridgeToken !== undefined && !bridgeToken.trim()) {
    throw new UserError('invalid-token', 'FEATHERFAN_BRIDGE_TOKEN must be non-empty when configured')
  }
  if (token && bridgeToken && timingSafeEqual(tokenDigest(token), tokenDigest(bridgeToken))) {
    throw new UserError('credential-overlap', 'Configure separate operator and bridge tokens')
  }
  const server = createServer(async (req, res) => {
    try {
      const url = new URL(req.url ?? '/', 'http://127.0.0.1')
      const method = req.method ?? 'GET'
      const orderRoute = url.pathname === '/v1/orders' || url.pathname.startsWith('/v1/orders/')
      if (orderRoute) {
        const actor = orderActor(req, token, bridgeToken)
        if (!actor) {
          send(res, 401, { error: { code: 'unauthorized', message: 'Order API requires an authorized operator or bridge' } })
          return
        }
        if (method === 'POST' && req.headers['content-type']?.split(';')[0]?.trim().toLowerCase() !== 'application/json') {
          send(res, 415, { error: { code: 'json-required', message: 'Send order changes as application/json' } })
          return
        }
        const body = method === 'GET' ? {} : await readBody(req)
        if ('actor' in body || 'owner' in body) {
          throw new UserError('actor-mismatch', 'Order identity is assigned by the server')
        }
        const result = await routeOrder(runtime, method, url.pathname, url.searchParams, body, actor)
        send(res, result.status, result.body)
        return
      }
      const auth = req.headers.authorization
      const actorHeader = req.headers['x-superbot-actor']
      const isDotHeader = typeof actorHeader === 'string' && actorHeader.split(',').some((item) => item.trim() === 'dot')
      if (isDotHeader
        || bearerMatches(auth, bridgeToken)
        || (token && !bearerMatches(auth, token))) {
        send(res, 401, { error: { code: 'unauthorized', message: '需要 Bearer 令牌' } })
        return
      }
      if (method === 'POST' && req.headers['content-type']?.split(';')[0]?.trim().toLowerCase() !== 'application/json') {
        send(res, 415, { error: { code: 'json-required', message: '请求需要 application/json' } })
        return
      }
      const body = method === 'GET' ? {} : await readBody(req)
      const actor = actorFrom(req)
      if (typeof body.actor === 'string' && body.actor !== actor) {
        throw new UserError('actor-mismatch', '请求体里的 actor 和调用身份不一致')
      }
      const result = await route(runtime, method, url.pathname, body, actor)
      send(res, result.status, result.body)
    } catch (error) {
      if (error instanceof UserError) {
        const status = error.code === 'order-not-found' ? 404 : error.code === 'body-too-large' ? 413 : 400
        send(res, status, { error: { code: error.code, message: error.message } })
      } else {
        send(res, 500, { error: { code: 'internal', message: 'internal server error' } })
      }
    }
  })
  server.headersTimeout = 15_000
  server.requestTimeout = 210_000
  await new Promise<void>((resolve, reject) => {
    server.once('error', reject)
    server.listen(port, '127.0.0.1', () => {
      server.off('error', reject)
      resolve()
    })
  })
  const close = () => new Promise<void>((resolve, reject) => {
    server.close((error) => (error ? reject(error) : resolve()))
    server.closeIdleConnections()
  })
  const address = server.address()
  const actual = typeof address === 'object' && address ? address.port : port
  return {
    port: actual,
    url: `http://127.0.0.1:${actual}`,
    close,
  }
}

function orderActor(req: IncomingMessage, token?: string, bridgeToken?: string): OrderActor | undefined {
  const actor = req.headers['x-superbot-actor']
  const auth = req.headers.authorization
  if (actor === 'dot') return bearerMatches(auth, bridgeToken) ? 'dot' : undefined
  if (actor !== undefined && actor !== 'operator') return undefined
  if (bearerMatches(auth, bridgeToken)) return undefined
  return !token || bearerMatches(auth, token) ? 'operator' : undefined
}

async function routeOrder(
  runtime: Runtime,
  method: string,
  pathname: string,
  searchParams: URLSearchParams,
  body: Record<string, unknown>,
  actor: OrderActor,
): Promise<{ status: number; body: unknown }> {
  const { orders } = runtime
  const match = /^\/v1\/orders\/([A-Za-z0-9][A-Za-z0-9._-]{0,63})(?:\/([a-z]+))?$/.exec(pathname)
  if (pathname === '/v1/orders' && method === 'GET') {
    const rawPending = searchParams.get('pending')
    const pendingOnly = rawPending === '1' || rawPending === 'true'
    return { status: 200, body: { orders: orders.list(actor, { pendingOnly }) } }
  }
  if (pathname === '/v1/orders' && method === 'POST') {
    return { status: 200, body: { order: orders.create(actor, body) } }
  }
  if (match) {
    const [, id, action] = match
    if (method === 'GET' && !action) return { status: 200, body: { order: orders.get(actor, id) } }
    if (method === 'POST') {
      switch (action) {
        case 'plan': return { status: 200, body: { order: orders.plan(actor, id, body) } }
        case 'note': return { status: 200, body: { order: orders.note(actor, id, body) } }
        case 'handoff': return { status: 200, body: { order: orders.handoff(actor, id, body) } }
        case 'propose': return { status: 200, body: { order: await orders.dispatch(actor, id, body, 'plan') } }
        case 'approve': return { status: 200, body: { order: await orders.dispatch(actor, id, body, 'execute') } }
        case 'result': return { status: 200, body: { order: await orders.collect(actor, id) } }
        case 'accept': return { status: 200, body: { order: orders.accept(actor, id, body) } }
      }
    }
  }
  return { status: 404, body: { error: { code: 'not-found', message: pathname } } }
}

async function route(
  runtime: Runtime,
  method: string,
  pathname: string,
  body: Record<string, unknown>,
  actor: string,
): Promise<{ status: number; body: unknown }> {
  if (method === 'GET' && pathname === '/v1/health') {
    return { status: 200, body: { ok: true, profile: runtime.profile.id, simulated: runtime.profile.simulated, mode: runtime.adapter.mode } }
  }
  if (method === 'GET' && pathname === '/v1/capabilities') return { status: 200, body: runtime.profile }
  if (method === 'GET' && pathname === '/v1/preferences') {
    const preference = runtime.currentPreference()
    return { status: 200, body: { preference, ledger: runtime.store.ledger(), paused: runtime.store.paused() } }
  }
  if (method === 'GET' && pathname === '/v1/inbox') return { status: 200, body: { messages: runtime.inbox() } }
  if (method === 'POST' && pathname === '/v1/requests') {
    const result = await runtime.request({
      actor,
      text: String(body.text ?? ''),
      scope: String(body.scope ?? ''),
      acceptance: stringList(body.acceptance),
      acceptancePath: String(body.acceptancePath ?? '由 bot 提交 harness 证据'),
      phases: phasesOf(body.phases),
      requestId: String(body.requestId ?? ''),
      channel: String(body.channel ?? 'grok-bot'),
      repo: String(body.repo ?? '/work/example-repo'),
      workflow: workflowOf(body.workflow),
      head: typeof body.head === 'string' ? body.head : undefined,
    })
    return { status: 200, body: result.ticketId ? { ...result, ticket: runtime.view(result.ticketId) } : result }
  }
  if (method === 'POST' && pathname === '/v1/callbacks/bac') {
    return { status: 200, body: await runtime.callback(body as unknown as Parameters<Runtime['callback']>[0]) }
  }
  if (method === 'POST' && pathname === '/v1/takeover') {
    const result = await runtime.takeover(parseSnapshot(body))
    return { status: 200, body: { ...result, ticket: runtime.view(result.ticketId) } }
  }
  if (method === 'POST' && pathname === '/v1/evidence') {
    const evidence = await runtime.evidence(
      String(body.assignmentId),
      body.producer === 'agent' ? 'agent' : 'harness',
      (body.checks as { id: string; ok: boolean }[]) ?? [],
      actor,
      {
        head: typeof body.head === 'string' ? body.head : undefined,
        command: typeof body.command === 'string' ? body.command : undefined,
        output: typeof body.output === 'string' ? body.output : undefined,
        verifier: typeof body.verifier === 'string' ? body.verifier : undefined,
      },
    )
    return { status: 200, body: evidence }
  }
  if (method === 'POST' && pathname === '/v1/preferences/propose') {
    return { status: 200, body: runtime.propose((body.patch as PreferencePatch) ?? {}) }
  }
  if (method === 'POST' && pathname === '/v1/preferences/confirm') {
    return { status: 200, body: runtime.confirm(String(body.proposalId), String(body.option ?? 'apply')) }
  }
  if (method === 'POST' && pathname === '/v1/preferences/revert') {
    return { status: 200, body: runtime.revert(Number(body.version)) }
  }
  if (method === 'POST' && pathname === '/v1/pause') {
    runtime.pause()
    return { status: 200, body: { paused: true } }
  }
  if (method === 'POST' && pathname === '/v1/resume') return { status: 200, body: { opened: await runtime.resume() } }
  const ticket = pathname.match(/^\/v1\/tickets\/([^/]+)$/)
  if (ticket && method === 'GET') return { status: 200, body: runtime.view(safeDecode(ticket[1] ?? '')) }
  const cancel = pathname.match(/^\/v1\/tickets\/([^/]+)\/cancel$/)
  if (cancel && method === 'POST') {
    return { status: 200, body: await runtime.cancel(safeDecode(cancel[1] ?? ''), String(body.reason ?? 'cancelled')) }
  }
  const ack = pathname.match(/^\/v1\/inbox\/([^/]+)\/ack$/)
  if (ack && method === 'POST') return { status: 200, body: runtime.ack(safeDecode(ack[1] ?? '')) }
  return { status: 404, body: { error: { code: 'not-found', message: pathname } } }
}

function actorFrom(req: IncomingMessage): string {
  const header = req.headers['x-superbot-actor']
  return typeof header === 'string' && header ? header : 'grok-bot'
}

function workflowOf(value: unknown): WorkflowKind | undefined {
  if (value === undefined || value === 'off') return undefined
  if (typeof value === 'string' && isWorkflowKind(value)) return value
  throw new UserError('bad-workflow', 'workflow 只能是 feature、bugfix、verify')
}

function phasesOf(value: unknown): Role[] {
  if (!Array.isArray(value) || value.length === 0) return ['design', 'execute', 'verify']
  const roles = value.map(String)
  for (const role of roles) {
    if (!(ROLES as readonly string[]).includes(role)) {
      throw new UserError('bad-phase', `未知阶段 ${role}`)
    }
  }
  return roles as Role[]
}

function stringList(value: unknown): string[] {
  if (Array.isArray(value)) return value.map(String)
  if (typeof value === 'string') return value.split(',').map((item) => item.trim()).filter(Boolean)
  return []
}

function send(res: ServerResponse, status: number, body: unknown): void {
  const json = JSON.stringify(body)
  res.writeHead(status, { 'content-type': 'application/json; charset=utf-8', 'content-length': Buffer.byteLength(json) })
  res.end(json)
}

async function readBody(req: IncomingMessage): Promise<Record<string, unknown>> {
  const chunks: Buffer[] = []
  let size = 0
  for await (const chunk of req) {
    const buffer = Buffer.isBuffer(chunk) ? chunk : Buffer.from(chunk)
    size += buffer.length
    if (size > 1_000_000) throw new UserError('body-too-large', '请求体超过 1MB')
    chunks.push(buffer)
  }
  if (!chunks.length) return {}
  let parsed: unknown
  try {
    parsed = JSON.parse(Buffer.concat(chunks).toString('utf8'))
  } catch {
    throw new UserError('bad-json', '请求体要是 JSON 对象')
  }
  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) throw new UserError('bad-json', '请求体要是 JSON 对象')
  return parsed as Record<string, unknown>
}
