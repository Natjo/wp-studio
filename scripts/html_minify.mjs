import { minify } from 'html-minifier-terser';
import { pathToFileURL } from 'node:url';
import { createHash } from 'node:crypto';
import { parse } from 'parse5';

export const options = Object.freeze({
  collapseWhitespace: true,
  conservativeCollapse: true,
  removeComments: true,
  ignoreCustomComments: [/^!/, /^\s*STUDIO_SEARCH_MAIN\s*$/, /^STUDIO_RAW_[a-f0-9]+_\d+$/, /^\s*\[if\b/i],
  minifyCSS: false,
  minifyJS: false,
  removeAttributeQuotes: false,
  removeOptionalTags: false,
  removeEmptyAttributes: false,
  removeRedundantAttributes: false,
  keepClosingSlash: true,
});

function protectRawBlocks(html) {
  const spans = [];
  const raw = new Set(['script', 'style', 'pre', 'textarea', 'svg']);
  function walk(node) {
    if (raw.has(node.tagName) && node.sourceCodeLocation) {
      const { startOffset, endOffset } = node.sourceCodeLocation;
      spans.push([startOffset, endOffset]); return;
    }
    for (const child of node.childNodes || []) walk(child);
    if (node.content) walk(node.content);
  }
  walk(parse(html, { sourceCodeLocationInfo: true }));
  const prefix = 'STUDIO_RAW_' + createHash('sha256').update(html).digest('hex').slice(0, 24) + '_';
  if (html.includes(prefix)) throw new Error('Marqueur réservé.');
  let protectedHtml = ''; let offset = 0;
  const blocks = [];
  for (const [start, end] of spans.sort((a, b) => a[0] - b[0])) {
    if (start < offset) throw new Error('Blocs sensibles ambigus.');
    const marker = '<!--' + prefix + blocks.length + '-->';
    blocks.push([marker, html.slice(start, end)]);
    protectedHtml += html.slice(offset, start) + marker; offset = end;
  }
  return { html: protectedHtml + html.slice(offset), blocks };
}

export async function minifyDocuments(documents) {
  if (!documents || Array.isArray(documents) || typeof documents !== 'object') throw new Error('Documents HTML requis.');
  const result = {};
  for (const [route, html] of Object.entries(documents)) {
    if (typeof html !== 'string') throw new Error('Document HTML invalide.');
    const protectedDocument = protectRawBlocks(html);
    let output = await minify(protectedDocument.html, options);
    for (const [marker, block] of protectedDocument.blocks) {
      if (output.split(marker).length !== 2) throw new Error('Bloc sensible modifié.');
      output = output.replace(marker, () => block);
    }
    result[route] = output;
  }
  return result;
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  try {
    let input = '';
    for await (const chunk of process.stdin) input += chunk;
    process.stdout.write(JSON.stringify(await minifyDocuments(JSON.parse(input))));
  } catch {
    process.stderr.write('La minification HTML a échoué. Aucun export validé.\n');
    process.exitCode = 1;
  }
}
