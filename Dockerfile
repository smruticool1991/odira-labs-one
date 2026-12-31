FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

WORKDIR /app

# The hub uses only the Python standard library, so there is nothing to pip install.
COPY hub.py engine.py ./
COPY registers ./registers

# Settings (config.json, incl. the device key) and the SQLite database live here.
# In Coolify, add a persistent storage mounted at /app/data so they survive redeploys.
RUN mkdir -p /app/data \
    && useradd --system --no-create-home hub \
    && chown -R hub:hub /app
USER hub

EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8080/health', timeout=4).status == 200 else 1)"

CMD ["python", "hub.py", "--port", "8080", "--data-dir", "/app/data"]
