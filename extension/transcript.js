/**
 * transcript.js — Unified extension transcript viewer
 * Matches the UI and logic of services/frontend/index.html
 */

"use strict";

const API_WS_BASE = "ws://localhost:3000/ws";

const box         = document.getElementById("transcriptBox");
const statusDot   = document.getElementById("statusDot");
const statusText  = document.getElementById("statusText");
const copyBtn     = document.getElementById("copyBtn");
const downloadBtn = document.getElementById("downloadBtn");

let ws = null;
let jobId = null;
let sessionStartTime = null;
let reconnectCount = 0;

// ── WebSocket Connection ───────────────────────────────────────────────────────
function connect() {
  const urlParams = new URLSearchParams(window.location.search);
  jobId = urlParams.get("job_id");

  if (!jobId) {
    statusText.textContent = "Error: No Job ID found";
    return;
  }

  // Use port 3000 (Nginx) for unified connection
  const wsUrl = `${API_WS_BASE}/transcript/${jobId}`;
  console.log(`[Transcript] Connecting to ${wsUrl}`);
  
  ws = new WebSocket(wsUrl);

  ws.onopen = () => {
    statusDot.className = "dot live";
    statusText.textContent = `Live Session #${jobId}`;
    reconnectCount = 0;
    
    // Keep-alive heartbeat
    setInterval(() => {
      if (ws.readyState === WebSocket.OPEN) ws.send("ping");
    }, 20000);
  };

  ws.onmessage = (event) => {
    try {
      const data = JSON.parse(event.data);
      // Only process messages for our specific job
      if (data.job_id === jobId || !data.job_id) {
        addLine(data);
      }
    } catch (_) {
      // Fallback for raw text
      addLine({ speaker: "Speaker", text: event.data, ts: Date.now() / 1000 });
    }
  };

  ws.onclose = () => {
    statusDot.className = "dot";
    statusText.textContent = "Reconnecting...";
    if (reconnectCount < 100) {
      reconnectCount++;
      setTimeout(connect, 3000);
    }
  };

  ws.onerror = (err) => {
    console.error("[WS] Error: Connection failed. Is the server at localhost:3000 running?", err);
  };
}

// ── Rendering Engine (Dashboard Twin) ──────────────────────────────────────────
function addLine({ speaker, text, ts }) {
  // Remove the empty message placeholder
  const empty = document.getElementById("emptyMsg");
  if (empty) empty.remove();

  // Calculate elapsed time from the very first segment received
  if (!sessionStartTime && ts) sessionStartTime = ts;
  const elapsed = ts ? (ts - sessionStartTime) : 0;
  
  const mm = String(Math.floor(elapsed / 60)).padStart(2, '0');
  const ss = String(Math.floor(elapsed % 60)).padStart(2, '0');

  const div = document.createElement("div");
  div.className = "line";
  div.innerHTML = `
    <div class="line-header">
      <div class="line-sp">${esc(speaker || "Speaker")}</div>
      <div class="line-ts">🕒 ${mm}:${ss}</div>
    </div>
    <div class="line-text">${esc(text)}</div>
  `;

  box.appendChild(div);
  
  // Auto-scroll to bottom
  box.scrollTop = box.scrollHeight;
}

// HTML Escaping for security
function esc(s) {
  if (!s) return "";
  return String(s)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

// ── Action Handlers ───────────────────────────────────────────────────────────
copyBtn.onclick = () => {
  const text = Array.from(box.querySelectorAll(".line")).map(el => {
    const sp = el.querySelector(".line-sp").innerText;
    const txt = el.querySelector(".line-text").innerText;
    return `[${sp}] ${txt}`;
  }).join("\n");

  navigator.clipboard.writeText(text).then(() => {
    const original = copyBtn.innerText;
    copyBtn.innerText = "✅ Copied!";
    setTimeout(() => copyBtn.innerText = original, 2000);
  });
};

downloadBtn.onclick = () => {
  const text = Array.from(box.querySelectorAll(".line")).map(el => {
    const ts = el.querySelector(".line-ts").innerText;
    const sp = el.querySelector(".line-sp").innerText;
    const txt = el.querySelector(".line-text").innerText;
    return `${ts} [${sp}] ${txt}`;
  }).join("\n");

  const blob = new Blob([text], { type: "text/plain" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `transcript-${jobId || "session"}.txt`;
  a.click();
  URL.revokeObjectURL(url);
};

// Start the engine
connect();
