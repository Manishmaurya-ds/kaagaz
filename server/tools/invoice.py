"""Invoices: GST-ready invoice PDF, visual invoice, e-invoices (Factur-X/ZUGFeRD, XRechnung UBL/CII, India GST JSON)."""
from __future__ import annotations

import datetime as dt
import html as htmlmod
import json
import re
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import pikepdf
from lxml import etree

from .. import core
from ..core import ToolError, html_to_pdf, zip_files
from ..pdfops import text_pages, wrap_html
from ..registry import Ctx, Result, opt, tool

D = Decimal
TAX_MODES = [["gst_intra", "GST within state (CGST + SGST)"], ["gst_inter", "GST to another state (IGST)"],
             ["vat", "VAT / sales tax"], ["none", "No tax"]]
STATE_CODES = {
    "01": "Jammu and Kashmir", "02": "Himachal Pradesh", "03": "Punjab", "04": "Chandigarh", "05": "Uttarakhand",
    "06": "Haryana", "07": "Delhi", "08": "Rajasthan", "09": "Uttar Pradesh", "10": "Bihar", "11": "Sikkim",
    "12": "Arunachal Pradesh", "13": "Nagaland", "14": "Manipur", "15": "Mizoram", "16": "Tripura",
    "17": "Meghalaya", "18": "Assam", "19": "West Bengal", "20": "Jharkhand", "21": "Odisha", "22": "Chhattisgarh",
    "23": "Madhya Pradesh", "24": "Gujarat", "26": "Dadra and Nagar Haveli and Daman and Diu", "27": "Maharashtra",
    "29": "Karnataka", "30": "Goa", "31": "Lakshadweep", "32": "Kerala", "33": "Tamil Nadu", "34": "Puducherry",
    "35": "Andaman and Nicobar Islands", "36": "Telangana", "37": "Andhra Pradesh", "38": "Ladakh",
}
GSTIN_RE = re.compile(r"\b\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]\b")
SYMBOLS = {"INR": "₹", "USD": "$", "EUR": "€", "GBP": "£", "AED": "AED ", "JPY": "¥"}


def money(v) -> Decimal:
    try:
        return D(str(v or 0)).quantize(D("0.01"), ROUND_HALF_UP)
    except Exception:
        return D("0.00")


def fmt_money(v: Decimal, cur: str) -> str:
    v = money(v)
    if cur == "INR":  # Indian grouping: 12,34,567.89
        whole, frac = f"{abs(v):.2f}".split(".")
        if len(whole) > 3:
            whole = f"{_group2(whole[:-3])},{whole[-3:]}"
        return f"{'-' if v < 0 else ''}{whole}.{frac}"
    return f"{v:,.2f}"


def _group2(s: str) -> str:
    parts = []
    while len(s) > 2:
        parts.insert(0, s[-2:])
        s = s[:-2]
    if s:
        parts.insert(0, s)
    return ",".join(parts)


ONES = ["", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten", "Eleven", "Twelve",
        "Thirteen", "Fourteen", "Fifteen", "Sixteen", "Seventeen", "Eighteen", "Nineteen"]
TENS = ["", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety"]


def _words_99(n: int) -> str:
    return ONES[n] if n < 20 else (TENS[n // 10] + (" " + ONES[n % 10] if n % 10 else ""))


def _words_999(n: int) -> str:
    h, r = divmod(n, 100)
    return " ".join(x for x in ((ONES[h] + " Hundred") if h else "", _words_99(r) if r else "") if x)


def _indian_words(n: int) -> str:
    parts = []
    for name, div in (("Crore", 10 ** 7), ("Lakh", 10 ** 5), ("Thousand", 1000)):
        q, n = divmod(n, div)
        if q:
            parts.append(f"{_indian_words(q) if q >= 1000 else _words_999(q)} {name}")
    if n:
        parts.append(_words_999(n))
    return " ".join(parts)


def amount_in_words(v: Decimal, cur: str) -> str:
    v = money(v)
    whole = int(v)
    cents = int((v - whole) * 100)
    if cur == "INR":
        words = _indian_words(whole) or "Zero"
        return f"Rupees {words}" + (f" and {_words_99(cents)} Paise" if cents else "") + " Only"
    parts = []
    for name, div in (("Billion", 10 ** 9), ("Million", 10 ** 6), ("Thousand", 1000)):
        q, whole = divmod(whole, div)
        if q:
            parts.append(f"{_words_999(q)} {name}")
    if whole:
        parts.append(_words_999(whole))
    words = " ".join(parts) or "Zero"
    return f"{words} {cur}" + (f" and {cents:02d}/100" if cents else "") + " only"


# --------------------------------------------------------------------------
# Calculation
# --------------------------------------------------------------------------
def compute(inv: dict) -> dict:
    mode = inv.get("tax_mode", "gst_intra")
    lines, groups = [], {}
    for it in inv.get("items") or []:
        if not str(it.get("name", "")).strip():
            continue
        qty = D(str(it.get("qty") or 0))
        price = money(it.get("price"))
        disc = D(str(it.get("discount") or 0))
        rate = D(str(it.get("tax") or 0)) if mode != "none" else D(0)
        net = money(qty * price * (1 - disc / 100))
        lines.append({**it, "qty": qty, "price": price, "tax": rate, "net": net, "discount": disc})
        groups[rate] = groups.get(rate, D(0)) + net
    taxes = []
    for rate, base in sorted(groups.items()):
        amt = money(base * rate / 100)
        if mode == "gst_intra":
            half = money(amt / 2)
            taxes.append({"label": f"CGST {rate / 2:g}%", "rate": rate, "base": base, "amount": half, "kind": "cgst"})
            taxes.append({"label": f"SGST {rate / 2:g}%", "rate": rate, "base": base, "amount": amt - half, "kind": "sgst"})
        elif mode == "gst_inter":
            taxes.append({"label": f"IGST {rate:g}%", "rate": rate, "base": base, "amount": amt, "kind": "igst"})
        elif mode == "vat":
            taxes.append({"label": f"Tax {rate:g}%", "rate": rate, "base": base, "amount": amt, "kind": "vat"})
    subtotal = sum((l["net"] for l in lines), D("0.00"))
    tax_total = sum((t["amount"] for t in taxes), D("0.00"))
    grand = subtotal + tax_total
    round_off = D("0.00")
    if inv.get("round_off"):
        round_off = grand.quantize(D("1"), ROUND_HALF_UP) - grand
    paid = money(inv.get("paid"))
    return {"lines": lines, "taxes": taxes, "groups": groups, "subtotal": money(subtotal),
            "tax_total": money(tax_total), "grand": money(grand), "round_off": money(round_off),
            "payable": money(grand + round_off - paid), "paid": paid}


def _date(s: str | None) -> dt.date | None:
    if not s:
        return None
    for f in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%Y%m%d", "%d %b %Y", "%d %B %Y"):
        try:
            return dt.datetime.strptime(str(s).strip(), f).date()
        except ValueError:
            continue
    return None


def _nice_date(s):
    d = _date(s)
    return d.strftime("%d %b %Y") if d else (s or "")


# --------------------------------------------------------------------------
# HTML template
# --------------------------------------------------------------------------
INVOICE_CSS = """
@page { size: A4; margin: 14mm 14mm 16mm; }
* { box-sizing: border-box; }
body { font-family: 'Inter', 'Noto Sans', 'DejaVu Sans', 'FreeSans', sans-serif; font-size: 9.6pt; color: #1f2937; margin: 0; }
.top { display: flex; justify-content: space-between; align-items: flex-start; gap: 20px; }
.logo { max-height: 56px; max-width: 180px; margin-bottom: 8px; display: block; }
.seller-name { font-size: 15pt; font-weight: 700; color: #111827; }
.muted { color: #6b7280; }
.title { text-align: right; }
.title h1 { margin: 0; font-size: 20pt; letter-spacing: .06em; color: var(--accent); font-weight: 700; }
.meta { margin-top: 6px; border-collapse: collapse; margin-left: auto; }
.meta td { padding: 2px 0 2px 14px; text-align: right; }
.meta td:first-child { color: #6b7280; }
.parties { display: flex; gap: 14px; margin: 18px 0 14px; }
.box { flex: 1; border: 1px solid #e5e7eb; border-radius: 8px; padding: 10px 12px; }
.box h4 { margin: 0 0 4px; font-size: 7.6pt; letter-spacing: .1em; color: var(--accent); text-transform: uppercase; }
.box .n { font-weight: 600; font-size: 10.5pt; }
table.items { width: 100%; border-collapse: collapse; }
table.items th { background: var(--accent); color: #fff; font-weight: 600; font-size: 8.4pt; padding: 7px 6px; text-align: left; }
table.items th:first-child { border-radius: 6px 0 0 6px; } table.items th:last-child { border-radius: 0 6px 6px 0; }
table.items td { padding: 7px 6px; border-bottom: 1px solid #eef0f3; vertical-align: top; }
.r { text-align: right; } .c { text-align: center; }
.bottom { display: flex; gap: 20px; margin-top: 14px; align-items: flex-start; }
.left { flex: 1; }
.totals { width: 46%; border-collapse: collapse; }
.totals td { padding: 4px 6px; } .totals td:last-child { text-align: right; }
.totals .grand td { border-top: 2px solid var(--accent); font-size: 12pt; font-weight: 700; padding-top: 8px; }
.words { margin-top: 8px; font-style: italic; color: #374151; }
.pay { display: flex; gap: 12px; align-items: center; margin-top: 10px; }
.pay img { width: 92px; height: 92px; }
.notes { margin-top: 10px; white-space: pre-wrap; }
.sign { margin-top: 26px; text-align: right; }
.sign .line { margin-top: 38px; border-top: 1px solid #9ca3af; display: inline-block; padding-top: 4px; min-width: 170px; text-align: center; }
.sign img { max-height: 46px; display: block; margin: 0 0 -34px auto; }
.foot { margin-top: 18px; font-size: 7.6pt; color: #9ca3af; text-align: center; }
"""


def invoice_html(inv: dict, editable: bool = False) -> str:
    e = lambda s: htmlmod.escape(str(s or ""))  # noqa: E731
    cur = inv.get("currency", "INR") or "INR"
    sym = SYMBOLS.get(cur, cur + " ")
    calc = compute(inv)
    accent = inv.get("accent") or "#1d4ed8"
    s, b = inv.get("seller") or {}, inv.get("buyer") or {}
    mode = inv.get("tax_mode", "gst_intra")
    gst = mode.startswith("gst")
    show_hsn = gst or any(i.get("hsn") for i in calc["lines"])

    def party(p, who):
        lines = [f"<div class='n'>{e(p.get('name'))}</div>"]
        if p.get("address"):
            lines.append(e(p["address"]).replace("\n", "<br>"))
        loc = " ".join(x for x in (p.get("city"), p.get("pin")) if x)
        st = p.get("state") or STATE_CODES.get(str(p.get("gstin", ""))[:2], "")
        if loc or st:
            lines.append(e(", ".join(x for x in (loc, st) if x)))
        if p.get("gstin"):
            lines.append(f"<b>{'GSTIN' if gst or cur == 'INR' else 'Tax ID'}:</b> {e(p['gstin'])}")
        contact = " · ".join(e(x) for x in (p.get("phone"), p.get("email")) if x)
        if contact:
            lines.append(f"<span class='muted'>{contact}</span>")
        return f"<div class='box'><h4>{who}</h4>{'<br>'.join(lines)}</div>"

    rows = []
    for n, l in enumerate(calc["lines"], 1):
        tds = [f"<td class='c'>{n}</td>", f"<td>{e(l.get('name'))}" +
               (f"<div class='muted'>{e(l.get('desc'))}</div>" if l.get("desc") else "") + "</td>"]
        if show_hsn:
            tds.append(f"<td>{e(l.get('hsn'))}</td>")
        tds += [f"<td class='r qty'>{l['qty'].normalize():f} {e(l.get('unit') or '')}</td>",
                f"<td class='r rate'>{fmt_money(l['price'], cur)}</td>"]
        if mode != "none":
            tds.append(f"<td class='r tax'>{l['tax'].normalize():f}%</td>")
        tds.append(f"<td class='r amount'>{fmt_money(l['net'], cur)}</td>")
        rows.append(f"<tr class='item'>{''.join(tds)}</tr>")
    head = ["<th class='c' style='width:24px'>#</th>", "<th>Item</th>"]
    if show_hsn:
        head.append("<th style='width:62px'>HSN/SAC</th>")
    head += ["<th class='r' style='width:70px'>Qty</th>", "<th class='r' style='width:82px'>Rate</th>"]
    if mode != "none":
        head.append("<th class='r' style='width:50px'>Tax</th>")
    head.append(f"<th class='r' style='width:96px'>Amount ({e(cur)})</th>")

    tot = [f"<tr><td>Subtotal</td><td class='subtotal'>{sym}{fmt_money(calc['subtotal'], cur)}</td></tr>"]
    for t in calc["taxes"]:
        tot.append(f"<tr class='taxrow' data-kind='{t['kind']}' data-rate='{t['rate']}'><td>{e(t['label'])}</td>"
                   f"<td>{sym}{fmt_money(t['amount'], cur)}</td></tr>")
    if calc["round_off"] or inv.get("round_off"):
        tot.append(f"<tr class='roundoff'><td>Round off</td><td>{fmt_money(calc['round_off'], cur)}</td></tr>")
    if calc["paid"]:
        tot.append(f"<tr><td>Paid</td><td>-{sym}{fmt_money(calc['paid'], cur)}</td></tr>")
    tot.append(f"<tr class='grand'><td>{'Balance due' if calc['paid'] else 'Total'}</td>"
               f"<td class='grandv'>{sym}{fmt_money(calc['payable'], cur)}</td></tr>")

    bank = inv.get("bank") or {}
    pay_lines = [f"<b>{k}:</b> {e(bank.get(v))}" for k, v in (("Bank", "name"), ("A/c No", "account"),
                 ("IFSC", "ifsc"), ("Account name", "holder"), ("UPI", "upi")) if bank.get(v)]
    qr = inv.get("upi_qr")
    pay_html = ""
    if pay_lines or qr:
        pay_html = ("<div class='pay'>" + (f"<img src='{e(qr)}' alt='UPI QR'>" if qr and str(qr).startswith("data:image") else "")
                    + "<div><div class='muted' style='font-size:7.6pt;letter-spacing:.1em'>PAYMENT DETAILS</div>"
                    + "<br>".join(pay_lines) + (("<div class='muted'>Scan to pay with any UPI app</div>") if qr else "")
                    + "</div></div>")
    meta_rows = [("Invoice no.", inv.get("number")), ("Date", _nice_date(inv.get("date"))),
                 ("Due date", _nice_date(inv.get("due_date")))]
    if gst and inv.get("place_of_supply"):
        meta_rows.append(("Place of supply", inv.get("place_of_supply")))
    meta_html = "".join(f"<tr><td>{k}</td><td><b>{e(v)}</b></td></tr>" for k, v in meta_rows if v)
    logo = inv.get("seller", {}).get("logo")
    sig = inv.get("signature")
    title = inv.get("title") or ("Tax Invoice" if gst else "Invoice")
    body = f"""
<div class='top'>
  <div>{f"<img class='logo' src='{e(logo)}'>" if logo and str(logo).startswith('data:image') else ''}
    <div class='seller-name'>{e(s.get('name'))}</div>
    <div class='muted'>{e(s.get('address')).replace(chr(10), '<br>')}</div>
    <div class='muted'>{e(', '.join(x for x in (s.get('city'), s.get('pin'), s.get('state') or STATE_CODES.get(str(s.get('gstin',''))[:2], '')) if x))}</div>
    {f"<div><b>GSTIN:</b> {e(s.get('gstin'))}</div>" if s.get('gstin') else ''}
    <div class='muted'>{' · '.join(e(x) for x in (s.get('phone'), s.get('email')) if x)}</div>
  </div>
  <div class='title'><h1>{e(title).upper()}</h1><table class='meta'>{meta_html}</table></div>
</div>
<div class='parties'>{party(b, 'Bill to')}{party(inv.get('ship_to'), 'Ship to') if (inv.get('ship_to') or {}).get('name') else ''}</div>
<table class='items'><thead><tr>{''.join(head)}</tr></thead><tbody>{''.join(rows)}</tbody></table>
<div class='bottom'>
  <div class='left'>
    <div class='words'>{e(amount_in_words(calc['payable'], cur))}</div>
    {pay_html}
    {f"<div class='notes'><b>Notes</b><br>{e(inv.get('notes'))}</div>" if inv.get('notes') else ''}
    {f"<div class='notes muted'><b>Terms</b><br>{e(inv.get('terms'))}</div>" if inv.get('terms') else ''}
  </div>
  <table class='totals' data-mode='{mode}' data-cur='{e(cur)}' data-sym='{e(sym)}'>{''.join(tot)}</table>
</div>
<div class='sign'>{f"<img src='{e(sig)}'>" if sig and str(sig).startswith('data:image') else ''}<div class='line'>For {e(s.get('name'))}<br><span class='muted'>Authorised signatory</span></div></div>
<div class='foot'>{'This is a computer-generated invoice.' if inv.get('footer', True) else ''}</div>"""
    css = INVOICE_CSS.replace("var(--accent)", accent)
    if editable:
        css += "[contenteditable]:focus{outline:2px solid #93c5fd;border-radius:3px}"
    return wrap_html(body, f"Invoice {inv.get('number', '')}", css)


def sample_invoice() -> dict:
    today = dt.date.today()
    return {
        "title": "Tax Invoice", "number": "INV-001", "date": today.isoformat(),
        "due_date": (today + dt.timedelta(days=15)).isoformat(), "currency": "INR", "tax_mode": "gst_intra",
        "place_of_supply": "Uttar Pradesh",
        "seller": {"name": "Your Business Name", "address": "Shop 12, Main Market", "city": "Varanasi",
                   "pin": "221001", "state": "Uttar Pradesh", "gstin": "09ABCDE1234F1Z5",
                   "phone": "+91 98765 43210", "email": "hello@yourbusiness.in"},
        "buyer": {"name": "Customer Name", "address": "Customer address", "city": "Lucknow", "pin": "226001",
                  "state": "Uttar Pradesh", "gstin": ""},
        "items": [{"name": "Product or service", "hsn": "9983", "qty": 1, "unit": "Nos", "price": 1000, "tax": 18}],
        "notes": "Thank you for your business!", "bank": {}, "round_off": True,
    }


# --------------------------------------------------------------------------
# XML: Factur-X / ZUGFeRD (CII) and XRechnung (UBL)
# --------------------------------------------------------------------------
NS_CII = {"rsm": "urn:un:unece:uncefact:data:standard:CrossIndustryInvoice:100",
          "ram": "urn:un:unece:uncefact:data:standard:ReusableAggregateBusinessInformationEntity:100",
          "udt": "urn:un:unece:uncefact:data:standard:UnqualifiedDataType:100",
          "qdt": "urn:un:unece:uncefact:data:standard:QualifiedDataType:100"}
NS_UBL = {None: "urn:oasis:names:specification:ubl:schema:xsd:Invoice-2",
          "cac": "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2",
          "cbc": "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2"}
UNITS = {"nos": "C62", "pcs": "H87", "piece": "H87", "pc": "H87", "kg": "KGM", "kgs": "KGM", "g": "GRM",
         "m": "MTR", "mtr": "MTR", "l": "LTR", "ltr": "LTR", "hrs": "HUR", "hr": "HUR", "hour": "HUR",
         "day": "DAY", "days": "DAY", "box": "XBX", "set": "SET", "month": "MON"}


def _unit(u) -> str:
    return UNITS.get(str(u or "").lower().strip(), "C62")


def _cat(rate: Decimal, mode: str) -> str:
    if mode == "none":
        return "O"
    return "S" if rate > 0 else "Z"


def _country(p: dict) -> str:
    c = str(p.get("country") or "").strip().upper()
    return c[:2] if len(c) >= 2 else "IN"


def build_cii(inv: dict) -> bytes:
    calc = compute(inv)
    cur = inv.get("currency", "INR")
    mode = inv.get("tax_mode", "gst_intra")
    E = lambda p, tag, text=None, **attr: _sub(p, NS_CII, tag, text, **attr)  # noqa: E731
    root = etree.Element(etree.QName(NS_CII["rsm"], "CrossIndustryInvoice"), nsmap=NS_CII)
    ctxe = E(root, "rsm:ExchangedDocumentContext")
    E(E(ctxe, "ram:GuidelineSpecifiedDocumentContextParameter"), "ram:ID", "urn:cen.eu:en16931:2017")
    doc = E(root, "rsm:ExchangedDocument")
    E(doc, "ram:ID", inv.get("number") or "1")
    E(doc, "ram:TypeCode", "380")
    E(E(doc, "ram:IssueDateTime"), "udt:DateTimeString", _ymd(inv.get("date")), format="102")
    if inv.get("notes"):
        E(E(doc, "ram:IncludedNote"), "ram:Content", inv["notes"])
    tx = E(root, "rsm:SupplyChainTradeTransaction")
    for n, l in enumerate(calc["lines"], 1):
        li = E(tx, "ram:IncludedSupplyChainTradeLineItem")
        E(E(li, "ram:AssociatedDocumentLineDocument"), "ram:LineID", str(n))
        prod = E(li, "ram:SpecifiedTradeProduct")
        E(prod, "ram:Name", l.get("name"))
        if l.get("hsn"):
            cls = E(prod, "ram:DesignatedProductClassification")
            E(cls, "ram:ClassCode", str(l["hsn"]), listID="HS")
        agr = E(li, "ram:SpecifiedLineTradeAgreement")
        E(E(agr, "ram:NetPriceProductTradePrice"), "ram:ChargeAmount", _amt(l["net"] / l["qty"] if l["qty"] else l["price"]))
        E(E(li, "ram:SpecifiedLineTradeDelivery"), "ram:BilledQuantity", _qty(l["qty"]), unitCode=_unit(l.get("unit")))
        st = E(li, "ram:SpecifiedLineTradeSettlement")
        tt = E(st, "ram:ApplicableTradeTax")
        E(tt, "ram:TypeCode", "VAT")
        E(tt, "ram:CategoryCode", _cat(l["tax"], mode))
        if mode != "none":
            E(tt, "ram:RateApplicablePercent", _qty(l["tax"]))
        E(E(st, "ram:SpecifiedTradeSettlementLineMonetarySummation"), "ram:LineTotalAmount", _amt(l["net"]))
    agr = E(tx, "ram:ApplicableHeaderTradeAgreement")
    if inv.get("buyer_reference"):
        E(agr, "ram:BuyerReference", inv["buyer_reference"])
    for tag, p in (("ram:SellerTradeParty", inv.get("seller") or {}), ("ram:BuyerTradeParty", inv.get("buyer") or {})):
        party = E(agr, tag)
        E(party, "ram:Name", p.get("name") or "-")
        if p.get("email") or p.get("phone"):
            pc = E(party, "ram:DefinedTradeContact")
            if p.get("phone"):
                E(E(pc, "ram:TelephoneUniversalCommunication"), "ram:CompleteNumber", p["phone"])
            if p.get("email"):
                E(E(pc, "ram:EmailURIUniversalCommunication"), "ram:URIID", p["email"])
        addr = E(party, "ram:PostalTradeAddress")
        if p.get("pin"):
            E(addr, "ram:PostcodeCode", str(p["pin"]))
        if p.get("address"):
            E(addr, "ram:LineOne", str(p["address"]).replace("\n", ", "))
        if p.get("city"):
            E(addr, "ram:CityName", p["city"])
        E(addr, "ram:CountryID", _country(p))
        if p.get("gstin"):
            E(E(party, "ram:SpecifiedTaxRegistration"), "ram:ID", p["gstin"], schemeID="VA")
    E(tx, "ram:ApplicableHeaderTradeDelivery")
    st = E(tx, "ram:ApplicableHeaderTradeSettlement")
    E(st, "ram:InvoiceCurrencyCode", cur)
    bank = inv.get("bank") or {}
    if bank.get("account"):
        pm = E(st, "ram:SpecifiedTradeSettlementPaymentMeans")
        E(pm, "ram:TypeCode", "58" if re.match(r"^[A-Z]{2}\d{2}", str(bank["account"])) else "30")
        acc = E(pm, "ram:PayeePartyCreditorFinancialAccount")
        if re.match(r"^[A-Z]{2}\d{2}", str(bank["account"])):
            E(acc, "ram:IBANID", str(bank["account"]).replace(" ", ""))
        else:
            E(acc, "ram:ProprietaryID", str(bank["account"]))
    for rate, base in sorted(calc["groups"].items()):
        tt = E(st, "ram:ApplicableTradeTax")
        E(tt, "ram:CalculatedAmount", _amt(money(base * rate / 100) if mode != "none" else 0))
        E(tt, "ram:TypeCode", "VAT")
        if mode == "none":
            E(tt, "ram:ExemptionReason", "Not subject to tax")
        E(tt, "ram:BasisAmount", _amt(base))
        E(tt, "ram:CategoryCode", _cat(rate, mode))
        if mode != "none":
            E(tt, "ram:RateApplicablePercent", _qty(rate))
    if inv.get("due_date"):
        E(E(E(st, "ram:SpecifiedTradePaymentTerms"), "ram:DueDateDateTime"), "udt:DateTimeString",
          _ymd(inv["due_date"]), format="102")
    ms = E(st, "ram:SpecifiedTradeSettlementHeaderMonetarySummation")
    E(ms, "ram:LineTotalAmount", _amt(calc["subtotal"]))
    E(ms, "ram:TaxBasisTotalAmount", _amt(calc["subtotal"]))
    E(ms, "ram:TaxTotalAmount", _amt(calc["tax_total"]), currencyID=cur)
    if calc["round_off"]:
        E(ms, "ram:RoundingAmount", _amt(calc["round_off"]))
    E(ms, "ram:GrandTotalAmount", _amt(calc["grand"]))
    if calc["paid"]:
        E(ms, "ram:TotalPrepaidAmount", _amt(calc["paid"]))
    E(ms, "ram:DuePayableAmount", _amt(calc["payable"]))
    return etree.tostring(root, xml_declaration=True, encoding="UTF-8", pretty_print=True)


def build_ubl(inv: dict) -> bytes:
    calc = compute(inv)
    cur = inv.get("currency", "INR")
    mode = inv.get("tax_mode", "gst_intra")
    E = lambda p, tag, text=None, **attr: _sub(p, NS_UBL, tag, text, **attr)  # noqa: E731
    root = etree.Element(etree.QName(NS_UBL[None], "Invoice"), nsmap=NS_UBL)
    E(root, "cbc:CustomizationID", "urn:cen.eu:en16931:2017")
    E(root, "cbc:ProfileID", "urn:fdc:peppol.eu:2017:poacc:billing:01:1.0")
    E(root, "cbc:ID", inv.get("number") or "1")
    E(root, "cbc:IssueDate", _iso(inv.get("date")))
    if inv.get("due_date"):
        E(root, "cbc:DueDate", _iso(inv["due_date"]))
    E(root, "cbc:InvoiceTypeCode", "380")
    if inv.get("notes"):
        E(root, "cbc:Note", inv["notes"])
    E(root, "cbc:DocumentCurrencyCode", cur)
    E(root, "cbc:BuyerReference", inv.get("buyer_reference") or inv.get("number") or "-")
    for tag, p in (("cac:AccountingSupplierParty", inv.get("seller") or {}),
                   ("cac:AccountingCustomerParty", inv.get("buyer") or {})):
        party = E(E(root, tag), "cac:Party")
        if p.get("email"):
            E(party, "cbc:EndpointID", p["email"], schemeID="EM")
        addr = E(party, "cac:PostalAddress")
        if p.get("address"):
            E(addr, "cbc:StreetName", str(p["address"]).replace("\n", ", "))
        if p.get("city"):
            E(addr, "cbc:CityName", p["city"])
        if p.get("pin"):
            E(addr, "cbc:PostalZone", str(p["pin"]))
        E(E(addr, "cac:Country"), "cbc:IdentificationCode", _country(p))
        if p.get("gstin"):
            pts = E(party, "cac:PartyTaxScheme")
            E(pts, "cbc:CompanyID", p["gstin"])
            E(E(pts, "cac:TaxScheme"), "cbc:ID", "VAT")
        E(E(party, "cac:PartyLegalEntity"), "cbc:RegistrationName", p.get("name") or "-")
        if p.get("phone") or p.get("email"):
            c = E(party, "cac:Contact")
            if p.get("phone"):
                E(c, "cbc:Telephone", p["phone"])
            if p.get("email"):
                E(c, "cbc:ElectronicMail", p["email"])
    bank = inv.get("bank") or {}
    if bank.get("account"):
        pm = E(root, "cac:PaymentMeans")
        E(pm, "cbc:PaymentMeansCode", "30")
        E(E(pm, "cac:PayeeFinancialAccount"), "cbc:ID", str(bank["account"]))
    tt = E(root, "cac:TaxTotal")
    E(tt, "cbc:TaxAmount", _amt(calc["tax_total"]), currencyID=cur)
    for rate, base in sorted(calc["groups"].items()):
        sub = E(tt, "cac:TaxSubtotal")
        E(sub, "cbc:TaxableAmount", _amt(base), currencyID=cur)
        E(sub, "cbc:TaxAmount", _amt(money(base * rate / 100) if mode != "none" else 0), currencyID=cur)
        cat = E(sub, "cac:TaxCategory")
        E(cat, "cbc:ID", _cat(rate, mode))
        if mode != "none":
            E(cat, "cbc:Percent", _qty(rate))
        else:
            E(cat, "cbc:TaxExemptionReason", "Not subject to tax")
        E(E(cat, "cac:TaxScheme"), "cbc:ID", "VAT")
    lm = E(root, "cac:LegalMonetaryTotal")
    E(lm, "cbc:LineExtensionAmount", _amt(calc["subtotal"]), currencyID=cur)
    E(lm, "cbc:TaxExclusiveAmount", _amt(calc["subtotal"]), currencyID=cur)
    E(lm, "cbc:TaxInclusiveAmount", _amt(calc["grand"]), currencyID=cur)
    if calc["paid"]:
        E(lm, "cbc:PrepaidAmount", _amt(calc["paid"]), currencyID=cur)
    if calc["round_off"]:
        E(lm, "cbc:PayableRoundingAmount", _amt(calc["round_off"]), currencyID=cur)
    E(lm, "cbc:PayableAmount", _amt(calc["payable"]), currencyID=cur)
    for n, l in enumerate(calc["lines"], 1):
        il = E(root, "cac:InvoiceLine")
        E(il, "cbc:ID", str(n))
        E(il, "cbc:InvoicedQuantity", _qty(l["qty"]), unitCode=_unit(l.get("unit")))
        E(il, "cbc:LineExtensionAmount", _amt(l["net"]), currencyID=cur)
        item = E(il, "cac:Item")
        E(item, "cbc:Name", l.get("name"))
        if l.get("hsn"):
            E(E(item, "cac:CommodityClassification"), "cbc:ItemClassificationCode", str(l["hsn"]), listID="HS")
        cat = E(item, "cac:ClassifiedTaxCategory")
        E(cat, "cbc:ID", _cat(l["tax"], mode))
        if mode != "none":
            E(cat, "cbc:Percent", _qty(l["tax"]))
        E(E(cat, "cac:TaxScheme"), "cbc:ID", "VAT")
        E(E(il, "cac:Price"), "cbc:PriceAmount", _amt(l["net"] / l["qty"] if l["qty"] else l["price"]), currencyID=cur)
    return etree.tostring(root, xml_declaration=True, encoding="UTF-8", pretty_print=True)


def build_gst_json(inv: dict) -> bytes:
    calc = compute(inv)
    s, b = inv.get("seller") or {}, inv.get("buyer") or {}
    intra = inv.get("tax_mode") == "gst_intra"

    def pin(p):
        m = re.search(r"\b\d{6}\b", f"{p.get('pin', '')} {p.get('address', '')}")
        return int(m.group(0)) if m else 0

    def st(p):
        return str(p.get("gstin", ""))[:2] or "96"

    items = []
    cg = sg = ig = D(0)
    for n, l in enumerate(calc["lines"], 1):
        tax = money(l["net"] * l["tax"] / 100)
        c = s_ = i = D(0)
        if intra:
            c = money(tax / 2)
            s_ = tax - c
        else:
            i = tax
        cg, sg, ig = cg + c, sg + s_, ig + i
        items.append({"SlNo": str(n), "PrdDesc": str(l.get("name"))[:300],
                      "IsServc": "Y" if str(l.get("hsn", "")).startswith("99") else "N",
                      "HsnCd": str(l.get("hsn") or ""), "Qty": float(l["qty"]),
                      "Unit": {"C62": "NOS", "H87": "PCS", "KGM": "KGS", "MTR": "MTR", "LTR": "LTR",
                               "HUR": "OTH", "DAY": "OTH", "XBX": "BOX", "SET": "SET"}.get(_unit(l.get("unit")), "OTH"),
                      "UnitPrice": float(l["price"]), "TotAmt": float(money(l["qty"] * l["price"])),
                      "Discount": float(money(l["qty"] * l["price"]) - l["net"]),
                      "AssAmt": float(l["net"]), "GstRt": float(l["tax"]), "IgstAmt": float(i),
                      "CgstAmt": float(c), "SgstAmt": float(s_), "TotItemVal": float(l["net"] + tax)})
    data = {
        "Version": "1.1",
        "TranDtls": {"TaxSch": "GST", "SupTyp": "B2B", "RegRev": "N", "IgstOnIntra": "N"},
        "DocDtls": {"Typ": "INV", "No": str(inv.get("number", ""))[:16],
                    "Dt": (_date(inv.get("date")) or dt.date.today()).strftime("%d/%m/%Y")},
        "SellerDtls": {"Gstin": s.get("gstin", ""), "LglNm": s.get("name", ""),
                       "Addr1": str(s.get("address", "")).replace("\n", ", ")[:100] or "-",
                       "Loc": s.get("city", "") or "-", "Pin": pin(s), "Stcd": st(s),
                       **({"Ph": re.sub(r"\D", "", s["phone"])[-12:]} if s.get("phone") else {}),
                       **({"Em": s["email"]} if s.get("email") else {})},
        "BuyerDtls": {"Gstin": b.get("gstin", "") or "URP", "LglNm": b.get("name", ""),
                      "Pos": st(b) if b.get("gstin") else st(s),
                      "Addr1": str(b.get("address", "")).replace("\n", ", ")[:100] or "-",
                      "Loc": b.get("city", "") or "-", "Pin": pin(b), "Stcd": st(b) if b.get("gstin") else st(s)},
        "ItemList": items,
        "ValDtls": {"AssVal": float(calc["subtotal"]), "CgstVal": float(cg), "SgstVal": float(sg),
                    "IgstVal": float(ig), "RndOffAmt": float(calc["round_off"]),
                    "TotInvVal": float(calc["grand"] + calc["round_off"])},
    }
    return json.dumps(data, indent=2, ensure_ascii=False).encode()


def _sub(parent, ns, tag, text=None, **attr):
    prefix, local = tag.split(":") if ":" in tag else (None, tag)
    el = etree.SubElement(parent, etree.QName(ns[prefix], local))
    for k, v in attr.items():
        el.set(k, str(v))
    if text is not None:
        el.text = str(text)
    return el


def _amt(v) -> str:
    return f"{money(v):.2f}"


def _qty(v) -> str:
    v = D(str(v))
    return f"{v.normalize():f}" if v == v.to_integral() else f"{v:.4f}".rstrip("0")


def _ymd(s) -> str:
    return (_date(s) or dt.date.today()).strftime("%Y%m%d")


def _iso(s) -> str:
    return (_date(s) or dt.date.today()).isoformat()


# --------------------------------------------------------------------------
# Parsing e-invoices back into our model
# --------------------------------------------------------------------------
def _x(el, path):
    r = el.xpath(path)
    if not r:
        return ""
    v = r[0]
    return (v if isinstance(v, str) else (v.text or "")).strip()


def parse_einvoice(xml: bytes) -> tuple[dict, str]:
    try:
        root = etree.fromstring(xml, parser=etree.XMLParser(resolve_entities=False, no_network=True))
    except etree.XMLSyntaxError as e:
        raise ToolError(f"This isn't valid XML: {e}")
    name = etree.QName(root).localname
    L = lambda n: f"*[local-name()='{n}']"  # noqa: E731
    if name == "CrossIndustryInvoice":
        tx = root.xpath(f"{L('SupplyChainTradeTransaction')}")[0]
        ag = tx.xpath(L("ApplicableHeaderTradeAgreement"))[0]
        st = tx.xpath(L("ApplicableHeaderTradeSettlement"))[0]

        def party(p):
            if p is None:
                return {}
            return {"name": _x(p, L("Name")), "address": _x(p, f"{L('PostalTradeAddress')}/{L('LineOne')}"),
                    "city": _x(p, f"{L('PostalTradeAddress')}/{L('CityName')}"),
                    "pin": _x(p, f"{L('PostalTradeAddress')}/{L('PostcodeCode')}"),
                    "country": _x(p, f"{L('PostalTradeAddress')}/{L('CountryID')}"),
                    "gstin": _x(p, f"{L('SpecifiedTaxRegistration')}/{L('ID')}"),
                    "email": _x(p, f".//{L('URIID')}"), "phone": _x(p, f".//{L('CompleteNumber')}")}
        items = []
        for li in tx.xpath(L("IncludedSupplyChainTradeLineItem")):
            items.append({
                "name": _x(li, f"{L('SpecifiedTradeProduct')}/{L('Name')}"),
                "hsn": _x(li, f".//{L('ClassCode')}"),
                "qty": _x(li, f".//{L('BilledQuantity')}") or "1",
                "unit": _x(li, f".//{L('BilledQuantity')}/@unitCode"),
                "price": _x(li, f".//{L('NetPriceProductTradePrice')}/{L('ChargeAmount')}") or "0",
                "tax": _x(li, f".//{L('ApplicableTradeTax')}/{L('RateApplicablePercent')}") or "0",
                "net_declared": _x(li, f".//{L('LineTotalAmount')}"),
                "category": _x(li, f".//{L('ApplicableTradeTax')}/{L('CategoryCode')}")})
        ms = st.xpath(L("SpecifiedTradeSettlementHeaderMonetarySummation"))
        ms = ms[0] if ms else st
        taxes = [{"base": _x(t, L("BasisAmount")), "amount": _x(t, L("CalculatedAmount")),
                  "rate": _x(t, L("RateApplicablePercent")), "category": _x(t, L("CategoryCode"))}
                 for t in st.xpath(L("ApplicableTradeTax"))]
        inv = {"number": _x(root, f"{L('ExchangedDocument')}/{L('ID')}"),
               "type_code": _x(root, f"{L('ExchangedDocument')}/{L('TypeCode')}"),
               "date": _x(root, f"{L('ExchangedDocument')}/{L('IssueDateTime')}/*"),
               "due_date": _x(st, f".//{L('DueDateDateTime')}/*"),
               "currency": _x(st, L("InvoiceCurrencyCode")),
               "spec": _x(root, f".//{L('GuidelineSpecifiedDocumentContextParameter')}/{L('ID')}"),
               "notes": _x(root, f"{L('ExchangedDocument')}/{L('IncludedNote')}/{L('Content')}"),
               "seller": party((ag.xpath(L("SellerTradeParty")) or [None])[0]),
               "buyer": party((ag.xpath(L("BuyerTradeParty")) or [None])[0]),
               "items": items, "declared_taxes": taxes,
               "declared": {k: _x(ms, L(v)) for k, v in (("lines", "LineTotalAmount"), ("basis", "TaxBasisTotalAmount"),
                                                          ("tax", "TaxTotalAmount"), ("grand", "GrandTotalAmount"),
                                                          ("prepaid", "TotalPrepaidAmount"), ("rounding", "RoundingAmount"),
                                                          ("due", "DuePayableAmount"))}}
        syntax = "CII (Factur-X / ZUGFeRD / XRechnung)"
    elif name == "Invoice":
        def party(p):
            if p is None:
                return {}
            return {"name": _x(p, f".//{L('RegistrationName')}") or _x(p, f".//{L('PartyName')}/{L('Name')}"),
                    "address": _x(p, f"{L('PostalAddress')}/{L('StreetName')}"),
                    "city": _x(p, f"{L('PostalAddress')}/{L('CityName')}"),
                    "pin": _x(p, f"{L('PostalAddress')}/{L('PostalZone')}"),
                    "country": _x(p, f"{L('PostalAddress')}/{L('Country')}/{L('IdentificationCode')}"),
                    "gstin": _x(p, f"{L('PartyTaxScheme')}/{L('CompanyID')}"),
                    "email": _x(p, f"{L('Contact')}/{L('ElectronicMail')}"),
                    "phone": _x(p, f"{L('Contact')}/{L('Telephone')}")}
        items = []
        for il in root.xpath(L("InvoiceLine")):
            items.append({"name": _x(il, f"{L('Item')}/{L('Name')}"),
                          "hsn": _x(il, f".//{L('ItemClassificationCode')}"),
                          "qty": _x(il, L("InvoicedQuantity")) or "1",
                          "unit": _x(il, f"{L('InvoicedQuantity')}/@unitCode"),
                          "price": _x(il, f"{L('Price')}/{L('PriceAmount')}") or "0",
                          "tax": _x(il, f".//{L('ClassifiedTaxCategory')}/{L('Percent')}") or "0",
                          "net_declared": _x(il, L("LineExtensionAmount")),
                          "category": _x(il, f".//{L('ClassifiedTaxCategory')}/{L('ID')}")})
        lm = (root.xpath(L("LegalMonetaryTotal")) or [root])[0]
        taxes = [{"base": _x(t, L("TaxableAmount")), "amount": _x(t, L("TaxAmount")),
                  "rate": _x(t, f"{L('TaxCategory')}/{L('Percent')}"), "category": _x(t, f"{L('TaxCategory')}/{L('ID')}")}
                 for t in root.xpath(f"{L('TaxTotal')}/{L('TaxSubtotal')}")]
        inv = {"number": _x(root, L("ID")), "type_code": _x(root, L("InvoiceTypeCode")),
               "date": _x(root, L("IssueDate")), "due_date": _x(root, L("DueDate")),
               "currency": _x(root, L("DocumentCurrencyCode")), "spec": _x(root, L("CustomizationID")),
               "notes": _x(root, L("Note")),
               "seller": party((root.xpath(f"{L('AccountingSupplierParty')}/{L('Party')}") or [None])[0]),
               "buyer": party((root.xpath(f"{L('AccountingCustomerParty')}/{L('Party')}") or [None])[0]),
               "items": items, "declared_taxes": taxes,
               "declared": {"lines": _x(lm, L("LineExtensionAmount")), "basis": _x(lm, L("TaxExclusiveAmount")),
                            "tax": _x(root, f"{L('TaxTotal')}/{L('TaxAmount')}"),
                            "grand": _x(lm, L("TaxInclusiveAmount")), "prepaid": _x(lm, L("PrepaidAmount")),
                            "rounding": _x(lm, L("PayableRoundingAmount")), "due": _x(lm, L("PayableAmount"))}}
        syntax = "UBL (XRechnung / Peppol)"
    else:
        raise ToolError("This XML isn't an e-invoice I know (expected UBL Invoice or CII CrossIndustryInvoice).")
    # Infer tax mode for rendering
    inv["tax_mode"] = "vat" if any(i.get("tax") not in ("", "0", "0.00") for i in inv["items"]) else "none"
    if str(inv["seller"].get("gstin", ""))[:2].isdigit() and inv.get("currency") == "INR":
        same_state = str(inv["seller"]["gstin"])[:2] == str(inv["buyer"].get("gstin", "") or inv["seller"]["gstin"])[:2]
        inv["tax_mode"] = "gst_intra" if same_state else "gst_inter"
    return inv, syntax


def xml_from_input(path: Path) -> bytes:
    if path.suffix.lower() == ".pdf":
        try:
            pdf = pikepdf.open(path)
        except Exception:
            raise ToolError("Couldn't open this PDF.")
        for name, fs in pdf.attachments.items():
            if name.lower().endswith(".xml"):
                return fs.get_file().read_bytes()
        raise ToolError("This PDF has no e-invoice XML inside. It's a normal PDF invoice. "
                        "Use 'PDF invoice to e-invoice' to create one.")
    return path.read_bytes()


# --------------------------------------------------------------------------
# Factur-X PDF
# --------------------------------------------------------------------------
FX_XMP = """<?xpacket begin="﻿" id="W5M0MpCehiHzreSzNTczkc9d"?>
<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">
<rdf:Description rdf:about="" xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title><rdf:Alt><rdf:li xml:lang="x-default">{title}</rdf:li></rdf:Alt></dc:title></rdf:Description>
{pdfa}
<rdf:Description rdf:about="" xmlns:fx="urn:factur-x:pdfa:CrossIndustryDocument:invoice:1p0#">
<fx:DocumentType>INVOICE</fx:DocumentType><fx:DocumentFileName>factur-x.xml</fx:DocumentFileName>
<fx:Version>1.0</fx:Version><fx:ConformanceLevel>EN 16931</fx:ConformanceLevel></rdf:Description>
<rdf:Description rdf:about="" xmlns:pdfaExtension="http://www.aiim.org/pdfa/ns/extension/" xmlns:pdfaSchema="http://www.aiim.org/pdfa/ns/schema#" xmlns:pdfaProperty="http://www.aiim.org/pdfa/ns/property#">
<pdfaExtension:schemas><rdf:Bag><rdf:li rdf:parseType="Resource">
<pdfaSchema:schema>Factur-X PDFA Extension Schema</pdfaSchema:schema>
<pdfaSchema:namespaceURI>urn:factur-x:pdfa:CrossIndustryDocument:invoice:1p0#</pdfaSchema:namespaceURI>
<pdfaSchema:prefix>fx</pdfaSchema:prefix><pdfaSchema:property><rdf:Seq>
<rdf:li rdf:parseType="Resource"><pdfaProperty:name>DocumentFileName</pdfaProperty:name><pdfaProperty:valueType>Text</pdfaProperty:valueType><pdfaProperty:category>external</pdfaProperty:category><pdfaProperty:description>name of the embedded XML invoice file</pdfaProperty:description></rdf:li>
<rdf:li rdf:parseType="Resource"><pdfaProperty:name>DocumentType</pdfaProperty:name><pdfaProperty:valueType>Text</pdfaProperty:valueType><pdfaProperty:category>external</pdfaProperty:category><pdfaProperty:description>INVOICE</pdfaProperty:description></rdf:li>
<rdf:li rdf:parseType="Resource"><pdfaProperty:name>Version</pdfaProperty:name><pdfaProperty:valueType>Text</pdfaProperty:valueType><pdfaProperty:category>external</pdfaProperty:category><pdfaProperty:description>The actual version of the Factur-X XML schema</pdfaProperty:description></rdf:li>
<rdf:li rdf:parseType="Resource"><pdfaProperty:name>ConformanceLevel</pdfaProperty:name><pdfaProperty:valueType>Text</pdfaProperty:valueType><pdfaProperty:category>external</pdfaProperty:category><pdfaProperty:description>The conformance level of the embedded Factur-X data</pdfaProperty:description></rdf:li>
</rdf:Seq></pdfaSchema:property></rdf:li></rdf:Bag></pdfaExtension:schemas></rdf:Description>
</rdf:RDF></x:xmpmeta><?xpacket end="w"?>"""


def embed_facturx(src: Path, xml: bytes, out: Path, title: str) -> tuple[Path, bool]:
    """Attach factur-x.xml to a PDF. Converts to PDF/A-3 first when Ghostscript is available."""
    from .optimize import to_pdfa

    pdfa = False
    base = src
    if core.GS:
        try:
            base = to_pdfa(src, out.with_name("pdfa3.pdf"), 3)
            pdfa = True
        except ToolError:
            base = src
    pdf = pikepdf.open(base)
    fs = pikepdf.AttachedFileSpec(pdf, xml, description="Factur-X / ZUGFeRD invoice", filename="factur-x.xml",
                                  mime_type="text/xml", relationship=pikepdf.Name.Alternative,
                                  mod_date=dt.datetime.now().strftime("D:%Y%m%d%H%M%S"))
    pdf.attachments["factur-x.xml"] = fs
    pdf.Root.AF = pikepdf.Array([fs.obj])
    pdfa_block = ('<rdf:Description rdf:about="" xmlns:pdfaid="http://www.aiim.org/pdfa/ns/id/">'
                  '<pdfaid:part>3</pdfaid:part><pdfaid:conformance>B</pdfaid:conformance></rdf:Description>') if pdfa else ""
    xmp = FX_XMP.format(title=htmlmod.escape(title), pdfa=pdfa_block).encode("utf-8")
    meta = pdf.make_stream(xmp)
    meta.Type = pikepdf.Name.Metadata
    meta.Subtype = pikepdf.Name.XML
    pdf.Root.Metadata = meta
    pdf.save(out)
    return out, pdfa


# --------------------------------------------------------------------------
# Tools
# --------------------------------------------------------------------------
def _inv(ctx: Ctx) -> dict:
    inv = ctx.opts.get("invoice")
    if not isinstance(inv, dict):
        raise ToolError("Fill in the invoice first.")
    if not compute(inv)["lines"]:
        raise ToolError("Add at least one item with a name.")
    if not (inv.get("seller") or {}).get("name"):
        raise ToolError("Enter your business name.")
    return inv


def render_invoice_pdf(inv: dict, out: Path) -> Path:
    return html_to_pdf(out, html=invoice_html(inv), margin="0")


@tool("create_invoice", "Create invoice", "invoices", "file-invoice",
      "Make a professional GST invoice with automatic CGST/SGST/IGST, amount in words and a UPI QR code.",
      accept=set(), min_files=0, ui="invoice", preset={"mode": "pdf"}, also=("india",),
      keywords="gst bill billing tax invoice upi")
def create_invoice(ctx: Ctx):
    inv = _inv(ctx)
    out = render_invoice_pdf(inv, ctx.out("invoice.pdf"))
    return Result(out, core.safe_name(f"Invoice {inv.get('number', '')}", "pdf"))


@tool("invoice_template", "Invoice template", "invoices", "file-invoice", "", hidden=True, accept=set(), min_files=0)
def invoice_template(ctx: Ctx):
    inv = ctx.opts.get("invoice") or sample_invoice()
    return Result(report={"html": invoice_html(inv, editable=True), "invoice": inv})


@tool("invoice_visual", "Create invoice visually", "invoices", "file-pencil",
      "Click on a ready-made invoice and type directly on it.", accept=set(), min_files=0, ui="invoice_visual",
      keywords="bill template design")
def invoice_visual(ctx: Ctx):
    from .create import _sanitize

    html = str(ctx.get("html", ""))
    if "<" not in html:
        raise ToolError("The invoice is empty.")
    html = _sanitize(html)
    out = ctx.out("invoice.pdf")
    html_to_pdf(out, html=html, margin="0")
    return Result(out, "invoice.pdf")


EFORMATS = [["facturx", "Factur-X / ZUGFeRD PDF (PDF with XML inside)"], ["ubl", "XRechnung UBL XML"],
            ["cii", "XRechnung CII XML"], ["gst", "India GST e-invoice JSON (for the IRP portal)"],
            ["all", "All formats (ZIP)"]]


def _einvoice_outputs(inv: dict, ctx: Ctx, fmt: str, base_pdf: Path | None = None) -> Result:
    num = core.safe_name(f"invoice-{inv.get('number', '1')}", None)
    outs = []
    pdfa = None
    if fmt in ("facturx", "all"):
        pdf = base_pdf or render_invoice_pdf(inv, ctx.out("visual.pdf"))
        p, pdfa = embed_facturx(pdf, build_cii(inv), ctx.out(f"{num}.pdf"), f"Invoice {inv.get('number', '')}")
        outs.append(p)
    if fmt in ("ubl", "all"):
        p = ctx.out(f"{num}-xrechnung-ubl.xml")
        p.write_bytes(build_ubl(inv))
        outs.append(p)
    if fmt in ("cii", "all"):
        p = ctx.out(f"{num}-xrechnung-cii.xml")
        p.write_bytes(build_cii(inv))
        outs.append(p)
    if fmt in ("gst", "all"):
        p = ctx.out(f"{num}-gst-einvoice.json")
        p.write_bytes(build_gst_json(inv))
        outs.append(p)
    msg = None
    if pdfa is False:
        msg = ("The XML is embedded. For a fully PDF/A-3 compliant ZUGFeRD file, run Kaagaz with Ghostscript "
               "installed (the Docker image has it).")
    if fmt in ("gst", "all"):
        msg = (msg + " " if msg else "") + "Upload the GST JSON on the e-invoice portal (IRP) to get your IRN and signed QR code."
    rep = {"type": "message", "message": msg} if msg else None
    if len(outs) == 1:
        return Result(outs[0], outs[0].name, report=rep)
    return Result(zip_files(outs, ctx.out("einvoice.zip")), f"{num}-einvoice.zip", report=rep)


@tool("create_einvoice", "Create electronic invoice", "invoices", "file-code",
      "Create e-invoices: Factur-X/ZUGFeRD, XRechnung (UBL/CII) and India GST e-invoice JSON.",
      accept=set(), min_files=0, ui="invoice", preset={"mode": "einvoice"},
      options=[opt("format", "E-invoice format", "select", "facturx", choices=EFORMATS)],
      keywords="xrechnung zugferd factur-x irp irn gst json")
def create_einvoice(ctx: Ctx):
    inv = _inv(ctx)
    return _einvoice_outputs(inv, ctx, ctx.get("format", "facturx"))


def extract_invoice_fields(path: Path) -> dict:
    text = "\n".join(text_pages(path))
    inv = sample_invoice()
    inv["seller"] = {"name": ""}
    inv["buyer"] = {"name": ""}
    inv["items"] = []
    inv["notes"] = ""
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    if lines:
        inv["seller"]["name"] = lines[0][:80]
    m = re.search(r"(?:invoice|bill)\s*(?:no\.?|number|#)\s*[:\-]?\s*([A-Z0-9][\w/\-]{0,30})", text, re.I)
    if m:
        inv["number"] = m.group(1)
    m = re.search(r"\b(\d{1,2}[/\-.]\d{1,2}[/\-.]\d{2,4}|\d{4}-\d{2}-\d{2}|\d{1,2} [A-Za-z]{3,9} \d{4})\b", text)
    if m and _date(m.group(1)):
        inv["date"] = _date(m.group(1)).isoformat()
    gst = GSTIN_RE.findall(text)
    if gst:
        inv["seller"]["gstin"] = gst[0]
        if len(gst) > 1:
            inv["buyer"]["gstin"] = gst[1]
            inv["tax_mode"] = "gst_intra" if gst[0][:2] == gst[1][:2] else "gst_inter"
    if "€" in text or "EUR" in text:
        inv["currency"] = "EUR"
    elif "$" in text and "₹" not in text:
        inv["currency"] = "USD"
    amounts = [float(a.replace(",", "")) for a in re.findall(r"(?<![\d.])(\d{1,3}(?:,\d{2,3})*(?:\.\d{2})|\d+\.\d{2})(?![\d])", text)]
    total = max(amounts) if amounts else 0
    tax_m = re.search(r"(\d{1,2}(?:\.\d+)?)\s*%", text)
    rate = float(tax_m.group(1)) * (2 if re.search(r"CGST", text) and tax_m and float(tax_m.group(1)) <= 14 else 1) if tax_m else 18
    if rate not in (0, 0.25, 3, 5, 12, 18, 28):
        rate = 18
    net = round(total / (1 + rate / 100), 2) if total else 0
    inv["items"] = [{"name": "As per attached invoice", "hsn": "", "qty": 1, "unit": "Nos", "price": net, "tax": rate}]
    inv["round_off"] = False
    return inv


@tool("invoice_extract", "Read invoice", "invoices", "file-invoice", "", hidden=True)
def invoice_extract(ctx: Ctx):
    return Result(report={"invoice": extract_invoice_fields(ctx.first.path)})


@tool("pdf_to_einvoice", "PDF invoice to e-invoice", "invoices", "file-import",
      "Turn your existing PDF invoice into a Factur-X/ZUGFeRD e-invoice, or export its data as XRechnung or GST JSON.",
      ui="invoice", preset={"mode": "pdf2e"}, options=[opt("format", "E-invoice format", "select", "facturx", choices=EFORMATS)],
      note="I'll read what I can from the PDF. Check the details before you create the e-invoice.")
def pdf_to_einvoice(ctx: Ctx):
    inv = _inv(ctx)
    return _einvoice_outputs(inv, ctx, ctx.get("format", "facturx"), base_pdf=ctx.first.path)


@tool("xml_to_pdf", "XML e-invoice to PDF", "invoices", "file-description",
      "Turn an XRechnung, ZUGFeRD or Factur-X e-invoice into a readable PDF.", accept="xml")
def xml_to_pdf(ctx: Ctx):
    inv, _ = parse_einvoice(xml_from_input(ctx.first.path))
    for it in inv["items"]:
        it["qty"] = it.get("qty") or 1
    out = render_invoice_pdf(inv, ctx.out("invoice.pdf"))
    return Result(out, f"{ctx.first.stem}.pdf")


def validate(xml: bytes) -> dict:
    checks = []

    def add(ok, label, detail=""):
        checks.append({"ok": bool(ok), "label": label, "detail": detail})

    inv, syntax = parse_einvoice(xml)
    add(True, "Well-formed XML", syntax)
    add(inv.get("spec"), "Specification identifier (BT-24)", inv.get("spec") or "missing")
    add(inv.get("number"), "Invoice number (BT-1)", inv.get("number") or "missing")
    add(_date(inv.get("date")), "Issue date (BT-2)", inv.get("date") or "missing")
    add(inv.get("type_code") in ("380", "381", "384", "389", "751", "326"), "Invoice type code (BT-3)", inv.get("type_code") or "missing")
    add(re.fullmatch(r"[A-Z]{3}", inv.get("currency") or ""), "Currency code (BT-5)", inv.get("currency") or "missing")
    add(inv["seller"].get("name"), "Seller name (BT-27)", inv["seller"].get("name") or "missing")
    add(inv["seller"].get("country"), "Seller country (BT-40)", inv["seller"].get("country") or "missing")
    add(inv["buyer"].get("name"), "Buyer name (BT-44)", inv["buyer"].get("name") or "missing")
    add(inv["buyer"].get("country"), "Buyer country (BT-55)", inv["buyer"].get("country") or "missing")
    add(inv["items"], "At least one invoice line (BG-25)", f"{len(inv['items'])} line(s)")
    line_sum = D(0)
    bad_lines = []
    for n, it in enumerate(inv["items"], 1):
        try:
            net = money(it["net_declared"])
            line_sum += net
            exp = money(D(it["qty"]) * D(it["price"]))
            if abs(exp - net) > D("0.02"):
                bad_lines.append(f"line {n}: {it['qty']} × {it['price']} = {exp}, but {net} declared")
            if not it.get("name"):
                bad_lines.append(f"line {n}: item name missing")
        except Exception:
            bad_lines.append(f"line {n}: amounts missing or not numbers")
    add(not bad_lines, "Line amounts add up", "; ".join(bad_lines)[:300])
    d = inv["declared"]
    try:
        add(abs(money(d["lines"]) - line_sum) <= D("0.01"), "Sum of lines = line total (BR-CO-10)",
            f"{line_sum} vs {d['lines']}")
        tax_sum = sum((money(t["amount"]) for t in inv["declared_taxes"]), D(0))
        add(abs(money(d["tax"]) - tax_sum) <= D("0.01"), "Tax total = sum of tax breakdown (BR-CO-14)",
            f"{tax_sum} vs {d['tax']}")
        for t in inv["declared_taxes"]:
            if t.get("rate"):
                exp = money(money(t["base"]) * D(t["rate"]) / 100)
                add(abs(exp - money(t["amount"])) <= D("0.01"), f"Tax at {t['rate']}% is calculated correctly",
                    f"{t['base']} × {t['rate']}% = {exp}, declared {t['amount']}")
        add(abs(money(d["basis"]) + money(d["tax"]) - money(d["grand"])) <= D("0.01"),
            "Grand total = net + tax (BR-CO-15)", f"{d['basis']} + {d['tax']} vs {d['grand']}")
        due = money(d["grand"]) - money(d.get("prepaid")) + money(d.get("rounding"))
        add(abs(due - money(d["due"])) <= D("0.01"), "Amount due is correct (BR-CO-16)", f"expected {due}, declared {d['due']}")
    except Exception:
        add(False, "Document totals present (BG-22)", "totals are missing or not numbers")
    if any(t.get("category") == "S" for t in inv["declared_taxes"]):
        add(inv["seller"].get("gstin"), "Seller VAT/GST number present for taxed invoice (BR-S-2)",
            inv["seller"].get("gstin") or "missing")
    ok = all(c["ok"] for c in checks)
    return {"type": "checks", "ok": ok, "checks": checks,
            "summary": ("This e-invoice passed all checks." if ok else "This e-invoice has problems.") +
                       " These are the core EN 16931 rules; official validators also check country-specific rules."}


@tool("validate_einvoice", "Validate e-invoice", "invoices", "file-check",
      "Check an XRechnung, ZUGFeRD or Factur-X e-invoice for missing data and calculation errors.",
      accept="xml", ui="report")
def validate_einvoice(ctx: Ctx):
    return Result(report=validate(xml_from_input(ctx.first.path)))
