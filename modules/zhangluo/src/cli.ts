#!/usr/bin/env node
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { runDemos } from './demo.js'
import { startHttp } from './http.js'
import { BAC_V1 } from './bac/contract.js'
import type { AgentKind, Intensity, PreferencePatch, Role, WorkflowKind } from './core/model.js'
import { isWorkflowKind } from './workflow/protocol.js'
import { botTargetFromEnv } from './delivery.js'
import { configQuota, fixedQuota } from './quota.js'
import { probeNamedQuota } from './providers/select.js'
import { Runtime } from './runtime.js'
import { parseSnapshot } from './takeover/snapshot.js'
import type { GbbEvent } from './core/model.js'
import { UserError } from './core/errors.js'

const HELP = `zhangluo — Featherfan orchestration. The sbot command is also available.

  zhangluo serve --port 47231 [--live]
  zhangluo order create --id ID --target TARGET --brief TEXT
  zhangluo order show --id ID
  zhangluo order note --id ID --note TEXT
  zhangluo order propose --id ID --revision N
  zhangluo order plan --id ID --revision N --plan TEXT
  zhangluo order approve --id ID --revision N
  zhangluo order result --id ID
  zhangluo order accept --id ID --revision N
  zhangluo order handoff --id ID --revision N --target TARGET --reason TEXT

Order commands call a running loopback server, with optional --port (default 47231).
Set FEATHERFAN_ORDER_TARGETS to a comma-separated list of configured Chuanmen aliases.
Setting SUPERBOT_TOKEN secures operator requests. FEATHERFAN_BRIDGE_TOKEN authorizes the bridge.
Set FEATHERFAN_ZHANGLUO_TARGETS to the subset assigned to the bridge.

Legacy SuperBot BAC commands

  sbot demo                         跑四条模拟场景（fake adapter，不是真实 bac，realE2E 为 false）
  sbot capabilities                 打印已冻结的 bac v1 消费方资料
  sbot request --request-id ID --text TEXT --scope SCOPE --acceptance tests
                                    [--workflow feature|bugfix|verify] [--head SHA]
                                    默认 real dry-run，不会启动代理。不写 --workflow 时沿用偏好，默认 off
  sbot request ... --simulate       用 fake adapter。不会把 pi 改写成 codex
  sbot takeover --snapshot FILE     导入接管快照。只有 pane id 会被拒绝
  sbot callback --json FILE         写入一条 bac v1 回调
  sbot evidence --assignment ID --check role:execute=ok --producer harness
  sbot preference recommend           给出角色选项。确认前不改偏好
  sbot facts [--probe codex|grok]    默认不探测。probe 才运行官方命令，失败记 unknown
  sbot preference show
  sbot preference propose [--intensity low|normal|high] [--budget N] [--allow-substitute codex]
                                    [--workflow off|feature|bugfix|verify] [--max-rework N]
  sbot preference confirm --proposal ID --option apply|safer|substitutes-only|keep
  sbot preference revert --version N
  sbot pause | sbot resume
  sbot cancel --ticket ID [--reason TEXT]
  sbot show --ticket ID
  sbot inbox
  sbot inbox --failed
  sbot inbox ack --id ID
  sbot inbox retry --id ID          用同一个消息 id 再投一次。不是 exactly-once
  sbot serve --port 47231 [--live]   默认 dry-run。--live 才会 spawn bac。可用 SUPERBOT_BAC_BIN 指向隔离副本
  node scripts/real-bac-preflight.mjs  只读探测 bac version/doctor。不 launch，realE2E 恒为 false
  sbot smoke                        打印本机以后的验收步骤，并只做本地 dry-run

状态目录：SUPERBOT_STATE，默认 ./data/superbot
`

async function main(argv: string[]): Promise<number> {
  const [command, ...rest] = argv
  if (!command || command === 'help' || command === '--help') {
    process.stdout.write(HELP)
    return 0
  }
  if (command === 'demo') {
    const report = await runDemos()
    process.stdout.write(`${JSON.stringify(report, null, 2)}\n`)
    return report.scenarios.every((item) => item.ok) ? 0 : 1
  }
  if (command === 'smoke') return smoke()
  if (command === 'capabilities') {
    const profile = BAC_V1
    process.stdout.write(`${JSON.stringify({ profile, realE2E: false, note: 'bac v1 消费方契约已冻结。此命令只显示契约资料。' }, null, 2)}\n`)
    return 0
  }
  let runtime: Runtime | undefined
  try {
    if (command === 'order') {
      const body = await orderRequest(rest)
      process.stdout.write(`${JSON.stringify(body, null, 2)}\n`)
      return 0
    }
    runtime = open(rest)
    if (command === 'serve') {
      const port = Number(flagValue(rest, '--port') ?? 47231)
      if (!Number.isInteger(port) || port < 0 || port > 65535) {
        throw new UserError('bad-port', '--port must be an integer between 0 and 65535')
      }
      const http = await startHttp(runtime, port)
      let ticking = false
      const timer = setInterval(() => {
        if (ticking) return
        ticking = true
        void runtime?.tick().catch(() => {}).finally(() => {
          ticking = false
        })
      }, 5_000)
      timer.unref()
      process.stdout.write(`${JSON.stringify({ url: http.url, health: `${http.url}/v1/health` })}\n`)
      await shutdown(async () => {
        clearInterval(timer)
        await http.close()
      })
      return 0
    }
    const body = await dispatch(runtime, command, rest)
    process.stdout.write(`${JSON.stringify(body, null, 2)}\n`)
    return 0
  } catch (error) {
    const message = error instanceof Error ? error.message : String(error)
    const code = error instanceof Error && 'code' in error ? String(error.code) : 'error'
    process.stderr.write(`${JSON.stringify({ error: { code, message } })}\n`)
    return 1
  } finally {
    runtime?.close()
  }
}

async function shutdown(close: () => Promise<void>): Promise<void> {
  await new Promise<void>((resolve) => {
    function requestShutdown() {
      process.off('SIGINT', requestShutdown)
      process.off('SIGTERM', requestShutdown)
      resolve()
    }
    process.on('SIGINT', requestShutdown)
    process.on('SIGTERM', requestShutdown)
  })
  await close()
}

function open(rest: string[]): Runtime {
  const simulate = flag(rest, '--simulate')
  const live = flag(rest, '--live')
  if (simulate && live) throw new Error('simulate 和 live 不能一起开')
  const rawStall = process.env.FEATHERFAN_ORDER_STALL_MS
  const parsedStall = rawStall ? Number(rawStall) : undefined
  const orderStallMs = parsedStall !== undefined && Number.isFinite(parsedStall) && parsedStall > 0 ? parsedStall : undefined
  return new Runtime({
    dir: process.env.SUPERBOT_STATE || path.join(process.cwd(), 'data', 'superbot'),
    adapter: simulate ? 'fake' : 'real',
    profile: BAC_V1,
    mode: live ? 'live' : 'dry-run',
    allowLive: live,
    orderStallMs,
    bacBin: process.env.SUPERBOT_BAC_BIN,
    orders: {
      bin: process.env.FEATHERFAN_CHUANMEN_BIN,
      targets: targetAliases(process.env.FEATHERFAN_ORDER_TARGETS),
      bridgeTargets: targetAliases(process.env.FEATHERFAN_ZHANGLUO_TARGETS),
    },
    bot: botTargetFromEnv(),
    quota: quotaFromEnv(),
    model: modelFromEnv(),
  })
}

function targetAliases(value: string | undefined): string[] {
  return (value ?? '').split(',').map((target) => target.trim()).filter(Boolean)
}

async function orderRequest(argv: string[]): Promise<unknown> {
  const [action, ...args] = argv
  let endpoint: string
  let body: Record<string, unknown> | undefined
  if (action === 'list') {
    endpoint = flag(args, '--pending') ? '/v1/orders?pending=1' : '/v1/orders'
  } else {
    const id = required(args, '--id')
    const orderPath = `/v1/orders/${encodeURIComponent(id)}`
    const revision = () => Number(required(args, '--revision'))
    endpoint = `${orderPath}/${action}`
    switch (action) {
      case 'create':
        endpoint = '/v1/orders'
        body = { id, target: required(args, '--target'), brief: required(args, '--brief') }
        break
      case 'show':
        endpoint = orderPath
        break
      case 'plan':
        body = { revision: revision(), plan: required(args, '--plan') }
        break
      case 'handoff':
        body = { revision: revision(), target: required(args, '--target'), reason: required(args, '--reason') }
        break
      case 'propose':
      case 'approve':
      case 'accept':
        body = { revision: revision() }
        break
      case 'result':
        body = {}
        break
      case 'note':
        body = { note: required(args, '--note') }
        break
      default:
        throw new UserError('bad-action', 'See zhangluo help for order commands')
    }
  }
  const port = Number(flagValue(args, '--port') ?? 47231)
  if (!Number.isInteger(port) || port < 1 || port > 65535) throw new UserError('bad-port', 'Invalid Zhangluo port')
  const headers = new Headers()
  const token = process.env.SUPERBOT_TOKEN
  if (token) headers.set('authorization', `Bearer ${token}`)
  if (body) headers.set('content-type', 'application/json')
  const response = await fetch(`http://127.0.0.1:${port}${endpoint}`, {
    method: body ? 'POST' : 'GET',
    headers,
    body: body ? JSON.stringify(body) : undefined,
    redirect: 'error',
    signal: AbortSignal.timeout(200_000),
  })
  const result = await response.json() as { error?: { code: string; message: string } }
  if (!response.ok) throw new UserError(result.error?.code ?? 'http-error', result.error?.message ?? `HTTP ${response.status}`)
  return result
}

async function dispatch(runtime: Runtime, command: string, rest: string[]): Promise<unknown> {
  switch (command) {
    case 'request':
      return runtime.request({
        actor: 'grok-bot',
        requestId: required(rest, '--request-id'),
        text: required(rest, '--text'),
        scope: required(rest, '--scope'),
        acceptance: required(rest, '--acceptance').split(','),
        acceptancePath: flagValue(rest, '--acceptance-path') ?? '由 Grok Bot 提交 harness 证据',
        phases: (flagValue(rest, '--phases') ?? 'design,execute,verify').split(',') as Role[],
        channel: 'grok-bot',
        repo: flagValue(rest, '--repo') ?? '/work/example-repo',
        workflow: workflowFlag(flagValue(rest, '--workflow')),
        head: flagValue(rest, '--head'),
      }).then((result) => (result.ticketId ? { ...result, ticket: runtime.view(result.ticketId) } : result))
    case 'takeover':
      return runtime.takeover(parseSnapshot(JSON.parse(fs.readFileSync(required(rest, '--snapshot'), 'utf8')))).then((result) => ({
        ...result,
        ticket: runtime.view(result.ticketId),
      }))
    case 'callback':
      return runtime.callback(JSON.parse(fs.readFileSync(required(rest, '--json'), 'utf8')) as GbbEvent)
    case 'evidence': {
      const checks = rest.flatMap((arg, index) => (arg === '--check' ? [rest[index + 1] ?? ''] : []))
      return runtime.evidence(
        required(rest, '--assignment'),
        flagValue(rest, '--producer') === 'agent' ? 'agent' : 'harness',
        checks.filter(Boolean).map((item) => {
          const [id, mark] = item.split('=')
          return { id: id ?? item, ok: mark !== 'fail' }
        }),
        'grok-bot',
        {
          head: flagValue(rest, '--head'),
          command: flagValue(rest, '--command'),
          output: flagValue(rest, '--output'),
          verifier: flagValue(rest, '--verifier'),
        },
      )
    }
    case 'preference':
      return preference(runtime, rest)
    case 'facts':
      return facts(runtime, rest)
    case 'pause':
      runtime.pause()
      return { paused: true }
    case 'resume':
      return { opened: await runtime.resume() }
    case 'cancel':
      return runtime.cancel(required(rest, '--ticket'), flagValue(rest, '--reason') ?? 'cancelled')
    case 'show':
      return runtime.view(required(rest, '--ticket'))
    case 'inbox':
      if (rest[0] === 'ack') return runtime.ack(required(rest, '--id'))
      if (rest[0] === 'retry') return runtime.retryDelivery(required(rest, '--id'))
      if (flag(rest, '--failed')) return { messages: runtime.failedDeliveries() }
      return { messages: runtime.inbox() }
    default:
      throw new Error(`未知命令 ${command}`)
  }
}

async function facts(runtime: Runtime, rest: string[]): Promise<unknown> {
  const base = runtime.facts()
  const probe = flagValue(rest, '--probe')
  if (!probe) return { ...base, probe: null }
  if (probe !== 'codex' && probe !== 'grok') throw new Error('probe 只能是 codex 或 grok')
  const quota = await probeNamedQuota(probe, new Date().toISOString())
  return {
    ...base,
    probe: {
      name: probe,
      simulated: false,
      macReading: false,
      quota,
      note: '这次探测不是 hc 会话模型。usedPercent 不是剩余额度。失败时保持 unknown。',
    },
  }
}

function preference(runtime: Runtime, rest: string[]): unknown {
  const sub = rest[0]
  if (sub === 'show') return { preference: runtime.currentPreference(), ledger: runtime.store.ledger() }
  if (sub === 'recommend') return runtime.recommend()
  if (sub === 'propose') {
    const patch: PreferencePatch = {}
    const intensity = flagValue(rest, '--intensity')
    if (intensity) patch.intensity = intensity as Intensity
    const budget = flagValue(rest, '--budget')
    if (budget) patch.budget = Number(budget)
    const substitute = flagValue(rest, '--allow-substitute')
    if (substitute) patch.executeSubstitutes = [substitute as AgentKind]
    const quota = flagValue(rest, '--unknown-quota')
    if (quota === 'block' || quota === 'mark-and-proceed') patch.unknownQuota = quota
    const workflow = flagValue(rest, '--workflow')
    const rounds = flagValue(rest, '--max-rework')
    if (workflow || rounds) {
      patch.workflow = {}
      if (workflow === 'off' || isWorkflowKind(workflow)) patch.workflow.defaultKind = workflow
      if (rounds) patch.workflow.maxReworkRounds = Number(rounds)
    }
    return runtime.propose(patch)
  }
  if (sub === 'confirm') return runtime.confirm(required(rest, '--proposal'), required(rest, '--option'))
  if (sub === 'revert') return runtime.revert(Number(required(rest, '--version')))
  throw new Error('preference show|propose|confirm|revert')
}

function smoke(): number {
  const lines = [
    'super-bot 本机 smoke（此脚本不会连接用户的机器，也不会调用 bac 或 hc）',
    '',
    '以下检查只覆盖消费方的 dry-run 和契约。',
    '1. 消费方钉在 10e1d2b7ce2d7bee71286b0a1d0672db4a551202。commands.json 与 ae859908 相同。',
    '2. sbot capabilities。launchKinds 只有 grok 和 codex。runtimeImplemented 是 true，published 仍是 false。',
    '3. sbot request --request-id smoke-1 --text "只读检查" --scope "不改仓库" --acceptance tests',
    '   这是 dry-run。执行阶段停在 kind_unsupported，kind_support 是 rejected，不会改写成 codex。',
    '4. 不要把 hc ls 的输出当成当前模型。模型与额度不进回调。',
    '5. 接管只能 bac handover。pane id 拒绝 planned、pending、unknown、fake、placeholder，以及 herdr_space / herdr_tab。',
    '6. 回调 POST /v1/callbacks/bac。source 必须是 bot-as-collie，version 必须是整数 1。去重键是 event_id。',
    '7. realE2E 保持 false。fixture 和脚本注入的回调不是端到端。',
    '',
    JSON.stringify({ profile: BAC_V1.id, launchKinds: BAC_V1.launchKinds, runtimeImplemented: true, realE2E: false }),
  ]
  process.stdout.write(`${lines.join('\n')}\n`)
  return 0
}

function quotaFromEnv() {
  const file = process.env.SUPERBOT_QUOTA_FILE
  if (!file) return undefined
  return fixedQuota(configQuota(fs.readFileSync(file, 'utf8'), new Date().toISOString()))
}

function modelFromEnv() {
  const file = process.env.SUPERBOT_MODEL_FILE
  if (!file) return undefined
  const parsed = JSON.parse(fs.readFileSync(file, 'utf8')) as { model?: unknown; observedAt?: unknown; freshUntil?: unknown }
  if (typeof parsed.model !== 'string' || !parsed.model) throw new Error('config model needs a model string')
  return {
    status: 'known' as const,
    origin: 'config' as const,
    value: parsed.model,
    source: 'config:operator',
    observedAt: typeof parsed.observedAt === 'string' ? parsed.observedAt : new Date().toISOString(),
    freshUntil: typeof parsed.freshUntil === 'string' ? parsed.freshUntil : undefined,
  }
}

function workflowFlag(value: string | undefined): WorkflowKind | undefined {
  if (!value) return undefined
  if (!isWorkflowKind(value)) throw new Error('workflow 只能是 feature、bugfix、verify')
  return value
}

function flag(argv: string[], name: string): boolean {
  return argv.includes(name)
}

function flagValue(argv: string[], name: string): string | undefined {
  const index = argv.indexOf(name)
  return index >= 0 ? argv[index + 1] : undefined
}

function required(argv: string[], name: string): string {
  const value = flagValue(argv, name)
  if (!value) throw new Error(`缺少 ${name}`)
  return value
}

const entry = process.argv[1]
if (entry && fs.existsSync(entry) && fs.realpathSync(entry) === fileURLToPath(import.meta.url)) {
  main(process.argv.slice(2)).then(
    (code) => process.exit(code),
    (error: unknown) => {
      process.stderr.write(`${error instanceof Error ? error.message : String(error)}\n`)
      process.exit(1)
    },
  )
}
