# Service image. Only what the service needs goes in: app/, pipeline/registry.py's package, shop/ data.
FROM python:3.12.13-slim

ARG GIT_COMMIT=unknown
ENV GIT_COMMIT=${GIT_COMMIT} \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DB_PATH=/data/shop.db \
    LOG_FILE=/data/logs/requests.jsonl

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# pipeline/ is needed by app/versioning.py (registry helpers); eval/ is NOT copied.
COPY app/ app/
COPY pipeline/ pipeline/
COPY shop/ shop/
COPY scripts/sandbox_check.sh scripts/sandbox_check.sh

# Unprivileged user; /data is the only writable place (a tmpfs in docker-compose).
RUN useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin agent \
    && mkdir /data && chown agent /data
USER agent

EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=3s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2).status == 200 else 1)"
# ONE worker: dialog sessions live in process memory (see app/sessions.py).
CMD ["uvicorn", "app.api:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
