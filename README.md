# Kaagaz — free, open-source PDF tools

**Kaagaz** (कागज़, "paper") is a self-hosted web app with **122 PDF and document tools**: merge, split,
compress, convert to and from Word/Excel/PowerPoint, edit, sign, OCR in Hindi and 20+ languages, redact,
GST invoices, e-invoices and much more. No sign-up, no watermarks, no limits. Files are deleted
automatically after one hour.

It works great on phones, has a dark mode, and includes tools made for India: GST invoices with
CGST/SGST/IGST and amount in words (lakh/crore), UPI payment QR codes, Aadhaar masking, and
"compress to exact KB" for government and exam forms.

![Kaagaz on a phone](docs/screenshots/phone-strip.png)

## Run it in 1 minute (Docker)

```bash
git clone https://github.com/<Manishmaurya-ds>/kaagaz.git
cd kaagaz
docker compose up -d --build
```

Open **http://localhost:8080**. The first build takes a while because it installs LibreOffice,
Tesseract OCR, Chromium and fonts for Indian languages.

## Put it online for everyone

[DEPLOY.md](DEPLOY.md) walks you through putting Kaagaz on a free Oracle Cloud server with your own
domain and HTTPS. On the server it's one command:

```bash
curl -fsSL https://raw.githubusercontent.com/Manishmaurya-ds/kaagaz/main/deploy/setup.sh | sudo bash -s -- \
  --repo https://github.com/Manishmaurya-ds/kaagaz.git --domain your-domain.in
```

## Run without Docker (Ubuntu / Debian)

```bash
sudo apt install libreoffice-nogui ghostscript qpdf poppler-utils pandoc librsvg2-bin chromium \
    tesseract-ocr tesseract-ocr-hin fonts-noto-core fonts-noto-cjk
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
python -m server.app          # http://localhost:8080
```

Tools whose helper program is missing show a clear message instead of failing.

## All tools

**Made for India** (3): Resize photo to KB, Compress to exact size, Mask Aadhaar number

**Organize** (15): Merge PDF, Assemble PDF, Split PDF, Rearrange PDF pages, Remove PDF pages, Extract PDF pages, Rotate PDF pages, Pages per sheet, Create booklet, Print PDF as poster, Halve PDF pages, Bookmark PDF, Extract PDF images, Copy from PDF, Print PDF

**Edit** (8): Edit PDF, Annotate PDF, Fill out PDF, Make PDF fillable, Add page numbers, Add watermark, Crop PDF, Overlay PDF

**Create** (10): Images to PDF, Write PDF, Create PDF with camera, Straighten scans, Webpage to PDF, Create photo collage, Create card, Create PDF form, Create PDF job application, Generate QR code

**Convert to PDF** (31): Convert to PDF, Word to PDF, PowerPoint to PDF, Excel to PDF, Publisher to PDF, JPG to PDF, PNG to PDF, WEBP to PDF, HEIC to PDF, SVG to PDF, TIFF to PDF, DOCX to PDF, PPTX to PDF, XLSX to PDF, DOC to PDF, PPT to PDF, XLS to PDF, ODT to PDF, ODG to PDF, ODS to PDF, ODP to PDF, Text to PDF, RTF to PDF, EPUB to PDF, PS to PDF, Markdown to PDF, HTML to PDF, PUB to PDF, UDF to PDF, OFD to PDF, EML to PDF

**Convert from PDF** (20): PDF to JPG, PDF to PNG, PDF to TIFF, PDF to SVG, PDF to Images, PDF to Word, PDF to DOCX, PDF to PowerPoint, PDF to PPTX, PDF to Excel, PDF to XLSX, PDF to ODT, PDF to ODS, PDF to ODP, PDF to RTF, PDF to Text, PDF to Markdown, PDF to HTML, PDF to EPUB, Convert PDF to …

**Images** (8): Compress images, HEIC to JPG, HEIC to PNG, WEBP to JPG, WEBP to PNG, SVG to JPG, SVG to PNG, Convert images

**Optimize and repair** (9): Compress PDF, PDF to grayscale, Invert PDF colors, Web optimize PDF, PDF OCR, Repair PDF, Rasterize PDF, Flatten PDF, PDF to PDF/A

**Security** (6): Sign PDF, Protect PDF, Unlock PDF, Remove PDF metadata, Redact PDF, Generate password

**View and check** (6): View as PDF, Compare PDFs, Search in PDFs, Check PDF/A, Verify PDF signatures, Set PDF viewer preferences

**Invoices** (6): Create invoice, Create invoice visually, Create electronic invoice, PDF invoice to e-invoice, XML e-invoice to PDF, Validate e-invoice

### Highlights

- **Page editor** for Edit, Annotate, Sign, Redact and Make fillable: text (including Hindi and other Indian
  scripts), images, boxes, arrows, freehand drawing, white-out, highlights, ticks and crosses. Works with
  touch, mouse and undo.
- **Signatures**: draw, type or upload a photo (the white background is removed automatically). Saved on
  your device for next time.
- **Real redaction**: redacted pages are re-rendered as images, so hidden text can't be copied back out.
  It can find Aadhaar, PAN, phone numbers and emails automatically.
- **Invoices**: GST tax invoice with automatic CGST+SGST or IGST from the two states (read from the
  GSTIN), HSN/SAC, Indian number formatting (12,34,567.00), amount in words and a UPI QR code for the exact
  amount. E-invoices as Factur-X/ZUGFeRD PDF, XRechnung UBL and CII XML, and India GST e-invoice JSON for
  the IRP portal.
- **Verify signatures**: checks that the document wasn't changed after signing and that the signature
  matches the certificate.
- **Phone friendly**: camera scanning with automatic edge detection and straightening, drag-and-drop page
  reordering with long-press on touch screens, installable as an app (PWA).

| Phone | Desktop (dark mode) |
|---|---|
| ![Invoice](docs/screenshots/mobile-invoice-done.png) | ![Editor](docs/screenshots/desktop-editor-dark.png) |

## Configuration

Copy `.env.example` to `.env` and change what you need. The most useful settings:

| Variable | Default | What it does |
|---|---|---|
| `DOMAIN` | empty | Your domain. With `docker compose --profile https`, Caddy adds HTTPS automatically |
| `DONATE_UPI` | empty | Optional, off by default. Your UPI ID turns on a **Support** page with a UPI QR code |
| `DONATE_NAME` | `Kaagaz` | Name shown in the payer's UPI app |
| `DONATE_LINKS` | empty | More donate buttons: `GitHub Sponsors\|https://…,Buy Me a Coffee\|https://…` |
| `SITE_GITHUB` | empty | Link for the GitHub button in the header |
| `RATE_LIMIT_PER_MINUTE` / `RATE_LIMIT_PER_HOUR` | `15` / `150` | Tasks per visitor (0 = off) |
| `UPLOADS_PER_HOUR` | `400` | Uploads per visitor |
| `MAX_JOBS` | CPU count | Tasks the server runs at once; extra ones wait in line |
| `LIMIT_NOTE` | built-in text | Explanation shown to visitors who reach a limit |
| `MAX_UPLOAD_MB` | `200` | Largest file you can upload |
| `FILE_TTL_MINUTES` | `60` | Uploads and results are deleted after this |
| `LIBREOFFICE_JOBS` | `2` | Office conversions that may run at the same time |
| `BEHIND_PROXY` | `0` | Set to `1` behind Caddy/nginx so limits see real visitor IPs |
| `ALLOW_PRIVATE_URLS` | off | Set to `1` to let "Webpage to PDF" open local network addresses |

### Fair use

A public server has limited power, so each visitor gets a fair share. When someone reaches a limit, Kaagaz
explains politely that it runs on a free server and tells them when they can continue. The footer shows the
limit too.

Donations are **off by default**: nothing about payments appears on the site. If you ever want them, set
`DONATE_UPI` (and optionally `DONATE_LINKS`) and a Support page with a UPI QR code appears.

<img src="docs/screenshots/mobile-limit.png" alt="Message shown when a visitor reaches a limit" width="300">

### Live demo on GitHub Pages (free)

`python scripts/build_preview.py docs/demo` builds a demo of the whole website that needs no server
(every screen works, files aren't processed). Commit the `docs/demo` folder, turn on GitHub Pages for the
`docs` folder in your repo settings, and link `https://manishmaurya-ds.github.io/kaagaz/demo/` in this README.

## How it works

```
static/            Frontend: plain HTML, CSS and JavaScript modules, no build step
  js/app.js        Home screen, routing, uploads, the auto-generated tool pages
  js/ui/*.js       Special screens: page editor, page grid, invoice, QR, writer...
server/            Python backend (Flask)
  registry.py      Every tool registers itself here; the UI is generated from this
  core.py          Helpers: LibreOffice, Chrome, PDF rendering, images, fonts
  pdfops.py        Convert anything to PDF, overlays, text extraction
  tools/*.py       The tools, grouped by category
deploy/            One-command server setup, updates, HTTPS (Caddy)
tests/             Runs every tool against sample files, plus a browser test
```

Adding a tool is one function:

```python
@tool("reverse", "Reverse PDF", "organize", "arrows-sort", "Put the pages in reverse order.")
def reverse(ctx: Ctx):
    r = reader(ctx.first.path)
    w = PdfWriter()
    for page in reversed(r.pages):
        w.add_page(page)
    return Result(save(w, ctx.out("out.pdf")), f"{ctx.first.stem}-reversed.pdf")
```

Options declared with `opt(...)` become form controls automatically.

## Tests

```bash
python tests/test_tools.py                 # runs every tool on generated sample files (112 cases)
python -m server.app &                     # then, in another terminal:
python tests/ui_smoke.py http://localhost:8080   # clicks through the real UI in headless Chrome
```

## Privacy and security

- No accounts, no tracking, no third-party scripts or fonts. Files live in a temporary folder and are
  deleted after `FILE_TTL_MINUTES`.
- Passwords and QR codes are generated in the browser and never sent to the server.
- "Webpage to PDF" refuses private and local network addresses, so it can't be used to look inside your
  server's network.
- Uploaded HTML (Write PDF, visual invoice) is cleaned of scripts before rendering.

## Honest limitations

- PDF to Word keeps the look of most documents, but complex layouts can need touching up.
- The best compression, PostScript conversion and true PDF/A-3 for ZUGFeRD need Ghostscript (included in
  the Docker image).
- "Validate e-invoice" checks the core EN 16931 rules and the maths. Official validators also apply
  country-specific rules.
- "Verify signatures" checks integrity and the signature itself, but not whether the certificate chains to
  a trusted authority.

## Credits

Built on LibreOffice, Tesseract, PDFium (pypdfium2), qpdf (pikepdf), pypdf, ReportLab, pdfplumber,
OpenCV, Pillow, Pandoc, Chromium/Playwright and Ghostscript. Icons from [Tabler Icons](https://tabler.io/icons) (MIT).
QR code encoder by Kazuhiko Arase (MIT).

## License

MIT. See [LICENSE](LICENSE). The helper programs keep their own licenses.
