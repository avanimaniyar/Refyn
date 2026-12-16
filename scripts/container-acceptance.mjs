import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { createHash, X509Certificate } from 'node:crypto'
import { once } from 'node:events'
import { readFileSync } from 'node:fs'
import { request } from 'node:http'
import { createServer } from 'node:https'

const [certificatePath, keyPath, output] = process.argv.slice(2)
assert(certificatePath && keyPath && output, 'Supply the local TLS certificate, key and output directory.')
const cert = readFileSync(certificatePath)
const key = readFileSync(keyPath)
const spki = new X509Certificate(cert).publicKey.export({ type: 'spki', format: 'der' })
const pin = createHash('sha256').update(spki).digest('base64')
const origin = 'https://127.0.0.1:8443'
const api = '/api/v1'
let serverErrors = 0

// Model Render TLS termination on loopback while preserving the public Host and Origin.
const proxy = createServer({ cert, key }, (incoming, outgoing) => {
  const upstream = request({
    hostname: '127.0.0.1',
    port: 8314,
    path: incoming.url,
    method: incoming.method,
    headers: { ...incoming.headers, connection: 'close' },
  }, response => {
    if (response.statusCode >= 500) serverErrors++
    outgoing.writeHead(response.statusCode, response.headers)
    response.pipe(outgoing)
  })
  upstream.on('error', () => {
    if (outgoing.destroyed) return
    serverErrors++
    outgoing.writeHead(502).end()
  })
  outgoing.on('close', () => upstream.destroy())
  incoming.pipe(upstream)
})

async function call(path, { status = 200, method = 'GET', cookie, json, file, headers = {} } = {}) {
  const requestHeaders = { ...headers }
  if (cookie) requestHeaders.Cookie = cookie
  if (method !== 'GET') {
    requestHeaders.Origin ??= origin
    requestHeaders['X-Refyn-Import'] = '1'
  }
  let body
  if (file) {
    const [name, contents] = file
    body = new FormData()
    body.append('file', new Blob([contents]), name)
  } else if (json) {
    requestHeaders['Content-Type'] = 'application/json'
    body = JSON.stringify(json)
  }
  const response = await fetch(origin + path, {
    method, headers: requestHeaders, body, redirect: 'manual', signal: AbortSignal.timeout(45_000),
  })
  assert.equal(response.status, status, method + ' ' + path)
  const data = response.status === 204 ? null : (response.headers.get('content-type') ?? '').startsWith('application/json')
    ? await response.json()
    : await response.text()
  return { data, headers: response.headers }
}

async function session() {
  const { headers } = await call(api + '/sessions', { method: 'POST' })
  const cookie = headers.get('set-cookie')
  assert.match(cookie, /^refyn_import=/)
  for (const attribute of [/; Secure\b/i, /; HttpOnly\b/i, /; SameSite=strict\b/i, /; Path=\/api\/v1\b/i]) {
    assert.match(cookie, attribute)
  }
  return cookie.split(';', 1)[0]
}

async function importDataset(cookie, file, add = false) {
  const { data: preview } = await call(api + '/datasets/import/preview', {
    method: 'POST', cookie, file,
  })
  const { data } = await call(api + '/datasets/import/confirm', {
    method: 'POST', cookie,
    json: { staged_import_id: preview.staged_import_id, revision: preview.revision, replace: false, add },
  })
  return data
}

async function browserAcceptance(mode, ...args) {
  const child = spawn(process.execPath, ['scripts/browser-acceptance.mjs', ...args], {
    stdio: 'inherit',
    env: {
      ...process.env,
      REFYN_ACCEPTANCE_URL: origin + '/',
      REFYN_ACCEPTANCE_OUTPUT: output + '/' + mode,
      REFYN_CHROME_DEBUG_PORT: mode === 'routes' ? '9357' : '9358',
      REFYN_ACCEPTANCE_TLS_PIN: pin,
    },
  })
  const [status, signal] = await once(child, 'exit')
  assert.equal(status, 0, 'Browser acceptance ' + mode + ' failed' + (signal ? ' (' + signal + ')' : ''))
}

proxy.listen(8443, '127.0.0.1')
await once(proxy, 'listening')
try {
  assert.deepEqual((await call(api + '/health')).data, { status: 'ok' })
  const { data: page } = await call('/')
  assert.match(page, /name="refyn-hosted"/)
  const asset = page.match(/src="(\/assets\/[^"]+\.js)"/)?.[1]
  assert(asset, 'Production entry bundle missing')
  await call(asset)
  assert.deepEqual((await call(api + '/missing', { status: 404 })).data, { detail: 'Not Found' })
  await call('/assets/missing.js', { status: 404 })
  await call('/openapi.json', { status: 404 })
  const hostRejection = request({
    hostname: '127.0.0.1', port: 8314, path: api + '/health',
    headers: { Host: 'untrusted.test', 'X-Forwarded-Host': '127.0.0.1' },
  })
  hostRejection.end()
  const [blocked] = await once(hostRejection, 'response')
  blocked.resume()
  assert.equal(blocked.statusCode, 400)
  await call(api + '/sessions', {
    method: 'POST', status: 403, headers: { Origin: 'https://untrusted.test' },
  })

  await browserAcceptance('routes', '--hosted-routes')
  await browserAcceptance('lifecycle', '--decision')
  await call('/workspace/sql', { status: 404 })
  for (const action of ['schema', 'run', 'cancel']) {
    await call(api + '/sql/' + action, { method: 'POST', json: {}, status: 404 })
  }

  const first = await session()
  const second = await session()
  assert.notEqual(first, second)
  const capacity = await call(api + '/sessions', { method: 'POST', status: 429 })
  assert.equal(capacity.data.error.code, 'SESSION_LIMIT')

  const names = Array.from({ length: 20 }, (_, column) => 'c' + column)
  const rows = Array.from({ length: 25_000 }, (_, row) => names.map((_, col) => (row + col) % 1000).join(','))
  const large = await importDataset(first, ['synthetic.csv', [names.join(','), ...rows].join('\n') + '\n'])
  const small = await importDataset(second, ['synthetic.json', '[{"amount":1},{"amount":null}]'])
  for (const [dataset, owner, stranger, count] of [[large, first, second, 25_000], [small, second, first, 2]]) {
    const route = api + '/datasets/' + dataset.id
    const version = '?version_id=' + dataset.active_version.id
    const { data: current } = await call(api + '/sessions/current', { cookie: owner })
    assert.equal(current.dataset.id, dataset.id)
    await call(route + '/profile' + version, { cookie: owner })
    const { data: quality } = await call(route + '/quality' + version, { cookie: owner })
    assert.equal(quality.missing_cells, count === 2 ? 1 : 0)
    const { data: analytics } = await call(route + '/analytics/summary' + version, { cookie: owner })
    assert.equal(analytics.total_rows, count)
    const exported = await call(route + '/exports/data' + version + '&format=csv', { cookie: owner })
    assert.equal(exported.data.trimEnd().split('\n').length, count + 1)
    await call(route + '/profile' + version, { cookie: stranger, status: 404 })
  }
  const source = d => ({ dataset: d.id, version: d.active_version.id })
  const stamp = async cookie => (await call(api + '/assessments/catalog', { cookie })).data.stamp
  const post = async (cookie, path, json, status = 200) =>
    (await call(api + '/' + path, { method: 'POST', cookie, json, status })).data
  const fixture = shift => JSON.stringify(Array.from({ length: 120 }, (_, i) =>
    ({ key: i + shift, amount: i * 2 + shift, outcome: i % 3 })))
  const extra = await importDataset(first, ['extra.json', fixture(0)], true)
  const limit = await post(first, 'assessments/compare', {
    stamp: await stamp(first), left: source(large), right: source(extra), pairs: [[0, 0]], keys: [],
  }, 413)
  assert.equal(limit.error.code, 'ASSESSMENT_LIMIT')

  const a = await importDataset(second, ['a.json', fixture(0)], true)
  const b = await importDataset(second, ['b.json', fixture(1)], true)
  const config = { stamp: await stamp(second), left: source(a) }
  const readiness = await post(second, 'assessments/readiness', {
    ...config, left: source(b), task: 'regression', target: 2, features: [1],
  })
  assert.equal(readiness.report.usable, 120)
  const drift = await post(second, 'assessments/compare', {
    ...config, right: source(b), pairs: [[0, 0], [1, 1]], keys: [0],
  })
  assert.equal(drift.report.alignment.modified, 119)
  const relation = {
    left: b.id, left_version: b.active_version.id, right: a.id, right_version: a.active_version.id,
    name: 'Joined', kind: 'inner', pairs: [[0, 0]],
  }
  const join = await post(second, 'relations', relation)
  assert.equal(join.rows, 119)
  const target = { dataset_id: b.id, version_id: b.active_version.id }
  const workflow = await call(api + '/transformations/workflow?' + new URLSearchParams(target), { cookie: second })
  const recipe = workflow.data.project.recipe
  recipe.steps = [{ operation: 'rename_column', schema_version: 1, parameters: { column_id: 'amount', new_name: 'total' } }]
  const preview = await post(second, 'transformations/preview', { ...target, operation: 'pipeline', parameters: recipe })
  assert(preview.preview_id)
  await post(second, 'transformations/discard', { ...target, preview_id: preview.preview_id }, 204)
  const joined = await post(second, 'relations', { ...relation, apply: true })
  assert.equal(joined.active_version.row_count, 119)
  const rejected = await call(api + '/datasets/import/preview', {
    cookie: first, method: 'POST', file: ['oversized.csv', Buffer.alloc(5 * 1024 ** 2 + 1)], status: 413,
  })
  assert.equal(rejected.data.error.code, 'UPLOAD_LIMIT')
  await call(api + '/sessions/current', { method: 'DELETE', cookie: first, status: 204 })
  await call(api + '/sessions/current', { method: 'DELETE', cookie: second, status: 204 })
  for (const cookie of [first, second]) {
    const current = await call(api + '/sessions/current', { cookie })
    assert.equal(current.data.dataset, null)
    assert.equal(current.data.session, null)
  }
  assert.equal(serverErrors, 0, 'Unexpected upstream 5xx or connection failures')
  console.log('Container HTTP acceptance passed, including a synthetic 500,000-cell dataset.')
} finally {
  proxy.closeAllConnections()
  proxy.close()
}
