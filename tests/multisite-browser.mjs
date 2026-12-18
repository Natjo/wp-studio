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
        for (let attempt = 0; attempt < 300; attempt++) {
            if (await evaluate(expression)) return;
            await delay(100);
        }
        throw new Error('Condition navigateur non satisfaite : ' + expression + ' / ' + await evaluate('document.activeElement.id') + ' / ' + JSON.stringify(exceptions));
    };
    await call('Runtime.enable');
    await call('Network.enable');
    await call('Emulation.setDeviceMetricsOverride', {width:1280,height:900,deviceScaleFactor:1,mobile:false});
    await call('Page.navigate', { url: base.href });
    await until('document.querySelectorAll("#site-menu-items [data-site-id]").length === 2 && !document.querySelector("#site-select").disabled');
    assert.equal(await evaluate('document.querySelector("#site-select").value'), 'lonsdale-starter-2027');
    assert.equal(await evaluate('document.querySelector("select#site-select")'),null);
    await evaluate('document.querySelector("#site-select").click()');
    assert.equal(await evaluate('document.querySelector("#site-menu").matches(":popover-open")'),true);
    assert.equal(await evaluate('document.querySelector("#site-select").getAttribute("aria-expanded")'),'true');
    assert.equal(await evaluate('document.querySelector("#site-menu > button:last-child").textContent.trim()'),'Ajouter un site');
    const bounds=await evaluate(`(() => {const a=document.querySelector('.sidebar').getBoundingClientRect(),b=document.querySelector('#site-menu').getBoundingClientRect();return {left:b.left,right:b.right,sidebarRight:a.right};})()`);
    assert.ok(bounds.left>=0 && bounds.right<=bounds.sidebarRight,'Le menu reste dans la sidebar, devant la vue principale native');
    const menuShot=await call('Page.captureScreenshot',{format:'png'});
    await writeFile(new URL('../.local/studio/site-menu.png',import.meta.url),Buffer.from(menuShot.data,'base64'));
    const key=async key => {const windowsVirtualKeyCode={Enter:13,Escape:27,ArrowUp:38,ArrowDown:40,Home:36,End:35,Tab:9}[key];await call('Input.dispatchKeyEvent',{type:'keyDown',key,code:key,windowsVirtualKeyCode});await call('Input.dispatchKeyEvent',{type:'keyUp',key,code:key,windowsVirtualKeyCode});};
    await key('End');assert.equal(await evaluate('document.activeElement.id'),'add-site');
    await key('Escape');assert.equal(await evaluate('document.activeElement.id'),'site-select');
    assert.equal(await evaluate('document.querySelector("#site-menu").matches(":popover-open")'),false);
    await key('ArrowUp');assert.equal(await evaluate('document.activeElement.id'),'add-site');
    await key('Enter');
    await until('document.querySelector("#site-import-modal").open');
    assert.equal(await evaluate('document.querySelector("#site-menu").matches(":popover-open")'),false);
    await evaluate('document.querySelector("#site-import-cancel").click()');
    await until('!document.querySelector("#site-import-modal").open');
    await evaluate('document.querySelector("#site-select").click();document.querySelector(".workspace").dispatchEvent(new PointerEvent("pointerdown",{bubbles:true}))');
    assert.equal(await evaluate('document.querySelector("#site-menu").matches(":popover-open")'),false);
    const dateA = await evaluate('document.querySelector("#last-publication-date").dateTime');
    const historyA = await evaluate('document.querySelector("#history-list .history-row").dataset.version');
    await evaluate(`document.querySelector('#site-select').click();document.querySelector('#site-menu-items [data-site-id="site-b"]').click()`);
    await until('document.querySelector("#site-select").value === "site-b" && !document.querySelector("#site-select").disabled');
    assert.equal(await evaluate('document.querySelector("#site-select-name").textContent'), 'Site B');
    assert.notEqual(await evaluate('document.querySelector("#last-publication-date").dateTime'), dateA);
    assert.notEqual(await evaluate('document.querySelector("#history-list .history-row").dataset.version'), historyA);
    const session = await (await fetch(new URL('/api/session',base))).json();
    const action = async (name,payload) => (await fetch(new URL('/api/action',base),{method:'POST',headers:{'Content-Type':'application/json','Origin':base.origin,'X-Studio-Token':session.token},body:JSON.stringify({action:name,payload})})).json();
    assert.equal((await action('publish',{site_id:'lonsdale-starter-2027'})).ok,false,'An old screen cannot publish the newly selected site');
    assert.equal((await action('link',{target:'public',site_id:'site-b'})).data.url,'https://worker-b.example.workers.dev');
    const screenshot=await call('Page.captureScreenshot',{format:'png'});
    await writeFile(new URL('../.local/studio/multisite-switch.png',import.meta.url),Buffer.from(screenshot.data,'base64'));
    await evaluate(`document.querySelector('#site-select').click();document.querySelector('#site-menu-items [data-site-id="lonsdale-starter-2027"]').click()`);
    await until('document.querySelector("#site-select").value === "lonsdale-starter-2027" && !document.querySelector("#site-select").disabled');
    assert.equal(await evaluate('document.querySelector("#last-publication-date").dateTime'),dateA);
    assert.equal(await evaluate('document.querySelector("#history-list .history-row").dataset.version'),historyA);
    await call('Emulation.setDeviceMetricsOverride',{width:800,height:650,deviceScaleFactor:1,mobile:false});
    await evaluate('location.hash="history"');
    await until('!document.querySelector("[data-view=history]").hidden');
    await evaluate('document.querySelector("#site-select").click()');
    assert.ok(await evaluate(`(() => {const r=document.querySelector('#site-menu').getBoundingClientRect();return r.width>=180 && r.right<=innerWidth;})()`),'Le menu reste lisible sur une sidebar étroite');
    await key('Escape');
    assert.deepEqual(exceptions,[]); assert.deepEqual(failedRequests,[]);
    console.log('OK — Multisite : A → B → A, historique et dates isolés, requête périmée refusée, aucun déploiement.');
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
