/**
 * popup.js — Extension popup controller
 *
 * Handles:
 *  - Auto-fill URL from active tab if on meet.google.com
 *  - Start Bot button → message to background.js → API call
 *  - Status polling
 *  - Open Transcript / Stop Bot secondary actions
 */

"use strict";

// ── DOM refs ─────────────────────────────────────────────────────────────────
const meetUrlInput      = document.getElementById("meetUrl");
const startBtn          = document.getElementById("startBtn");
const statusDot         = document.getElementById("statusDot");
const statusText        = document.getElementById("statusText");
const secondaryActions  = document.getElementById("secondaryActions");
const openTranscriptBtn = document.getElementById("openTranscriptBtn");
const jobCard           = document.getElementById("jobCard");
const jobIdDisplay      = document.getElementById("jobIdDisplay");
const jobStatusEl       = document.getElementById("jobStatus");
const errorBanner       = document.getElementById("errorBanner");

let currentJobId   = null;
let statusInterval = null;

// ── Init ──────────────────────────────────────────────────────────────────────
document.addEventListener("DOMContentLoaded", async () => {
  // Restore saved job from session
  const { currentJobId: savedJobId, meetUrl: savedUrl } =
    await chrome.storage.session.get(["currentJobId", "meetUrl"]);

  if (savedUrl) meetUrlInput.value = savedUrl;

  if (savedJobId) {
    currentJobId = savedJobId;
    showRunningState(savedJobId);
    startStatusPolling(savedJobId);
  }

  // Auto-fill URL from active tab
  try {
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    if (tab?.url?.startsWith("https://meet.google.com/")) {
      meetUrlInput.value = tab.url;
    }
  } catch (_) {}
});

// ── Start Bot ─────────────────────────────────────────────────────────────────
startBtn.addEventListener("click", async () => {
  const url = meetUrlInput.value.trim();

  if (!url || !url.startsWith("https://meet.google.com/")) {
    showError("Please enter a valid Google Meet URL (https://meet.google.com/...)");
    return;
  }

  hideError();
  setStatus("waiting", "Sending bot to meeting...");
  startBtn.disabled = true;
  startBtn.innerHTML = `<span style="width:14px;height:14px;border:2px solid rgba(255,255,255,.4);border-top-color:#fff;border-radius:50%;display:inline-block;animation:spin .6s linear infinite;"></span> Launching AI Notetaker...`;

  // Add spinner keyframe dynamically
  if (!document.getElementById("spin-style")) {
    const s = document.createElement("style");
    s.id = "spin-style";
    s.textContent = "@keyframes spin{to{transform:rotate(360deg)}}";
    document.head.appendChild(s);
  }

  const response = await chrome.runtime.sendMessage({
    type: "START_BOT",
    meetUrl: url,
  });

  if (response.success) {
    currentJobId = response.jobId;
    showRunningState(currentJobId);
    startStatusPolling(currentJobId);
    
    // Auto-open transcript tab immediately so the user doesn't see an empty page
    chrome.runtime.sendMessage({ type: "OPEN_TRANSCRIPT", jobId: currentJobId });
  } else {
    showError(`Failed to start bot: ${response.error || "Unknown error"}`);
    resetStartButton();
  }
});

// ── Open Transcript ───────────────────────────────────────────────────────────
openTranscriptBtn.addEventListener("click", () => {
  if (currentJobId) {
    chrome.runtime.sendMessage({ type: "OPEN_TRANSCRIPT", jobId: currentJobId });
  }
});

// ── Stop Bot ──────────────────────────────────────────────────────────────────
document.getElementById("stopBtn").addEventListener("click", async () => {
  if (statusInterval) clearInterval(statusInterval);
  await chrome.storage.session.remove(["currentJobId", "meetUrl"]);
  currentJobId = null;
  resetStartButton();
  setStatus("idle", "Ready — enter a meeting URL to begin");
  secondaryActions.style.display = "none";
  jobCard.classList.remove("visible");
});

// ── Helpers ───────────────────────────────────────────────────────────────────
function showRunningState(jobId) {
  jobIdDisplay.textContent = jobId;
  jobCard.classList.add("visible");
  secondaryActions.style.display = "flex";
  setStatus("live", "Bot is running — capturing audio...");
  startBtn.disabled = true;
  startBtn.innerHTML = `
    <svg width="16" height="16" viewBox="0 0 24 24" fill="currentColor"><path d="M8 5v14l11-7z"/></svg>
    Bot Running
  `;
}

function resetStartButton() {
  startBtn.disabled = false;
  startBtn.innerHTML = `
    <svg width="16" height="16" viewBox="0 0 24 24" fill="currentColor"><path d="M8 5v14l11-7z"/></svg>
    Start AI Notetaker
  `;
}

function setStatus(type, text) {
  statusDot.className = `status-dot ${type}`;
  statusText.textContent = text;
}

function showError(msg) {
  errorBanner.textContent = msg;
  errorBanner.classList.add("visible");
}

function hideError() {
  errorBanner.classList.remove("visible");
}

function startStatusPolling(jobId) {
  if (statusInterval) clearInterval(statusInterval);
  statusInterval = setInterval(async () => {
    try {
      const res = await chrome.runtime.sendMessage({ type: "GET_STATUS", jobId });
      if (res?.success && res.status) {
        jobStatusEl.textContent = res.status;
        const statusMap = {
          queued:    ["waiting", "Bot queued — waiting for container..."],
          recording: ["live",    "Bot is recording — live transcript active"],
          done:      ["idle",    "Meeting ended — transcript complete"],
        };
        const [dot, text] = statusMap[res.status] || ["live", `Status: ${res.status}`];
        setStatus(dot, text);
      }
    } catch (_) {}
  }, 4000);
}
