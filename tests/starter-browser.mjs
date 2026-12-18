// Real browser test of the pinned starter and its isolated import. Node 22+, no npm dependency.
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { mkdtemp, readFile, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { setTimeout as delay } from 'node:timers/promises';

const base = new URL(process.argv[2] || 'http://127.0.0.1:8890');
const remoteMode = process.argv.includes('--remote');
const staticMode = process.argv.includes('--static');
const proxyOption = process.argv.find(arg => arg.startsWith('--proxy='));
const proxy = proxyOption ? new URL(proxyOption.slice('--proxy='.length)) : null;
assert.ok(!proxy || proxy.origin === 'http://127.0.0.1:8791', 'Proxy limité au Worker local');
assert.ok(base.hostname === '127.0.0.1' || (remoteMode && base.protocol === 'https:' && base.hostname.endsWith('.workers.dev')),
    'Test limité au loopback ou à un prototype workers.dev explicitement sélectionné');
const profile = await mkdtemp(join(tmpdir(), 'wpstudio-browser-'));
const chrome = spawn(process.env.CHROME_BIN || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', [
    '--headless=new', '--no-first-run', '--no-default-browser-check', '--disable-background-networking',
    '--remote-debugging-address=127.0.0.1', '--remote-debugging-port=0', `--user-data-dir=${profile}`, 'about:blank',
], { stdio: 'ignore' });
let spawnError;
chrome.on('error', error => { spawnError = error; });
let websocket;
try {
    let port;
    for (let attempt = 0; attempt < 100; attempt++) {
        if (spawnError) throw spawnError;
        try { port = (await readFile(join(profile, 'DevToolsActivePort'), 'utf8')).split('\n')[0]; break; }
        catch { await delay(100); }
    }
    assert.ok(port, 'Chrome doit démarrer');
    const targets = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
    websocket = new WebSocket(targets.find(target => target.type === 'page').webSocketDebuggerUrl);
    await new Promise((resolve, reject) => {
        websocket.addEventListener('open', resolve, { once: true });
        websocket.addEventListener('error', reject, { once: true });
    });
    let sequence = 0;
    const pending = new Map();
    const exceptions = [];
    const requests = [];
    const failedRequests = [];
    websocket.addEventListener('message', event => {
        const message = JSON.parse(event.data);
        if (message.method === 'Fetch.requestPaused') {
            const { requestId, request } = message.params;
            const url = new URL(request.url);
            const target = new URL(url.pathname + url.search, proxy);
            if (url.origin !== base.origin) {
                call('Fetch.failRequest', { requestId, errorReason: 'BlockedByClient' }).catch(error => failedRequests.push(String(error)));
                return;
            }
            fetch(target, { method: request.method, redirect: 'manual' }).then(async response => {
                const responseHeaders = [...response.headers].filter(([key]) => !['content-length', 'content-encoding', 'transfer-encoding'].includes(key)).map(([name, value]) => ({ name, value }));
                await call('Fetch.fulfillRequest', { requestId, responseCode: response.status, responseHeaders, body: Buffer.from(await response.arrayBuffer()).toString('base64') });
            }).catch(error => { failedRequests.push(String(error)); call('Fetch.failRequest', { requestId, errorReason: 'Failed' }).catch(() => {}); });
        }
        if (message.method === 'Runtime.exceptionThrown') exceptions.push(message.params.exceptionDetails);
        if (message.method === 'Network.requestWillBeSent') requests.push(message.params.request.url);
        if (message.method === 'Network.loadingFailed') failedRequests.push(message.params.errorText);
        if (message.method === 'Network.responseReceived' && message.params.response.status >= 400
            && !message.params.response.url.endsWith('/favicon.ico')) failedRequests.push(message.params.response.url);
        const entry = pending.get(message.id);
        if (entry) {
            clearTimeout(entry.timer);
            pending.delete(message.id);
            message.error ? entry.reject(new Error(JSON.stringify(message.error))) : entry.resolve(message.result);
        }
    });
    const call = (method, params = {}) => new Promise((resolve, reject) => {
        const id = ++sequence;
        const timer = setTimeout(() => { pending.delete(id); reject(new Error('CDP timeout: ' + method)); }, 15000);
        pending.set(id, { resolve, reject, timer });
        websocket.send(JSON.stringify({ id, method, params }));
    });
    const evaluate = async expression => {
        const response = await call('Runtime.evaluate', { expression, returnByValue: true });
        assert.ok(!response.exceptionDetails, JSON.stringify(response.exceptionDetails));
        return response.result.value;
    };
    const until = async expression => {
        for (let attempt = 0; attempt < 100; attempt++) {
            if (await evaluate(expression)) return;
            await delay(100);
        }
        throw new Error('Condition navigateur non satisfaite : ' + expression);
    };
    await call('Runtime.enable');
    await call('Network.enable');
    if (proxy) await call('Fetch.enable', { patterns: [{ urlPattern: '*', requestStage: 'Request' }] });
    await call('Page.navigate', { url: base.href });
    await until('document.readyState === "complete" && document.querySelector("h1")');
    assert.ok((await evaluate('document.querySelector("h1").textContent')).trim().length > 0, 'Le titre éditorial est présent');
    await evaluate(`document.querySelector('[data-module="components/accordion"]').scrollIntoView()`);
    await delay(1200);
    await evaluate(`document.querySelectorAll('[data-module="components/accordion"] .summary')[1].click()`);
    await until(`document.querySelectorAll('[data-module="components/accordion"] .summary')[1].getAttribute("aria-expanded") === "true"`);
    assert.equal(await evaluate(`document.querySelectorAll('[data-module="components/accordion"] .summary')[0].getAttribute("aria-expanded")`), 'false');
    await call('Page.navigate', { url: new URL('/actualites/', base).href });
    await until('document.querySelectorAll(".results .card-news").length === 2');
    await delay(800);
    await evaluate('document.querySelector(\'.results a[href$="/page/2/"]\').click()');
    await until('location.pathname === "/actualites/page/2/" && document.querySelectorAll(".results .card-news").length === 2');
    assert.ok(await evaluate('document.querySelector(".results").textContent.includes("Actualité Studio 3")'));
    await evaluate('document.querySelector(\'.results a[href$="/page/3/"]\').click()');
    await until('location.pathname === "/actualites/page/3/" && document.querySelectorAll(".results .card-news").length === 1');
    assert.ok(await evaluate('document.querySelector(".results").textContent.includes("Actualité Studio 1")'));
    await call('Page.navigate', { url: new URL('/news/nouvelle-1/', base).href });
    await until('document.readyState === "complete" && document.querySelector("h1")?.textContent.includes("Actualité Studio 1")');
    if (staticMode) {
        await evaluate('document.querySelector(".header-search input[name=s]").value = "Actualité"; document.querySelector(".header-search").requestSubmit()');
        await until('location.pathname === "/recherche/" && document.querySelectorAll(\'.studio-search a[href^="/news/nouvelle-"]\').length === 5');
        assert.equal(await evaluate('document.cookie'), '');
    }
    assert.equal(await evaluate('/STUDIO_(?:STARTER_)?(DRAFT|PRIVATE)_SENTINEL/.test(document.body.textContent)'), false);
    assert.ok(await evaluate('document.styleSheets.length > 0'));
    await until('Array.from(document.images).filter(image => image.getBoundingClientRect().top < innerHeight).every(image => image.complete && image.naturalWidth > 0)');
    assert.deepEqual(exceptions, [], 'Aucune exception JavaScript');
    assert.deepEqual(failedRequests, [], 'Aucune ressource manquante');
    assert.ok(requests.every(url => url.startsWith('data:') || new URL(url).origin === base.origin));
    for (const route of ['/a-propos/', '/actualites/', '/news/nouvelle-1/']) {
        const response = await fetch(new URL(route, proxy || base));
        assert.equal(response.status, 200);
        assert.ok(!(await response.text()).match(/STUDIO_(?:STARTER_)?(?:PRIVATE|DRAFT)_SENTINEL/));
    }
    console.log('OK — Starter : pages, CSS, images, accordéon, pagination AJAX 2 → 2 → 1' + (staticMode ? ', recherche publique' : '') + ', aucune erreur ou requête externe.');
} finally {
    websocket?.close();
    if (chrome.exitCode === null && !spawnError) {
        const exited = new Promise(resolve => chrome.once('exit', resolve));
        chrome.kill('SIGTERM');
        await Promise.race([exited, delay(3000)]);
        if (chrome.exitCode === null) { chrome.kill('SIGKILL'); await exited; }
    }
    await rm(profile, { recursive: true, force: true });
}
