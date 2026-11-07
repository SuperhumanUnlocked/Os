// A safe Markdown subset for assistant replies (BL-185 AP-X-2a, F185-63/67).
// Pure: no fetch, no storage, no globals; no dependency.
//
// WHY: a model reply is untrusted text. It used to be escaped into one
// pre-wrapped block, so headings, lists and code arrived as raw punctuation.
// This module reads a small, fixed subset and builds DOM nodes from it. Every
// character of the input reaches the page through createTextNode (or the
// textContent of a node this module created): there is no innerHTML, no HTML
// passthrough, no attribute taken from the text and no anchor. `<script>`,
// `<img onerror=…>` and a `javascript:` link are shown as the characters they
// are.
//
// The subset:
//   - ATX headings `#` … `######`
//   - paragraphs (a single newline inside one is kept as a line break)
//   - bullet lists (`-`, `*`, `+`) and numbered lists (`1.` / `1)`), one level;
//     an indented line continues the item above it
//   - fenced code (``` or ~~~, optional language word): whitespace is kept
//     byte for byte
//   - inline: **bold** / __bold__, *italic* / _italic_ (underscores only at a
//     word boundary, so snake_case stays text), `code`, [text](url) shown as
//     text, and a backslash before punctuation for a literal character
// Anything else (tables, HTML, images, rules, block quotes) stays text.

const FENCE = /^ {0,3}(`{3,}|~{3,})\s*([A-Za-z0-9_+.#-]*)\s*$/;
const HEADING = /^ {0,3}(#{1,6})[ \t]+(.*?)(?:[ \t]+#+)?[ \t]*$/;
const BULLET = /^ {0,3}[-*+][ \t]+(.*)$/;
const ORDERED = /^ {0,3}(\d{1,9})[.)][ \t]+(.*)$/;
const CONTINUATION = /^(?: {2,}|\t)\S/;
const ESCAPABLE = '\\`*_{}[]()#+-.!~|<>';

function _isWordChar(ch) {
  return Boolean(ch) && /[\p{L}\p{N}]/u.test(ch);
}

/**
 * Parse inline Markdown into tokens.
 *
 * @param {string} text
 * @returns {Array<{type: 'text', text: string}
 *   | {type: 'strong'|'em', children: Array}
 *   | {type: 'code', text: string}
 *   | {type: 'link', children: Array, url: string}>}
 */
export function parseInline(text) {
  const src = String(text);
  const out = [];
  let buf = '';
  const flush = () => {
    if (buf) out.push({ type: 'text', text: buf });
    buf = '';
  };
  let i = 0;
  while (i < src.length) {
    const ch = src[i];
    if (ch === '\\' && i + 1 < src.length && ESCAPABLE.includes(src[i + 1])) {
      buf += src[i + 1];
      i += 2;
      continue;
    }
    if (ch === '`') {
      let ticks = 1;
      while (src[i + ticks] === '`') ticks += 1;
      const fence = '`'.repeat(ticks);
      const close = src.indexOf(fence, i + ticks);
      if (close !== -1) {
        flush();
        let code = src.slice(i + ticks, close);
        if (code.length > 1 && code.startsWith(' ') && code.endsWith(' ')) code = code.slice(1, -1);
        out.push({ type: 'code', text: code });
        i = close + ticks;
        continue;
      }
      buf += fence;
      i += ticks;
      continue;
    }
    if (ch === '[') {
      const close = src.indexOf('](', i + 1);
      let end = -1;
      if (close !== -1) {
        // The target ends at the ")" that balances its "(" (a URL may hold parentheses).
        let depth = 0;
        for (let k = close + 2; k < src.length; k += 1) {
          if (src[k] === '(') depth += 1;
          else if (src[k] === ')') {
            if (depth === 0) { end = k; break; }
            depth -= 1;
          } else if (src[k] === '\n') break;
        }
      }
      if (close !== -1 && end !== -1 && !src.slice(i + 1, close).includes('\n')) {
        flush();
        out.push({ type: 'link', children: parseInline(src.slice(i + 1, close)), url: src.slice(close + 2, end).trim() });
        i = end + 1;
        continue;
      }
    }
    if (ch === '*' || ch === '_') {
      const double = src[i + 1] === ch;
      const delim = double ? ch + ch : ch;
      const opensAtBoundary = ch === '*' || !_isWordChar(src[i - 1]);
      const after = src[i + delim.length];
      if (opensAtBoundary && after && !/\s/.test(after)) {
        let close = src.indexOf(delim, i + delim.length + 1);
        while (close !== -1) {
          const before = src[close - 1];
          const next = src[close + delim.length];
          const closesAtBoundary = ch === '*' || !_isWordChar(next);
          // `**` inside `*…*` is not its closer; a closer follows a non-space.
          const splitsDouble = !double && src[close + 1] === ch;
          if (!/\s/.test(before) && closesAtBoundary && !splitsDouble) break;
          close = src.indexOf(delim, close + (splitsDouble ? 2 : 1));
        }
        if (close !== -1) {
          flush();
          out.push({ type: double ? 'strong' : 'em', children: parseInline(src.slice(i + delim.length, close)) });
          i = close + delim.length;
          continue;
        }
      }
      buf += delim;
      i += delim.length;
      continue;
    }
    buf += ch;
    i += 1;
  }
  flush();
  return out;
}

/**
 * Parse a reply into blocks.
 *
 * @param {string} text
 * @returns {Array<{type: 'heading', level: number, inline: Array}
 *   | {type: 'paragraph', lines: Array<Array>}
 *   | {type: 'list', ordered: boolean, start: number, items: Array<Array<Array>>}
 *   | {type: 'code', lang: string, text: string}>}
 */
export function parseMarkdown(text) {
  const lines = String(text === null || text === undefined ? '' : text).replace(/\r\n?/g, '\n').split('\n');
  const blocks = [];
  let para = null;
  let list = null;
  const endPara = () => { para = null; };
  const endList = () => { list = null; };

  for (let n = 0; n < lines.length; n += 1) {
    const line = lines[n];
    const fence = line.match(FENCE);
    if (fence) {
      endPara();
      endList();
      const marker = fence[1];
      const body = [];
      let m = n + 1;
      for (; m < lines.length; m += 1) {
        const closer = lines[m].match(/^ {0,3}(`{3,}|~{3,})\s*$/);
        if (closer && closer[1][0] === marker[0] && closer[1].length >= marker.length) break;
        body.push(lines[m]);
      }
      blocks.push({ type: 'code', lang: fence[2] || '', text: body.join('\n') });
      n = m;                                  // past the closer (or the end: an unclosed fence runs out)
      continue;
    }
    if (!line.trim()) {
      endPara();
      endList();
      continue;
    }
    const heading = line.match(HEADING);
    if (heading) {
      endPara();
      endList();
      blocks.push({ type: 'heading', level: heading[1].length, inline: parseInline(heading[2]) });
      continue;
    }
    const bullet = line.match(BULLET);
    const ordered = bullet ? null : line.match(ORDERED);
    if (bullet || ordered) {
      endPara();
      const isOrdered = Boolean(ordered);
      if (!list || list.ordered !== isOrdered) {
        list = { type: 'list', ordered: isOrdered, start: isOrdered ? parseInt(ordered[1], 10) : 1, items: [] };
        blocks.push(list);
      }
      list.items.push([parseInline(bullet ? bullet[1] : ordered[2])]);
      continue;
    }
    if (list && CONTINUATION.test(line)) {
      list.items[list.items.length - 1].push(parseInline(line.trim()));
      continue;
    }
    endList();
    if (!para) {
      para = { type: 'paragraph', lines: [] };
      blocks.push(para);
    }
    para.lines.push(parseInline(line));
  }
  return blocks;
}

function _appendInline(doc, parent, tokens) {
  for (const t of tokens) {
    if (t.type === 'text') {
      parent.appendChild(doc.createTextNode(t.text));
    } else if (t.type === 'code') {
      const node = doc.createElement('code');
      node.className = 'os-code';
      node.textContent = t.text;
      parent.appendChild(node);
    } else if (t.type === 'strong' || t.type === 'em') {
      const node = doc.createElement(t.type);
      _appendInline(doc, node, t.children);
      parent.appendChild(node);
    } else if (t.type === 'link') {
      // A link is text: its label, then its target in brackets. Never an anchor.
      const node = doc.createElement('span');
      node.className = 'os-prose-link';
      _appendInline(doc, node, t.children);
      parent.appendChild(node);
      if (t.url) parent.appendChild(doc.createTextNode(` (${t.url})`));
    }
  }
}

function _appendLines(doc, parent, lines) {
  lines.forEach((tokens, i) => {
    if (i > 0) parent.appendChild(doc.createElement('br'));
    _appendInline(doc, parent, tokens);
  });
}

/**
 * Render a reply as DOM: one `div.os-prose` holding the blocks.
 * Headings map to h3…h6 (the view title is the page's h2).
 *
 * @param {{createElement: Function, createTextNode: Function}} doc
 * @param {string} text  untrusted reply text
 * @returns {any} the container element
 */
export function renderMarkdown(doc, text) {
  const root = doc.createElement('div');
  root.className = 'os-prose';
  for (const block of parseMarkdown(text)) {
    let node;
    if (block.type === 'heading') {
      node = doc.createElement(`h${Math.min(block.level + 2, 6)}`);
      _appendInline(doc, node, block.inline);
    } else if (block.type === 'paragraph') {
      node = doc.createElement('p');
      _appendLines(doc, node, block.lines);
    } else if (block.type === 'list') {
      node = doc.createElement(block.ordered ? 'ol' : 'ul');
      if (block.ordered && block.start !== 1) node.setAttribute('start', String(block.start));
      for (const item of block.items) {
        const li = doc.createElement('li');
        _appendLines(doc, li, item);
        node.appendChild(li);
      }
    } else {
      node = doc.createElement('pre');
      node.className = 'os-prose-code';
      if (block.lang) node.setAttribute('data-lang', block.lang);
      const code = doc.createElement('code');
      code.textContent = block.text;
      node.appendChild(code);
    }
    root.appendChild(node);
  }
  return root;
}
