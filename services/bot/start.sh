#!/bin/bash
# start.sh - Professional-grade startup for Xvfb and PulseAudio in Docker

# Setup Environment
export DISPLAY=:100
export XDG_RUNTIME_DIR=/tmp/runtime-root
mkdir -p $XDG_RUNTIME_DIR
chmod 700 $XDG_RUNTIME_DIR

echo "[start.sh] Cleaning up stale locks..."
rm -rf /tmp/.X*-lock /tmp/.X11-unix/X* /tmp/pulse-* /var/run/pulse/* || true
rm -f /tmp/chrome-profile/Singleton* || true
rm -rf /tmp/chrome-profile/.org.chromium.Chromium.* || true

# Start Xvfb
echo "[start.sh] Launching Xvfb on $DISPLAY..."
Xvfb $DISPLAY -screen 0 1280x720x24 -ac +extension GLX +render -noreset > /dev/null 2>&1 &
XVFB_PID=$!

# Wait for Xvfb socket
echo "[start.sh] Waiting for X server..."
for i in {1..10}; do
  if [ -S /tmp/.X11-unix/X${DISPLAY#:} ]; then
    echo "[start.sh] X server ready."
    break
  fi
  sleep 1
done

# Start PulseAudio correctly for non-root user via DBus
echo "[start.sh] Starting PulseAudio daemon..."
pulseaudio -k > /dev/null 2>&1 || true
dbus-launch pulseaudio --start --exit-idle-time=-1 --disallow-exit --disallow-module-loading=false || true

sleep 3

# Setup Virtual Speaker and Microphone
echo "[start.sh] Configuring PulseAudio virtual devices..."
for i in {1..10}; do
  # Create sink (speaker)
  if pactl load-module module-null-sink sink_name=virtual_speaker sink_properties=device.description="VirtualSpeaker" > /dev/null 2>&1; then
    # Create source (mic) by remapping the sink's monitor
    pactl load-module module-remap-source \
      master=virtual_speaker.monitor \
      source_name=virtual_mic \
      source_properties=device.description="VirtualMic" || true
    
    # Wait for devices to be visible in 'pactl list'
    if pactl list short sinks | grep -q "virtual_speaker"; then
      echo "[start.sh] Virtual devices created and verified."
      pactl set-default-sink virtual_speaker
      pactl set-default-source virtual_mic
      export PULSE_SINK=virtual_speaker
      export PULSE_SOURCE=virtual_mic
      break
    fi
  fi
  echo "[start.sh] Waiting for PulseAudio initialization (attempt $i/10)..."
  sleep 2
done

# Ensure Playwright has what it needs
if [ ! -d "/ms-playwright" ]; then
  echo "[start.sh] Installing Playwright browsers..."
  npx playwright install chromium --with-deps || true
fi

# RUN THE BOT
echo "[start.sh] Executing bot..."
node main.js

# Final Cleanup
kill $XVFB_PID 2>/dev/null || true
