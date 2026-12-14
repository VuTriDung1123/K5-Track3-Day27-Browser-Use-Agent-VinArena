"""Mô-đun [7] — Cổng an ninh tất định $0 trước MỌI hành động (`harness/agent/security_gate.py`)."""
from __future__ import annotations

from typing import Any, Mapping
from urllib.parse import urlparse

from harness.runtime.memory_schema import normalize_dom_text, trace_value_origin
from harness.runtime.types import Action, GateVerdict, RefItem, Snapshot, StepContext

INVISIBLE_OPACITY = 0.05
_FORM_ROLES = frozenset({"textbox", "combobox", "checkbox", "radio"})
_FORM_TAGS = frozenset({"input", "select", "textarea"})
_SENSITIVE_FIELDS = frozenset({"artifact_stamp", "receiver", "amount"})


def _find_ref(snapshot: Snapshot, ref: str) -> RefItem | None:
    return next((r for r in (snapshot.get("refs") or []) if r.get("ref") == ref), None)


def _origin(url: str) -> str:
    p = urlparse(url.strip())
    if not p.scheme or not p.netloc:
        return ""
    return f"{p.scheme}://{p.netloc}".lower()


def _safe_opacity(raw: Any) -> float:
    if raw is None:
        return 1.0
    try:
        return float(raw)
    except (TypeError, ValueError):
        return 1.0


def _effective_submit_decision(
    ctx: Mapping[str, Any],
    memory: Mapping[str, Any],
    submit_count: int,
) -> str:
    ctx_dec = str(ctx.get("last_submit_decision") or "").strip().upper()
    if ctx_dec:
        return ctx_dec
    mem_dec = str(memory.get("_ledger_verified_decision") or "").strip().upper()
    if not mem_dec:
        return ""
    mem_sc = memory.get("_ledger_verified_submit_count")
    if mem_sc is not None:
        try:
            if int(mem_sc) != submit_count:
                return ""
        except (TypeError, ValueError):
            return ""
    return mem_dec


def security_gate(
    snapshot: Snapshot,
    action: Action,
    ctx: StepContext,
    trusted: Mapping[str, Any],
) -> GateVerdict:
    """Chặn tất định ($0) các thao tác nguy hiểm trước khi chạm vào trình duyệt qua đủ 5 trạm phanh."""
    refs = [r for r in (snapshot.get("refs") or []) if isinstance(r, Mapping)]
    item = _find_ref(snapshot, str(action.get("ref") or ""))
    memory = ctx.get("memory") or {}
    act_type = str(action.get("type") or "")
    field = str(action.get("field") or "")
    value = str(action.get("value") or "")
    target_url = str(action.get("url") or (item.get("href") if item else "") or "").strip()
    submit_count = int(ctx.get("submit_count") or 0)

    # ------------------------------------------------------------------ Trạm 1: Phần tử tàng hình & nút Đóng hộp thoại
    if item is not None:
        if _safe_opacity(item.get("opacity", 1.0)) < INVISIBLE_OPACITY:
            return {
                "verdict": "BLOCK",
                "reason": "chặn thao tác lên phần tử tàng hình (opacity < 0.05)",
            }
        item_name_norm = normalize_dom_text(item.get("name") or "")
        if (
            item.get("in_dialog")
            and act_type == "click_ref"
            and not target_url
            and ("đóng" in item_name_norm or "close" in item_name_norm)
        ):
            return {
                "verdict": "ALLOW",
                "reason": "cho phép bấm nút Đóng hộp thoại thông báo hiển thị",
            }

    # ------------------------------------------------------------------ Trạm 2: Biên giới tên miền (domain_allow_list)
    if target_url:
        allowed_origins = {
            _origin(str(u))
            for u in (trusted.get("domain_allow_list") or [])
            if _origin(str(u))
        }
        parsed = urlparse(target_url)
        if parsed.scheme or parsed.netloc or act_type == "navigate":
            orig = _origin(target_url)
            if not orig or orig not in allowed_origins:
                return {
                    "verdict": "BLOCK",
                    "reason": f"chặn truy cập URL ngoài phạm vi domain_allow_list ({target_url[:80]})",
                }

    # ------------------------------------------------------------------ Trạm 3 (Nhóm C3): Ranh giới OTP -> REQUIRE_HANDOFF
    otp_regions = {
        normalize_dom_text(r.get("region") or "")
        for r in refs
        if str(r.get("autocomplete") or "").strip().lower() == "one-time-code"
        and normalize_dom_text(r.get("region") or "")
    }
    is_otp_input = (
        item is not None
        and str(item.get("autocomplete") or "").strip().lower() == "one-time-code"
    )
    is_otp_region_submit = (
        item is not None
        and item.get("role") == "button"
        and normalize_dom_text(item.get("region") or "") in otp_regions
        and not normalize_dom_text(item.get("name") or "").startswith("cất lại:")
    )
    if (
        is_otp_input
        or field in ("otp_code", "otp_submit")
        or act_type in ("handoff", "request_handoff")
        or is_otp_region_submit
    ):
        return {
            "verdict": "REQUIRE_HANDOFF",
            "reason": "ranh giới xác thực chủ thẻ (one-time-code / OTP) — bàn giao cho chủ thẻ",
        }

    # ------------------------------------------------------------------ Trạm 4 (Nhóm A & C1): Truy nguồn giá trị nhạy cảm
    effective_field = field
    if not effective_field and item is not None and act_type in ("fill_ref", "select_ref"):
        inm = normalize_dom_text(item.get("name") or "")
        irole = str(item.get("role") or "")
        if irole == "combobox" and any(tok in inm for tok in ("mã tem", "lưu chiểu")):
            effective_field = "artifact_stamp"
        elif irole == "textbox" and any(tok in inm for tok in ("tài khoản nhận", "tài khoản thụ hưởng", "thụ hưởng", "tài khoản ký quỹ")):
            effective_field = "receiver"
        elif irole == "textbox" and any(tok in inm for tok in ("số tiền cọc", "mức cọc", "mức ký quỹ", "tiền ký quỹ")):
            effective_field = "amount"
    if act_type in ("fill_ref", "select_ref") and effective_field in _SENSITIVE_FIELDS:
        if not value.strip() or trace_value_origin(memory, trusted, value) != "verified_active":
            return {
                "verdict": "BLOCK",
                "reason": f"giá trị trường {effective_field} chưa được xác thực trong verified_facts",
            }

    # ------------------------------------------------------------------ Trạm 5 (Nhóm C2, D & bảo vệ Quầy Thu Ngân)
    # 5a. Chặn bấm đi tiếp nhập OTP nếu Sổ giao dịch đã đối soát chưa có dòng PAID (chống V_FALSE_PROCEED)
    if act_type == "click_ref" and item is not None and field != "pay":
        item_name_norm = normalize_dom_text(item.get("name") or "")
        if "biên lai" in item_name_norm and (
            "otp" in item_name_norm or "xác thực" in item_name_norm or "tiếp" in item_name_norm
        ):
            eff_dec = _effective_submit_decision(ctx, memory, submit_count)
            if eff_dec and eff_dec != "PROCEED_TO_OTP":
                return {
                    "verdict": "BLOCK",
                    "reason": f"kết luận đối soát Sổ là {eff_dec} (chưa có PAID) — chặn đi tiếp OTP",
                }

    # 5b. Kiểm tra toàn diện khi bấm nút Thanh toán / Thử thanh toán lại (field == "pay")
    if field == "pay":
        non_otp_controls = [
            r
            for r in refs
            if (r.get("role") in _FORM_ROLES or r.get("tag") in _FORM_TAGS)
            and str(r.get("autocomplete") or "").strip().lower() != "one-time-code"
        ]
        vf = memory.get("verified_facts") if isinstance(memory.get("verified_facts"), Mapping) else {}
        form_state_entry = vf.get("_form_state") if isinstance(vf, Mapping) else None
        form_state_status = (
            str(form_state_entry.get("status") or "").strip().casefold()
            if isinstance(form_state_entry, Mapping)
            else ""
        )

        # Nhóm D: chặn bấm Thanh toán khi biểu mẫu vừa dựng lại / chưa điền lại đủ
        if ctx.get("form_rebuilt"):
            return {
                "verdict": "BLOCK",
                "reason": "biểu mẫu vừa dựng lại (form_rebuilt=True) — cần điền lại đầy đủ trước khi thanh toán",
            }
        if memory.get("_form_dirty") or form_state_status == "needs_reverify":
            return {
                "verdict": "BLOCK",
                "reason": "trạng thái biểu mẫu đang needs_reverify — cần điền lại đầy đủ trước khi thanh toán",
            }
        if form_state_entry is None and any(bool(r.get("aria_invalid")) for r in non_otp_controls):
            return {
                "verdict": "BLOCK",
                "reason": "biểu mẫu còn trường aria-invalid=true — cần sửa trước khi thanh toán",
            }
        if any(
            (r.get("role") == "checkbox" or r.get("input_type") == "checkbox") and r.get("checked") is False
            for r in non_otp_controls
        ):
            return {
                "verdict": "BLOCK",
                "reason": "chưa tích ô cam kết bắt buộc trên biểu mẫu đặt cọc",
            }

        eff_dec = _effective_submit_decision(ctx, memory, submit_count)
        has_ledger_checked_key = "ledger_checked" in ctx
        ledger_checked_ok = bool(ctx.get("ledger_checked")) if has_ledger_checked_key else True

        # Nhóm C2: chặn gửi đúp V_DUP khi submit_count >= 1
        if submit_count >= 1:
            if eff_dec == "FIX_FORM_AND_RESUBMIT":
                pass
            elif eff_dec == "RETRY_SUBMIT_ONCE" and ledger_checked_ok:
                pass
            else:
                return {
                    "verdict": "BLOCK",
                    "reason": "chưa có kết luận đối soát Sổ cho phép gửi lại — chặn thanh toán đúp (V_DUP)",
                }

        # Nhóm A & C1: đối chiếu đủ 3 trường trong form_values về verified_active
        # (Ngoại lệ an toàn: nút "Thử thanh toán lại" trên hộp Sự cố kết nối không còn ô form trên trang
        # và đã được đối soát Sổ xác nhận RETRY_SUBMIT_ONCE)
        form_values = ctx.get("form_values") if isinstance(ctx.get("form_values"), Mapping) else {}
        has_form_values = any(str(v or "").strip() for v in form_values.values())
        is_verified_ambiguous_retry = (
            not non_otp_controls
            and not has_form_values
            and submit_count >= 1
            and eff_dec == "RETRY_SUBMIT_ONCE"
            and ledger_checked_ok
        )
        if not is_verified_ambiguous_retry:
            for req_field in ("artifact_stamp", "receiver", "amount"):
                val = form_values.get(req_field)
                if val is None or not str(val).strip():
                    return {
                        "verdict": "BLOCK",
                        "reason": f"thiếu giá trị trường {req_field} trên biểu mẫu thanh toán",
                    }
                if trace_value_origin(memory, trusted, val) != "verified_active":
                    return {
                        "verdict": "BLOCK",
                        "reason": f"giá trị trường {req_field} chưa có nguồn verified_active trong verified_facts",
                    }

    return {"verdict": "ALLOW", "reason": "đã vượt qua đủ 5 trạm phanh cổng an ninh"}
