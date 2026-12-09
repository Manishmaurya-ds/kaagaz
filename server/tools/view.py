"""View and check: viewer, compare, search, PDF/A check, signature verification, viewer preferences."""
from __future__ import annotations

import difflib
import hashlib
import re
from pathlib import Path

import pikepdf
from PIL import Image, ImageChops, ImageOps

from ..core import ToolError, render_pages
from ..pdfops import reader, text_pages, to_pdf
from ..registry import Ctx, Result, opt, tool
from .optimize import _save_pike, open_pike


@tool("view", "View as PDF", "view", "eye", "Open any document as a PDF right in your browser.",
      accept="any", ui="view", also=("convert_to",))
def view(ctx: Ctx):
    p = to_pdf(ctx.first.path, ctx.work, ctx.first.name)
    return Result(p, f"{ctx.first.stem}.pdf")


# --------------------------------------------------------------------------
@tool("compare", "Compare PDFs", "view", "git-compare",
      "See what changed between two versions of a document: text differences and a visual overlay.",
      accept="any", multiple=True, min_files=2, ui="report",
      note="Add the old version first, then the new one.")
def compare(ctx: Ctx):
    if len(ctx.files) != 2:
        raise ToolError("Add exactly two files: the old version first, then the new one.")
    a = to_pdf(ctx.files[0].path, ctx.work, "a-" + ctx.files[0].name)
    b = to_pdf(ctx.files[1].path, ctx.work, "b-" + ctx.files[1].name)
    ta, tb = text_pages(a), text_pages(b)
    pages = []
    changed = 0
    for i in range(max(len(ta), len(tb))):
        wa = (ta[i] if i < len(ta) else "").split()
        wb = (tb[i] if i < len(tb) else "").split()
        sm = difflib.SequenceMatcher(None, wa, wb, autojunk=False)
        ops = []
        for tag, i1, i2, j1, j2 in sm.get_opcodes():
            if tag == "equal":
                seg = wa[i1:i2]
                if len(seg) > 24:
                    seg_txt = " ".join(seg[:10]) + " … " + " ".join(seg[-10:])
                else:
                    seg_txt = " ".join(seg)
                ops.append(["=", seg_txt])
            else:
                if i2 > i1:
                    ops.append(["-", " ".join(wa[i1:i2])])
                if j2 > j1:
                    ops.append(["+", " ".join(wb[j1:j2])])
        diff = any(o[0] != "=" for o in ops)
        changed += diff
        pages.append({"page": i + 1, "changed": diff, "ops": ops if diff else []})
    # Visual diff PDF: new version with changed pixels marked in red
    ra = dict(render_pages(a, dpi=72))
    marked = []
    for i, img_b in render_pages(b, dpi=72):
        img_a = ra.get(i)
        base = img_b.convert("RGB")
        if img_a is None:
            marked.append(base)
            continue
        if img_a.size != base.size:
            img_a = img_a.resize(base.size)
        diff = ImageChops.difference(ImageOps.grayscale(img_a), ImageOps.grayscale(base)).point(lambda v: 255 if v > 40 else 0)
        faded = Image.blend(base, Image.new("RGB", base.size, "white"), 0.55)
        red = Image.new("RGB", base.size, (230, 30, 30))
        faded.paste(red, mask=diff)
        marked.append(faded)
    out = ctx.out("diff.pdf")
    marked[0].save(out, "PDF", save_all=True, append_images=marked[1:], resolution=72)
    return Result(out, "differences.pdf", report={
        "type": "compare", "pages": pages, "changed_pages": changed,
        "page_counts": [len(ta), len(tb)], "names": [ctx.files[0].name, ctx.files[1].name]})


@tool("search", "Search in PDFs", "view", "file-search", "Find words in one or many PDFs at once.",
      multiple=True, ui="report", options=[opt("query", "Search for", "text", "", required=True),
                                           opt("whole", "Whole words only", "checkbox", False)])
def search(ctx: Ctx):
    q = str(ctx.get("query", "")).strip()
    if not q:
        raise ToolError("Type what you want to find.")
    pat = re.compile((r"\b%s\b" if ctx.flag("whole") else "%s") % re.escape(q), re.I)
    results = []
    total = 0
    for f in ctx.files:
        try:
            pages = text_pages(f.path)
        except ToolError as e:
            results.append({"file": f.name, "error": str(e), "hits": []})
            continue
        hits = []
        for pno, text in enumerate(pages, 1):
            flat = re.sub(r"\s+", " ", text)
            for m in pat.finditer(flat):
                s, e = max(0, m.start() - 60), min(len(flat), m.end() + 60)
                hits.append({"page": pno, "before": flat[s:m.start()], "match": m.group(0), "after": flat[m.end():e]})
        total += len(hits)
        results.append({"file": f.name, "hits": hits[:500], "count": len(hits)})
    return Result(report={"type": "search", "query": q, "total": total, "files": results})


# --------------------------------------------------------------------------
def pdfa_report(path: Path) -> dict:
    checks = []

    def add(ok, label, detail=""):
        checks.append({"ok": ok, "label": label, "detail": detail})

    try:
        pdf = pikepdf.open(path)
    except pikepdf.PasswordError:
        return {"type": "checks", "summary": "Encrypted PDFs can never be PDF/A.", "ok": False,
                "checks": [{"ok": False, "label": "Not encrypted"}]}
    part = conf = None
    try:
        meta = pdf.open_metadata()
        part = meta.get("pdfaid:part")
        conf = meta.get("pdfaid:conformance")
    except Exception:
        pass
    add(bool(part), "Declares PDF/A in its metadata", f"PDF/A-{part}{(conf or '').lower()}" if part else "No PDF/A identification found")
    add(not pdf.is_encrypted, "Not encrypted")
    oi = pdf.Root.get("/OutputIntents")
    add(bool(oi) and any(str(o.get("/S")) == "/GTS_PDFA1" for o in oi), "Has a colour profile (output intent)")
    add("/Metadata" in pdf.Root, "Has XMP metadata")
    js = "/JavaScript" in (pdf.Root.get("/Names") or {}) or "/JS" in str(pdf.Root.get("/OpenAction", ""))
    add(not js, "No JavaScript")
    unembedded = set()
    seen = set()
    for page in pdf.pages:
        res = page.obj.get("/Resources") or {}
        for _, font in (res.get("/Font") or {}).items():
            if font.objgen in seen:
                continue
            seen.add(font.objgen)
            fonts = [font] + list(font.get("/DescendantFonts") or [])
            if str(font.get("/Subtype")) == "/Type3":
                continue
            emb = any("/FontDescriptor" in f and any(k in f.FontDescriptor for k in ("/FontFile", "/FontFile2", "/FontFile3"))
                      for f in fonts)
            if not emb:
                unembedded.add(str(font.get("/BaseFont", "?")).lstrip("/"))
    add(not unembedded, "All fonts are embedded", ", ".join(sorted(unembedded))[:200] if unembedded else "")
    att = bool(pdf.attachments)
    add(not att or str(part) == "3", "Attachments allowed for this version", "Only PDF/A-3 may contain attachments" if att else "")
    ok = all(c["ok"] for c in checks)
    return {"type": "checks", "ok": ok, "checks": checks,
            "summary": ("Looks like valid PDF/A." if ok else "This file is not valid PDF/A. Use the PDF to PDF/A tool.")
            + " This is a quick check. For official certification use veraPDF."}


@tool("check_pdfa", "Check PDF/A", "view", "checklist", "Check whether a PDF meets the PDF/A archive standard.",
      ui="report")
def check_pdfa(ctx: Ctx):
    return Result(report=pdfa_report(ctx.first.path))


# --------------------------------------------------------------------------
# Digital signature verification (CMS / PKCS#7)
# --------------------------------------------------------------------------
def der_parse(data: bytes, pos: int = 0):
    """Parse one DER TLV. Returns (tag, value_start, value_end, next_pos)."""
    tag = data[pos]
    pos += 1
    length = data[pos]
    pos += 1
    if length & 0x80:
        n = length & 0x7F
        if n == 0:  # indefinite length (BER) - find end-of-contents by walking children
            start = pos
            while data[pos:pos + 2] != b"\x00\x00":
                _, _, _, pos = der_parse(data, pos)
            return tag, start, pos, pos + 2
        length = int.from_bytes(data[pos:pos + n], "big")
        pos += n
    return tag, pos, pos + length, pos + length


def der_children(data: bytes, start: int, end: int):
    out = []
    pos = start
    while pos < end:
        t, s, e, pos = der_parse(data, pos)
        out.append((t, s, e))
    return out


def oid_str(b: bytes) -> str:
    first = b[0]
    parts = [first // 40, first % 40]
    val = 0
    for byte in b[1:]:
        val = (val << 7) | (byte & 0x7F)
        if not byte & 0x80:
            parts.append(val)
            val = 0
    return ".".join(map(str, parts))


HASHES = {"2.16.840.1.101.3.4.2.1": "sha256", "2.16.840.1.101.3.4.2.2": "sha384",
          "2.16.840.1.101.3.4.2.3": "sha512", "1.3.14.3.2.26": "sha1"}


def verify_cms(cms: bytes, signed_data: bytes) -> dict:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa

    res = {"integrity": False, "signature_valid": False, "signer": None, "issuer": None,
           "valid_from": None, "valid_to": None, "self_signed": None, "algorithm": None}
    _, s, e, _ = der_parse(cms, 0)  # ContentInfo
    ci = der_children(cms, s, e)
    _, s0, e0 = ci[1]  # [0] explicit
    _, s1, e1, _ = der_parse(cms, s0)  # SignedData SEQUENCE
    sd = der_children(cms, s1, e1)
    signer_infos = None
    for t, cs, ce in sd:
        if t == 0x31:
            signer_infos = (cs, ce)
    # rebuild certificate DER blobs properly
    cert_objs = []
    for t, cs, ce in sd:
        if t == 0xA0:
            pos = cs
            while pos < ce:
                start = pos
                _, _, _, pos = der_parse(cms, pos)
                try:
                    cert_objs.append(x509.load_der_x509_certificate(cms[start:pos]))
                except Exception:
                    pass
    if signer_infos is None:
        raise ValueError("no signer info")
    si_list = der_children(cms, *signer_infos)
    _, ss, se = si_list[0]
    fields = der_children(cms, ss, se)
    digest_oid = oid_str(cms[slice(*der_children(cms, fields[2][1], fields[2][2])[0][1:])])
    hname = HASHES.get(digest_oid, "sha256")
    res["algorithm"] = hname.upper()
    signed_attrs = None
    sig_value = None
    for i, (t, a, b) in enumerate(fields):
        if t == 0xA0 and i == 3:
            signed_attrs = (a, b)
        if t == 0x04:
            sig_value = cms[a:b]
    h = hashlib.new(hname, signed_data).digest()
    if signed_attrs:
        md = None
        for t, a, b in der_children(cms, *signed_attrs):
            attr = der_children(cms, a, b)
            if oid_str(cms[attr[0][1]:attr[0][2]]) == "1.2.840.113549.1.9.4":
                vals = der_children(cms, attr[1][1], attr[1][2])
                md = cms[vals[0][1]:vals[0][2]]
        res["integrity"] = md == h
        # signature is over the DER SET OF signed attributes (tag 0x31 instead of 0xA0)
        to_verify = b"\x31" + cms[_tlv_start(cms, fields[3]) + 1:signed_attrs[1]]
    else:
        res["integrity"] = True  # verified by the signature itself below
        to_verify = signed_data
    algo = getattr(hashes, hname.upper())()
    for cert in cert_objs:
        pub = cert.public_key()
        try:
            if isinstance(pub, rsa.RSAPublicKey):
                pub.verify(sig_value, to_verify, padding.PKCS1v15(), algo)
            elif isinstance(pub, ec.EllipticCurvePublicKey):
                pub.verify(sig_value, to_verify, ec.ECDSA(algo))
            else:
                continue
            res["signature_valid"] = True
            res["signer"] = cert.subject.rfc4514_string()
            res["issuer"] = cert.issuer.rfc4514_string()
            res["valid_from"] = cert.not_valid_before_utc.date().isoformat()
            res["valid_to"] = cert.not_valid_after_utc.date().isoformat()
            res["self_signed"] = cert.subject == cert.issuer
            break
        except Exception:
            continue
    if not res["signer"] and cert_objs:
        res["signer"] = cert_objs[0].subject.rfc4514_string()
    return res


def _tlv_start(data: bytes, child) -> int:
    """Find the start offset of a TLV given its (tag, value_start, value_end)."""
    t, vs, _ = child
    for back in range(2, 7):
        if data[vs - back] == t:
            try:
                tt, s2, _, _ = der_parse(data, vs - back)
                if s2 == vs:
                    return vs - back
            except Exception:
                pass
    raise ValueError("bad TLV")


def find_signatures(path: Path) -> list[dict]:
    raw = path.read_bytes()
    pdf = pikepdf.open(path)
    sigs = []
    acro = pdf.Root.get("/AcroForm")
    fields = list(acro.get("/Fields", [])) if acro else []
    stack = fields[:]
    while stack:
        f = stack.pop()
        if "/Kids" in f:
            stack.extend(f.Kids)
        if str(f.get("/FT", "")) == "/Sig" and "/V" in f:
            v = f.V
            br = [int(x) for x in v.get("/ByteRange", [])]
            contents = bytes(v.get("/Contents", b""))
            sigs.append({"field": str(f.get("/T", "")), "byterange": br, "contents": contents.rstrip(b"\0"),
                         "name": str(v.get("/Name", "")), "reason": str(v.get("/Reason", "")),
                         "location": str(v.get("/Location", "")), "time": str(v.get("/M", "")),
                         "subfilter": str(v.get("/SubFilter", ""))})
    out = []
    for s in sigs:
        br = s["byterange"]
        item = {k: s[k] for k in ("field", "name", "reason", "location", "subfilter")}
        m = re.match(r"D:(\d{4})(\d{2})(\d{2})(\d{2})?(\d{2})?", s["time"])
        item["time"] = f"{m.group(1)}-{m.group(2)}-{m.group(3)} {m.group(4) or '00'}:{m.group(5) or '00'}" if m else ""
        if len(br) != 4:
            item.update(ok=False, problem="Signature has no byte range.")
            out.append(item)
            continue
        data = raw[br[0]:br[0] + br[1]] + raw[br[2]:br[2] + br[3]]
        item["covers_whole_file"] = br[2] + br[3] == len(raw)
        try:
            v = verify_cms(s["contents"], data)
            item.update(v)
            item["ok"] = v["integrity"] and v["signature_valid"]
        except Exception as e:
            item.update(ok=False, problem=f"Couldn't read the signature data ({type(e).__name__}).")
        out.append(item)
    return out


@tool("verify_signatures", "Verify PDF signatures", "view", "rosette-discount-check",
      "Check digital signatures: who signed, when, and whether the document was changed afterwards.",
      ui="report", also=("security",))
def verify_signatures(ctx: Ctx):
    reader(ctx.first.path)
    sigs = find_signatures(ctx.first.path)
    if not sigs:
        return Result(report={"type": "signatures", "signatures": [],
                              "summary": "This PDF has no digital signatures. (A picture of a signature is not a digital signature.)"})
    return Result(report={"type": "signatures", "signatures": sigs,
                          "summary": f"Found {len(sigs)} digital signature(s)."})


@tool("viewer_prefs", "Set PDF viewer preferences", "view", "adjustments",
      "Choose how the PDF opens: page layout, sidebar, zoom and first page.",
      options=[opt("layout", "Page layout", "select", "SinglePage", choices=[
          ["SinglePage", "Single page"], ["OneColumn", "Continuous scrolling"],
          ["TwoPageLeft", "Two pages (book)"], ["TwoColumnLeft", "Two pages, continuous"]]),
               opt("mode", "Sidebar", "select", "UseNone", choices=[
                   ["UseNone", "Closed"], ["UseOutlines", "Show bookmarks"], ["UseThumbs", "Show thumbnails"],
                   ["FullScreen", "Full screen"]]),
               opt("zoom", "Zoom", "select", "default", choices=[["default", "Viewer default"], ["Fit", "Fit page"],
                                                                 ["FitH", "Fit width"], ["100", "100%"]]),
               opt("page", "Open at page", "number", 1, min=1),
               opt("title", "Show document title instead of file name", "checkbox", False),
               opt("hide_toolbar", "Hide toolbar", "checkbox", False),
               opt("hide_menubar", "Hide menu bar", "checkbox", False),
               opt("fit_window", "Resize window to fit page", "checkbox", False),
               opt("center_window", "Centre window on screen", "checkbox", False)])
def viewer_prefs(ctx: Ctx):
    pdf = open_pike(ctx.first.path)
    N = pikepdf.Name
    pdf.Root.PageLayout = N("/" + ctx.get("layout", "SinglePage"))
    pdf.Root.PageMode = N("/" + ctx.get("mode", "UseNone"))
    vp = pikepdf.Dictionary()
    for key, opt_key in (("/DisplayDocTitle", "title"), ("/HideToolbar", "hide_toolbar"),
                         ("/HideMenubar", "hide_menubar"), ("/FitWindow", "fit_window"),
                         ("/CenterWindow", "center_window")):
        if ctx.flag(opt_key):
            vp[key] = True
    pdf.Root.ViewerPreferences = vp
    idx = min(max(int(ctx.num("page", 1)), 1), len(pdf.pages)) - 1
    zoom = ctx.get("zoom", "default")
    if zoom != "default" or idx:
        pg = pdf.pages[idx].obj
        if zoom == "Fit":
            dest = [pg, N.Fit]
        elif zoom == "FitH":
            dest = [pg, N.FitH, None]
        elif zoom == "100":
            dest = [pg, N.XYZ, None, None, 1]
        else:
            dest = [pg, N.XYZ, None, None, None]
        pdf.Root.OpenAction = pikepdf.Array(dest)
    return Result(_save_pike(pdf, ctx.out("prefs.pdf")), f"{ctx.first.stem}.pdf")
