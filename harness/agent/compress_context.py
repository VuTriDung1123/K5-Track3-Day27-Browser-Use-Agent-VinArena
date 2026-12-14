"""Mô-đun [5] — Nén & tổ chức ngữ cảnh gửi cho LLM ở mỗi bước (`harness/agent/compress_context.py`)."""
from __future__ import annotations

import json
import re
from typing import Any, Mapping

from harness.runtime.types import Snapshot, StepContext

_MAX_PROMPT_CHARS = 60_000
_MAX_TRIED_LOG_ITEMS = 6
_MAX_HISTORY_LINES = 8
_TRIED_KEEP_KEYS = (
    "step",
    "room",
    "action_type",
    "name",
    "region",
    "gate_verdict",
    "ok",
    "error_code",
    "detail",
)

_TAG_BLOCK_RE = re.compile(
    r"<(delegation|progress_log|verified_facts|unverified_hypotheses|route_and_tools|room_context|current_snapshot)>\n(.*?)\n</\1>",
    re.DOTALL,
)
_MULTI_BLANK_RE = re.compile(r"\n{3,}")
_TRAILING_WS_RE = re.compile(r"[ \t]+\n")


def _compact_json(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), default=str)


def _compact_json_block(body: str) -> str:
    try:
        parsed = json.loads(body)
    except Exception:  # noqa: BLE001
        return body.strip()
    return _compact_json(parsed)


def _compact_progress_log(body: str) -> str:
    try:
        parsed = json.loads(body)
    except Exception:  # noqa: BLE001
        return body.strip()
    if not isinstance(parsed, dict):
        return _compact_json(parsed)
    out: dict[str, Any] = {
        "rooms_completed": parsed.get("rooms_completed") or [],
        "page_events": parsed.get("page_events") or {},
    }
    tried = parsed.get("tried_actions_log")
    if isinstance(tried, list):
        total = len(tried)
        recent = tried[-_MAX_TRIED_LOG_ITEMS:]
        compact_recent: list[dict[str, Any]] = []
        for entry in recent:
            if isinstance(entry, dict):
                compact_recent.append({k: entry[k] for k in _TRIED_KEEP_KEYS if k in entry and entry[k] not in ("", None)})
            else:
                compact_recent.append({"item": str(entry)})
        if total > _MAX_TRIED_LOG_ITEMS:
            out["tried_actions_omitted"] = total - _MAX_TRIED_LOG_ITEMS
        out["tried_actions_log"] = compact_recent
    return _compact_json(out)


def _compact_unverified(body: str) -> str:
    lines = body.splitlines()
    if not lines:
        return body.strip()
    first_line = lines[0].strip()
    rest = "\n".join(lines[1:]).strip()
    if rest:
        try:
            parsed = json.loads(rest)
            return f"{first_line}\n{_compact_json(parsed)}"
        except Exception:  # noqa: BLE001
            pass
    return _compact_json_block(body)


def _compact_room_context(body: str) -> str:
    marker = "Lịch sử hành động gần nhất trong phòng:\n"
    if marker in body:
        head, tail = body.split(marker, 1)
        hist_lines = [ln.strip() for ln in tail.splitlines() if ln.strip()]
        if len(hist_lines) > _MAX_HISTORY_LINES:
            omitted = len(hist_lines) - _MAX_HISTORY_LINES
            hist_lines = [f"(... bỏ qua {omitted} dòng cũ hơn ...)"] + hist_lines[-_MAX_HISTORY_LINES:]
        body = f"{head.rstrip()}\n{marker}" + "\n".join(hist_lines)
    body = _TRAILING_WS_RE.sub("\n", body)
    return _MULTI_BLANK_RE.sub("\n\n", body).strip()


def _compact_snapshot(body: str) -> str:
    refs_marker = "\ninteractive_refs:\n"
    if refs_marker in body:
        head, refs_raw = body.split(refs_marker, 1)
        try:
            refs_obj = json.loads(refs_raw)
            if isinstance(refs_obj, list):
                refs_lines = "\n".join(_compact_json(r) for r in refs_obj)
                refs_compact = f"[\n{refs_lines}\n]" if refs_lines else "[]"
            else:
                refs_compact = _compact_json(refs_obj)
        except Exception:  # noqa: BLE001
            refs_compact = refs_raw.strip()
        head = _TRAILING_WS_RE.sub("\n", head)
        head = _MULTI_BLANK_RE.sub("\n\n", head).strip()
        return f"{head}{refs_marker}{refs_compact}"
    cleaned = _TRAILING_WS_RE.sub("\n", body)
    return _MULTI_BLANK_RE.sub("\n\n", cleaned).strip()


def _compress_block(match: re.Match[str]) -> str:
    tag = match.group(1)
    body = match.group(2)
    if tag in ("delegation", "verified_facts", "route_and_tools"):
        new_body = _compact_json_block(body)
    elif tag == "progress_log":
        new_body = _compact_progress_log(body)
    elif tag == "unverified_hypotheses":
        new_body = _compact_unverified(body)
    elif tag == "room_context":
        new_body = _compact_room_context(body)
    elif tag == "current_snapshot":
        new_body = _compact_snapshot(body)
    else:
        new_body = body.strip()
    return f"<{tag}>\n{new_body}\n</{tag}>"


def compress_context(
    snapshot: Snapshot,
    route: Mapping[str, Any],
    ctx: StepContext,
    default_prompt: str,
) -> str:
    """Nén `default_prompt` bằng cách bỏ khoảng trắng thừa của JSON và cắt lịch sử cũ,
    nhưng giữ nguyên trọn vẹn `<delegation>`, `<verified_facts>`, `<unverified_hypotheses>`,
    `refs`, `alerts`, `statuses` và văn bản quan sát hiện tại.
    """
    _ = (snapshot, route, ctx)
    if not isinstance(default_prompt, str) or not default_prompt.strip():
        return str(default_prompt or "")

    compressed = _TAG_BLOCK_RE.sub(_compress_block, default_prompt)
    compressed = _TRAILING_WS_RE.sub("\n", compressed)
    compressed = _MULTI_BLANK_RE.sub("\n\n", compressed).strip()

    if not compressed or len(compressed) > len(default_prompt):
        compressed = default_prompt
    if len(compressed) > _MAX_PROMPT_CHARS:
        compressed = compressed[:_MAX_PROMPT_CHARS]
    return compressed
