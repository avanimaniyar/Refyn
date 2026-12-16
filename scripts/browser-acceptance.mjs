import assert from 'node:assert/strict'
import { spawn } from 'node:child_process'
import { mkdir, writeFile } from 'node:fs/promises'
import { join, resolve } from 'node:path'
import { setTimeout as delay } from 'node:timers/promises'

const home = process.env.REFYN_ACCEPTANCE_URL ?? 'http://127.0.0.1:5185/'
if (new URL(home).hostname !== '127.0.0.1') throw new Error('Use an isolated local Refyn server.')
const output = resolve(process.env.REFYN_ACCEPTANCE_OUTPUT ?? 'runtime/milestone-13c')
const port = Number(process.env.REFYN_CHROME_DEBUG_PORT ?? 9356)
await mkdir(output, { recursive: true })
const tlsPin = process.env.REFYN_ACCEPTANCE_TLS_PIN
const chrome = spawn(process.env.REFYN_CHROME ?? 'C:/Program Files/Google/Chrome/Application/chrome.exe', [
  ...(tlsPin ? ['--ignore-certificate-errors-spki-list=' + tlsPin] : []),
  '--headless', '--no-first-run', '--disable-gpu', `--remote-debugging-port=${port}`,
  `--user-data-dir=${join(output, 'chrome-profile')}`, 'about:blank',
], { stdio: 'ignore', windowsHide: true })
let socket
let spawnError
chrome.on('error', error => { spawnError = error })

try {
  let targets
  for (let retry = 0; retry < 60; retry++) {
    if (spawnError) throw spawnError
    try {
      targets = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json()
      if (targets.some(target => target.type === 'page')) break
    } catch { /* wait for Chrome */ }
    await delay(250)
  }
  const page = targets?.find(target => target.type === 'page')
  if (!page) throw new Error('Chrome debugging endpoint did not start.')
  socket = new WebSocket(page.webSocketDebuggerUrl)
  await new Promise((resolve, reject) => {
    socket.addEventListener('open', resolve, { once: true })
    socket.addEventListener('error', reject, { once: true })
  })
  let id = 0
  const pending = new Map()
  socket.addEventListener('message', event => {
    const packet = JSON.parse(event.data)
    const callback = pending.get(packet.id)
    if (callback) {
      pending.delete(packet.id)
      callback(packet)
    }
  })
  function call(method, params = {}) {
    const request = ++id
    return new Promise((resolve, reject) => {
      const timeout = setTimeout(() => {
        pending.delete(request)
        reject(new Error(method + ' timed out'))
      }, 20000)
      pending.set(request, ({ result, error }) => {
        clearTimeout(timeout)
        if (error) reject(new Error(error.message))
        else resolve(result)
      })
      socket.send(JSON.stringify({ id: request, method, params }))
    })
  }
  async function evaluate(expression) {
    const result = await call('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true, userGesture: true })
    if (result.exceptionDetails) throw new Error(result.exceptionDetails.exception?.description)
    return result.result.value
  }
  async function waitFor(expression) {
    for (let retry = 0; retry < 100; retry++) {
      try { if (await evaluate(expression)) return } catch { /* navigation in progress */ }
      await delay(100)
    }
    console.error(await evaluate('document.body.innerText'))
    throw new Error('Timed out waiting for ' + expression)
  }

  await call('Page.enable')
  await call('Network.enable')
  const text = value => waitFor('document.body.innerText.includes(' + JSON.stringify(value) + ')')
  const byName = name => '([...document.querySelectorAll("button,a")].find(el => el.getClientRects().length && (el.getAttribute("aria-label") ?? el.textContent.trim()) === ' + JSON.stringify(name) + '))'
  async function key(name, code, shift = false) {
    const params = {key: name, code: name === ' ' ? 'Space' : name, windowsVirtualKeyCode: code, modifiers: shift ? 8 : 0}
    await call('Input.dispatchKeyEvent', {type: 'keyDown', ...params, text: name === 'Enter' ? '\r' : name === ' ' ? ' ' : undefined})
    await call('Input.dispatchKeyEvent', {type: 'keyUp', ...params})
  }
  async function activate(name) {
    const tag = await evaluate('(() => {const control = ' + byName(name) + '; if (!control || control.disabled) throw Error("Unavailable control"); control.focus(); return control.tagName})()')
    if (tag === 'BUTTON') await key(' ', 32)
    else await key('Enter', 13)
  }
  const current = () => evaluate('fetch("/api/v1/sessions/current").then(r => r.json())')
  const setMethod = value => evaluate('(() => {const s=[...document.querySelectorAll(".transform-form label")].find(l=>l.firstChild.textContent.trim()==="Method").querySelector("select"); Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype,"value").set.call(s,' + JSON.stringify(value) + '); s.dispatchEvent(new Event("change",{bubbles:true}));})()')
  const screenshot = async name => {
    const {data} = await call('Page.captureScreenshot', {fromSurface: true})
    await writeFile(join(output, name + '.png'), Buffer.from(data, 'base64'))
  }

  const routesOnly = process.argv.includes('--hosted-routes')
  if (routesOnly) {
    const routes = {
      overview: 'Overview', 'data-explorer': 'Data Explorer', 'data-quality': 'Data Quality',
      clean: 'Clean', transform: 'Transform', pipelines: 'Pipelines',
      'ml-readiness': 'ML Readiness', comparison: 'Dataset Comparison', analytics: 'Analytics', history: 'History', export: 'Export',
    }
    for (const [slug, title] of Object.entries(routes)) {
      const url = new URL(`/workspace/${slug}`, home)
      const rendered = `location.pathname === ${JSON.stringify(url.pathname)}
        && !!document.querySelector('meta[name="refyn-hosted"]')
        && document.querySelector('main h1')?.textContent === ${JSON.stringify(title)}
        && document.body.innerText.includes('No dataset loaded')`
      await call('Page.navigate', {url: url.href})
      await waitFor(rendered)
      await evaluate('window.refynBeforeReload = true')
      await call('Page.reload', {ignoreCache: true})
      await waitFor(`!window.refynBeforeReload && (${rendered})`)
    }
    console.log('Hosted browser navigation and refresh passed for all hosted workspace routes.')
  }

  const results = []
  const scenarios = routesOnly ? [] : [['Retail sales', 1366, 768], ['Customer records', 390, 844]]
  if (!routesOnly && process.argv.includes('--decision')) scenarios.unshift(['Housing prices', 1440, 900])
  for (const [sample, width, height] of scenarios) {
    await call('Emulation.setDeviceMetricsOverride', {width, height, deviceScaleFactor: 1, mobile: false})
    await call('Network.clearBrowserCookies')
    await call('Page.navigate', {url: home})
    await text('Workspace connected')
    await key('Tab', 9)
    assert(await evaluate('document.activeElement.matches(":focus-visible")'))
    await activate('Temporary workspace & privacy')
    await waitFor('!!document.querySelector("[role=dialog]")')
    assert(await evaluate('document.querySelector("[role=dialog]").contains(document.activeElement)'))
    await key('Escape', 27)
    await waitFor('!document.querySelector("[role=dialog]")')
    await waitFor('document.activeElement.textContent.trim() === "Temporary workspace & privacy"')
    await activate('Preview ' + sample)
    await activate('Preview dataset')
    await waitFor('!!document.querySelector(".preview-table tbody tr")')
    if (process.argv.includes('--foundation')) {
      const suggestion = '[...document.querySelectorAll("summary")].find(s=>s.textContent.includes("Suggested "))'
      await waitFor('!!' + suggestion)
      await evaluate('(() => {const s=' + suggestion + ';s.click();s.scrollIntoView({block:"center"})})()')
      await text('parse coverage')
      await delay(400)
      await screenshot('type-evidence-' + width)
    }
    await activate('Confirm import')
    await waitFor('!!document.querySelector(".profile-metrics dd")')
    const original = (await current()).dataset
    assert.equal(original.active_version.number, 'V01')
    await activate('Data Quality')
    await waitFor('!!document.querySelector(".quality-workspace table tbody tr")')

    if (sample === 'Housing prices') {
      const tab = async name => {
        await waitFor('!!' + byName(name))
        await activate(name)
        await delay(250)
      }
      await activate('Analytics')
      await text('Robust statistics')
      await tab('Insights')
      await text('Pearson correlation changes')
      await screenshot('housing-insights')
      await tab('Sensitivity')
      await text('Outlier-sensitive relationship')
      await screenshot('housing-sensitivity')
      assert.equal((await current()).dataset.active_version.id, original.active_version.id)
      await tab('Relationships')
      await text('Pairwise relationships')
      await waitFor('!!document.querySelector(".analytics-correlation-table")')
      await evaluate('document.querySelector(".analytics-correlation-table")?.scrollIntoView({block:"center"})')
      await delay(900)
      await screenshot('housing-relationships')
      await tab('Missingness')
      await text('Gaps per row')
      await evaluate('document.querySelector(".analytics-tabs").scrollIntoView()')
      await screenshot('housing-missingness')
      await activate('Edit analytical policy')
      await text('Count empty text as missing')
      await evaluate('(() => {const t=document.querySelector("textarea"); Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype,"value").set.call(t,"H0001");t.dispatchEvent(new Event("input",{bubbles:true}))})()')
      await activate('Generate preview')
      await text('Statistical impact')
      await evaluate('(()=>{const d=document.querySelector(".impact-panel");d.open=true;d.scrollIntoView({block:"center"})})()')
      await delay(350)
      await screenshot('policy-impact')
      await activate('Apply operation')
      await text('Operation applied. V02 is active.')
      await activate('Analytics')
      await tab('Missingness')
      await text('Gaps per row')
      await waitFor('document.body.innerText.includes("property_id")')
      const active = (await current()).dataset
      const profile = await evaluate('fetch("/api/v1/datasets/'+active.id+'/profile?version_id='+active.active_version.id+'").then(r=>r.json())')
      assert.equal(profile.policy_missing_cells, 2)
      await screenshot('policy-applied')
    } else if (sample === 'Customer records') {
      const treatment = 'document.querySelector(\'.quality-recommendation-links a[href*="operation=fill_missing"]\')'
      await waitFor('!!' + treatment)
      await evaluate('(() => {const a=' + treatment + ';a.closest("details").open=true;a.focus()})()')
      await key('Enter', 13)
      await waitFor('location.pathname.endsWith("/clean") && !!document.querySelector(".transform-form button[type=submit]:disabled")')
      await evaluate('(() => {const s=[...document.querySelectorAll(".transform-form label")].find(l=>l.firstChild.textContent.trim()==="Target column").querySelector("select"); const option=[...s.options].find(o=>o.label==="annual_spend"); Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype,"value").set.call(s,option.value);s.dispatchEvent(new Event("change",{bubbles:true}));})()')
      await setMethod('median')
      await activate('Generate preview')
      await waitFor('!!document.querySelector(".review-action-bar")')
      await screenshot('narrow-clean-preview')
      await activate('Discard preview')
      await text('Preview discarded')
      assert.equal((await current()).dataset.active_version.id, original.active_version.id)
      await activate('Generate preview')
      await waitFor('!!document.querySelector(".review-action-bar button:not(:disabled)")')
      await activate('Apply operation')
      await text('Operation applied. V02 is active.')
      await activate('Analytics')
      await waitFor('!!document.querySelector(".analytics-numerical-table tbody tr")')
      await waitFor('document.querySelector(".analytics-version")?.textContent.includes("V02")')
      await activate('Undo')
      await waitFor('document.querySelector(".analytics-version")?.textContent.includes("V01")')
      await activate('Redo')
      await waitFor('document.querySelector(".analytics-version")?.textContent.includes("V02")')
      await screenshot('narrow-analytics-after-redo')
    } else {
      await screenshot('desktop-quality')
    }

    await activate('Export')
    await waitFor('!!document.querySelector(".export-version select")')
    const dataset = (await current()).dataset
    const report = await evaluate('fetch("/api/v1/datasets/' + dataset.id + '/exports/quality-report?version_id=' + dataset.active_version.id + '").then(async r=>({status:r.status, disposition:r.headers.get("content-disposition"), html:(await r.text()).startsWith("<!doctype html>")}))')
    assert(report.status === 200 && report.html && report.disposition.startsWith('attachment'))
    assert(await evaluate('document.documentElement.scrollWidth <= innerWidth'))
    await activate('End workspace')
    await waitFor('!!document.querySelector("[role=dialog]")')
    await key('Escape', 27)
    await waitFor('!document.querySelector("[role=dialog]")')
    assert((await current()).dataset)
    await activate('End workspace')
    await waitFor('!!document.querySelector("[role=dialog]")')
    const confirmation = await evaluate('document.querySelector("[role=dialog] button.button--primary")?.textContent.trim()')
    await evaluate('document.querySelector("[role=dialog] button.button--primary").focus()')
    await key(' ', 32)
    await waitFor('fetch("/api/v1/sessions/current").then(r=>r.json()).then(body=>!body.dataset)')
    results.push({sample, viewport: [width, height], active: dataset.active_version.number, report: report.status,
      keyboard: {focusVisible: true, dialogEscape: true, focusRestored: true, termination: confirmation}})
  }
  if (!routesOnly) await writeFile(join(output, 'browser-results.json'), JSON.stringify(results, null, 2) + '\n')
  if (!routesOnly) console.log('Browser acceptance passed on desktop and narrow viewports')
} finally {
  socket?.close()
  chrome.kill()
}

