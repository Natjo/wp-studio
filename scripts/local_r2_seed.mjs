// Use the pinned Wrangler runtime and persistence layout, once for all MIME types.
import {readFile} from 'node:fs/promises';
import {Miniflare, convertV4MiniflareOptions} from 'miniflare';
const [manifestPath, persistence, bucketName] = process.argv.slice(2);
const entries = JSON.parse(await readFile(manifestPath, 'utf8'));
const runtime = new Miniflare(convertV4MiniflareOptions({
  modules: true, script: 'export default {fetch(){return new Response(null,{status:404})}}',
  resourcePersistencePath: persistence, r2Buckets: {BUCKET: bucketName},
}));
try {
  const bucket = await runtime.getR2Bucket('BUCKET');
  // Bound memory and preserve each object's HTTP metadata, including empty files.
  for (let start = 0; start < entries.length; start += 8) {
    await Promise.all(entries.slice(start, start + 8).map(async entry => {
      await bucket.put(entry.key, await readFile(entry.file), {httpMetadata: {contentType: entry.type}});
    }));
  }
  console.log(`R2 local : ${entries.length} objets chargés en une session.`);
} finally { await runtime.dispose(); }
