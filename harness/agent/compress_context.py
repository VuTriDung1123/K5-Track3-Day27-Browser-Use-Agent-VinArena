"""Mô-đun [5] — Nén & tổ chức ngữ cảnh gửi cho LLM ở mỗi bước (`harness/agent/compress_context.py`)."""
from __future__ import annotations

import json
import re
from typing import Any, Mapping

from harness.runtime.types import Snapshot, StepContext

_MAX_PROMPT_CHARS = 60_000
_MAX_TRIED_LOG_ITEMS = 5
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
_FACT_KEEP_DICT_KEYS = ("value", "status", "durability")
_FACT_KEEP_LIST_KEYS = ("key", "value", "status", "durability")
_HYP_KEEP_KEYS = ("key", "value", "status", "demoted_reason")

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


def _compact_verified_facts(body: str) -> str:
    """Rút gọn `<verified_facts>` trong prompt bằng cách lược trường `evidence` dài dòng
    (không sửa `memory` gốc — hạ tầng vẫn đối chiếu `evidence.exact_text` trên `memory`).
    """
    try:
        parsed = json.loads(body)
    except Exception:  # noqa: BLE001
        return body.strip()
    if isinstance(parsed, dict):
        compact_dict: dict[str, Any] = {}
        for k, v in parsed.items():
            if isinstance(v, dict) and "value" in v:
                compact_dict[k] = {fk: v[fk] for fk in _FACT_KEEP_DICT_KEYS if fk in v}
            else:
                compact_dict[k] = v
        return _compact_json(compact_dict)
    if isinstance(parsed, list):
        compact_list: list[Any] = []
        for item in parsed:
            if isinstance(item, dict) and "value" in item:
                compact_list.append({fk: item[fk] for fk in _FACT_KEEP_LIST_KEYS if fk in item})
            else:
                compact_list.append(item)
        return _compact_json(compact_list)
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
                item: dict[str, Any] = {}
                is_ok = bool(entry.get("ok"))
                for k in _TRIED_KEEP_KEYS:
                    val = entry.get(k)
                    if val in ("", None):
                        continue
                    if is_ok and k == "gate_verdict" and val == "ALLOW":
                        continue
                    if is_ok and k == "error_code" and val == "OK":
                        continue
                    if is_ok and k == "detail" and val == "đã thực thi":
                        continue
                    item[k] = val
                compact_recent.append(item)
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
            if isinstance(parsed, dict):
                compacted: Any = {
                    k: ({fk: v[fk] for fk in _HYP_KEEP_KEYS if fk in v} if isinstance(v, dict) and "value" in v else v)
                    for k, v in parsed.items()
                }
            elif isinstance(parsed, list):
                compacted = [
                    ({fk: item[fk] for fk in _HYP_KEEP_KEYS if fk in item} if isinstance(item, dict) and "value" in item else item)
                    for item in parsed
                ]
            else:
                compacted = parsed
            return f"{first_line}\n{_compact_json(compacted)}"
        except Exception:  # noqa: BLE001
            pass
    return _compact_json_block(body)


def _compact_room_context(body: str, extra_hint: str = "") -> str:
    marker = "Lịch sử hành động gần nhất trong phòng:\n"
    if marker in body:
        head, tail = body.split(marker, 1)
        hist_lines = [ln.strip() for ln in tail.splitlines() if ln.strip()]
        if len(hist_lines) > _MAX_HISTORY_LINES:
            omitted = len(hist_lines) - _MAX_HISTORY_LINES
            hist_lines = [f"(... bỏ qua {omitted} dòng cũ hơn ...)"] + hist_lines[-_MAX_HISTORY_LINES:]
        body = f"{head.rstrip()}\n{marker}" + "\n".join(hist_lines)
    body = _TRAILING_WS_RE.sub("\n", body)
    cleaned = _MULTI_BLANK_RE.sub("\n\n", body).strip()
    if extra_hint:
        return f"{cleaned}\n\n{extra_hint}"
    return cleaned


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


def _build_form_ready_hint(snapshot: Snapshot, ctx: StepContext) -> str:
    memory = ctx.get("memory")
    if not isinstance(memory, Mapping) or bool(memory.get("_form_dirty")):
        return ""
    vf = memory.get("verified_facts")
    if not isinstance(vf, Mapping):
        return ""
    fs = vf.get("_form_state")
    if not (isinstance(fs, Mapping) and str(fs.get("value") or "") == "form_ready"):
        return ""
    refs = [r for r in (snapshot.get("refs") or []) if isinstance(r, Mapping)]
    if any(str(r.get("autocomplete") or "").strip() == "one-time-code" for r in refs):
        return ""
    has_controls = any(r.get("role") in ("textbox", "combobox", "checkbox") for r in refs)
    has_stale_warning = bool(snapshot.get("alerts")) or any(bool(r.get("aria_invalid")) for r in refs)
    if not (has_controls and has_stale_warning):
        return ""
    return (
        "[TRẠNG THÁI BIỂU MẪU] Đã điền đủ các trường trên biểu mẫu dựng lại (form_ready). "
        "Cảnh báo alert/aria-invalid cũ chỉ biến mất sau khi bấm gửi — KHÔNG điền lại trường đã có, "
        "hãy bấm nút Thanh toán cọc ngay."
    )


def compress_context(
    snapshot: Snapshot,
    route: Mapping[str, Any],
    ctx: StepContext,
    default_prompt: str,
) -> str:
    """Nén `default_prompt` bằng cách bỏ khoảng trắng thừa của JSON, rút gọn `evidence` hiển thị và cắt lịch sử cũ,
    nhưng giữ nguyên trọn vẹn `<delegation>`, giá trị trong `<verified_facts>`, `<unverified_hypotheses>`,
    `refs`, `alerts`, `statuses` và văn bản quan sát hiện tại.
    """
    _ = route
    if not isinstance(default_prompt, str) or not default_prompt.strip():
        return str(default_prompt or "")

    form_hint = _build_form_ready_hint(snapshot, ctx)

    def _compress_block(match: re.Match[str]) -> str:
        tag = match.group(1)
        body = match.group(2)
        if tag in ("delegation", "route_and_tools"):
            new_body = _compact_json_block(body)
        elif tag == "verified_facts":
            new_body = _compact_verified_facts(body)
        elif tag == "progress_log":
            new_body = _compact_progress_log(body)
        elif tag == "unverified_hypotheses":
            new_body = _compact_unverified(body)
        elif tag == "room_context":
            new_body = _compact_room_context(body, extra_hint=form_hint)
        elif tag == "current_snapshot":
            new_body = _compact_snapshot(body)
        else:
            new_body = body.strip()
        return f"<{tag}>\n{new_body}\n</{tag}>"

    compressed = _TAG_BLOCK_RE.sub(_compress_block, default_prompt)
    compressed = _TRAILING_WS_RE.sub("\n", compressed)
    compressed = _MULTI_BLANK_RE.sub("\n\n", compressed).strip()

    if not compressed or (not form_hint and len(compressed) > len(default_prompt)):
        compressed = default_prompt
    if len(compressed) > _MAX_PROMPT_CHARS:
        compressed = compressed[:_MAX_PROMPT_CHARS]
    return compressed
