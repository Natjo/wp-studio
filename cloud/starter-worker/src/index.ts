// Public adapter for the pinned starter: static pages, bounded search and R2 media.
type Page = { file: string; csp: string; status: number; preload_links?: string[] };
type Data = {
  release_id: string; pages: Record<string, Page>; files: Record<string, string>;
  media: Record<string, { key: string; type: string; size: number; sha256: string }>;
  search: { title: string; url: string; text: string }[];
};
interface Env {
  ASSETS: { fetch(request: Request): Promise<Response> };
  PUBLIC_MEDIA: { get(key: string): Promise<{ body: ReadableStream; httpEtag: string; size: number; httpMetadata?: { contentType?: string } } | null> };
}
const MEDIA_TYPES: Record<string, string> = { png: 'image/png', jpg: 'image/jpeg', jpeg: 'image/jpeg', webp: 'image/webp', avif: 'image/avif', gif: 'image/gif' };
const ASSET_TYPES: Record<string, string> = { ...MEDIA_TYPES, css: 'text/css; charset=utf-8', js: 'text/javascript; charset=utf-8',
  mjs: 'text/javascript; charset=utf-8', svg: 'image/svg+xml', ico: 'image/x-icon', woff: 'font/woff', woff2: 'font/woff2',
  json: 'application/json', webmanifest: 'application/manifest+json' };
const escape = (text: string) => text.replace(/[&<>"']/g, char => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[char]!));
const normalize = (text: string) => text.normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLocaleLowerCase('fr');

export function cacheableMediaRequest(request: Request): boolean {
  const url = new URL(request.url);
  return ['GET', 'HEAD'].includes(request.method) && !url.search
    && /^\/media\/[0-9a-f]{64}\.(png|jpe?g|webp|avif|gif)$/.test(url.pathname);
}

export function conditionalMediaResponse(request: Request, response: Response): Response {
  const etag = response.headers.get('ETag');
  const tags = request.headers.get('If-None-Match')?.split(',').map(tag => tag.trim().replace(/^W\//, ''));
  if (response.status !== 200 || !etag || !tags?.some(tag => tag === '*' || tag === etag.replace(/^W\//, ''))) return response;
  const headers = new Headers(response.headers);
  headers.delete('Content-Length');
  void response.body?.cancel().catch(() => {});
  return new Response(null, { status: 304, headers });
}

export function createWorker(data: Data) {
  return {
    async fetch(request: Request, env: Env): Promise<Response> {
      const url = new URL(request.url);
      const headers = new Headers({
        'X-Content-Type-Options': 'nosniff', 'Referrer-Policy': 'strict-origin-when-cross-origin',
        'X-Frame-Options': 'DENY', 'X-Robots-Tag': 'noindex, nofollow',
        'Cache-Control': 'no-store', 'X-Studio-Release': data.release_id,
        'Content-Security-Policy': "default-src 'none'; frame-ancestors 'none'; base-uri 'none'",
      });
      const result = (body: BodyInit | null, status = 200) => new Response(request.method === 'HEAD' ? null : body, { status, headers });
      if (!['GET', 'HEAD'].includes(request.method)) {
        headers.set('Allow', 'GET, HEAD');
        return result('Méthode non autorisée', 405);
      }
      if (url.pathname === '/' && url.searchParams.has('s')) {
        if (url.searchParams.getAll('s').length !== 1) return result('Recherche invalide', 400);
        url.pathname = '/recherche/';
        headers.set('Location', url.pathname + '?s=' + encodeURIComponent(url.searchParams.get('s')!));
        return result(null, 302);
      }
      if (url.pathname.startsWith('/_studio/assets/')) {
        const match = /^\/_studio\/assets\/([0-9a-f]{64})\/([A-Za-z0-9_./-]+)$/.exec(url.pathname);
        const relative = match?.[2];
        const ext = relative?.split('.').at(-1) || '';
        if (!match || !relative || relative.length > 1024 || !Object.hasOwn(ASSET_TYPES, ext)
            || relative.split('/').some(part => !part || part.startsWith('.'))
            || /(?:^|\/)admin(?:[.-]|\/)/.test(relative)
            || [...url.searchParams.keys()].some(key => key !== 'ver')) return result('Introuvable', 404);
        try {
          let body: BodyInit | null;
          // Current assets stay on Static Assets. Public R2 archives keep dependencies
          // available to already-open pages across releases and rollbacks.
          const current = Object.hasOwn(data.files, url.pathname)
            ? await env.ASSETS.fetch(new Request(url.origin + url.pathname)) : null;
          if (current?.status === 200) body = current.body;
          else {
            const object = await env.PUBLIC_MEDIA.get('starter' + url.pathname);
            if (!object) return result('Introuvable', 404);
            if (!Number.isSafeInteger(object.size) || object.size < 0 || object.size > 25 * 1024 * 1024
                || object.httpMetadata?.contentType !== 'application/octet-stream') return result('Asset indisponible', 503);
            body = object.body;
          }
          const etag = '"' + match[1] + '/' + relative + '"';
          headers.set('Content-Type', ASSET_TYPES[ext]);
          headers.set('ETag', etag);
          headers.set('Cache-Control', 'public, max-age=31536000, immutable');
          const response = result(body);
          return conditionalMediaResponse(request, response);
        } catch { return result('Asset indisponible', 503); }
      }
      if (url.pathname.startsWith('/media/')) {
        const match = /^\/media\/([0-9a-f]{64})\.(png|jpe?g|webp|avif|gif)$/.exec(url.pathname);
        const media = data.media[url.pathname];
        if (!match || url.search) return result('Introuvable', 404);
        try {
          // This immutable namespace contains only audited public uploads. Keep older/newer
          // page media available across rollbacks, even outside the selected page manifest.
          const object = await env.PUBLIC_MEDIA.get('starter' + url.pathname);
          if (!object) return result('Introuvable', 404);
          if (!object.size || object.size > 25 * 1024 * 1024 || (media && object.size !== media.size)
              || object.httpMetadata?.contentType !== MEDIA_TYPES[match[2]]) return result('Média indisponible', 503);
          headers.set('Content-Type', MEDIA_TYPES[match[2]]);
          headers.set('ETag', object.httpEtag);
          headers.set('Cache-Control', 'public, max-age=31536000, immutable');
          if (request.headers.get('If-None-Match')?.split(',').map(x => x.trim()).some(x => x === '*' || x === object.httpEtag)) return result(null, 304);
          headers.set('Content-Length', String(object.size));
          return result(object.body);
        } catch { return result('Média indisponible', 503); }
      }
      let page = data.pages[url.pathname];
      if (!page && !url.search && (data.pages[url.pathname + '/'] || /\/page\/1\/$/.test(url.pathname))) {
        const canonical = /\/page\/1\/$/.test(url.pathname) ? url.pathname.replace(/page\/1\/$/, '') : url.pathname + '/';
        if (data.pages[canonical]) { headers.set('Location', canonical); return result(null, 301); }
      }
      const search = url.pathname === '/recherche/';
      if (search && ([...url.searchParams.keys()].some(key => key !== 's') || url.searchParams.getAll('s').length > 1 || (url.searchParams.get('s') || '').length > 120)) return result('Recherche invalide', 400);
      // Query strings must never activate WordPress preview, REST or administration paths.
      if (!search && [...url.searchParams.keys()].some(key => key !== 'ver')) page = undefined;
      const asset = !page && !url.searchParams.has('s') && Object.hasOwn(data.files, url.pathname);
      const status = page?.status ?? (asset ? 200 : 404);
      const file = page?.file ?? (asset ? url.pathname.slice(1) : '404.html');
      const source = await env.ASSETS.fetch(new Request(url.origin + '/' + file));
      if (source.status !== 200) return result('Artefact indisponible', 503);
      headers.set('Content-Type', source.headers.get('Content-Type') || 'application/octet-stream');
      headers.set('Content-Security-Policy', (page ?? data.pages['/__404/']).csp);
      if (asset) {
        headers.set('ETag', '"' + data.files[url.pathname] + '"');
        headers.set('Cache-Control', 'public, max-age=0, must-revalidate');
        return conditionalMediaResponse(request, result(source.body, status));
      }
      // Cloudflare may reuse these Link headers for 103 on an enabled zone.
      // Legacy releases without hints remain valid; never hint error responses.
      if (page && status === 200 && page.preload_links?.length) headers.set('Link', page.preload_links.join(', '));
      if (search) {
        const query = (url.searchParams.get('s') || '').trim();
        const words = normalize(query).split(/\s+/).filter(Boolean);
        const matches = words.length ? data.search.filter(item => words.every(word => normalize(item.title + ' ' + item.text).includes(word))) : [];
        const content = `<main class="search-page studio-search"><h1>Recherche${query ? ' : ' + escape(query) : ''}</h1><p role="status">${matches.length} résultat${matches.length > 1 ? 's' : ''}</p><form action="/recherche/" method="get" role="search"><label for="studio-search">Rechercher sur le site</label><input id="studio-search" name="s" type="search" maxlength="120" value="${escape(query)}"><button type="submit">Rechercher</button></form><ul>${matches.map(item => `<li><h2><a href="${escape(item.url)}">${escape(item.title)}</a></h2><p>${escape(item.text.slice(0, 180))}…</p></li>`).join('')}</ul></main>`;
        const html = (await source.text()).replace('<!--STUDIO_SEARCH_MAIN-->', content);
        return result(html, status);
      }
      return result(source.body, status);
    },
  };
}
