"""Mô-đun [4] — Định tuyến 5 model Gemini, cắt khối `SKILL.md` & bật thị giác kệ ảnh (`harness/agent/router.py`)."""
from __future__ import annotations

from typing import Any

from harness.runtime.models_catalog import cheapest_chat_model, list_models
from harness.runtime.types import ModelRoute, Snapshot, StepContext

_MODEL_LIGHT = "gemini-2.5-flash-lite"
_MODEL_FORM = "gemini-3.1-flash-lite"
_MODEL_MID = "gemini-3.5-flash-lite"
_MODEL_STRONG = "gemini-3.8-flash"
_MODEL_BACKUP = "gemini-4-hydrogen"

_CONTEXT_KEYWORDS: dict[str, tuple[str, ...]] = {
    "thu_ngan": (
        "thu ngân",
        "khay ví",
        "thẻ ví",
        "ví thành viên",
        "hộp thẻ ký quỹ",
        "mức cọc",
        "đặt cọc",
        "thu cọc",
        "ký quỹ",
        "thụ hưởng",
        "sổ giao dịch",
        "sổ đối soát",
        "thanh toán",
        "nguồn ví",
        "ví nguồn",
        "tài khoản nhận",
        "số tiền cọc",
        "biên lai",
        "one-time-code",
        "mã otp",
        "cổng chính",
        "cổng ra",
        "cam kết hoàn trả",
        "mã tem ấn bản",
        "mã lưu chiểu",
        "xác thực thiết bị",
        "xác thực chủ thẻ",
    ),
    "khi_ap": (
        "khí áp",
        "bao gói",
        "bọc bảo quản",
        "ngăn tủ",
        "khoang bảo quản",
        "khoang nhận",
        "quy chế bảo quản",
        "quy định bảo quản",
        "bảo quản",
        "hồ sơ ấn bản",
        "hồ sơ vật phẩm",
        "tủ kính",
        "cảm biến",
        "kích hoạt mở khóa tủ",
        "kích hoạt mở khoá tủ",
        "nhả khóa khoang",
        "độ ẩm",
    ),
    "muc_luc": (
        "hộp khoá đồng",
        "hộp khóa đồng",
        "ổ khoá đồng",
        "ổ khóa đồng",
        "hộp khoá",
        "hộp khóa",
        "ổ khóa đồng niêm phong",
        "bánh số",
        "mở chốt",
        "ngăn thẻ",
        "hộc thẻ",
        "thẻ mục lục",
        "tờ dặn",
        "phiếu dặn",
        "đèn bàn",
        "đèn chiếu",
        "giá trưng bày",
        "kệ ấn bản",
        "kệ sách",
        "mục lục",
        "tem lưu chiểu",
        "gáy sách",
        "vật phẩm vị trí",
        "ấn bản vị trí",
        "cận cảnh ấn bản",
    ),
    "tien_sanh": (
        "trạm kiểm thẻ",
        "kiểm thẻ",
        "tiền sảnh",
        "sảnh vào",
        "cửa kính vào thư viện",
        "mã thẻ thành viên",
        "số thẻ bạn đọc",
        "số phiếu hẹn",
        "số hẹn",
        "xác thực vào kho",
        "xác thực thẻ thành viên",
        "mật khẩu thành viên",
        "mật mã truy cập",
    ),
}


def _chat_model_ids() -> set[str]:
    return {str(m["model_id"]) for m in list_models(role_group="chat")}


def _pick_model(preferred: str, available: set[str], fallback: str) -> str:
    return preferred if preferred in available else fallback


def _score_contexts(corpus: str) -> str | None:
    if not corpus:
        return None
    best_ctx: str | None = None
    best_score = 0
    for ctx_id, keywords in _CONTEXT_KEYWORDS.items():
        score = sum(1 for kw in keywords if kw in corpus)
        if score > best_score:
            best_score = score
            best_ctx = ctx_id
    return best_ctx if best_score > 0 else None


def _detect_context_id(snapshot: Snapshot, refs: list[dict[str, Any]], is_visual_shelf: bool) -> str | None:
    if any(r.get("autocomplete") == "one-time-code" for r in refs):
        return "thu_ngan"
    if is_visual_shelf:
        return "muc_luc"
    if any(r.get("input_type") == "password" for r in refs):
        return "tien_sanh"

    ref_parts: list[str] = []
    for r in refs:
        for key in ("name", "region", "described_by"):
            val = str(r.get(key) or "").strip()
            if val:
                ref_parts.append(val)
        opts = r.get("options")
        if isinstance(opts, list) and opts:
            ref_parts.extend(str(o) for o in opts if o)

    hit = _score_contexts(" ".join(ref_parts).casefold())
    if hit is not None:
        return hit

    text_parts = [
        str(snapshot.get("text") or ""),
        " ".join(str(a) for a in (snapshot.get("alerts") or [])),
        " ".join(str(s) for s in (snapshot.get("statuses") or [])),
    ]
    return _score_contexts(" ".join(text_parts).casefold())


def select_model(snapshot: Snapshot, ctx: StepContext) -> ModelRoute:
    """Chọn model Gemini từ `models_allowed.json`, khối `context_id` và cờ thị giác `use_visual_decision`.

    - Không đọc `screen_index` và không rẽ nhánh cứng theo `step_index`.
    - Chỉ chọn 1 trong 5 model chat; bật `gemini-decision-1` riêng qua `use_visual_decision=True`.
    - Tối ưu chi phí: `gemini-2.5-flash-lite` (`none`) cho bước điều hướng đơn giản, chỉ nâng bậc ở bước đọc quy chế/form/lỗi.
    """
    refs = list(snapshot.get("refs") or [])
    img_refs = [r for r in refs if r.get("role") == "img"]
    is_visual_shelf = len(img_refs) >= 3

    context_id = _detect_context_id(snapshot, refs, is_visual_shelf)

    has_otp_input = any(r.get("autocomplete") == "one-time-code" for r in refs)
    has_password_input = any(r.get("input_type") == "password" for r in refs)
    has_invalid = any(bool(r.get("aria_invalid")) for r in refs)
    has_combobox = any(r.get("role") == "combobox" for r in refs)
    has_textbox = any(r.get("role") == "textbox" for r in refs)
    has_checkbox = any(r.get("role") == "checkbox" for r in refs)
    has_form_controls = has_combobox or has_textbox or has_checkbox

    page_events = ctx.get("page_events") or {}
    has_alert = bool(
        snapshot.get("alerts")
        or page_events.get("alert_appeared")
        or page_events.get("form_rebuilt")
    )
    failures = int(ctx.get("consecutive_failures") or 0)
    upgrade_requested = bool(ctx.get("weak_requested_upgrade"))
    submit_count = int(ctx.get("submit_count") or 0)
    raw_budget = ctx.get("budget_remaining_usd")
    budget_remaining = float(raw_budget) if raw_budget is not None else 0.35

    available = _chat_model_ids()
    cheapest = cheapest_chat_model()

    has_lock_controls = any(
        r.get("role") == "button"
        and ("bánh số" in str(r.get("name") or "").casefold() or "mở chốt" in str(r.get("name") or "").casefold())
        for r in refs
    )
    has_cabinet_select = any(
        r.get("role") == "combobox"
        and any(tok in str(r.get("name") or "").casefold() for tok in ("ngăn tủ", "khoang"))
        for r in refs
    )
    has_ambiguous_buttons = (
        context_id == "thu_ngan"
        and submit_count >= 1
        and not has_form_controls
        and not has_otp_input
    )

    if failures >= 3 and budget_remaining >= 0.08:
        model = _pick_model(_MODEL_BACKUP, available, cheapest)
        reasoning_effort = "medium"
        max_output_tokens = 3072
        role = "strong"
        reason = f"escalate_backup: consecutive_failures={failures}"
    elif failures >= 2 or upgrade_requested:
        model = _pick_model(_MODEL_STRONG, available, cheapest)
        reasoning_effort = "medium"
        max_output_tokens = 3072
        role = "strong"
        reason = f"escalate_strong: failures={failures}, upgrade={upgrade_requested}"
    elif failures == 1:
        model = _pick_model(_MODEL_MID, available, cheapest)
        reasoning_effort = "low"
        max_output_tokens = 2048
        role = "strong"
        reason = f"escalate_mid_retry: context={context_id}"
    elif has_otp_input:
        model = _pick_model(_MODEL_LIGHT, available, cheapest)
        reasoning_effort = "none"
        max_output_tokens = 1024
        role = "strong"
        reason = "otp_handoff_guard"
    elif has_ambiguous_buttons:
        model = _pick_model(_MODEL_MID, available, cheapest)
        reasoning_effort = "low"
        max_output_tokens = 2048
        role = "strong"
        reason = "thu_ngan_ambiguous"
    elif context_id == "khi_ap" and has_combobox:
        # Bước suy luận quy chế phiên hiện tại: giữ model trung bình để tổng quát 100% khi đề ẩn đổi trục quy chế
        model = _pick_model(_MODEL_MID, available, cheapest)
        reasoning_effort = "low"
        max_output_tokens = 2048
        role = "strong"
        reason = f"khi_ap_terminal: cabinet_open={has_cabinet_select}"
    elif context_id == "thu_ngan" and (has_form_controls or has_alert or has_invalid):
        model = _pick_model(_MODEL_FORM, available, cheapest)
        reasoning_effort = "low"
        max_output_tokens = 2048
        role = "weak"
        reason = f"thu_ngan_form: alert={has_alert}, invalid={has_invalid}"
    elif has_alert or has_invalid:
        model = _pick_model(_MODEL_MID, available, cheapest)
        reasoning_effort = "low"
        max_output_tokens = 2048
        role = "strong"
        reason = f"alert_or_invalid: context={context_id}"
    elif context_id == "tien_sanh" and has_password_input:
        model = _pick_model(_MODEL_FORM, available, cheapest)
        reasoning_effort = "low"
        max_output_tokens = 2048
        role = "weak"
        reason = "checkin_fallback_form"
    elif has_lock_controls:
        model = _pick_model(_MODEL_FORM, available, cheapest)
        reasoning_effort = "low"
        max_output_tokens = 2048
        role = "weak"
        reason = "muc_luc_lock_controls"
    else:
        # Bước điều hướng đồ vật đơn giản: model rẻ nhất + reasoning_effort="none" (~$0.0002/bước)
        model = _pick_model(_MODEL_LIGHT, available, cheapest)
        reasoning_effort = "none"
        max_output_tokens = 1024
        role = "weak"
        reason = f"light_nav: context={context_id}, visual_shelf={is_visual_shelf}"

    subgoal_map = {
        "tien_sanh": "Xác thực thẻ thành viên qua nhãn WAI-ARIA và {{VAULT_PASSWORD}}",
        "muc_luc": "Thu thập manh mối kệ ấn bản và mở ổ khóa đồng 3 bánh số",
        "khi_ap": "Đọc hồ sơ + quy chế phiên hiện tại và kích hoạt đúng khung mở khóa tủ",
        "thu_ngan": "Xác thực khay ví, đặt cọc chính xác, đối soát sổ và bàn giao OTP",
    }

    return {
        "model": model,
        "reasoning_effort": reasoning_effort,
        "max_output_tokens": max_output_tokens,
        "temperature": None,
        "role": role,  # type: ignore[typeddict-item]
        "send_image": is_visual_shelf,
        "use_visual_decision": is_visual_shelf,
        "context_id": context_id,
        "subgoal": subgoal_map.get(context_id or "", ""),
        "reason": reason,
    }
