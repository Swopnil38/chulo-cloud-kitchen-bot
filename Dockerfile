# Optional container image for Linux servers with a network (LAN) ticket printer.
# USB printers and the OS print queue (lp) need host access: use the normal install for those.
# Build: make docker-build    Run with Ollama: docker compose up -d
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    APP_HOST=0.0.0.0 \
    APP_PORT=8000

WORKDIR /app

# Install dependencies first so code changes do not reinstall them
COPY pyproject.toml README.md ./
COPY app/__init__.py app/__init__.py
RUN pip install --upgrade pip && pip install .

COPY app ./app
COPY scripts ./scripts
COPY PRIVACY.md ./
COPY data/menu.yaml data/faq.md data/messages.yaml ./defaults/
RUN pip install --no-deps . \
    && useradd --create-home --uid 1000 kitchen \
    && mkdir -p /app/data \
    && chown -R kitchen:kitchen /app

USER kitchen
VOLUME ["/app/data"]
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=4).status == 200 else 1)"

# Copy the sample menu/FAQ/messages into an empty data volume, then start (one worker, always)
CMD ["sh", "-c", "for f in menu.yaml faq.md messages.yaml; do [ -f data/$f ] || cp defaults/$f data/$f; done; exec python -m scripts.serve"]
