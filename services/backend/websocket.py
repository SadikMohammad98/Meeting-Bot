"""
websocket.py — Shared WebSocket connection manager

Provides ConnectionManager for broadcasting transcript events
to all clients subscribed to a specific job_id channel.
This is imported by main.py so it can also be used standalone.
"""

import asyncio
import logging
from typing import Dict, Set

from fastapi import WebSocket

log = logging.getLogger("ws_manager")


class ConnectionManager:
    """
    Thread-safe per-job WebSocket fan-out broadcaster.

    Usage:
        manager = ConnectionManager()
        await manager.connect(job_id, websocket)
        await manager.broadcast(job_id, message)
        manager.disconnect(job_id, websocket)
    """

    def __init__(self):
        # job_id → set of active WebSocket connections
        self._connections: Dict[str, Set[WebSocket]] = {}
        self._lock = asyncio.Lock()

    async def connect(self, job_id: str, ws: WebSocket) -> None:
        await ws.accept()
        async with self._lock:
            if job_id not in self._connections:
                self._connections[job_id] = set()
            self._connections[job_id].add(ws)
        log.info(f"[WS] Client connected to job {job_id}. "
                 f"Total: {len(self._connections[job_id])}")

    def disconnect(self, job_id: str, ws: WebSocket) -> None:
        bucket = self._connections.get(job_id)
        if bucket:
            bucket.discard(ws)
            log.info(f"[WS] Client disconnected from job {job_id}. "
                     f"Remaining: {len(bucket)}")

    async def broadcast(self, job_id: str, message: str) -> None:
        """Send a text message to all clients subscribed to job_id."""
        bucket = self._connections.get(job_id, set())
        if not bucket:
            return
        dead: Set[WebSocket] = set()
        for ws in list(bucket):
            try:
                await ws.send_text(message)
            except Exception as e:
                log.warning(f"[WS] Failed to send to client: {e}")
                dead.add(ws)
        bucket -= dead

    async def broadcast_all(self, message: str) -> None:
        """Send a text message to every connected client (all job channels)."""
        for job_id in list(self._connections.keys()):
            await self.broadcast(job_id, message)

    def client_count(self, job_id: str) -> int:
        return len(self._connections.get(job_id, set()))

    def all_job_ids(self):
        return list(self._connections.keys())


# Singleton instance shared across the application
manager = ConnectionManager()
