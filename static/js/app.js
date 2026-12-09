// Kaagaz frontend: home screen, routing and the generic tool page.
import * as api from './api.js';
import { $, $$, esc, fmtSize, h, icon, LANG_NAMES, modal, pickFile, showLimit, store, toast } from './util.js';
import { renderReport } from './ui/report.js';
import { renderSupport, supportNudge } from './ui/support.js';

const app = $('#app');
const S = { tools: [], byId: {}, cats: [], caps: {}, site: {}, pending: null, cat: 'all', q: '' };
const CLIENT_ONLY = new Set(['qr', 'password']);
const NO_FILE_UIS = new Set(['writer', 'qr', 'password', 'formbuilder', 'invoice_visual']);

// ---------------------------------------------------------------- theme & chrome
function setThemeIcon() {
  $('#themeBtn').innerHTML = icon(document.documentElement.dataset.theme === 'dark' ? 'sun' : 'moon');
}
$('#themeBtn').onclick = () => {
  const t = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
  document.documentElement.dataset.theme = t;
  store.set('theme', t);
  setThemeIcon();
};
setThemeIcon();
$('#ghBtn').innerHTML = icon('brand-github');
addEventListener('scroll', () => $('#topbar').classList.toggle('scrolled', scrollY > 4), { passive: true });
addEventListener('keydown', (e) => {
  if (e.key === '/' && !/INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName) && !document.activeElement.isContentEditable) {
    const s = $('#q');
    if (s) { e.preventDefault(); s.focus(); }
  }
});

// ---------------------------------------------------------------- routing
function route() {
  if (location.hash === '#/support' && S.site.donate) {
    document.title = 'Support Kaagaz';
    app.innerHTML = '';
    renderSupport(app, S.site);
    return;
  }
  const m = location.hash.match(/^#\/tool\/([\w-]+)/);
  if (m && S.byId[m[1]]) renderTool(S.byId[m[1]]);
  else renderHome();
}
addEventListener('hashchange', () => { scrollTo(0, 0); route(); });
export function go(toolId, files = null) {
  S.pending = files;
  if (location.hash === `#/tool/${toolId}`) route();
  else location.hash = `#/tool/${toolId}`;
}

// ---------------------------------------------------------------- home
function toolCard(t, catOverride) {
  const fav = store.get('favs', []).includes(t.id);
  const card = h(`<a class="card c-${catOverride || t.category}" href="#/tool/${t.id}">
    <span class="tile">${icon(t.icon)}</span>
    <span><h3>${esc(t.name)}</h3><p>${esc(t.desc)}</p></span>
    <button class="star ${fav ? 'on' : ''}" aria-label="${fav ? 'Remove from' : 'Add to'} favourites">${icon('star')}</button></a>`);
  card.querySelector('.star').onclick = (e) => {
    e.preventDefault();
    e.stopPropagation();
    const favs = store.get('favs', []);
    const i = favs.indexOf(t.id);
    if (i >= 0) favs.splice(i, 1); else favs.unshift(t.id);
    store.set('favs', favs);
    renderHome(true);
  };
  return card;
}

function matches(t, q) {
  if (!q) return true;
  const cat = S.cats.find((c) => c.id === t.category)?.name || '';
  const hay = `${t.name} ${t.desc} ${t.keywords} ${cat} ${t.accept.join(' ')}`.toLowerCase();
  return q.toLowerCase().split(/\s+/).every((w) => hay.includes(w));
}

function renderHome(keep = false) {
  document.title = 'Kaagaz: free PDF tools';
  const y = scrollY;
  const favs = store.get('favs', []).map((id) => S.byId[id]).filter(Boolean);
  const recent = store.get('recent', []).map((id) => S.byId[id]).filter(Boolean).slice(0, 4);
  app.innerHTML = '';
  app.append(h(`<section class="hero">
    <h1>Every PDF tool you need. <em>Free</em> for everyone.</h1>
    <p>Merge, split, compress, convert, edit, sign, OCR and make GST invoices. No sign-up, no watermarks, no limits.</p>
    <div class="badges"><span class="badge">${icon('circle-check')} ${S.tools.length} tools</span>
      <span class="badge">${icon('circle-check')} Files deleted after 1 hour</span>
      <span class="badge">${icon('circle-check')} Open source</span></div>
    <div class="search">${icon('search')}<input id="q" type="search" placeholder="Search tools, e.g. compress, Word, sign" autocomplete="off" aria-label="Search tools"><kbd>/</kbd></div>
  </section>`));
  const chips = h('<nav class="chips" aria-label="Categories"></nav>');
  [{ id: 'all', name: 'All tools' }, ...S.cats].forEach((c) => {
    const b = h(`<button class="chip ${S.cat === c.id ? 'on' : ''}">${esc(c.name)}</button>`);
    b.onclick = () => { S.cat = c.id; renderHome(true); };
    chips.append(b);
  });
  app.append(chips);
  const body = h('<div id="sections"></div>');
  app.append(body);
  const q = $('#q');
  q.value = S.q;
  const draw = () => {
    body.innerHTML = '';
    const list = S.tools.filter((t) => matches(t, S.q));
    if (S.q) {
      if (!list.length) body.append(h(`<p class="empty">No tool found for “${esc(S.q)}”.</p>`));
      else section(body, `Results`, list);
      return;
    }
    if (S.cat === 'all') {
      if (favs.length) section(body, 'Your favourites', favs);
      if (recent.length) section(body, 'Recently used', recent.filter((t) => !favs.includes(t)));
    }
    const cats = S.cat === 'all' ? S.cats : S.cats.filter((c) => c.id === S.cat);
    for (const c of cats) {
      const items = S.tools.filter((t) => t.category === c.id || t.also.includes(c.id));
      if (items.length) section(body, c.name, items, c.id);
    }
  };
  q.oninput = () => { S.q = q.value.trim(); draw(); };
  draw();
  if (keep) scrollTo(0, y);
  else if (matchMedia('(min-width: 700px)').matches) q.focus({ preventScroll: true });
}

function section(parent, title, tools, catId) {
  const s = h(`<section class="section"><div class="section-head"><h2>${esc(title)}</h2>
    ${catId === 'india' ? '<i class="india-stripe"></i>' : ''}<span>${tools.length}</span></div><div class="grid"></div></section>`);
  const g = s.querySelector('.grid');
  tools.forEach((t) => g.append(toolCard(t, catId && catId !== 'popular' && catId !== 'india' ? catId : null)));
  parent.append(s);
}

// ---------------------------------------------------------------- tool page
function acceptAttr(t) {
  if (!t.accept.length) return '';
  return t.accept.map((e) => '.' + e).join(',') + (t.accept.includes('jpg') ? ',image/*' : '');
}

function remember(t) {
  const r = store.get('recent', []).filter((x) => x !== t.id);
  r.unshift(t.id);
  store.set('recent', r.slice(0, 8));
}

async function renderTool(t) {
  document.title = `${t.name} · Kaagaz`;
  remember(t);
  const wide = ['editor', 'pages', 'writer', 'invoice', 'invoice_visual'].includes(t.ui);
  app.innerHTML = '';
  const page = h(`<div class="tool ${wide ? 'wide' : ''} c-${t.category}">
    <button class="back">${icon('arrow-left')} All tools</button>
    <div class="tool-head"><span class="tile">${icon(t.icon)}</span><div><h1>${esc(t.name)}</h1><p>${esc(t.desc)}</p></div></div>
    <div id="stage"></div></div>`);
  page.querySelector('.back').onclick = () => { location.hash = '#/'; };
  app.append(page);
  const stage = $('#stage', page);

  if (CLIENT_ONLY.has(t.ui)) {
    const mod = await import(`./ui/${t.ui}.js`);
    mod.mount(stage, { tool: t });
    return;
  }
  new ToolRunner(t, stage).start();
}

class ToolRunner {
  constructor(tool, stage) {
    this.t = tool;
    this.stage = stage;
    this.files = []; // {meta, el, state}
    this.ui = null;
    this.uiMod = null;
  }

  async start() {
    const t = this.t;
    const needsFiles = t.min_files > 0 || (t.accept.length && !NO_FILE_UIS.has(t.ui));
    this.stage.innerHTML = '';
    if (t.note) this.stage.append(h(`<div class="note">${icon('info-circle')}<span>${esc(t.note)}</span></div>`));
    if (needsFiles) this.stage.append(this.fileSection());
    this.uiHost = h('<div id="uiHost"></div>');
    this.stage.append(this.uiHost);
    this.optsHost = h('<div></div>');
    this.stage.append(this.optsHost);
    this.opts = renderOptions(t, S.caps);
    if (this.opts.count) {
      const p = h('<div class="panel"><h3>Options</h3></div>');
      p.append(this.opts.el);
      this.optsHost.append(p);
    }
    this.actions = h(`<div class="actions"><button class="btn primary big" id="runBtn">${esc(t.button)} ${icon('arrow-narrow-right')}</button></div>`);
    this.stage.append(this.actions);
    this.runBtn = $('#runBtn', this.actions);
    this.runBtn.onclick = () => this.run();
    if (!['default', 'report', 'view', 'print', 'camera'].includes(t.ui)) {
      this.uiMod = await import(`./ui/${t.ui === 'invoice_visual' ? 'invoice' : t.ui}.js`);
    }
    if (!needsFiles) await this.mountUI();
    if (S.pending) {
      const pend = S.pending;
      S.pending = null;
      for (const meta of pend) this.addUploaded(meta);
      await this.filesChanged();
    }
    this.refresh();
  }

  // ---- files
  fileSection() {
    const t = this.t;
    const multi = t.multiple;
    const accept = acceptAttr(t);
    const what = t.accept.length === 1 ? t.accept[0].toUpperCase() : t.accept.includes('pdf') && t.accept.length <= 2 ? 'PDF' : 'file';
    const wrap = h(`<div><div class="drop" tabindex="0" role="button" aria-label="Choose files">
      <div class="big">${icon('cloud-upload')}</div>
      <strong>${multi ? `Choose ${what === 'file' ? 'files' : what + ' files'}` : `Choose a ${what}`}</strong>
      <span>or drop ${multi ? 'them' : 'it'} here</span>
      ${this.t.ui === 'camera' ? `<div class="btns"><button class="btn primary" data-cam>${icon('camera')} Take photo</button><button class="btn" data-gal>${icon('photo')} From gallery</button></div>` : ''}
    </div><div class="files"></div></div>`);
    const drop = $('.drop', wrap);
    this.list = $('.files', wrap);
    const choose = async (capture) => {
      const files = await pickFile(accept, multi || t.ui === 'camera', capture);
      this.addFiles(files);
    };
    drop.onclick = (e) => {
      if (e.target.closest('[data-cam]')) return choose('environment');
      if (e.target.closest('[data-gal]')) return choose(null);
      if (t.ui === 'camera') return;
      choose(null);
    };
    drop.onkeydown = (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); choose(null); } };
    drop.ondragover = (e) => { e.preventDefault(); drop.classList.add('over'); };
    drop.ondragleave = () => drop.classList.remove('over');
    drop.ondrop = (e) => { e.preventDefault(); drop.classList.remove('over'); this.addFiles([...e.dataTransfer.files]); };
    this.dropEl = drop;
    this.onPaste = (e) => {
      const fs = [...(e.clipboardData?.files || [])];
      if (fs.length && document.body.contains(drop)) this.addFiles(fs);
    };
    document.addEventListener('paste', this.onPaste);
    return wrap;
  }

  addFiles(list) {
    const t = this.t;
    if (!list.length) return;
    if (!t.multiple && t.ui !== 'camera') { this.files.forEach((f) => f.el.remove()); this.files = []; list = list.slice(0, 1); }
    const jobs = list.map((file) => {
      const ext = (file.name.split('.').pop() || '').toLowerCase();
      if (t.accept.length && !t.accept.includes(ext) && !(t.accept.includes('jpg') && /^image\//.test(file.type))) {
        toast(`${file.name}: this tool takes ${t.accept.slice(0, 6).join(', ').toUpperCase()}${t.accept.length > 6 ? '…' : ''} files.`, true);
        return null;
      }
      const item = { meta: null, name: file.name };
      item.el = this.fileRow(item, file);
      this.list.append(item.el);
      this.files.push(item);
      return api.upload(file, (p) => { $('.bar i', item.el).style.width = `${Math.round(p * 100)}%`; })
        .then((meta) => { item.meta = meta; this.updateRow(item); })
        .catch((e) => { fail(e); item.el.remove(); this.files = this.files.filter((f) => f !== item); this.refresh(); });
    }).filter(Boolean);
    this.refresh();
    Promise.all(jobs).then(() => this.filesChanged());
  }

  addUploaded(meta) {
    const item = { meta, name: meta.name };
    item.el = this.fileRow(item, null);
    this.list?.append(item.el);
    this.files.push(item);
    this.updateRow(item);
  }

  fileRow(item, file) {
    const ext = (item.name.split('.').pop() || '').slice(0, 4);
    const row = h(`<div class="file"><div class="thumb">${esc(ext)}</div><div class="meta"><div class="name"></div>
      <div class="sub">Uploading…</div><div class="bar"><i></i></div></div><div class="acts">
      ${this.t.multiple ? `<button class="mini up" aria-label="Move up">${icon('chevron-up')}</button>` : ''}
      <button class="mini rm" aria-label="Remove">${icon('x')}</button></div></div>`);
    $('.name', row).textContent = item.name;
    if (file && /^image\//.test(file.type) && !/heic|heif/.test(file.type)) {
      $('.thumb', row).innerHTML = `<img alt="" src="${URL.createObjectURL(file)}">`;
    }
    $('.rm', row).onclick = () => {
      row.remove();
      this.files = this.files.filter((f) => f !== item);
      this.filesChanged();
      this.refresh();
    };
    const up = $('.up', row);
    if (up) up.onclick = () => {
      const i = this.files.indexOf(item);
      if (i > 0) {
        [this.files[i - 1], this.files[i]] = [this.files[i], this.files[i - 1]];
        row.previousElementSibling.before(row);
        this.filesChanged();
      }
    };
    return row;
  }

  updateRow(item) {
    const m = item.meta;
    const bits = [fmtSize(m.size)];
    if (m.pages) bits.push(`${m.pages} page${m.pages > 1 ? 's' : ''}`);
    if (m.encrypted) bits.push('password-protected');
    $('.sub', item.el).textContent = bits.join(' · ');
    $('.bar', item.el)?.remove();
    if (m.ext === 'pdf' && m.pages) {
      $('.thumb', item.el).innerHTML = `<img alt="" loading="lazy" src="${api.pageUrl(m.id, 0, 120)}">`;
    }
  }

  get ready() { return this.files.every((f) => f.meta); }
  get ids() { return this.files.filter((f) => f.meta).map((f) => f.meta.id); }
  get metas() { return this.files.filter((f) => f.meta).map((f) => f.meta); }

  async filesChanged() {
    if (this.uiMod && this.t.ui !== 'camera') await this.mountUI();
    this.refresh();
  }

  async mountUI() {
    if (!this.uiMod) return;
    const needsFiles = !NO_FILE_UIS.has(this.t.ui) && this.t.min_files > 0;
    if (needsFiles && !this.metas.length) {
      this.uiHost.innerHTML = '';
      this.ui = null;
      return;
    }
    this.uiHost.innerHTML = '';
    const mount = this.t.ui === 'invoice_visual' ? this.uiMod.mountVisual : this.uiMod.mount;
    this.ui = await mount(this.uiHost, {
      tool: this.t, files: this.metas, caps: S.caps, opts: this.opts, refresh: () => this.refresh(),
    });
  }

  refresh() {
    const n = this.files.length;
    const t = this.t;
    let can = this.ready && n >= t.min_files;
    if (this.ui?.canRun) can = can && this.ui.canRun();
    this.runBtn.disabled = !can;
    if (this.dropEl && !t.multiple && t.ui !== 'camera') this.dropEl.style.display = n ? 'none' : '';
    if (this.dropEl && t.multiple && n) $('strong', this.dropEl).textContent = 'Add more files';
    this.optsHost.style.display = (t.min_files > 0 && !n) ? 'none' : '';
  }

  async run() {
    const err = this.opts.validate() || (this.ui?.validate && this.ui.validate());
    if (err) return toast(err, true);
    const options = { ...this.opts.values(), ...(this.ui?.values ? this.ui.values() : {}) };
    const btn = this.runBtn;
    const label = btn.innerHTML;
    btn.disabled = true;
    btn.innerHTML = `<span class="spin"></span> Working…`;
    const slow = setTimeout(() => { btn.innerHTML = `<span class="spin"></span> Still working, big files take a moment…`; }, 6000);
    try {
      const res = await api.run(this.t.id, this.ids, options);
      document.removeEventListener('paste', this.onPaste);
      this.showResult(res);
    } catch (e) {
      fail(e);
      btn.disabled = false;
      btn.innerHTML = label;
    } finally {
      clearTimeout(slow);
    }
  }

  showResult(res) {
    const t = this.t;
    scrollTo({ top: 0, behavior: 'smooth' });
    this.stage.innerHTML = '';
    const back = h(`<div class="btns" style="display:flex;gap:10px;justify-content:center;flex-wrap:wrap"></div>`);
    const again = h(`<button class="btn">${icon('refresh')} Start over</button>`);
    again.onclick = () => go(t.id);
    const edit = h(`<button class="btn ghost">${icon('arrow-back-up')} Change something</button>`);
    const inputs = this.metas;
    edit.onclick = () => go(t.id, inputs);

    if (res.id) {
      const isPdf = res.ext === 'pdf';
      const card = h(`<div class="panel result"><div class="ok">${icon('check')}</div>
        <h2>Done!</h2><div class="sub"><b></b> · ${fmtSize(res.size)}${res.pages ? ` · ${res.pages} page${res.pages > 1 ? 's' : ''}` : ''}</div>
        <div class="stats-host"></div>
        ${isPdf && res.pages ? `<div class="preview"><img alt="Preview of the first page" src="${api.pageUrl(res.id, 0, 480)}"></div>` : ''}
        ${/^(jpg|jpeg|png|webp)$/.test(res.ext) ? `<div class="preview"><img alt="Preview" src="${api.downloadUrl(res.id, true)}"></div>` : ''}
        <div class="btns"><a class="btn primary big" href="${api.downloadUrl(res.id)}" download>${icon('download')} Download</a>
        ${isPdf ? `<a class="btn big" href="${api.downloadUrl(res.id, true)}" target="_blank" rel="noopener">${icon('eye')} Open</a>` : ''}
        ${navigator.share ? `<button class="btn big" data-share>${icon('external-link')} Share</button>` : ''}</div></div>`);
      $('b', card).textContent = res.name;
      if (S.site.donate) card.append(supportNudge());
      const sh = $('[data-share]', card);
      if (sh) sh.onclick = async () => {
        try {
          const blob = await fetch(api.downloadUrl(res.id)).then((r) => r.blob());
          await navigator.share({ files: [new File([blob], res.name, { type: blob.type })], title: res.name });
        } catch (e) { if (e.name !== 'AbortError') toast('Sharing is not supported here. Use Download.', true); }
      };
      this.stage.append(card);
      if (res.report?.type === 'stats') {
        const r = res.report;
        $('.stats-host', card).append(h(`<div class="stats"><span class="muted">${fmtSize(r.before)}</span>${icon('arrow-narrow-right')}<b>${fmtSize(r.after)}</b>${r.before > r.after ? `<span class="pill">−${Math.round(100 * (1 - r.after / r.before))}%</span>` : ''}</div>`));
      }
      if (t.ui === 'print') printPdf(res.id);
      if (t.ui === 'view') {
        const v = h('<div class="viewer"></div>');
        for (let i = 0; i < Math.min(res.pages || 0, 60); i++) v.append(h(`<img loading="lazy" alt="Page ${i + 1}" src="${api.pageUrl(res.id, i, 1100)}">`));
        this.stage.append(v);
      }
      if (isPdf) this.stage.append(nextTools(res, t.id));
    }
    if (res.report && res.report.type !== 'stats') {
      const rep = renderReport(res.report, res);
      if (rep) this.stage.append(rep);
    }
    back.append(edit, again);
    this.stage.append(h('<div style="height:18px"></div>'), back);
  }
}

/** Show an error: limits get a full explanation, everything else a short message. */
function fail(e) {
  if (e.limit) showLimit(e.limit, S.site);
  else toast(e.message, true);
}

function printPdf(id) {
  const fr = h(`<iframe title="print" style="position:fixed;width:1px;height:1px;opacity:0;border:0;right:0;bottom:0" src="${api.downloadUrl(id, true)}"></iframe>`);
  fr.onload = () => {
    try { fr.contentWindow.focus(); fr.contentWindow.print(); } catch (e) { window.open(api.downloadUrl(id, true), '_blank'); }
  };
  document.body.append(fr);
  setTimeout(() => fr.remove(), 120000);
}

function nextTools(res, current) {
  const ids = ['compress', 'merge', 'sign', 'edit', 'protect', 'split', 'page_numbers', 'watermark', 'ocr', 'pdf_to_word', 'rotate', 'compress_kb']
    .filter((x) => x !== current && S.byId[x]);
  const box = h('<div class="next"><h4>Continue with this PDF</h4><div class="chips"></div></div>');
  ids.slice(0, 9).forEach((id) => {
    const b = h(`<button class="chip">${icon(S.byId[id].icon)} ${esc(S.byId[id].name)}</button>`);
    b.onclick = () => go(id, [res]);
    $('.chips', box).append(b);
  });
  return box;
}

// ---------------------------------------------------------------- options form
export function renderOptions(t, caps) {
  const wrap = h('<div class="opts"></div>');
  const state = {};
  const rows = [];
  for (const o of t.options) {
    if (o.type === 'hidden') { state[o.key] = o.default; continue; }
    let choices = o.choices;
    if (choices === 'ocr_languages') {
      const langs = caps.ocr_languages || ['eng'];
      const rank = (l) => { const i = ['eng', 'hin'].indexOf(l); return i < 0 ? 9 : i; };
      choices = [...langs].sort((a, b) => rank(a) - rank(b) || (LANG_NAMES[a] || a).localeCompare(LANG_NAMES[b] || b)).map((l) => [l, LANG_NAMES[l] || l]);
    }
    state[o.key] = o.multi ? [o.default] : o.default;
    const row = h(`<div class="field"></div>`);
    const lbl = `<label for="o_${o.key}">${esc(o.label)}${o.required ? '' : ''}</label>`;
    if (o.type === 'checkbox') {
      row.append(h(`<label class="switch"><span>${esc(o.label)}</span><input type="checkbox" id="o_${o.key}" ${o.default ? 'checked' : ''}><i></i></label>`));
      $('input', row).onchange = (e) => { state[o.key] = e.target.checked; update(); };
    } else if (o.type === 'select' && o.multi) {
      row.append(h(`<span class="lbl">${esc(o.label)} <span class="hint">(choose one or more)</span></span>`));
      const seg = h('<div class="seg"></div>');
      choices.forEach(([v, l]) => {
        const b = h(`<button type="button" class="${v === o.default ? 'on' : ''}">${esc(l)}</button>`);
        b.onclick = () => {
          b.classList.toggle('on');
          const on = $$('button.on', seg).map((x) => choices[[...seg.children].indexOf(x)][0]);
          if (!on.length) { b.classList.add('on'); return; }
          state[o.key] = on;
        };
        seg.append(b);
      });
      row.append(seg);
    } else if (o.type === 'select') {
      const short = choices.length <= 4 && choices.every(([, l]) => l.length <= 26);
      if (short) {
        row.append(h(`<span class="lbl">${esc(o.label)}</span>`));
        const seg = h('<div class="seg" role="radiogroup"></div>');
        choices.forEach(([v, l]) => {
          const b = h(`<button type="button" role="radio" aria-checked="${v === String(o.default)}" class="${v === String(o.default) ? 'on' : ''}">${esc(l)}</button>`);
          b.onclick = () => { $$('button', seg).forEach((x) => { x.classList.remove('on'); x.setAttribute('aria-checked', 'false'); }); b.classList.add('on'); b.setAttribute('aria-checked', 'true'); state[o.key] = v; update(); };
          seg.append(b);
        });
        row.append(seg);
      } else {
        row.innerHTML = lbl;
        const sel = h(`<select class="input" id="o_${o.key}">${choices.map(([v, l]) => `<option value="${esc(v)}" ${v === String(o.default) ? 'selected' : ''}>${esc(l)}</option>`).join('')}</select>`);
        sel.onchange = () => { state[o.key] = sel.value; update(); };
        row.append(sel);
      }
    } else if (o.type === 'textarea') {
      row.innerHTML = lbl;
      const ta = h(`<textarea class="input" id="o_${o.key}" rows="4"></textarea>`);
      ta.value = o.default || '';
      ta.oninput = () => { state[o.key] = ta.value; };
      row.append(ta);
    } else if (o.type === 'color') {
      row.innerHTML = `<span class="lbl">${esc(o.label)}</span>`;
      const cr = h('<div class="color-row"></div>');
      const sw = ['#d32f2f', '#c2410c', '#2845e6', '#0e9f6e', '#7c3aed', '#333333'];
      const custom = h(`<input type="color" class="swatch" value="${o.default}" aria-label="Custom colour">`);
      const mark = (v) => $$('.swatch', cr).forEach((x) => x.classList.toggle('on', (x.dataset.c || x.value) === v));
      sw.forEach((c) => {
        const b = h(`<button type="button" class="swatch" data-c="${c}" style="background:${c}" aria-label="Colour ${c}"></button>`);
        b.onclick = () => { state[o.key] = c; mark(c); };
        cr.append(b);
      });
      custom.oninput = () => { state[o.key] = custom.value; mark(custom.value); };
      cr.append(custom);
      row.append(cr);
      mark(o.default);
    } else if (o.type === 'file') {
      row.innerHTML = `<span class="lbl">${esc(o.label)}</span>`;
      const b = h(`<button type="button" class="btn">${icon('file-upload')} Choose ${o.accept === 'image' ? 'image' : 'PDF'}</button>`);
      b.onclick = async () => {
        const [f] = await pickFile(o.accept === 'image' ? 'image/*' : '.pdf');
        if (!f) return;
        b.innerHTML = '<span class="spin"></span> Uploading…';
        try {
          const m = await api.upload(f);
          state[o.key] = m.id;
          b.innerHTML = `${icon('check')} ${esc(f.name)}`;
        } catch (e) { fail(e); b.innerHTML = `${icon('file-upload')} Choose file`; }
      };
      row.append(b);
    } else {
      row.innerHTML = lbl;
      const type = o.type === 'number' ? 'number' : o.type === 'password' ? 'password' : o.type === 'url' ? 'url' : 'text';
      const inp = h(`<input class="input" id="o_${o.key}" type="${type}" ${o.min != null ? `min="${o.min}"` : ''} ${o.max != null ? `max="${o.max}"` : ''} autocomplete="off">`);
      if (o.type === 'pages') inp.placeholder = 'e.g. 1-3, 5, 8-';
      if (o.placeholder) inp.placeholder = o.placeholder;
      if (o.type === 'number') inp.inputMode = 'decimal';
      inp.value = o.default ?? '';
      inp.oninput = () => { state[o.key] = o.type === 'number' ? (inp.value === '' ? '' : Number(inp.value)) : inp.value; };
      row.append(inp);
    }
    rows.push({ o, row });
    wrap.append(row);
  }
  function update() {
    for (const { o, row } of rows) {
      if (!o.show_if) continue;
      row.hidden = !Object.entries(o.show_if).every(([k, v]) => String(state[k]) === String(v));
    }
  }
  update();
  return {
    el: wrap,
    count: rows.length,
    values() {
      const out = {};
      for (const [k, v] of Object.entries(state)) {
        const r = rows.find((x) => x.o.key === k);
        if (r && r.row.hidden) continue;
        out[k] = v;
      }
      return out;
    },
    validate() {
      for (const { o, row } of rows) {
        if (o.required && !row.hidden && (state[o.key] === '' || state[o.key] == null)) return `Fill in “${o.label}”.`;
      }
      return null;
    },
    set(key, val) { state[key] = val; },
  };
}

// ---------------------------------------------------------------- boot
(async function boot() {
  app.innerHTML = '<div class="empty"><span class="spin" style="display:inline-block"></span></div>';
  try {
    const d = await api.getTools();
    S.tools = d.tools;
    S.cats = d.categories;
    S.caps = d.capabilities;
    S.site = d.site || {};
    S.tools.forEach((t) => { S.byId[t.id] = t; });
    if (S.site.github) $('#ghBtn').href = S.site.github;
    const lim = S.site.limits;
    if (lim && lim.per_hour) {
      const fu = $('#fairUse');
      fu.innerHTML = `Fair use: this free server allows up to ${lim.per_hour} tasks per hour for each visitor. <button type="button" class="linkish">Why?</button><br>`;
      fu.hidden = false;
      $('button', fu).onclick = () => {
        const p = h('<p></p>');
        p.textContent = lim.why;
        modal('Why are there limits?', p, { ok: 'OK', cancel: null });
      };
    }
    if (S.site.donate) {
      const b = $('#supportBtn');
      b.innerHTML = `${icon('heart')}<span>Support</span>`;
      b.hidden = false;
      $('#supportLink').hidden = false;
    }
    route();
  } catch (e) {
    app.innerHTML = `<div class="empty">Couldn't reach the Kaagaz server. ${esc(e.message)}</div>`;
  }
})();
