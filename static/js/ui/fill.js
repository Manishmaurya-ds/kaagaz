// Fill out PDF forms.
import { formFields, pageUrl } from '../api.js';
import { $, esc, h, icon } from '../util.js';

export async function mount(host, { files }) {
  const f = files[0];
  const wrap = h(`<div class="panel"><h3>Form fields</h3><div class="opts"><span class="spin"></span></div></div>`);
  host.append(wrap);
  const values = {};
  let flatten = false;
  let fields = [];
  try {
    fields = (await formFields(f.id)).fields;
  } catch (e) {
    $('.opts', wrap).innerHTML = `<div class="note bad">${icon('alert-triangle')}<span>${esc(e.message)}</span></div>`;
    return { canRun: () => false };
  }
  const box = $('.opts', wrap);
  box.innerHTML = '';
  if (!fields.length) {
    box.append(h(`<div class="note warn">${icon('info-circle')}<span>This PDF has no fillable fields. Use <a href="#/tool/edit">Edit PDF</a> to type on it, or <a href="#/tool/make_fillable">Make PDF fillable</a> to add fields.</span></div>`));
    box.append(h(`<img alt="" src="${pageUrl(f.id, 0, 600)}" style="max-width:280px;border:1px solid var(--border);border-radius:8px">`));
    return { canRun: () => false };
  }
  for (const fd of fields) {
    if (fd.type === 'signature') continue;
    const label = fd.label && fd.label !== fd.name ? fd.label : fd.name.replace(/[_.]/g, ' ');
    const row = h(`<div class="field"></div>`);
    if (fd.type === 'checkbox') {
      const on = fd.value && fd.value !== '/Off';
      values[fd.name] = !!on;
      row.append(h(`<label class="switch"><span>${esc(label)}</span><input type="checkbox" ${on ? 'checked' : ''}><i></i></label>`));
      $('input', row).onchange = (e) => { values[fd.name] = e.target.checked; };
    } else if (fd.type === 'choice' || fd.type === 'radio') {
      const opts = fd.type === 'radio' ? fd.states.map((s) => s.replace(/^\//, '')) : fd.options;
      row.append(h(`<label>${esc(label)}</label>`));
      const sel = h(`<select class="input"><option value="">Choose…</option>${opts.map((o) => `<option ${fd.value.replace(/^\//, '') === o ? 'selected' : ''}>${esc(o)}</option>`).join('')}</select>`);
      values[fd.name] = fd.value.replace(/^\//, '');
      sel.onchange = () => { values[fd.name] = sel.value; };
      row.append(sel);
    } else {
      row.append(h(`<label>${esc(label)}</label>`));
      const inp = fd.multiline ? h('<textarea class="input" rows="3"></textarea>') : h('<input class="input">');
      inp.value = fd.value || '';
      values[fd.name] = inp.value;
      inp.oninput = () => { values[fd.name] = inp.value; };
      row.append(inp);
    }
    box.append(row);
  }
  const fl = h(`<label class="switch"><span>Lock the answers (flatten) so they can't be changed</span><input type="checkbox"><i></i></label>`);
  $('input', fl).onchange = (e) => { flatten = e.target.checked; };
  box.append(h('<hr style="border:0;border-top:1px solid var(--border);width:100%">'), fl);
  return { values: () => ({ values, flatten }) };
}
