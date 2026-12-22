# Build-Kontext ist das Wurzelverzeichnis des Repos (siehe compose.yml).

# Tailwind wird beim Build mit der Standalone-CLI kompiliert, kein CDN zur Laufzeit.
FROM python:3.12.16-slim-bookworm AS css
ADD --checksum=sha256:e47695cee3f0d90623a91f3939b08bdee610eb5ad99340adff9d4145b284d6cc \
    https://github.com/tailwindlabs/tailwindcss/releases/download/v4.3.5/tailwindcss-linux-x64 /usr/local/bin/tailwindcss
RUN chmod +x /usr/local/bin/tailwindcss
WORKDIR /build
COPY app/web ./app/web
RUN tailwindcss -i app/web/static/css/input.css -o app/web/static/css/app.css --minify

FROM python:3.12.16-slim-bookworm AS base
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    HOME=/tmp
WORKDIR /srv/kc
# Sicherheitskorrekturen von Debian, die das Basis-Image noch nicht enthält (C-183)
RUN apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && apt-get clean \
    && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --require-hashes -r requirements.txt
COPY alembic.ini VERSION ./
COPY app ./app
COPY shared ./shared
COPY --from=css /build/app/web/static/css/app.css ./app/web/static/css/app.css

FROM base AS runtime
# Läuft unter der in compose.yml gesetzten Benutzerkennung (PUID/PGID), damit hochgeladene Dateien
# dem Betreiber gehören.
USER 10001
EXPOSE 8000
# Migrationen laufen bei jedem Start; das Zugriffslog von uvicorn ist aus, die App schreibt ein
# eigenes JSON-Log ohne Query-Strings und ohne Inhalte.
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn app.main:create_app --factory --host 0.0.0.0 --port 8000 --no-access-log --no-server-header"]
