/**
 * audio.js - System audio capture via FFmpeg + PulseAudio
 *
 * Captures audio from the PulseAudio virtual sink monitor,
 * chunks it into 3-second PCM buffers, and streams each chunk
 * to the backend WebSocket as binary frames.
 *
 * Audio format: 16 kHz, mono, 16-bit signed little-endian (s16le)
 * This matches what faster-whisper expects.
 */

"use strict";

const { spawn } = require("child_process");
const WebSocket = require("ws");

// 3 seconds × 16000 samples/s × 2 bytes/sample = 96000 bytes
const CHUNK_BYTES   = 16000 * 2 * 3;
const PULSE_DEVICE  = process.env.PULSE_DEVICE || "virtual_speaker.monitor";
const WS_RECONNECT_MS = 3000;

/**
 * Start audio capture.
 * Returns a stop() function that cleans up FFmpeg and the WebSocket.
 *
 * @param {string} wsUrl   Backend WebSocket URL, e.g. ws://api:8000/ws/audio
 * @param {string} jobId   Used as query param so backend knows which meeting
 */
async function captureAudio(wsUrl, jobId) {
  const fullUrl = `${wsUrl}?job_id=${encodeURIComponent(jobId)}`;
  let ws        = null;
  let ffmpeg    = null;
  let stopped   = false;
  let audioBuffer = Buffer.alloc(0);

  // ── WebSocket connection with auto-reconnect ───────────────────────────────
  function connectWs() {
    if (stopped) return;

    ws = new WebSocket(fullUrl);

    ws.on("open", () => {
      console.log("[Audio] WebSocket connected to", fullUrl);
    });

    ws.on("error", (err) => {
      console.error("[Audio] WebSocket error:", err.message);
    });

    ws.on("close", () => {
      if (!stopped) {
        console.warn("[Audio] WebSocket closed — reconnecting in", WS_RECONNECT_MS, "ms");
        setTimeout(connectWs, WS_RECONNECT_MS);
      }
    });
  }

  connectWs();

  // Give WS a moment to connect before FFmpeg starts
  await new Promise((r) => setTimeout(r, 1500));

  // ── FFmpeg capture ──────────────────────────────────────────────────────────
  function startFfmpeg() {
    if (stopped) return;

    console.log(`[Audio] Starting FFmpeg — capturing from ${PULSE_DEVICE}`);

    ffmpeg = spawn("ffmpeg", [
      "-loglevel", "warning",       // suppress verbose output
      "-f",       "pulse",           // input: PulseAudio
      "-i",       PULSE_DEVICE,      // virtual sink monitor
      "-f",       "s16le",           // output format: raw PCM
      "-acodec",  "pcm_s16le",
      "-ar",      "16000",           // 16 kHz
      "-ac",      "1",               // mono
      "-",                           // write to stdout
    ]);

    ffmpeg.stdout.on("data", (chunk) => {
      audioBuffer = Buffer.concat([audioBuffer, chunk]);

      // Drain complete chunks
      while (audioBuffer.length >= CHUNK_BYTES) {
        const toSend  = audioBuffer.slice(0, CHUNK_BYTES);
        audioBuffer   = audioBuffer.slice(CHUNK_BYTES);

        if (ws && ws.readyState === WebSocket.OPEN) {
          ws.send(toSend, { binary: true }, (err) => {
            if (err) console.error("[Audio] WS send error:", err.message);
            else     console.log("[Audio] Sent 3s audio chunk (", toSend.length, "bytes)");
          });
        } else {
          console.warn("[Audio] WS not ready — dropping chunk");
        }
      }
    });

    ffmpeg.stderr.on("data", (d) => {
      const msg = d.toString().trim();
      if (msg) console.log("[FFmpeg]", msg);
    });

    ffmpeg.on("close", (code) => {
      console.warn(`[Audio] FFmpeg exited with code ${code}`);
      if (!stopped) {
        console.log("[Audio] Restarting FFmpeg in 2s...");
        setTimeout(startFfmpeg, 2000);
      }
    });

    ffmpeg.on("error", (err) => {
      console.error("[Audio] Failed to start FFmpeg:", err.message);
      if (!stopped) {
        setTimeout(startFfmpeg, 2000);
      }
    });
  }

  startFfmpeg();

  // ── Return stop function ────────────────────────────────────────────────────
  return function stop() {
    stopped = true;
    console.log("[Audio] Stopping audio capture");
    if (ffmpeg) {
      try { ffmpeg.kill("SIGTERM"); } catch (_) {}
    }
    if (ws) {
      try { ws.close(); } catch (_) {}
    }
  };
}

module.exports = { captureAudio };
