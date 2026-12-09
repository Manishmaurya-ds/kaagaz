// Strong password generator using the browser's secure random numbers. Nothing is sent to the server.
import { $, $$, h, icon, toast } from '../util.js';

const SETS = {
  upper: 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', lower: 'abcdefghijklmnopqrstuvwxyz', digits: '0123456789', symbols: '!@#$%^&*()-_=+[]{};:,.?/~',
};
const AMBIG = /[O0oIl1|`'"]/g;

function rand(n) { // unbiased random integer in [0, n)
  const max = Math.floor(0x100000000 / n) * n;
  const a = new Uint32Array(1);
  do { crypto.getRandomValues(a); } while (a[0] >= max);
  return a[0] % n;
}

export function mount(stage) {
  const o = { len: 16, upper: true, lower: true, digits: true, symbols: true, ambig: true };
  const ui = h(`<div class="panel">
    <div class="pw-out" aria-live="polite"></div>
    <div class="meter"><i></i></div><div class="small muted" data-str></div>
    <div style="display:flex;gap:8px;margin:16px 0"><button class="btn primary big" style="flex:1" data-copy>${icon('copy')} Copy</button><button class="btn big" data-new aria-label="New password">${icon('refresh')} New</button></div>
    <div class="opts">
      <div class="field"><label for="pwlen">Length: <b data-len>16</b></label><input id="pwlen" type="range" min="6" max="64" value="16" style="width:100%;accent-color:var(--accent)"></div>
      <label class="switch"><span>Capital letters (A–Z)</span><input type="checkbox" data-k="upper" checked><i></i></label>
      <label class="switch"><span>Small letters (a–z)</span><input type="checkbox" data-k="lower" checked><i></i></label>
      <label class="switch"><span>Numbers (0–9)</span><input type="checkbox" data-k="digits" checked><i></i></label>
      <label class="switch"><span>Symbols (!@#…)</span><input type="checkbox" data-k="symbols" checked><i></i></label>
      <label class="switch"><span>Avoid look-alike characters (0/O, 1/l)</span><input type="checkbox" data-k="ambig" checked><i></i></label>
    </div><div class="note">${icon('lock')}<span>Made on your device with secure random numbers. It is never sent anywhere.</span></div></div>`);
  stage.append(ui);
  const out = $('.pw-out', ui);
  function gen() {
    const sets = Object.keys(SETS).filter((k) => o[k]).map((k) => (o.ambig ? SETS[k].replace(AMBIG, '') : SETS[k]));
    if (!sets.length) { out.textContent = 'Choose at least one type of character'; return; }
    const pool = sets.join('');
    const chars = sets.map((s) => s[rand(s.length)]); // at least one from each set
    while (chars.length < o.len) chars.push(pool[rand(pool.length)]);
    for (let i = chars.length - 1; i > 0; i--) { const j = rand(i + 1); [chars[i], chars[j]] = [chars[j], chars[i]]; }
    out.textContent = chars.slice(0, o.len).join('');
    const bits = Math.round(o.len * Math.log2(pool.length));
    const [label, color, pct] = bits < 40 ? ['Weak', 'var(--danger)', 25] : bits < 64 ? ['Okay', 'var(--warning)', 50] : bits < 90 ? ['Strong', 'var(--success)', 78] : ['Very strong', 'var(--success)', 100];
    $('.meter i', ui).style.cssText = `width:${pct}%;background:${color}`;
    $('[data-str]', ui).textContent = `${label} · about ${bits} bits of randomness`;
  }
  $('#pwlen', ui).oninput = (e) => { o.len = +e.target.value; $('[data-len]', ui).textContent = o.len; gen(); };
  $$('[data-k]', ui).forEach((c) => c.onchange = () => { o[c.dataset.k] = c.checked; gen(); });
  $('[data-new]', ui).onclick = gen;
  $('[data-copy]', ui).onclick = async () => {
    try { await navigator.clipboard.writeText(out.textContent); toast('Password copied'); } catch (e) { toast('Copy failed. Select it and copy.', true); }
  };
  gen();
}
