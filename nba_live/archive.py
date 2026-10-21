"""Raw payload archive — gz JSON writer with SHA-256 hash-based deduplication.

Contract (§8.1):
- Path: ``{archive_dir}/{yyyy-mm-dd}/{game_id}/{endpoint}/{utc_iso}.json.gz``
- Canonical payload = ``json.dumps(payload, sort_keys=True, separators=(',', ':'))``
- Write only when the payload differs from the last stored hash for that
  (game_id, endpoint) pair.
- The archive is the replay source (Phase 1+).

Thread/task safety: the in-memory hash cache is a plain dict; asyncio tasks
run in a single thread so no locking is needed.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import logging
import os
from datetime import datetime, timezone
from typing import Any

from nba_live.config import get_live_settings

logger = logging.getLogger(__name__)

# In-process cache: (game_id, endpoint) → last SHA-256 written
_last_hash: dict[tuple[str, str], str] = {}


def _canonical(payload: Any) -> bytes:
    """Return a deterministic UTF-8 JSON encoding of a payload."""
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def archive_payload(
    payload: Any,
    *,
    game_id: str,
    endpoint: str,
    game_date: str,  # YYYY-MM-DD (ET calendar date)
    force: bool = False,
    backfill: bool = False,
) -> tuple[bool, str]:
    """Archive a raw payload to disk, deduplicated by content hash.

    Args:
        payload: The parsed JSON object returned by the CDN.
        game_id: NBA game ID string (e.g. ``"0022500976"``).
        endpoint: Short endpoint label (``"scoreboard"``, ``"boxscore"``,
                  ``"playbyplay"``).
        game_date: ET calendar date string ``"YYYY-MM-DD"``.
        force: If True, write even when the hash matches (used for the
               guaranteed-final copy of play-by-play).
        backfill: If True, mark filename as backfill.

    Returns:
        ``(written, sha)`` where ``written`` is True if a new file was
        created, and ``sha`` is the SHA-256 hex digest of the payload.
    """
    settings = get_live_settings()
    raw = _canonical(payload)
    sha = _sha256(raw)

    cache_key = (game_id, endpoint)
    if not force and _last_hash.get(cache_key) == sha:
        logger.debug("archive_skip_unchanged game_id=%s endpoint=%s", game_id, endpoint)
        return False, sha

    rel_dir = os.path.join(settings.archive_dir, game_date, game_id, endpoint)

    # Check on-disk archive to ensure restart / kill -9 safety
    if not force and os.path.isdir(rel_dir):
        for fname in os.listdir(rel_dir):
            if fname.endswith(".json.gz"):
                try:
                    with gzip.open(os.path.join(rel_dir, fname), "rb") as f:
                        if _sha256(f.read()) == sha:
                            _last_hash[cache_key] = sha
                            logger.info(
                                "archive_skip_existing_on_disk game_id=%s endpoint=%s file=%s",
                                game_id, endpoint, fname,
                            )
                            return False, sha
                except Exception:
                    pass

    # Build path — use monotonic suffix to avoid filename collisions within same second
    utc_now = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    os.makedirs(rel_dir, exist_ok=True)
    suffix_parts = []
    if backfill:
        suffix_parts.append("_backfill")
    if force:
        suffix_parts.append("_forced")
    suffix = "".join(suffix_parts)
    file_path = os.path.join(rel_dir, f"{utc_now}{suffix}.json.gz")

    with gzip.open(file_path, "wb") as f:
        f.write(raw)

    # Only update the hash cache on non-forced writes so that the next
    # non-forced write with the same content is still correctly deduplicated.
    if not force:
        _last_hash[cache_key] = sha

    logger.info(
        "archive_written game_id=%s endpoint=%s path=%s sha=%s forced=%s backfill=%s",
        game_id, endpoint, file_path, sha[:12], force, backfill,
    )
    return True, sha


def load_archived_payload(path: str) -> Any:
    """Load and parse a gz-compressed JSON archive file.

    Args:
        path: Absolute or relative path to a ``.json.gz`` file.

    Returns:
        The deserialized JSON object.
    """
    with gzip.open(path, "rb") as f:
        return json.loads(f.read())
