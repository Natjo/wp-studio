// Notifications in a real browser, without Docker or publication.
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

    await until('typeof window.studioNotice === "function"');
    await evaluate(`document.querySelector('input').focus(); window.studioNotice({id:'success',message:'Le site déjà installé a été ouvert.',error:false,expires:Date.now()+10000})`);
    await delay(300);
    const geometry=await evaluate(`(() => {const h=document.querySelector('#notice'),r=h.getBoundingClientRect();return {center:r.x+r.width/2,width:innerWidth,top:r.y,focus:document.activeElement.tagName,role:h.shadowRoot.querySelector('section').getAttribute('role')}})()`);
    assert.ok(Math.abs(geometry.center-geometry.width/2)<2);
    assert.equal(geometry.top,20);assert.equal(geometry.focus,'INPUT');assert.equal(geometry.role,'status');
    await evaluate(`document.querySelector('#notice').shadowRoot.querySelector('button').click()`);
    assert.equal(await evaluate(`!!document.querySelector('#notice')`),false);
    await evaluate(`window.studioNotice({id:'success',message:'Ne pas réafficher',expires:Date.now()+10000})`);
    assert.equal(await evaluate(`!!document.querySelector('#notice')`),false,'Une synchronisation ne rouvre pas une notification fermée');
    await evaluate(`document.querySelector('dialog').showModal();window.studioNotice({id:'error',message:'<img src=x onerror=alert(1)>',error:true,expires:Date.now()+10000})`);
    assert.equal(await evaluate(`document.querySelector('#notice').shadowRoot.querySelector('section').getAttribute('role')`),'alert');
    assert.equal(await evaluate(`document.querySelector('#notice').shadowRoot.querySelector('img')`),null);
    assert.ok(await evaluate(`document.querySelector('#notice').matches(':popover-open')`));
    await evaluate(`window.studioNotice({id:'short',message:'Terminé',expires:Date.now()+150})`);
    await delay(300);assert.equal(await evaluate(`!!document.querySelector('#notice')`),false);
    await evaluate(`window.studioNotice({id:'old',message:'Expiré',expires:Date.now()-1})`);
    assert.equal(await evaluate(`!!document.querySelector('#notice')`),false);
    // Same fixed script and inline stylesheet as the native WordPress injection.
    const injectedScript=await readFile(new URL('../src/notification.js',import.meta.url),'utf8');
    const injectedCss=await readFile(new URL('../src/notification.css',import.meta.url),'utf8');
    await call('Page.navigate',{url:'about:blank'});
    await delay(200);
    await evaluate(injectedScript);
    await evaluate(`window.studioNotice({id:'native',message:'WordPress reste visible',expires:Date.now()+10000},${JSON.stringify(injectedCss)})`);
    assert.equal(await evaluate(`getComputedStyle(document.querySelector('#notice')).top`),'20px');
    assert.equal(await evaluate(`document.querySelector('#notice').shadowRoot.querySelector('.message').textContent`),'WordPress reste visible');
    assert.deepEqual(exceptions,[]);assert.deepEqual(failedRequests,[]);
    console.log('OK — Notifications centrées, fermeture, expiration, priorité aux dialogues, focus conservé et texte sans HTML.');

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
