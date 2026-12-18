import assert from 'node:assert/strict';
import { test } from 'node:test';
import { createWorker, cacheableMediaRequest, conditionalMediaResponse } from '../cloud/starter-worker/src/index.ts';

const hints = ['</main.css?ver=2>; rel=preload; as=style'];
const data = {
  release_id: 'test', files: { '/main.css': 'hash' }, media: {}, search: [],
  pages: {
    '/': { file: 'index.html', status: 200, csp: "default-src 'self'", preload_links: hints },
    '/recherche/': { file: 'recherche/index.html', status: 200, csp: "default-src 'self'", preload_links: hints },
    '/__404/': { file: '404.html', status: 404, csp: "default-src 'none'", preload_links: [] },
  },
};
const env = { ASSETS: { fetch: async () => new Response('<!--STUDIO_SEARCH_MAIN-->', { headers: { 'Content-Type': 'text/html' } }) } };
const fetch = (path, method = 'GET', worker = createWorker(data), bindings = env) => worker.fetch(new Request('https://studio.example' + path, { method }), bindings);

test('GET and HEAD return audited hints for HTML; search keeps its page hints', async () => {
  for (const [path, method] of [['/', 'GET'], ['/', 'HEAD'], ['/recherche/?s=hello', 'GET']]) {
    const response = await fetch(path, method);
    assert.equal(response.status, 200);
    assert.equal(response.headers.get('Link'), hints.join(', '));
    if (method === 'HEAD') assert.equal(await response.text(), '');
  }
});

test('assets, redirects, errors and private paths never emit HTML hints', async () => {
  for (const [path, method, status] of [['/main.css', 'GET', 200], ['/?s=x', 'GET', 302],
    ['/page/1/', 'GET', 301], ['/missing/', 'GET', 404], ['/?preview=true', 'GET', 404], ['/', 'POST', 405]]) {
    const response = await fetch(path, method);
    assert.equal(response.status, status);
    assert.equal(response.headers.get('Link'), null);
  }
  const unavailable = await fetch('/', 'GET', createWorker(data), { ASSETS: { fetch: async () => new Response('', { status: 404 }) } });
  assert.equal(unavailable.status, 503);
  assert.equal(unavailable.headers.get('Link'), null);
});

test('legacy manifests remain usable without preload metadata', async () => {
  const legacy = structuredClone(data); delete legacy.pages['/'].preload_links;
  const response = await fetch('/', 'GET', createWorker(legacy));
  assert.equal(response.status, 200);
  assert.equal(response.headers.get('Link'), null);
});

test('only immutable media GET/HEAD requests enter the cache entrypoint', () => {
  const image = '/media/' + 'a'.repeat(64) + '.webp';
  for (const method of ['GET', 'HEAD']) assert.equal(cacheableMediaRequest(new Request('https://studio.example' + image, { method })), true);
  for (const [path, method] of [[image + '?v=1', 'GET'], [image, 'POST'], ['/media/private.jpg', 'GET'], ['/', 'GET'], ['/recherche/?s=x', 'GET'], ['/main.css', 'GET']]) {
    assert.equal(cacheableMediaRequest(new Request('https://studio.example' + path, { method })), false);
  }
});

test('media responses are immutable and versioned; failures stay uncacheable', async () => {
  const image = '/media/' + 'a'.repeat(64) + '.webp';
  const bindings = { PUBLIC_MEDIA: { get: async () => ({ body: new Uint8Array([1, 2, 3]), size: 3, httpEtag: '"image"', httpMetadata: { contentType: 'image/webp' } }) } };
  const response = await fetch(image, 'GET', createWorker(data), bindings);
  assert.equal(response.status, 200);
  assert.equal(response.headers.get('Cache-Control'), 'public, max-age=31536000, immutable');
  assert.equal(response.headers.get('X-Studio-Release'), data.release_id);
  assert.equal(response.headers.get('ETag'), '"image"');
  const head = await fetch(image, 'HEAD', createWorker(data), bindings);
  assert.equal(await head.text(), '');
  const conditional = await createWorker(data).fetch(new Request('https://studio.example' + image, { headers: { 'If-None-Match': '"image"' } }), bindings);
  assert.equal(conditional.status, 304);
  assert.equal(await conditional.text(), '');
  for (const object of [null, { size: 3, httpMetadata: { contentType: 'text/html' } }, { size: 26 * 1024 * 1024, httpMetadata: { contentType: 'image/webp' } }]) {
    const invalid = await fetch(image, 'GET', createWorker(data), { PUBLIC_MEDIA: { get: async () => object } });
    assert.ok([404, 503].includes(invalid.status));
    assert.equal(invalid.headers.get('Cache-Control'), 'no-store');
  }
});

test('gateway preserves conditional requests even when inner cache returns a full 200', async () => {
  for (const tag of ['"image"', 'W/"image"', '*', '"other", "image"']) {
    const request = new Request('https://studio.example/media/image.webp', { headers: { 'If-None-Match': tag } });
    const cached = new Response('cached image', { headers: { ETag: '"image"', 'Content-Length': '12', 'CF-Cache-Status': 'HIT' } });
    const response = conditionalMediaResponse(request, cached);
    assert.equal(response.status, 304);
    assert.equal(await response.text(), '');
    assert.equal(response.headers.get('Content-Length'), null);
    assert.equal(response.headers.get('CF-Cache-Status'), 'HIT');
  }
  const request = new Request('https://studio.example/media/image.webp', { headers: { 'If-None-Match': '"old"' } });
  const cached = new Response('new image', { headers: { ETag: '"new"' } });
  assert.equal(conditionalMediaResponse(request, cached), cached);
});

test('versioned assets use immutable cache, stable ETags and conditional GET/HEAD', async () => {
  const path = '/_studio/assets/' + 'a'.repeat(64) + '/css/app.css';
  const versioned = { ...data, files: { ...data.files, [path]: 'hash' } };
  const bindings = { ASSETS: { fetch: async () => new Response('body{}') }, PUBLIC_MEDIA: { get: async () => { throw new Error('R2 must not be read for current assets'); } } };
  const response = await fetch(path + '?ver=1', 'GET', createWorker(versioned), bindings);
  assert.equal(response.status, 200);
  assert.equal(response.headers.get('Cache-Control'), 'public, max-age=31536000, immutable');
  assert.equal(response.headers.get('Content-Type'), 'text/css; charset=utf-8');
  const etag = response.headers.get('ETag');
  const conditional = await createWorker(versioned).fetch(new Request('https://studio.example' + path, { headers: { 'If-None-Match': etag } }), bindings);
  assert.equal(conditional.status, 304); assert.equal(await conditional.text(), '');
  const head = await fetch(path, 'HEAD', createWorker(versioned), bindings);
  assert.equal(head.status, 200); assert.equal(await head.text(), '');
});

test('public archives serve other graph versions across publication and rollback', async () => {
  const a = '/_studio/assets/' + 'a'.repeat(64) + '/js/chunks/a.js';
  const b = '/_studio/assets/' + 'b'.repeat(64) + '/js/chunks/b.js';
  const bindings = { ASSETS: env.ASSETS, PUBLIC_MEDIA: { get: async key => {
    assert.ok(['starter' + a, 'starter' + b].includes(key));
    return { body: 'archived chunk', size: 14, httpMetadata: { contentType: 'application/octet-stream' } };
  } } };
  for (const [current, historical] of [[a, b], [b, a]]) {
    const response = await fetch(historical, 'GET', createWorker({ ...data, files: { [current]: 'hash' } }), bindings);
    assert.equal(response.status, 200); assert.equal(await response.text(), 'archived chunk');
    assert.equal(response.headers.get('Cache-Control'), 'public, max-age=31536000, immutable');
  }
});

test('archive fallback never reads private or malformed paths', async () => {
  let reads = 0;
  const bindings = { PUBLIC_MEDIA: { get: async () => { reads++; return null; } } };
  for (const name of ['private.php', 'source.map', '.env', 'admin/editor.js', 'fake.__proto__', 'folder//chunk.js']) {
    const response = await fetch('/_studio/assets/' + 'a'.repeat(64) + '/' + name, 'GET', createWorker(data), bindings);
    assert.equal(response.status, 404); assert.equal(response.headers.get('Cache-Control'), 'no-store');
  }
  assert.equal(reads, 0);
});
