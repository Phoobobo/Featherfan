import { execFile } from 'node:child_process'
import { promisify } from 'node:util'
import { UserError } from '../core/errors.js'

const backendNames = ['rex', 'hc', 'herdr'] as const
const processStates = ['idle', 'done', 'working', 'blocked', 'error', 'unknown'] as const
// These codes cannot escape a write attempt. Generic backend errors can.
const prewriteRefusals = new Map([
  ['invalid_config', 'Chuanmen could not load a valid pane configuration'],
  ['unknown_target', 'The requested alias is missing from the Chuanmen pane configuration'],
  ['target_unavailable', 'Chuanmen could not confirm the requested live pane'],
  ['target_not_ready', 'The configured worker is unavailable to receive a prompt'],
  ['target_changed', 'The target no longer resolves to the assigned pane'],
  ['unsafe_prompt', 'Chuanmen refused the prompt before sending it'],
  ['agent_mismatch', 'Chuanmen could not confirm the configured worker is in the pane'],
  ['self_target', 'Chuanmen refused to send into its own pane'],
])

export interface Destination {
  backend: typeof backendNames[number]
  pane_id: string
}

export interface TargetStatus extends Destination {
  state: typeof processStates[number]
  ready: boolean
}

export interface Chuanmen {
  status(target: string, expect?: Destination): Promise<TargetStatus>
  send(target: string, prompt: string, expect: Destination): Promise<Destination>
  read(target: string, expect: Destination): Promise<Destination & { text: string }>
}

const run = promisify(execFile)

/** A Chuanmen refusal whose documented code guarantees no terminal write. */
export class ChuanmenRefusal extends UserError {}

export function chuanmenCli(bin: string): Chuanmen {
  async function invoke(target: string, operation: string, args: string[], expect?: Destination): Promise<Destination & Record<string, unknown>> {
    let stdout: string
    try {
      const env = { ...process.env }
      delete env.FEATHERFAN_BRIDGE_TOKEN
      delete env.SUPERBOT_TOKEN
      const pin = expect ? ['--expect-backend', expect.backend, '--expect-pane', expect.pane_id] : []
      const output = await run(bin, [operation, target, ...args, ...pin], {
        encoding: 'utf8',
        timeout: 90_000,
        maxBuffer: 2 * 1024 * 1024,
        env,
      })
      stdout = output.stdout
    } catch (error) {
      const refusal = definitiveRefusal(error, target)
      if (refusal) throw refusal
      throw new UserError('transport-failed', `Chuanmen ${operation} did not return a successful response`)
    }
    let output: unknown
    try {
      output = JSON.parse(stdout)
    } catch {
      throw new UserError('transport-response', `Chuanmen ${operation} did not return JSON`)
    }
    const value = output as (Destination & Record<string, unknown>) | null
    if (
      !value || value.ok !== true || value.target !== target
      || !backendNames.includes(value.backend) || typeof value.pane_id !== 'string' || !value.pane_id
    ) {
      throw new UserError('transport-response', `Chuanmen ${operation} returned an invalid destination`)
    }
    return value
  }

  return {
    async status(target, expect) {
      const { backend, pane_id, state, ready } = await invoke(target, 'status', [], expect)
      if (typeof ready !== 'boolean' || !processStates.includes(state as TargetStatus['state'])) {
        throw new UserError('transport-response', 'Chuanmen status returned an invalid process state')
      }
      return { backend, pane_id, state: state as TargetStatus['state'], ready }
    },
    async send(target, prompt, expect) {
      const { backend, pane_id } = await invoke(target, 'send', [prompt], expect)
      return { backend, pane_id }
    },
    async read(target, expect) {
      const { backend, pane_id, text } = await invoke(target, 'read', ['--lines', '200'], expect)
      if (typeof text !== 'string') throw new UserError('transport-response', 'Chuanmen read returned invalid text')
      return { backend, pane_id, text }
    },
  }
}

function definitiveRefusal(error: unknown, target: string): ChuanmenRefusal | undefined {
  if (!error || typeof error !== 'object') return undefined
  const result = error as { code?: unknown; killed?: unknown; signal?: unknown; stdout?: unknown }
  if (result.code !== 1 || result.killed || result.signal || typeof result.stdout !== 'string') return undefined
  try {
    const parsed = JSON.parse(result.stdout) as { ok?: unknown; target?: unknown; error?: { code?: unknown } } | null
    if (parsed?.ok !== false || parsed.target !== target || typeof parsed.error?.code !== 'string') return undefined
    const message = prewriteRefusals.get(parsed.error.code)
    return message ? new ChuanmenRefusal(parsed.error.code, message) : undefined
  } catch {
    return undefined
  }
}
