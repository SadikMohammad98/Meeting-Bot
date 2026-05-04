"""
transcriber.py — Faster-Whisper wrapper

Converts raw PCM bytes (s16le, 16 kHz, mono) → list of segment dicts:
  [{"start": 0.0, "end": 2.1, "text": "Hello world", "speaker": "Speaker"}]

Speaker diarization is optional (requires pyannote.audio + HF_TOKEN env var).
"""

import io
import logging
import os
import time
from typing import List, Dict, Any

import numpy as np
from faster_whisper import WhisperModel

log = logging.getLogger("transcriber")

HF_TOKEN         = os.getenv("HF_TOKEN", "")
COMPUTE_TYPE     = os.getenv("WHISPER_COMPUTE_TYPE", "int8")
DEVICE           = os.getenv("WHISPER_DEVICE", "cpu")
SAMPLE_RATE      = 16000   # Hz — must match FFmpeg output
BYTES_PER_SAMPLE = 2       # int16


class Transcriber:
    """
    Thread-safe transcription engine.
    Call transcribe_chunk(raw_pcm_bytes) from a thread-pool executor.
    """

    def __init__(self, model_size: str = "base"):
        log.info(f"Loading Whisper model '{model_size}' on {DEVICE} ({COMPUTE_TYPE})...")
        t0 = time.time()
        self._model = WhisperModel(
            model_size,
            device=DEVICE,
            compute_type=COMPUTE_TYPE,
            # Download model to a writable cache dir inside the container
            download_root="/tmp/whisper-models",
        )
        log.info(f"Whisper model loaded in {time.time() - t0:.1f}s")

        self._diarizer = None
        if HF_TOKEN:
            self._diarizer = self._load_diarizer()

    # ── Public API ─────────────────────────────────────────────────────────────

    def transcribe_chunk(self, raw_bytes: bytes) -> List[Dict[str, Any]]:
        """
        Transcribe a chunk of raw PCM audio.

        Args:
            raw_bytes: Raw signed-16-bit little-endian PCM at 16 kHz mono.

        Returns:
            List of segment dicts: {start, end, text, speaker}
        """
        if len(raw_bytes) < BYTES_PER_SAMPLE * SAMPLE_RATE * 0.5:
            # Less than 0.5 s — skip to avoid noise
            log.debug("Chunk too short (%d bytes) — skipping", len(raw_bytes))
            return []

        audio_np = self._bytes_to_float32(raw_bytes)

        if self._is_silence(audio_np):
            log.debug("Detected silence — skipping chunk")
            return []

        # Transcribe
        try:
            segments_gen, info = self._model.transcribe(
                audio_np,
                language="en",          # Force English for better accuracy
                beam_size=5,
                vad_filter=True,        # skip silent regions
                vad_parameters={"min_silence_duration_ms": 300},
            )
            segments = list(segments_gen)
        except Exception as e:
            log.error(f"Whisper transcription failed: {e}")
            return []

        if not segments:
            return []

        results = []

        if self._diarizer:
            results = self._diarize_segments(audio_np, segments)
        else:
            for seg in segments:
                text = seg.text.strip()
                if text:
                    results.append({
                        "start":   round(seg.start, 2),
                        "end":     round(seg.end,   2),
                        "text":    text,
                        "speaker": "Speaker",
                    })

        log.info(f"Transcribed {len(results)} segment(s)")
        return results

    # ── Private helpers ────────────────────────────────────────────────────────

    @staticmethod
    def _bytes_to_float32(raw: bytes) -> np.ndarray:
        """Convert s16le bytes → float32 array in [-1, 1]."""
        audio_int16 = np.frombuffer(raw, dtype=np.int16)
        return audio_int16.astype(np.float32) / 32768.0

    @staticmethod
    def _is_silence(audio: np.ndarray, threshold: float = 0.005) -> bool:
        """True when the RMS energy is below threshold (silent/noise floor)."""
        rms = float(np.sqrt(np.mean(audio ** 2)))
        return rms < threshold

    def _load_diarizer(self):
        try:
            from pyannote.audio import Pipeline
            log.info("Loading pyannote speaker diarization pipeline...")
            pipeline = Pipeline.from_pretrained(
                "pyannote/speaker-diarization-3.1",
                use_auth_token=HF_TOKEN,
            )
            log.info("Diarization pipeline loaded.")
            return pipeline
        except Exception as e:
            log.warning(f"Could not load diarization pipeline: {e}")
            return None

    def _diarize_segments(self, audio_np, segments) -> List[Dict[str, Any]]:
        """Assign speaker labels from pyannote diarization."""
        import torch
        try:
            waveform = torch.from_numpy(audio_np).unsqueeze(0)  # [1, T]
            diarization = self._diarizer(
                {"waveform": waveform, "sample_rate": SAMPLE_RATE}
            )

            results = []
            for seg in segments:
                text = seg.text.strip()
                if not text:
                    continue
                mid = (seg.start + seg.end) / 2
                speaker = "Unknown"
                for turn, _, label in diarization.itertracks(yield_label=True):
                    if turn.start <= mid <= turn.end:
                        speaker = label
                        break
                results.append({
                    "start":   round(seg.start, 2),
                    "end":     round(seg.end,   2),
                    "text":    text,
                    "speaker": speaker,
                })
            return results
        except Exception as e:
            log.error(f"Diarization failed: {e} — falling back to no speaker labels")
            return [
                {
                    "start":   round(s.start, 2),
                    "end":     round(s.end,   2),
                    "text":    s.text.strip(),
                    "speaker": "Speaker",
                }
                for s in segments if s.text.strip()
            ]
