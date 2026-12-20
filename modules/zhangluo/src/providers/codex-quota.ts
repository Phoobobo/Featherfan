import { spawn } from 'node:child_process'
import { sanitizedChildEnv } from '../child-env.js'
import type { QuotaValue } from '../core/model.js'
import type { RawObservation } from '../observe.js'

/**
 * Documented Codex app-server method. No params: that avoids the Luna Reserve experiment.
 * https://github.com/openai/codex/blob/main/codex-rs/app-server-protocol/src/protocol/v2/account.rs
 * usedPercent is not a remaining balance, and normalModelSlug is not the hc session model.
 */
export const CODEX_RATE_LIMITS_METHOD = 'account/rateLimits/read'

export interface CodexIo {
  send(line: string): void
  next(): Promise<string | undefined>
  close(): void
}

export async function readCodexRateLimits(io: CodexIo, nowIso: string): Promise<RawObservation<QuotaValue>> {
  try {
    io.send(JSON.stringify({
      id: 1,
      method: 'initialize',
      params: { clientInfo: { name: 'super-bot', version: '0.1.0' } },
    }))
    const init = await waitForId(io, 1)
    if (!init || init.error) return unavailable(nowIso, 'codex-app-server-initialize')
    io.send(JSON.stringify({ method: 'initialized' }))
    io.send(JSON.stringify({ id: 2, method: CODEX_RATE_LIMITS_METHOD }))
    const reply = await waitForId(io, 2)
    if (!reply) return unavailable(nowIso, 'codex-app-server-silent')
    if (reply.error) return unavailable(nowIso, 'codex-rate-limits-unavailable')
    const primary = reply.result?.rateLimits?.primary
    const used = primary?.usedPercent
    if (typeof used !== 'number' || !Number.isFinite(used)) return unavailable(nowIso, 'codex-rate-limits-unparsed')
    const resets = typeof primary?.resetsAt === 'number' ? new Date(primary.resetsAt * 1000).toISOString() : undefined
    return {
      status: 'known',
      origin: 'observed',
      source: 'observed:codex-app-server',
      observedAt: nowIso,
      freshUntil: resets,
      value: { usedPercent: used, resetsAt: resets },
    }
  } catch {
    return unavailable(nowIso, 'codex-app-server-error')
  } finally {
    io.close()
  }
}

export function spawnCodexAppServer(bin = 'codex', timeoutMs = 10_000): CodexIo & { done: Promise<void> } {
  const child = spawn(bin, ['app-server'], {
    shell: false,
    stdio: ['pipe', 'pipe', 'ignore'],
    env: sanitizedChildEnv(),
  })
  let buffer = ''
  let closed = false
  const queue: string[] = []
  let waiter: ((line: string | undefined) => void) | undefined
  let killTimer: ReturnType<typeof setTimeout> | undefined
  const wakeClosed = () => {
    closed = true
    if (waiter) {
      const resume = waiter
      waiter = undefined
      resume(undefined)
    }
  }
  const push = (line: string) => {
    if (closed) return
    if (waiter) {
      const resume = waiter
      waiter = undefined
      resume(line)
    } else queue.push(line)
  }
  const stop = () => {
    wakeClosed()
    clearTimeout(timeout)
    try {
      child.stdin.end()
    } catch {
      /* ignore */
    }
    try {
      child.kill('SIGTERM')
    } catch {
      /* ignore */
    }
    if (!killTimer) {
      killTimer = setTimeout(() => {
        try {
          child.kill('SIGKILL')
        } catch {
          /* already exited */
        }
      }, 2_000)
      killTimer.unref()
    }
  }
  const timeout = setTimeout(stop, timeoutMs)
  timeout.unref()
  child.stdin.on('error', () => {
    wakeClosed()
  })
  child.stdout.setEncoding('utf8')
  child.stdout.on('data', (chunk: string) => {
    buffer += chunk
    const parts = buffer.split('\n')
    buffer = parts.pop() ?? ''
    for (const part of parts) if (part.trim()) push(part)
  })
  const done = new Promise<void>((resolve) => {
    const onEnd = () => {
      clearTimeout(timeout)
      if (killTimer) clearTimeout(killTimer)
      wakeClosed()
      resolve()
    }
    child.on('close', onEnd)
    child.on('error', onEnd)
  })
  return {
    send(line: string) {
      if (closed || child.stdin.destroyed) return
      child.stdin.write(`${line}\n`)
    },
    next() {
      const queued = queue.shift()
      if (queued !== undefined) return Promise.resolve(queued)
      if (closed) return Promise.resolve(undefined)
      return new Promise((resolve) => {
        waiter = resolve
      })
    },
    close() {
      stop()
    },
    done,
  }
}

function unavailable(nowIso: string, source: string): RawObservation<QuotaValue> {
  return { status: 'unknown', origin: 'unknown', source, observedAt: nowIso }
}

async function waitForId(io: CodexIo, id: number): Promise<CodexReply | undefined> {
  for (let i = 0; i < 20; i += 1) {
    const line = await io.next()
    if (!line) return undefined
    const parsed = JSON.parse(line) as CodexReply
    if (parsed.id === id) return parsed
  }
  return undefined
}

interface CodexReply {
  id?: number
  error?: { message?: string }
  result?: { rateLimits?: { primary?: { usedPercent?: number; resetsAt?: number } | null } }
}
