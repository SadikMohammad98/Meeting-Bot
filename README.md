# MeetMind AI — tl;dv-style Google Meet Recording System

A production-grade system that joins Google Meet as an AI participant ("AI Notetaker"),
captures system audio via PulseAudio + FFmpeg, transcribes with faster-whisper,
and streams the live transcript to a browser via WebSocket.

---

## 📁 Project Structure

```
Bot/
├── services/
│   ├── bot/                  # Node.js + Playwright bot
│   │   ├── main.js           # Entry point — Redis job queue consumer
│   │   ├── meet.js           # Playwright automation for Google Meet
│   │   ├── audio.js          # FFmpeg audio capture → WebSocket streaming
│   │   ├── package.json
│   │   ├── start.sh          # Container startup (Xvfb + PulseAudio + Node)
│   │   └── Dockerfile
│   │
│   ├── backend/              # Python FastAPI server
│   │   ├── main.py           # REST + WebSocket endpoints
│   │   ├── transcriber.py    # Faster-Whisper wrapper
│   │   ├── websocket.py      # Connection manager
│   │   ├── requirements.txt
│   │   └── Dockerfile
│   │
│   └── frontend/             # Standalone web UI (no extension needed)
│       └── index.html
│
├── extension/                # Chrome Extension (MV3)
│   ├── manifest.json
│   ├── background.js
│   ├── content.js
│   ├── popup.html
│   ├── popup.js
│   ├── transcript.html
│   ├── transcript.js
│   ├── styles.css
│   └── icons/
│
├── docker-compose.yml
├── nginx.conf
├── .env
└── README.md
```

---

## 🚀 Quick Start

### 1. Prerequisites

- Docker Desktop ≥ 24.0
- Docker Compose v2
- A Google account (for the bot to stay admitted longer)

### 2. Configure environment

```bash
# Copy the env template
cp .env.example .env

# Optional: add HuggingFace token for speaker diarization
# HF_TOKEN=hf_your_token_here
```

### 3. Build and run

```bash
docker-compose up --build
```

Services will start in order:
1. **Redis** — message queue (port 6379)
2. **Backend** — FastAPI + Whisper (port 8000) — takes ~60s to load model
3. **Bot** — Playwright Chrome in Xvfb (starts after backend is healthy)
4. **Frontend** — Nginx (port 3000)

Wait for this log line before testing:
```
meetmind_backend | INFO:     Whisper model 'base' loaded in X.Xs
```

---

## 🧪 Testing

### Option A — Standalone Web UI (simplest)

1. Open **http://localhost:3000** in your browser
2. Paste a Google Meet URL
3. Click **Start Bot**
4. Watch the transcript appear live

### Option B — Chrome Extension

1. Open Chrome → `chrome://extensions`
2. Enable **Developer mode** (top right toggle)
3. Click **Load unpacked**
4. Select the `Bot/extension/` folder
5. The MeetMind AI icon appears in the toolbar
6. Go to **https://meet.google.com** and start/join a meeting
7. Click the extension icon
8. The current Meet URL is auto-filled
9. Click **Start AI Notetaker**
10. A new tab opens with the live transcript

### Option C — Direct API call (curl)

```bash
# Start the bot
curl -X POST http://localhost:8000/start \
  -H "Content-Type: application/json" \
  -d '{"meet_url": "https://meet.google.com/abc-defg-hij"}'

# Response: {"job_id": "abc123", "status": "queued"}

# Check status
curl http://localhost:8000/status/abc123

# Connect to transcript stream
wscat -c "ws://localhost:8000/ws/transcript/abc123"
```

---

## 🔑 Google Account Setup (Important)

For the bot to be admitted quickly, pre-authorize the Chrome profile:

```bash
# Enter the bot container interactively
docker exec -it meetmind_bot bash

# Launch Chrome manually with the persistent profile
chromium --user-data-dir=/tmp/chrome-profile \
  --no-sandbox https://accounts.google.com

# Sign in to Google (this is saved to the volume)
# Then Ctrl+C and restart normally
```

The `chrome_profile` Docker volume persists between restarts.

---

## ⚙️ Configuration

| Environment Variable   | Default               | Description |
|------------------------|-----------------------|-------------|
| `WHISPER_MODEL`        | `base`                | `tiny`, `base`, `small`, `medium`, `large-v3` |
| `WHISPER_DEVICE`       | `cpu`                 | `cpu` or `cuda` |
| `WHISPER_COMPUTE_TYPE` | `int8`                | `int8`, `float16`, `float32` |
| `BOT_NAME`             | `AI Notetaker`        | Name shown in Meet |
| `HF_TOKEN`             | (empty)               | For pyannote speaker diarization |
| `REDIS_URL`            | `redis://redis:6379`  | Redis connection |
| `BACKEND_WS_URL`       | `ws://backend:8000/ws/audio` | Audio stream target |

---

## 🔊 Audio Pipeline

```
Google Meet (Chrome)
       │
       ▼
PulseAudio virtual sink (virtual_speaker)
       │
       ▼
FFmpeg (pulse input → s16le PCM @ 16kHz mono)
       │ stdout pipe
       ▼
audio.js (chunks into 3s buffers)
       │ WebSocket binary frames
       ▼
backend /ws/audio (FastAPI)
       │
       ▼
faster-whisper (transcription)
       │
       ▼
Redis pub/sub + WebSocket fan-out
       │
       ▼
Browser (transcript.html)
```

---

## 🐛 Troubleshooting

### Bot not joining meeting
```bash
# Check bot logs
docker logs -f meetmind_bot

# Common issues:
# - Google sign-in required: see "Google Account Setup" above
# - Meeting URL invalid
# - Host not admitting the bot from lobby (wait up to 10 minutes)
```

### No audio being captured
```bash
# Check PulseAudio inside container
docker exec meetmind_bot pactl list short sinks

# Expected output should include: virtual_speaker
```

### Backend not loading
```bash
docker logs -f meetmind_backend
# Wait for "Whisper model loaded" before testing
```

### Chrome crashes
```bash
# Increase shared memory in docker-compose.yml
shm_size: "4gb"

# Or add this to bot service:
tmpfs:
  - /dev/shm:size=2g
```

---

## 📊 API Reference

| Method | Endpoint | Description |
|--------|----------|-------------|
| `GET`  | `/health` | Health check |
| `POST` | `/start`  | Start bot for a meeting URL |
| `GET`  | `/status/{job_id}` | Get job status + transcript |
| `GET`  | `/jobs`   | List all jobs |
| `WS`   | `/ws/audio?job_id=X` | Bot audio upload endpoint |
| `WS`   | `/ws/transcript/{job_id}` | Live transcript stream |
| `WS`   | `/ws/live` | Legacy broadcast (all meetings) |

---

## 🔒 Security Notes

- Backend has CORS set to `*` — restrict in production
- The bot container runs with `SYS_ADMIN` cap for Chrome sandboxing
- Google may detect and block automated browsers over time
- Consider using a dedicated Google account for the bot

---

## 📦 Tech Stack

| Component | Technology |
|-----------|-----------|
| Bot automation | Node.js 20 + Playwright 1.44 |
| Browser | Chromium (headful via Xvfb) |
| Audio routing | PulseAudio virtual sink |
| Audio capture | FFmpeg (pulse → PCM s16le) |
| Audio streaming | WebSocket (binary frames) |
| Backend API | Python FastAPI + uvicorn |
| Transcription | faster-whisper (CTranslate2) |
| Speaker labels | pyannote.audio (optional) |
| Message queue | Redis 7 |
| Chrome Extension | Manifest V3 |
| Infrastructure | Docker + Docker Compose |
