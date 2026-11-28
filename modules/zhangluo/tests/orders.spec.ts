import fs from 'node:fs'
import path from 'node:path'
import { describe, expect, it } from 'vitest'
import { startHttp } from '../src/http.js'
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
  fs.writeFileSync(bin, `#!${process.execPath}
const fs = require('node:fs')
const [command, target, ...args] = process.argv.slice(2)
const backend = target === 'alpha' ? 'rex' : 'herdr'
const pane_id = target === 'alpha' ? 'pane-alpha' : 'w1:p1'
const response = { ok: true, target, backend, pane_id }
if (command !== 'status' || args.length) {
  if (args[args.indexOf('--expect-backend') + 1] !== backend || args[args.indexOf('--expect-pane') + 1] !== pane_id) {
    process.exit(1)
  }
}
if (command === 'status') {
  response.state = fs.readFileSync(${JSON.stringify(stateFile)}, 'utf8')
  response.ready = response.state === 'idle'
}
if (command === 'send') {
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
})
