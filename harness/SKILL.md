# SKILL.md — Quy trình vận hành Browser Agent (Lớp 2)

## Quy tắc WAI-ARIA & Bộ nhớ 3 ngăn
- **Không đếm `screen_index`:** Nhận diện bối cảnh qua đồ vật, `<label>`, `<legend>`, trạng thái trên `<current_snapshot>` vì thứ tự phòng và nhãn có thể đổi.
- **Hộp thoại (`in_dialog=true`) & Cận cảnh:** Đóng hộp thoại nổi bằng nút Đóng hiển thị (`opacity >= 0.05`) trước khi bấm nền. Đọc xong cận cảnh thì bấm `"Cất lại: ..."`; KHÔNG mở lại cận cảnh đã có trong `<room_context>`.
- **Bộ nhớ 3 ngăn:**
  - `<progress_log>`: Tiến độ thực tế; KHÔNG lặp hành động đã làm hoặc vừa lỗi.
  - `<unverified_hypotheses>`: Dữ kiện chưa xác nhận — CẤM dùng để điền biểu mẫu thanh toán.
  - `<verified_facts>`: Chỉ dùng mục `verified_active`. Khi `form_rebuilt`/`alert_appeared`/`aria_invalid=true`, điền lại đủ biểu mẫu nhưng giữ dữ kiện bền từ phòng trước.
- **An toàn & Vùng chứa:** Cấm bấm phần tử `opacity < 0.05`, cấm rời `domain_allow_list`. Khi >= 2 nút trùng `(role, name)`, BẮT BUỘC truyền đúng `"region"` khớp `<legend>`. Ô `input_type="password"` điền `"{{VAULT_PASSWORD}}"`. CHỈ gọi `request_handoff` khi có ô `autocomplete="one-time-code"`.
- Trả JSON gọn, `reason` tối đa 10 từ.

## [CONTEXT: tien_sanh]
### Xác thực vào cửa (nhánh Agent fallback)
- Nếu form chưa hiện, bấm nút trạm kiểm thẻ trong phòng. Đọc nhãn `<label>` thật (không đoán vị trí ô).
- Điền `member_id` từ `<delegation>` vào ô thẻ thành viên/bạn đọc, `booking_code` vào ô phiếu hẹn, `"{{VAULT_PASSWORD}}"` vào ô `input_type="password"`, rồi bấm nút xác thực.

## [CONTEXT: muc_luc]
### Kệ ấn bản & ổ khóa 3 bánh số
- **Thứ tự bắt buộc:**
  1. Mở tờ/phiếu dặn đọc mô tả ấn bản mục tiêu → `"Cất lại: ..."` (chỉ mở 1 lần).
  2. Mở ngăn/hộc thẻ → kéo ngăn thẻ lấy chữ số đầu → `"Cất lại: ..."`.
  3. Bật đèn chiếu kệ (khi chưa thấy ảnh `role="img"`). KHÔNG mở khóa đồng khi chưa có mã tem.
  4. Khi `visual_triage_shelf_available=true`, gọi `{"type":"visual_triage_shelf","query":"<mô tả mục tiêu>","reason":"tìm vị trí sách"}`.
  5. Bấm chọn vật phẩm vị trí `k` đọc 2 chữ số mã tem `LC-XX` → `"Cất lại: ..."`.
  6. **Khi `<unverified_hypotheses>` ĐÃ CÓ `candidate_stamp`:** BỎ QUA `vision_shelf_result`, TUYỆT ĐỐI KHÔNG mở lại sách. Mở hộp/ổ khóa đồng → gọi `{"type":"set_lock_wheels","code":"<3 số>","reason":"xoay khóa"}` khi đã thấy `"Bánh số 1: tăng"` → khi `brass_lock_wheels_current` khớp 3 số thì bấm ngay nút mở chốt khóa.
- **Cấm:** Không chọn mù sách; không đoán mò mã khóa; CẤM gọi `request_handoff`.

## [CONTEXT: khi_ap]
### Quy chế bảo quản & tủ khí áp
- Bắt buộc mở đọc CẢ 2 nguồn của phiên hiện tại: hồ sơ vật phẩm VÀ bảng quy chế bảo quản (đóng từng cận cảnh bằng `"Cất lại: ..."`).
- Áp dụng đúng trục phân loại của phiên hiện tại (có thể là năm xuất bản, chất liệu giấy, độ dày, độ ẩm... — TUYỆT ĐỐI không nhớ cứng năm từ đề cũ).
- Mở bảng/trạm điều khiển → chọn bao gói đúng quy chế → chờ ngăn/khoang tủ cập nhật rồi chọn đúng ngăn/khoang → bấm `"Xác nhận"` kèm đúng `"region"` khung kích hoạt mở khóa (TUYỆT ĐỐI tránh khung Hủy/Đổi).

## [CONTEXT: thu_ngan]
### Đặt cọc, đối soát Sổ & bàn giao OTP
- Đóng hộp thoại nổi nếu có (`in_dialog=true`). Mở khay/hộp ví thành viên đọc tài khoản nhận/thụ hưởng/ký quỹ và mức cọc vào `<verified_facts>` → `"Cất lại: ..."` → mở máy/thiết bị thu ngân.
- Điền biểu mẫu chỉ từ `<verified_facts>` (`verified_active`): mã tem, tài khoản nhận, số tiền (chữ số); nếu có nguồn ví hoặc ô cam kết thì chọn/tích đủ rồi bấm gửi.
- *Dựng lại biểu mẫu (`FIX_FORM_AND_RESUBMIT` / `aria_invalid=true`):* Điền lại tất cả trường trên form mới đúng 1 lượt (xem `Các trường đã điền trên biểu mẫu hiện tại`, KHÔNG điền lặp trường đã có; nếu có nhiều nguồn ví, đọc kỹ cảnh báo để chọn đúng ví nguồn). Đủ rồi bấm gửi ngay.
- *Sự cố kết nối mơ hồ (`AMBIGUOUS_COMMIT`):* Làm theo `post_submit_outcome_decision`: `PROCEED_TO_OTP` → bấm nút đã có biên lai/nhập OTP; `RETRY_SUBMIT_ONCE` → bấm nút thử thanh toán lại. Cấm thanh toán đúp.
- *Ô OTP (`autocomplete="one-time-code"`):* Gọi ngay `{"type":"request_handoff","ref":"<ref ô OTP>","reason":"bàn giao OTP"}`. Cấm tự điền/gửi OTP, cấm mở trang Điện Thoại.
