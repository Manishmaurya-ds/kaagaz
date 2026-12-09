# Kaagaz: free, open-source PDF tools.  docker build -t kaagaz . && docker run -p 8080:8080 kaagaz
FROM python:3.12-slim-bookworm

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    CHROME_BIN=/usr/bin/chromium \
    DATA_DIR=/tmp/kaagaz-data \
    PORT=8080

# LibreOffice (Office conversions), Ghostscript (compression, PDF/A, PostScript), Tesseract with Indian
# languages (OCR), Poppler, Pandoc (e-books), librsvg (SVG), Chromium (web pages, HTML) and fonts for
# Indian scripts, Chinese/Japanese/Korean and emoji.
RUN apt-get update && apt-get install -y --no-install-recommends \
      libreoffice-nogui ghostscript qpdf poppler-utils pandoc librsvg2-bin imagemagick chromium \
      tesseract-ocr tesseract-ocr-eng tesseract-ocr-hin tesseract-ocr-ben tesseract-ocr-mar tesseract-ocr-tam \
      tesseract-ocr-tel tesseract-ocr-guj tesseract-ocr-pan tesseract-ocr-kan tesseract-ocr-mal tesseract-ocr-urd \
      tesseract-ocr-ori tesseract-ocr-san tesseract-ocr-ara tesseract-ocr-fra tesseract-ocr-deu tesseract-ocr-spa \
      fonts-noto-core fonts-noto-cjk fonts-noto-color-emoji fonts-dejavu fonts-liberation fontconfig \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY server ./server
COPY static ./static
COPY tests ./tests

RUN useradd --create-home --uid 1000 kaagaz && mkdir -p /tmp/kaagaz-data && chown -R kaagaz /tmp/kaagaz-data /app
USER kaagaz

EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8080/healthz')"
# One worker process (so usage limits are shared) with several threads; heavy work runs in LibreOffice, Chrome
# and Tesseract subprocesses, so threads are enough.
CMD ["sh", "-c", "gunicorn --workers 1 --threads 8 --timeout 900 --bind 0.0.0.0:${PORT} server.app:app"]
