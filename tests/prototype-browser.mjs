// Real browser test of the HTML pagination contract. Node 22+, no npm dependency.
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { mkdtemp, readFile, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { setTimeout as delay } from 'node:timers/promises';

const base = new URL(process.argv[2] || 'http://127.0.0.1:8787');
const staticMode = process.argv.includes('--static');
const remoteMode = process.argv.includes('--remote');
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
    await call('Page.navigate', { url: new URL('/actualites/', base).href });
    await until('document.querySelectorAll("#news-list .card").length === 2 && document.querySelector("[data-load-next]")?.hidden === false');
    await evaluate('document.querySelector("[data-load-next]").click()');
    await until('document.querySelectorAll("#news-list .card").length === 4 && !document.querySelector("[data-load-next]").disabled');
    await evaluate('document.querySelector("[data-load-next]").click()');
    await until('document.querySelectorAll("#news-list .card").length === 5 && document.querySelector("[data-load-next]").hidden');
    assert.equal(await evaluate('new Set(Array.from(document.querySelectorAll("[data-news-id]"), node => node.dataset.newsId)).size'), 5);
    assert.equal(await evaluate('/STUDIO_(DRAFT|PRIVATE)_SENTINEL/.test(document.body.textContent)'), false);
    assert.deepEqual(exceptions, [], 'Aucune exception JavaScript');
    if (staticMode) {
        await until('Array.from(document.querySelectorAll("#news-list img")).every(image => image.complete && image.naturalWidth > 0)');
        assert.ok(await evaluate('document.styleSheets.length > 0'), 'CSS présent');
        assert.equal(await evaluate('document.cookie'), '', 'Pas de cookie applicatif');
        assert.ok(requests.length > 0);
        assert.ok(requests.every(url => url.startsWith('data:') || new URL(url).origin === base.origin), 'Aucun appel à WordPress ou à un tiers');
        assert.deepEqual(failedRequests, [], 'Aucune ressource manquante');
        console.log('OK — Statique : images chargées, CSS présent, aucun cookie ou appel backend/tiers.');
    }
    console.log('OK — Chrome réel : chargement HTML 2 → 4 → 5, sans doublon ni exception JavaScript.');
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
