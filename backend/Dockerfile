# FinReg AI API (FastAPI + AI engine). Build from the repository root:
#   docker build -f backend/Dockerfile -t finreg-api .
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 \
    HF_HOME=/app/data/hf-cache FINREG_DATA_DIR=/app/data
WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends curl && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install torch==2.15.0 --index-url https://download.pytorch.org/whl/cpu \
 && pip install -r requirements.txt

COPY ai_engine ./ai_engine
COPY backend ./backend
COPY database ./database
COPY scripts ./scripts
COPY data/taxonomy ./data/taxonomy
COPY data/corpus ./data/corpus
COPY data/demo ./data/demo
COPY data/evaluation ./data/evaluation

RUN useradd --create-home --uid 10001 finreg && mkdir -p /app/data/uploads /app/data/reports /app/data/models /app/data/hf-cache \
 && chown -R finreg /app/data
USER finreg

WORKDIR /app/backend
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s CMD curl -fsS http://127.0.0.1:8000/api/health || exit 1
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
