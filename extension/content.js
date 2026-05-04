/**
 * content.js — Content script injected into meet.google.com
 *
 * Passive observer — does not modify Meet UI.
 * Relays the current meeting URL back to the popup on demand.
 */

"use strict";

// Listen for requests from popup or background
chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (msg.type === "GET_MEET_URL") {
    sendResponse({ url: location.href });
  }
});
