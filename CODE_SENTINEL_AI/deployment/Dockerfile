FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN apt-get update && apt-get install -y --no-install-recommends nodejs npm \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app

COPY requirements.txt package.json ./
RUN pip install --no-cache-dir -r requirements.txt && npm install --omit=dev --no-audit --no-fund

COPY backend ./backend
COPY frontend ./frontend
COPY deployment/eslint.config.mjs ./deployment/eslint.config.mjs
COPY app.py ./

RUN useradd --create-home --uid 10001 sentinel && mkdir -p /app/data /app/backups && chown -R sentinel /app/data /app/backups
USER sentinel
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8000/health')" || exit 1
CMD ["python", "-m", "uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8000"]
