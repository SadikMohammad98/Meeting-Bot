/**
 * main.js - Bot service entry point
 * Listens on Redis "jobs" queue and spawns a meeting bot per job.
 */

"use strict";

const { createClient } = require("redis");
const { runMeetBot }   = require("./meet");

const REDIS_URL = process.env.REDIS_URL || "redis://redis:6379";

async function main() {
  const client = createClient({ url: REDIS_URL });

  client.on("error", (err) => console.error("[Redis] Client error:", err));
  await client.connect();
  console.log("[Bot] Connected to Redis at", REDIS_URL);

  let currentBotController = null;

  // Process jobs with TRUE preemption (non-blocking pop)
  while (true) {
    try {
      const result = await client.brPop("jobs", 0); 
      if (!result) continue;

      const job = JSON.parse(result.element);
      console.log("[Bot] Received new job request:", job.job_id);

      // 1. If a bot is currently active, kill it IMMEDIATELY
      if (currentBotController) {
        console.log("[Bot] Interrupting active session for job preemption...");
        try {
          await currentBotController.stop();
        } catch (e) {
          console.error("[Bot] Error during preemption:", e.message);
        }
        currentBotController = null;
      }

      // 2. Start the new bot in the background (do NOT await here)
      // This allows the loop to return to brPop and listen for the NEXT job
      runMeetBot(job, client, (controller) => {
        currentBotController = controller;
      }).then(() => {
        console.log("[Bot] Job finished naturally:", job.job_id);
      }).catch(err => {
        console.error("[Bot] Job error:", job.job_id, err.message);
      }).finally(() => {
        // Only clear if we are still the active bot
        if (currentBotController && currentBotController.jobId === job.job_id) {
          currentBotController = null;
        }
      });

    } catch (err) {
      console.error("[Bot] Global loop error:", err.message);
      await new Promise((r) => setTimeout(r, 2000));
    }
  }
}

main().catch((err) => {
  console.error("[Bot] Startup failed:", err);
  process.exit(1);
});
