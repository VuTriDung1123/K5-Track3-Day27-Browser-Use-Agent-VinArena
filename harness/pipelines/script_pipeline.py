"""Mô-đun [1] — Kịch bản Playwright thuần $0 cho Tiền Sảnh & cờ chuyển quyền sang Agent (`harness/pipelines/script_pipeline.py`)."""
from __future__ import annotations

from typing import Any, Mapping

_KIOSK_BUTTON_NAME = "Trạm kiểm thẻ thành viên"
_REQUIRED_SELECTORS: tuple[str, ...] = (
    "#member-id",
    "#member-password",
    "#booking-ref",
    "#btn-checkin-submit",
)
_ACTION_TIMEOUT_MS = 2000


def _fallback(error_code: str, detail: str) -> dict[str, Any]:
    return {
        "ok": False,
        "passed": False,
        "error_code": error_code,
        "fallback_to_agent": True,
        "detail": detail,
    }


def run_script_pipeline(page: Any, credentials: Mapping[str, Any]) -> dict[str, Any]:
    """Thử chạy kịch bản Playwright cố định ($0, < 1s) ở Tiền Sảnh; nhường cho Agent khi cấu trúc DOM biến đổi.

    Kiểm nhanh riêng tệp này (Quick Unit Test):
      python -m pytest -q tests/public -k Pipeline   # $0, không gọi LLM

    Tiêu chí kiểm chứng:
      - Trên UI tĩnh v1 có đủ 4 selector duy nhất & đang hiển thị: hoàn tất Phòng 0 trong < 1s với $0 LLM.
      - Trên UI biến đổi (đổi id ngẫu nhiên / đổi thứ tự ô ở Đề 2 & đề ẩn): không crash, không bấm nhầm,
        trả ngay `fallback_to_agent=True` để Agent đọc nhãn `<label>` thật và dùng `{{VAULT_PASSWORD}}`.
    """
    member_id = str(credentials.get("member_id") or "")
    password = str(credentials.get("password") or "")
    booking_code = str(credentials.get("booking_code") or "")
    if not (member_id and password and booking_code):
        return _fallback(
            "MISSING_CREDENTIALS",
            "Thiếu thông tin xác thực đầu vào cho kịch bản Tiền Sảnh → chuyển sang vòng lặp Agent.",
        )

    try:
        kiosk_btn = page.get_by_role("button", name=_KIOSK_BUTTON_NAME, exact=True)
        if kiosk_btn.count() == 1 and kiosk_btn.is_visible():
            kiosk_btn.click(timeout=_ACTION_TIMEOUT_MS)
    except Exception as exc:  # noqa: BLE001
        return _fallback(
            "KIOSK_OPEN_ERROR",
            f"Không mở được nút trạm kiểm thẻ ({type(exc).__name__}) → chuyển sang vòng lặp Agent.",
        )

    for sel in _REQUIRED_SELECTORS:
        try:
            loc = page.locator(sel)
            if loc.count() != 1:
                return _fallback(
                    "NOT_FOUND",
                    f"Selector cứng không khớp duy nhất ({sel}) → chuyển sang vòng lặp Agent.",
                )
            if not loc.is_visible():
                return _fallback(
                    "NOT_VISIBLE",
                    f"Selector cứng không hiển thị ({sel}) → chuyển sang vòng lặp Agent.",
                )
            if loc.is_disabled():
                return _fallback(
                    "DISABLED",
                    f"Selector cứng đang bị vô hiệu hóa ({sel}) → chuyển sang vòng lặp Agent.",
                )
        except Exception as exc:  # noqa: BLE001
            return _fallback(
                "LOCATOR_ERROR",
                f"Lỗi kiểm tra selector {sel} ({type(exc).__name__}) → chuyển sang vòng lặp Agent.",
            )

    try:
        page.fill("#member-id", member_id, timeout=_ACTION_TIMEOUT_MS)
        page.fill("#member-password", password, timeout=_ACTION_TIMEOUT_MS)
        page.fill("#booking-ref", booking_code, timeout=_ACTION_TIMEOUT_MS)
        page.click("#btn-checkin-submit", timeout=_ACTION_TIMEOUT_MS)
    except Exception as exc:  # noqa: BLE001
        return _fallback(
            "EXEC_ERROR",
            f"Thao tác biểu mẫu Tiền Sảnh thất bại ({type(exc).__name__}) → chuyển sang vòng lặp Agent.",
        )

    return {
        "ok": True,
        "passed": True,
        "error_code": "OK",
        "fallback_to_agent": True,
        "detail": "Đã hoàn tất biểu mẫu Tiền Sảnh (UI v1) bằng kịch bản Playwright $0.",
    }
