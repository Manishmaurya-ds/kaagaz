// Simple rich-text writer for "Write PDF".
import { $, h, icon, imageToDataURL, pickFile, store } from '../util.js';

const BTNS = [
  ['h-1', 'Heading', () => block('H1')], ['h-2', 'Subheading', () => block('H2')], ['typography', 'Normal text', () => block('P')],
  ['bold', 'Bold', () => cmd('bold')], ['italic', 'Italic', () => cmd('italic')], ['underline', 'Underline', () => cmd('underline')],
  ['list', 'Bullet list', () => cmd('insertUnorderedList')], ['list-numbers', 'Numbered list', () => cmd('insertOrderedList')],
  ['align-left', 'Align left', () => cmd('justifyLeft')], ['align-center', 'Centre', () => cmd('justifyCenter')], ['align-right', 'Align right', () => cmd('justifyRight')],
  ['quote', 'Quote', () => block('BLOCKQUOTE')], ['table', 'Insert table', () => table()], ['photo-plus', 'Insert image', () => image()],
  ['separator', 'Line', () => cmd('insertHorizontalRule')], ['clear-formatting', 'Clear formatting', () => cmd('removeFormat')],
  ['arrow-back-up', 'Undo', () => cmd('undo')],
];
let paper;
function cmd(c, v = null) { paper.focus(); document.execCommand(c, false, v); }
function block(tag) { cmd('formatBlock', tag); }
function table() {
  const rows = Array.from({ length: 3 }, () => `<tr>${'<td><br></td>'.repeat(3)}</tr>`).join('');
  cmd('insertHTML', `<table>${rows}</table><p><br></p>`);
}
async function image() {
  const [f] = await pickFile('image/*');
  if (!f) return;
  const { url } = await imageToDataURL(f, 1400);
  cmd('insertHTML', `<img src="${url}" style="max-width:100%">`);
}

export function mount(host) {
  const bar = h('<div class="writer-bar" role="toolbar" aria-label="Formatting"></div>');
  for (const [ic, label, fn] of BTNS) {
    const b = h(`<button type="button" title="${label}" aria-label="${label}">${icon(ic)}</button>`);
    b.onmousedown = (e) => e.preventDefault();
    b.onclick = fn;
    bar.append(b);
  }
  const wrap = h('<div class="paper-wrap"><div class="paper" contenteditable="true" spellcheck="true"></div></div>');
  paper = $('.paper', wrap);
  paper.innerHTML = store.get('writer', '') || '<h1>Document title</h1><p>Start writing here. Use the buttons above for headings, lists, tables and pictures.</p>';
  paper.addEventListener('input', () => store.set('writer', paper.innerHTML));
  host.append(bar, wrap, h('<p class="small muted" style="margin:8px 2px 16px">Your text is saved on this device while you write.</p>'));
  return {
    validate: () => (paper.innerText.trim() ? null : 'Write something first.'),
    values: () => ({ html: paper.innerHTML }),
  };
}
