# ─────────────────────────────────────────────
# Bot Service — Node.js + Playwright + PulseAudio
# ─────────────────────────────────────────────
FROM node:20-bookworm-slim

# Install ONLY the packages not covered by playwright's --with-deps.
# --fix-missing guards against transient mirror hash mismatches (e.g. libplacebo).
# All Chromium/browser native deps are handled by `playwright install --with-deps`.
RUN apt-get update && \
    apt-get install -y --no-install-recommends --fix-missing \
        xvfb \
        x11-utils \
        pulseaudio \
        pulseaudio-utils \
        ffmpeg \
        ca-certificates \
        curl \
        sudo \
        dbus \
        dbus-x11 \
    && dbus-uuidgen > /etc/machine-id \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Copy package files first (better layer caching)
COPY package.json ./

# Install Node dependencies
RUN npm install --omit=dev

# Install Playwright + Chromium browser binary
ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright
RUN npx playwright install chromium --with-deps

# Copy application code
COPY main.js meet.js audio.js start.sh ./

# Setup non-root user for audio/video
RUN useradd -m -G audio,video botuser && \
    mkdir -p /tmp/chrome-profile && \
    chown -R botuser:botuser /app /tmp/chrome-profile /ms-playwright

# Ensure start.sh is executable
RUN chmod +x start.sh

# Switch to non-root user
USER botuser

# Environment
ENV DISPLAY=:100
ENV BOT_NAME="AI Notetaker"
ENV NODE_ENV=production

CMD ["bash", "start.sh"]
