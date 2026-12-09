"""Browser smoke test: drives the real UI in headless Chrome and saves screenshots.
Run the server first (python -m server.app), then:  python tests/ui_smoke.py http://localhost:8080"""
from __future__ import annotations

import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8080"
OUT = Path(sys.argv[2] if len(sys.argv) > 2 else "/tmp/shots")
FIX = Path(__file__).parent / "_fixtures"
OUT.mkdir(parents=True, exist_ok=True)
errors: list[str] = []


def shot(page, name, full=False):
    page.screenshot(path=str(OUT / f"{name}.png"), full_page=full)


def wait_done(page, timeout=90000):
    page.wait_for_selector(".result, .report", timeout=timeout)


def main():
    import os
    chrome = os.environ.get("CHROME_BIN", "/usr/bin/google-chrome")
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=chrome if Path(chrome).exists() else None, args=["--no-sandbox"])
        ctx = b.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2, is_mobile=True, has_touch=True)
        page = ctx.new_page()
        page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
        page.on("console", lambda m: m.type == "error" and errors.append(f"console: {m.text}"))

        # Home
        page.goto(BASE)
        page.wait_for_selector(".card")
        shot(page, "01-home")
        page.fill("#q", "compress")
        shot(page, "02-search")
        page.fill("#q", "")
        page.click("text=Made for India")
        page.wait_for_timeout(300)
        shot(page, "03-india")

        # Merge
        page.goto(BASE + "/#/tool/merge")
        page.wait_for_selector(".drop")
        with page.expect_file_chooser() as fc:
            page.click(".drop")
        fc.value.set_files([str(FIX / "sample.pdf"), str(FIX / "sample-v2.pdf")])
        page.wait_for_function("document.querySelectorAll('.file .bar').length === 0 && document.querySelectorAll('.file').length === 2")
        shot(page, "04-merge-files")
        page.click("#runBtn")
        wait_done(page)
        page.wait_for_timeout(600)
        shot(page, "05-merge-result")

        # Rearrange (page grid)
        page.goto(BASE + "/#/tool/rearrange")
        with page.expect_file_chooser() as fc:
            page.click(".drop")
        fc.value.set_files(str(FIX / "sample.pdf"))
        page.wait_for_selector(".pg img")
        page.wait_for_timeout(800)
        page.click(".pg:nth-child(2) [data-rot]")
        shot(page, "06-rearrange")
        page.click("#runBtn")
        wait_done(page)

        # Editor
        page.goto(BASE + "/#/tool/edit")
        with page.expect_file_chooser() as fc:
            page.click(".drop")
        fc.value.set_files(str(FIX / "sample.pdf"))
        page.wait_for_selector(".epage img")
        page.wait_for_timeout(1000)
        page.click(".tb[data-t=text]")
        layer = page.locator(".layer").first
        bb = layer.bounding_box()
        page.mouse.click(bb["x"] + bb["width"] * 0.15, bb["y"] + bb["height"] * 0.45)
        page.keyboard.type("Hello from Kaagaz")
        page.mouse.click(bb["x"] + bb["width"] * 0.9, bb["y"] + bb["height"] * 0.9)
        page.click(".tb[data-t=rect]")
        page.mouse.move(bb["x"] + 40, bb["y"] + 300)
        page.mouse.down()
        page.mouse.move(bb["x"] + 200, bb["y"] + 360, steps=5)
        page.mouse.up()
        page.click(".tb[data-t=pen]")
        page.mouse.move(bb["x"] + 60, bb["y"] + 420)
        page.mouse.down()
        for k in range(12):
            page.mouse.move(bb["x"] + 60 + k * 15, bb["y"] + 420 + (k % 3) * 10)
        page.mouse.up()
        page.evaluate("scrollTo(0, 0)")
        shot(page, "07-editor")
        page.click("#runBtn")
        wait_done(page)
        shot(page, "08-editor-result")

        # Sign with typed signature
        page.goto(BASE + "/#/tool/sign")
        with page.expect_file_chooser() as fc:
            page.click(".drop")
        fc.value.set_files(str(FIX / "sample.pdf"))
        page.wait_for_selector(".epage img")
        page.click(".tb[data-t=signature]")
        page.click(".tabs button[data-tab=type]")
        page.fill("[data-pane=type] input", "Ravi Kumar")
        shot(page, "09-signature-dialog")
        page.click("[data-a=ok]")
        page.wait_for_selector(".it.signature")
        page.click("#runBtn")
        wait_done(page)

        # Invoice
        page.goto(BASE + "/#/tool/create_invoice")
        page.wait_for_selector("[data-party=seller]")
        page.fill("[data-party=seller] [data-k=name]", "Sharma Traders")
        page.fill("[data-party=seller] [data-k=gstin]", "09ABCDE1234F1Z5")
        page.fill("[data-party=buyer] [data-k=name]", "Gupta Stores")
        page.fill("[data-party=buyer] [data-k=gstin]", "07PQRST6789K1Z2")
        page.fill("[data-i=name]", "Notebook")
        page.fill("[data-i=price]", "45")
        page.fill("[data-i=qty]", "10")
        page.fill("[data-b=upi]", "sharma@okaxis")
        page.locator("[data-totals]").scroll_into_view_if_needed()
        shot(page, "10-invoice-form")
        page.click("#runBtn")
        wait_done(page)
        page.wait_for_timeout(800)
        shot(page, "11-invoice-result")

        # Visual invoice
        page.goto(BASE + "/#/tool/invoice_visual")
        page.wait_for_selector(".inv-frame")
        page.wait_for_timeout(1500)
        frame = page.frame_locator(".inv-frame")
        frame.locator("tr.item .rate").first.click()
        page.keyboard.press("End")
        page.keyboard.type("0")
        page.click("[data-add]")
        page.wait_for_timeout(300)
        shot(page, "12-invoice-visual")
        page.click("#runBtn")
        wait_done(page)

        # QR + password (client side)
        page.goto(BASE + "/#/tool/qr")
        page.wait_for_selector("[data-types] .chip")
        page.locator("[data-types] .chip", has_text="UPI payment").click()
        page.wait_for_selector("[data-form] input >> nth=1")
        page.fill("[data-form] input >> nth=0", "sharma@okaxis")
        page.fill("[data-form] input >> nth=1", "Sharma Traders")
        page.wait_for_timeout(200)
        shot(page, "13-qr")
        page.goto(BASE + "/#/tool/password_gen")
        page.wait_for_selector(".pw-out")
        shot(page, "14-password")

        # Writer
        page.goto(BASE + "/#/tool/write_pdf")
        page.wait_for_selector(".paper")
        shot(page, "15-writer")
        page.click("#runBtn")
        wait_done(page)

        # Fill form
        page.goto(BASE + "/#/tool/fill")
        with page.expect_file_chooser() as fc:
            page.click(".drop")
        fc.value.set_files(str(FIX / "form.pdf"))
        page.wait_for_selector(".switch")
        page.locator(".field input.input").first.fill("Ravi")
        shot(page, "16-fill")
        page.click("#runBtn")
        wait_done(page)

        # Compare (report)
        page.goto(BASE + "/#/tool/compare")
        with page.expect_file_chooser() as fc:
            page.click(".drop")
        fc.value.set_files([str(FIX / "sample.pdf"), str(FIX / "sample-v2.pdf")])
        page.wait_for_function("document.querySelectorAll('.file .bar').length === 0 && document.querySelectorAll('.file').length === 2")
        page.click("#runBtn")
        wait_done(page)
        page.wait_for_timeout(500)
        shot(page, "17-compare", full=False)

        # OCR with Hindi option
        page.goto(BASE + "/#/tool/ocr")
        with page.expect_file_chooser() as fc:
            page.click(".drop")
        fc.value.set_files(str(FIX / "scan.jpg"))
        page.wait_for_selector(".file .sub:not(:has-text('Uploading'))")
        shot(page, "18-ocr-options")

        # Desktop home
        ctx2 = b.new_context(viewport={"width": 1366, "height": 900})
        p2 = ctx2.new_page()
        p2.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
        p2.goto(BASE)
        p2.wait_for_selector(".card")
        shot(p2, "20-desktop-home")
        p2.evaluate("document.documentElement.dataset.theme='dark'")
        shot(p2, "21-desktop-dark")
        p2.goto(BASE + "/#/tool/edit")
        with p2.expect_file_chooser() as fc:
            p2.click(".drop")
        fc.value.set_files(str(FIX / "sample.pdf"))
        p2.wait_for_selector(".epage img")
        p2.wait_for_timeout(800)
        shot(p2, "22-desktop-editor-dark")
        b.close()
    print("errors:", errors or "none")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
