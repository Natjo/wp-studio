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
        for (let attempt = 0; attempt < 600; attempt++) {
            if (await evaluate(expression)) return;
            await delay(100);
        }
        throw new Error('Condition navigateur non satisfaite : ' + expression + ' / ' + await evaluate(`document.querySelector('#site-import-error')?.textContent`) + ' / ' + JSON.stringify(exceptions));
    };
    await call('Runtime.enable');
    await call('Network.enable');
    await call('Page.navigate', { url: base.href });
    const packagePath=process.argv.find(arg=>arg.startsWith('--package='))?.slice('--package='.length);
    assert.ok(packagePath,'Un paquet initial de livraison est requis');
    await until('document.querySelector("#runtime-toggle").textContent.includes("Arrêter") && !document.querySelector("#add-site").disabled && document.querySelector("#operation").hidden');
    const before=(await(await fetch(new URL('/api/state',base))).json()).data;
    async function choose() {
        await evaluate('document.querySelector("#site-select").click();document.querySelector("#add-site").click()');
        const document=await call('DOM.getDocument');
        const input=await call('DOM.querySelector',{nodeId:document.root.nodeId,selector:'#site-import-file'});
        await call('DOM.setFileInputFiles',{nodeId:input.nodeId,files:[resolve(packagePath)]});
        await until('!document.querySelector("#site-import-review").hidden && !document.querySelector("#site-import-confirm").disabled');
    }
    await choose();
    assert.equal(await evaluate('document.querySelector("#site-import-name").textContent'),before.project.name);
    assert.equal(await evaluate('document.querySelector("#site-import-confirm").textContent'),'Ouvrir le site');
    const review=await call('Page.captureScreenshot',{format:'png'});
    await writeFile(new URL('../.local/studio/add-site-review.png',import.meta.url),Buffer.from(review.data,'base64'));
    await evaluate('document.querySelector("#site-import-cancel").click()');
    await until('!document.querySelector("#site-import-modal").open');
    assert.equal((await(await fetch(new URL('/api/state',base))).json()).data.project.id,before.project.id);
    await choose();
    await evaluate('document.querySelector("#site-import-confirm").click()');
    await until('!document.querySelector("#site-import-modal").open && !document.querySelector("#add-site").disabled');
    const after=(await(await fetch(new URL('/api/state',base))).json()).data;
    assert.equal(after.installation_job.status,'succeeded');
    assert.equal(after.project.id,before.project.id);
    assert.equal(after.local.revision,before.local.revision,'Le contenu éditorial est conservé');
    assert.deepEqual(after.last_publication,before.last_publication,'Aucune publication');
    assert.deepEqual(after.history,before.history,'Historique conservé');
    assert.equal(after.project.mode,before.project.mode,'La configuration existante est conservée');
    assert.deepEqual(exceptions,[]);assert.deepEqual(failedRequests,[]);
    console.log('OK — Ajouter un site : paquet signé vérifié, annulation, ouverture du site existant sans réimport ni publication.');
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
