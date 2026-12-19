# Build-Kontext ist das Wurzelverzeichnis des Repos (siehe compose.yml).
FROM python:3.12.16-slim-bookworm AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    HOME=/tmp
WORKDIR /srv/kc
# Tesseract mit deutschem Sprachpaket für gescannte Seiten; libglib/libgl für OpenCV in Docling. Davor die
# Sicherheitskorrekturen von Debian, die das Basis-Image noch nicht enthält (C-183).
RUN apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 tesseract-ocr tesseract-ocr-deu \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*
COPY indexer/requirements.txt indexer/requirements.txt
RUN pip install --require-hashes -r indexer/requirements.txt
# Modelle für Seitenaufbau und Tabellen kommen ins Image: Der Indexer braucht zur Laufzeit kein Netz.
RUN docling-tools models download layout tableformer -o /opt/docling \
    && chmod -R a+rX /opt/docling
# Tokenizer zum Zählen der Abschnittslänge (BAAI/bge-m3, MIT-Lizenz), an einen festen Stand gebunden.
ADD --checksum=sha256:21106b6d7dab2952c1d496fb21d5dc9db75c28ed361a05f5020bbba27810dd08 --chmod=644 \
    https://huggingface.co/BAAI/bge-m3/resolve/5617a9f61b028005a4858fdac845db406aefb181/tokenizer.json /opt/tokenizer.json
# Tesseract mit genau einem Rechen-Thread: Mit mehreren ist es auf belegten Kernen um ein Vielfaches langsamer, bei
# gleicher Ausgabe. Der Indexer erkennt stattdessen mehrere Bildbereiche gleichzeitig (indexer/ocr.py).
# Schwarzes Brett (C-236): LibreOffice wandelt Word-, Excel- und PowerPoint-Dateien in Seiten um. Eigene Schicht
# hinter den Modellen, damit sich diese beim Bauen nicht erneut laden. Schriften mit den Maßen von Calibri, Cambria,
# Arial und Times, damit der Umbruch dem Original nahekommt.
RUN apt-get update \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
       libreoffice-writer-nogui libreoffice-calc-nogui libreoffice-impress-nogui \
       fonts-liberation2 fonts-dejavu-core fonts-crosextra-carlito fonts-crosextra-caladea \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*

RUN printf '#!/bin/sh\nOMP_THREAD_LIMIT=1 exec tesseract "$@"\n' > /usr/local/bin/tesseract-1 \
    && chmod 755 /usr/local/bin/tesseract-1
ENV HF_HUB_OFFLINE=1
COPY VERSION ./
COPY indexer ./indexer
COPY shared ./shared
USER 10001
CMD ["python", "-m", "indexer.service"]
