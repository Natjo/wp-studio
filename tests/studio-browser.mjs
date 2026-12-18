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
    await call('Page.navigate', { url: base.href });
    await until('document.querySelector("#runtime-toggle").textContent.includes("Arrêter") && document.querySelector("#operation").hidden && !document.querySelector("#refresh").disabled');
    assert.equal(await evaluate('location.hash'), '#wordpress');
    assert.equal(await evaluate(`document.querySelector('[data-view="overview"]')`), null);
    assert.equal(await evaluate(`document.querySelector('[data-view="publication"]')`), null);
    assert.ok(await evaluate('document.querySelector(".sidebar #publish") !== null'));
    assert.ok(await evaluate('!!document.querySelector("#last-publication-date").dateTime'));
    await evaluate(`document.querySelector('[data-nav="wordpress"]').click()`);
    assert.equal(await evaluate(`document.querySelector('[data-view="wordpress"]').hidden`), false);
    assert.equal(await evaluate(`document.querySelector('[data-nav="wordpress"]').textContent.trim()`), 'WordPress');
    assert.equal(await evaluate(`document.querySelector('[data-view="wordpress"] [data-destination="local"]').target`), '_blank');
    assert.ok(await evaluate(`document.querySelector('[data-view="wordpress"] [data-destination="admin"]').href.endsWith("/wp-admin/")`));
    assert.equal(await evaluate('document.querySelector("#publish").disabled'), false);
    assert.equal(await evaluate('document.querySelector("#publish-recovery").hidden'), true, 'A verified site must not show a restoration warning');
    // Simulate job states at the read-only response boundary: never publish.
    const modalState = await (await fetch(new URL('/api/state', base))).json();
    modalState.data.job = {id:'modal-test', action:'publish', status:'running', progress:74, message:'Validation distante…'};
    modalState.data.last_publication_job = modalState.data.job;
    const interceptPublication = event => {
        const message = JSON.parse(event.data);
        if (message.method === 'Fetch.requestPaused') {
            call('Fetch.fulfillRequest', {requestId:message.params.requestId, responseCode:200,
                responseHeaders:[{name:'Content-Type',value:'application/json'}],
                body:Buffer.from(JSON.stringify(modalState)).toString('base64')}).catch(error => exceptions.push(String(error)));
        }
    };
    websocket.addEventListener('message', interceptPublication);
    await call('Fetch.enable', {patterns:[{urlPattern:new URL('/api/state', base).href}]});
    await until('document.querySelector("#publication-modal").open');
    assert.equal(await evaluate('document.querySelector("#operation").hidden'), true);
    assert.equal(await evaluate('document.querySelector("#publication-modal-progress").value'), 74);
    assert.equal(await evaluate('document.querySelector("#publication-modal-message").textContent'), 'Validation distante…');
    await call('Input.dispatchKeyEvent', {type:'keyDown', key:'Escape', code:'Escape', windowsVirtualKeyCode:27});
    await call('Input.dispatchKeyEvent', {type:'keyUp', key:'Escape', code:'Escape', windowsVirtualKeyCode:27});
    assert.equal(await evaluate('document.querySelector("#publication-modal").open'), true);
    const modalScreenshot = await call('Page.captureScreenshot', {format:'png'});
    await writeFile(new URL('../.local/studio/publication-modal.png', import.meta.url), Buffer.from(modalScreenshot.data, 'base64'));
    modalState.data.job = {...modalState.data.job, status:'succeeded', progress:100, message:'Votre site est publié et vérifié.'};
    modalState.data.last_publication_job = modalState.data.job;
    await until('!document.querySelector("#publication-modal").open && !document.querySelector("#publish").disabled');
    await call('Fetch.disable');
    websocket.removeEventListener('message', interceptPublication);
    assert.equal(await evaluate('document.querySelector(".project-switch")'),null);
    assert.equal(await evaluate('document.querySelector("[data-nav=cloudflare]")'),null);
    assert.equal(await evaluate('document.querySelector("[data-view=cloudflare]")'),null);
    assert.equal(await evaluate('document.querySelector("#html-minify").disabled'),false);
    assert.equal(await evaluate(`Boolean(document.querySelector('.last-publication').compareDocumentPosition(document.querySelector('[data-nav=wordpress]')) & Node.DOCUMENT_POSITION_FOLLOWING)`),true);
    assert.equal(await evaluate(`Boolean(document.querySelector('.user-avatar').compareDocumentPosition(document.querySelector('#site-select')) & Node.DOCUMENT_POSITION_FOLLOWING)`),true);
    assert.deepEqual(await evaluate(`Array.from(document.querySelectorAll('[data-environment]:not([hidden])')).map(button=>button.dataset.environment)`),['local']);
    const sidebarText=await evaluate('document.querySelector(".sidebar").innerText');
    for (const removed of ['Site de test','Votre espace de travail','Sur cet ordinateur']) assert.ok(!sidebarText.includes(removed));
    await evaluate(`location.hash='cloudflare'`);
    await until('location.hash === "#wordpress"');
    const sidebarScreenshot=await call('Page.captureScreenshot',{format:'png',captureBeyondViewport:true});
    await writeFile(new URL('../.local/studio/sidebar.png',import.meta.url),Buffer.from(sidebarScreenshot.data,'base64'));
    assert.equal(await evaluate('document.querySelector("#choose-site-update").textContent'), 'Installer une évolution du site');
    const updatePackage = process.argv.find(arg => arg.startsWith('--update-package='))?.split('=').slice(1).join('=');
    if (updatePackage) {
        const jobBefore = (await (await fetch(new URL('/api/job', base))).json()).data?.id;
        const document = await call('DOM.getDocument');
        const input = await call('DOM.querySelector', { nodeId: document.root.nodeId, selector: '#site-update-file' });
        await call('DOM.setFileInputFiles', { nodeId: input.nodeId, files: [resolve(updatePackage)] });
        await until('!document.querySelector("#site-update-review").hidden');
        assert.ok(await evaluate('document.querySelector("#site-update-version").textContent.includes("2.0.0-demo")'));
        assert.equal(await evaluate('document.querySelector("#confirm-site-update").disabled'), false);
        const review = await call('Page.captureScreenshot', { format: 'png' });
        await writeFile(new URL('../.local/studio/update-review.png', import.meta.url), Buffer.from(review.data, 'base64'));
        await evaluate('document.querySelector("#cancel-site-update").click()');
        assert.equal(await evaluate('document.querySelector("#site-update-review").hidden'), true);
        assert.equal((await (await fetch(new URL('/api/job', base))).json()).data?.id, jobBefore, 'La sélection et l’annulation ne lancent aucune installation');
    }
    await evaluate(`document.querySelector('[data-nav="history"]').click()`);
    await until('document.querySelectorAll(".history-row").length >= 5');
    const previous = await evaluate('document.querySelector(".history-row:has(.status-pill.good)").dataset.version');
    if (process.argv.includes('--publish')) {
        await evaluate('document.querySelector("#publish").click()');
        await until('!document.querySelector("#operation").hidden && document.querySelector("#publish").disabled');
        await until('document.querySelector("#operation").hidden && document.querySelector("#notice")?.shadowRoot.querySelector(".message").textContent.includes("publié et vérifié")');
        await evaluate(`document.querySelector('[data-nav="history"]').click()`);
        assert.ok(await evaluate('document.querySelector(".history-row:has(.status-pill.good)").dataset.version') !== previous);
        await evaluate(`document.querySelector('[data-restore="${previous}"]').click()`);
        await until('!document.querySelector("#operation").hidden');
        await until('document.querySelector("#operation").hidden && document.querySelector("#notice")?.shadowRoot.querySelector(".message").textContent.includes("restaurée et vérifiée")');
        assert.equal(await evaluate('document.querySelector(".history-row:has(.status-pill.good)").dataset.version'), previous);
    }
    await evaluate(`document.querySelector('[data-nav="wordpress"]').click()`);
    await call('Emulation.setDeviceMetricsOverride', { width: 720, height: 1000, deviceScaleFactor: 1, mobile: false });
    assert.equal(await evaluate('document.documentElement.scrollWidth <= innerWidth'), true);
    await call('Emulation.setDeviceMetricsOverride', { width: 1280, height: 1000, deviceScaleFactor: 1, mobile: false });
    const screenshot = await call('Page.captureScreenshot', { format: 'png', captureBeyondViewport: true });
    await writeFile(new URL('../.local/studio/interface.png', import.meta.url), Buffer.from(screenshot.data, 'base64'));
    assert.deepEqual(exceptions, [], 'Aucune exception JavaScript');
    assert.deepEqual(failedRequests, [], 'Aucune ressource manquante');
    console.log('OK — Interface Studio : états réels, navigation, responsive' + (process.argv.includes('--publish') ? ', publication et restauration pilotées depuis les boutons' : '') + '.');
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
