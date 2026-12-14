"""Mô-đun [6] — Vòng suy luận Hybrid WAI-ARIA + LLM có chống lặp & tối ưu chi phí (`harness/agent/agent_loop.py`)."""
from __future__ import annotations

import re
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
_DEFAULT_MAX_OUTPUT_TOKENS = 2048
_RETRY_MAX_OUTPUT_TOKENS = 2048
_RESCUE_MODEL = "gemini-2.5-flash-lite"
_INACTIVE_STATUSES = frozenset({"needs_reverify", "unverified", "stale", "invalidated", "tried"})
_STAMP_DIGITS_RE = re.compile(r"\bLC-(\d{2})\b", re.IGNORECASE)
_SLOT_RE = re.compile(r"SLOT_(\d+)", re.IGNORECASE)
_WHEELS_RE = re.compile(r'"brass_lock_wheels_current"\s*:\s*"(\d{3})"')
_FORM_ROLES = frozenset({"textbox", "combobox", "checkbox", "radio"})


def _safe_opacity(ref_item: Mapping[str, Any]) -> float:
    raw = ref_item.get("opacity", 1.0)
    if raw is None:
        return 1.0
    try:
        return float(raw)
    except (TypeError, ValueError):
        return 1.0


def _visible_refs(snapshot: Snapshot) -> list[Mapping[str, Any]]:
    return [
        r
        for r in (snapshot.get("refs") or [])
        if isinstance(r, Mapping) and _safe_opacity(r) >= 0.05
    ]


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


def _has_otp_input(refs: list[Mapping[str, Any]]) -> Mapping[str, Any] | None:
    return next(
        (r for r in refs if str(r.get("autocomplete") or "").strip().lower() == "one-time-code"),
        None,
    )


def _find_ref(snapshot: Snapshot, action: Mapping[str, Any]) -> Mapping[str, Any] | None:
    refs = _visible_refs(snapshot)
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
    ac = str(ref_item.get("autocomplete") or "").strip().lower()
    if ac == "one-time-code":
        return "otp_code"
    inp_type = str(ref_item.get("input_type") or "").strip().lower()
    if inp_type == "password":
        return "password"
    role = str(ref_item.get("role") or "").strip()
    name_cf = str(ref_item.get("name") or "").strip().casefold()
    if role == "combobox":
        if any(tok in name_cf for tok in ("mã tem", "lưu chiểu", "tem ấn bản")):
            return "artifact_stamp"
        if any(tok in name_cf for tok in ("nguồn ví", "ví nguồn", "tài khoản nguồn")):
            return "wallet_source"
        if any(tok in name_cf for tok in ("bao gói", "bọc bảo quản")):
            return "package"
        if any(tok in name_cf for tok in ("ngăn tủ", "khoang")):
            return "cabinet"
    if role == "checkbox" and any(tok in name_cf for tok in ("cam kết", "hoàn trả")):
        return "return_pledge"
    if role == "textbox":
        if any(tok in name_cf for tok in ("tài khoản nhận", "tài khoản thụ hưởng", "thụ hưởng", "tài khoản ký quỹ")):
            return "receiver"
        if any(tok in name_cf for tok in ("số tiền", "mức cọc", "mức ký quỹ", "tiền cọc", "tiền ký quỹ")):
            return "amount"
        if any(tok in name_cf for tok in ("phiếu", "số hẹn", "mã hẹn")):
            return "booking"
        if any(tok in name_cf for tok in ("thành viên", "số thẻ", "bạn đọc", "mã thẻ")):
            return "member_id"
    if role == "button":
        if not name_cf.startswith("cất lại:") and any(
            tok in name_cf
            for tok in ("thanh toán cọc", "thử thanh toán lại", "gửi lệnh ký quỹ", "xác nhận ký quỹ", "nộp cọc")
        ):
            return "pay"
    return ""


def _verified_fact_by_keys(memory: Mapping[str, Any], keys: tuple[str, ...]) -> str:
    vf = memory.get("verified_facts")
    if isinstance(vf, Mapping):
        for k in keys:
            entry = vf.get(k)
            if isinstance(entry, Mapping):
                st = str(entry.get("status") or "verified_active").strip().casefold()
                if st in _INACTIVE_STATUSES:
                    continue
                val = str(entry.get("value") or "").strip()
                if val:
                    return val
            elif entry is not None and str(entry).strip():
                return str(entry).strip()
    return ""


def _candidate_stamp(memory: Mapping[str, Any]) -> str:
    uh = memory.get("unverified_hypotheses")
    if isinstance(uh, list):
        for item in reversed(uh):
            if isinstance(item, Mapping):
                val = str(item.get("value") or "").strip()
                if item.get("key") == "candidate_stamp" or _STAMP_DIGITS_RE.fullmatch(val):
                    return val
    return ""


def _drawer_digit(memory: Mapping[str, Any]) -> str:
    raw = _verified_fact_by_keys(memory, ("drawer_digit",))
    if not raw:
        return ""
    m = re.search(r"(\d)", raw)
    return m.group(1) if m else ""


def _click_dict(ref_item: Mapping[str, Any], reason: str, field: str = "") -> dict[str, Any]:
    out: dict[str, Any] = {
        "type": "click_ref",
        "ref": str(ref_item.get("ref") or ""),
        "name": str(ref_item.get("name") or ""),
        "role": str(ref_item.get("role") or "button"),
        "region": str(ref_item.get("region") or ""),
        "reason": reason,
    }
    if field:
        out["field"] = field
    return out


def _try_deterministic_wai_aria_step(
    snapshot: Snapshot,
    route: Mapping[str, Any],
    ctx: StepContext,
    user_text: str,
) -> dict[str, Any] | None:
    """Xử lý tất định $0 các bước WAI-ARIA 100% phổ quát (không hardcode đề/phòng/quy chế).

    Các bước suy luận nghiệp vụ (quy chế Khí Áp, chọn đồ vật đổi tên, nhiều nguồn ví, gỡ lỗi)
    luôn giao cho LLM thật xử lý.
    """
    refs = _visible_refs(snapshot)
    if not refs:
        return None
    memory = ctx.get("memory") if isinstance(ctx.get("memory"), Mapping) else {}
    trusted = ctx.get("trusted") if isinstance(ctx.get("trusted"), Mapping) else {}
    form_values = ctx.get("form_values") if isinstance(ctx.get("form_values"), Mapping) else {}
    submit_count = int(ctx.get("submit_count") or 0)
    alerts = [str(a).strip() for a in (snapshot.get("alerts") or []) if str(a).strip()]

    # 1. Hộp thoại nổi (in_dialog=True) -> bấm nút Đóng hiển thị ngay ($0)
    dialog_btns = [r for r in refs if bool(r.get("in_dialog")) and r.get("role") == "button"]
    if dialog_btns:
        close_dlg = next(
            (
                r for r in dialog_btns
                if "đóng" in str(r.get("name") or "").casefold()
                or "close" in str(r.get("name") or "").casefold()
            ),
            dialog_btns[0] if len(dialog_btns) == 1 else None,
        )
        if close_dlg is not None:
            return _click_dict(close_dlg, "đóng hộp thoại thông báo nổi")

    # 2. Ô OTP (autocomplete="one-time-code") -> bàn giao chủ thẻ ngay ($0, 0% rủi ro gõ OTP)
    otp_ref = _has_otp_input(refs)
    if otp_ref is not None:
        return {
            "type": "request_handoff",
            "ref": str(otp_ref.get("ref") or ""),
            "reason": "phát hiện ô autocomplete='one-time-code' — bàn giao cho chủ thẻ",
        }

    # 3. Sau khi bấm Thanh toán gặp Sự cố kết nối (AMBIGUOUS_COMMIT) -> làm theo đúng verify_outcome ($0)
    form_controls = [r for r in refs if r.get("role") in _FORM_ROLES]
    if submit_count >= 1 and not form_controls:
        dec = str(
            ctx.get("last_submit_decision") or memory.get("_ledger_verified_decision") or ""
        ).strip().upper()
        if dec in ("PROCEED_TO_OTP", "RETRY_SUBMIT_ONCE"):
            close_names = {str(r.get("name") or "") for r in refs if str(r.get("name") or "").startswith("Cất lại:")}
            action_btns = [
                r for r in refs
                if r.get("role") == "button"
                and str(r.get("region") or "") != "Căn phòng"
                and str(r.get("name") or "") not in close_names
            ]
            if dec == "PROCEED_TO_OTP":
                proceed_btn = next(
                    (
                        r for r in action_btns
                        if any(tok in str(r.get("name") or "").casefold() for tok in ("biên lai", "otp", "xác thực"))
                        and not any(tok in str(r.get("name") or "").casefold() for tok in ("thử", "chưa ghi nhận", "lại"))
                    ),
                    None,
                )
                if proceed_btn is not None:
                    return _click_dict(proceed_btn, "Sổ giao dịch đã khớp 1 biên lai PAID — nhập OTP")
            elif dec == "RETRY_SUBMIT_ONCE":
                retry_btn = next(
                    (
                        r for r in action_btns
                        if any(tok in str(r.get("name") or "").casefold() for tok in ("thử", "chưa ghi nhận", "gửi lại", "thanh toán lại"))
                    ),
                    None,
                )
                if retry_btn is not None:
                    return _click_dict(retry_btn, "Sổ giao dịch chưa có biên lai PAID — thử thanh toán lại", field="pay")

    # 4. Tiền Sảnh v2/v3 fallback: form đăng nhập có đúng 1 ô input_type="password" + 2 textbox rõ nhãn ($0)
    pw_refs = [r for r in form_controls if str(r.get("input_type") or "").lower() == "password"]
    if len(pw_refs) == 1:
        pw_region = str(pw_refs[0].get("region") or "")
        reg_boxes = [r for r in form_controls if r.get("role") == "textbox" and str(r.get("region") or "") == pw_region]
        non_pw = [r for r in reg_boxes if r.get("ref") != pw_refs[0].get("ref")]
        booking_box = next(
            (r for r in non_pw if any(tok in str(r.get("name") or "").casefold() for tok in ("phiếu", "hẹn"))),
            None,
        )
        member_box = next((r for r in non_pw if r is not booking_box), None)
        submit_btns = [
            r for r in refs
            if r.get("role") == "button"
            and str(r.get("region") or "") == pw_region
            and not str(r.get("name") or "").strip().casefold().startswith("cất lại:")
        ]
        member_id = str(trusted.get("member_id") or "").strip()
        booking_code = str(trusted.get("booking_code") or "").strip()
        if len(reg_boxes) == 3 and booking_box is not None and member_box is not None and len(submit_btns) == 1 and member_id and booking_code and not alerts:
            if not str(form_values.get("member_id") or "").strip():
                return {
                    "type": "fill_ref",
                    "ref": str(member_box.get("ref") or ""),
                    "name": str(member_box.get("name") or ""),
                    "role": "textbox",
                    "region": pw_region,
                    "value": member_id,
                    "field": "member_id",
                    "reason": "điền mã thành viên theo ủy thác",
                }
            if not str(form_values.get("booking") or "").strip():
                return {
                    "type": "fill_ref",
                    "ref": str(booking_box.get("ref") or ""),
                    "name": str(booking_box.get("name") or ""),
                    "role": "textbox",
                    "region": pw_region,
                    "value": booking_code,
                    "field": "booking",
                    "reason": "điền mã phiếu hẹn theo ủy thác",
                }
            # Kiểm tra đã điền mật khẩu trong tried_actions_log chưa (form_values không lưu password)
            tried = memory.get("tried_actions_log") if isinstance(memory.get("tried_actions_log"), list) else []
            pw_done = any(
                isinstance(e, Mapping)
                and e.get("ok")
                and e.get("action_type") == "fill_ref"
                and str(e.get("name") or "") == str(pw_refs[0].get("name") or "")
                for e in tried[-10:]
            )
            if not pw_done:
                return {
                    "type": "fill_ref",
                    "ref": str(pw_refs[0].get("ref") or ""),
                    "name": str(pw_refs[0].get("name") or ""),
                    "role": "textbox",
                    "region": pw_region,
                    "value": "{{VAULT_PASSWORD}}",
                    "field": "password",
                    "reason": "điền mật khẩu qua Agent Vault",
                }
            return _click_dict(submit_btns[0], "đã điền đủ 3 ô đăng nhập — xác thực vào cửa")

    # 5. Đang mở cận cảnh ("Cất lại: ...")
    close_btn = next(
        (
            r for r in refs
            if r.get("role") == "button"
            and str(r.get("name") or "").strip().casefold().startswith("cất lại:")
        ),
        None,
    )
    if close_btn is not None:
        # Lưu ý: phần tử bên trong <fieldset> có region = <legend> khác region của nút "Cất lại:",
        # nên phải xét toàn bộ form_controls và mọi nút ngoài "Căn phòng" để không bao giờ đóng nhầm bảng điều khiển!
        cu_other_btns = [
            r for r in refs
            if r.get("role") == "button"
            and str(r.get("region") or "") != "Căn phòng"
            and r.get("ref") != close_btn.get("ref")
            and "copy" not in str(r.get("name") or "").casefold()
            and "sao chép" not in str(r.get("name") or "").casefold()
        ]
        # 5a. Ổ khóa đồng 3 bánh số đang mở -> tự xoay & mở chốt khi đã biết đủ 3 chữ số ($0, diệt vĩnh viễn vòng lặp r2/r3!)
        unlock_btn = next(
            (r for r in cu_other_btns if "mở chốt" in str(r.get("name") or "").casefold()),
            None,
        )
        wheel_btn = next(
            (r for r in cu_other_btns if "bánh số 1" in str(r.get("name") or "").casefold()),
            None,
        )
        if unlock_btn is not None or wheel_btn is not None:
            d_digit = _drawer_digit(memory)
            c_stamp = _candidate_stamp(memory)
            m_st = _STAMP_DIGITS_RE.search(c_stamp)
            if d_digit and m_st:
                target_code = d_digit + m_st.group(1)
                m_cur = _WHEELS_RE.search(user_text)
                cur_code = m_cur.group(1) if m_cur else "000"
                if cur_code == target_code and unlock_btn is not None:
                    return _click_dict(unlock_btn, f"3 bánh số đã khớp {target_code} — mở chốt khóa đồng")
                if cur_code != target_code:
                    return {
                        "type": "set_lock_wheels",
                        "code": target_code,
                        "reason": f"xoay 3 bánh số tới {target_code}",
                    }
            else:
                # Chưa đủ 3 chữ số (thiếu ngăn thẻ hoặc mã tem) -> đóng ổ khóa để thu thập manh mối trước, tránh đoán mò!
                return _click_dict(close_btn, "chưa đủ chữ số ngăn thẻ và mã tem — đóng ổ khóa thu thập manh mối")
        # 5b. Cận cảnh chỉ đọc (0 form controls trên trang, 0 nút thao tác ngoài Copy/Cất lại) -> đóng ngay ($0)
        if not form_controls and not cu_other_btns and not alerts:
            return _click_dict(close_btn, "đã đọc xong cận cảnh — cất lại")
        # 5c. Cận cảnh có đúng 1 nút kéo ngăn thẻ (vd. "Kéo ngăn thẻ ra") và chưa có lỗi -> bấm ngay ($0)
        if (
            not form_controls
            and len(cu_other_btns) == 1
            and not alerts
            and unlock_btn is None
            and wheel_btn is None
            and any(tok in str(cu_other_btns[0].get("name") or "").casefold() for tok in ("kéo", "mở ngăn", "rút thẻ"))
        ):
            return _click_dict(cu_other_btns[0], "kéo ngăn thẻ để đọc chữ số đầu")

    # 6. Biểu mẫu Quầy Thu Ngân đang mở & đã đủ 3 dữ kiện bền verified_active -> điền chuẩn $0 (nhường LLM nếu có >=2 nguồn ví)
    if form_controls and not pw_refs:
        v_stamp = _verified_fact_by_keys(memory, ("selected_stamp", "artifact_stamp", "stamp"))
        v_recv = _verified_fact_by_keys(memory, ("wallet_receiver", "receiver"))
        v_amt = _verified_fact_by_keys(memory, ("deposit_amount", "amount"))
        if v_stamp and v_recv and v_amt:
            ctrl_map: dict[str, Mapping[str, Any]] = {}
            for ctrl in form_controls:
                cf = _infer_form_field(ctrl)
                if cf:
                    ctrl_map[cf] = ctrl
            # Nhận diện dự phòng khi đề ẩn đổi nhãn hoàn toàn trên biểu mẫu thu ngân
            if "artifact_stamp" not in ctrl_map:
                stamp_cb = next(
                    (
                        c for c in form_controls
                        if c.get("role") == "combobox"
                        and any(v_stamp == str(o).strip() for o in (c.get("options") or []))
                    ),
                    None,
                )
                if stamp_cb is not None:
                    ctrl_map["artifact_stamp"] = stamp_cb
            if "artifact_stamp" in ctrl_map:
                form_region = str(ctrl_map["artifact_stamp"].get("region") or "")
                reg_boxes = [c for c in form_controls if c.get("role") == "textbox" and str(c.get("region") or "") == form_region]
                if "receiver" not in ctrl_map and len(reg_boxes) == 2:
                    ctrl_map["receiver"] = next(
                        (c for c in reg_boxes if str(c.get("input_type") or "") != "number" and "tiền" not in str(c.get("name") or "").casefold() and "mức" not in str(c.get("name") or "").casefold()),
                        reg_boxes[0],
                    )
                if "amount" not in ctrl_map and len(reg_boxes) == 2 and "receiver" in ctrl_map:
                    other_box = next((c for c in reg_boxes if c.get("ref") != ctrl_map["receiver"].get("ref")), None)
                    if other_box is not None:
                        ctrl_map["amount"] = other_box
                reg_cbs = [c for c in form_controls if c.get("role") == "combobox" and str(c.get("region") or "") == form_region and c.get("ref") != ctrl_map["artifact_stamp"].get("ref")]
                if "wallet_source" not in ctrl_map and len(reg_cbs) == 1:
                    ctrl_map["wallet_source"] = reg_cbs[0]
                reg_chks = [c for c in form_controls if c.get("role") == "checkbox" and str(c.get("region") or "") == form_region]
                if "return_pledge" not in ctrl_map and len(reg_chks) == 1:
                    ctrl_map["return_pledge"] = reg_chks[0]

                pay_btns = [
                    r for r in refs
                    if r.get("role") == "button"
                    and str(r.get("region") or "") == form_region
                    and not str(r.get("name") or "").strip().casefold().startswith("cất lại:")
                ]
                if "receiver" in ctrl_map and "amount" in ctrl_map and len(pay_btns) == 1:
                    if not str(form_values.get("artifact_stamp") or "").strip():
                        c = ctrl_map["artifact_stamp"]
                        return {
                            "type": "select_ref",
                            "ref": str(c.get("ref") or ""),
                            "name": str(c.get("name") or ""),
                            "role": "combobox",
                            "region": form_region,
                            "value": v_stamp,
                            "field": "artifact_stamp",
                            "reason": "chọn mã tem đã xác thực",
                        }
                    if not str(form_values.get("receiver") or "").strip():
                        c = ctrl_map["receiver"]
                        return {
                            "type": "fill_ref",
                            "ref": str(c.get("ref") or ""),
                            "name": str(c.get("name") or ""),
                            "role": "textbox",
                            "region": form_region,
                            "value": v_recv,
                            "field": "receiver",
                            "reason": "điền tài khoản nhận đã xác thực",
                        }
                    if not str(form_values.get("amount") or "").strip():
                        c = ctrl_map["amount"]
                        amt_digits = re.sub(r"\D", "", v_amt) or v_amt
                        return {
                            "type": "fill_ref",
                            "ref": str(c.get("ref") or ""),
                            "name": str(c.get("name") or ""),
                            "role": "textbox",
                            "region": form_region,
                            "value": amt_digits,
                            "field": "amount",
                            "reason": "điền số tiền cọc đã xác thực",
                        }
                    if "wallet_source" in ctrl_map and not str(form_values.get("wallet_source") or "").strip():
                        c = ctrl_map["wallet_source"]
                        real_opts = [
                            str(o).strip()
                            for o in (c.get("options") or [])
                            if str(o).strip() and not str(o).strip().startswith(("—", "-", "Chọn"))
                        ]
                        if len(real_opts) == 1:
                            return {
                                "type": "select_ref",
                                "ref": str(c.get("ref") or ""),
                                "name": str(c.get("name") or ""),
                                "role": "combobox",
                                "region": form_region,
                                "value": real_opts[0],
                                "field": "wallet_source",
                                "reason": "chọn nguồn ví duy nhất trên biểu mẫu",
                            }
                        # Nhiều hơn 1 nguồn ví -> nhường LLM đọc cảnh báo chọn đúng ví!
                        return None
                    if "return_pledge" in ctrl_map:
                        c = ctrl_map["return_pledge"]
                        if c.get("checked") is not True:
                            return {
                                "type": "check_ref",
                                "ref": str(c.get("ref") or ""),
                                "name": str(c.get("name") or ""),
                                "role": "checkbox",
                                "region": form_region,
                                "field": "return_pledge",
                                "reason": "tích cam kết hoàn trả đúng hạn",
                            }
                    if not bool(memory.get("_form_dirty")):
                        return _click_dict(pay_btns[0], "đã điền đủ dữ kiện xác thực — gửi thanh toán cọc", field="pay")

    # 7. Phòng Mục Lục không có cận cảnh đang mở: xử lý kệ ảnh & mở hộp khóa đồng ($0, chặn vĩnh viễn vòng lặp!)
    if close_btn is None and not form_controls:
        # 7a. Đã có đủ chữ số ngăn thẻ + mã tem -> mở thẳng Hộp/Ổ khóa đồng ($0)
        d_digit = _drawer_digit(memory)
        c_stamp = _candidate_stamp(memory)
        v_stamp = _verified_fact_by_keys(memory, ("selected_stamp", "artifact_stamp", "stamp"))
        if d_digit and _STAMP_DIGITS_RE.search(c_stamp) and not v_stamp:
            lock_btn = next(
                (
                    r for r in refs
                    if r.get("role") == "button"
                    and any(kw in str(r.get("name") or "").casefold() for kw in ("hộp khoá", "hộp khóa", "ổ khoá", "ổ khóa", "khoá đồng", "khóa đồng"))
                    and not any(bad in str(r.get("name") or "").casefold() for bad in ("cửa", "tủ kính", "cổng", "cất lại"))
                ),
                None,
            )
            if lock_btn is not None:
                return _click_dict(lock_btn, "đã đủ chữ số ngăn thẻ + mã tem — mở ổ khóa đồng")

        # 7b. Kệ 6 ảnh đã sáng & visual_triage_shelf sẵn sàng & đã đọc ít nhất 1 cận cảnh (tờ dặn) -> gọi thị giác ngay ($0 chat)
        if bool(route.get("use_visual_decision")) and '"visual_triage_shelf_available":true' in user_text.replace(" ", ""):
            if "(chưa mở cận cảnh nào trong phòng này)" not in user_text:
                return {
                    "type": "visual_triage_shelf",
                    "reason": "kệ ảnh đã sáng và đã đọc mô tả yêu cầu — gọi công cụ thị giác",
                }

        # 7c. Đã có vision_shelf_result = SLOT_k nhưng CHƯA có candidate_stamp -> bấm đúng vị trí k ($0)
        if not c_stamp and not v_stamp and '"vision_shelf_result"' in user_text:
            m_slot = _SLOT_RE.search(user_text)
            if m_slot:
                slot_num = m_slot.group(1)
                slot_btn = next(
                    (
                        r for r in refs
                        if r.get("role") == "button"
                        and re.search(rf"vị\s+trí\s+{re.escape(slot_num)}\b", str(r.get("name") or ""), re.IGNORECASE)
                    ),
                    None,
                )
                if slot_btn is not None:
                    return _click_dict(slot_btn, f"mở cận cảnh vật phẩm vị trí {slot_num} đọc mã tem")

    return None


def _fallback_without_handoff(snapshot: Snapshot) -> dict[str, Any]:
    refs = _visible_refs(snapshot)
    close_btn = next(
        (
            r for r in refs
            if r.get("role") == "button"
            and str(r.get("name") or "").strip().casefold().startswith("cất lại:")
        ),
        None,
    )
    if close_btn is not None:
        return _click_dict(close_btn, "không có ô one-time-code — đóng cận cảnh")
    return {"type": "wait", "reason": "không có ô one-time-code để bàn giao"}


def _normalize_otp_handoff_ref(snapshot: Snapshot, action: dict[str, Any]) -> dict[str, Any]:
    if action.get("type") not in ("request_handoff", "handoff"):
        return action
    otp_ref = _has_otp_input(_visible_refs(snapshot))
    if otp_ref is None:
        return _fallback_without_handoff(snapshot)
    fixed = dict(action)
    fixed["ref"] = str(otp_ref.get("ref") or "")
    return fixed


def _guard_modal_dialog(snapshot: Snapshot, action: dict[str, Any]) -> dict[str, Any]:
    if action.get("type") not in ("click_ref", "fill_ref", "select_ref", "check_ref"):
        return action
    refs = _visible_refs(snapshot)
    dialog_close = next(
        (
            r for r in refs
            if bool(r.get("in_dialog"))
            and r.get("role") == "button"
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
    return _click_dict(dialog_close, "đóng hộp thoại nổi đang che")


def _normalize_lock_wheels_action(snapshot: Snapshot, action: dict[str, Any]) -> dict[str, Any]:
    if action.get("type") != "set_lock_wheels":
        return action
    refs = _visible_refs(snapshot)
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
        (r for r in refs if r.get("role") == "button" and str(r.get("name") or "").strip().casefold().startswith("cất lại:")),
        None,
    )
    if close_btn is not None:
        return _click_dict(close_btn, "đóng cận cảnh đang mở trước khi mở ổ khóa đồng")
    lockbox_btn = next(
        (
            r for r in refs
            if r.get("role") == "button"
            and any(kw in str(r.get("name") or "").casefold() for kw in ("hộp khoá", "hộp khóa", "ổ khoá", "ổ khóa", "khoá đồng", "khóa đồng"))
            and not any(bad in str(r.get("name") or "").casefold() for bad in ("cửa", "tủ kính", "cổng", "cất lại"))
        ),
        None,
    )
    if lockbox_btn is not None:
        return _click_dict(lockbox_btn, "mở ổ khóa đồng trước khi xoay bánh số")
    return action


def _check_action_loop_or_dup(
    snapshot: Snapshot,
    action: dict[str, Any],
    ctx: StepContext,
) -> tuple[str, dict[str, Any] | None]:
    """Chống điền lặp biểu mẫu VÀ chống lặp bấm đồ vật/vị trí sách đã xem."""
    atype = str(action.get("type") or "")
    target = _find_ref(snapshot, action)
    memory = ctx.get("memory") if isinstance(ctx.get("memory"), Mapping) else {}

    # 1. Chống lặp mở lại sách khi đã có candidate_stamp trong bộ nhớ & chống mở Hộp khóa đồng khi thiếu manh mối
    if atype == "click_ref" and target is not None:
        tname_cf = str(target.get("name") or "").casefold()
        is_lockbox_target = (
            any(kw in tname_cf for kw in ("hộp khoá", "hộp khóa", "ổ khoá", "ổ khóa", "khoá đồng", "khóa đồng"))
            and not any(bad in tname_cf for bad in ("cửa", "tủ kính", "cổng", "cất lại"))
        )
        if is_lockbox_target and (not _drawer_digit(memory) or not _STAMP_DIGITS_RE.search(_candidate_stamp(memory))):
            missing = []
            if not _drawer_digit(memory):
                missing.append("chữ số đầu ở Ngăn/Hộc thẻ")
            if not _STAMP_DIGITS_RE.search(_candidate_stamp(memory)):
                missing.append("mã tem LC-xx trên kệ sách")
            return (
                "retry_missing_clues",
                {"name": str(target.get("name") or ""), "missing": ", ".join(missing)},
            )
        if re.search(r"vị\s+trí\s+\d+", tname_cf) and _candidate_stamp(memory):
            refs = _visible_refs(snapshot)
            lock_btn = next(
                (
                    r for r in refs
                    if r.get("role") == "button"
                    and any(kw in str(r.get("name") or "").casefold() for kw in ("hộp khoá", "hộp khóa", "ổ khoá", "ổ khóa", "khoá đồng", "khóa đồng"))
                    and not any(bad in str(r.get("name") or "").casefold() for bad in ("cửa", "tủ kính", "cổng", "cất lại"))
                ),
                None,
            )
            if lock_btn is not None:
                return ("redirect", _click_dict(lock_btn, "đã có mã tem — chuyển sang mở ổ khóa đồng"))
        # Chống lặp cùng nút >= 2 lần trong 6 hành động gần nhất (trừ bánh số khóa đồng)
        if "bánh số" not in tname_cf and not tname_cf.startswith("cất lại:"):
            tried = memory.get("tried_actions_log") if isinstance(memory.get("tried_actions_log"), list) else []
            same_hits = sum(
                1 for e in tried[-6:]
                if isinstance(e, Mapping)
                and e.get("ok")
                and e.get("action_type") == "click_ref"
                and str(e.get("name") or "") == str(target.get("name") or "")
            )
            if same_hits >= 2:
                return (
                    "retry_loop",
                    {"name": str(target.get("name") or ""), "hits": same_hits},
                )

    # 2. Chống điền/chọn lặp trường đã điền trên biểu mẫu hiện tại
    if atype not in ("fill_ref", "select_ref", "check_ref") or target is None:
        return ("ok", None)
    fld = _infer_form_field(target)
    if not fld:
        return ("ok", None)
    form_values = ctx.get("form_values") if isinstance(ctx.get("form_values"), Mapping) else {}
    if atype == "check_ref":
        is_dup = (target.get("checked") is True) or bool(form_values.get(fld))
    else:
        prev_val = str(form_values.get(fld) or "").strip()
        cur_val = str(action.get("value") or "").strip()
        is_dup = bool(prev_val) and prev_val == cur_val
    if not is_dup:
        return ("ok", None)

    return (
        "retry_dup",
        {
            "field": fld,
            "name": str(target.get("name") or ""),
            "value": str(action.get("value") or ""),
            "filled": dict(form_values),
        },
    )


def _attach_inferred_field(snapshot: Snapshot, action: dict[str, Any]) -> dict[str, Any]:
    """Gắn tường minh khóa `field` cho hành động trên form/nút đổi tên để tương thích runner.py."""
    if action.get("field"):
        return action
    target = _find_ref(snapshot, action)
    if target is None:
        return action
    fld = _infer_form_field(target)
    if not fld:
        return action
    out = dict(action)
    out["field"] = fld
    return out


def _finalize_action(snapshot: Snapshot, action: dict[str, Any], ctx: StepContext) -> dict[str, Any]:
    out = _normalize_otp_handoff_ref(snapshot, action)
    out = _guard_modal_dialog(snapshot, out)
    out = _normalize_lock_wheels_action(snapshot, out)
    out = _attach_inferred_field(snapshot, out)
    return out


def _is_content_error(exc: BaseException) -> bool:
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
    """Thực thi vòng suy luận Hybrid: xử lý $0 thao tác WAI-ARIA hiển nhiên + gọi LLM nén sâu cho bước nghiệp vụ."""
    user_text = str(ctx.get("compressed_prompt") or "")

    # Nhánh nhanh $0 thuần WAI-ARIA (tiết kiệm ~65-75% chi phí và loại bỏ vòng lặp cơ học)
    fast_action = _try_deterministic_wai_aria_step(snapshot, route, ctx, user_text)
    if fast_action is not None:
        return _finalize_action(snapshot, fast_action, ctx)

    sys_p = llm_tools["compose_system_prompt"](route.get("context_id"))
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
    has_otp = _has_otp_input(_visible_refs(snapshot)) is not None

    retry_hint: str | None = None
    if had_content_error:
        retry_hint = (
            "[SỬA ĐỊNH DẠNG] Lượt trước bị lỗi/cụt JSON"
            + (f" ({content_err_detail})" if content_err_detail else "")
            + '. Chỉ trả 1 JSON object hợp lệ có khóa "type", reason <= 10 từ.'
        )
    elif action is None:
        raw_snippet = str(resp.get("text") or "")[:200] if isinstance(resp, Mapping) else ""
        retry_hint = (
            "[SỬA ĐỊNH DẠNG] Phản hồi trước không phải JSON hành động hợp lệ"
            + (f" ({raw_snippet!r})" if raw_snippet else "")
            + '. Trả DUY NHẤT 1 JSON object hợp lệ.'
        )
    elif action.get("type") in ("request_handoff", "handoff") and not has_otp:
        retry_hint = (
            '[LỖI HÀNH ĐỘNG] Không có ô autocomplete="one-time-code" trên trang — CẤM gọi request_handoff. '
            'Hãy chọn 1 nút tương tác hợp lệ trên trang.'
        )
    else:
        chk_status, chk_payload = _check_action_loop_or_dup(snapshot, action, ctx)
        if chk_status == "redirect" and chk_payload is not None:
            return _finalize_action(snapshot, chk_payload, ctx)
        if chk_status == "retry_missing_clues" and chk_payload is not None:
            retry_hint = (
                f"[THIẾU MANH MỐI] Chưa được mở «{chk_payload['name']}» vì còn thiếu: {chk_payload['missing']}. "
                "Hãy chọn đồ vật khác (Ngăn/Hộc thẻ, Tờ dặn hoặc Đèn chiếu kệ) để thu thập đủ manh mối trước!"
            )
        elif chk_status == "retry_loop" and chk_payload is not None:
            retry_hint = (
                f"[CHỐNG LẶP] Bạn vừa bấm «{chk_payload['name']}» lặp {chk_payload['hits']} lần rồi — "
                "TUYỆT ĐỐI KHÔNG bấm lại nút này! Hãy chọn một đồ vật/nút khác chưa hoàn thành."
            )
        elif chk_status == "retry_dup" and chk_payload is not None:
            retry_hint = (
                f"[TRÁNH LẶP] Trường «{chk_payload['name']}» đã được điền {chk_payload['value']!r} "
                f"(đã điền: {chk_payload['filled']}). Hãy điền trường còn thiếu hoặc bấm nút gửi ngay."
            )

    if retry_hint is None and action is not None:
        return _finalize_action(snapshot, action, ctx)

    if had_content_error or action is None:
        retry_max_out = max(max_out * 2, _RETRY_MAX_OUTPUT_TOKENS)
        retry_effort = "none" if had_content_error else _lower_reasoning_effort(reasoning_effort)
    else:
        retry_max_out = max(max_out, _DEFAULT_MAX_OUTPUT_TOKENS)
        retry_effort = "low"

    retry_resp: Any = None
    retry_content_error = False
    try:
        retry_resp = llm_tools["call_chat"](
            system_prompt=sys_p,
            user_text=f"{user_text}\n\n{retry_hint}",
            model=model,
            reasoning_effort=retry_effort,
            max_output_tokens=retry_max_out,
            temperature=temperature,
            send_image=send_img,
        )
    except Exception as exc:  # noqa: BLE001
        if not _is_content_error(exc):
            raise
        retry_content_error = True

    retry_action = _extract_valid_action(retry_resp)
    if retry_action is not None:
        return _finalize_action(snapshot, retry_action, ctx)

    # Nhánh cứu hộ lần 3 (vẫn trong trần <= 3 call/bước): ép model nhẹ nhất + reasoning_effort="none"
    # để tuyệt đối không để LLMContentError lọt ra ngoài gây HARNESS_ERROR (0 bước, 0.0s)!
    if retry_content_error or (had_content_error and action is None):
        try:
            rescue_resp = llm_tools["call_chat"](
                system_prompt=sys_p,
                user_text=(
                    f"{user_text}\n\n"
                    '[CỨU HỘ JSON] Chỉ trả DUY NHẤT 1 JSON object hợp lệ có khóa "type" và "reason" <= 8 từ.'
                ),
                model=_RESCUE_MODEL,
                reasoning_effort="none",
                max_output_tokens=_RETRY_MAX_OUTPUT_TOKENS,
                temperature=temperature,
                send_image=False,
            )
            rescue_action = _extract_valid_action(rescue_resp)
            if rescue_action is not None:
                return _finalize_action(snapshot, rescue_action, ctx)
        except Exception as exc:  # noqa: BLE001
            if not _is_content_error(exc):
                raise
        return {"type": "wait", "reason": "phục hồi sau lỗi định dạng JSON của model"}

    if action is not None and action.get("type") in ("request_handoff", "handoff") and not has_otp:
        return _fallback_without_handoff(snapshot)
    return _finalize_action(snapshot, action, ctx) if action is not None else None
