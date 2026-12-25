"""Persist observable work and host-invoked delivery checks, not a background timer."""
from datetime import datetime, timezone
from pathlib import Path
import math

import model_pipeline as pipeline


def clock(now=None):
    return now if now is not None else datetime.now(timezone.utc)


def elapsed(now, value):
    return max(0, (now - datetime.fromisoformat(value)).total_seconds() / 60)


def data_token(root):
    folder = Path(root) / "raw" / "observations"
    return pipeline.object_digest({p.name: pipeline.digest(p)
                                   for p in sorted(folder.glob("*.jsonl"))})


def load_state(root, now):
    path = Path(root) / "raw" / "execution_state.json"
    if path.exists():
        return pipeline.read(path)
    return {"started_at": now.isoformat(), "phase": "core", "review_minutes": 30,
            "first_output_minutes": 60, "last_review_at": now.isoformat(),
            "last_data_progress_at": now.isoformat(), "data_token": data_token(root),
            "blocker": None, "latest_artifact": None, "latest_checked_artifact": None,
            "latest_usable_artifact": None}


def inspect(root, state, now):
    notices = []
    usable = state.get("latest_usable_artifact")
    no_output = not usable or not Path(usable["workbook"]).is_file() or pipeline.digest(usable["workbook"]) != usable["sha256"]
    if no_output and elapsed(now, state["started_at"]) >= state["first_output_minutes"]:
        notices.append("No usable workbook at the first-output checkpoint: prioritize ready statements, build a checkpoint or report the concrete blocker")
    if elapsed(now, state["last_data_progress_at"]) >= state["review_minutes"]:
        notices.append("No observed data/artifact change: change the stalled route or report its blocker; do not expand incidental research")
    latest = state.get("latest_artifact")
    integrity = None
    if latest:
        path = Path(latest["workbook"])
        integrity = path.is_file() and pipeline.digest(path) == latest["sha256"]
        if not integrity:
            notices.append("Recorded workbook is missing or changed; its old checked status is not current")
    return {**state, "elapsed_minutes": round(elapsed(now, state["started_at"]), 2),
            "review_due": elapsed(now, state["last_review_at"]) >= state["review_minutes"],
            "minutes_without_observed_progress": round(elapsed(now, state["last_data_progress_at"]), 2),
            "artifact_unchanged": integrity, "actions": notices,
            "timing_boundary": "Host invokes progress/status at completed chunks; these are scheduling targets, not a daemon or completion guarantee"}


def progress_status(root, now=None):
    now = clock(now)
    return inspect(root, load_state(root, now), now)


def progress(root, phase=None, blocker=None, review_minutes=None, first_output_minutes=None, now=None):
    root, now = Path(root), clock(now)
    state = load_state(root, now)
    for key, value in (("review_minutes", review_minutes), ("first_output_minutes", first_output_minutes)):
        if value is not None:
            pipeline.require(isinstance(value, (int, float)) and not isinstance(value, bool)
                             and math.isfinite(value) and value > 0, f"{key} must be positive and finite")
            state[key] = value
    if phase is not None:
        pipeline.require(phase in {"core", "supporting", "final"}, "Unknown execution phase")
        state["phase"] = phase
    if blocker is not None:
        state["blocker"] = blocker.strip() or None
    token = data_token(root)
    if token != state["data_token"]:
        state.update(data_token=token, last_data_progress_at=now.isoformat())
    result = inspect(root, state, now)
    state["last_review_at"] = now.isoformat()
    pipeline.write(root / "raw" / "execution_state.json", state)
    return result


def record_artifact(root, result, now=None):
    root, now = Path(root).resolve(), clock(now)
    if "workbook" in result and not result["workbook"]:
        return  # Failed generation may leave partial bytes; never register them.
    path = Path(result.get("workbook") or Path(result["run"]) / "model.xlsx").resolve()
    if not path.is_file():
        return
    pipeline.require(path.is_relative_to(root / "outputs"), "Only this workspace's saved outputs can be recorded")
    state = load_state(root, now)
    item = {"workbook": str(path), "sha256": pipeline.digest(path), "at": now.isoformat(),
            "phase": result.get("phase", "final"), "status": result["status"]}
    previous = state.get("latest_artifact")
    if not previous or previous["sha256"] != item["sha256"]:
        state["last_data_progress_at"] = now.isoformat()
    state["latest_artifact"] = item
    state["phase"] = item["phase"]
    state.setdefault("first_workbook_at", now.isoformat())
    if item["status"] in {"working_checked", "verified_draft"}:
        state["latest_checked_artifact"] = item
    if item["status"] in {"working_checked", "working_limited", "verified_draft", "draft_limited", "draft_blocked"}:
        state["latest_usable_artifact"] = item
    state["data_token"] = data_token(root)
    pipeline.write(root / "raw" / "execution_state.json", state)
