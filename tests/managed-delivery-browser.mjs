// Real browser test of the HTML pagination contract. Node 22+, no npm dependency.
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { mkdtemp, readFile, rm, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import { setTimeout as delay } from 'node:timers/promises';

const base = new URL(process.argv[2] || 'http://127.0.0.1:8793');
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
        for (let attempt = 0; attempt < 2400; attempt++) {
            if (await evaluate(expression)) return;
            await delay(100);
        }
        throw new Error('Condition navigateur non satisfaite : ' + expression);
    };
    await call('Runtime.enable');
    await call('Network.enable');
    await call('Emulation.setDeviceMetricsOverride', {width:1280,height:900,deviceScaleFactor:1,mobile:false});
    await call('Page.navigate', { url: base.href });
    await until('document.querySelectorAll("#site-menu-items [data-site-id]").length === 2 && !document.querySelector("#site-select").disabled');
    await evaluate(`document.querySelector('#site-select').click();document.querySelector('#site-menu-items [data-site-id="site-b"]').click()`);
    await until('document.querySelector("#site-select").value === "site-b" && !document.querySelector("#site-select").disabled');
    assert.equal(await evaluate('document.querySelector("[data-nav=cloudflare]")'),null);
    assert.equal(await evaluate('document.querySelector("#html-minify").disabled'),true);
    assert.equal(await evaluate('document.querySelector("#publish").disabled'),true);
    assert.match(await evaluate('document.querySelector("#publish-recovery").textContent'),/activée par votre agence/);
    assert.equal(await evaluate('document.querySelector("#last-publication-date").hasAttribute("datetime")'),false);
    assert.equal(await evaluate('document.querySelectorAll("#history-list .history-row").length'),0);
    await evaluate(`location.hash='cloudflare'`);
    await until('location.hash === "#wordpress"');
    const screenshot=await call('Page.captureScreenshot',{format:'png'});
    await writeFile(new URL('../.local/studio/managed-delivery.png',import.meta.url),Buffer.from(screenshot.data,'base64'));
    await evaluate(`document.querySelector('#site-select').click();document.querySelector('#site-menu-items [data-site-id="lonsdale-starter-2027"]').click()`);
    await until('document.querySelector("#site-select").value === "lonsdale-starter-2027" && !document.querySelector("#site-select").disabled');
    assert.equal(await evaluate('document.querySelector("[data-nav=cloudflare]")'),null);
    assert.equal(await evaluate('document.querySelector("#html-minify").disabled'),false);
    assert.deepEqual(exceptions,[]);assert.deepEqual(failedRequests,[]);
    console.log('OK — Livraison gérée : configuration affichée, Cloudflare masqué et publication désactivée, sans accès distant.');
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
