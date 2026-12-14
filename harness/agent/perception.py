"""Mô-đun [2] — Quan sát DOM & Cây WAI-ARIA thuần túy (`harness/agent/perception.py`, 0 phụ thuộc `memory`)."""
from __future__ import annotations

from typing import Any

from harness.runtime.agent_dom import aria_tree, collect_raw, wait_dom_settled
from harness.runtime.types import MAX_SNAPSHOT_CHARS, RefItem, Snapshot

# Ngưỡng opacity dưới mức này được xem là phần tử tàng hình (bẫy giao diện ẩn khỏi mắt người dùng)
INVISIBLE_OPACITY = 0.05
_MAX_SETTLE_RETRIES = 6


def _safe_opacity(value: Any) -> float:
    if value is None:
        return 1.0
    try:
        return float(value)
    except (TypeError, ValueError):
        return 1.0


def observe_page(page: Any, seq: int) -> Snapshot:
    """Thu thập `Snapshot` DOM/WAI-ARIA sạch từ trình duyệt (tách biệt hoàn toàn khỏi Working Memory).

    Kiểm nhanh riêng tệp này (Quick Unit Test):
      python -m pytest -q tests/public -k Perception   # $0, kiểm lọc opacity & cấu trúc Snapshot

    Tiêu chí kiểm chứng:
      - Nhận đúng 2 tham số `(page, seq)` — tuyệt đối không nhận hay sửa `memory`.
      - Chờ DOM ổn định (`wait_dom_settled` + kiểm `raw["busy"]` / `raw["pending_fetch"]`) trước khi chốt.
      - Loại bỏ 100% phần tử có `opacity < 0.05` khỏi `snapshot["refs"]`.
      - Đính đầy đủ `fingerprint` (`role|name|region`), `ax_tree`, và giới hạn `len(text) <= MAX_SNAPSHOT_CHARS`.
    """
    snap_id = f"s{seq}"

    wait_dom_settled(page, quiet_ms=150, timeout_ms=6000)
    raw = collect_raw(page, snap_id)

    for _ in range(_MAX_SETTLE_RETRIES):
        busy = bool(raw.get("busy"))
        pending = int(raw.get("pending_fetch") or 0)
        if not busy and pending <= 0:
            break
        wait_dom_settled(page, quiet_ms=150, timeout_ms=2500)
        raw = collect_raw(page, snap_id)

    refs: list[RefItem] = []
    for it in raw.get("items") or []:
        opacity = _safe_opacity(it.get("opacity", 1.0))
        if opacity < INVISIBLE_OPACITY:
            continue
        role = str(it.get("role") or "")
        name = str(it.get("accessible_name") if "accessible_name" in it else it.get("name") or "")
        region = str(it.get("region") or "Căn phòng")
        fingerprint = str(it.get("fingerprint") or f"{role}|{name}|{region}")
        refs.append({
            "ref": str(it.get("ref") or ""),
            "role": role,
            "name": name,
            "region": region,
            "in_dialog": bool(it.get("in_dialog", False)),
            "tag": str(it.get("tag") or ""),
            "input_type": str(it.get("input_type") or ""),
            "native_id": str(it.get("native_id") or ""),
            "autocomplete": str(it.get("autocomplete") or ""),
            "aria_invalid": bool(it.get("aria_invalid", False)),
            "described_by": str(it.get("described_by") or ""),
            "options": list(it.get("options") or []),
            "checked": it.get("checked"),
            "href": str(it.get("href") or ""),
            "src": str(it.get("src") or ""),
            "opacity": opacity,
            "bbox": dict(it.get("bbox") or {}),
            "fingerprint": fingerprint,
        })

    alerts = [str(a).strip() for a in (raw.get("alerts") or []) if str(a).strip()]
    statuses = [str(s).strip() for s in (raw.get("statuses") or []) if str(s).strip()]

    return {
        "snapshot_id": snap_id,
        "refs": refs,
        "text": str(raw.get("text") or "")[:MAX_SNAPSHOT_CHARS],
        "ax_tree": aria_tree(page),
        "alerts": alerts,
        "statuses": statuses,
        "url": str(raw.get("url") or ""),
    }
