# ─────────────────────────────────────────────
# Backend — FastAPI + Faster-Whisper
# ─────────────────────────────────────────────
FROM python:3.11-slim-bookworm

# System dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    build-essential \
    curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Install Python deps first (cache layer)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application source
COPY main.py transcriber.py websocket.py google_calendar.py ./

# Whisper model is downloaded on first run into the whisper_cache volume.
# Set WHISPER_MODEL env var to: tiny | base | small | medium | large-v3
ENV WHISPER_MODEL=base
ENV WHISPER_DEVICE=cpu
ENV WHISPER_COMPUTE_TYPE=int8

EXPOSE 8000

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000", "--log-level", "info"]
