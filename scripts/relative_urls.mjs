import { parse } from 'parse5';
import { pathToFileURL } from 'node:url';

const references = new Set(['href', 'xlink:href', 'src', 'poster', 'action', 'formaction', 'data', 'cite']);
const srcsets = new Set(['srcset', 'imagesrcset', 'data-srcset', 'data-lazy-srcset']);

export function relativeHtml(html, publicOrigin) {
  const origin = new URL(publicOrigin).origin;
  const edits = [];
  function relative(value) {
    const urlValue = value.trim();
    if (!/^(?:https?:)?\/\//i.test(urlValue)) return value;
    let url;
    try { url = new URL(urlValue, origin); } catch { return value; }
    if (url.origin !== origin || url.username || url.password) return value;
    return url.pathname + url.search + url.hash;
  }
  function srcset(value) {
    // URL tokens end at whitespace; commas inside data URLs or URL queries belong to the URL.
    const replacements = [];
    let i = 0;
    while (i < value.length) {
      while (i < value.length && /[\s,]/.test(value[i])) i++;
      const start = i;
      while (i < value.length && !/\s/.test(value[i])) i++;
      let end = i;
      while (end > start && value[end - 1] === ',') end--;
      const token = value.slice(start, end); const changed = relative(token);
      if (changed !== token) replacements.push({ start, end, value: changed });
      if (end < i) continue;
      let parens = 0;
      while (i < value.length) {
        const char = value[i++];
        if (char === '(') parens++;
        if (char === ')') parens--;
        if (char === ',' && !parens) break;
      }
    }
    for (const change of replacements.reverse()) value = value.slice(0, change.start) + change.value + value.slice(change.end);
    return value;
  }
  function css(value) {
    return value.replace(/url\(\s*(['"]?)(.*?)\1\s*\)/gi, (whole, quote, url) => {
      const changed = relative(url);
      return changed === url ? whole : 'url(' + quote + changed + quote + ')';
    });
  }
  function walk(node) {
    const attrs = Object.fromEntries((node.attrs || []).map(attr => [attr.prefix ? attr.prefix + ':' + attr.name : attr.name, attr.value]));
    const rel = (attrs.rel || '').toLowerCase().split(/\s+/);
    const seoLink = node.tagName === 'link' && (rel.includes('canonical') || (rel.includes('alternate') && attrs.hreflang));
    for (const attr of node.attrs || []) {
      const name = attr.prefix ? attr.prefix + ':' + attr.name : attr.name;
      let value = attr.value;
      if (seoLink && name === 'href') continue;
      if (srcsets.has(name)) value = srcset(value);
      else if (name === 'style') value = css(value);
      else if (references.has(name) || name.startsWith('data-')) value = relative(value);
      if (value === attr.value) continue;
      const loc = node.sourceCodeLocation?.attrs?.[name];
      if (!loc) throw new Error('Position d’attribut absente.');
      const original = html.slice(loc.startOffset, loc.endOffset);
      const prefix = original.match(/^[^=]+\s*=\s*/)?.[0];
      if (!prefix) throw new Error('Attribut URL invalide.');
      const quote = original[prefix.length] === "'" ? "'" : '"';
      const escaped = value.replace(/&/g, '&amp;').replace(/</g, '&lt;')
        .replace(quote === '"' ? /"/g : /'/g, quote === '"' ? '&quot;' : '&#39;');
      edits.push({ start: loc.startOffset, end: loc.endOffset, value: prefix + quote + escaped + quote });
    }
    if (node.tagName === 'style') {
      for (const text of node.childNodes || []) {
        const loc = text.sourceCodeLocation;
        if (loc && text.nodeName === '#text') {
          const value = css(text.value);
          if (value !== text.value) edits.push({ start: loc.startOffset, end: loc.endOffset, value });
        }
      }
    }
    // Script contents (notably JSON-LD) and ordinary text are never rewritten.
    for (const child of node.childNodes || []) walk(child);
    if (node.content) walk(node.content);
  }
  walk(parse(html, { sourceCodeLocationInfo: true }));
  for (const edit of edits.sort((a, b) => b.start - a.start)) html = html.slice(0, edit.start) + edit.value + html.slice(edit.end);
  return html;
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  try {
    let input = ''; for await (const chunk of process.stdin) input += chunk;
    const { documents, public_origin } = JSON.parse(input);
    if (!documents || Array.isArray(documents) || typeof documents !== 'object') throw new Error();
    const result = {};
    for (const [route, html] of Object.entries(documents)) {
      if (typeof html !== 'string') throw new Error();
      result[route] = relativeHtml(html, public_origin);
    }
    process.stdout.write(JSON.stringify(result));
  } catch {
    process.stderr.write('La conversion des URL publiques a échoué.\n'); process.exitCode = 1;
  }
}
