"""Choose a usable snapshot without overwriting or relabelling the full catalog."""
from datetime import datetime, timezone, timedelta
import json
from pathlib import Path


def read_payload(path):
    try:
        with open(path, encoding="utf-8-sig") as stream:
            payload = json.load(stream)
        if isinstance(payload, dict) and isinstance(payload.get("blocks"), list):
            if all(isinstance(b, dict) and isinstance(b.get("games"), list)
                   and all(isinstance(g, dict) for g in b["games"]) for b in payload["blocks"]):
                if any(b["games"] for b in payload["blocks"]):
                    return payload
    except (OSError, ValueError):
        pass
    return {}


def fresh(payload, now):
    try:
        stamp = datetime.fromisoformat(payload["generated_at"].replace("Z", "+00:00"))
        return timedelta(0) <= now - stamp <= timedelta(hours=36)
    except (KeyError, AttributeError, ValueError, TypeError):
        return False


def select_catalog(path, *, allow_stale=False, now=None):
    now = now or datetime.now(timezone.utc)
    full = read_payload(path)
    if fresh(full, now):
        return full
    preview = read_payload(Path(path).with_name("games_preview.json"))
    coverage = preview.get("coverage")
    if (isinstance(coverage, dict) and coverage.get("complete_catalog") is False
            and coverage.get("status") == "preview" and fresh(preview, now)):
        # A preview is used only when no recent baseline can establish newness.
        for block in preview["blocks"]:
            for game in block["games"]:
                game["is_new"] = False
        return preview
    return (full or preview) if allow_stale else {}
