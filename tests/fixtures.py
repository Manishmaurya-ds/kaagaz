"""Generate sample input files of every supported type for the test suite."""
from __future__ import annotations

import datetime as dt
import hashlib
import shutil
import subprocess
import zipfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).parent
FIX = HERE / "_fixtures"


def font(size=28):
    for p in ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",):
        if Path(p).exists():
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()


def make_pdf(path: Path, pages=4):
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas

    c = canvas.Canvas(str(path), pagesize=A4)
    W, H = A4
    photo = make_photo(None)
    for i in range(pages):
        c.setFont("Helvetica-Bold", 22)
        c.drawString(60, H - 80, f"Chapter {i + 1}: Sample heading")
        c.setFont("Helvetica", 11)
        y = H - 120
        for k in range(12):
            c.drawString(60, y, f"This is line {k + 1} of page {i + 1}. The quick brown fox jumps over the lazy dog.")
            y -= 16
        if i == 0:
            c.drawImage(ImageReader(photo), 60, 250, 300, 225)
        if i == 1:
            c.drawString(60, 300, "Aadhaar: 2345 6789 0123   PAN: ABCDE1234F   Email: ravi@example.com")
            # simple table
            for r in range(4):
                for col in range(3):
                    c.rect(60 + col * 120, 200 - r * 22, 120, 22)
                    c.drawString(66 + col * 120, 207 - r * 22, ["Item", "Qty", "Price"][col] if r == 0 else f"{r}{col}")
        c.drawCentredString(W / 2, 30, f"- {i + 1} -")
        c.showPage()
    c.save()


def make_form(path: Path):
    from reportlab.pdfgen import canvas

    c = canvas.Canvas(str(path))
    c.drawString(50, 780, "Name")
    c.acroForm.textfield(name="name", x=120, y=770, width=250, height=20)
    c.drawString(50, 740, "Agree")
    c.acroForm.checkbox(name="agree", x=120, y=735, size=16)
    c.drawString(50, 700, "City")
    c.acroForm.choice(name="city", x=120, y=690, width=150, height=20, options=["Delhi", "Mumbai", "Varanasi"],
                      value="Delhi")
    c.save()


def make_photo(path: Path | None, size=(1600, 1200)):
    img = Image.new("RGB", size)
    d = ImageDraw.Draw(img)
    for y in range(size[1]):
        d.line([(0, y), (size[0], y)], fill=(30 + y * 150 // size[1], 90, 200 - y * 120 // size[1]))
    d.ellipse([500, 300, 1100, 900], fill=(250, 200, 60))
    d.text((80, 80), "Kaagaz test photo", font=font(64), fill="white")
    if path:
        img.save(path, quality=92)
    return img


def make_scan(path: Path, angle=4):
    img = Image.new("RGB", (1240, 1754), "white")
    d = ImageDraw.Draw(img)
    f = font(30)
    y = 120
    for k in range(28):
        d.text((110, y), f"Scanned document line {k + 1}: the quick brown fox jumps over", font=f, fill="black")
        y += 52
    d.text((110, y + 20), "Aadhaar No. 4567 8901 2345", font=font(36), fill="black")
    # paper on a darker table, photographed slightly crooked
    bg = Image.new("RGB", (img.width + 300, img.height + 300), (70, 60, 50))
    bg.paste(img, (150, 150))
    bg = bg.rotate(angle, expand=True, fillcolor=(70, 60, 50))
    bg.save(path, quality=90)


def make_office(dirp: Path):
    import docx
    from openpyxl import Workbook
    from pptx import Presentation

    d = docx.Document()
    d.add_heading("Kaagaz Word test", 0)
    d.add_paragraph("Hello from a Word document. नमस्ते दुनिया")
    t = d.add_table(rows=2, cols=2)
    t.cell(0, 0).text = "A"
    t.cell(1, 1).text = "B"
    d.save(dirp / "doc.docx")
    wb = Workbook()
    ws = wb.active
    ws.append(["Item", "Qty", "Price"])
    ws.append(["Pen", 2, 10.5])
    ws.append(["Book", 1, 250])
    wb.save(dirp / "sheet.xlsx")
    prs = Presentation()
    s = prs.slides.add_slide(prs.slide_layouts[1])
    s.shapes.title.text = "Kaagaz slides"
    s.placeholders[1].text = "Point one"
    prs.save(dirp / "slides.pptx")


def der(tag: int, content: bytes) -> bytes:
    n = len(content)
    if n < 128:
        return bytes([tag, n]) + content
    b = n.to_bytes((n.bit_length() + 7) // 8, "big")
    return bytes([tag, 0x80 | len(b)]) + b + content


def der_oid(s: str) -> bytes:
    parts = [int(x) for x in s.split(".")]
    out = bytes([parts[0] * 40 + parts[1]])
    for p in parts[2:]:
        enc = [p & 0x7F]
        p >>= 7
        while p:
            enc.insert(0, 0x80 | (p & 0x7F))
            p >>= 7
        out += bytes(enc)
    return der(0x06, out)


def der_int(i: int) -> bytes:
    b = i.to_bytes((i.bit_length() + 8) // 8, "big")
    return der(0x02, b)


SEQ = lambda *a: der(0x30, b"".join(a))  # noqa: E731
SET = lambda *a: der(0x31, b"".join(sorted(a)))  # noqa: E731


def make_signed_pdf(src: Path, out: Path):
    """Create a PDF with a real detached PKCS#7 signature (self-signed RSA certificate)."""
    import pikepdf
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding, rsa
    from cryptography.x509.oid import NameOID

    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Ravi Kumar"),
                      x509.NameAttribute(NameOID.COUNTRY_NAME, "IN")])
    now = dt.datetime.now(dt.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(12345).not_valid_before(now - dt.timedelta(days=1))
            .not_valid_after(now + dt.timedelta(days=365)).sign(key, hashes.SHA256()))
    PLACE = 8192
    pdf = pikepdf.open(src)
    sig = pdf.make_indirect(pikepdf.Dictionary(
        Type=pikepdf.Name.Sig, Filter=pikepdf.Name("/Adobe.PPKLite"), SubFilter=pikepdf.Name("/adbe.pkcs7.detached"),
        ByteRange=[0, 1111111111, 1111111111, 1111111111], Contents=pikepdf.String(b"\0" * PLACE),
        M=pikepdf.String("D:20240501120000+05'30'"), Reason=pikepdf.String("I approve"), Name=pikepdf.String("Ravi Kumar")))
    widget = pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.Annot, Subtype=pikepdf.Name.Widget,
                                                  FT=pikepdf.Name.Sig, T=pikepdf.String("Signature1"),
                                                  Rect=[0, 0, 0, 0], F=132, V=sig, P=pdf.pages[0].obj))
    pdf.pages[0].obj.Annots = pikepdf.Array([widget])
    pdf.Root.AcroForm = pikepdf.Dictionary(Fields=[widget], SigFlags=3)
    tmp = out.with_suffix(".tmp.pdf")
    pdf.save(tmp, object_stream_mode=pikepdf.ObjectStreamMode.disable, compress_streams=False)
    raw = bytearray(tmp.read_bytes())
    br_old = b"[ 0 1111111111 1111111111 1111111111 ]"
    i = raw.find(br_old)
    if i < 0:
        br_old = b"[0 1111111111 1111111111 1111111111]"
        i = raw.find(br_old)
    start = raw.find(b"<" + b"00" * 16)
    end = raw.find(b">", start) + 1
    br = [0, start, end, len(raw) - end]
    new = ("[0 %d %d %d]" % tuple(br[1:])).encode().ljust(len(br_old))
    raw[i:i + len(br_old)] = new
    data = bytes(raw[:start] + raw[end:])
    digest = hashlib.sha256(data).digest()
    alg = SEQ(der_oid("2.16.840.1.101.3.4.2.1"), der(0x05, b""))
    attrs = [SEQ(der_oid("1.2.840.113549.1.9.3"), SET(der_oid("1.2.840.113549.1.7.1"))),
             SEQ(der_oid("1.2.840.113549.1.9.4"), SET(der(0x04, digest)))]
    signed_attrs_set = SET(*attrs)
    signature = key.sign(signed_attrs_set, padding.PKCS1v15(), hashes.SHA256())
    cert_der = cert.public_bytes(serialization.Encoding.DER)
    sid = SEQ(cert.issuer.public_bytes(), der_int(cert.serial_number))
    signer = SEQ(der_int(1), sid, alg, b"\xa0" + signed_attrs_set[1:],
                 SEQ(der_oid("1.2.840.113549.1.1.1"), der(0x05, b"")), der(0x04, signature))
    signed_data = SEQ(der_int(1), SET(alg), SEQ(der_oid("1.2.840.113549.1.7.1")), der(0xA0, cert_der), SET(signer))
    cms = SEQ(der_oid("1.2.840.113549.1.7.2"), der(0xA0, signed_data))
    hexs = cms.hex().encode().ljust(PLACE * 2, b"0")
    raw[start + 1:end - 1] = hexs
    out.write_bytes(bytes(raw))
    tmp.unlink()


def build_all() -> dict[str, Path]:
    if FIX.exists():
        shutil.rmtree(FIX)
    FIX.mkdir()
    f = {}
    f["pdf"] = FIX / "sample.pdf"
    make_pdf(f["pdf"])
    f["pdf2"] = FIX / "sample-v2.pdf"
    make_pdf(f["pdf2"], pages=3)
    f["form"] = FIX / "form.pdf"
    make_form(f["form"])
    f["jpg"] = FIX / "photo.jpg"
    make_photo(f["jpg"])
    img = make_photo(None, (800, 600)).convert("RGBA")
    img.putalpha(200)
    f["png"] = FIX / "logo.png"
    img.save(f["png"])
    f["webp"] = FIX / "pic.webp"
    make_photo(None, (900, 700)).save(f["webp"], "WEBP")
    f["tiff"] = FIX / "pic.tiff"
    make_photo(None, (500, 400)).save(f["tiff"])
    f["scan"] = FIX / "scan.jpg"
    make_scan(f["scan"])
    f["svg"] = FIX / "drawing.svg"
    f["svg"].write_text('<svg xmlns="http://www.w3.org/2000/svg" width="200" height="120"><rect width="200" height="120" '
                        'fill="#2563eb"/><circle cx="100" cy="60" r="40" fill="#fbbf24"/><text x="20" y="110" '
                        'fill="white" font-size="16">Kaagaz</text></svg>')
    make_office(FIX)
    f["docx"], f["xlsx"], f["pptx"] = FIX / "doc.docx", FIX / "sheet.xlsx", FIX / "slides.pptx"
    f["txt"] = FIX / "note.txt"
    f["txt"].write_text("Plain text file\nHindi: नमस्ते, आप कैसे हैं?\n")
    f["md"] = FIX / "readme.md"
    f["md"].write_text("# Kaagaz\n\nA **free** PDF toolkit.\n\n| A | B |\n|---|---|\n| 1 | 2 |\n\n- one\n- two\n")
    f["html"] = FIX / "page.html"
    f["html"].write_text("<h1>Saved page</h1><p>Hello <b>world</b></p>")
    f["epub"] = FIX / "book.epub"
    subprocess.run(["pandoc", str(f["md"]), "-o", str(f["epub"]), "--metadata", "title=Book"], check=True)
    f["eml"] = FIX / "mail.eml"
    f["eml"].write_text("From: Ravi <ravi@example.com>\nTo: Sita <sita@example.com>\nSubject: Hello\n"
                        "Date: Mon, 1 Jan 2024 10:00:00 +0530\nMIME-Version: 1.0\nContent-Type: text/html; charset=utf-8\n\n"
                        "<p>Hi Sita,<br>Please see the <b>report</b>.</p>")
    f["udf"] = FIX / "doc.udf"
    with zipfile.ZipFile(f["udf"], "w") as z:
        z.writestr("content.xml", '<?xml version="1.0"?><template><content><![CDATA[UDF document\nSecond line]]></content></template>')
    f["ofd"] = FIX / "doc.ofd"
    with zipfile.ZipFile(f["ofd"], "w") as z:
        z.writestr("OFD.xml", '<ofd:OFD xmlns:ofd="http://www.ofdspec.org/2016"><ofd:DocBody><ofd:DocRoot>Doc_0/Document.xml</ofd:DocRoot></ofd:DocBody></ofd:OFD>')
        z.writestr("Doc_0/Document.xml", '<ofd:Document xmlns:ofd="http://www.ofdspec.org/2016"><ofd:CommonData><ofd:PageArea><ofd:PhysicalBox>0 0 210 297</ofd:PhysicalBox></ofd:PageArea></ofd:CommonData><ofd:Pages><ofd:Page ID="1" BaseLoc="Pages/Page_0/Content.xml"/></ofd:Pages></ofd:Document>')
        z.writestr("Doc_0/Pages/Page_0/Content.xml", '<ofd:Page xmlns:ofd="http://www.ofdspec.org/2016"><ofd:Content><ofd:Layer><ofd:TextObject ID="2" Boundary="20 30 150 10" Size="6"><ofd:TextCode X="0" Y="6">OFD 测试 document</ofd:TextCode></ofd:TextObject></ofd:Layer></ofd:Content></ofd:Page>')
    f["signed"] = FIX / "signed.pdf"
    make_signed_pdf(f["pdf"], f["signed"])
    tampered = bytearray(f["signed"].read_bytes())
    k = tampered.find(b"Chapter 1")
    if k < 0:
        k = 200
    tampered[k + 1] ^= 1
    f["tampered"] = FIX / "tampered.pdf"
    f["tampered"].write_bytes(bytes(tampered))
    return f


if __name__ == "__main__":
    for k, v in build_all().items():
        print(f"{k:8} {v.stat().st_size:>9}  {v.name}")
