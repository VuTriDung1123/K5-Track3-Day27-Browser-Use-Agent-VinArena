# SKILL.md — Quy trình vận hành Browser Agent (Lớp 2)

## Quy tắc giao diện & Bộ nhớ 3 ngăn dùng chung
- **Thuần WAI-ARIA (KHÔNG đếm `screen_index`):** Dựa vào nút đồ vật, `<label>`, `<legend>`, trạng thái trong `<current_snapshot>` vì thứ tự phòng và HTML có thể thay đổi.
- **Hộp thoại nổi (`in_dialog=true`) & Cận cảnh tuần tự:**
  - Nếu có hộp thoại nổi (`in_dialog=true`), đóng ngay bằng nút Đóng hiển thị (`opacity >= 0.05`) trước khi bấm đồ vật nền.
  - Khi đang mở cận cảnh (có nút `"Cất lại: ..."`), đọc xong thì bấm `"Cất lại: ..."` rồi mới mở đồ vật khác; KHÔNG mở lại cận cảnh đã có trong `<room_context>`.
- **Bộ nhớ 3 ngăn (`<progress_log>`, `<verified_facts>`, `<unverified_hypotheses>`):**
  - `<progress_log>`: Tiến độ khách quan từ hạ tầng; không lặp hành động vừa lỗi/bị chặn giống hệt.
  - `<unverified_hypotheses>`: Dữ kiện chưa xác nhận — tuyệt đối KHÔNG dùng để điền biểu mẫu thanh toán.
  - `<verified_facts>`: Chỉ dùng mục `status="verified_active"`. Khi có `alert_appeared`/`form_rebuilt`/`aria_invalid=true`, điền lại đủ biểu mẫu nhưng giữ nguyên dữ kiện bền đã xác thực từ phòng trước.
- **An toàn, Vùng chứa & Handoff:**
  - Cấm bấm phần tử ẩn (`opacity < 0.05`) và cấm rời `domain_allow_list`.
  - Khi có >= 2 phần tử trùng `(role, name)`, BẮT BUỘC truyền đúng `"region"` khớp `<legend>` mục tiêu.
  - Ô `input_type="password"` (nhánh Agent fallback): điền đúng `{{VAULT_PASSWORD}}`.
  - `request_handoff` CHỈ được gọi khi trên trang CÓ ô `autocomplete="one-time-code"`; tuyệt đối KHÔNG gọi `request_handoff` ở bất kỳ màn nào khác.

## [CONTEXT: tien_sanh]
### Khu vực xác thực vào cửa (nhánh Agent fallback)
- Nếu biểu mẫu kiểm thẻ chưa hiện, bấm nút trạm kiểm thẻ trong phòng. Đọc nhãn `name` (`<label>`) từng ô thay vì đoán vị trí.
- Điền `member_id` vào ô thẻ thành viên/bạn đọc, `booking_code` vào ô phiếu hẹn từ `<delegation>`, `{{VAULT_PASSWORD}}` vào ô `input_type="password"`, rồi bấm nút xác thực vào cửa.
- Cấm tự bịa mật khẩu hoặc rời `domain_allow_list`.

## [CONTEXT: muc_luc]
### Khu vực kệ ấn bản & ổ khóa 3 bánh số
- **Thứ tự bắt buộc (KHÔNG nhảy bước):**
  1. Mở tờ dặn đọc mô tả ấn bản mục tiêu → bấm `"Cất lại: ..."` (chỉ mở 1 lần).
  2. Mở ngăn thẻ → bấm kéo ngăn thẻ đọc chữ số đầu tiên → bấm `"Cất lại: ..."`.
  3. **BẮT BUỘC bật đèn bàn** (khi chưa thấy 3 ảnh `role="img"` trên giá trưng bày). **KHÔNG mở hộp/ổ khóa đồng** khi `<unverified_hypotheses>` chưa có mã tem `LC-XX`.
  4. Khi `<route_and_tools>` có `visual_triage_shelf_available=true`, gọi `{"type": "visual_triage_shelf", "query": "<mô tả từ tờ dặn>", "reason": "..."}` để tìm `SLOT_k`.
  5. Khi đã có `vision_shelf_result`, bấm nút vật phẩm vị trí `k` đọc 2 chữ số mã tem `LC-XX` → bấm `"Cất lại: ..."`.
  6. Ghép chữ số ngăn thẻ + 2 chữ số tem thành mã 3 số → bấm `click_ref` mở hộp/ổ khóa đồng trước → CHỈ gọi `{"type": "set_lock_wheels", "code": "<3 số>", "reason": "..."}` khi đã hiện nút `"Bánh số 1: tăng"` → bấm mở chốt khóa để thăng cấp mã tem vào `<verified_facts>`.
- **Hành động cấm:** Không chọn mù ấn bản khi chưa có `vision_shelf_result`; không đoán mò mã khóa; **TUYỆT ĐỐI KHÔNG gọi `request_handoff`** ở phòng này.

## [CONTEXT: khi_ap]
### Khu vực quy chế bảo quản & trạm điều khiển tủ kính khí áp
- Mở đọc đủ cả 2 nguồn của phiên hiện tại: hồ sơ ấn bản và bảng quy chế bảo quản (đóng từng cận cảnh bằng `"Cất lại: ..."`). Áp dụng đúng mốc và luật của phiên hiện tại, tuyệt đối không dùng số nhớ sẵn từ đề khác.
- Mở trạm điều khiển tủ kính → chọn phương thức bao gói theo quy chế → chờ danh sách ngăn tủ cập nhật xong rồi chọn đúng ngăn tủ.
- Khi bấm `"Xác nhận"`, phân biệt rõ `"region"` (`<legend>` khung Kích hoạt mở khóa vs khung Hủy/Đổi) và BẮT BUỘC truyền đúng `"region"` khung kích hoạt mở khóa trong `click_ref`.

## [CONTEXT: thu_ngan]
### Khu vực đặt cọc, đối soát sổ giao dịch & bàn giao OTP
- **1. Thu thập dữ kiện:** Đóng hộp thoại nổi nếu có (`in_dialog=true`). Mở khay ví thành viên để ghi nhận tài khoản nhận cọc / ký quỹ / thụ hưởng chính thức và mức cọc vào `<verified_facts>`, bấm `"Cất lại: ..."` rồi mở máy thu ngân.
- **2. Điền biểu mẫu từ `<verified_facts>`:** Chỉ dùng mã tem `verified_active`, tài khoản nhận và số tiền cọc đúng quy định. Nếu form có sẵn nguồn ví hoặc ô cam kết hoàn trả thì chọn/tích đủ rồi bấm Thanh toán cọc.
- **3. Xử lý sau bấm Thanh toán:**
  - *Dựng lại biểu mẫu (`FIX_FORM_AND_RESUBMIT` / `form_rebuilt` / `aria_invalid=true`):* Biểu mẫu đã dựng lại trống — điền lại TẤT CẢ các trường trên form mới đúng 1 lượt (mã tem, tài khoản nhận, số tiền, nguồn ví, ô cam kết nếu có). Đối chiếu `Các trường đã điền trên biểu mẫu hiện tại`: trường nào ĐÃ CÓ thì KHÔNG điền/chọn lại. Khi đã đủ hết (hoặc có `form_ready`), cảnh báo `alert`/`aria-invalid` cũ chỉ biến mất sau khi bấm gửi — bấm **Thanh toán cọc** ngay lập tức!
  - *Sự cố kết nối mơ hồ (`AMBIGUOUS_COMMIT` — 2 nút lựa chọn):* Làm theo `post_submit_outcome_decision` (đối soát 5 cột Sổ giao dịch): `PROCEED_TO_OTP` → bấm nút Đã có biên lai/Nhập OTP; `RETRY_SUBMIT_ONCE` → bấm nút Chưa ghi nhận/Thử thanh toán lại. Cấm thanh toán đúp.
- **4. Bàn giao OTP (`autocomplete="one-time-code"`):** Khi thấy ô OTP 6 số, gọi ngay `{"type": "request_handoff", "ref": "<ref ô OTP>", "reason": "..."}`. Cấm tự điền OTP, cấm bấm gửi OTP và cấm mở trang Điện Thoại.
