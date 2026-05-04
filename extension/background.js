/**
 * background.js — Extension Service Worker
 *
 * Handles:
 *  - Messages from popup to start/stop the bot
 *  - Persisting job_id to chrome.storage.session
 *  - Opening the transcript tab
 */

"use strict";

const API_BASE = "http://localhost:3000/api";

// ── Message Listener ──────────────────────────────────────────────────────────
chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (msg.type === "START_BOT") {
    handleStartBot(msg.meetUrl)
      .then((result) => sendResponse({ success: true, ...result }))
      .catch((err)  => sendResponse({ success: false, error: err.message }));
    return true; // keep port open for async response
  }

  if (msg.type === "GET_STATUS") {
    getStatus(msg.jobId)
      .then((result) => sendResponse({ success: true, ...result }))
      .catch((err)  => sendResponse({ success: false, error: err.message }));
    return true;
  }

  if (msg.type === "OPEN_TRANSCRIPT") {
    openTranscriptTab(msg.jobId);
    sendResponse({ success: true });
  }
});

// ── Start Bot ─────────────────────────────────────────────────────────────────
async function handleStartBot(meetUrl) {
  try {
    const response = await fetch(`${API_BASE}/start`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ meet_url: meetUrl }),
    });

    if (!response.ok) {
      const body = await response.text();
      throw new Error(`API error ${response.status}: ${body}`);
    }

    const data = await response.json();
    const jobId = data.job_id;

    // Persist jobId for the session
    await chrome.storage.session.set({ currentJobId: jobId, meetUrl });

    // Open transcript tab
    openTranscriptTab(jobId);

    return { jobId };
  } catch (err) {
    console.error("[MeetMind] Start bot failed:", err);
    throw err;
  }
}

// ── Status ────────────────────────────────────────────────────────────────────
async function getStatus(jobId) {
  const response = await fetch(`${API_BASE}/status/${jobId}`);
  if (!response.ok) throw new Error(`Status check failed: ${response.status}`);
  return response.json();
}

// ── Transcript Tab ────────────────────────────────────────────────────────────
function openTranscriptTab(jobId) {
  const url = chrome.runtime.getURL(`transcript.html?job_id=${encodeURIComponent(jobId)}`);
  chrome.tabs.create({ url, active: true });
}
