// BL-202 AP-1b-4 responsive exploration / Variant 14 materials.
// Semantic authority: Target_Architecture v2.7 §§3–11.
// Availability lists registered UI destinations only, never domain maturity or health.
const destination = (id, title, label, text) => Object.freeze({ id, title, label, text });
const domain = (id, title, identity, fullName, meaning, role, description, destinations = []) =>
  Object.freeze({ id, title, identity, fullName, meaning, role, description, destinations: Object.freeze(destinations) });

export const DOMAINS = Object.freeze([
  domain('cordis', 'CORDIS', 'COherent Relational Dialectical Integrated System',
    'COherent Relational Dialectical Integrated System',
    'The acronym names the coherent, relational, dialectical system. Latin cordis means “of the heart”, from cor, heart: Os’s epistemic heart.',
    'Knowledge Evaluation', 'Maintains currently justified understanding through evidence, contradiction, provisional synthesis and renewal. Epistemic evaluation does not govern action.'),
  domain('mk', 'MK', 'Melissokómos', 'Ὁ Μελισσοκόμος — Ho Melissokómos', 'The Beekeeper.',
    'Governance & Immune System', 'Decides what should be done, protects organism integrity and preserves governance decisions. Execution authority flows through M².',
    [destination('governance', 'Governance', 'Governance', 'Approve or reject file requests and client sessions.')]),
  domain('kalliope', 'Kalliopē', '', 'Καλλιόπη — Kalliopē',
    'Kalliope is the organ of relational intelligence: relationship, reciprocity, trust, continuity, understanding and voice.',
    'Relational Intelligence', 'Interprets evolving relationships and supplies relational context for trust, cooperation and communication. EC owns technical interaction capabilities, including Chat.'),
  domain('epoptis', 'Epóptis', '', 'Ὁ Ἐπόπτης — Ho Epóptis',
    'The Observer / Overseer; epoptēs, the initiated observer who sees underlying structure.',
    'Observer Guards', 'Observes structure, state, behavior and evolution. Observations do not determine another domain’s interpretation or permissions.',
    [destination('guards', 'Epoptis Observer', 'Observer Guards', 'Observes the Organism: structure, state, behavior and change.')]),
  domain('m2', 'M²', 'Mesítēs Membrane', 'Μεσίτης — Mesítēs Membrane', 'Mediator / Intermediary Membrane.',
    'Orchestration & Policy Enforcement', 'Determines and enforces what is permitted right now. Gates runtime authority and protected transitions without acquiring the semantics it gates.'),
  domain('e3', 'E³', 'Energo Eudaimonia Engine', 'Energo Eudaimonia Engine',
    'ἐνεργῶ (energō): purposeful, effective action. Εὐδαιμονία (eudaimonia): enduring fulfillment through development, virtue and self-realization.',
    'Self-Improvement', 'Searches for, tests and validates better ways to operate. EC provides experimental execution; Epoptis observes; MK decides adoption.'),
  domain('ec', 'EC', 'Ergon Cheir', 'Ἔργον Χείρ — Ergon Cheir', 'The Working / Executive Hand.',
    'Operations', 'Executes permitted work and provides operative capabilities. Owns technical Chat and runtime operations; capability use never transfers domain authority.',
    [destination('chat', 'Chat', 'Chat', 'Ask the active model a question.'),
      destination('runtime-launch', 'Runtime', 'Runtime Launcher', 'Start or stop a runtime and choose its profile.')]),
]);

// Path geometry is in the same 1200 × 620 plane as the cells. Semantic text,
// primary visibility and boundaries live together: no second relationship inventory.
const relation = (from, to, label, payload, boundary, path, caption = null, labelPath = null) =>
  Object.freeze({ from, to, label, payload, boundary, path, primary: Boolean(caption), caption, labelPath });
export const RELATIONSHIPS = Object.freeze([
  relation('cordis', 'mk', 'justified knowledge', 'Justified knowledge, uncertainty and contradictions.', 'Governance cannot dictate the epistemic result.',
    'M308 96C350 74 430 74 473 96', [0, 0]),
  relation('kalliope', 'mk', 'trust & relational context', 'Trust trajectory, reciprocity, reliability, relational risk and negotiation context.', 'A relational signal is not a governance decision.',
    'M892 96C850 74 770 74 727 96', [0, 0], 'M727 96C770 74 850 74 892 96'),
  relation('epoptis', 'mk', 'observational evidence', 'Structural and behavioral evidence, drift, anomaly, health and history.', 'MK determines governance and immune significance.',
    'M286 280C350 246 428 220 501 178', [0, 0]),
  relation('e3', 'mk', 'improvement proposals', 'Supported improvement candidates and operative trade-offs.', 'Validation is not adoption authority.',
    'M914 280C850 246 772 220 699 178', [0, 0], 'M699 178C772 220 850 246 914 280'),
  relation('mk', 'm2', 'policy & authority', 'Policy, authority, trust rules, governance corridors and approved transitions.', 'M² enforces and cannot redefine policy.',
    'M600 196V254', [615, 220]),
  relation('m2', 'ec', 'runtime permission', 'Current runtime permission, constraints and boundary result.', 'EC executes and cannot reinterpret permission.',
    'M600 400V475', [615, 440]),
  relation('ec', 'epoptis', 'execution evidence', 'Observable technical effects, execution evidence and state transitions.', 'Epoptis observes and does not execute.',
    'M419 544C367 544 337 519 337 487V445C337 426 307 413 263 386', [351, 486]),
  relation('epoptis', 'e3', 'observed outcomes', 'Observed outcomes, performance, changes and experiment evidence.', 'E³ determines operative significance.', 'M270 384C385 416 810 416 930 384'),
  relation('epoptis', 'cordis', 'epistemic evidence', 'Observations relevant as epistemic evidence.', 'Observation is not justified knowledge.', 'M181 254V196'),
  relation('epoptis', 'kalliope', 'behavioral evidence', 'Interaction history and behavioral evidence.', 'Observation is not relational meaning.', 'M286 280C435 211 784 211 919 178'),
  relation('cordis', 'e3', 'justified knowledge', 'Justified knowledge constraining and informing improvement.', 'Through the M² Adaptive Membrane.', 'M270 178C450 210 750 215 930 254'),
  relation('e3', 'cordis', 'operative findings', 'Operative findings as epistemic input.', 'Through the M² Adaptive Membrane; a finding is not justified knowledge.', 'M930 280C760 240 430 230 270 160'),
  relation('e3', 'ec', 'experimental intent', 'Experimental intent and approved improvement realization.', 'M²-gated; EC remains capability owner.', 'M1019 400C1020 445 860 470 780 506'),
  relation('kalliope', 'e3', 'relational context', 'Relational context and effects relevant to cooperation improvement.', 'E³ cannot redefine relational meaning.', 'M1019 196V254'),
  relation('kalliope', 'ec', 'communication context', 'Communication and interaction context.', 'M²-gated where authority matters; EC owns the technical surface.', 'M1140 140C1180 270 1160 470 788 550'),
  relation('cordis', 'ec', 'acquisition need', 'Epistemic acquisition, retrieval and transformation need.', 'M² permits; EC performs; CORDIS evaluates the result.', 'M65 155C5 300 25 530 410 565'),
]);

const POSITIONS = Object.freeze({
  cordis: [42, 48, 278, 150], mk: [461, 48, 278, 150], kalliope: [880, 48, 278, 150],
  epoptis: [42, 252, 278, 150], m2: [461, 252, 278, 150], e3: [880, 252, 278, 150],
  ec: [405, 473, 390, 133],
});
const ICONS = Object.freeze({
  cordis: 'M16 27 5 16C-2 8 10 1 16 10c6-9 18-2 11 6Z',
  mk: 'm16 2 7 4v8l-7 4-7-4V6Z M9 14l-7 4v8l7 4 7-4v-8 M23 14l7 4v8l-7 4-7-4',
  kalliope: 'M16 29V15M16 15C6 16 3 7 3 4c9 0 13 5 13 11ZM16 15C26 16 29 7 29 4c-9 0-13 5-13 11Z',
  epoptis: 'M2 16s5-8 14-8 14 8 14 8-5 8-14 8S2 16 2 16Z M20 16a4 4 0 1 1-8 0 4 4 0 1 1 8 0',
  m2: 'm2 10 14-8 14 8-14 8Z M2 16l14 8 14-8M2 22l14 8 14-8',
  e3: 'M16 16C9 2 2 9 2 16s7 14 14 0 14-14 14 0-7 14-14 0Z',
  ec: 'm13 2 6 0 1 4 4 2 4-1 3 5-3 3v4l3 3-3 5-4-1-4 2-1 4h-6l-1-4-4-2-4 1-3-5 3-3v-4l-3-3 3-5 4 1 4-2Z',
});
let instance = 0;

/** One mounted DOM map; independent domain exploration and function navigation. */
export function createDomainMap({ doc, navigate }) {
  const prefix = `os-domain-map-${++instance}`;
  const handlers = [];
  const nodes = new Map();
  const flows = [];
  let selected = null;
  let opener = null;
  let functionOpener = null;
  let active = false;
  let disposed = false;
  const make = (tag, cls, text) => {
    const n = doc.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined) n.textContent = text;
    return n;
  };
  const svg = (tag, attrs = {}, text) => {
    const n = doc.createElementNS('http://www.w3.org/2000/svg', tag);
    for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, String(v));
    if (text !== undefined) n.textContent = text;
    return n;
  };
  const on = (n, type, fn, capture = false) => {
    if (!n || typeof n.addEventListener !== 'function') return;
    n.addEventListener(type, fn, capture); handlers.push([n, type, fn, capture]);
  };
  const button = (cls, text) => { const n = make('button', cls, text); n.setAttribute('type', 'button'); return n; };
  const empty = (n) => { while (n.firstChild) n.removeChild(n.firstChild); };

  const stage = make('div', 'os-home-map-stage');
  const viewport = make('div', 'os-home-map-viewport');
  stage.appendChild(viewport);
  viewport.setAttribute('tabindex', '0');
  viewport.setAttribute('role', 'region');
  viewport.setAttribute('aria-label', 'Organism map; scroll when the window is below the readable minimum');
  const map = make('section', 'os-domain-map');
  map.setAttribute('aria-label', 'Seven domains of the Organism');
  // Map and hint occupy one fitted composition, not separate outer grid rows.
  const composition = make('div', 'os-home-map-composition');
  composition.appendChild(map);
  viewport.appendChild(composition);
  const plane = svg('svg', { viewBox: '0 0 1200 620', class: 'os-map-flows', 'aria-hidden': 'true' });
  const defs = svg('defs');
  const ref = (name) => `url(#${prefix}-${name})`;
  // Variant 14's paint servers, shared by all cells. Palette values remain in
  // tokens.css; IDs remain local even when two Home instances share a document.
  const gradient = (tag, name, attrs, stops) => {
    const g = svg(tag, { id: `${prefix}-${name}`, ...attrs });
    for (const [offset, token, opacity = 1] of stops) {
      g.appendChild(svg('stop', { offset, 'stop-color': `var(--os-home-${token})`, 'stop-opacity': opacity }));
    }
    defs.appendChild(g);
  };
  const blur = (name, deviation, inset, width = 1200, height = 620) => {
    // Explicit user-space bounds also light purely horizontal/vertical paths:
    // an objectBoundingBox filter has an empty region on a zero-height/width line.
    const f = svg('filter', { id: `${prefix}-${name}`, filterUnits: 'userSpaceOnUse',
      x: -width * inset / 100, y: -height * inset / 100,
      width: width * (1 + inset / 50), height: height * (1 + inset / 50) });
    f.appendChild(svg('feGaussianBlur', { stdDeviation: deviation }));
    defs.appendChild(f);
  };
  blur('soft-light', 4, 50);
  blur('cell-halo', 5, 30, 300, 220);
  blur('wave-blur', 8, 50, 1200, 130);
  gradient('radialGradient', 'membrane', {}, [[0, 'membrane-light', .52], [.74, 'membrane-mid', .46], [1, 'cell-low', .24]]);
  gradient('linearGradient', 'membrane-rim', { x1: 0, y1: 0, x2: 1, y2: 1 },
    [[0, 'membrane-rim-light', .65], [.48, 'blue', .18], [1, 'coral-light', .42]]);
  gradient('linearGradient', 'machine', { x1: 0, y1: 0, x2: 0, y2: 1 }, [[0, 'machine-light', .64], [1, 'membrane-mid', .36]]);
  for (const quiet of [false, true]) {
    gradient('radialGradient', quiet ? 'cell-quiet' : 'cell', { cx: .37, cy: .22, r: .87 },
      [[0, quiet ? 'cell-quiet-light' : 'cell-light'], [.62, 'cell-mid'], [1, 'cell-low']]);
    gradient('linearGradient', quiet ? 'rim-quiet' : 'rim', { x1: 0, y1: 0, x2: .85, y2: 1 },
      [[0, 'rim-light', quiet ? .52 : .95], [.44, 'blue', quiet ? .4 : .75], [1, 'blue', .24]]);
  }
  gradient('linearGradient', 'rim-mk', { x1: 0, y1: 0, x2: .85, y2: 1 },
    [[0, 'coral-rim', .95], [.44, 'coral', .75], [1, 'blue', .24]]);
  gradient('linearGradient', 'lower-wave', {},
    [[0, 'blue', .1], [.3, 'blue'], [.64, 'blue', .4], [.88, 'coral'], [1, 'coral', .35]]);
  const grid = svg('pattern', { id: `${prefix}-technical`, width: 22, height: 22, patternUnits: 'userSpaceOnUse' });
  grid.appendChild(svg('path', { d: 'M22 0H0V22', class: 'os-map-grid-line' }));
  defs.appendChild(grid);
  for (const tone of ['blue', 'coral', 'permission', 'secondary']) {
    const marker = svg('marker', { id: `${prefix}-arrow-${tone}`, markerWidth: 6, markerHeight: 6, refX: 6, refY: 3, orient: 'auto' });
    marker.appendChild(svg('path', { d: 'M0 0 6 3 0 6Z', class: `os-map-arrow os-map-arrow-${tone}` }));
    defs.appendChild(marker);
  }
  plane.appendChild(defs);
  plane.appendChild(svg('rect', { x: 32, y: 16, width: 1136, height: 405, rx: 22, fill: ref('membrane'), stroke: ref('membrane-rim'), 'stroke-width': 1.5 }));
  plane.appendChild(svg('path', { d: 'M55 25H1144', class: 'os-map-membrane-light', filter: ref('soft-light') }));
  const machinePath = 'M32 471Q32 452 52 452H1147Q1168 452 1168 471V591Q1168 611 1147 611H52Q32 611 32 591Z';
  plane.appendChild(svg('path', { d: machinePath, fill: ref('machine'), class: 'os-map-machine-rim' }));
  plane.appendChild(svg('path', { d: machinePath, fill: ref('technical') }));
  plane.appendChild(svg('path', { d: 'M61 502H134l24 14h188M852 516h188l24-14h75M60 585h104l20-10h167M849 575h168l20 10h102', class: 'os-map-circuit' }));
  RELATIONSHIPS.forEach((edge, index) => {
    const tone = !edge.primary ? 'secondary' : edge.from === 'mk' ? 'coral' : edge.from === 'm2' ? 'permission' : 'blue';
    const g = svg('g', { class: 'os-map-flow', 'data-tone': tone, 'data-primary': edge.primary, 'data-from': edge.from, 'data-to': edge.to });
    g.appendChild(svg('path', { d: edge.path, class: 'os-map-flow-halo', filter: ref('soft-light') }));
    g.appendChild(svg('path', { d: edge.path, class: 'os-map-flow-line', 'marker-end': ref(`arrow-${tone}`) }));
    if (edge.primary) {
      const [x, y] = edge.caption;
      if (x) {
        const label = svg('text', { x, y, class: 'os-map-flow-caption os-map-side-caption' });
        const words = edge.label === 'policy & authority' ? ['policy &', 'authority']
          : edge.label === 'execution evidence' ? ['execution', 'evidence'] : [edge.label];
        words.forEach((text, i) => label.appendChild(svg('tspan', { x, dy: i ? 15 : 0 }, text)));
        g.appendChild(label);
      } else {
        const id = `${prefix}-caption-${index}`;
        g.appendChild(svg('path', { d: edge.labelPath || edge.path, id, class: 'os-map-caption-path' }));
        const label = svg('text', { dy: -7, class: 'os-map-flow-caption' });
        label.appendChild(svg('textPath', { href: `#${id}`, startOffset: '50%' }, edge.label));
        g.appendChild(label);
      }
    }
    plane.appendChild(g);
    flows.push([g, edge]);
  });
  map.appendChild(plane);
  for (const [cls, tier, name] of [['nervous', 'Tier 1', 'Nervous System'], ['executive', 'Tier 2', 'Executive Body']]) {
    const label = make('div', `os-map-tier os-map-tier-${cls}`);
    label.appendChild(make('b', '', tier));
    label.appendChild(make('span', '', name));
    map.appendChild(label);
  }
  // Both temporary surfaces are siblings of the scrolling viewport, never
  // descendants of its clipped composition. CSS chooses a column or details only.
  const detail = make('section', 'os-card os-card-floating os-home-detail');
  detail.id = `${prefix}-detail`;
  detail.setAttribute('role', 'region');
  detail.setAttribute('aria-labelledby', `${prefix}-title`);
  detail.hidden = true;
  const detailHead = make('div', 'os-card-head');
  const close = button('os-btn os-btn-secondary', 'Return to map');
  const title = make('h2', 'os-card-title');
  title.id = `${prefix}-title`;
  title.setAttribute('tabindex', '-1');
  detailHead.appendChild(title);
  detailHead.appendChild(close);
  const detailBody = make('div', 'os-home-detail-body');
  const identity = make('p', 'os-home-detail-identity');
  const responsibility = make('h3');
  const description = make('p');
  const incoming = make('ul', 'os-home-relations');
  const outgoing = make('ul', 'os-home-relations');
  for (const n of [make('h3', '', 'Identity and original meaning'), identity,
    make('h3', '', 'Responsibility'), responsibility, description,
    make('h3', '', 'Incoming Relations'), incoming,
    make('h3', '', 'Outgoing Relations'), outgoing]) detailBody.appendChild(n);
  detail.appendChild(detailHead);
  detail.appendChild(detailBody);
  stage.appendChild(detail);

  const chooser = make('div', 'os-popover os-home-functions');
  chooser.id = `${prefix}-functions`;
  chooser.setAttribute('role', 'menu');
  chooser.hidden = true;
  stage.appendChild(chooser);
  const contains = (parent, target) => {
    for (let n = target; n; n = n.parentNode) if (n === parent) return true;
    return false;
  };
  function closeFunctions(returnFocus) {
    const previous = functionOpener;
    if (previous) previous.setAttribute('aria-expanded', 'false');
    functionOpener = null;
    chooser.hidden = true;
    if (returnFocus && active && previous) previous.focus();
  }
  function visibleBounds() {
    if (!stage.getBoundingClientRect) return null;
    const stageBox = stage.getBoundingClientRect();
    let { left, top, right, bottom } = stageBox;
    const host = doc.defaultView;
    if (host) {
      right = Math.min(right, host.innerWidth);
      bottom = Math.min(bottom, host.innerHeight);
      left = Math.max(0, left);
      top = Math.max(0, top);
      for (let n = stage.parentNode; n; n = n.parentNode) {
        if (!n.getBoundingClientRect) continue;
        const style = host.getComputedStyle(n);
        const box = n.getBoundingClientRect();
        if (/auto|scroll|hidden|clip/.test(style.overflowX)) { left = Math.max(left, box.left); right = Math.min(right, box.right); }
        if (/auto|scroll|hidden|clip/.test(style.overflowY)) { top = Math.max(top, box.top); bottom = Math.min(bottom, box.bottom); }
      }
    }
    return { left: left - stageBox.left, top: top - stageBox.top,
      width: Math.max(0, right - left), height: Math.max(0, bottom - top), stageBox };
  }
  function fitPanel() {
    if (detail.hidden) return;
    const bounds = visibleBounds();
    if (bounds) detail.style.maxHeight = `${bounds.height}px`;
  }
  function positionFunctions() {
    // Layout reads only: clamp the anchored popover to the visible Home stage.
    // In a tiny stage the popover itself scrolls; it never expands the workspace.
    const bounds = visibleBounds();
    if (!bounds) return;
    Object.assign(chooser.style, { maxWidth: `${bounds.width}px`, maxHeight: `${bounds.height}px` });
    const anchor = functionOpener.getBoundingClientRect();
    const box = chooser.getBoundingClientRect();
    const left = Math.max(bounds.left, Math.min(anchor.left - bounds.stageBox.left, bounds.left + bounds.width - box.width));
    const below = anchor.bottom - bounds.stageBox.top;
    const top = below + box.height <= bounds.top + bounds.height ? Math.max(bounds.top, below)
      : Math.max(bounds.top, Math.min(anchor.top - bounds.stageBox.top - box.height, bounds.top + bounds.height - box.height));
    Object.assign(chooser.style, { left: `${left}px`, top: `${top}px` });
  }
  function navigateTo(target) {
    if (!active || disposed) return;
    closeFunctions(false);
    // The existing navigation owner retains tasks; Home never starts/replays one.
    Promise.resolve(navigate(target.id)).catch(() => { /* caller owns diagnostics */ });
  }
  const destinationButtons = DOMAINS.flatMap((d) => d.destinations.length > 1
    ? d.destinations.map((target) => {
      const node = button('os-domain-strip os-home-function', target.label);
      node.setAttribute('data-target', target.id);
      node.setAttribute('role', 'menuitem');
      on(node, 'click', () => {
        if (chooser.hidden || !functionOpener || functionOpener !== nodes.get(d.id).strip) return;
        navigateTo(target);
      });
      return { domainId: d.id, node };
    }) : []);
  function openFunctions(d, source, last = false) {
    if (!active || disposed) return;
    if (functionOpener === source) { closeFunctions(true); return; }
    closeFunctions(false);
    functionOpener = source;
    empty(chooser);
    for (const item of destinationButtons.filter((item) => item.domainId === d.id)) chooser.appendChild(item.node);
    chooser.setAttribute('aria-label', `${d.title} functions`);
    source.setAttribute('aria-expanded', 'true');
    chooser.hidden = false;
    positionFunctions();
    const items = [...chooser.children];
    items[last ? items.length - 1 : 0].focus({ preventScroll: true });
  }
  on(chooser, 'keydown', (event) => {
    if (!active || chooser.hidden) return;
    const items = [...chooser.children];
    const index = items.indexOf(event.target);
    let next;
    if (event.key === 'ArrowDown') next = (index + 1) % items.length;
    if (event.key === 'ArrowUp') next = (index + items.length - 1) % items.length;
    if (event.key === 'Home') next = 0;
    if (event.key === 'End') next = items.length - 1;
    if (next !== undefined) { event.preventDefault(); items[next].focus({ preventScroll: true }); }
    // Restore the trigger before native Tab advances past the closing menu.
    if (event.key === 'Tab') closeFunctions(true);
  });
  on(stage, 'keydown', (event) => {
    if (event.key !== 'Escape' || !active) return;
    if (!chooser.hidden) { event.preventDefault(); closeFunctions(true); }
    else if (!detail.hidden) { event.preventDefault(); clear(true); }
  });
  on(doc, 'pointerdown', (event) => {
    if (!chooser.hidden && !contains(chooser, event.target) && !contains(functionOpener, event.target)) closeFunctions(false);
  });
  on(doc, 'focusin', (event) => {
    if (!chooser.hidden && !contains(chooser, event.target) && !contains(functionOpener, event.target)) closeFunctions(false);
  });
  // A scrolled-away/resized anchor cannot leave a stale floating action surface.
  on(viewport, 'scroll', () => closeFunctions(false));
  on(doc.defaultView, 'resize', () => { closeFunctions(false); fitPanel(); });
  on(doc, 'scroll', (event) => {
    if (contains(chooser, event.target)) return;
    closeFunctions(false);
    fitPanel();
  }, true);
  function clear(returnFocus) {
    const previous = opener;
    selected = null;
    opener = null;
    detail.hidden = true;
    stage.setAttribute('data-panel-open', 'false');
    paintSelection();
    if (returnFocus && active && previous) previous.focus();
  }
  function paintSelection() {
    map.setAttribute('data-selection', selected || '');
    const neighbors = new Set(RELATIONSHIPS.filter((e) => e.from === selected || e.to === selected)
      .flatMap((e) => [e.from, e.to]));
    for (const [id, n] of nodes) {
      n.select.setAttribute('aria-pressed', String(id === selected));
      n.select.setAttribute('aria-expanded', String(id === selected));
      n.node.setAttribute('data-selected', String(id === selected));
      n.node.setAttribute('data-muted', String(Boolean(selected) && !neighbors.has(id)));
    }
    for (const [g, edge] of flows) {
      const related = edge.from === selected || edge.to === selected;
      g.setAttribute('data-related', String(related));
      // F202-02: one visibility state, rather than competing opacity selectors.
      g.setAttribute('data-visible', String(edge.primary || related));
      g.setAttribute('data-muted', String(Boolean(selected) && !related));
    }
  }
  function select(id, source) {
    if (!active || disposed) return;
    closeFunctions(false);
    if (id === selected) { clear(true); return; }
    const d = DOMAINS.find((item) => item.id === id);
    selected = id;
    opener = source;
    title.textContent = d.title;
    identity.textContent = `${d.fullName}. ${d.meaning}`;
    responsibility.textContent = d.role;
    description.textContent = d.description;
    const name = (key) => DOMAINS.find((item) => item.id === key).title;
    for (const [list, matches] of [[incoming, (edge) => edge.to === id], [outgoing, (edge) => edge.from === id]]) {
      empty(list);
      for (const edge of RELATIONSHIPS.filter(matches)) {
        list.appendChild(make('li', '', `${name(edge.from)} → ${name(edge.to)}: ${edge.payload} ${edge.boundary}`));
      }
      if (!list.firstChild) list.appendChild(make('li', '', 'No canonical relationships in this direction.'));
    }
    stage.setAttribute('data-panel-open', 'true');
    detail.hidden = false;
    fitPanel();
    paintSelection();
    title.focus({ preventScroll: true });
  }
  on(close, 'click', () => { if (active && !disposed) clear(true); });
  for (const d of DOMAINS) {
    const node = make('article', `os-domain-node os-domain-${d.id}`);
    node.setAttribute('data-domain', d.id);
    const quiet = ['cordis', 'kalliope', 'e3'].includes(d.id);
    node.setAttribute('data-material', quiet ? 'quiet' : 'standard');
    const [x, y, w, h] = POSITIONS[d.id];
    Object.assign(node.style, { left: `${x / 12}%`, top: `${y / 6.2}%`, width: `${w / 12}%`, height: `${h / 6.2}%` });
    const bubble = svg('svg', { viewBox: '0 0 300 220', preserveAspectRatio: 'none', class: 'os-domain-material', 'aria-hidden': 'true' });
    const shape = d.id === 'ec' ? 'path' : 'ellipse';
    const geometry = d.id === 'ec'
      ? { d: 'M10 114C5 65 47 26 117 13C193 0 274 25 288 76C310 132 271 181 208 199C146 219 64 204 31 170C17 157 10 137 10 114Z' }
      : { cx: 150, cy: 110, rx: 146, ry: 106 };
    bubble.appendChild(svg(shape, { ...geometry, class: 'os-domain-halo', fill: 'none',
      'stroke-width': d.id === 'ec' ? 6 : 5, opacity: d.id === 'ec' ? .38 : .25, filter: ref('cell-halo') }));
    bubble.appendChild(svg(shape, { ...geometry, fill: ref(quiet ? 'cell-quiet' : 'cell'),
      stroke: ref(d.id === 'mk' ? 'rim-mk' : quiet ? 'rim-quiet' : 'rim'), 'stroke-width': 1.4, 'vector-effect': 'non-scaling-stroke' }));
    node.appendChild(bubble);
    const heading = make('h2', 'os-domain-heading');
    const selectButton = button('os-domain-select');
    selectButton.setAttribute('aria-controls', detail.id);
    selectButton.setAttribute('aria-expanded', 'false');
    selectButton.setAttribute('aria-pressed', 'false');
    selectButton.setAttribute('aria-label', `${d.title}: domain details and architectural relationships`);
    const icon = svg('svg', { viewBox: '0 0 32 32', class: 'os-domain-icon', 'aria-hidden': 'true' });
    icon.appendChild(svg('path', { d: ICONS[d.id], ...(d.id === 'ec' ? { transform: 'translate(1 1) scale(.91)' } : {}) }));
    if (d.id === 'ec') icon.appendChild(svg('circle', { cx: 15, cy: 16, r: 5 }));
    selectButton.appendChild(icon);
    selectButton.appendChild(make('span', '', d.title));
    const information = svg('svg', { viewBox: '0 0 20 20', class: 'os-domain-information', 'aria-hidden': 'true', focusable: 'false' });
    information.appendChild(svg('circle', { cx: 10, cy: 10, r: 8 }));
    information.appendChild(svg('path', { d: 'M10 9v5M10 6v.5' }));
    selectButton.appendChild(information);
    selectButton.title = 'Explore domain information and architectural relationships';
    heading.appendChild(selectButton);
    node.appendChild(heading);
    if (d.identity) node.appendChild(make('div', 'os-domain-identity', d.identity));
    const strip = d.destinations.length ? button('os-domain-strip', `${d.role} ›`)
      : make('div', 'os-domain-strip os-domain-info', `${d.role}${d.id === 'm2' ? '' : ' ⊘'}`);
    if (d.destinations.length) {
      strip.setAttribute('aria-label', `${d.title}: available UI functions`);
      if (d.destinations.length > 1) {
        strip.setAttribute('aria-controls', chooser.id);
        strip.setAttribute('aria-haspopup', 'menu');
        strip.setAttribute('aria-expanded', 'false');
        on(strip, 'click', () => openFunctions(d, strip));
        on(strip, 'keydown', (event) => {
          if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
            event.preventDefault();
            if (functionOpener === strip) closeFunctions(false);
            openFunctions(d, strip, event.key === 'ArrowUp');
          }
        });
      } else on(strip, 'click', () => navigateTo(d.destinations[0]));
    } else strip.title = 'Informational role; no UI destination';
    on(selectButton, 'click', () => select(d.id, selectButton));
    node.appendChild(strip);
    map.appendChild(node);
    nodes.set(d.id, { node, select: selectButton, strip });
  }
  paintSelection();
  const footerWave = svg('svg', { viewBox: '0 0 1200 130', preserveAspectRatio: 'none', class: 'os-home-wave', 'aria-hidden': 'true' });
  const wavePath = 'M-20 105Q225 16 475 72T880 71T1220 24';
  footerWave.appendChild(svg('path', { d: wavePath, fill: 'none', stroke: ref('lower-wave'), 'stroke-width': 12, filter: ref('wave-blur'), opacity: .4 }));
  footerWave.appendChild(svg('path', { d: wavePath, fill: 'none', stroke: ref('lower-wave'), 'stroke-width': 2 }));
  footerWave.appendChild(svg('path', { d: 'M-20 118Q225 53 475 89T880 90T1220 41', fill: 'none', stroke: ref('lower-wave'), 'stroke-width': 1, opacity: .38 }));
  return {
    stage, viewport, composition, footerWave,
    activate() { if (!disposed) active = true; },
    deactivate() { active = false; closeFunctions(false); clear(false); },
    dispose() {
      if (disposed) return;
      active = false;
      closeFunctions(false);
      clear(false);
      disposed = true;
      for (const [n, type, fn, capture] of handlers) n.removeEventListener(type, fn, capture);
      handlers.length = 0;
    },
  };
}
