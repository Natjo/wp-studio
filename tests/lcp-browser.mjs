// Read-only lab measurement of the public homepage. Node 22+, Chrome, no site changes.
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { mkdtemp, readFile, rm, mkdir, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { setTimeout as delay } from 'node:timers/promises';

const target = new URL(process.argv[2] || 'https://wpstudio-starter-4c8ef29e.natjo.workers.dev/');
assert.equal(target.origin, 'https://wpstudio-starter-4c8ef29e.natjo.workers.dev', 'Mesure limitée au site public de test');
const folder = new URL('../.local/lcp/', import.meta.url);
await mkdir(folder, { recursive: true });
const profile = await mkdtemp(join(tmpdir(), 'wpstudio-lcp-'));
const chrome = spawn(process.env.CHROME_BIN || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', [
  '--headless=new', '--no-first-run', '--no-default-browser-check', '--disable-background-networking',
  '--disable-background-timer-throttling', '--remote-debugging-address=127.0.0.1', '--remote-debugging-port=0',
  `--user-data-dir=${profile}`, 'about:blank',
], { stdio: 'ignore' });
let spawnError; chrome.on('error', error => { spawnError = error; });
let socket;
const report = { url: target.href, measured_at: new Date().toISOString(), type: 'lab',
  observation_window_ms: 8000, browser_cache: 'cleared before each cold run; warm run immediately follows',
  edge_cache: 'not purged', connections: 'may be reused between runs', profiles: [], samples: [] };

try {
  let port;
  for (let attempt = 0; attempt < 100; attempt++) {
    if (spawnError) throw spawnError;
    try { port = (await readFile(join(profile, 'DevToolsActivePort'), 'utf8')).split('\n')[0]; break; }
    catch { await delay(100); }
  }
  assert.ok(port, 'Chrome doit démarrer');
  const targets = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
  socket = new WebSocket(targets.find(item => item.type === 'page').webSocketDebuggerUrl);
  await new Promise((resolve, reject) => {
    socket.addEventListener('open', resolve, { once: true });
    socket.addEventListener('error', reject, { once: true });
  });
  let sequence = 0; const pending = new Map(); let responses = []; let failures = [];
  socket.addEventListener('message', event => {
    const message = JSON.parse(event.data);
    if (message.method === 'Network.responseReceived') {
      const { response, type } = message.params;
      responses.push({ url: response.url, status: response.status, type,
        disk_cache: response.fromDiskCache || false, service_worker: response.fromServiceWorker || false,
        headers: Object.fromEntries(Object.entries(response.headers).map(([key, value]) => [key.toLowerCase(), value])) });
    }
    if (message.method === 'Runtime.exceptionThrown') failures.push(message.params.exceptionDetails.text);
    if (message.method === 'Network.loadingFailed' && !message.params.canceled) failures.push(message.params.errorText);
    const entry = pending.get(message.id);
    if (entry) {
      clearTimeout(entry.timer); pending.delete(message.id);
      message.error ? entry.reject(new Error(JSON.stringify(message.error))) : entry.resolve(message.result);
    }
  });
  const call = (method, params = {}) => new Promise((resolve, reject) => {
    const id = ++sequence;
    const timer = setTimeout(() => { pending.delete(id); reject(new Error('CDP timeout: ' + method)); }, 30000);
    pending.set(id, { resolve, reject, timer }); socket.send(JSON.stringify({ id, method, params }));
  });
  const evaluate = async expression => {
    const response = await call('Runtime.evaluate', { expression, returnByValue: true });
    assert.ok(!response.exceptionDetails, JSON.stringify(response.exceptionDetails)); return response.result.value;
  };
  await call('Page.enable'); await call('Runtime.enable'); await call('Network.enable');
  await call('Page.bringToFront');
  report.chrome = await call('Browser.getVersion');
  await call('Page.addScriptToEvaluateOnNewDocument', { source: `
    window.__studioLcp = [];
    new PerformanceObserver(list => {
      for (const entry of list.getEntries()) {
        const el = entry.element;
        window.__studioLcp.push({ value: entry.startTime, renderTime: entry.renderTime, loadTime: entry.loadTime,
          size: entry.size, url: entry.url, element: el ? { tag: el.tagName, id: el.id,
            classes: String(el.className?.baseVal ?? el.className ?? ''),
            text: (el.textContent || '').trim().replace(/\\s+/g, ' ').slice(0, 180),
            font: getComputedStyle(el).fontFamily, opacity: getComputedStyle(el).opacity } : null });
      }
    }).observe({ type: 'largest-contentful-paint', buffered: true });
  ` });
  for (const settings of [
    { name: 'desktop', width: 1365, height: 900, scale: 1, mobile: false, cpu: 1, latency: 0, down: -1, up: -1 },
    { name: 'mobile-simulated', width: 390, height: 844, scale: 3, mobile: true, cpu: 4, latency: 150, down: 1600000 / 8, up: 750000 / 8 },
  ]) {
    report.profiles.push(settings);
    await call('Emulation.setDeviceMetricsOverride', { width: settings.width, height: settings.height,
      deviceScaleFactor: settings.scale, mobile: settings.mobile });
    await call('Emulation.setTouchEmulationEnabled', { enabled: settings.mobile });
    await call('Emulation.setCPUThrottlingRate', { rate: settings.cpu });
    await call('Network.emulateNetworkConditions', { offline: false, latency: settings.latency,
      downloadThroughput: settings.down, uploadThroughput: settings.up, connectionType: settings.mobile ? 'cellular4g' : 'wifi' });
    for (let run = 1; run <= 3; run++) {
      for (const cache of ['cold', 'warm']) {
        await call('Page.navigate', { url: 'about:blank' }); await delay(100);
        if (cache === 'cold') await call('Network.clearBrowserCache');
        await call('Network.setCacheDisabled', { cacheDisabled: false });
        responses = []; failures = [];
        await call('Page.navigate', { url: target.href });
        const deadline = Date.now() + 45000;
        let metrics;
        while (Date.now() < deadline) {
          await delay(250);
          metrics = await evaluate(`({ ready: document.readyState, visible: document.visibilityState,
            elapsed: performance.now(), lcp: window.__studioLcp || [], fonts: document.fonts.status })`);
          if (metrics.ready === 'complete' && metrics.elapsed >= 8000 && metrics.fonts === 'loaded' && metrics.lcp.length) break;
        }
        assert.ok(metrics.lcp.length && metrics.ready === 'complete', 'LCP mesurable après chargement');
        assert.equal(metrics.visible, 'visible');
        const timing = await evaluate(`(() => {
          const nav = performance.getEntriesByType('navigation')[0];
          return { ttfb: nav.responseStart, html_end: nav.responseEnd,
            fcp: performance.getEntriesByName('first-contentful-paint')[0]?.startTime,
            resources: performance.getEntriesByType('resource').map(e => ({ url: e.name, initiator: e.initiatorType,
              start: e.startTime, end: e.responseEnd, responseStart: e.responseStart, transfer: e.transferSize,
              encoded: e.encodedBodySize, duration: e.duration })) };
        })()`);
        const main = responses.find(item => item.type === 'Document' && item.url === target.href);
        assert.equal(main?.status, 200, 'Page publique disponible');
        const sample = { profile: settings.name, cache, run, release: main.headers['x-studio-release'],
          lcp: metrics.lcp.at(-1), lcp_candidates: metrics.lcp, ...timing, responses, failures };
        report.samples.push(sample);
        assert.ok(sample.release, 'Release identifiée');
        assert.equal(sample.release, report.samples[0].release, 'Même release pour toute la comparaison');
        console.log(`${settings.name} ${cache} ${run}/3 — LCP ${Math.round(sample.lcp.value)} ms ; TTFB ${Math.round(timing.ttfb)} ms ; ${sample.lcp.element?.tag}`);
        await writeFile(new URL('report.json', folder), JSON.stringify(report, null, 2));
        if (run === 1 && cache === 'cold') {
          const screenshot = await call('Page.captureScreenshot', { format: 'png' });
          await writeFile(new URL(settings.name + '.png', folder), Buffer.from(screenshot.data, 'base64'));
        }
      }
    }
  }
  const median = values => [...values].sort((a, b) => a - b)[Math.floor(values.length / 2)];
  report.summary = report.profiles.flatMap(profile => ['cold', 'warm'].map(cache => {
    const rows = report.samples.filter(sample => sample.profile === profile.name && sample.cache === cache);
    return { profile: profile.name, cache, runs: rows.length, lcp_ms: median(rows.map(row => row.lcp.value)),
      lcp_range_ms: [Math.min(...rows.map(row => row.lcp.value)), Math.max(...rows.map(row => row.lcp.value))],
      ttfb_ms: median(rows.map(row => row.ttfb)), elements: [...new Set(rows.map(row => JSON.stringify(row.lcp.element)))] };
  }));
  await writeFile(new URL('report.json', folder), JSON.stringify(report, null, 2));
  console.log(JSON.stringify(report.summary, null, 2));
} finally {
  socket?.close();
  if (chrome.exitCode === null && !spawnError) {
    const exited = new Promise(resolve => chrome.once('exit', resolve)); chrome.kill('SIGTERM');
    await Promise.race([exited, delay(3000)]);
    if (chrome.exitCode === null) { chrome.kill('SIGKILL'); await exited; }
  }
  await rm(profile, { recursive: true, force: true });
}
