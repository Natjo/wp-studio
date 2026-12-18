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


    await until('!document.querySelector("#refresh").disabled && !document.querySelector("#migrate-runtime").hidden');
    const before=(await(await fetch(new URL('/api/state',base))).json()).data;
    await evaluate('document.querySelector("#migrate-runtime").click()');
    assert.equal(await evaluate('document.querySelector("#runtime-migration-modal").open'),true);
    assert.ok(await evaluate('document.querySelector("#runtime-migration-description").textContent.includes("Enregistrez")'));
    await evaluate('document.querySelector("#runtime-migration-cancel").click()');
    assert.equal(await evaluate('document.querySelector("#runtime-migration-modal").open'),false);
    // Intercept this one action in the browser: never migrate the user's real site.
    await evaluate(`(() => {
      const actual=window.fetch;window.__migrationPhase=null;
      window.fetch=async (input,init) => {
        const path=new URL(input,location.href).pathname;
        if(path==='/api/action' && JSON.parse(init.body).action==='migrate_runtime') {
          window.__migrationPhase='running';return new Response(JSON.stringify({ok:true,data:{id:'migration-browser-proof',action:'migrate_runtime',status:'running',progress:0,message:'Préparation…'}}));
        }
        const response=await actual(input,init);
        if(path==='/api/state' && window.__migrationPhase) {
          const result=await response.json();result.data.job={id:'migration-browser-proof',action:'migrate_runtime',status:window.__migrationPhase,progress:55,message:'Contrôle de la copie sans Docker…'};
          if(window.__migrationPhase==='succeeded')result.data.runtime_migration={engine:'native',available:true,recovery_required:false};
          return new Response(JSON.stringify(result));
        }
        return response;
      };
    })()`);
    await evaluate('document.querySelector("#migrate-runtime").click();document.querySelector("#runtime-migration-confirm").click()');
    await until('document.querySelector("#publication-modal").open');
    assert.equal(await evaluate('document.querySelector("#publication-modal-title").textContent'),'Préparation de WordPress');
    assert.equal(await evaluate('document.querySelector("#publish").disabled'),true);
    await evaluate('window.__migrationPhase="succeeded"');
    await until('!document.querySelector("#publication-modal").open && document.querySelector("#migrate-runtime").hidden');
    const after=(await(await fetch(new URL('/api/state',base))).json()).data;
    assert.equal(after.runtime_migration.engine,before.runtime_migration.engine,'Le vrai site n’a pas été migré');
    assert.equal(after.last_publication?.published_at,before.last_publication?.published_at);
    assert.deepEqual(exceptions,[]);assert.deepEqual(failedRequests,[]);
    console.log('OK — Migration UI : résumé, annulation, progression modale et fin simulée ; aucune migration ou publication réelle.');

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
