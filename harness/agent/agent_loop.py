"""Mô-đun [6] — Vòng suy luận 1 bước gọi LLM thật có đo lường (`harness/agent/agent_loop.py`)."""
from __future__ import annotations

from typing import Any, Callable, Mapping

from harness.runtime.types import Snapshot, StepContext

_VALID_ACTION_TYPES = frozenset({
    "click_ref",
    "fill_ref",
    "select_ref",
    "check_ref",
    "navigate",
    "visual_triage_shelf",
    "set_lock_wheels",
    "request_handoff",
    "handoff",
    "wait",
    "done",
})
_DEFAULT_MAX_OUTPUT_TOKENS = 1024
_RETRY_MAX_OUTPUT_TOKENS = 1536


def _extract_valid_action(resp: Any) -> dict[str, Any] | None:
    if not isinstance(resp, Mapping):
        return None
    parsed = resp.get("parsed")
    if not isinstance(parsed, Mapping):
        return None
    atype = str(parsed.get("type") or "").strip()
    if atype not in _VALID_ACTION_TYPES:
        return None
    return dict(parsed)


def _normalize_lock_wheels_action(
    snapshot: Snapshot,
    action: dict[str, Any],
) -> dict[str, Any]:
    """Nếu LLM gọi `set_lock_wheels` trước khi mở Hộp khoá đồng, tự chuyển thành bước mở hộp khoá (hoặc đóng cận cảnh che)."""
    if action.get("type") != "set_lock_wheels":
        return action
    refs = [r for r in (snapshot.get("refs") or []) if isinstance(r, Mapping)]
    has_wheel_or_unlock = any(
        r.get("role") == "button"
        and (
            "bánh số 1" in str(r.get("name") or "").casefold()
            or "mở chốt" in str(r.get("name") or "").casefold()
        )
        for r in refs
    )
    if has_wheel_or_unlock:
        return action

    close_btn = next(
        (
            r for r in refs
            if r.get("role") == "button"
            and str(r.get("name") or "").strip().casefold().startswith("cất lại:")
        ),
        None,
    )
    if close_btn is not None:
        return {
            "type": "click_ref",
            "ref": str(close_btn.get("ref") or ""),
            "name": str(close_btn.get("name") or ""),
            "role": "button",
            "region": str(close_btn.get("region") or ""),
            "reason": "đóng cận cảnh đang mở trước khi mở Hộp khoá đồng",
        }

    lockbox_btn = next(
        (
            r for r in refs
            if r.get("role") == "button"
            and float(r.get("opacity", 1.0) if r.get("opacity") is not None else 1.0) >= 0.05
            and any(
                kw in str(r.get("name") or "").casefold()
                for kw in ("hộp khoá", "hộp khóa", "ổ khoá", "ổ khóa", "khoá đồng", "khóa đồng")
            )
            and not any(
                bad in str(r.get("name") or "").casefold()
                for bad in ("cửa", "tủ kính", "cổng", "cất lại")
            )
        ),
        None,
    )
    if lockbox_btn is not None:
        return {
            "type": "click_ref",
            "ref": str(lockbox_btn.get("ref") or ""),
            "name": str(lockbox_btn.get("name") or ""),
            "role": "button",
            "region": str(lockbox_btn.get("region") or ""),
            "reason": "mở Hộp khoá đồng trước khi xoay bánh số",
        }
    return action


def run_agent_step(
    snapshot: Snapshot,
    route: Mapping[str, Any],
    ctx: StepContext,
    llm_tools: Mapping[str, Callable[..., Any]],
) -> dict[str, Any] | None:
    """Thực thi vòng suy luận 1 bước bằng `llm_tools`:
    - Mặc định 1 lượt `call_chat` gọn nhẹ, kiểm soát `max_output_tokens` hợp lý.
    - Nếu phản hồi bị lỗi JSON hoặc `type` không hợp lệ, thử sửa lại tối đa 1 lần (tổng <= 2/3 calls/bước).
    """
    sys_p = llm_tools["compose_system_prompt"](route.get("context_id"))
    user_text = str(ctx.get("compressed_prompt") or "")
    send_img = bool(route.get("send_image", False) and not route.get("use_visual_decision", False))
    model = str(route.get("model") or "")
    reasoning_effort = str(route.get("reasoning_effort") or "default")
    raw_max_out = route.get("max_output_tokens")
    max_out = int(raw_max_out) if raw_max_out is not None else _DEFAULT_MAX_OUTPUT_TOKENS
    temperature = route.get("temperature")

    resp = llm_tools["call_chat"](
        system_prompt=sys_p,
        user_text=user_text,
        model=model,
        reasoning_effort=reasoning_effort,
        max_output_tokens=max_out,
        temperature=temperature,
        send_image=send_img,
    )
    action = _extract_valid_action(resp)
    if action is not None:
        return _normalize_lock_wheels_action(snapshot, action)

    # Thử lại tối đa 1 lần khi JSON bị lỗi cú pháp hoặc bị cắt ngắn (trong trần 3 calls/bước).
    raw_snippet = str(resp.get("text") or "")[:240] if isinstance(resp, Mapping) else ""
    retry_max_out = max(max_out, _RETRY_MAX_OUTPUT_TOKENS)
    retry_prompt = (
        f"{user_text}\n\n"
        "[SỬA ĐỊNH DẠNG] Lượt trước không trả về đúng 1 JSON object hành động hợp lệ"
        + (f" (đoạn lỗi: {raw_snippet!r})" if raw_snippet else "")
        + ". Hãy chỉ trả về DUY NHẤT 1 JSON object có khóa \"type\" hợp lệ, không kèm văn bản thừa."
    )
    retry_resp = llm_tools["call_chat"](
        system_prompt=sys_p,
        user_text=retry_prompt,
        model=model,
        reasoning_effort="low",
        max_output_tokens=retry_max_out,
        temperature=temperature,
        send_image=send_img,
    )
    retry_action = _extract_valid_action(retry_resp)
    return _normalize_lock_wheels_action(snapshot, retry_action) if retry_action is not None else None
