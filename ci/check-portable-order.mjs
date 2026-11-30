import assert from 'node:assert/strict'
import { execFile } from 'node:child_process'
import { promisify } from 'node:util'
import { pathToFileURL } from 'node:url'
import { join } from 'node:path'

const [bundle, entry, stateDir, action] = process.argv.slice(2)
assert(['create', 'show'].includes(action))
const dist = join(bundle, 'app', 'zhangluo', 'dist')
const { Runtime } = await import(pathToFileURL(join(dist, 'runtime.js')))
const { startHttp } = await import(pathToFileURL(join(dist, 'http.js')))
const target = 'ff-portable'
const id = 'ff-portable-upgrade'
const plan = 'Keep this plan and its revision through the upgrade.'
const runtime = new Runtime({ dir: stateDir, adapter: 'fake', orders: { targets: [target] } })
try {
  const server = await startHttp(runtime, 0)
  try {
    const ff = async (...args) => {
      const { stdout } = await promisify(execFile)(entry, args, {
        env: { ...process.env, FEATHERFAN_ZHANGLUO_URL: server.url }, timeout: 20000,
      })
      return JSON.parse(stdout).order
    }
    if (action === 'create') {
      const draft = await ff('order', target, 'Check normal portable upgrade', '--id', id)
      await ff('plan', id, plan, '--revision', String(draft.revision))
    }
    const order = await ff('show', id)
    assert.equal(order.id, id)
    assert.equal(order.target, target)
    assert.equal(order.revision, 1)
    assert.equal(order.state, 'planned')
    assert.equal(order.plan, plan)
    console.log(`${action}: ${order.id} revision=${order.revision} state=${order.state}`)
  } finally {
    await server.close()
  }
} finally {
  runtime.close()
}
