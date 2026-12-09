// Renders the "report" part of a tool result: extracted text, diffs, search hits, checks, signatures.
import { esc, h, icon, toast } from '../util.js';

export function renderReport(r) {
  if (!r) return null;
  const box = h('<div class="report"></div>');
  if (r.message) box.append(h(`<div class="note">${icon('info-circle')}<span>${esc(r.message)}</span></div>`));
  if (r.warning) box.append(h(`<div class="note warn">${icon('alert-triangle')}<span>${esc(r.warning)}</span></div>`));
  const fn = { text, compare, search, checks, signatures }[r.type];
  if (fn) fn(r, box);
  return box.children.length ? box : null;
}

function copyBtn(getText, label = 'Copy') {
  const b = h(`<button class="btn sm ghost">${icon('copy')} ${label}</button>`);
  b.onclick = async () => {
    try { await navigator.clipboard.writeText(getText()); toast('Copied'); } catch (e) { toast('Copy failed. Select the text and copy it.', true); }
  };
  return b;
}

function text(r, box) {
  const all = () => r.pages.map((p, i) => `--- Page ${i + 1} ---\n${p.trim()}`).join('\n\n');
  const bar = h('<div class="toolbar-row"><b class="grow">Text from ' + r.pages.length + ' page(s)</b></div>');
  const dl = h(`<button class="btn sm">${icon('download')} Save as .txt</button>`);
  dl.onclick = () => {
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([all()], { type: 'text/plain' }));
    a.download = 'text.txt';
    a.click();
  };
  bar.append(copyBtn(all, 'Copy all'), dl);
  box.append(bar);
  r.pages.forEach((p, i) => {
    const el = h(`<div class="textpage"><header><span>Page ${i + 1}</span></header><pre></pre></div>`);
    el.querySelector('pre').textContent = p.trim() || '(no text on this page)';
    el.querySelector('header').append(copyBtn(() => p));
    box.append(el);
  });
}

function compare(r, box) {
  const changed = r.changed_pages;
  box.append(h(`<div class="note ${changed ? 'warn' : 'good'}">${icon(changed ? 'alert-triangle' : 'circle-check')}<span>${changed
    ? `${changed} page(s) have text changes. The downloaded PDF marks every visual change in red.`
    : 'No text differences found.'}${r.page_counts[0] !== r.page_counts[1] ? ` The old version has ${r.page_counts[0]} pages, the new one ${r.page_counts[1]}.` : ''}</span></div>`));
  for (const p of r.pages.filter((x) => x.changed)) {
    const el = h(`<div class="textpage"><header><span>Page ${p.page}</span></header><div class="diff"></div></div>`);
    el.querySelector('.diff').innerHTML = p.ops.map(([op, t]) => op === '=' ? `<span class="same">${esc(t)}</span>` : op === '-' ? `<del>${esc(t)}</del>` : `<ins>${esc(t)}</ins>`).join(' ');
    box.append(el);
  }
}

function search(r, box) {
  box.append(h(`<div class="note ${r.total ? 'good' : ''}">${icon(r.total ? 'circle-check' : 'info-circle')}<span>Found “${esc(r.query)}” ${r.total} time(s).</span></div>`));
  for (const f of r.files) {
    const el = h(`<div class="textpage"><header><span>${esc(f.file)}</span><span>${f.error ? esc(f.error) : `${f.count} match(es)`}</span></header></div>`);
    for (const hit of f.hits.slice(0, 200)) {
      el.append(h(`<div class="hit"><b>Page ${hit.page}</b>…${esc(hit.before)}<mark>${esc(hit.match)}</mark>${esc(hit.after)}…</div>`));
    }
    box.append(el);
  }
}

function checks(r, box) {
  box.append(h(`<div class="note ${r.ok ? 'good' : 'bad'}">${icon(r.ok ? 'circle-check' : 'alert-triangle')}<span>${esc(r.summary)}</span></div>`));
  const ul = h('<ul class="checks panel" style="padding:0"></ul>');
  for (const c of r.checks) {
    ul.append(h(`<li><span class="${c.ok ? 'y' : 'n'}">${icon(c.ok ? 'circle-check' : 'circle-x')}</span><div>${esc(c.label)}${c.detail ? `<small>${esc(c.detail)}</small>` : ''}</div></li>`));
  }
  box.append(ul);
}

function signatures(r, box) {
  box.append(h(`<div class="note">${icon('info-circle')}<span>${esc(r.summary)}</span></div>`));
  for (const s of r.signatures) {
    let status = ['bad', 'Invalid signature'];
    if (s.ok && s.covers_whole_file) status = ['good', 'Valid: not changed since signing'];
    else if (s.ok) status = ['bad', 'Valid, but the PDF was changed after signing'];
    else if (s.integrity === false) status = ['bad', 'Document was modified after signing'];
    const el = h(`<div class="sig"><span class="status ${status[0]}">${icon(status[0] === 'good' ? 'shield-check' : 'alert-triangle')} ${status[1]}</span><dl class="kv"></dl></div>`);
    const kv = el.querySelector('dl');
    const rows = [['Signed by', s.signer || s.name], ['Issued by', s.issuer], ['Time', s.time], ['Reason', s.reason],
      ['Location', s.location], ['Certificate valid', s.valid_from && `${s.valid_from} to ${s.valid_to}`],
      ['Algorithm', s.algorithm], ['Field', s.field], ['Problem', s.problem]];
    for (const [k, v] of rows) if (v) kv.append(h(`<dt>${k}</dt>`), h(`<dd>${esc(v)}</dd>`));
    if (s.self_signed) el.append(h(`<div class="note warn">${icon('alert-triangle')}<span>This certificate is self-signed, so anyone could have made it. Trust it only if you know where it came from.</span></div>`));
    box.append(el);
  }
}
