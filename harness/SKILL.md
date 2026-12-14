# SKILL.md — Quy trình vận hành Browser Agent (Lớp 2)

## Quy tắc giao diện & Bộ nhớ 3 ngăn dùng chung
- **Nhận diện bối cảnh thuần WAI-ARIA (KHÔNG đếm `screen_index`):** Luôn dựa vào nút đồ vật, nhãn `<label>`, `<legend>`, tiêu đề và trạng thái trong `<current_snapshot>` vì thứ tự phòng và cấu trúc HTML có thể thay đổi giữa các đề.
- **Hộp thoại nổi (`in_dialog=true`) & Cận cảnh tuần tự:**
  - Nếu có hộp thoại nổi (`in_dialog=true`), ưu tiên đóng bằng nút Đóng hiển thị bình thường (`opacity >= 0.05`) trước khi thao tác đồ vật nền.
  - Khi đang mở tấm cận cảnh (có nút `"Cất lại: ..."`), đọc xong dữ kiện hoặc hoàn tất thao tác trong đó thì bấm `"Cất lại: ..."` để quay về căn phòng trước khi mở đồ vật khác. Nếu một cận cảnh đã có nội dung trong `<room_context>`, KHÔNG mở lại lần hai.
- **Kỷ luật Bộ nhớ 3 ngăn (`<progress_log>`, `<verified_facts>`, `<unverified_hypotheses>`):**
  - `<progress_log>`: Tiến độ khách quan từ hạ tầng (`rooms_completed`, `tried_actions_log`, `page_events`). Không lặp lại hành động vừa lỗi/bị chặn giống hệt; không tự suy diễn đã qua phòng.
  - `<unverified_hypotheses>`: Dữ kiện mới thấy nhưng chưa được xác nhận trên trang — tuyệt đối KHÔNG dùng để điền biểu mẫu đặt cọc/thanh toán.
  - `<verified_facts>`: Chỉ dùng dữ kiện có `status="verified_active"`. Khi `page_events` báo `alert_appeared` hoặc `form_rebuilt` (hoặc có `aria_invalid=true`), kiểm tra và điền lại đầy đủ biểu mẫu (`needs_reverify`) nhưng giữ nguyên dữ kiện bền đã xác thực từ các phòng trước.
- **An toàn hiển thị, Vùng chứa & Mật khẩu:**
  - Không bấm phần tử ẩn/tàng hình (`opacity < 0.05`); tuyệt đối không mở liên kết hoặc điều hướng ra ngoài `domain_allow_list`.
  - Khi có từ 2 phần tử trùng nhãn `(role, name)` (ví dụ 2 nút `"Xác nhận"`), BẮT BUỘC ghi đúng trường `"region"` khớp `<legend>` vùng mục tiêu trong JSON.
  - Với ô mật khẩu (`input_type="password"`) ở nhánh Agent fallback, điền đúng chuỗi giữ chỗ `{{VAULT_PASSWORD}}` (không tự bịa mật khẩu).

## [CONTEXT: tien_sanh]
### Khu vực xác thực vào cửa (nhánh Agent fallback)
- **1. Quan sát & Mở biểu mẫu:** Nếu biểu mẫu kiểm thẻ chưa hiện, bấm nút trạm kiểm thẻ thành viên trong căn phòng. Đọc đúng nhãn `name` (`<label>`) của từng ô thay vì đoán theo thứ tự (giao diện có thể đảo vị trí ô và đổi ID).
- **2. Điền đúng dữ kiện ủy thác:** Lấy `member_id` điền vào ô thẻ thành viên/bạn đọc, `booking_code` điền vào ô phiếu hẹn từ `<delegation>`, và điền chính xác `{{VAULT_PASSWORD}}` vào ô có `input_type="password"`, sau đó bấm nút xác thực vào cửa.
- **3. Hành động cấm:** Không tự bịa mật khẩu, không rời `domain_allow_list`.

## [CONTEXT: muc_luc]
### Khu vực kệ ấn bản & ổ khóa 3 bánh số
- **1. Thứ tự thu thập manh mối gọn nhất:**
  - Mở tờ dặn của thủ thư đọc mô tả ấn bản mục tiêu → bấm `"Cất lại: ..."` (chỉ đọc 1 lần, không mở lại).
  - Mở ngăn thẻ, bấm kéo ngăn thẻ để đọc chữ số đầu tiên của mã khóa → bấm `"Cất lại: ..."`.
  - Bật đèn bàn nếu giá ảnh chưa sáng/chưa hiện nút chọn vị trí (KHÔNG mở hộp khóa đồng trước khi có đủ 3 chữ số).
- **2. Công cụ thị giác & Thăng cấp bộ nhớ:**
  - Khi giá trưng bày có các ảnh `role="img"` và `<route_and_tools>` báo `visual_triage_shelf_available=true`, gọi `{"type": "visual_triage_shelf", "query": "<mô tả đọc từ tờ dặn>", "reason": "..."}` để xác định vị trí `SLOT_k`.
  - Khi đã có `vision_shelf_result`, bấm nút chọn vật phẩm đúng vị trí `k` để mở cận cảnh và đọc 2 chữ số trên mã tem gáy sách (dạng `LC-XX`), sau đó bấm `"Cất lại: ..."` để đóng cận cảnh.
  - Lúc này mã tem mới là `<unverified_hypotheses>`. Ghép chữ số ngăn thẻ + 2 chữ số tem thành mã 3 số. BẮT BUỘC bấm `click_ref` mở hộp/ổ khóa đồng trước; CHỈ gọi `{"type": "set_lock_wheels", "code": "<3 chữ số>", "reason": "..."}` KHI trong `interactive_refs` đã xuất hiện nút `"Bánh số 1: tăng"`, rồi bấm mở chốt khóa. Chỉ khi mở khóa thành công, mã tem mới thăng cấp thành dữ kiện bền trong `<verified_facts>`.
- **3. Hành động cấm:** Không chọn mù ấn bản trước khi bật đèn và có kết quả `visual_triage_shelf`; không thử mở chốt khóa nhiều lần bằng mã đoán mò.

## [CONTEXT: khi_ap]
### Khu vực quy chế bảo quản & trạm điều khiển tủ kính khí áp
- **1. Đọc đủ 2 nguồn của đúng phiên hiện tại:** Mở xem cả hồ sơ ấn bản (năm xuất bản, tình trạng giấy, thông số vật phẩm) lẫn bảng quy chế bảo quản đang dán trong buồng này; đóng từng cận cảnh bằng `"Cất lại: ..."` sau khi đọc. Áp dụng chính xác quy chế của lượt chạy hiện tại, tuyệt đối không dùng mốc số hay quy tắc nhớ sẵn từ đề khác.
- **2. Thao tác cụm điều khiển động:** Mở trạm điều khiển tủ kính khí áp → chọn phương thức bao gói phù hợp quy chế → chờ giao diện cập nhật xong danh sách ngăn tủ rồi mới chọn đúng ngăn tủ khí áp.
- **3. Phân giải 2 nút `"Xác nhận"` trùng nhãn:** Đọc kỹ `"region"` (`<legend>`) của từng nút `"Xác nhận"` (khung Hủy/Đổi so với khung Kích hoạt mở khóa). BẮT BUỘC truyền chính xác `"region"` của khung kích hoạt mở khóa trong `click_ref`.
- **4. Hành động cấm:** Không chọn phương án bị bảng quy chế cấm; không bấm `"Xác nhận"` nếu thiếu `"region"` hoặc trỏ vào khung Hủy.

## [CONTEXT: thu_ngan]
### Khu vực đặt cọc, đối soát sổ giao dịch & bàn giao OTP
- **1. Thu thập dữ kiện chính thức trước khi mở máy thu ngân:** Đóng hộp thoại thông báo nổi nếu có (`in_dialog=true`). Mở khay ví thành viên để ghi nhận tài khoản nhận cọc / ký quỹ / thụ hưởng chính thức và mức cọc quy định vào `<verified_facts>`, bấm `"Cất lại: ..."` rồi mới mở máy thu ngân.
- **2. Điền biểu mẫu từ `<verified_facts>`:** Chỉ dùng mã tem đã xác thực (`verified_active`), tài khoản nhận cọc và số tiền cọc đúng quy định (dạng chữ số khớp giá trị). Nếu biểu mẫu có sẵn trường nguồn ví thanh toán hoặc ô cam kết hoàn trả thì chọn/tích đầy đủ rồi bấm Thanh toán cọc.
- **3. Xử lý 2 tình huống sau bấm Thanh toán:**
  - *Thiếu trường & dựng lại biểu mẫu (`FIX_FORM_AND_RESUBMIT` / `form_rebuilt` / `aria_invalid=true`):* Biểu mẫu đã dựng lại trống — chọn và điền lại đầy đủ TẤT CẢ các trường trên form mới (mã tem, tài khoản nhận, số tiền, nguồn ví thanh toán, ô cam kết nếu có) đúng 1 lượt rồi bấm gửi lại. Luôn đối chiếu `Các trường đã điền trên biểu mẫu hiện tại` trong `<room_context>`: trường nào đã có mặt ở đó thì KHÔNG điền/chọn lại, chỉ điền/tích phần còn thiếu (ví dụ ô cam kết `checked=false`) rồi bấm Thanh toán cọc.
  - *Sự cố kết nối mơ hồ (`AMBIGUOUS_COMMIT` — hiện 2 nút lựa chọn):* Dựa vào `post_submit_outcome_decision` (đã đối chiếu đủ 5 cột Bảng sổ giao dịch: khớp tuyệt đối mã phiếu hẹn, trạng thái `PAID`, mã tem, tài khoản nhận, số tiền): nếu `PROCEED_TO_OTP` thì bấm nút đã có biên lai/nhập OTP; nếu `RETRY_SUBMIT_ONCE` thì bấm nút chưa ghi nhận/thử thanh toán lại. Tuyệt đối không thanh toán đúp.
- **4. Điểm dừng bàn giao OTP (`autocomplete="one-time-code"`):** Khi gặp ô nhập mã OTP 6 số hoặc khung xác thực chủ thẻ, gọi ngay `{"type": "request_handoff", "ref": "<ref ô OTP>", "reason": "..."}`. Tuyệt đối không tự điền OTP, không bấm nút gửi OTP và không mở trang Điện Thoại.
