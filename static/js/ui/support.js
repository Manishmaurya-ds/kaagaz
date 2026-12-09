// "Support Kaagaz" page: UPI QR with suggested amounts, copy UPI ID, other donation links.
// Configured on the server with DONATE_UPI, DONATE_NAME, DONATE_MESSAGE and DONATE_LINKS.
import { qrMatrix } from '../../vendor/qrcode.js';
import { $, $$, h, icon, toast } from '../util.js';

const AMOUNTS = [21, 51, 101, 251, 501];

export function upiLink(upi, name, amount) {
  const q = [`pa=${encodeURIComponent(upi)}`, `pn=${encodeURIComponent(name || '')}`, 'tn=Support%20Kaagaz', 'cu=INR'];
  if (amount) q.push(`am=${Number(amount).toFixed(2)}`);
  return 'upi://pay?' + q.join('&');
}

function drawQr(canvas, text) {
  const m = qrMatrix(text, 'M');
  const n = m.length; const q = 3; const cell = 8;
  canvas.width = canvas.height = (n + q * 2) * cell;
  const c = canvas.getContext('2d');
  c.fillStyle = '#fff'; c.fillRect(0, 0, canvas.width, canvas.height);
  c.fillStyle = '#111';
  m.forEach((row, r) => row.forEach((on, k) => on && c.fillRect((k + q) * cell, (r + q) * cell, cell, cell)));
}

export function renderSupport(host, site) {
  const d = site.donate || {};
  const mobile = matchMedia('(pointer: coarse)').matches;
  const page = h(`<div class="tool c-india">
    <button class="back">${icon('arrow-left')} All tools</button>
    <div class="tool-head"><span class="tile" style="--c:#e11d48">${icon('heart')}</span><div><h1>Support Kaagaz</h1>
      <p></p></div></div>
    <div class="support-grid"></div>
    <div class="note">${icon('info-circle')}<span>Kaagaz stays free for everyone, whether or not you donate. Thank you for using it!</span></div>
  </div>`);
  $('.tool-head p', page).textContent = d.message || 'Kaagaz is free for everyone, with no ads and no sign-up. Running the server costs money and building it takes time. If it helped you, a small contribution keeps it going.';
  $('.back', page).onclick = () => { location.hash = '#/'; };
  const grid = $('.support-grid', page);

  if (d.upi) {
    let amount = 51;
    const card = h(`<div class="panel support-upi"><h3>${icon('currency-rupee')} Pay with UPI</h3>
      <div class="seg amounts" role="radiogroup" aria-label="Amount"></div>
      <div class="qr-out"><canvas aria-label="UPI QR code"></canvas></div>
      <p class="small muted" style="text-align:center;margin:10px 0 12px">Scan with any UPI app: PhonePe, Google Pay, Paytm, BHIM.</p>
      <div class="upi-id"><span class="small muted">UPI ID</span><b></b><button type="button" class="btn sm" data-copy>${icon('copy')} Copy</button></div>
      ${mobile ? `<a class="btn primary big" data-open style="width:100%;margin-top:12px">${icon('external-link')} Open my UPI app</a>` : ''}
    </div>`);
    $('.upi-id b', card).textContent = d.upi;
    const seg = $('.amounts', card);
    const draw = () => {
      const link = upiLink(d.upi, d.name, amount);
      drawQr($('canvas', card), link);
      const open = $('[data-open]', card);
      if (open) { open.href = link; open.lastChild.textContent = amount ? ` Pay ₹${amount} with my UPI app` : ' Open my UPI app'; }
    };
    [...AMOUNTS, 0].forEach((a) => {
      const b = h(`<button type="button" role="radio" class="${a === amount ? 'on' : ''}">${a ? '₹' + a : 'Any amount'}</button>`);
      b.onclick = () => { amount = a; $$('button', seg).forEach((x) => x.classList.toggle('on', x === b)); draw(); };
      seg.append(b);
    });
    $('[data-copy]', card).onclick = async () => {
      try { await navigator.clipboard.writeText(d.upi); toast('UPI ID copied'); } catch (e) { toast('Copy failed. Select the UPI ID and copy it.', true); }
    };
    draw();
    grid.append(card);
  }

  const other = h(`<div class="panel"><h3>Other ways to help</h3><div class="support-links"></div></div>`);
  const list = $('.support-links', other);
  for (const l of d.links || []) {
    const a = h(`<a class="btn" target="_blank" rel="noopener">${icon(/github/i.test(l.label) ? 'brand-github' : 'heart')} <span></span></a>`);
    a.href = l.url;
    $('span', a).textContent = l.label;
    list.append(a);
  }
  if (site.github) {
    const a = h(`<a class="btn" target="_blank" rel="noopener">${icon('star')} Star it on GitHub (free)</a>`);
    a.href = site.github;
    list.append(a);
  }
  const share = h(`<button type="button" class="btn">${icon('external-link')} Share with a friend (free)</button>`);
  share.onclick = async () => {
    const url = location.origin + '/';
    try {
      if (navigator.share) await navigator.share({ title: 'Kaagaz: free PDF tools', url });
      else { await navigator.clipboard.writeText(url); toast('Link copied. Send it to a friend!'); }
    } catch (e) { /* cancelled */ }
  };
  list.append(share);
  grid.append(other);
  host.append(page);
}

export function supportNudge() {
  return h(`<p class="small muted nudge">Kaagaz is free, with no ads. If it saved you time, <a href="#/support">${icon('heart')} support it</a>.</p>`);
}

