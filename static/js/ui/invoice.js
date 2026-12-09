// Invoice form (GST-ready) and the visual click-and-type invoice editor.
import { qrMatrix } from '../../vendor/qrcode.js';
import { run } from '../api.js';
import { $, $$, esc, h, icon, imageToDataURL, pickFile, store, toast } from '../util.js';
import { signatureDialog } from './editor.js';

export const STATES = {
  '01': 'Jammu and Kashmir', '02': 'Himachal Pradesh', '03': 'Punjab', '04': 'Chandigarh', '05': 'Uttarakhand', '06': 'Haryana',
  '07': 'Delhi', '08': 'Rajasthan', '09': 'Uttar Pradesh', '10': 'Bihar', '11': 'Sikkim', '12': 'Arunachal Pradesh', '13': 'Nagaland',
  '14': 'Manipur', '15': 'Mizoram', '16': 'Tripura', '17': 'Meghalaya', '18': 'Assam', '19': 'West Bengal', '20': 'Jharkhand',
  '21': 'Odisha', '22': 'Chhattisgarh', '23': 'Madhya Pradesh', '24': 'Gujarat', '26': 'Dadra and Nagar Haveli and Daman and Diu',
  '27': 'Maharashtra', '29': 'Karnataka', '30': 'Goa', '31': 'Lakshadweep', '32': 'Kerala', '33': 'Tamil Nadu', '34': 'Puducherry',
  '35': 'Andaman and Nicobar Islands', '36': 'Telangana', '37': 'Andhra Pradesh', '38': 'Ladakh',
};
const GSTIN = /^\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]$/;
const SYM = { INR: '₹', USD: '$', EUR: '€', GBP: '£', AED: 'AED ' };
const r2 = (n) => Math.round((n + Number.EPSILON) * 100) / 100;

export function fmtMoney(v, cur = 'INR') {
  const neg = v < 0;
  const [w, f] = Math.abs(v).toFixed(2).split('.');
  let whole = w;
  if (cur === 'INR' && w.length > 3) whole = w.slice(0, -3).replace(/\B(?=(\d{2})+(?!\d))/g, ',') + ',' + w.slice(-3);
  else if (cur !== 'INR') whole = w.replace(/\B(?=(\d{3})+(?!\d))/g, ',');
  return (neg ? '-' : '') + whole + '.' + f;
}

const ONES = ['', 'One', 'Two', 'Three', 'Four', 'Five', 'Six', 'Seven', 'Eight', 'Nine', 'Ten', 'Eleven', 'Twelve', 'Thirteen', 'Fourteen', 'Fifteen', 'Sixteen', 'Seventeen', 'Eighteen', 'Nineteen'];
const TENS = ['', '', 'Twenty', 'Thirty', 'Forty', 'Fifty', 'Sixty', 'Seventy', 'Eighty', 'Ninety'];
const w99 = (n) => (n < 20 ? ONES[n] : TENS[Math.floor(n / 10)] + (n % 10 ? ' ' + ONES[n % 10] : ''));
const w999 = (n) => [Math.floor(n / 100) ? ONES[Math.floor(n / 100)] + ' Hundred' : '', n % 100 ? w99(n % 100) : ''].filter(Boolean).join(' ');
function indian(n) {
  const parts = [];
  for (const [name, d] of [['Crore', 1e7], ['Lakh', 1e5], ['Thousand', 1e3]]) {
    const q = Math.floor(n / d); n %= d;
    if (q) parts.push(`${q >= 1000 ? indian(q) : w999(q)} ${name}`);
  }
  if (n) parts.push(w999(n));
  return parts.join(' ');
}
export function words(v, cur) {
  const whole = Math.floor(v + 1e-9); const p = Math.round((v - whole) * 100);
  if (cur === 'INR') return `Rupees ${indian(whole) || 'Zero'}${p ? ` and ${w99(p)} Paise` : ''} Only`;
  const parts = [];
  let n = whole;
  for (const [name, d] of [['Billion', 1e9], ['Million', 1e6], ['Thousand', 1e3]]) { const q = Math.floor(n / d); n %= d; if (q) parts.push(`${w999(q)} ${name}`); }
  if (n) parts.push(w999(n));
  return `${parts.join(' ') || 'Zero'} ${cur}${p ? ` and ${String(p).padStart(2, '0')}/100` : ''} only`;
}

export function compute(inv) {
  const mode = inv.tax_mode;
  const groups = {};
  let sub = 0;
  const lines = (inv.items || []).filter((i) => String(i.name || '').trim()).map((i) => {
    const net = r2((+i.qty || 0) * (+i.price || 0));
    const rate = mode === 'none' ? 0 : +i.tax || 0;
    sub += net;
    groups[rate] = (groups[rate] || 0) + net;
    return { ...i, net };
  });
  const taxes = [];
  for (const rate of Object.keys(groups).map(Number).sort((a, b) => a - b)) {
    const amt = r2(groups[rate] * rate / 100);
    if (mode === 'gst_intra') { const half = r2(amt / 2); taxes.push([`CGST ${rate / 2}%`, half], [`SGST ${rate / 2}%`, r2(amt - half)]); }
    else if (mode === 'gst_inter') taxes.push([`IGST ${rate}%`, amt]);
    else if (mode === 'vat') taxes.push([`Tax ${rate}%`, amt]);
  }
  const tax = r2(taxes.reduce((a, [, v]) => a + v, 0));
  const grand = r2(sub + tax);
  const round = inv.round_off ? r2(Math.round(grand) - grand) : 0;
  return { lines, taxes, sub: r2(sub), tax, grand, round, total: r2(grand + round) };
}

function upiQr(upi, name, amount) {
  if (!/^[\w.\-]{2,}@[a-zA-Z]{2,}$/.test(upi || '')) return null;
  const url = `upi://pay?pa=${encodeURIComponent(upi)}&pn=${encodeURIComponent(name || '')}${amount ? `&am=${amount.toFixed(2)}` : ''}&cu=INR`;
  const m = qrMatrix(url, 'M');
  const n = m.length; const cell = 8; const q = 3;
  const c = document.createElement('canvas');
  c.width = c.height = (n + q * 2) * cell;
  const x = c.getContext('2d');
  x.fillStyle = '#fff'; x.fillRect(0, 0, c.width, c.height); x.fillStyle = '#000';
  m.forEach((row, r) => row.forEach((on, k) => on && x.fillRect((k + q) * cell, (r + q) * cell, cell, cell)));
  return c.toDataURL('image/png');
}

function nextNumber(n) {
  const m = String(n || 'INV-000').match(/^(.*?)(\d+)(\D*)$/);
  if (!m) return n + '-2';
  return m[1] + String(Number(m[2]) + 1).padStart(m[2].length, '0') + m[3];
}

function defaultInvoice() {
  const today = new Date();
  const due = new Date(Date.now() + 15 * 864e5);
  const iso = (d) => d.toISOString().slice(0, 10);
  const last = store.get('invoice.last', null);
  return {
    title: last?.title || 'Tax Invoice', number: last ? nextNumber(last.number) : 'INV-001', date: iso(today), due_date: iso(due),
    currency: last?.currency || 'INR', tax_mode: 'gst_intra', place_of_supply: '', round_off: true,
    seller: store.get('invoice.seller', { name: '', address: '', city: '', pin: '', state: '', gstin: '', phone: '', email: '', country: 'IN' }),
    buyer: { name: '', address: '', city: '', pin: '', state: '', gstin: '', phone: '', email: '', country: 'IN' },
    items: [{ name: '', hsn: '', qty: 1, unit: 'Nos', price: '', tax: 18 }],
    bank: store.get('invoice.bank', { name: '', account: '', ifsc: '', upi: '' }),
    notes: store.get('invoice.notes', 'Thank you for your business!'), terms: '', accent: store.get('invoice.accent', '#1d4ed8'),
  };
}

// ---------------------------------------------------------------- form
export async function mount(host, { tool, files }) {
  const mode = tool.preset.mode;
  const inv = defaultInvoice();
  if (mode === 'pdf2e' && files[0]) {
    host.append(h(`<div class="note" data-reading>${icon('info-circle')}<span>Reading your invoice…</span></div>`));
    try {
      const res = await run('invoice_extract', [files[0].id], {});
      const x = res.report.invoice;
      Object.assign(inv, { number: x.number, date: x.date, currency: x.currency, tax_mode: x.tax_mode, items: x.items, round_off: false });
      inv.seller = { ...inv.seller, ...Object.fromEntries(Object.entries(x.seller).filter(([, v]) => v)) };
      inv.buyer = { ...inv.buyer, ...Object.fromEntries(Object.entries(x.buyer).filter(([, v]) => v)) };
    } catch (e) { /* fill by hand */ }
    $('[data-reading]', host)?.remove();
  }
  const party = (key, title) => `<div class="panel" data-party="${key}"><h3>${title}</h3><div class="opts">
      <div class="field"><label>${key === 'seller' ? 'Business name' : 'Customer name'}</label><input class="input" data-k="name"></div>
      <div class="field"><label>Address</label><textarea class="input" rows="2" data-k="address"></textarea></div>
      <div class="row2"><div class="field"><label>City</label><input class="input" data-k="city"></div><div class="field"><label>PIN code</label><input class="input" data-k="pin" inputmode="numeric" maxlength="10"></div></div>
      <div class="row2"><div class="field"><label>State</label><select class="input" data-k="state"><option value="">—</option>${Object.values(STATES).sort().map((s) => `<option>${s}</option>`).join('')}<option>Outside India</option></select></div>
      <div class="field"><label>GSTIN <span class="hint">${key === 'buyer' ? '(if registered)' : ''}</span></label><input class="input" data-k="gstin" maxlength="15" style="text-transform:uppercase" placeholder="22AAAAA0000A1Z5"></div></div>
      <div class="row2"><div class="field"><label>Phone</label><input class="input" data-k="phone" inputmode="tel"></div><div class="field"><label>Email</label><input class="input" data-k="email" inputmode="email"></div></div>
      ${key === 'seller' ? `<div class="field"><span class="lbl">Logo <span class="hint">(optional)</span></span><div class="logo-pick"><button type="button" class="btn sm" data-logo>${icon('photo-plus')} Choose logo</button></div></div>` : ''}
      <details><summary class="small muted" style="cursor:pointer">Outside India?</summary><div class="field" style="margin-top:8px"><label>Country code (2 letters)</label><input class="input" data-k="country" maxlength="2" style="text-transform:uppercase"></div></details>
    </div></div>`;
  const ui = h(`<div>
    <div class="inv-grid">${party('seller', 'Your business')}${party('buyer', 'Bill to')}</div>
    <div class="panel"><h3>Invoice details</h3><div class="opts">
      <div class="row3"><div class="field"><label>Title</label><select class="input" data-f="title"><option>Tax Invoice</option><option>Invoice</option><option>Bill of Supply</option><option>Proforma Invoice</option><option>Quotation</option><option>Receipt</option></select></div>
      <div class="field"><label>Invoice no.</label><input class="input" data-f="number"></div>
      <div class="field"><label>Currency</label><select class="input" data-f="currency"><option value="INR">₹ INR</option><option value="USD">$ USD</option><option value="EUR">€ EUR</option><option value="GBP">£ GBP</option><option value="AED">AED</option></select></div></div>
      <div class="row2"><div class="field"><label>Date</label><input class="input" type="date" data-f="date"></div><div class="field"><label>Due date</label><input class="input" type="date" data-f="due_date"></div></div>
      <div class="field"><label>Tax <span class="hint">(set automatically from the two states)</span></label><select class="input" data-f="tax_mode"><option value="gst_intra">GST within the same state (CGST + SGST)</option><option value="gst_inter">GST to another state (IGST)</option><option value="vat">VAT / sales tax</option><option value="none">No tax</option></select></div>
    </div></div>
    <div class="panel"><h3>Items</h3><div data-items></div>
      <button type="button" class="btn" data-add style="margin-top:6px">${icon('plus')} Add item</button>
      <div class="totals-box" data-totals style="margin-top:14px"></div></div>
    <div class="panel"><h3>Payment and notes</h3><div class="opts">
      <div class="row2"><div class="field"><label>UPI ID <span class="hint">(adds a scan-to-pay QR)</span></label><input class="input" data-b="upi" placeholder="yourname@okbank"></div><div class="field"><label>Bank name</label><input class="input" data-b="name"></div></div>
      <div class="row2"><div class="field"><label>Account number</label><input class="input" data-b="account" inputmode="numeric"></div><div class="field"><label>IFSC</label><input class="input" data-b="ifsc" style="text-transform:uppercase"></div></div>
      <div class="field"><label>Notes</label><textarea class="input" rows="2" data-f="notes"></textarea></div>
      <div class="field"><label>Terms <span class="hint">(optional)</span></label><textarea class="input" rows="2" data-f="terms" placeholder="Payment within 15 days. Goods once sold will not be taken back."></textarea></div>
      <label class="switch"><span>Round the total to the nearest rupee</span><input type="checkbox" data-round><i></i></label>
      <div class="field"><span class="lbl">Colour</span><div class="color-row" data-accent></div></div>
      <div class="field"><span class="lbl">Signature <span class="hint">(optional)</span></span><button type="button" class="btn sm" data-sign>${icon('signature')} Add signature</button></div>
      <label class="switch"><span>Remember my business and bank details on this device</span><input type="checkbox" data-remember checked><i></i></label>
    </div></div></div>`);
  host.append(ui);

  // bind parties
  for (const key of ['seller', 'buyer']) {
    const p = $(`[data-party=${key}]`, ui);
    $$('[data-k]', p).forEach((el) => {
      const k = el.dataset.k;
      el.value = inv[key][k] || (k === 'country' ? 'IN' : '');
      el.oninput = el.onchange = () => {
        inv[key][k] = k === 'gstin' || k === 'country' ? el.value.toUpperCase().trim() : el.value;
        if (k === 'gstin' && GSTIN.test(inv[key].gstin)) {
          const st = STATES[inv[key].gstin.slice(0, 2)];
          if (st) { inv[key].state = st; $('[data-k=state]', p).value = st; }
        }
        if (k === 'gstin' || k === 'state') autoTax();
        el.style.borderColor = k === 'gstin' && el.value && !GSTIN.test(el.value.toUpperCase()) ? 'var(--warning)' : '';
        totals();
      };
    });
  }
  const logoBtn = $('[data-logo]', ui);
  const showLogo = () => { if (inv.seller.logo) logoBtn.parentElement.innerHTML = `<img alt="Logo" src="${inv.seller.logo}"><button type="button" class="btn sm ghost" data-rmlogo>Remove</button>`; bindLogo(); };
  function bindLogo() {
    const b = $('[data-logo]', ui);
    if (b) b.onclick = async () => { const [f] = await pickFile('image/*'); if (!f) return; inv.seller.logo = (await imageToDataURL(f, 500)).url; showLogo(); };
    const rm = $('[data-rmlogo]', ui);
    if (rm) rm.onclick = () => { delete inv.seller.logo; rm.parentElement.innerHTML = `<button type="button" class="btn sm" data-logo>${icon('photo-plus')} Choose logo</button>`; bindLogo(); };
  }
  showLogo();
  bindLogo();

  $$('[data-f]', ui).forEach((el) => {
    el.value = inv[el.dataset.f] ?? '';
    el.oninput = el.onchange = () => { inv[el.dataset.f] = el.value; if (el.dataset.f === 'tax_mode') { inv._manualTax = true; items(); } totals(); };
  });
  $$('[data-b]', ui).forEach((el) => {
    el.value = inv.bank[el.dataset.b] || '';
    el.oninput = () => { inv.bank[el.dataset.b] = el.dataset.b === 'ifsc' ? el.value.toUpperCase() : el.value.trim(); };
  });
  const round = $('[data-round]', ui);
  round.checked = inv.round_off;
  round.onchange = () => { inv.round_off = round.checked; totals(); };
  const acc = $('[data-accent]', ui);
  ['#1d4ed8', '#0f766e', '#7c3aed', '#c2410c', '#be123c', '#111827'].forEach((c) => {
    const b = h(`<button type="button" class="swatch ${c === inv.accent ? 'on' : ''}" style="background:${c}" aria-label="Colour ${c}"></button>`);
    b.onclick = () => { inv.accent = c; $$('.swatch', acc).forEach((x) => x.classList.toggle('on', x === b)); };
    acc.append(b);
  });
  $('[data-sign]', ui).onclick = async () => {
    const s = await signatureDialog();
    if (s) { inv.signature = s.url; $('[data-sign]', ui).innerHTML = `${icon('check')} Signature added`; }
  };

  function autoTax() {
    if (inv._manualTax) return;
    const a = inv.seller.state; const b = inv.buyer.state;
    if (a && b) {
      inv.tax_mode = b === 'Outside India' ? 'none' : a === b ? 'gst_intra' : 'gst_inter';
      $('[data-f=tax_mode]', ui).value = inv.tax_mode;
    }
    inv.place_of_supply = b && b !== 'Outside India' ? b : '';
  }

  // items
  const box = $('[data-items]', ui);
  function items() {
    box.innerHTML = '';
    const noTax = inv.tax_mode === 'none';
    inv.items.forEach((it, i) => {
      const row = h(`<div class="panel" style="padding:12px;margin-bottom:8px;background:var(--surface-2);border-style:dashed">
        <div style="display:flex;gap:8px"><input class="input" placeholder="Item or service" data-i="name" style="flex:1"><button type="button" class="mini" data-rm aria-label="Remove item">${icon('trash')}</button></div>
        <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(90px,1fr));gap:8px;margin-top:8px">
          <label class="small muted">HSN/SAC<input class="input sm" data-i="hsn" inputmode="numeric"></label>
          <label class="small muted">Qty<input class="input sm" data-i="qty" inputmode="decimal"></label>
          <label class="small muted">Unit<input class="input sm" data-i="unit" list="units"></label>
          <label class="small muted">Rate<input class="input sm" data-i="price" inputmode="decimal" placeholder="0.00"></label>
          ${noTax ? '' : `<label class="small muted">Tax %<select class="input sm" data-i="tax">${[0, 0.25, 3, 5, 12, 18, 28].map((r) => `<option value="${r}">${r}%</option>`).join('')}</select></label>`}
          <div class="small muted">Amount<div class="amt" style="height:36px;display:flex;align-items:center;justify-content:flex-end;font-size:15px;color:var(--text)" data-amt></div></div>
        </div></div>`);
      $$('[data-i]', row).forEach((el) => {
        el.value = it[el.dataset.i] ?? '';
        el.oninput = el.onchange = () => { it[el.dataset.i] = el.dataset.i === 'tax' ? Number(el.value) : el.value; totals(); };
      });
      $('[data-rm]', row).onclick = () => { if (inv.items.length > 1) { inv.items.splice(i, 1); items(); totals(); } };
      box.append(row);
    });
    if (!$('#units')) document.body.append(h('<datalist id="units"><option>Nos</option><option>Pcs</option><option>Kg</option><option>Ltr</option><option>Mtr</option><option>Box</option><option>Hrs</option><option>Day</option><option>Month</option><option>Set</option></datalist>'));
    totals();
  }
  $('[data-add]', ui).onclick = () => { inv.items.push({ name: '', hsn: '', qty: 1, unit: 'Nos', price: '', tax: inv.items.at(-1)?.tax ?? 18 }); items(); $$('[data-i=name]', box).at(-1).focus(); };
  function totals() {
    const c = compute(inv);
    const cur = inv.currency; const sym = SYM[cur] || cur + ' ';
    $$('[data-amt]', box).forEach((el, i) => { const it = inv.items[i]; el.textContent = fmtMoney(r2((+it.qty || 0) * (+it.price || 0)), cur); });
    $('[data-totals]', ui).innerHTML = `<div><span class="muted">Subtotal</span><span>${sym}${fmtMoney(c.sub, cur)}</span></div>
      ${c.taxes.map(([l, v]) => `<div><span class="muted">${l}</span><span>${sym}${fmtMoney(v, cur)}</span></div>`).join('')}
      ${c.round ? `<div><span class="muted">Round off</span><span>${fmtMoney(c.round, cur)}</span></div>` : ''}
      <div class="grand"><span>Total</span><span>${sym}${fmtMoney(c.total, cur)}</span></div>
      <div class="small muted" style="justify-content:flex-end;text-align:right">${esc(words(c.total, cur))}</div>`;
  }
  autoTax();
  items();
  return {
    validate() {
      if (!inv.seller.name.trim()) return 'Enter your business name.';
      if (!inv.buyer.name.trim()) return 'Enter the customer name.';
      if (!compute(inv).lines.length) return 'Add at least one item with a name.';
      return null;
    },
    values() {
      const c = compute(inv);
      const out = JSON.parse(JSON.stringify(inv));
      delete out._manualTax;
      out.items = out.items.map((i) => ({ ...i, qty: +i.qty || 0, price: +i.price || 0, tax: +i.tax || 0 }));
      if (inv.bank.upi && out.currency === 'INR') out.upi_qr = upiQr(inv.bank.upi, inv.seller.name, c.total);
      if ($('[data-remember]', ui).checked) {
        store.set('invoice.seller', inv.seller);
        store.set('invoice.bank', inv.bank);
        store.set('invoice.notes', inv.notes);
        store.set('invoice.accent', inv.accent);
      }
      store.set('invoice.last', { number: inv.number, title: inv.title, currency: inv.currency });
      return { invoice: out };
    },
  };
}

// ---------------------------------------------------------------- visual editor
export async function mountVisual(host) {
  const inv = defaultInvoice();
  if (!inv.seller.name) Object.assign(inv.seller, { name: 'Your Business Name', address: 'Shop address', city: 'City', pin: '000000', state: 'Uttar Pradesh', phone: '+91 00000 00000' });
  inv.buyer = { name: 'Customer Name', address: 'Customer address', city: 'City', state: inv.seller.state || 'Uttar Pradesh' };
  inv.items = [{ name: 'Product or service', hsn: '9983', qty: 1, unit: 'Nos', price: 1000, tax: 18 }];
  const bar = h(`<div class="toolbar-row"><span class="grow small muted">Click any text on the invoice and type to change it. Amounts and totals update automatically.</span>
    <button type="button" class="btn sm" data-add>${icon('plus')} Add row</button><button type="button" class="btn sm ghost" data-rm>${icon('trash')} Remove last row</button></div>`);
  const frame = h('<iframe class="inv-frame" title="Invoice editor"></iframe>');
  host.append(bar, frame);
  let doc;
  const res = await run('invoice_template', [], { invoice: inv });
  frame.srcdoc = res.report.html;
  await new Promise((r) => { frame.onload = r; });
  doc = frame.contentDocument;
  doc.body.contentEditable = 'true';
  doc.body.spellcheck = false;
  doc.addEventListener('input', () => recalc(doc));
  $('[data-add]', bar).onclick = () => {
    const rows = doc.querySelectorAll('tr.item');
    const last = rows[rows.length - 1];
    const c = last.cloneNode(true);
    c.firstElementChild.textContent = rows.length + 1;
    last.after(c);
    recalc(doc);
  };
  $('[data-rm]', bar).onclick = () => { const rows = doc.querySelectorAll('tr.item'); if (rows.length > 1) { rows[rows.length - 1].remove(); recalc(doc); } };
  return {
    values() {
      const clone = doc.documentElement.cloneNode(true);
      clone.querySelector('body').removeAttribute('contenteditable');
      return { html: '<!doctype html>' + clone.outerHTML };
    },
  };
}

function num(s) { const m = String(s || '').replace(/,/g, '').match(/-?\d+(\.\d+)?/); return m ? Number(m[0]) : 0; }

function recalc(doc) {
  const tbl = doc.querySelector('table.totals');
  if (!tbl) return;
  const mode = tbl.dataset.mode; const cur = tbl.dataset.cur; const sym = tbl.dataset.sym;
  const groups = {};
  let sub = 0;
  doc.querySelectorAll('tr.item').forEach((r) => {
    const q = num(r.querySelector('.qty')?.textContent);
    const rate = num(r.querySelector('.rate')?.textContent);
    const tax = mode === 'none' ? 0 : num(r.querySelector('.tax')?.textContent);
    const amt = r2(q * rate);
    const cell = r.querySelector('.amount');
    const txt = fmtMoney(amt, cur);
    if (cell && cell.textContent !== txt && doc.activeElement !== cell) cell.textContent = txt;
    sub += amt;
    groups[tax] = (groups[tax] || 0) + amt;
  });
  const inv = { tax_mode: mode, round_off: !!tbl.querySelector('.roundoff'), items: Object.entries(groups).map(([t, v]) => ({ name: 'x', qty: 1, price: v, tax: +t })) };
  const c = compute(inv);
  const rows = [`<tr><td>Subtotal</td><td class='subtotal'>${sym}${fmtMoney(c.sub, cur)}</td></tr>`,
    ...c.taxes.map(([l, v]) => `<tr class='taxrow'><td>${l}</td><td>${sym}${fmtMoney(v, cur)}</td></tr>`),
    inv.round_off ? `<tr class='roundoff'><td>Round off</td><td>${fmtMoney(c.round, cur)}</td></tr>` : '',
    `<tr class='grand'><td>Total</td><td class='grandv'>${sym}${fmtMoney(c.total, cur)}</td></tr>`];
  tbl.innerHTML = rows.join('');
  const w = doc.querySelector('.words');
  if (w) w.textContent = words(c.total, cur);
}
