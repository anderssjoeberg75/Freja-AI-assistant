"""Shared bounded alert queue & cooldown tracker for background network monitors.

Fixes:
  - #187.3: Keep queued alerts until delivery is confirmed via heartbeat acks, and allow
    multiple open HUD tabs (`client_id`) to each receive and acknowledge alerts independently.
  - #187.4: Prune expired cooldown entries and bound `_seen` to `MAX_SEEN_ALERTS` so port
    scans from thousands of source IPs cannot grow memory unboundedly.
"""

from __future__ import annotations

import time
from typing import Any, Dict, Iterable, List, Optional

ALERT_COOLDOWN_SECONDS = 1800  # 30 min per unique finding key
MAX_PENDING_ALERTS = 50
MAX_SEEN_ALERTS = 1000
ACK_RETENTION_SECONDS = 60.0  # keep acked alerts briefly so other open HUD tabs still receive them


class MonitorAlertStore:
    """In-memory alert queue and cooldown tracker shared by pfSense & UniFi monitors."""

    def __init__(
        self,
        prefix: str,
        *,
        cooldown_seconds: float = ALERT_COOLDOWN_SECONDS,
        max_pending: int = MAX_PENDING_ALERTS,
        max_seen: int = MAX_SEEN_ALERTS,
        ack_retention_seconds: float = ACK_RETENTION_SECONDS,
    ) -> None:
        self._prefix = prefix
        self.cooldown_seconds = cooldown_seconds
        self.max_pending = max_pending
        self.max_seen = max_seen
        self.ack_retention_seconds = ack_retention_seconds
        self._pending: List[Dict[str, Any]] = []
        self._seen: Dict[str, float] = {}
        self._seq: int = 0
        self._enqueued_at: Dict[str, float] = {}
        self._acked_by: Dict[str, set[str]] = {}
        self._first_acked_at: Dict[str, float] = {}

    def clear(self) -> None:
        self._pending.clear()
        self._seen.clear()
        self._enqueued_at.clear()
        self._acked_by.clear()
        self._first_acked_at.clear()
        self._seq = 0

    def prune_seen(self, now: Optional[float] = None) -> None:
        """Drop expired cooldown keys and enforce the max_seen cap (oldest evicted first)."""
        now = time.monotonic() if now is None else now
        expired = [k for k, ts in self._seen.items() if (now - ts) >= self.cooldown_seconds]
        for k in expired:
            self._seen.pop(k, None)
        if len(self._seen) > self.max_seen:
            overflow = len(self._seen) - self.max_seen
            oldest = sorted(self._seen.items(), key=lambda kv: kv[1])[:overflow]
            for k, _ in oldest:
                self._seen.pop(k, None)

    def should_emit(self, finding_id: str, now: Optional[float] = None) -> bool:
        """Return True if finding_id is outside cooldown, recording its timestamp."""
        now = time.monotonic() if now is None else now
        self.prune_seen(now)
        last = self._seen.get(finding_id)
        if last is not None and (now - last) < self.cooldown_seconds:
            return False
        self._seen[finding_id] = now
        self.prune_seen(now)
        return True

    def _drop_meta(self, delivery_id: str) -> None:
        self._enqueued_at.pop(delivery_id, None)
        self._acked_by.pop(delivery_id, None)
        self._first_acked_at.pop(delivery_id, None)

    def enqueue(self, alert: Dict[str, Any], now: Optional[float] = None) -> Dict[str, Any]:
        now = time.monotonic() if now is None else now
        self._seq += 1
        entry = dict(alert)
        did = str(entry.get("delivery_id") or f"{self._prefix}:{self._seq}")
        entry["delivery_id"] = did
        self._pending.append(entry)
        self._enqueued_at[did] = now
        self._acked_by[did] = set()
        if len(self._pending) > self.max_pending:
            overflow = len(self._pending) - self.max_pending
            removed = self._pending[:overflow]
            del self._pending[:overflow]
            for item in removed:
                self._drop_meta(str(item.get("delivery_id") or ""))
        return entry

    def pop_pending(self) -> List[Dict[str, Any]]:
        """Destructively drain all pending alerts (retained for legacy callers/tests)."""
        alerts = [dict(a) for a in self._pending]
        self._pending.clear()
        self._enqueued_at.clear()
        self._acked_by.clear()
        self._first_acked_at.clear()
        return alerts

    def get_pending_for_client(
        self,
        client_id: Optional[str] = None,
        ack_ids: Iterable[str] = (),
        now: Optional[float] = None,
    ) -> List[Dict[str, Any]]:
        """Process delivery acknowledgements and return unacked alerts for this client."""
        now = time.monotonic() if now is None else now
        cid = str(client_id or "").strip()
        ack_set = {str(x).strip() for x in (ack_ids or ()) if str(x).strip()}

        if ack_set:
            if cid:
                for item in self._pending:
                    did = str(item.get("delivery_id") or "")
                    aid = str(item.get("id") or "")
                    if did in ack_set or (aid and aid in ack_set):
                        self._acked_by.setdefault(did, set()).add(cid)
                        self._first_acked_at.setdefault(did, now)
            else:
                kept = []
                for item in self._pending:
                    did = str(item.get("delivery_id") or "")
                    aid = str(item.get("id") or "")
                    if did in ack_set or (aid and aid in ack_set):
                        self._drop_meta(did)
                    else:
                        kept.append(item)
                self._pending[:] = kept

        # Prune expired unacked alerts and acked alerts past the multi-tab retention window.
        kept = []
        for item in self._pending:
            did = str(item.get("delivery_id") or "")
            enq = self._enqueued_at.get(did, now)
            first_ack = self._first_acked_at.get(did)
            if (now - enq) >= self.cooldown_seconds:
                self._drop_meta(did)
                continue
            if first_ack is not None and (now - first_ack) >= self.ack_retention_seconds:
                self._drop_meta(did)
                continue
            kept.append(item)
        self._pending[:] = kept

        result = []
        for item in self._pending:
            did = str(item.get("delivery_id") or "")
            if cid and cid in self._acked_by.get(did, ()):
                continue
            result.append(dict(item))
        return result
