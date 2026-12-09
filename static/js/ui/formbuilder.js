// Build a fillable PDF form from a list of questions.
import { $, esc, h, icon } from '../util.js';

const TYPES = [['text', 'Short answer'], ['multiline', 'Long answer'], ['choice', 'Dropdown'], ['checkbox', 'Checkbox'], ['date', 'Date'], ['signature', 'Signature']];

export function mount(host) {
  const qs = [
    { label: 'Full name', type: 'text', required: true },
    { label: 'Phone number', type: 'text' },
    { label: 'Address', type: 'multiline' },
    { label: 'I agree to the terms', type: 'checkbox' },
  ];
  const wrap = h(`<div class="panel"><h3>Questions</h3><div class="qlist"></div>
    <button type="button" class="btn" style="margin-top:12px">${icon('plus')} Add question</button></div>`);
  const list = $('.qlist', wrap);
  const draw = () => {
    list.innerHTML = '';
    qs.forEach((q, i) => {
      const row = h(`<div class="q"><input class="input sm" placeholder="Question" value="${esc(q.label)}">
        <select class="input sm">${TYPES.map(([v, l]) => `<option value="${v}" ${q.type === v ? 'selected' : ''}>${l}</option>`).join('')}</select>
        <div style="display:flex;gap:2px"><button class="mini" data-up aria-label="Move up">${icon('chevron-up')}</button>
        <button class="mini" data-rm aria-label="Delete">${icon('trash')}</button></div>
        ${q.type === 'choice' ? `<input class="input sm" style="grid-column:1/-1" placeholder="Choices, separated by commas" value="${esc((q.options || []).join(', '))}" data-opts>` : ''}</div>`);
      const [lab, typ] = row.querySelectorAll('input, select');
      lab.oninput = () => { q.label = lab.value; };
      typ.onchange = () => { q.type = typ.value; draw(); };
      const op = $('[data-opts]', row);
      if (op) op.oninput = () => { q.options = op.value.split(',').map((s) => s.trim()).filter(Boolean); };
      $('[data-up]', row).onclick = () => { if (i) { [qs[i - 1], qs[i]] = [qs[i], qs[i - 1]]; draw(); } };
      $('[data-rm]', row).onclick = () => { qs.splice(i, 1); draw(); };
      list.append(row);
    });
  };
  $('.btn', wrap).onclick = () => { qs.push({ label: '', type: 'text' }); draw(); list.lastElementChild.querySelector('input').focus(); };
  draw();
  host.append(wrap);
  return {
    validate: () => (qs.some((q) => q.label.trim()) ? null : 'Add at least one question.'),
    values: () => ({ fields: qs }),
  };
}
