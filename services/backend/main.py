"""
main.py — FastAPI backend

Endpoints:
  POST /start          → enqueue a bot job (meeting URL → Redis)
  GET  /status/{job}  → check job status
  WS   /ws/audio      → receive raw PCM audio from bot, transcribe, publish
  WS   /ws/transcript/{job} → send live transcript lines to browser clients
"""

import asyncio
import json
import logging
import os
# Allow insecure transport for local dev (required for http://localhost)
os.environ["OAUTHLIB_INSECURE_TRANSPORT"] = "1"

import time
import uuid
from contextlib import asynccontextmanager
from typing import Dict, Set

import redis.asyncio as aioredis
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse
from pydantic import BaseModel

from transcriber import Transcriber
from google_calendar import CalendarService
from google_auth_oauthlib.flow import Flow

# ── Logging ────────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
)
log = logging.getLogger("backend")

# ── Config ────────────────────────────────────────────────────────────────────
REDIS_URL  = os.getenv("REDIS_URL", "redis://redis:6379")
WHISPER_MODEL = os.getenv("WHISPER_MODEL", "base")

# Google OAuth Config (Self-healing: strip quotes)
GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID", "").strip('"').strip("'")
GOOGLE_CLIENT_SECRET = os.getenv("GOOGLE_CLIENT_SECRET", "").strip('"').strip("'")
REDIRECT_URI = os.getenv("REDIRECT_URI", "http://localhost:8000/auth/google/callback").strip('"').strip("'")
GOOGLE_SCOPES = ['https://www.googleapis.com/auth/calendar.readonly']

# ── State ─────────────────────────────────────────────────────────────────────
job_status: Dict[str, dict] = {}
joined_meetings: Set[str] = set()
google_creds: Dict = None
google_state: str = None
google_verifier: str = None

# ── Lifespan ───────────────────────────────────────────────────────────────────
@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup / shutdown — initialise Redis, Whisper, and Calendar Poller."""
    log.info("Backend starting up...")
    # Initialize Redis with decode_responses=True for easier credential handling
    app.state.redis = aioredis.from_url(REDIS_URL, decode_responses=True)
    
    # Load persistent Google credentials from Redis
    global google_creds
    try:
        saved_creds = await app.state.redis.get("google_creds")
        if saved_creds:
            google_creds = json.loads(saved_creds)
            log.info("Successfully loaded persistent Google credentials from Redis")
        else:
            log.info("No persistent Google credentials found in Redis")
    except Exception as e:
        log.error(f"Failed to load google_creds from Redis: {e}")

    WHISPER_MODEL_SIZE = os.getenv("WHISPER_MODEL_SIZE", "small")
    app.state.transcriber = Transcriber(model_size=WHISPER_MODEL_SIZE)
    log.info(f"Whisper model '{WHISPER_MODEL}' loaded.")
    
    # Task 1: Listen for speaker updates from bot
    async def listen_for_speakers():
        pubsub = app.state.redis.pubsub()
        await pubsub.subscribe("speaker_updates")
        log.info("Speaker listener task active")
        async for msg in pubsub.listen():
            if msg["type"] == "message":
                try:
                    data = json.loads(msg["data"].decode("utf-8") if isinstance(msg["data"], bytes) else msg["data"])
                    jid, name = data.get("job_id"), data.get("name")
                    if jid and name and jid in job_status:
                        job_status[jid]["current_speaker"] = name
                except Exception as e:
                    log.error(f"Speaker update error: {e}")

    # Task 2: Poll Google Calendar for upcoming meetings
    async def poll_calendar_task():
        global google_creds
        log.info("Calendar polling task active")
        while True:
            if google_creds:
                try:
                    cal = CalendarService(google_creds)
                    if not cal.service:
                        log.error("Calendar Service failed to initialize")
                        continue

                    # 1. Update persisted creds if they were refreshed
                    updated = cal.get_updated_creds()
                    if updated and updated.get('token') != google_creds.get('token'):
                        google_creds = updated
                        await app.state.redis.set("google_creds", json.dumps(google_creds))
                    
                    # 2. Get upcoming meetings
                    upcoming = cal.get_upcoming_meetings(lookahead_minutes=5)
                    
                    for meet in upcoming:
                        m_id = meet["id"]
                        
                        # 3. Check Redis for duplicate join prevention
                        is_joined = await app.state.redis.sismember("joined_meetings", m_id)
                        if not is_joined:
                            log.info(f"[Calendar] Triggering bot for: {meet['summary']} ({meet['url']})")
                            
                            # Trigger Bot (using existing StartRequest logic)
                            job_id = str(uuid.uuid4())[:8]
                            payload = json.dumps({"job_id": job_id, "url": meet["url"]})
                            await app.state.redis.lpush("jobs", payload)
                            
                            job_status[job_id] = {
                                "status": "queued",
                                "url": meet["url"],
                                "created_at": time.time(),
                                "transcript": [],
                                "summary": meet.get("summary", "No Title")
                            }
                            
                            await app.state.redis.sadd("joined_meetings", m_id)
                except Exception as e:
                    log.error(f"Calendar polling error: {e}")
            else:
                # Log this every few minutes so we know the task is alive but idle
                if int(time.time()) % 300 < 60: 
                    log.info("Calendar polling task is idle (awaiting Google Login...)")
            
            await asyncio.sleep(60)

    app.state.speaker_task = asyncio.create_task(listen_for_speakers())
    app.state.calendar_task = asyncio.create_task(poll_calendar_task())
    
    yield
    
    log.info("Backend shutting down...")
    app.state.speaker_task.cancel()
    app.state.calendar_task.cancel()
    await app.state.redis.aclose()

app = FastAPI(title="MeetMind AI Backend", version="2.1.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ── Google OAuth Endpoints ─────────────────────────────────────────────────────
@app.get("/auth/google/login")
async def google_login():
    global google_state, google_verifier
    flow = Flow.from_client_config(
        {
            "web": {
                "client_id": GOOGLE_CLIENT_ID,
                "client_secret": GOOGLE_CLIENT_SECRET,
                "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                "token_uri": "https://oauth2.googleapis.com/token",
                "redirect_uris": [REDIRECT_URI]
            }
        },
        scopes=GOOGLE_SCOPES
    )
    flow.redirect_uri = REDIRECT_URI
    
    authorization_url, state = flow.authorization_url(
        access_type='offline', 
        include_granted_scopes='true',
        prompt='consent'  # Force Google to provide a refresh_token
    )
    google_state = state
    google_verifier = flow.code_verifier # Persist the PKCE verifier
    
    log.info(f"Initiating Google Auth with state: {state}")
    return RedirectResponse(authorization_url)

@app.get("/auth/google/callback")
async def google_callback(request: Request):
    global google_creds, google_state, google_verifier
    
    # Check for errors from Google
    if "error" in request.query_params:
        error_msg = request.query_params.get("error")
        log.error(f"Google Auth Error: {error_msg}")
        return {"status": "error", "message": f"Google Auth failed: {error_msg}"}

    try:
        flow = Flow.from_client_config(
            {
                "web": {
                    "client_id": GOOGLE_CLIENT_ID,
                    "client_secret": GOOGLE_CLIENT_SECRET,
                    "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                    "token_uri": "https://oauth2.googleapis.com/token",
                    "redirect_uris": [REDIRECT_URI]
                }
            },
            scopes=GOOGLE_SCOPES,
            state=google_state
        )
        flow.redirect_uri = REDIRECT_URI
        
        # Restore the verifier that was generated in the login step
        if google_verifier:
            flow.code_verifier = google_verifier
        else:
            log.warning("No code_verifier found in memory. PKCE might fail if required.")
            # Fallback: if we don't have it, try setting to None but this often fails on modern libs
            flow.code_verifier = None 
            
        # Use request.url but handle potential http/https proxy issues
        auth_resp = str(request.url)
        if REDIRECT_URI.startswith("https") and auth_resp.startswith("http:"):
            auth_resp = auth_resp.replace("http:", "https:", 1)
            
        log.info(f"Fetching token for state: {google_state}")
        flow.fetch_token(authorization_response=auth_resp)
        
        creds = flow.credentials
        google_creds = {
            'token': creds.token,
            'refresh_token': creds.refresh_token,
            'token_uri': 'https://oauth2.googleapis.com/token',
            'client_id': GOOGLE_CLIENT_ID,
            'client_secret': GOOGLE_CLIENT_SECRET,
            'scopes': creds.scopes
        }
        
        # Persist to Redis so it survives restarts
        import json
        await request.app.state.redis.set("google_creds", json.dumps(google_creds))
        
        log.info("Google Calendar authentication successful and persisted")
        return {"status": "success", "message": "Google Calendar synced! The bot will now join upcoming meetings."}

    except Exception as e:
        log.exception(f"Callback error: {str(e)}")
        return {
            "status": "error", 
            "message": f"Authentication failed: {str(e)}",
            "hint": "Try clearing your browser cookies and logging in again."
        }

# ── Existing Models & REST Endpoints ──────────────────────────────────────────
class StartRequest(BaseModel):
    meet_url: str

@app.get("/health")
async def health():
    return {"status": "ok", "time": time.time()}

@app.post("/start")
async def start_bot(req: StartRequest):
    job_id = str(uuid.uuid4())[:8]
    payload = json.dumps({"job_id": job_id, "url": req.meet_url})
    await app.state.redis.lpush("jobs", payload)

    job_status[job_id] = {
        "status": "queued",
        "url": req.meet_url,
        "created_at": time.time(),
        "transcript": [],
    }
    log.info(f"[/start] Queued job {job_id} for {req.meet_url}")
    return {"job_id": job_id, "status": "queued"}

@app.post("/start-bot")
async def start_bot_alias(req: StartRequest):
    return await start_bot(req)

@app.get("/status/{job_id}")
async def get_status(job_id: str):
    if job_id not in job_status:
        raise HTTPException(status_code=404, detail="Job not found")
    return job_status[job_id]

@app.get("/jobs")
async def list_jobs():
    return {"jobs": [{"job_id": k, **v} for k, v in job_status.items()]}

@app.get("/jobs/{job_id}/transcript")
async def get_transcript(job_id: str):
    if job_id not in job_status:
        raise HTTPException(status_code=404, detail="Job not found")
    return {
        "job_id": job_id,
        "status": job_status[job_id]["status"],
        "transcript": job_status[job_id].get("transcript", []),
    }

# ── Existing WebSockets ──────────────────────────────────────────────────────
@app.websocket("/ws/audio")
async def ws_audio_ingest(ws: WebSocket):
    await ws.accept()
    job_id = ws.query_params.get("job_id", "unknown")
    log.info(f"[/ws/audio] Bot connected for job {job_id}")
    if job_id in job_status:
        job_status[job_id]["status"] = "recording"

    transcriber: Transcriber = app.state.transcriber
    while True:
        try:
            data = await ws.receive_bytes()
            if not data: continue
            segments = await asyncio.get_event_loop().run_in_executor(None, transcriber.transcribe_chunk, data)
            for seg in segments:
                line = json.dumps({
                    "job_id": job_id,
                    "start": round(seg["start"], 2),
                    "end": round(seg["end"], 2),
                    "speaker": seg.get("speaker") or job_status.get(job_id, {}).get("current_speaker") or "Speaker",
                    "text": seg["text"],
                    "ts": time.time(),
                })
                if job_id in job_status:
                    job_status[job_id]["transcript"].append(json.loads(line))
                await app.state.redis.publish(f"transcript:{job_id}", line)
        except WebSocketDisconnect:
            log.info(f"[/ws/audio] Bot disconnected for job {job_id}")
            break
        except Exception as e:
            log.error(f"[/ws/audio] Error: {e}")
            break
    if job_id in job_status:
        job_status[job_id]["status"] = "done"

@app.websocket("/ws/transcript/{job_id}")
async def ws_transcript_stream(ws: WebSocket, job_id: str):
    await ws.accept()
    log.info(f"[/ws/transcript] Client connected for job {job_id}")
    async def swallow():
        try:
            while True: await ws.receive_text()
        except: pass
    asyncio.create_task(swallow())
    try:
        if job_id in job_status:
            for entry in job_status[job_id].get("transcript", []):
                await ws.send_text(json.dumps(entry))
        pubsub = app.state.redis.pubsub()
        await pubsub.subscribe(f"transcript:{job_id}")
        async for msg in pubsub.listen():
            if msg["type"] == "message":
                await ws.send_text(msg["data"].decode() if isinstance(msg["data"], bytes) else msg["data"])
    except WebSocketDisconnect:
        log.info(f"[/ws/transcript] Client disconnected for job {job_id}")
    except Exception as e:
        log.error(f"[/ws/transcript] Error: {e}")

@app.websocket("/ws/live")
async def ws_live(ws: WebSocket):
    await ws.accept()
    log.info("[/ws/live] Legacy client connected")
    pubsub = app.state.redis.pubsub()
    await pubsub.psubscribe("transcript:*")
    try:
        async for msg in pubsub.listen():
            if msg["type"] == "pmessage":
                data = msg["data"].decode() if isinstance(msg["data"], bytes) else msg["data"]
                try:
                    parsed = json.loads(data)
                    await ws.send_text(f"[{parsed.get('speaker', 'Speaker')}] {parsed.get('text', '')}")
                except: await ws.send_text(str(data))
    except WebSocketDisconnect:
        log.info("[/ws/live] Legacy client disconnected")
    finally:
        await pubsub.punsubscribe("transcript:*")


