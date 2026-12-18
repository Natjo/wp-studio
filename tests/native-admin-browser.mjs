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
        throw new Error('Condition navigateur non satisfaite : ' + expression + ' / ' + await evaluate(`document.querySelector('#site-import-error')?.textContent`) + ' / ' + JSON.stringify(exceptions) + ' / ' + await evaluate('location.href + \' / \' + document.title + \' / \' + document.body.innerText.slice(0,800)')); 
    };
    await call('Runtime.enable');
    await call('Network.enable');
    await call('Page.navigate', { url: new URL('/wp-login.php',base).href });


    const instance=process.argv.find(arg=>arg.startsWith('--instance='))?.slice(11);
    assert.match(instance || '',/^starter-native-[a-f0-9]{8}$/,'Copie native de test uniquement');
    const folder=new URL('../.local/'+instance+'/',import.meta.url);
    const env=await readFile(new URL('compose.env',folder),'utf8');
    assert.equal(base.origin,'http://127.0.0.1:'+env.match(/^STUDIO_PORT=(\d+)$/m)[1]);
    const password=(await readFile(new URL('admin-password',folder),'utf8')).trim();
    await call('Page.navigate',{url:new URL('/wp-login.php',base).href});
    await until('document.querySelector("#loginform")');
    await evaluate(`document.querySelector('#user_login').value='studio';document.querySelector('#user_pass').value=${JSON.stringify(password)};document.querySelector('#wp-submit').click()`);
    await until('location.pathname==="/wp-admin/" && document.querySelector("#adminmenu")');
    await call('Page.navigate',{url:new URL('/wp-admin/post.php?post=5&action=edit',base).href});
    await until('document.querySelector("#title") && document.querySelector(".acf-field") && document.querySelector("#publish")');
    assert.ok(await evaluate('document.querySelector("#title").value.length>0'));
    assert.ok(await evaluate('document.querySelectorAll(".acf-field").length>0'));
    assert.deepEqual(exceptions,[],'L’administration native ne génère pas d’erreur JavaScript');
    console.log('OK — Administration native : connexion et ouverture de l’éditeur et des champs ACF, sans modifier le contenu.');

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
