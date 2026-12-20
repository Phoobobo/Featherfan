import { spawn } from 'node:child_process'
import { sanitizedChildEnv } from '../child-env.js'
import type { QuotaValue } from '../core/model.js'
import type { RawObservation } from '../observe.js'

export interface CommandResult {
  code: number | null
  stdout: string
  stderr: string
}

/** `grok usage --json` is not a balance API. Exit 1 means unavailable, not zero. */
export function interpretGrokUsage(result: CommandResult, nowIso: string): RawObservation<QuotaValue> {
  if (result.code !== 0) {
    return { status: 'unknown', origin: 'unknown', source: 'grok-usage-unavailable', observedAt: nowIso }
  }
  return { status: 'unknown', origin: 'unknown', source: 'grok-usage-unparsed', observedAt: nowIso }
}

const MAX_GROK_OUTPUT_BYTES = 512 * 1024

export function runGrokUsage(bin = 'grok'): Promise<CommandResult> {
  return new Promise((resolve) => {
    const child = spawn(bin, ['usage', '--json'], {
      shell: false,
      stdio: ['ignore', 'pipe', 'pipe'],
      env: sanitizedChildEnv(),
    })
    let stdout = ''
    let stderr = ''
    let settled = false
    let killTimer: ReturnType<typeof setTimeout> | undefined
    const finish = (result: CommandResult) => {
      if (settled) return
      settled = true
      clearTimeout(timer)
      if (killTimer) clearTimeout(killTimer)
      resolve(result)
    }
    const terminate = () => {
      child.kill('SIGTERM')
      killTimer = setTimeout(() => {
        try {
          child.kill('SIGKILL')
        } catch {
          /* already exited */
        }
      }, 2_000)
      killTimer.unref()
    }
    child.stdout.setEncoding('utf8')
    child.stderr.setEncoding('utf8')
    child.stdout.on('data', (chunk: string) => {
      if (Buffer.byteLength(stdout, 'utf8') + Buffer.byteLength(chunk, 'utf8') > MAX_GROK_OUTPUT_BYTES) {
        terminate()
        finish({ code: null, stdout: '', stderr: 'grok-usage-output-too-large' })
        return
      }
      stdout += chunk
    })
    child.stderr.on('data', (chunk: string) => {
      if (Buffer.byteLength(stderr, 'utf8') + Buffer.byteLength(chunk, 'utf8') <= MAX_GROK_OUTPUT_BYTES) {
        stderr += chunk
      }
    })
    const timer = setTimeout(() => {
      terminate()
      finish({ code: null, stdout, stderr })
    }, 5_000)
    child.on('error', () => {
      finish({ code: null, stdout, stderr: 'grok-cli-missing' })
    })
    child.on('close', (code) => {
      finish({ code, stdout, stderr })
    })
  })
}

export async function grokQuota(nowIso: string, run: () => Promise<CommandResult> = () => runGrokUsage()): Promise<RawObservation<QuotaValue>> {
  const result = await run()
  if (result.stderr === 'grok-cli-missing') {
    return { status: 'unknown', origin: 'unknown', source: 'grok-cli-missing', observedAt: nowIso }
  }
  return interpretGrokUsage(result, nowIso)
}
