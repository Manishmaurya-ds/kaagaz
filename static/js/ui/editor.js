// Page editor used by Edit, Annotate, Sign, Redact and Make-fillable.
// Items are stored in page fractions (0..1, top-left origin) so they are independent of screen size.
import { pageUrl } from '../api.js';
import { $, $$, esc, h, icon, imageToDataURL, modal, pickFile, readAsDataURL, store, toast } from '../util.js';

const TOOLSETS = {
  edit: ['select', 'text', 'image', 'rect', 'ellipse', 'arrow', 'pen', 'whiteout', 'highlight', 'check', 'cross'],
  annotate: ['select', 'highlight', 'pen', 'note', 'text', 'arrow', 'line', 'rect', 'ellipse'],
  sign: ['select', 'signature', 'text', 'date', 'check', 'cross'],
  redact: ['select', 'redact'],
  fields: ['select', 'f-text', 'f-multiline', 'f-checkbox', 'f-dropdown', 'f-date', 'f-signature'],
};
const TOOLDEF = {
  select: ['pointer', 'Select'], text: ['typography', 'Text'], image: ['photo-plus', 'Image'], rect: ['square', 'Box'],
  ellipse: ['circle', 'Circle'], arrow: ['arrow-narrow-right', 'Arrow'], line: ['line', 'Line'], pen: ['brush', 'Draw'],
  whiteout: ['eraser', 'White-out'], highlight: ['highlight', 'Highlight'], check: ['check', 'Tick'], cross: ['x', 'Cross'],
  note: ['note', 'Note'], signature: ['signature', 'Signature'], date: ['calendar', 'Date'], redact: ['square', 'Black out'],
  'f-text': ['letter-case', 'Text field'], 'f-multiline': ['list-details', 'Text area'], 'f-checkbox': ['checkbox', 'Checkbox'],
  'f-dropdown': ['selector', 'Dropdown'], 'f-date': ['calendar', 'Date'], 'f-signature': ['signature', 'Sign box'],
};
const COLORS = ['#111111', '#d32f2f', '#2845e6', '#0e9f6e', '#f59e0b', '#7c3aed', '#ffffff'];
const BOXY = new Set(['rect', 'ellipse', 'whiteout', 'highlight', 'redact', 'field', 'image', 'signature', 'note', 'check', 'cross']);
let uid = 1;

export function mount(host, { tool, files, refresh }) {
  const mode = tool.preset.mode || 'edit';
  const file = files[0];
  const sizes = file.sizes || [];
  const items = [];
  const history = [];
  let current = mode === 'fields' ? 'f-text' : mode === 'redact' ? 'redact' : 'select';
  let selected = null;
  let editing = null;
  const defaults = { color: mode === 'annotate' ? '#d32f2f' : '#111111', size: 14, width: 2.5, font: 'sans', bold: false };

  const wrap = h(`<div></div>`);
  const bar = h(`<div class="editor-bar" role="toolbar" aria-label="Editing tools"></div>`);
  for (const t of TOOLSETS[mode]) {
    const [ic, label] = TOOLDEF[t];
    const b = h(`<button type="button" class="tb" data-t="${t}" title="${label}">${icon(ic)}<span>${label}</span></button>`);
    b.onclick = () => setTool(t);
    bar.append(b);
  }
  bar.append(h('<span class="tb-sep"></span>'));
  const undoBtn = h(`<button type="button" class="tb" title="Undo">${icon('arrow-back-up')}<span>Undo</span></button>`);
  undoBtn.onclick = undo;
  bar.append(undoBtn);
  const props = h('<div class="props" hidden></div>');
  const hint = h(`<div class="note">${icon('info-circle')}<span></span></div>`);
  const pagesEl = h('<div class="epages"></div>');
  wrap.append(bar, props, hint, pagesEl);
  host.append(wrap);

  // ---- pages
  const layers = [];
  for (let p = 0; p < (file.pages || 0); p++) {
    const [W, H] = sizes[p] || [595, 842];
    const pg = h(`<div class="epage" style="aspect-ratio:${W}/${H}"><span class="plabel">Page ${p + 1}</span>
      <img alt="Page ${p + 1}" draggable="false" loading="${p < 2 ? 'eager' : 'lazy'}" src="${pageUrl(file.id, p, Math.min(1800, 900 * (devicePixelRatio || 1)))}">
      <div class="layer" data-p="${p}"><svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none"></svg></div></div>`);
    const layer = $('.layer', pg);
    layer.W = W; layer.H = H; layer.p = p;
    layers.push(layer);
    pagesEl.append(pg);
    layer.addEventListener('pointerdown', (e) => onLayerDown(e, layer));
  }
  const ro = new ResizeObserver(() => drawAll());
  layers.forEach((l) => ro.observe(l));

  function setTool(t) {
    if (t === 'image') return addImage();
    if (t === 'signature') return addSignature();
    current = t;
    $$('.tb', bar).forEach((b) => b.classList.toggle('on', b.dataset.t === t));
    const drawing = t !== 'select';
    layers.forEach((l) => l.classList.toggle('drawing', drawing));
    const tips = {
      select: mode === 'sign' && !items.length ? 'Tap Signature to draw, type or upload your signature. Then drag it into place.' : 'Tap an item to select it. Drag to move, use the round handle to resize. Tap text twice to change it.',
      text: 'Tap where you want to type.', pen: 'Draw with your finger or mouse.', highlight: 'Drag over the text you want to highlight.',
      whiteout: 'Drag over the part you want to cover with white.', redact: 'Drag over everything you want to hide. It will be blacked out for real.',
      arrow: 'Drag from start to end.', line: 'Drag from start to end.', note: 'Tap where the note should go.',
      date: 'Tap where the date should go.', check: 'Tap to place a tick.', cross: 'Tap to place a cross.',
      rect: 'Drag to draw a box.', ellipse: 'Drag to draw a circle.',
    };
    const tip = t.startsWith('f-') ? 'Drag on the page to draw a form field where people will type.' : tips[t] || '';
    $('span', hint).textContent = tip;
    hint.hidden = !tip;
  }

  // ---- history
  const snap = () => { history.push(JSON.stringify(items)); if (history.length > 80) history.shift(); };
  function undo() {
    if (!history.length) return toast('Nothing to undo');
    const prev = JSON.parse(history.pop());
    items.splice(0, items.length, ...prev);
    select(null);
    drawAll();
  }

  // ---- geometry helpers
  const frac = (e, layer) => {
    const r = layer.getBoundingClientRect();
    return [Math.min(1, Math.max(0, (e.clientX - r.left) / r.width)), Math.min(1, Math.max(0, (e.clientY - r.top) / r.height))];
  };
  const scaleOf = (layer) => layer.clientWidth / layer.W; // CSS px per PDF point

  // ---- creating items with the pointer
  function onLayerDown(e, layer) {
    if (e.target.closest('.it') || e.target.classList?.contains('hit')) return;
    if (editing) { finishEdit(); return; }
    if (current === 'select') { select(null); return; }
    e.preventDefault();
    const [x, y] = frac(e, layer);
    const p = layer.p;
    const t = current;
    if (['text', 'date'].includes(t)) {
      snap();
      const today = new Date().toLocaleDateString('en-IN', { day: '2-digit', month: '2-digit', year: 'numeric' });
      const it = add({ type: 'text', page: p, x, y: y - 0.01, text: t === 'date' ? today : '', size: defaults.size, color: defaults.color, font: defaults.font, bold: defaults.bold });
      if (t === 'text') startEdit(it); else setTool('select');
      return;
    }
    if (t === 'note') {
      snap();
      const it = add({ type: 'note', page: p, x, y, w: 0.3, h: 0.07, text: 'Note', size: 10, color: '#333333' });
      setTool('select');
      startEdit(it);
      return;
    }
    if (t === 'check' || t === 'cross') {
      snap();
      const s = 0.035;
      add({ type: t, page: p, x: x - s / 2, y: y - (s * layer.W / layer.H) / 2, w: s, h: s * layer.W / layer.H, color: t === 'check' ? '#0e9f6e' : '#d32f2f' });
      return;
    }
    snap();
    layer.setPointerCapture(e.pointerId);
    let it;
    if (t === 'pen') it = add({ type: 'path', page: p, points: [[x, y]], color: defaults.color, width: defaults.width }, false);
    else if (t === 'arrow' || t === 'line') it = add({ type: t, page: p, x, y, x2: x, y2: y, color: defaults.color, width: defaults.width }, false);
    else {
      const map = { rect: 'rect', ellipse: 'ellipse', whiteout: 'whiteout', highlight: 'highlight', redact: 'redact' };
      const base = { page: p, x, y, w: 0, h: 0 };
      if (t.startsWith('f-')) {
        const ftype = t.slice(2);
        const n = items.filter((i) => i.type === 'field').length + 1;
        it = add({ ...base, type: 'field', ftype, name: `${ftype === 'checkbox' ? 'check' : ftype}${n}`, options: ftype === 'dropdown' ? ['Option 1', 'Option 2'] : [] }, false);
      } else {
        it = add({ ...base, type: map[t], color: t === 'highlight' ? '#ffe14d' : defaults.color, width: defaults.width, fill: null }, false);
      }
    }
    const sx = x; const sy = y;
    const move = (ev) => {
      const [mx, my] = frac(ev, layer);
      if (it.type === 'path') it.points.push([+mx.toFixed(4), +my.toFixed(4)]);
      else if (it.type === 'arrow' || it.type === 'line') { it.x2 = mx; it.y2 = my; }
      else { it.x = Math.min(sx, mx); it.y = Math.min(sy, my); it.w = Math.abs(mx - sx); it.h = Math.abs(my - sy); }
      drawItem(it);
    };
    const up = () => {
      layer.removeEventListener('pointermove', move);
      layer.removeEventListener('pointerup', up);
      layer.removeEventListener('pointercancel', up);
      if (BOXY.has(it.type) && (it.w < 0.01 || it.h < 0.006)) { // a tap: use a sensible default size
        const dw = it.type === 'field' ? (it.ftype === 'checkbox' ? 0.03 : 0.3) : it.type === 'highlight' ? 0.3 : 0.2;
        const dh = it.type === 'field' ? (it.ftype === 'checkbox' ? 0.03 * layer.W / layer.H : it.ftype === 'multiline' ? 0.08 : 0.028) : it.type === 'highlight' ? 0.018 : 0.08;
        it.w = dw; it.h = dh;
        it.x = Math.min(it.x, 1 - dw); it.y = Math.min(it.y, 1 - dh);
      }
      if (it.type === 'path' && it.points.length < 2) { remove(it); history.pop(); return; }
      if ((it.type === 'arrow' || it.type === 'line') && Math.hypot(it.x2 - it.x, it.y2 - it.y) < 0.01) { it.x2 = it.x + 0.15; it.y2 = it.y; }
      drawItem(it);
      if (current !== 'pen' && !current.startsWith('f-') && current !== 'redact' && current !== 'highlight' && current !== 'whiteout') select(it);
      refresh();
    };
    layer.addEventListener('pointermove', move);
    layer.addEventListener('pointerup', up);
    layer.addEventListener('pointercancel', up);
  }

  function add(it, sel = true) {
    it.id = uid++;
    items.push(it);
    drawItem(it);
    if (sel) select(it);
    refresh();
    return it;
  }
  function remove(it) {
    const i = items.indexOf(it);
    if (i >= 0) items.splice(i, 1);
    it.el?.remove();
    it.svg?.remove();
    if (selected === it) select(null);
    refresh();
  }

  // ---- drawing
  function drawAll() {
    layers.forEach((l) => { $$('.it', l).forEach((x) => x.remove()); $('svg', l).innerHTML = ''; });
    items.forEach((it) => { it.el = null; it.svg = null; drawItem(it); });
    if (selected) select(selected);
  }

  function drawItem(it) {
    const layer = layers[it.page];
    const s = scaleOf(layer);
    if (['path', 'line', 'arrow'].includes(it.type)) return drawStroke(it, layer);
    let el = it.el;
    if (!el) {
      el = h('<div class="it"></div>');
      it.el = el;
      layer.append(el);
      el.addEventListener('pointerdown', (e) => onItemDown(e, it));
      el.addEventListener('dblclick', () => { if (it.type === 'text' || it.type === 'note') startEdit(it); });
    }
    el.className = `it ${BOXY.has(it.type) ? 'box' : ''} ${it.type === 'text' ? 'txt' : ''} ${it.type}${selected === it ? ' sel' : ''}`;
    el.style.left = `${it.x * 100}%`;
    el.style.top = `${it.y * 100}%`;
    if (it.w != null) { el.style.width = `${it.w * 100}%`; el.style.height = `${it.h * 100}%`; }
    if (it.type === 'text') {
      el.style.fontSize = `${it.size * s}px`;
      el.style.color = it.color;
      el.style.fontWeight = it.bold ? '700' : '400';
      el.style.fontFamily = it.font === 'serif' ? 'Georgia, "DejaVu Serif", serif' : it.font === 'mono' ? 'var(--mono)' : '"DejaVu Sans", Arial, sans-serif';
      el.style.lineHeight = '1.2';
      if (editing !== it) el.textContent = it.text || ' ';
    } else if (it.type === 'note') {
      el.style.fontSize = `${it.size * s}px`;
      if (editing !== it) el.textContent = it.text;
    } else if (it.type === 'rect' || it.type === 'ellipse') {
      el.style.border = `${Math.max(1, it.width * s)}px solid ${it.color}`;
      el.style.background = it.fill || 'transparent';
      el.style.borderRadius = it.type === 'ellipse' ? '50%' : '0';
    } else if (it.type === 'whiteout') {
      el.style.background = '#fff';
      el.style.boxShadow = '0 0 0 1px rgba(0,0,0,.12)';
    } else if (it.type === 'highlight') {
      el.style.background = it.color;
      el.style.opacity = '.4';
      el.style.mixBlendMode = 'multiply';
    } else if (it.type === 'image' || it.type === 'signature') {
      if (!el.querySelector('img')) el.innerHTML = `<img alt="" draggable="false" src="${it.src}">`;
    } else if (it.type === 'check' || it.type === 'cross') {
      el.innerHTML = `<svg viewBox="0 0 10 10" width="100%" height="100%" style="overflow:visible"><path d="${it.type === 'check' ? 'M1 5.5 L4 8.5 L9 1.5' : 'M1.5 1.5 L8.5 8.5 M8.5 1.5 L1.5 8.5'}" fill="none" stroke="${it.color}" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/></svg>`;
    } else if (it.type === 'field') {
      el.textContent = `${it.ftype === 'checkbox' ? '☐' : it.ftype === 'dropdown' ? '▾ ' : ''}${it.name}`;
      el.style.fontSize = `${Math.max(8, 9 * s)}px`;
    }
    if (BOXY.has(it.type) && !el.querySelector('.rz')) {
      const rz = h('<span class="rz" aria-hidden="true"></span>');
      rz.addEventListener('pointerdown', (e) => onResize(e, it));
      el.append(rz);
    } else if (it.type === 'text' && !el.querySelector('.rz') && editing !== it) {
      const rz = h('<span class="rz" aria-hidden="true"></span>');
      rz.addEventListener('pointerdown', (e) => onResize(e, it));
      el.append(rz);
    }
  }

  function drawStroke(it, layer) {
    const svg = $('svg', layer);
    const NS = 'http://www.w3.org/2000/svg';
    if (!it.svg) {
      it.svg = document.createElementNS(NS, 'g');
      svg.append(it.svg);
    }
    const W = layer.W; const H = layer.H;
    let d;
    if (it.type === 'path') d = it.points.map(([x, y], i) => `${i ? 'L' : 'M'}${(x * W).toFixed(1)} ${(y * H).toFixed(1)}`).join(' ');
    else d = `M${it.x * W} ${it.y * H} L${it.x2 * W} ${it.y2 * H}`;
    let head = '';
    if (it.type === 'arrow') {
      const x1 = it.x2 * W; const y1 = it.y2 * H;
      const a = Math.atan2(y1 - it.y * H, x1 - it.x * W);
      const L = Math.max(8, it.width * 4);
      head = `<path d="M${x1} ${y1} L${x1 - L * Math.cos(a - 0.45)} ${y1 - L * Math.sin(a - 0.45)} L${x1 - L * Math.cos(a + 0.45)} ${y1 - L * Math.sin(a + 0.45)} Z" fill="${it.color}"/>`;
    }
    const selStyle = selected === it ? `<path d="${d}" stroke="#2845e6" stroke-opacity=".35" stroke-width="${it.width + 6}" fill="none" stroke-linecap="round" stroke-linejoin="round"/>` : '';
    it.svg.innerHTML = `${selStyle}<path d="${d}" stroke="${it.color}" stroke-width="${it.width}" fill="none" stroke-linecap="round" stroke-linejoin="round"/>${head}
      <path class="hit" d="${d}" stroke="transparent" stroke-width="${Math.max(14, it.width + 10)}" fill="none"/>`;
    it.svg.querySelector('.hit').addEventListener('pointerdown', (e) => onItemDown(e, it));
  }

  // ---- select / move / resize
  function select(it) {
    const prev = selected;
    selected = it;
    if (prev && prev !== it) drawItem(prev);
    if (it) drawItem(it);
    renderProps();
  }

  function onItemDown(e, it) {
    if (editing === it) return;
    e.stopPropagation();
    e.preventDefault();
    if (editing) finishEdit();
    const wasSel = selected === it;
    select(it);
    const layer = layers[it.page];
    const [sx, sy] = frac(e, layer);
    const start = JSON.parse(JSON.stringify(it));
    let moved = false;
    const target = e.currentTarget;
    target.setPointerCapture(e.pointerId);
    const move = (ev) => {
      const [mx, my] = frac(ev, layer);
      const dx = mx - sx; const dy = my - sy;
      if (!moved && Math.hypot(dx, dy) < 0.004) return;
      if (!moved) { snap(); moved = true; }
      if (it.type === 'path') it.points = start.points.map(([x, y]) => [x + dx, y + dy]);
      else if (it.type === 'line' || it.type === 'arrow') { it.x = start.x + dx; it.y = start.y + dy; it.x2 = start.x2 + dx; it.y2 = start.y2 + dy; }
      else { it.x = start.x + dx; it.y = start.y + dy; }
      drawItem(it);
    };
    const up = () => {
      target.removeEventListener('pointermove', move);
      target.removeEventListener('pointerup', up);
      target.removeEventListener('pointercancel', up);
      if (!moved && wasSel && (it.type === 'text' || it.type === 'note')) startEdit(it);
    };
    target.addEventListener('pointermove', move);
    target.addEventListener('pointerup', up);
    target.addEventListener('pointercancel', up);
  }

  function onResize(e, it) {
    e.stopPropagation();
    e.preventDefault();
    snap();
    const layer = layers[it.page];
    const el = it.el;
    const r0 = el.getBoundingClientRect();
    const lr = layer.getBoundingClientRect();
    const size0 = it.size;
    const ratio = it.w && it.h ? it.h / it.w : null;
    const keep = ['image', 'signature', 'check', 'cross'].includes(it.type);
    e.target.setPointerCapture(e.pointerId);
    const move = (ev) => {
      const w = Math.max(8, ev.clientX - r0.left);
      const hh = Math.max(6, ev.clientY - r0.top);
      if (it.type === 'text') {
        it.size = Math.max(5, Math.min(120, size0 * (w / r0.width)));
      } else {
        it.w = w / lr.width;
        it.h = keep && ratio ? it.w * ratio : hh / lr.height;
      }
      drawItem(it);
    };
    const up = () => { e.target.removeEventListener('pointermove', move); e.target.removeEventListener('pointerup', up); renderProps(); };
    e.target.addEventListener('pointermove', move);
    e.target.addEventListener('pointerup', up);
  }

  // ---- text editing
  function startEdit(it) {
    editing = it;
    const el = it.el;
    $('.rz', el)?.remove();
    el.contentEditable = 'true';
    el.textContent = it.text || '';
    el.focus();
    const range = document.createRange();
    range.selectNodeContents(el);
    const sel = getSelection();
    sel.removeAllRanges();
    sel.addRange(range);
    el.onblur = () => finishEdit();
    el.onkeydown = (e) => { if (e.key === 'Escape') { e.preventDefault(); el.blur(); } };
  }
  function finishEdit() {
    const it = editing;
    if (!it) return;
    editing = null;
    it.text = it.el.innerText.replace(/\n$/, '');
    it.el.contentEditable = 'false';
    it.el.onblur = null;
    if (!it.text.trim()) { remove(it); return; }
    drawItem(it);
    if (current === 'text') setTool('select');
    refresh();
  }

  // ---- properties bar
  function renderProps() {
    const it = selected;
    props.innerHTML = '';
    props.hidden = !it;
    if (!it) return;
    const colorable = !['image', 'signature', 'whiteout', 'redact', 'field'].includes(it.type);
    if (colorable) {
      const row = h('<div class="color-row"></div>');
      const palette = it.type === 'highlight' ? ['#ffe14d', '#7dd3fc', '#86efac', '#f9a8d4'] : COLORS;
      palette.forEach((c) => {
        const b = h(`<button type="button" class="swatch ${it.color === c ? 'on' : ''}" style="background:${c}" aria-label="Colour ${c}"></button>`);
        b.onclick = () => { snap(); it.color = c; defaults.color = it.type === 'highlight' ? defaults.color : c; drawItem(it); renderProps(); };
        row.append(b);
      });
      props.append(row);
    }
    if (it.type === 'text' || it.type === 'note') {
      const sz = h(`<label class="small">Size <input type="range" min="6" max="72" step="1" value="${it.size}"></label>`);
      $('input', sz).oninput = (e) => { it.size = +e.target.value; defaults.size = it.size; drawItem(it); };
      $('input', sz).onchange = () => snap();
      props.append(sz);
    }
    if (it.type === 'text') {
      const b = h(`<button type="button" class="btn sm ${it.bold ? 'primary' : ''}" aria-label="Bold">${icon('bold')}</button>`);
      b.onclick = () => { snap(); it.bold = !it.bold; defaults.bold = it.bold; drawItem(it); renderProps(); };
      const f = h(`<select class="input sm" style="width:auto"><option value="sans">Sans</option><option value="serif">Serif</option><option value="mono">Mono</option></select>`);
      f.value = it.font;
      f.onchange = () => { snap(); it.font = f.value; defaults.font = f.value; drawItem(it); };
      const ed = h(`<button type="button" class="btn sm" aria-label="Edit text">${icon('pencil')}<span class="lbl-t">Edit text</span></button>`);
      ed.onclick = () => startEdit(it);
      props.append(b, f, ed);
    }
    if (['rect', 'ellipse', 'line', 'arrow', 'path'].includes(it.type)) {
      const w = h(`<label class="small">Thickness <input type="range" min="0.5" max="14" step="0.5" value="${it.width}"></label>`);
      $('input', w).oninput = (e) => { it.width = +e.target.value; defaults.width = it.width; drawItem(it); };
      props.append(w);
    }
    if (it.type === 'rect' || it.type === 'ellipse') {
      const fl = h(`<label class="switch small" style="gap:8px"><span>Fill</span><input type="checkbox" ${it.fill ? 'checked' : ''}><i></i></label>`);
      $('input', fl).onchange = (e) => { snap(); it.fill = e.target.checked ? it.color + '33' : null; drawItem(it); };
      props.append(fl);
    }
    if (it.type === 'field') {
      const nm = h(`<input class="input sm" style="width:150px" aria-label="Field name" value="${esc(it.name)}">`);
      nm.oninput = () => { it.name = nm.value.replace(/[^\w\- ]/g, ''); drawItem(it); };
      props.append(h('<span class="small muted">Name</span>'), nm);
      if (it.ftype === 'dropdown') {
        const op = h(`<input class="input sm" style="min-width:200px;flex:1" aria-label="Choices" value="${esc(it.options.join(', '))}">`);
        op.oninput = () => { it.options = op.value.split(',').map((x) => x.trim()).filter(Boolean); };
        props.append(h('<span class="small muted">Choices</span>'), op);
      }
    }
    const spacer = h('<span style="flex:1 1 0;min-width:4px"></span>');
    const dup = h(`<button type="button" class="btn sm ghost" aria-label="Copy">${icon('copy')}<span class="lbl-t">Copy</span></button>`);
    dup.onclick = () => {
      snap();
      const c = JSON.parse(JSON.stringify({ ...it, el: undefined, svg: undefined }));
      delete c.el; delete c.svg;
      const off = 0.02;
      if (c.points) c.points = c.points.map(([x, y]) => [x + off, y + off]);
      c.x = (c.x || 0) + off; c.y = (c.y || 0) + off;
      if (c.x2 != null) { c.x2 += off; c.y2 += off; }
      if (c.type === 'field') c.name = c.name + '_2';
      add(c);
    };
    const del = h(`<button type="button" class="btn sm danger" aria-label="Delete">${icon('trash')}<span class="lbl-t">Delete</span></button>`);
    del.onclick = () => { snap(); remove(it); };
    props.append(spacer, dup, del);
  }

  // ---- images and signatures
  function visiblePage() {
    let best = 0; let bestArea = -1;
    layers.forEach((l, i) => {
      const r = l.getBoundingClientRect();
      const vis = Math.max(0, Math.min(r.bottom, innerHeight) - Math.max(r.top, 0));
      if (vis > bestArea) { bestArea = vis; best = i; }
    });
    return best;
  }
  function placeImage(type, url, iw, ih) {
    const p = visiblePage();
    const layer = layers[p];
    const w = type === 'signature' ? 0.28 : 0.4;
    const hh = w * (ih / iw) * (layer.W / layer.H);
    const r = layer.getBoundingClientRect();
    const cy = Math.min(0.85, Math.max(0.05, ((innerHeight / 2) - r.top) / r.height - hh / 2));
    snap();
    add({ type, page: p, x: (1 - w) / 2, y: cy, w, h: hh, src: url });
    setTool('select');
  }
  async function addImage() {
    const [f] = await pickFile('image/*');
    if (!f) return;
    try {
      const { url, w, h: hh } = await imageToDataURL(f, 1800);
      placeImage('image', url, w, hh);
    } catch (e) { toast('That image could not be opened.', true); }
  }
  async function addSignature() {
    const sig = await signatureDialog();
    if (sig) placeImage('signature', sig.url, sig.w, sig.h);
  }

  setTool(current);
  return {
    canRun: () => items.length > 0,
    validate: () => (items.length || (mode === 'redact') ? null : 'Add something to the page first.'),
    values: () => {
      if (editing) finishEdit();
      return { items: items.map(({ el, svg, id, ...rest }) => rest) };
    },
  };
}

// ---------------------------------------------------------------- signature dialog
function trimCanvas(c) {
  const ctx = c.getContext('2d');
  const { data, width, height } = ctx.getImageData(0, 0, c.width, c.height);
  let x0 = width; let y0 = height; let x1 = 0; let y1 = 0;
  for (let y = 0; y < height; y++) {
    for (let x = 0; x < width; x++) {
      if (data[(y * width + x) * 4 + 3] > 10) { if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y; }
    }
  }
  if (x1 <= x0 || y1 <= y0) return null;
  const pad = 6;
  const out = document.createElement('canvas');
  out.width = x1 - x0 + pad * 2; out.height = y1 - y0 + pad * 2;
  out.getContext('2d').drawImage(c, x0 - pad, y0 - pad, out.width, out.height, 0, 0, out.width, out.height);
  return { url: out.toDataURL('image/png'), w: out.width, h: out.height };
}

export async function signatureDialog() {
  const saved = store.get('signatures', []);
  const body = h(`<div>
    ${saved.length ? '<div class="small muted" style="margin-bottom:6px">Saved on this device</div><div class="saved-sigs"></div>' : ''}
    <div class="tabs"><button class="on" data-tab="draw">Draw</button><button data-tab="type">Type</button><button data-tab="upload">Upload</button></div>
    <div data-pane="draw"><canvas class="sigpad"></canvas>
      <div class="toolbar-row" style="margin-top:8px"><div class="color-row"><button class="swatch on" data-c="#111111" style="background:#111"></button><button class="swatch" data-c="#1e3a8a" style="background:#1e3a8a"></button><button class="swatch" data-c="#b91c1c" style="background:#b91c1c"></button></div><span class="grow"></span><button class="btn sm ghost" data-clear>${icon('trash')} Clear</button></div></div>
    <div data-pane="type" hidden><input class="input" placeholder="Type your name" maxlength="40"><div class="seg" style="margin-top:10px" data-fonts></div></div>
    <div data-pane="upload" hidden><button class="btn" data-up>${icon('file-upload')} Choose a photo of your signature</button>
      <p class="small muted">Sign on white paper and take a clear photo. The white background is removed automatically.</p><div data-prev></div></div>
    <label class="switch small" style="margin-top:12px"><span>Remember this signature on this device</span><input type="checkbox" data-save checked><i></i></label>
  </div>`);
  let tab = 'draw';
  let color = '#111111';
  let picked = null;
  let uploaded = null;
  if (saved.length) {
    const box = $('.saved-sigs', body);
    saved.forEach((s, i) => {
      const b = h(`<button type="button" title="Use this signature"><img alt="Saved signature ${i + 1}" src="${s.url}"></button>`);
      b.onclick = () => { picked = s; $('[data-a=ok]', body.closest('.modal')).click(); };
      box.append(b);
    });
  }
  $$('.tabs button', body).forEach((b) => b.onclick = () => {
    tab = b.dataset.tab;
    $$('.tabs button', body).forEach((x) => x.classList.toggle('on', x === b));
    $$('[data-pane]', body).forEach((p) => { p.hidden = p.dataset.pane !== tab; });
    if (tab === 'type') $('[data-pane=type] input', body).focus();
  });
  // draw pad
  const pad = $('.sigpad', body);
  let ctx; let drawing = false; let last = null; let inked = false;
  setTimeout(() => {
    const r = pad.getBoundingClientRect();
    pad.width = r.width * 2; pad.height = r.height * 2;
    ctx = pad.getContext('2d');
    ctx.scale(2, 2);
    ctx.lineCap = 'round'; ctx.lineJoin = 'round';
  }, 30);
  const pos = (e) => { const r = pad.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; };
  pad.onpointerdown = (e) => { drawing = true; last = pos(e); pad.setPointerCapture(e.pointerId); };
  pad.onpointermove = (e) => {
    if (!drawing) return;
    const p = pos(e);
    const speed = Math.hypot(p[0] - last[0], p[1] - last[1]);
    ctx.strokeStyle = color;
    ctx.lineWidth = Math.max(1.6, 3.2 - speed * 0.06);
    ctx.beginPath(); ctx.moveTo(...last);
    ctx.quadraticCurveTo(last[0], last[1], (last[0] + p[0]) / 2, (last[1] + p[1]) / 2);
    ctx.lineTo(...p); ctx.stroke();
    last = p; inked = true;
  };
  pad.onpointerup = () => { drawing = false; };
  $$('[data-c]', body).forEach((b) => b.onclick = () => { color = b.dataset.c; $$('[data-c]', body).forEach((x) => x.classList.toggle('on', x === b)); });
  $('[data-clear]', body).onclick = () => { ctx.clearRect(0, 0, pad.width, pad.height); inked = false; };
  // type
  const fonts = ['"Segoe Script", "Brush Script MT", "Snell Roundhand", cursive', '"Lucida Handwriting", "Apple Chancery", cursive', 'Georgia, "Times New Roman", serif'];
  let font = fonts[0];
  const fbox = $('[data-fonts]', body);
  const tin = $('[data-pane=type] input', body);
  const drawFonts = () => {
    fbox.innerHTML = '';
    fonts.forEach((f, i) => {
      const b = h(`<button type="button" class="${f === font ? 'on' : ''}" style="font-family:${f.replace(/"/g, "'")};font-size:22px;${i === 2 ? 'font-style:italic' : ''}"></button>`);
      b.textContent = tin.value || 'Your name';
      b.onclick = () => { font = f; drawFonts(); };
      fbox.append(b);
    });
  };
  tin.oninput = drawFonts;
  drawFonts();
  // upload
  $('[data-up]', body).onclick = async () => {
    const [f] = await pickFile('image/*');
    if (!f) return;
    const url = await readAsDataURL(f);
    const img = await new Promise((res) => { const i = new Image(); i.onload = () => res(i); i.src = url; });
    const s = Math.min(1, 1200 / img.width);
    const c = document.createElement('canvas');
    c.width = img.width * s; c.height = img.height * s;
    const cx = c.getContext('2d');
    cx.drawImage(img, 0, 0, c.width, c.height);
    const d = cx.getImageData(0, 0, c.width, c.height);
    for (let i = 0; i < d.data.length; i += 4) {
      const lum = 0.299 * d.data[i] + 0.587 * d.data[i + 1] + 0.114 * d.data[i + 2];
      d.data[i + 3] = lum > 170 ? 0 : Math.min(255, (190 - lum) * 4);
    }
    cx.putImageData(d, 0, 0);
    uploaded = trimCanvas(c);
    $('[data-prev]', body).innerHTML = uploaded ? `<img alt="" src="${uploaded.url}" style="max-height:90px;background:#fff;border-radius:8px;border:1px solid var(--border);padding:6px">` : '<p class="small">No signature found in that photo.</p>';
  };

  const ok = await modal('Your signature', body, { ok: 'Use signature' });
  if (!ok) return null;
  let sig = picked;
  if (!sig) {
    if (tab === 'draw') {
      if (!inked) { toast('Draw your signature first.', true); return null; }
      sig = trimCanvas(pad);
    } else if (tab === 'type') {
      const name = tin.value.trim();
      if (!name) { toast('Type your name first.', true); return null; }
      const c = document.createElement('canvas');
      c.width = 1200; c.height = 300;
      const cx = c.getContext('2d');
      cx.fillStyle = '#111';
      cx.font = `${font.includes('Georgia') ? 'italic ' : ''}120px ${font}`;
      cx.textBaseline = 'middle';
      cx.fillText(name, 20, 150);
      sig = trimCanvas(c);
    } else {
      sig = uploaded;
    }
    if (sig && $('[data-save]', body).checked) {
      const list = store.get('signatures', []).filter((s) => s.url !== sig.url);
      list.unshift(sig);
      store.set('signatures', list.slice(0, 4));
    }
  }
  return sig;
}
