// Edit the bookmarks (outline) of a PDF.
import { run } from '../api.js';
import { $, esc, h, icon } from '../util.js';

export async function mount(host, { files }) {
  const f = files[0];
  const wrap = h(`<div class="panel"><h3>Bookmarks</h3><p class="small muted" style="margin-top:-6px">Each bookmark jumps to a page. Use the arrow to make one a sub-item.</p><div class="bl"></div>
    <button type="button" class="btn" style="margin-top:8px">${icon('plus')} Add bookmark</button></div>`);
  host.append(wrap);
  const list = $('.bl', wrap);
  let marks = [];
  try {
    const res = await run('bookmarks_read', [f.id], {});
    marks = res.report.bookmarks;
  } catch (e) { /* start empty */ }
  if (!marks.length) marks = [{ title: 'Start', page: 1, level: 0 }];
  const draw = () => {
    list.innerHTML = '';
    marks.forEach((m, i) => {
      const row = h(`<div class="bmk" style="padding-left:${m.level * 22}px">
        <button class="mini" data-lv aria-label="${m.level ? 'Move out' : 'Make sub-item'}">${icon(m.level ? 'chevron-left' : 'chevron-right')}</button>
        <input class="input sm" value="${esc(m.title)}" aria-label="Title">
        <input class="input sm" type="number" min="1" max="${f.pages}" value="${m.page}" aria-label="Page">
        <button class="mini" data-rm aria-label="Delete">${icon('trash')}</button></div>`);
      const [t, p] = row.querySelectorAll('input');
      t.oninput = () => { m.title = t.value; };
      p.oninput = () => { m.page = Number(p.value) || 1; };
      $('[data-lv]', row).onclick = () => { m.level = m.level ? m.level - 1 : (i ? Math.min(marks[i - 1].level + 1, 3) : 0); draw(); };
      $('[data-rm]', row).onclick = () => { marks.splice(i, 1); draw(); };
      list.append(row);
    });
  };
  $('.btn', wrap).onclick = () => { marks.push({ title: '', page: Math.min(f.pages, (marks.at(-1)?.page || 0) + 1), level: 0 }); draw(); list.lastElementChild.querySelector('input').focus(); };
  draw();
  return { values: () => ({ bookmarks: marks }) };
}
