// DOM and formatting helpers shared by all screens.
import { icon } from './icons.js';

export { icon };

export const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

/** Create an element from an HTML string (first element). */
export function h(html) {
  const t = document.createElement('template');
  t.innerHTML = html.trim();
  return t.content.firstElementChild;
}

export const $ = (sel, root = document) => root.querySelector(sel);
export const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

export function fmtSize(n) {
  if (n == null) return '';
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(n < 10240 ? 1 : 0)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}

let toastTimer;
export function toast(msg, isErr = false) {
  document.querySelectorAll('.toast').forEach((t) => t.remove());
  const t = h(`<div class="toast ${isErr ? 'err' : ''}" role="status">${icon(isErr ? 'alert-triangle' : 'circle-check')}<span></span></div>`);
  t.querySelector('span').textContent = msg;
  document.body.append(t);
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.remove(), isErr ? 6000 : 3000);
}

export const store = {
  get(key, def) { try { const v = localStorage.getItem('kaagaz.' + key); return v == null ? def : JSON.parse(v); } catch (e) { return def; } },
  set(key, val) { try { localStorage.setItem('kaagaz.' + key, JSON.stringify(val)); } catch (e) { /* private mode */ } },
};

export function modal(title, body, { ok = 'Done', cancel = 'Cancel', wide = false } = {}) {
  return new Promise((resolve) => {
    const bg = h(`<div class="modal-bg"><div class="modal" role="dialog" aria-modal="true" style="${wide ? 'width:min(760px,100%)' : ''}">
      <h3></h3><div class="mbody"></div><div class="foot">
      ${cancel ? `<button class="btn ghost" data-a="cancel">${esc(cancel)}</button>` : ''}
      ${ok ? `<button class="btn primary" data-a="ok">${esc(ok)}</button>` : ''}</div></div></div>`);
    bg.querySelector('h3').textContent = title;
    bg.querySelector('.mbody').append(body);
    const close = (v) => { bg.remove(); document.removeEventListener('keydown', key); resolve(v); };
    const key = (e) => { if (e.key === 'Escape') close(false); };
    bg.addEventListener('click', (e) => {
      if (e.target === bg) close(false);
      const a = e.target.closest('[data-a]');
      if (a) close(a.dataset.a === 'ok');
    });
    document.addEventListener('keydown', key);
    document.body.append(bg);
    const first = bg.querySelector('input, textarea, select');
    if (first) setTimeout(() => first.focus(), 50);
  });
}

export function readAsDataURL(file) {
  return new Promise((res, rej) => { const r = new FileReader(); r.onload = () => res(r.result); r.onerror = rej; r.readAsDataURL(file); });
}

export function pickFile(accept = '*/*', multiple = false, capture = null) {
  return new Promise((resolve) => {
    const inp = document.createElement('input');
    inp.type = 'file';
    inp.accept = accept;
    inp.multiple = multiple;
    if (capture) inp.setAttribute('capture', capture);
    inp.onchange = () => resolve([...inp.files]);
    inp.click();
  });
}

/** Load an image file into a data URL, scaled down so it isn't huge. */
export async function imageToDataURL(file, maxSide = 1600) {
  const url = await readAsDataURL(file);
  const img = await new Promise((res, rej) => { const i = new Image(); i.onload = () => res(i); i.onerror = rej; i.src = url; });
  const s = Math.min(1, maxSide / Math.max(img.width, img.height));
  const c = document.createElement('canvas');
  c.width = Math.round(img.width * s); c.height = Math.round(img.height * s);
  c.getContext('2d').drawImage(img, 0, 0, c.width, c.height);
  const png = /png|gif|webp|svg/.test(file.type);
  return { url: c.toDataURL(png ? 'image/png' : 'image/jpeg', 0.9), w: c.width, h: c.height };
}

export const LANG_NAMES = {
  eng: 'English', hin: 'Hindi', ben: 'Bengali', mar: 'Marathi', tam: 'Tamil', tel: 'Telugu', guj: 'Gujarati',
  pan: 'Punjabi', kan: 'Kannada', mal: 'Malayalam', urd: 'Urdu', ori: 'Odia', san: 'Sanskrit', nep: 'Nepali',
  ara: 'Arabic', chi_sim: 'Chinese (Simplified)', chi_tra: 'Chinese (Traditional)', deu: 'German', fra: 'French',
  heb: 'Hebrew', ind: 'Indonesian', ita: 'Italian', jpn: 'Japanese', jpn_vert: 'Japanese (vertical)', kor: 'Korean',
  nld: 'Dutch', pol: 'Polish', por: 'Portuguese', rus: 'Russian', spa: 'Spanish',
};

function waitText(sec) {
  if (sec < 50) return 'in a few seconds';
  const m = Math.round(sec / 60);
  if (m <= 1) return 'in about a minute';
  if (m < 60) return `in about ${m} minutes`;
  return 'in about an hour';
}

/** Explain a usage limit politely, with the reason and when to come back. */
export function showLimit(limit, site = {}) {
  const body = h(`<div class="limit-box">
    <p class="lead"></p>
    <div class="note">${icon('info-circle')}<span class="why"></span></div>
    <p>Please try again <b class="when"></b>. Thank you for your understanding.</p>
    ${site.donate ? '<p class="small muted">If you would like to help Kaagaz move to a bigger server, you can <a href="#/support" data-sup>support the project</a>.</p>' : ''}
  </div>`);
  body.querySelector('.lead').textContent = limit.message;
  body.querySelector('.why').textContent = limit.why;
  body.querySelector('.when').textContent = waitText(limit.retry_after || 60);
  const sup = body.querySelector('[data-sup]');
  if (sup) sup.onclick = () => document.querySelector('.modal-bg [data-a=ok]')?.click();
  return modal(limit.title, body, { ok: 'OK', cancel: null });
}
