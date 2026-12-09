// Page grid: reorder (drag), rotate, select or remove pages. Works with touch and mouse.
import { pageUrl } from '../api.js';
import { $, $$, h, icon } from '../util.js';

const HINTS = {
  reorder: 'Drag pages to change the order. Use the buttons to rotate or delete.',
  assemble: 'Drag pages from all your files into the order you want. Delete the ones you don’t need.',
  remove: 'Tap the pages you want to remove.',
  select: 'Tap the pages you want to keep.',
  rotate: 'Tap the rotate button on a page, or select pages and choose an angle below.',
};

export function mount(host, { tool, files, refresh }) {
  const mode = tool.preset.mode || 'reorder';
  const items = [];
  files.forEach((f, fi) => {
    for (let p = 0; p < (f.pages || 0); p++) items.push({ f: fi, p, r: 0, selected: false, id: f.id, sz: f.sizes?.[p] });
  });
  const wrap = h(`<div class="panel"><div class="toolbar-row"><span class="grow muted small">${HINTS[mode]}</span></div><div class="pages"></div></div>`);
  const grid = $('.pages', wrap);
  const bar = $('.toolbar-row', wrap);
  if (['remove', 'select', 'rotate'].includes(mode)) {
    const all = h(`<button class="btn sm">${icon('checkbox')} Select all</button>`);
    const none = h(`<button class="btn sm ghost">Clear</button>`);
    all.onclick = () => { items.forEach((i) => { i.selected = true; }); draw(); };
    none.onclick = () => { items.forEach((i) => { i.selected = false; }); draw(); };
    bar.append(all, none);
  }
  if (mode === 'reorder' || mode === 'assemble') {
    const rev = h(`<button class="btn sm">${icon('arrows-sort')} Reverse</button>`);
    rev.onclick = () => { items.reverse(); draw(); };
    bar.append(rev);
  }

  function card(it) {
    const showRot = ['reorder', 'assemble', 'rotate'].includes(mode);
    const showDel = ['reorder', 'assemble'].includes(mode);
    const el = h(`<div class="pg ${it.selected ? 'sel' : ''}" data-k="${items.indexOf(it)}">
      <span class="check">${icon('check')}</span>
      <div class="im"><img alt="" loading="lazy" draggable="false" src="${pageUrl(it.id, it.p, 220)}" style="transform:rotate(${it.r}deg)"></div>
      ${files.length > 1 ? `<span class="fileno">${String.fromCharCode(65 + it.f)}</span>` : ''}
      <div class="no">${files.length > 1 ? String.fromCharCode(65 + it.f) + ' · ' : ''}${it.p + 1}</div>
      <div class="tools">${showRot ? `<button data-rot aria-label="Rotate">${icon('rotate-clockwise')}</button>` : ''}
      ${showDel ? `<button data-del aria-label="Delete page">${icon('trash')}</button>` : ''}</div></div>`);
    if (mode === 'remove' && it.selected) el.classList.add('del');
    el.addEventListener('click', (e) => {
      if (el.dataset.dragged) { delete el.dataset.dragged; return; }
      if (e.target.closest('[data-rot]')) { it.r = (it.r + 90) % 360; $('img', el).style.transform = `rotate(${it.r}deg)`; return; }
      if (e.target.closest('[data-del]')) { items.splice(items.indexOf(it), 1); draw(); refresh(); return; }
      if (['remove', 'select', 'rotate'].includes(mode)) {
        it.selected = !it.selected;
        el.classList.toggle('sel', it.selected);
        if (mode === 'remove') el.classList.toggle('del', it.selected);
        refresh();
      }
    });
    if (mode === 'reorder' || mode === 'assemble') enableDrag(el, it);
    return el;
  }

  function draw() {
    grid.innerHTML = '';
    items.forEach((it) => grid.append(card(it)));
  }

  function enableDrag(el, it) {
    let start = null; let ghost = null; let timer = null; let pid = null;
    el.addEventListener('pointerdown', (e) => {
      if (e.target.closest('button') || e.button > 0) return;
      start = { x: e.clientX, y: e.clientY };
      pid = e.pointerId;
      // touch: long-press to lift so normal scrolling still works
      if (e.pointerType === 'touch') timer = setTimeout(() => lift(e), 260);
    });
    el.addEventListener('pointermove', (e) => {
      if (!start || e.pointerId !== pid) return;
      if (!ghost && e.pointerType !== 'touch' && Math.hypot(e.clientX - start.x, e.clientY - start.y) > 6) lift(e);
      if (!ghost && e.pointerType === 'touch' && Math.hypot(e.clientX - start.x, e.clientY - start.y) > 10) { clearTimeout(timer); start = null; }
      if (ghost) move(e);
    });
    const end = () => {
      clearTimeout(timer);
      if (ghost) {
        ghost.remove();
        el.classList.remove('ghost');
        el.dataset.dragged = '1';
        const order = $$('.pg', grid).map((x) => items[Number(x.dataset.k)]);
        items.splice(0, items.length, ...order);
        draw();
      }
      start = null; ghost = null;
    };
    el.addEventListener('pointerup', end);
    el.addEventListener('pointercancel', end);
    function lift(e) {
      const r = el.getBoundingClientRect();
      ghost = el.cloneNode(true);
      ghost.classList.add('lift');
      ghost.style.width = `${r.width}px`;
      ghost.dataset.offx = e.clientX - r.left;
      ghost.dataset.offy = e.clientY - r.top;
      document.body.append(ghost);
      el.classList.add('ghost');
      el.setPointerCapture(pid);
      if (navigator.vibrate) navigator.vibrate(15);
      move(e);
    }
    function move(e) {
      e.preventDefault();
      ghost.style.left = `${e.clientX - ghost.dataset.offx}px`;
      ghost.style.top = `${e.clientY - ghost.dataset.offy}px`;
      const over = document.elementsFromPoint(e.clientX, e.clientY).find((x) => x.classList?.contains('pg') && x !== el && x !== ghost);
      if (over && over.parentElement === grid) {
        const r = over.getBoundingClientRect();
        const after = e.clientX > r.left + r.width / 2;
        if (after) over.after(el); else over.before(el);
      }
      if (e.clientY < 80) scrollBy(0, -12);
      if (e.clientY > innerHeight - 80) scrollBy(0, 12);
    }
  }

  draw();
  host.append(wrap);
  return {
    canRun: () => items.length > 0,
    validate() {
      if ((mode === 'remove' || mode === 'select') && !items.some((i) => i.selected) && !document.querySelector('#o_ranges')?.value) {
        return mode === 'remove' ? 'Tap the pages you want to remove.' : 'Tap the pages you want to extract.';
      }
      return null;
    },
    values() {
      return { pages: items.map((i) => ({ f: i.f, p: i.p, r: i.r, selected: i.selected })) };
    },
  };
}
