// Home (BL-202 AP-1b-2): identity, organism map, details and reserved wave.
// Navigation is the only behavior port; the app-owned status stays in the shell.

import { createDomainMap } from './domain-map.js';

export const HOME_VIEW_ID = 'home';

/** The wordmark: the existing @3x asset at its native size (144 x 108 px), never upscaled. */
export const HOME_WORDMARK = Object.freeze({ path: 'assets/os-wordmark@3x.png', width: 144, height: 108 });

/** The wordmark URL, versioned with the one config's uiBuild (F185-73 convention). */
export function homeWordmarkSrc(build) {
  return build ? `${HOME_WORDMARK.path}?v=${encodeURIComponent(String(build))}` : HOME_WORDMARK.path;
}

/**
 * Create the Home view.
 *
 * @param {object} options
 * @param {(id: string) => any} options.navigate
 * @param {{uiBuild?: string}} [options.config]
 * @returns {{mount(root: any): void, activate(): void, deactivate(): void, dispose(): void}}
 */
export function createHomeView({ navigate, config = {} } = {}) {
  if (typeof navigate !== 'function') throw new Error('createHomeView: navigate is required');

  const el = {};
  let domainMap = null;
  let disposed = false;

  function _make(doc, tag, className, text) {
    const node = doc.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function mount(root) {
    if (disposed || el.root || !root || !root.ownerDocument) return;
    const doc = root.ownerDocument;
    const home = _make(doc, 'section', 'os-home');
    home.setAttribute('aria-label', 'Home');

    const hero = _make(doc, 'div', 'os-home-hero');
    const title = _make(doc, 'h1', 'os-home-title');
    const img = _make(doc, 'img', 'os-home-wordmark');
    img.setAttribute('src', homeWordmarkSrc(config && config.uiBuild));
    img.setAttribute('alt', 'Os');
    img.setAttribute('width', String(HOME_WORDMARK.width));
    img.setAttribute('height', String(HOME_WORDMARK.height));
    title.appendChild(img);
    hero.appendChild(title);
    hero.appendChild(_make(doc, 'p', 'os-home-tagline', 'The Organism'));

    home.appendChild(hero);

    domainMap = createDomainMap({ doc, navigate });
    const content = _make(doc, 'div', 'os-home-content');
    content.appendChild(domainMap.viewport);
    domainMap.composition.appendChild(_make(doc, 'p', 'os-home-map-hint',
      'Select a domain for details and architectural relationships · Semantic flows, not live traffic'));
    content.appendChild(domainMap.detail);
    home.appendChild(content);
    const footer = _make(doc, 'footer', 'os-home-footer');
    footer.appendChild(domainMap.footerWave);
    footer.appendChild(_make(doc, 'span', 'os-home-credit', 'Created by Gepetto’s Workbench'));
    home.appendChild(footer);

    root.appendChild(home);
    el.root = home;
  }

  function activate() {
    if (disposed) return;
    if (domainMap) domainMap.activate();
  }

  function deactivate() {
    if (domainMap) domainMap.deactivate();
  }

  function dispose() {
    if (disposed) return;
    deactivate();
    disposed = true;
    if (domainMap) domainMap.dispose();
  }

  return { mount, activate, deactivate, dispose };
}
