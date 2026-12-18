// Public, read-only API. This Worker has no binding to editorial data or secrets.
type Statement = {
  bind(...values: (string | number)[]): Statement;
  first<T>(): Promise<T | null>;
  all<T>(): Promise<{ results: T[] }>;
};
interface Env {
  PUBLIC_DB: { prepare(sql: string): Statement };
  ASSETS: { fetch(request: Request): Promise<Response> };
  RELEASE_ID: string;
  PUBLIC_MEDIA?: { get(key: string): Promise<{
    body: ReadableStream; httpEtag: string; size: number;
    httpMetadata?: { contentType?: string };
  } | null> };
}
const MEDIA_TYPES: Record<string, string> = { png: 'image/png', jpg: 'image/jpeg', jpeg: 'image/jpeg', webp: 'image/webp', avif: 'image/avif', gif: 'image/gif' };

async function media(request: Request, env: Env, ctx: { waitUntil(task: Promise<unknown>): void }): Promise<Response> {
  const url = new URL(request.url);
  const match = /^\/media\/([0-9a-f]{64})\.(png|jpe?g|webp|avif|gif)$/.exec(url.pathname);
  const basic = { 'X-Content-Type-Options': 'nosniff', 'Cache-Control': 'no-store' };
  if (!match || url.search) return new Response('Introuvable', { status: 404, headers: basic });
  if (!['GET', 'HEAD'].includes(request.method)) return new Response(null, { status: 405, headers: { ...basic, Allow: 'GET, HEAD' } });
  if (!env.PUBLIC_MEDIA) return new Response('Média indisponible', { status: 503, headers: basic });
  // Cache only this public, immutable namespace. Cookies are never forwarded to R2.
  const key = new Request(url.origin + url.pathname, { method: 'GET' });
  const cache = (caches as unknown as { default: Cache }).default;
  try {
    let response = await cache.match(key);
    const hit = Boolean(response);
    if (!response) {
      const object = await env.PUBLIC_MEDIA.get(url.pathname.slice(1));
      if (!object) return new Response('Introuvable', { status: 404, headers: basic });
      if (object.httpMetadata?.contentType !== MEDIA_TYPES[match[2]]) return new Response('Média invalide', { status: 502, headers: basic });
      response = new Response(object.body, { headers: {
        'Content-Type': MEDIA_TYPES[match[2]], 'Content-Length': String(object.size),
        'Cache-Control': 'public, max-age=31536000, immutable', 'ETag': object.httpEtag,
        'X-Content-Type-Options': 'nosniff',
      } });
      ctx.waitUntil(cache.put(key, response.clone()));
    }
    const headers = new Headers(response.headers);
    headers.set('X-Studio-Media-Cache', hit ? 'HIT' : 'MISS');
    const conditions = request.headers.get('If-None-Match')?.split(',').map(value => value.trim());
    if (conditions?.includes('*') || conditions?.includes(headers.get('ETag')!)) {
      headers.delete('Content-Length');
      return new Response(null, { status: 304, headers });
    }
    return new Response(request.method === 'HEAD' ? null : response.body, { status: 200, headers });
  } catch {
    return new Response('Média temporairement indisponible', { status: 503, headers: basic });
  }
}
const FIELDS = ['id', 'date', 'date_gmt', 'modified', 'modified_gmt', 'slug', 'status',
  'type', 'link', 'title', 'content', 'excerpt', 'news_topic', 'acf'];
const ALLOWED = new Set(['per_page', 'page', 'order', 'orderby', 'slug', 'news_topic', 'status', '_fields']);

function json(body: unknown, status: number, release: string, extra: Record<string, string> = {}): Response {
  return Response.json(body, { status, headers: {
    'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff',
    'X-Studio-Release': release, ...extra,
  } });
}

function error(code: string, message: string, status: number, env: Env, params?: Record<string, string>): Response {
  return json({ code, message, data: { status, ...(params ? { params } : {}) } }, status, env.RELEASE_ID);
}

export default {
  async fetch(request: Request, env: Env, ctx: { waitUntil(task: Promise<unknown>): void }): Promise<Response> {
    const url = new URL(request.url);
    if (url.pathname === '/media' || url.pathname.startsWith('/media/')) return media(request, env, ctx);
    if (!url.pathname.startsWith('/wp-json')) return env.ASSETS.fetch(request);
    if (request.method !== 'GET' && request.method !== 'HEAD') {
      return json({ code: 'rest_no_route', message: 'Méthode non autorisée.', data: { status: 405 } },
        405, env.RELEASE_ID, { Allow: 'GET, HEAD' });
    }
    if (url.pathname !== '/wp-json/wp/v2/news' && url.pathname !== '/wp-json/wp/v2/news/') {
      return error('rest_no_route', 'Aucune route publique correspondante.', 404, env);
    }
    const params = url.searchParams;
    const invalid: Record<string, string> = {};
    for (const key of params.keys()) {
      if (!ALLOWED.has(key)) invalid[key] = 'Paramètre non pris en charge.';
      else if (params.getAll(key).length !== 1) invalid[key] = 'Paramètre dupliqué.';
    }
    const integer = (key: string, fallback: number, maximum: number): number => {
      const value = params.get(key);
      if (value === null) return fallback;
      const parsed = Number(value);
      if (!/^[1-9]\d*$/.test(value) || !Number.isSafeInteger(parsed) || parsed > maximum) {
        invalid[key] = `Entier compris entre 1 et ${maximum} attendu.`;
        return fallback;
      }
      return parsed;
    };
    const limit = integer('per_page', 10, 100);
    const page = integer('page', 1, 1000000);
    const term = params.has('news_topic') ? integer('news_topic', 0, 2147483647) : 0;
    const order = params.get('order') ?? 'desc';
    const orderby = params.get('orderby') ?? 'date';
    if (!['asc', 'desc'].includes(order)) invalid.order = 'Tri asc ou desc attendu.';
    if (!['date', 'id', 'title'].includes(orderby)) invalid.orderby = 'Tri date, id ou title attendu.';
    if (params.has('status') && params.get('status') !== 'publish') invalid.status = 'Seul le statut publish est autorisé.';
    const slug = params.get('slug');
    if (slug !== null && !/^[a-z0-9-]{1,200}$/.test(slug)) invalid.slug = 'Slug simple attendu.';
    const selected = params.has('_fields') ? params.get('_fields')!.split(',') : FIELDS;
    if (selected.length === 0 || selected.some(field => !FIELDS.includes(field))) invalid._fields = 'Champ non pris en charge.';
    if (Object.keys(invalid).length) return error('rest_invalid_param', 'Paramètre(s) invalide(s).', 400, env, invalid);
    try {
      const release = await env.PUBLIC_DB.prepare('SELECT release_id FROM releases WHERE release_id = ?')
        .bind(env.RELEASE_ID).first<{ release_id: string }>();
      if (!release) return error('studio_release_unavailable', 'Release indisponible.', 503, env);
      const filters = ['p.release_id = ?'];
      const values: (string | number)[] = [env.RELEASE_ID];
      if (slug !== null) { filters.push('p.slug = ?'); values.push(slug); }
      if (term) {
        filters.push('EXISTS (SELECT 1 FROM public_relations r WHERE r.release_id = p.release_id AND r.post_id = p.id AND r.term_id = ?)');
        values.push(term);
      }
      const where = filters.join(' AND ');
      const total = (await env.PUBLIC_DB.prepare(`SELECT COUNT(*) AS total FROM public_posts p WHERE ${where}`)
        .bind(...values).first<{ total: number }>())!.total;
      const pages = Math.ceil(total / limit);
      if (page > pages && page > 1) return error('rest_post_invalid_page_number', 'Le numéro de page demandé dépasse le nombre de pages disponibles.', 400, env);
      // Only fixed column names and validated direction are interpolated. Values are bound.
      const column = { date: 'p.date_gmt', id: 'p.id', title: 'p.title_sort' }[orderby as 'date' | 'id' | 'title'];
      const direction = order === 'asc' ? 'ASC' : 'DESC';
      const { results } = await env.PUBLIC_DB.prepare(
        `SELECT p.payload FROM public_posts p WHERE ${where} ORDER BY ${column} ${direction}, p.id ${direction} LIMIT ? OFFSET ?`,
      ).bind(...values, limit, (page - 1) * limit).all<{ payload: string }>();
      const body = results.map(row => {
        const post = JSON.parse(row.payload);
        return Object.fromEntries(selected.map(field => [field, post[field]]));
      });
      const response = json(body, 200, env.RELEASE_ID, { 'X-WP-Total': String(total), 'X-WP-TotalPages': String(pages) });
      return request.method === 'HEAD' ? new Response(null, response) : response;
    } catch {
      // Never return SQL, bindings, stack traces or credentials in a public response.
      return error('studio_api_unavailable', 'API temporairement indisponible.', 503, env);
    }
  },
};
