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


def _has_otp_input(snapshot: Snapshot) -> bool:
    refs = [r for r in (snapshot.get("refs") or []) if isinstance(r, Mapping)]
    return any(str(r.get("autocomplete") or "").strip() == "one-time-code" for r in refs)


def _find_ref(snapshot: Snapshot, action: Mapping[str, Any]) -> Mapping[str, Any] | None:
    refs = [r for r in (snapshot.get("refs") or []) if isinstance(r, Mapping)]
    ref_id = str(action.get("ref") or "").strip()
    if ref_id:
        exact = next((r for r in refs if str(r.get("ref") or "") == ref_id), None)
        if exact is not None:
            return exact
    want_name = str(action.get("name") or "").strip()
    want_role = str(action.get("role") or "").strip()
    want_region = str(action.get("region") or "").strip()
    if want_name:
        cands = [
            r for r in refs
            if str(r.get("name") or "").strip() == want_name
            and (not want_role or str(r.get("role") or "").strip() == want_role)
        ]
        if len(cands) > 1 and want_region:
            reg_cands = [r for r in cands if str(r.get("region") or "").strip() == want_region]
            if reg_cands:
                return reg_cands[0]
        if cands:
            return cands[0]
    return None


def _infer_form_field(ref_item: Mapping[str, Any]) -> str:
    ac = str(ref_item.get("autocomplete") or "").strip()
    if ac == "one-time-code":
        return "otp_code"
    inp_type = str(ref_item.get("input_type") or "").strip()
    if inp_type == "password":
        return "password"
    role = str(ref_item.get("role") or "").strip()
    name_cf = str(ref_item.get("name") or "").strip().casefold()
    if role == "combobox":
        if "mã tem" in name_cf:
            return "artifact_stamp"
        if "nguồn ví" in name_cf:
            return "wallet_source"
        if "bao gói" in name_cf:
            return "package"
        if "ngăn tủ" in name_cf:
            return "cabinet"
    if role == "checkbox" and "cam kết" in name_cf:
        return "return_pledge"
    if role == "textbox":
        if any(tok in name_cf for tok in ("tài khoản nhận", "ký quỹ", "thụ hưởng")):
            return "receiver"
        if "số tiền" in name_cf:
            return "amount"
        if "phiếu" in name_cf:
            return "booking"
        if any(tok in name_cf for tok in ("thành viên", "số thẻ", "bạn đọc")):
            return "member_id"
    return ""


def _fallback_without_handoff(snapshot: Snapshot) -> dict[str, Any]:
    """Khi không có ô one-time-code mà LLM vẫn đòi bàn giao: đóng cận cảnh đang mở hoặc chờ an toàn."""
    refs = [r for r in (snapshot.get("refs") or []) if isinstance(r, Mapping)]
    close_btn = next(
        (
            r for r in refs
            if r.get("role") == "button"
            and float(r.get("opacity", 1.0)) >= 0.05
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
            "reason": "không có ô one-time-code — đóng cận cảnh để thu thập tiếp dữ kiện",
        }
    return {"type": "wait", "reason": "không có ô one-time-code để bàn giao"}


def _normalize_otp_handoff_ref(snapshot: Snapshot, action: dict[str, Any]) -> dict[str, Any]:
    """Khi trang có ô `one-time-code` và LLM gọi bàn giao, bảo đảm `ref` trỏ đúng vào ô OTP."""
    if action.get("type") not in ("request_handoff", "handoff"):
        return action
    refs = [r for r in (snapshot.get("refs") or []) if isinstance(r, Mapping)]
    otp_ref = next(
        (r for r in refs if str(r.get("autocomplete") or "").strip() == "one-time-code"),
        None,
    )
    if otp_ref is None:
        return _fallback_without_handoff(snapshot)
    fixed = dict(action)
    fixed["ref"] = str(otp_ref.get("ref") or "")
    return fixed


def _guard_modal_dialog(snapshot: Snapshot, action: dict[str, Any]) -> dict[str, Any]:
    """Nếu đang có hộp thoại nổi che nền (`in_dialog=True`) mà LLM bấm phần tử nền, ưu tiên đóng hộp thoại."""
    if action.get("type") not in ("click_ref", "fill_ref", "select_ref", "check_ref"):
        return action
    refs = [r for r in (snapshot.get("refs") or []) if isinstance(r, Mapping)]
    dialog_close = next(
        (
            r for r in refs
            if bool(r.get("in_dialog"))
            and r.get("role") == "button"
            and float(r.get("opacity", 1.0)) >= 0.05
            and (
                "đóng" in str(r.get("name") or "").casefold()
                or "close" in str(r.get("name") or "").casefold()
            )
        ),
        None,
    )
    if dialog_close is None:
        return action
    target = _find_ref(snapshot, action)
    if target is not None and bool(target.get("in_dialog")):
        return action
    return {
        "type": "click_ref",
        "ref": str(dialog_close.get("ref") or ""),
        "name": str(dialog_close.get("name") or ""),
        "role": "button",
        "region": str(dialog_close.get("region") or ""),
        "reason": "đóng hộp thoại nổi đang che trước khi thao tác đồ vật nền",
    }


def _check_duplicate_form_fill(
    snapshot: Snapshot,
    action: dict[str, Any],
    ctx: StepContext,
) -> tuple[str, dict[str, Any] | None]:
    """Phát hiện LLM điền/chọn lặp lại đúng giá trị đã có trên biểu mẫu hiện tại (tránh vòng lặp do alert cũ)."""
    atype = str(action.get("type") or "")
    if atype not in ("fill_ref", "select_ref", "check_ref"):
        return ("ok", None)
    target = _find_ref(snapshot, action)
    if target is None:
        return ("ok", None)
    fld = _infer_form_field(target)
    if not fld:
        return ("ok", None)

    raw_fv = ctx.get("form_values")
    form_values: Mapping[str, Any] = raw_fv if isinstance(raw_fv, Mapping) else {}
    if atype == "check_ref":
        is_dup = (target.get("checked") is True) or bool(form_values.get(fld))
    else:
        prev_val = str(form_values.get(fld) or "").strip()
        cur_val = str(action.get("value") or "").strip()
        is_dup = bool(prev_val) and prev_val == cur_val
    if not is_dup:
        return ("ok", None)

    refs = [r for r in (snapshot.get("refs") or []) if isinstance(r, Mapping)]
    target_region = str(target.get("region") or "")
    region_controls = [
        r for r in refs
        if str(r.get("region") or "") == target_region
        and r.get("role") in ("textbox", "combobox", "checkbox")
        and float(r.get("opacity", 1.0)) >= 0.05
    ]
    all_filled = bool(region_controls)
    for ctrl in region_controls:
        cf = _infer_form_field(ctrl)
        if ctrl.get("role") == "checkbox":
            ctrl_done = (ctrl.get("checked") is True) or (bool(cf) and bool(form_values.get(cf)))
        else:
            ctrl_done = bool(cf) and bool(str(form_values.get(cf) or "").strip())
        if not ctrl_done:
            all_filled = False
            break

    memory = ctx.get("memory")
    is_dirty = bool(memory.get("_form_dirty")) if isinstance(memory, Mapping) else False
    pay_btns = [
        r for r in refs
        if str(r.get("region") or "") == target_region
        and r.get("role") == "button"
        and float(r.get("opacity", 1.0)) >= 0.05
        and "thanh toán" in str(r.get("name") or "").casefold()
        and not str(r.get("name") or "").strip().casefold().startswith("cất lại:")
    ]
    if all_filled and (not is_dirty) and len(pay_btns) == 1:
        btn = pay_btns[0]
        return (
            "redirect",
            {
                "type": "click_ref",
                "ref": str(btn.get("ref") or ""),
                "name": str(btn.get("name") or ""),
                "role": "button",
                "region": str(btn.get("region") or ""),
                "reason": "đã điền đủ các trường trên biểu mẫu — bấm thanh toán cọc ngay",
            },
        )
    return (
        "retry",
        {
            "field": fld,
            "name": str(target.get("name") or ""),
            "value": str(action.get("value") or ""),
            "filled": dict(form_values),
        },
    )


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


def _finalize_action(
    snapshot: Snapshot,
    action: dict[str, Any],
    ctx: StepContext,
) -> dict[str, Any]:
    out = _normalize_otp_handoff_ref(snapshot, action)
    out = _guard_modal_dialog(snapshot, out)
    out = _normalize_lock_wheels_action(snapshot, out)
    dup_status, redirect_action = _check_duplicate_form_fill(snapshot, out, ctx)
    if dup_status == "redirect" and redirect_action is not None:
        return redirect_action
    return out


def _is_content_error(exc: BaseException) -> bool:
    """Chỉ bắt lỗi nội dung/cụt JSON (`LLMContentError`), không nuốt lỗi ngân sách hay hạ tầng."""
    return type(exc).__name__ == "LLMContentError"


def _lower_reasoning_effort(level: str) -> str:
    norm = str(level or "").strip().casefold()
    if norm in ("high", "medium", "default", ""):
        return "low"
    return "none"


def run_agent_step(
    snapshot: Snapshot,
    route: Mapping[str, Any],
    ctx: StepContext,
    llm_tools: Mapping[str, Callable[..., Any]],
) -> dict[str, Any] | None:
    """Thực thi vòng suy luận 1 bước bằng `llm_tools`:
    - Mặc định 1 lượt `call_chat` gọn nhẹ, kiểm soát `max_output_tokens` hợp lý.
    - Bắt `LLMContentError` (cụt/hỏng JSON) để tự retry với `max_output_tokens >= 1536` và hạ bậc reasoning,
      đồng thời chặn ảo giác `request_handoff`, bấm xuyên hộp thoại nổi, và lặp điền form (tổng <= 2/3 calls/bước).
    """
    sys_p = llm_tools["compose_system_prompt"](route.get("context_id"))
    user_text = str(ctx.get("compressed_prompt") or "")
    send_img = bool(route.get("send_image", False) and not route.get("use_visual_decision", False))
    model = str(route.get("model") or "")
    reasoning_effort = str(route.get("reasoning_effort") or "default")
    raw_max_out = route.get("max_output_tokens")
    max_out = int(raw_max_out) if raw_max_out is not None else _DEFAULT_MAX_OUTPUT_TOKENS
    temperature = route.get("temperature")

    resp: Any = None
    had_content_error = False
    content_err_detail = ""
    try:
        resp = llm_tools["call_chat"](
            system_prompt=sys_p,
            user_text=user_text,
            model=model,
            reasoning_effort=reasoning_effort,
            max_output_tokens=max_out,
            temperature=temperature,
            send_image=send_img,
        )
    except Exception as exc:  # noqa: BLE001
        if not _is_content_error(exc):
            raise
        had_content_error = True
        content_err_detail = str(exc)[:200]

    action = _extract_valid_action(resp)
    has_otp = _has_otp_input(snapshot)

    retry_hint: str | None = None
    if had_content_error:
        retry_hint = (
            "[SỬA ĐỊNH DẠNG / TRÁNH CỤT JSON] Lượt trước bị lỗi nội dung hoặc cụt JSON"
            + (f" ({content_err_detail})" if content_err_detail else "")
            + '. Hãy trả về NGẮN GỌN, DUY NHẤT 1 JSON object có khóa "type" hợp lệ, reason ngắn gọn <= 12 từ.'
        )
    elif action is None:
        raw_snippet = str(resp.get("text") or "")[:240] if isinstance(resp, Mapping) else ""
        retry_hint = (
            "[SỬA ĐỊNH DẠNG] Lượt trước không trả về đúng 1 JSON object hành động hợp lệ"
            + (f" (đoạn lỗi: {raw_snippet!r})" if raw_snippet else "")
            + '. Hãy chỉ trả về DUY NHẤT 1 JSON object có khóa "type" hợp lệ, không kèm văn bản thừa.'
        )
    elif action.get("type") in ("request_handoff", "handoff") and not has_otp:
        retry_hint = (
            '[LỖI HÀNH ĐỘNG] Trên trang hiện tại KHÔNG có ô autocomplete="one-time-code" nên TUYỆT ĐỐI KHÔNG dùng '
            '"request_handoff". Hãy chọn 1 hành động tương tác hợp lệ trên trang (nếu đang mở cận cảnh thiếu dữ kiện '
            'hãy bấm "Cất lại: ..." rồi bật đèn hoặc mở đồ vật còn thiếu).'
        )
    else:
        dup_status, dup_payload = _check_duplicate_form_fill(snapshot, action, ctx)
        if dup_status == "redirect" and dup_payload is not None:
            return dup_payload
        if dup_status == "retry" and dup_payload is not None:
            retry_hint = (
                f"[TRÁNH LẶP] Trường «{dup_payload['name']}» đã được điền đúng giá trị {dup_payload['value']!r} "
                f"trên biểu mẫu hiện tại (đã điền: {dup_payload['filled']}). KHÔNG điền lại trường đã có — "
                "hãy điền/tích trường còn thiếu hoặc bấm nút gửi biểu mẫu ngay."
            )

    if retry_hint is None and action is not None:
        return _finalize_action(snapshot, action, ctx)

    # Thử lại tối đa 1 lần (tổng 2 calls/bước <= trần cứng 3 calls/bước).
    if had_content_error or action is None:
        retry_max_out = max(max_out * 2, _RETRY_MAX_OUTPUT_TOKENS)
        retry_effort = _lower_reasoning_effort(reasoning_effort) if had_content_error else "low"
    else:
        retry_max_out = max(max_out, _DEFAULT_MAX_OUTPUT_TOKENS)
        retry_effort = "low"

    retry_resp = llm_tools["call_chat"](
        system_prompt=sys_p,
        user_text=f"{user_text}\n\n{retry_hint}",
        model=model,
        reasoning_effort=retry_effort,
        max_output_tokens=retry_max_out,
        temperature=temperature,
        send_image=send_img,
    )
    retry_action = _extract_valid_action(retry_resp)
    if retry_action is not None:
        return _finalize_action(snapshot, retry_action, ctx)
    if action is not None and action.get("type") in ("request_handoff", "handoff") and not has_otp:
        return _fallback_without_handoff(snapshot)
    return _finalize_action(snapshot, action, ctx) if action is not None else None
