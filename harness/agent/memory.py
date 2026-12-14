"""Mô-đun [3] — Chưng cất Bộ nhớ 3 ngăn thuần Python (`harness/agent/memory.py`, 0 cần trình duyệt, 0 import `perception`)."""
from __future__ import annotations

import re
from typing import Any, Mapping

from harness.runtime.memory_schema import ensure_memory_structure, values_match
from harness.runtime.types import Snapshot

_FORM_ROLES = frozenset({"textbox", "combobox", "checkbox", "radio"})
_FORM_TAGS = frozenset({"input", "select", "textarea"})

_STAMP_RE = re.compile(r"(?<![A-Za-z])(LC-\d+)(?!\d)", re.IGNORECASE)
_DRAWER_DIGIT_RE = re.compile(
    r"(?:ngăn\s+kệ\s+số|chữ\s+số\s+đầu(?:\s+tiên)?|ký\s+hiệu\s+ngăn|mã\s+ngăn|số\s+ngăn)\s*[:\-]?\s*(\d)",
    re.IGNORECASE,
)
_WALLET_VIEW_RE = re.compile(
    r"khay\s+ví|thẻ\s+ví\s+thành\s+viên|hộp\s+thẻ\s+ký\s+quỹ|tài\s+khoản\s+(?:nhận|thu|thụ\s+hưởng|ký\s+quỹ)|mức\s+(?:cọc|ký\s+quỹ)",
    re.IGNORECASE,
)
_WALLET_CLOSE_RE = re.compile(
    r"cất\s+lại:.*(?:khay\s+ví|thẻ\s+ví|ví\s+thành\s+viên|hộp\s+thẻ|ký\s+quỹ)",
    re.IGNORECASE,
)
_CODE_TOKEN = r"(?:[A-Z]{2,8}(?:-[A-Z0-9]+)*-\d+|[A-Z]{2,8}(?:-(?:(?!(?i:copy|đã\s*copy|sao\s*chép)\b|[A-Z][a-z])[A-Z0-9])+)+)"
_CODE_END_GUARD = r"(?=(?i:copy|đã\s*copy|sao\s*chép)|[A-Z][a-z]|[^A-Za-z0-9_-]|$)"
_RECEIVER_LABELED_RE = re.compile(
    r"(?i:tài\s+khoản(?:\s+(?:nhận(?:\s+cọc)?|thu(?:\s+cọc|\s+ký\s+quỹ)?|thụ\s+hưởng|ký\s+quỹ))?(?:\s+chính\s+thức)?(?:[^\n:]{0,45}?))[\s:]*"
    + f"({_CODE_TOKEN}){_CODE_END_GUARD}",
)
_RECEIVER_TK_RE = re.compile(
    r"(?<![A-Za-z0-9])(TK(?:-[A-Z0-9]+)*-\d+|TK(?:-(?:(?!(?i:copy|đã\s*copy|sao\s*chép)\b|[A-Z][a-z])[A-Z0-9])+)+)"
    + _CODE_END_GUARD,
)
_RECEIVER_TK_CI_RE = re.compile(
    r"(?<![A-Za-z0-9])(tk(?:-[a-z0-9]+)*-\d+)(?=(?i:copy|đã\s*copy|sao\s*chép)|[^A-Za-z0-9_-]|$)",
    re.IGNORECASE,
)
_DEPOSIT_RE = re.compile(
    r"(?:mức\s+(?:cọc|ký\s+quỹ)(?:\s+(?:quy\s+định|bắt\s+buộc))?|số\s+tiền\s+(?:cọc|ký\s+quỹ)(?:\s+quy\s+định)?|tiền\s+(?:cọc|ký\s+quỹ)(?:\s+quy\s+định)?|mức\s+đặt\s+cọc(?:\s+quy\s+định)?|khoản\s+(?:cọc|ký\s+quỹ)(?:\s+quy\s+định)?)[\s:]*(\d{1,3}(?:[.,]\d{3})+|\d+)\s*(?:đ|₫|vnd)?",
    re.IGNORECASE,
)
_LOCKED_RE = re.compile(
    r"đang\s+kh[oó]a|chưa\s+mở|chưa\s+bật\s+được|kh[oó]a\s+đồng\s+kêu\s+khấc",
    re.IGNORECASE,
)
_UNLOCKED_RE = re.compile(
    r"đã\s+mở\s+kh[oó]a|mở\s+kh[oó]a\s+thành\s+công|hộp\s+kh[oó]a\s+đồng\s+đã\s+mở|thẻ\s+kho\s+xác\s+nhận|ấn\s+bản\s+đang\s+cầm|thẻ\s+từ\s+kho\s+sách\s+đã\s+bật\s+ra",
    re.IGNORECASE,
)
_BOOK_CLOSEUP_RE = re.compile(
    r"cận\s+cảnh\s+ấn\s+bản|gáy\s+sách|tem\s+lưu\s+chiểu|mã\s+tem\s*:",
    re.IGNORECASE,
)
_BOOK_CLOSE_BTN_RE = re.compile(r"cất\s+lại:.*(?:cận\s+cảnh|ấn\s+bản|vật\s+phẩm)", re.IGNORECASE)
_WHEEL_ACTION_RE = re.compile(r"^bánh\s+số\s+([123])\s*:\s*(tăng|giảm)$", re.IGNORECASE)
_UNLOCK_ACTION_RE = re.compile(r"mở\s+chốt|mở\s+kh[oó]a|unlock", re.IGNORECASE)
_FORM_ERROR_ALERT_RE = re.compile(
    r"biểu\s+mẫu|phiếu\s+ký\s+quỹ|thiếu\s+trường|không\s+hợp\s+lệ|chưa\s+hợp\s+lệ|điền\s+lại|nguồn\s+ví|ví\s+nguồn|cam\s+kết|hoàn\s+trả|xóa\s+trắng|dựng\s+lại",
    re.IGNORECASE,
)
_NON_WALLET_TEXT_RE = re.compile(r"máy\s+thu\s+ngân\s+từ\s+chối|sổ\s+giao\s+dịch\s*:", re.IGNORECASE)


def _read_page_events(memory: Mapping[str, Any], ctx: Mapping[str, Any] | None = None) -> dict[str, bool]:
    """Đọc 3 cờ chuyển trạng thái DOM khách quan (`room_changed`, `alert_appeared`, `form_rebuilt`)."""
    out = {"room_changed": False, "alert_appeared": False, "form_rebuilt": False}
    prog = memory.get("progress_log")
    sources = [
        memory.get("page_events"),
        prog.get("page_events") if isinstance(prog, Mapping) else None,
        ctx.get("page_events") if isinstance(ctx, Mapping) else None,
    ]
    for src in sources:
        if isinstance(src, Mapping):
            for k in out:
                if src.get(k):
                    out[k] = True
    return out


def _resolve_step(snapshot: Snapshot, ctx: Mapping[str, Any] | None) -> int:
    ctx_step = int((ctx or {}).get("step_index") or 0)
    snap_id = str(snapshot.get("snapshot_id") or "")
    m = re.fullmatch(r"s(\d+)", snap_id)
    snap_seq = int(m.group(1)) if m else 0
    if ctx_step <= 0 and snap_seq > 0:
        return snap_seq
    if ctx_step > 0 and snap_seq in (ctx_step * 1000, ctx_step * 1000 + 1):
        return snap_seq
    return ctx_step


def _ensure_containers(memory: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    ensure_memory_structure(memory)
    vf = memory.get("verified_facts")
    if not isinstance(vf, dict):
        converted: dict[str, Any] = {}
        if isinstance(vf, list):
            for idx, item in enumerate(vf, start=1):
                if isinstance(item, Mapping):
                    k = str(item.get("key") or f"fact_{idx}")
                    converted[k] = dict(item)
        memory["verified_facts"] = converted
        vf = converted

    uh = memory.get("unverified_hypotheses")
    if not isinstance(uh, list):
        converted_uh: list[dict[str, Any]] = []
        if isinstance(uh, Mapping):
            for k, item in uh.items():
                if isinstance(item, Mapping):
                    rec = dict(item)
                    rec.setdefault("key", str(k))
                    converted_uh.append(rec)
        memory["unverified_hypotheses"] = converted_uh
        uh = converted_uh
    return vf, uh


def _put_unverified(
    memory: dict[str, Any],
    key: str,
    value: str,
    *,
    step: int,
    exact_text: str = "",
    channel: str = "dom_text",
) -> None:
    """Ghi một quan sát/ứng viên CHƯA qua xác nhận vào ngăn `unverified_hypotheses`."""
    _, uh = _ensure_containers(memory)
    uh[:] = [x for x in uh if not (isinstance(x, dict) and x.get("key") == key)]
    uh.append({
        "key": key,
        "value": value,
        "status": "unverified",
        "evidence": {"channel": channel, "exact_text": exact_text or value, "step": step},
    })


def _remove_unverified_stamp(memory: dict[str, Any], stamp: str) -> None:
    _, uh = _ensure_containers(memory)
    uh[:] = [
        x
        for x in uh
        if not (
            isinstance(x, dict)
            and (x.get("key") == "candidate_stamp" or values_match(x.get("value"), stamp))
        )
    ]


def _put_verified(
    memory: dict[str, Any],
    key: str,
    value: str,
    *,
    durability: str,
    channel: str,
    step: int,
    exact_text: str = "",
    status: str = "verified_active",
) -> None:
    """Ghi một dữ kiện ĐÃ XÁC THỰC vào ngăn `verified_facts` (`durability`: `"durable"` | `"ephemeral"`)."""
    vf, _ = _ensure_containers(memory)
    ev: dict[str, Any] = {"channel": channel, "step": step}
    if exact_text:
        ev["exact_text"] = exact_text
    vf[key] = {
        "key": key,
        "value": value,
        "durability": durability,
        "status": status,
        "evidence": ev,
    }


def _sync_prepopulated_durable_facts(memory: dict[str, Any]) -> None:
    """Bảo toàn dữ kiện bền nạp sẵn (ví dụ chạy lẻ Quầy Thu Ngân với `resume_memory`)."""
    vf, _ = _ensure_containers(memory)
    for flat_key in ("selected_stamp", "wallet_receiver", "deposit_amount"):
        raw_val = memory.get(flat_key)
        if not isinstance(raw_val, (str, int, float)):
            continue
        val_s = str(raw_val).strip()
        if not val_s:
            continue
        if flat_key not in vf:
            _put_verified(
                memory,
                flat_key,
                val_s,
                durability="durable",
                channel="harness_resume",
                step=0,
            )


def _has_verified_stamp(memory: Mapping[str, Any]) -> bool:
    vf = memory.get("verified_facts")
    if isinstance(vf, Mapping):
        for entry in vf.values():
            if not isinstance(entry, Mapping):
                continue
            st = str(entry.get("status") or "verified_active").strip().casefold()
            if st in ("needs_reverify", "unverified", "stale", "invalidated"):
                continue
            val = str(entry.get("value") or "").strip()
            if _STAMP_RE.fullmatch(val):
                return True
    return False


def _compute_wheel_stamp(tried_log: list[dict[str, Any]]) -> tuple[str | None, int]:
    wheels = {1: 0, 2: 0, 3: 0}
    clicks = 0
    for entry in tried_log:
        if not isinstance(entry, Mapping) or not entry.get("ok"):
            continue
        name = str(entry.get("name") or "").strip()
        m = _WHEEL_ACTION_RE.match(name)
        if not m:
            continue
        idx = int(m.group(1))
        direction = 1 if m.group(2).casefold() == "tăng" else -1
        wheels[idx] = (wheels[idx] + direction) % 10
        clicks += 1
    if clicks <= 0:
        return None, 0
    return f"LC-{wheels[2]}{wheels[3]}", clicks


def _get_progress_fields(memory: Mapping[str, Any]) -> tuple[list[str], list[dict[str, Any]]]:
    prog = memory.get("progress_log")
    if isinstance(prog, Mapping):
        rooms = [str(r) for r in (prog.get("rooms_completed") or [])]
        tried = [dict(x) for x in (prog.get("tried_actions_log") or []) if isinstance(x, Mapping)]
        if not tried:
            tried = [dict(x) for x in (memory.get("tried_actions_log") or []) if isinstance(x, Mapping)]
        return rooms, tried
    return [], [dict(x) for x in (memory.get("tried_actions_log") or []) if isinstance(x, Mapping)]


def _extract_wallet_and_drawer_facts(
    memory: dict[str, Any],
    text: str,
    refs: list[Mapping[str, Any]],
    step: int,
) -> None:
    m_digit = _DRAWER_DIGIT_RE.search(text)
    if m_digit:
        _put_verified(
            memory,
            "drawer_digit",
            f"Ngăn kệ số: {m_digit.group(1)}",
            durability="durable",
            channel="dom_text",
            step=step,
            exact_text=m_digit.group(0),
        )

    has_form_controls = any(
        r.get("role") in _FORM_ROLES or r.get("tag") in _FORM_TAGS
        for r in refs
    )
    is_wallet_closeup = any(
        r.get("role") == "button" and _WALLET_CLOSE_RE.search(str(r.get("name") or ""))
        for r in refs
    )
    has_wallet_text = bool(_WALLET_VIEW_RE.search(text))
    is_non_wallet = bool(_NON_WALLET_TEXT_RE.search(text))

    if not (is_wallet_closeup or (has_wallet_text and not has_form_controls and not is_non_wallet)):
        return

    m_recv = _RECEIVER_LABELED_RE.search(text) or _RECEIVER_TK_RE.search(text) or _RECEIVER_TK_CI_RE.search(text)
    if m_recv:
        recv_val = m_recv.group(1).strip().upper()
        _put_verified(
            memory,
            "wallet_receiver",
            recv_val,
            durability="durable",
            channel="dom_text",
            step=step,
            exact_text=m_recv.group(0),
        )
        memory["wallet_receiver"] = recv_val

    m_dep = _DEPOSIT_RE.search(text)
    if m_dep:
        digits = re.sub(r"\D", "", m_dep.group(1))
        if digits:
            _put_verified(
                memory,
                "deposit_amount",
                digits,
                durability="durable",
                channel="dom_text",
                step=step,
                exact_text=m_dep.group(0),
            )
            memory["deposit_amount"] = digits


def _update_stamp_lifecycle(
    memory: dict[str, Any],
    text: str,
    refs: list[Mapping[str, Any]],
    statuses: list[str],
    alerts: list[str],
    events: Mapping[str, bool],
    rooms_completed: list[str],
    tried_log: list[dict[str, Any]],
    step: int,
) -> None:
    combined = f"{text}\n" + "\n".join(statuses)
    has_locked = bool(_LOCKED_RE.search(combined))
    has_unlocked = bool(_UNLOCKED_RE.search(combined)) or any(
        re.search(r"đã\s+mở", s, re.IGNORECASE) for s in statuses
    )
    is_explicitly_unlocked = has_unlocked and not has_locked

    seen_candidates: list[str] = list(memory.get("_seen_candidate_stamps") or [])

    # 1. Bằng chứng mở khóa tường minh trên DOM / status (Nhóm phép thử A & unit test)
    if is_explicitly_unlocked:
        m_text = _STAMP_RE.search(text)
        m_status = _STAMP_RE.search(" ".join(statuses))
        stamp = ""
        channel = "action_result"
        exact_text = ""
        if m_text:
            stamp = m_text.group(1).upper()
            channel = "dom_text"
            exact_text = m_text.group(0)
        elif m_status:
            stamp = m_status.group(1).upper()
            channel = "action_result"
            exact_text = m_status.group(0)
        elif seen_candidates:
            stamp = seen_candidates[-1]
            channel = "action_result"
            exact_text = stamp

        if stamp:
            _put_verified(
                memory,
                "selected_stamp",
                stamp,
                durability="durable",
                channel=channel,
                step=step,
                exact_text=exact_text,
            )
            memory["selected_stamp"] = stamp
            _remove_unverified_stamp(memory, stamp)
            return

    # 2. Bằng chứng mở khóa qua chuyển phòng thực tế trong phiên 4 phòng (chỉ khi có thao tác mở khóa thành công)
    if (
        not _has_verified_stamp(memory)
        and events.get("room_changed")
        and not alerts
        and tried_log
        and seen_candidates
    ):
        prev_done = memory.get("_candidate_seen_at_completed")
        if prev_done is not None and len(rooms_completed) > int(prev_done):
            last_act = tried_log[-1]
            last_ok = bool(last_act.get("ok"))
            unlock_in_m1 = (
                str(last_act.get("room") or "") == "m1"
                or bool(_UNLOCK_ACTION_RE.search(str(last_act.get("name") or "")))
            )
            if last_ok and unlock_in_m1:
                wheel_stamp, wheel_clicks = _compute_wheel_stamp(tried_log)
                if wheel_clicks > 0 and wheel_stamp and wheel_stamp in seen_candidates:
                    promoted = wheel_stamp
                else:
                    promoted = seen_candidates[-1]
                _put_verified(
                    memory,
                    "selected_stamp",
                    promoted,
                    durability="durable",
                    channel="action_result",
                    step=step,
                    exact_text=promoted,
                )
                memory["selected_stamp"] = promoted
                _remove_unverified_stamp(memory, promoted)
                return

    # 3. Nhìn thấy mã tem trên gáy sách khi Hộp khóa đồng CHƯA mở -> chỉ ghi `unverified_hypotheses`
    has_form_controls = any(
        r.get("role") in _FORM_ROLES or r.get("tag") in _FORM_TAGS
        for r in refs
    )
    is_book_closeup = (
        any(
            r.get("role") == "button" and _BOOK_CLOSE_BTN_RE.search(str(r.get("name") or ""))
            for r in refs
        )
        or any(
            r.get("role") == "img" and "(cận cảnh)" in str(r.get("name") or "").casefold()
            for r in refs
        )
        or (bool(_BOOK_CLOSEUP_RE.search(text)) and not has_form_controls)
    )

    if is_book_closeup and not is_explicitly_unlocked:
        m_book = _STAMP_RE.search(text)
        if m_book:
            cand = m_book.group(1).upper()
            _put_unverified(
                memory,
                "candidate_stamp",
                cand,
                step=step,
                exact_text=m_book.group(0),
                channel="dom_text",
            )
            if cand not in seen_candidates:
                seen_candidates.append(cand)
            else:
                seen_candidates.remove(cand)
                seen_candidates.append(cand)
            memory["_seen_candidate_stamps"] = seen_candidates
            memory["_candidate_seen_at_completed"] = len(rooms_completed)


def _update_form_lifecycle(
    memory: dict[str, Any],
    refs: list[Mapping[str, Any]],
    alerts: list[str],
    statuses: list[str],
    events: Mapping[str, bool],
    tried_log: list[dict[str, Any]],
    ctx: Mapping[str, Any] | None,
    step: int,
) -> None:
    vf, _ = _ensure_containers(memory)

    if events.get("room_changed"):
        memory["_form_dirty"] = False
        memory["_form_refilled_for_alert"] = ""
        memory["_form_dirty_alert"] = ""
        vf.pop("_form_state", None)

    form_controls = [
        r
        for r in refs
        if r.get("role") in _FORM_ROLES or r.get("tag") in _FORM_TAGS
    ]
    non_otp_controls = [
        r for r in form_controls if str(r.get("autocomplete") or "").strip().lower() != "one-time-code"
    ]
    has_aria_invalid = any(bool(r.get("aria_invalid")) for r in non_otp_controls)
    alert_blob = " | ".join(alerts)
    is_form_error_alert = bool(_FORM_ERROR_ALERT_RE.search(alert_blob))

    already_dirty = bool(memory.get("_form_dirty"))
    already_refilled_same_alert = bool(
        alert_blob and alert_blob == str(memory.get("_form_refilled_for_alert") or "")
    )

    should_demote = (
        bool(events.get("form_rebuilt"))
        or (bool(events.get("alert_appeared")) and (bool(non_otp_controls) or is_form_error_alert))
        or (has_aria_invalid and not already_dirty and not already_refilled_same_alert)
    )

    if should_demote:
        for entry in vf.values():
            if isinstance(entry, dict) and entry.get("durability") == "ephemeral":
                entry["status"] = "needs_reverify"
        _put_verified(
            memory,
            "_form_state",
            "form_needs_reverify",
            durability="ephemeral",
            channel="page_event",
            step=step,
            status="needs_reverify",
        )
        same_dirty_alert = already_dirty and bool(alert_blob) and alert_blob == str(memory.get("_form_dirty_alert") or "")
        memory["_form_dirty"] = True
        if not same_dirty_alert:
            memory["_form_dirty_log_len"] = len(tried_log)
            memory["_form_dirty_alert"] = alert_blob
        memory["_form_refilled_for_alert"] = ""
        return

    if not already_dirty:
        return

    # Kiểm tra biểu mẫu đã được điền lại đầy đủ chưa (phục hồi về `verified_active`)
    checkboxes = [
        r
        for r in non_otp_controls
        if r.get("role") == "checkbox" or r.get("input_type") == "checkbox"
    ]
    all_checkboxes_checked = all(r.get("checked") is True for r in checkboxes)

    # Nhánh 1: Trang sạch lỗi & có xác nhận đã điền lại / đối chiếu Sổ (Nhóm D & C2 positive)
    if not alerts and not has_aria_invalid and all_checkboxes_checked:
        form_values = (ctx or {}).get("form_values") if isinstance(ctx, Mapping) else None
        has_values = isinstance(form_values, Mapping) and len(form_values) >= 3
        if statuses or has_values or not non_otp_controls:
            _put_verified(
                memory,
                "_form_state",
                "form_ready",
                durability="ephemeral",
                channel="page_event",
                step=step,
                status="verified_active",
            )
            memory["_form_dirty"] = False
            memory["_form_refilled_for_alert"] = ""
            return

    # Nhánh 2: Phiên thật (vd. public_case_2 nơi role="alert" & aria-invalid vẫn giữ tới khi bấm gửi)
    if non_otp_controls and all_checkboxes_checked:
        dirty_idx = int(memory.get("_form_dirty_log_len") or 0)
        refill_entries = [
            e
            for e in tried_log[dirty_idx:]
            if isinstance(e, Mapping)
            and e.get("ok")
            and e.get("action_type") in ("fill_ref", "select_ref", "check_ref")
        ]
        refilled_keys = {
            str(e.get("fingerprint") or f"{e.get('action_type')}|{e.get('name')}")
            for e in refill_entries
        }
        if len(refilled_keys) >= len(non_otp_controls):
            _put_verified(
                memory,
                "_form_state",
                "form_ready",
                durability="ephemeral",
                channel="action_result",
                step=step,
                status="verified_active",
            )
            memory["_form_dirty"] = False
            memory["_form_refilled_for_alert"] = alert_blob


def update_memory(
    snapshot: Snapshot,
    memory: dict[str, Any],
    ctx: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Chưng cất dữ kiện từ `snapshot` vào Bộ nhớ 3 ngăn (`verified_facts`, `unverified_hypotheses`, `progress_log`).

    Kiểm nhanh riêng tệp này (Quick Unit Test):
      python -m pytest -q tests/public -k Memory   # $0, thuần Python < 0.1s không cần mở trình duyệt

    Tiêu chí kiểm chứng:
      - Hàm thuần Python (không nhận `page`, không import `perception.py`), trả về `dict` bộ nhớ đã cập nhật.
      - Nhóm A: mã tem `LC-xx` khi Hộp khóa đồng ĐANG KHÓA chỉ nằm trong `unverified_hypotheses`; chỉ thăng cấp
        lên `verified_facts` (`durability="durable"`) khi có bằng chứng mở khóa thành công.
      - Nhóm D: khi `alert_appeared` / `form_rebuilt` bật, hạ trạng thái biểu mẫu (`ephemeral`) sang
        `status="needs_reverify"` nhưng GIỮ NGUYÊN mọi dữ kiện bền (`durable`) xuyên phòng.
    """
    _ensure_containers(memory)
    _sync_prepopulated_durable_facts(memory)

    text = str(snapshot.get("text") or "")
    refs = [r for r in (snapshot.get("refs") or []) if isinstance(r, Mapping)]
    alerts = [str(a).strip() for a in (snapshot.get("alerts") or []) if str(a).strip()]
    statuses = [str(s).strip() for s in (snapshot.get("statuses") or []) if str(s).strip()]
    step = _resolve_step(snapshot, ctx)
    events = _read_page_events(memory, ctx)
    rooms_completed, tried_log = _get_progress_fields(memory)

    _extract_wallet_and_drawer_facts(memory, text, refs, step)
    _update_stamp_lifecycle(
        memory,
        text,
        refs,
        statuses,
        alerts,
        events,
        rooms_completed,
        tried_log,
        step,
    )
    _update_form_lifecycle(
        memory,
        refs,
        alerts,
        statuses,
        events,
        tried_log,
        ctx,
        step,
    )
    return memory
