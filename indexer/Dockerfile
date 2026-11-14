# Build-Kontext ist das Wurzelverzeichnis des Repos (siehe compose.yml).
FROM python:3.12.16-slim-bookworm AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    HOME=/tmp
WORKDIR /srv/kc
# Tesseract mit deutschem Sprachpaket für gescannte Seiten; libglib/libgl für OpenCV in Docling.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libgl1 libglib2.0-0 tesseract-ocr tesseract-ocr-deu \
    && apt-get clean
COPY indexer/requirements.txt indexer/requirements.txt
RUN pip install --require-hashes -r indexer/requirements.txt
# Modelle für Seitenaufbau und Tabellen kommen ins Image: Der Indexer braucht zur Laufzeit kein Netz.
RUN docling-tools models download layout tableformer -o /opt/docling \
    && chmod -R a+rX /opt/docling
# Tokenizer zum Zählen der Abschnittslänge (BAAI/bge-m3, MIT-Lizenz), an einen festen Stand gebunden.
ADD --checksum=sha256:21106b6d7dab2952c1d496fb21d5dc9db75c28ed361a05f5020bbba27810dd08 --chmod=644 \
    https://huggingface.co/BAAI/bge-m3/resolve/5617a9f61b028005a4858fdac845db406aefb181/tokenizer.json /opt/tokenizer.json
ENV HF_HUB_OFFLINE=1
COPY VERSION ./
COPY indexer ./indexer
COPY shared ./shared
USER 10001
CMD ["python", "-m", "indexer.service"]
