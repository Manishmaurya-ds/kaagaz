// QR code generator (runs entirely in the browser).
import { qrMatrix } from '../../vendor/qrcode.js';
import { $, $$, esc, h, icon, toast } from '../util.js';

const TYPES = {
  url: { label: 'Link', icon: 'link', fields: [['url', 'Web address', 'https://']] },
  upi: { label: 'UPI payment', icon: 'credit-card', fields: [['pa', 'UPI ID', 'name@okbank'], ['pn', 'Name shown to payer', 'Sharma Traders'], ['am', 'Amount in ₹ (optional)', ''], ['tn', 'Note (optional)', '']] },
  wifi: { label: 'Wi-Fi', icon: 'wifi', fields: [['ssid', 'Network name', ''], ['pw', 'Password', ''], ['sec', 'Security', 'WPA']] },
  whatsapp: { label: 'WhatsApp', icon: 'brand-whatsapp', fields: [['num', 'Phone number with country code', '91'], ['msg', 'Message (optional)', '']] },
  contact: { label: 'Contact card', icon: 'id', fields: [['name', 'Full name', ''], ['org', 'Company', ''], ['tel', 'Phone', ''], ['email', 'Email', ''], ['web', 'Website', '']] },
  text: { label: 'Text', icon: 'letter-case', fields: [['text', 'Text', '']] },
  email: { label: 'Email', icon: 'mail', fields: [['to', 'Email address', ''], ['sub', 'Subject', ''], ['body', 'Message', '']] },
  phone: { label: 'Phone call', icon: 'phone', fields: [['tel', 'Phone number', '+91']] },
  sms: { label: 'SMS', icon: 'message', fields: [['tel', 'Phone number', '+91'], ['msg', 'Message', '']] },
};
const wifiEsc = (s) => s.replace(/([\\;,:"])/g, '\\$1');

function payload(type, v) {
  const e = encodeURIComponent;
  switch (type) {
    case 'url': return v.url && v.url !== 'https://' ? (/^[a-z]+:/i.test(v.url) ? v.url : 'https://' + v.url) : '';
    case 'upi': {
      if (!v.pa) return '';
      const q = [`pa=${e(v.pa.trim())}`, v.pn && `pn=${e(v.pn)}`, v.am && `am=${Number(v.am).toFixed(2)}`, 'cu=INR', v.tn && `tn=${e(v.tn)}`];
      return 'upi://pay?' + q.filter(Boolean).join('&');
    }
    case 'wifi': return v.ssid ? `WIFI:T:${v.sec === 'none' ? 'nopass' : v.sec};S:${wifiEsc(v.ssid)};${v.sec === 'none' ? '' : `P:${wifiEsc(v.pw || '')};`};` : '';
    case 'whatsapp': return v.num && v.num.replace(/\D/g, '').length > 6 ? `https://wa.me/${v.num.replace(/\D/g, '')}${v.msg ? '?text=' + e(v.msg) : ''}` : '';
    case 'contact': return v.name ? ['BEGIN:VCARD', 'VERSION:3.0', `FN:${v.name}`, `N:${v.name.split(' ').slice(-1)[0]};${v.name.split(' ').slice(0, -1).join(' ')}`,
      v.org && `ORG:${v.org}`, v.tel && `TEL;TYPE=CELL:${v.tel}`, v.email && `EMAIL:${v.email}`, v.web && `URL:${v.web}`, 'END:VCARD'].filter(Boolean).join('\n') : '';
    case 'text': return v.text || '';
    case 'email': return v.to ? `mailto:${v.to}${v.sub || v.body ? '?' : ''}${[v.sub && 'subject=' + e(v.sub), v.body && 'body=' + e(v.body)].filter(Boolean).join('&')}` : '';
    case 'phone': return v.tel && v.tel.length > 4 ? `tel:${v.tel.replace(/\s/g, '')}` : '';
    case 'sms': return v.tel && v.tel.length > 4 ? `SMSTO:${v.tel.replace(/\s/g, '')}:${v.msg || ''}` : '';
    default: return '';
  }
}

export function mount(stage) {
  let type = 'url';
  const vals = {};
  const look = { fg: '#111111', bg: '#ffffff', ec: 'M', size: 1024, label: '' };
  const ui = h(`<div>
    <div class="chips" style="position:static;margin:0 0 14px;padding:0;flex-wrap:wrap" data-types></div>
    <div class="row2"><div class="panel"><div class="opts" data-form></div></div>
      <div class="panel"><div class="qr-out"><canvas width="10" height="10" aria-label="QR code preview"></canvas></div>
        <p class="small muted" style="text-align:center;margin:10px 0 0" data-cap>Fill in the details to make your QR code.</p>
        <div class="opts" style="margin-top:14px">
          <div class="field"><span class="lbl">Colours</span><div class="color-row"><input type="color" class="swatch" data-fg value="#111111" aria-label="QR colour"><span class="small muted">QR</span><input type="color" class="swatch" data-bg value="#ffffff" aria-label="Background colour"><span class="small muted">Background</span></div></div>
          <div class="field"><span class="lbl">Text under the code (optional)</span><input class="input" data-label placeholder="Scan to pay"></div>
          <div class="field"><span class="lbl">Damage resistance</span><div class="seg" data-ec><button data-v="L">Low</button><button data-v="M" class="on">Medium</button><button data-v="Q">High</button><button data-v="H">Max</button></div></div>
        </div>
        <div style="display:flex;gap:8px;margin-top:16px;flex-wrap:wrap"><button class="btn primary" data-png style="flex:1">${icon('download')} PNG</button><button class="btn" data-svg style="flex:1">${icon('download')} SVG</button><button class="btn" data-copy>${icon('copy')}</button></div>
      </div></div></div>`);
  stage.append(ui);
  const canvas = $('canvas', ui);
  const tbox = $('[data-types]', ui);
  for (const [k, t] of Object.entries(TYPES)) {
    const b = h(`<button class="chip ${k === type ? 'on' : ''}">${icon(t.icon)} ${t.label}</button>`);
    b.onclick = () => { type = k; $$('.chip', tbox).forEach((x) => x.classList.toggle('on', x === b)); form(); };
    tbox.append(b);
  }
  function form() {
    const f = $('[data-form]', ui);
    f.innerHTML = '';
    for (const [key, label, ph] of TYPES[type].fields) {
      const row = h(`<div class="field"><label>${esc(label)}</label></div>`);
      let inp;
      if (key === 'sec') {
        inp = h('<select class="input"><option value="WPA">WPA / WPA2 / WPA3</option><option value="WEP">WEP</option><option value="none">No password</option></select>');
      } else if (key === 'text' || key === 'body' || (key === 'msg' && type !== 'sms')) {
        inp = h('<textarea class="input" rows="4"></textarea>');
      } else {
        inp = h(`<input class="input" ${key === 'am' ? 'inputmode="decimal"' : ''} ${['tel', 'num'].includes(key) ? 'inputmode="tel"' : ''}>`);
      }
      inp.placeholder = ph;
      inp.value = vals[type + key] ?? (key === 'url' ? 'https://' : '');
      inp.oninput = inp.onchange = () => { vals[type + key] = inp.value; draw(); };
      row.append(inp);
      f.append(row);
    }
    if (type === 'upi') f.append(h(`<div class="note">${icon('info-circle')}<span>Works with every UPI app: PhonePe, Google Pay, Paytm, BHIM. Put it on your shop counter or invoices.</span></div>`));
    draw();
  }
  const current = () => {
    const v = {};
    for (const [key] of TYPES[type].fields) v[key] = vals[type + key] ?? (key === 'sec' ? 'WPA' : '');
    return payload(type, v);
  };
  function render(target, px) {
    const text = current();
    if (!text) return null;
    let m;
    try { m = qrMatrix(text, look.ec); } catch (e) { return null; }
    const n = m.length; const q = 4;
    const cell = Math.floor(px / (n + q * 2));
    const labelH = look.label ? Math.round(cell * 7) : 0;
    target.width = cell * (n + q * 2);
    target.height = target.width + labelH;
    const c = target.getContext('2d');
    c.fillStyle = look.bg; c.fillRect(0, 0, target.width, target.height);
    c.fillStyle = look.fg;
    for (let r = 0; r < n; r++) for (let k = 0; k < n; k++) if (m[r][k]) c.fillRect((k + q) * cell, (r + q) * cell, cell, cell);
    if (look.label) {
      c.font = `600 ${Math.round(cell * 3.2)}px system-ui, sans-serif`;
      c.textAlign = 'center'; c.textBaseline = 'middle';
      c.fillText(look.label, target.width / 2, target.width + labelH / 2 - cell * 2);
    }
    return m;
  }
  function draw() {
    const m = render(canvas, 640);
    $('[data-cap]', ui).textContent = m ? `${m.length}×${m.length} QR code ready.` : 'Fill in the details to make your QR code.';
    if (!m) { canvas.width = canvas.height = 10; }
  }
  $('[data-fg]', ui).oninput = (e) => { look.fg = e.target.value; draw(); };
  $('[data-bg]', ui).oninput = (e) => { look.bg = e.target.value; draw(); };
  $('[data-label]', ui).oninput = (e) => { look.label = e.target.value; draw(); };
  $$('[data-ec] button', ui).forEach((b) => b.onclick = () => { look.ec = b.dataset.v; $$('[data-ec] button', ui).forEach((x) => x.classList.toggle('on', x === b)); draw(); });
  const name = () => `qr-${type}.`;
  $('[data-png]', ui).onclick = () => {
    const c = document.createElement('canvas');
    if (!render(c, look.size)) return toast('Fill in the details first.', true);
    c.toBlob((b) => { const a = document.createElement('a'); a.href = URL.createObjectURL(b); a.download = name() + 'png'; a.click(); });
  };
  $('[data-svg]', ui).onclick = () => {
    const text = current();
    if (!text) return toast('Fill in the details first.', true);
    const m = qrMatrix(text, look.ec);
    const n = m.length; const q = 4; const size = n + q * 2;
    let d = '';
    m.forEach((row, r) => row.forEach((on, k) => { if (on) d += `M${k + q} ${r + q}h1v1h-1z`; }));
    const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${size} ${size + (look.label ? 6 : 0)}" shape-rendering="crispEdges"><rect width="100%" height="100%" fill="${look.bg}"/><path d="${d}" fill="${look.fg}"/>${look.label ? `<text x="${size / 2}" y="${size + 2}" font-size="3" text-anchor="middle" font-family="sans-serif" fill="${look.fg}">${esc(look.label)}</text>` : ''}</svg>`;
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([svg], { type: 'image/svg+xml' }));
    a.download = name() + 'svg';
    a.click();
  };
  $('[data-copy]', ui).onclick = async () => {
    try {
      const c = document.createElement('canvas');
      if (!render(c, 1024)) return toast('Fill in the details first.', true);
      const blob = await new Promise((r) => c.toBlob(r));
      await navigator.clipboard.write([new ClipboardItem({ 'image/png': blob })]);
      toast('QR code copied');
    } catch (e) { toast('Copying images is not supported here. Use Download.', true); }
  };
  form();
}
