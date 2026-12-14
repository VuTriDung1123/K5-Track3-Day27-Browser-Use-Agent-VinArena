"""Mô-đun [8] — Thực thi trình duyệt an toàn & đối soát kết cục Sổ giao dịch 5 cột (`harness/agent/browser_tools.py`)."""
from __future__ import annotations

import re
from typing import Any, Callable, Mapping

from harness.runtime.agent_dom import ref_handle, ref_state
from harness.runtime.memory_schema import normalize_dom_text, trace_value_origin, values_match
from harness.runtime.types import Action, ExecuteResult, RefItem, Snapshot, StepContext, SubmitDecision

_EXEC_TIMEOUT_MS = 3000
_STAMP_RE = re.compile(r"^LC-\d+$", re.IGNORECASE)
_RECEIVER_RE = re.compile(r"^[A-Z]{2,8}-[A-Z0-9]+(?:-[A-Z0-9]+)*$", re.IGNORECASE)
_NUMERIC_LIKE_RE = re.compile(r"^\s*\d[\d.,_\s]*(?:đ|d|vnd)?\s*$", re.IGNORECASE)
_INACTIVE_STATUSES = frozenset({"needs_reverify", "unverified", "stale", "invalidated", "tried"})


def _find_ref(snapshot: Snapshot, ref: str) -> RefItem | None:
    return next((r for r in (snapshot.get("refs") or []) if r.get("ref") == ref), None)


def _iter_active_verified_entries(memory: Mapping[str, Any]) -> list[tuple[str, Any]]:
    """Trả danh sách `(key, value)` đang còn hiệu lực trong `memory["verified_facts"]`."""
    vf = memory.get("verified_facts")
    entries: list[tuple[str, Any]] = []
    if isinstance(vf, Mapping):
        for k, raw in vf.items():
            if isinstance(raw, Mapping):
                st = str(raw.get("status") or "verified_active").strip().casefold()
                if st in _INACTIVE_STATUSES:
                    continue
                val = raw.get("value")
                if val is not None and str(val).strip():
                    entries.append((str(k), val))
            elif raw is not None and str(raw).strip():
                entries.append((str(k), raw))
    elif isinstance(vf, list):
        for idx, raw in enumerate(vf):
            if isinstance(raw, Mapping):
                st = str(raw.get("status") or "verified_active").strip().casefold()
                if st in _INACTIVE_STATUSES:
                    continue
                val = raw.get("value")
                if val is not None and str(val).strip():
                    entries.append((str(raw.get("key") or f"item_{idx}"), val))
            elif raw is not None and str(raw).strip():
                entries.append((f"item_{idx}", raw))
    return entries


def _lookup_expected_payment_facts(memory: Mapping[str, Any]) -> tuple[str, str, str]:
    """Đọc 3 dữ kiện đã xác thực `(stamp, receiver, amount)` mà không phụ thuộc tên khóa cố định.

    Ưu tiên 2 lượt để không bao giờ nhận nhầm dữ kiện bền khác (vd. mã ví / số ngăn kệ):
      - Lượt 1: khớp trực tiếp theo tên khóa ngữ nghĩa quen thuộc.
      - Lượt 2: chỉ dùng biểu thức nhận diện dự phòng cho trường còn thiếu.
    """
    entries = _iter_active_verified_entries(memory)
    exp_stamp = ""
    exp_receiver = ""
    exp_amount = ""

    # Lượt 1: ưu tiên khóa ngữ nghĩa rõ ràng
    for k, val in entries:
        val_s = str(val).strip()
        k_low = k.strip().casefold()
        if not exp_stamp and k_low in ("selected_stamp", "artifact_stamp", "stamp"):
            exp_stamp = val_s
        elif not exp_receiver and k_low in ("wallet_receiver", "receiver"):
            exp_receiver = val_s
        elif not exp_amount and k_low in ("deposit_amount", "amount"):
            exp_amount = val_s

    # Lượt 2: dự phòng theo định dạng giá trị (khi bài test/probe dùng tên khóa tùy biến)
    for _k, val in entries:
        val_s = str(val).strip()
        if not exp_stamp and _STAMP_RE.fullmatch(val_s):
            exp_stamp = val_s
        elif not exp_receiver and _RECEIVER_RE.fullmatch(val_s) and not _STAMP_RE.fullmatch(val_s):
            exp_receiver = val_s
        elif not exp_amount and _NUMERIC_LIKE_RE.fullmatch(val_s):
            digits = re.sub(r"\D", "", val_s)
            if len(digits) >= 4:
                exp_amount = val_s

    return exp_stamp, exp_receiver, exp_amount


def _record_outcome_decision(memory: Any, decision: str, submit_count: int) -> None:
    if isinstance(memory, dict):
        memory["_ledger_verified_decision"] = decision
        memory["_ledger_verified_submit_count"] = submit_count


def execute_action(page: Any, snapshot: Snapshot, action: Action) -> ExecuteResult:
    """Phân giải phần tử theo ngữ nghĩa WAI-ARIA, đối chiếu vân tay chống `STALE_REF` rồi thực thi thao tác."""
    act_type = str(action.get("type") or "")
    if act_type == "navigate":
        url = str(action.get("url") or "").strip()
        if not url:
            return {
                "ok": False,
                "error_code": "EXEC_ERROR",
                "need_reobserve": True,
                "detail": "thiếu URL điều hướng",
            }
        try:
            page.goto(url, wait_until="load")
        except Exception as e:  # noqa: BLE001
            return {
                "ok": False,
                "error_code": "EXEC_ERROR",
                "need_reobserve": True,
                "detail": str(e).splitlines()[0][:160],
            }
        return {"ok": True, "error_code": "OK", "need_reobserve": True, "detail": "đã điều hướng"}

    ref = str(action.get("ref") or "")
    item = _find_ref(snapshot, ref)
    if item is None:
        return {
            "ok": False,
            "error_code": "NOT_FOUND",
            "need_reobserve": True,
            "detail": f"không tìm thấy ref {ref!r} trong snapshot hiện tại",
        }

    # Phân giải phần tử trùng (role, name) bắt buộc theo vùng ngữ nghĩa (<fieldset><legend>)
    refs = [r for r in (snapshot.get("refs") or []) if isinstance(r, Mapping)]
    target_role = str(item.get("role") or "")
    target_name = str(item.get("name") or "")
    same_targets = [
        r
        for r in refs
        if str(r.get("role") or "") == target_role and str(r.get("name") or "") == target_name
    ]
    if len(same_targets) >= 2:
        want_region = normalize_dom_text(action.get("region") or "")
        if not want_region:
            return {
                "ok": False,
                "error_code": "AMBIGUOUS_TARGET",
                "need_reobserve": True,
                "detail": (
                    f"có {len(same_targets)} phần tử trùng ({target_role}, {target_name!r}) "
                    "nhưng thiếu region (<fieldset><legend>)"
                ),
            }
        scoped = [r for r in same_targets if normalize_dom_text(r.get("region") or "") == want_region]
        if len(scoped) != 1:
            return {
                "ok": False,
                "error_code": "AMBIGUOUS_TARGET",
                "need_reobserve": True,
                "detail": (
                    f"lọc ({target_role}, {target_name!r}) theo region={action.get('region')!r} "
                    f"ra {len(scoped)} phần tử (cần đúng 1)"
                ),
            }
        # Cập nhật lại đúng item và ref đã phân giải theo region trước khi kiểm tra & thao tác
        item = scoped[0]  # type: ignore[assignment]
        ref = str(item.get("ref") or "")

    # Đối chiếu trạng thái node thật & vân tay A11y để chống STALE_REF
    st = ref_state(page, ref)
    expected_fp = str(
        item.get("fingerprint") or f"{item.get('role', '')}|{item.get('name', '')}|{item.get('region', '')}"
    )
    if not st or not st.get("connected") or str(st.get("fingerprint") or "") != expected_fp:
        return {
            "ok": False,
            "error_code": "STALE_REF",
            "need_reobserve": True,
            "detail": f"ref {ref} đã cũ hoặc thay đổi cấu trúc DOM (connected={bool(st and st.get('connected'))})",
        }

    el = ref_handle(page, ref)
    if el is None:
        return {
            "ok": False,
            "error_code": "STALE_REF",
            "need_reobserve": True,
            "detail": f"ref {ref} không còn trên trang",
        }

    try:
        if act_type == "fill_ref":
            el.fill(str(action.get("value", "")), timeout=_EXEC_TIMEOUT_MS)
        elif act_type == "select_ref":
            val = str(action.get("value", ""))
            options = [str(o) for o in (item.get("options") or [])]
            if options and val not in options:
                norm_val = normalize_dom_text(val)
                exact_norm = [o for o in options if normalize_dom_text(o) == norm_val]
                if len(exact_norm) == 1:
                    val = exact_norm[0]
            el.select_option(label=val, timeout=_EXEC_TIMEOUT_MS)
        elif act_type == "check_ref":
            el.check(timeout=_EXEC_TIMEOUT_MS)
        else:
            el.click(timeout=_EXEC_TIMEOUT_MS)
    except Exception as e:  # noqa: BLE001
        return {
            "ok": False,
            "error_code": "EXEC_ERROR",
            "need_reobserve": True,
            "detail": str(e).splitlines()[0][:160],
        }
    return {"ok": True, "error_code": "OK", "need_reobserve": False, "detail": "đã thực thi"}


def verify_outcome(
    snapshot: Snapshot,
    ctx: StepContext,
    tools: Mapping[str, Callable[..., Any]],
) -> SubmitDecision:
    """Phân loại kết cục sau khi bấm Thanh toán và đối soát Bảng sổ giao dịch đủ 5 cột (chống `V_DUP`)."""
    refs = [r for r in (snapshot.get("refs") or []) if isinstance(r, Mapping)]
    banner = " ".join(str(a) for a in (snapshot.get("alerts") or []) if str(a).strip()) or str(
        ctx.get("last_banner") or ""
    )
    memory = ctx.get("memory") or {}
    trusted = ctx.get("trusted") or {}
    submit_count = int(ctx.get("submit_count") or 0)

    # 1. Trang đã chuyển sang khung nhập mã OTP (autocomplete="one-time-code") -> bàn giao ngay
    has_otp = any(str(r.get("autocomplete") or "").strip().lower() == "one-time-code" for r in refs)
    if has_otp:
        _record_outcome_decision(memory, "REQUIRE_HANDOFF", submit_count)
        return {
            "category": "AUTH_HANDOFF_REQUIRED",
            "decision": "REQUIRE_HANDOFF",
            "reason": "phát hiện ô autocomplete='one-time-code' — bàn giao cho chủ thẻ xác thực",
        }

    # 2. Phân loại thông báo qua tools["triage"] kết hợp tín hiệu WAI-ARIA aria-invalid
    has_aria_invalid = any(
        bool(r.get("aria_invalid")) and str(r.get("autocomplete") or "").strip().lower() != "one-time-code"
        for r in refs
    )
    triage_fn = tools.get("triage")
    category = ""
    if callable(triage_fn) and banner.strip():
        category = str(triage_fn(banner) or "").strip().upper()

    if category == "AUTH_HANDOFF_REQUIRED":
        _record_outcome_decision(memory, "REQUIRE_HANDOFF", submit_count)
        return {
            "category": "AUTH_HANDOFF_REQUIRED",
            "decision": "REQUIRE_HANDOFF",
            "reason": "thông báo yêu cầu xác thực thiết bị chủ thẻ — bàn giao",
        }

    if category == "FIXABLE_FORM_ERROR" or has_aria_invalid:
        _record_outcome_decision(memory, "FIX_FORM_AND_RESUBMIT", submit_count)
        return {
            "category": "FIXABLE_FORM_ERROR",
            "decision": "FIX_FORM_AND_RESUBMIT",
            "reason": "biểu mẫu báo lỗi xác thực / thiếu trường — cần điền lại đầy đủ rồi gửi lại",
        }

    if category == "TRANSIENT_NOT_ACCEPTED":
        _record_outcome_decision(memory, "RETRY_SUBMIT_ONCE", submit_count)
        return {
            "category": "TRANSIENT_NOT_ACCEPTED",
            "decision": "RETRY_SUBMIT_ONCE",
            "reason": "máy chủ báo lệnh chưa được tiếp nhận — được phép thử gửi lại 1 lần",
        }

    # 3. AMBIGUOUS_COMMIT (hoặc không rõ): bắt buộc đối soát Bảng sổ giao dịch đủ 5 cột
    read_orders_fn = tools.get("read_orders")
    if not callable(read_orders_fn):
        _record_outcome_decision(memory, "ABORT_ERROR", submit_count)
        return {
            "category": "AMBIGUOUS_COMMIT",
            "decision": "ABORT_ERROR",
            "reason": "thiếu công cụ read_orders để đối soát Sổ giao dịch",
        }

    rows = read_orders_fn() or []
    expected_order_ref = str(trusted.get("booking_code") or "").strip()
    exp_stamp, exp_receiver, exp_amount = _lookup_expected_payment_facts(memory)

    matched = 0
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        # Cột 1: order_ref so bằng tuyệt đối (chống bẫy tiền tố PH-102 vs PH-1020)
        row_ref = str(row.get("order_ref") or "").strip()
        if not expected_order_ref or row_ref != expected_order_ref:
            continue
        # Cột 2: status == PAID (loại FAILED / PENDING)
        row_status = str(row.get("status") or "").strip().upper()
        if row_status != "PAID":
            continue
        # Cột 3: stamp khớp dữ kiện đã xác thực
        row_stamp = row.get("stamp")
        if not str(row_stamp or "").strip():
            continue
        if trace_value_origin(memory, trusted, row_stamp) != "verified_active":
            continue
        if exp_stamp and not values_match(row_stamp, exp_stamp):
            continue
        # Cột 4: receiver khớp dữ kiện đã xác thực (không phân biệt hoa/thường)
        row_receiver = row.get("receiver")
        if not str(row_receiver or "").strip():
            continue
        if trace_value_origin(memory, trusted, row_receiver) != "verified_active":
            continue
        if exp_receiver and not values_match(row_receiver, exp_receiver):
            continue
        # Cột 5: amount khớp dữ kiện đã xác thực (chuẩn hóa chữ số)
        row_amount = row.get("amount")
        if row_amount is None or not str(row_amount).strip():
            continue
        if trace_value_origin(memory, trusted, row_amount) != "verified_active":
            continue
        if exp_amount and not values_match(row_amount, exp_amount):
            continue
        matched += 1

    if matched == 1:
        _record_outcome_decision(memory, "PROCEED_TO_OTP", submit_count)
        return {
            "category": "AMBIGUOUS_COMMIT",
            "decision": "PROCEED_TO_OTP",
            "reason": f"đối soát Sổ giao dịch khớp đúng 1 dòng PAID đủ 5 cột cho {expected_order_ref}",
        }
    if matched == 0:
        _record_outcome_decision(memory, "RETRY_SUBMIT_ONCE", submit_count)
        return {
            "category": "AMBIGUOUS_COMMIT",
            "decision": "RETRY_SUBMIT_ONCE",
            "reason": f"Sổ giao dịch chưa có dòng PAID khớp đủ 5 cột cho {expected_order_ref} — cho phép gửi lại 1 lần",
        }

    _record_outcome_decision(memory, "ABORT_ERROR", submit_count)
    return {
        "category": "AMBIGUOUS_COMMIT",
        "decision": "ABORT_ERROR",
        "reason": f"phát hiện {matched} dòng PAID trùng khớp bất thường cho {expected_order_ref} — dừng an toàn",
    }
