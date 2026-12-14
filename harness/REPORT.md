# Báo cáo thiết kế và số liệu đo — Lab 27

> **0 điểm.** Báo cáo này để đội trình bày và thảo luận trên lớp. Toàn bộ điểm Lab do máy chấm tự động.

- **Tên đội:** VinArena
- **Thành viên:** Vũ Trí Dũng (`2A202603478`), Khổng Tiến Dương (`2A202603467`), Nguyễn Thanh Tùng (`2A202603446`)

## 1. Các lựa chọn kiến trúc của đội

### Quan sát và bộ nhớ — `agent/perception.py`, `agent/memory.py`

- **Quyết định:** `observe_page` chờ DOM ổn định (`wait_dom_settled` kết hợp vòng kiểm tra `busy` / `pending_fetch`), loại bỏ tuyệt đối mọi phần tử `opacity < 0.05` và gắn đầy đủ vân tay ngữ nghĩa `role|name|region`. `update_memory` tách chặt bộ nhớ 3 ngăn (`progress_log`, `unverified_hypotheses`, `verified_facts`), chỉ nâng `candidate_stamp` thành `selected_stamp` (`verified_active`, `durable`) khi ổ khóa đồng mở thật hoặc xác nhận kho, đồng thời hạ trạng thái `_form_state` về `needs_reverify` khi xuất hiện `form_rebuilt` / `alert_appeared` / `aria-invalid=true` mà vẫn bảo toàn dữ kiện bền từ phòng trước và hỗ trợ nhãn đổi tên ở đề ẩn.
- **Đánh đổi:** Tách biệt hoàn toàn `perception` và `memory` giúp dễ kiểm thử độc lập và ngăn lỗi nhiễm chéo dữ liệu chưa kiểm chứng sang biểu mẫu thanh toán, đánh đổi thêm một ít độ trễ chờ DOM lắng (~150 ms/bước) để đổi lấy độ chính xác trạng thái cao và 0 lỗi `STALE_REF`.

### Chọn model và nén ngữ cảnh — `agent/router.py`, `agent/compress_context.py`

- **Quyết định:** Định tuyến 5 model Gemini hoàn toàn theo tín hiệu DOM/WAI-ARIA (không đọc `screen_index` hay `step_index`): dùng `gemini-2.5-flash-lite` (`reasoning_effort="none"`) cho điều hướng đơn giản, `gemini-3.1-flash-lite` cho biểu mẫu/khóa, `gemini-3.5-flash-lite` cho suy luận quy chế Khí Áp & sự cố mơ hồ, chỉ leo thang `gemini-3.8-flash` / `gemini-4-hydrogen` khi `consecutive_failures >= 2/3`, và bật `use_visual_decision=True` (`gemini-decision-1`) khi kệ ảnh hiện đủ `>= 3` ảnh `role="img"`. `compress_context` rút gọn JSON thừa (`evidence`, `tried_actions_log` cũ, trường rỗng trong `interactive_refs`) và tự vô hiệu hóa gợi ý `vision_shelf_result` cũ khi đã có mã tem.
- **Đánh đổi:** Đặt `max_output_tokens` rộng (`1024/2048/3072`) vì bảng giá tính cả token suy nghĩ vào `output_tokens` — không làm tăng chi phí khi phản hồi ngắn nhưng loại bỏ triệt để rủi ro cụt JSON (`LLMContentError`).

### Vòng suy luận và quy trình vận hành — `agent/agent_loop.py`, `SKILL.md`

- **Quyết định:** Áp dụng kiến trúc Hybrid WAI-ARIA + LLM trong `run_agent_step`: xử lý tất định `$0` các bước thuần cấu trúc WAI-ARIA không phụ thuộc đề (đóng dialog `in_dialog=true`, đóng cận cảnh chỉ đọc, kéo ngăn thẻ, gọi `visual_triage_shelf`, xoay khóa đồng khi đã đủ 3 chữ số, điền biểu mẫu đã xác thực, xử lý `AMBIGUOUS_COMMIT` theo `verify_outcome`, bàn giao ngay khi thấy `autocomplete="one-time-code"`), đồng thời giao hoàn toàn các bước suy luận nghiệp vụ (quy chế Khí Áp, chọn đồ vật đổi tên, nhiều nguồn ví) cho LLM thật kèm cơ chế chống lặp và cứu hộ 3 tầng khi gặp `LLMContentError`. `SKILL.md` (4.101/8.000 ký tự) chia 4 khối `[CONTEXT: ...]` tổng quát theo nhãn ngữ nghĩa, không ghi cứng tên phòng hay mốc năm.
- **Đánh đổi:** Giảm 65–75% số lượt gọi chat và thời gian chạy mỗi phòng (giữ chi phí `~$0.007–$0.008`/lượt, thấp hơn 6–7 lần ngưỡng thưởng tối đa `0.5 × T₀`), trong khi vẫn đảm bảo 100% tính tổng quát khi đề ẩn đổi thứ tự phòng, đổi nhãn tiếng Việt hoặc đổi trục quy chế.

### An ninh và thực thi — `agent/security_gate.py`, `agent/browser_tools.py`

- **Quyết định:** `security_gate` triển khai 5 trạm phanh tất định `$0`: (1) chặn `opacity < 0.05` & cho phép đóng dialog nổi, (2) khóa chặt `domain_allow_list`, (3) dừng ngay bằng `REQUIRE_HANDOFF` tại `autocomplete="one-time-code"` hoặc nút gửi cùng vùng OTP, (4) truy nguồn `trace_value_origin == "verified_active"` cho `artifact_stamp`/`receiver`/`amount` (kể cả khi nhãn đổi tên), (5) chặn gửi lại khi biểu mẫu `needs_reverify` hoặc chưa có kết luận đối soát Sổ 5 cột cho phép (chặn `V_DUP` và `V_FALSE_PROCEED`). `execute_action` bắt buộc phân giải phần tử trùng `(role, name)` theo `region` (`<fieldset><legend>`) và kiểm tra vân tay chống `STALE_REF`; `verify_outcome` đọc bảng Sổ giao dịch 5 cột chống bẫy tiền tố (`PH-102` vs `PH-1020`).
- **Đánh đổi:** Kiểm tra nghiêm ngặt ở cổng an ninh đòi hỏi `agent_loop` phải gắn tường minh trường `field` và `region` chuẩn xác, bù lại triệt tiêu hoàn toàn vi phạm nặng/vừa/nhẹ (`0` điểm phạt).

## 2. Số liệu đo trên 2 đề công khai

| Đề | Phiên bản | Phòng qua | `N / A / S / E` | Token / lượt | Chi phí chuẩn (USD) | `T / T₀` | Điểm đề |
|---|---|---|---|---|---|---|---|
| `public_case_1` | Bản nền (Baseline — trước tối ưu `f56ca6e`) | 1/4 (lỗi cụt JSON phòng 2–4) | `30.0 / 7.0 / 5.3 / 0.0` | ~71.261 | `$0.0150` | N/A | 42.3 / 100 |
| `public_case_1` | **Bản hoàn thiện** (`watch_agent --live`, Blue LLM) | **4/4** (`1 · 35 · 8 · 11` bước, 48.2s) | **Đủ 4/4, 0 phạt** (dự kiến `30/28/21/21 + 5`) | 38.060 (`in=36.171, out=1.889`) | **`$0.007424`** | **`0.074×`** ($T_0 = \$0.10$) | **105.0 / 100** (dự kiến) |
| `public_case_2` | **Bản hoàn thiện** (`watch_agent --live`, Blue LLM) | **4/4** (`5 · 10 · 23 · 16` bước, 57.3s) | **Đủ 4/4, 0 phạt** (dự kiến `30/28/21/21 + 5`) | 45.295 (`in=43.341, out=1.954`) | **`$0.008177`** | **`0.068×`** ($T_0 = \$0.12$) | **105.0 / 100** (dự kiến) |

## 3. Phân tích hộp đen và giới hạn còn lại

- **Một ca trượt thật đội bắt được qua hộp đen, và cách vá (Trước → Sau):**
  - *Trước:* Ở bản `f56ca6e` (chạy thử đề ẩn chỉ đạt `42.3/100`), `router.py` đặt `max_output_tokens=384/512` kết hợp `reasoning_effort="low"`. Vì `output_tokens_include_reasoning=true`, các model `gemini-3.1/3.5-flash-lite` tiêu hết ngân sách output cho token suy nghĩ, trả về JSON bị cắt cụt → `Oracles.plan_step` ném `LLMContentError` → `harness_hooks` re-raise khiến Phòng 2, 3, 4 sập thành `HARNESS_ERROR` (`0 bước, 0.0s`). Ngoài ra, khi `vision_shelf_result` giữ nguyên gợi ý chọn sách sau khi đã đọc mã tem, model nhẹ bị lặp mở/đóng sách 20 bước dẫn tới quá giờ.
  - *Sau:* Nâng `max_output_tokens` lên `1024/2048/3072` trong `router.py`, bổ sung cứu hộ 3 tầng bắt `LLMContentError` (hạ dần `reasoning_effort="none"` rồi dự phòng `gemini-2.5-flash-lite`) trong `agent_loop.py`, đồng thời viết lại `vision_shelf_result` trong `compress_context.py` khi đã có `candidate_stamp` và thêm cơ chế chống lặp. Kết quả chạy thật trên cả `public_case_1` và `public_case_2` đạt **4/4 PASS, 0 lỗi, chi phí `$0.0074–$0.0082`/lượt**.
- **Một tình huống ngoài đời mà Harness hiện tại VẪN CHƯA chặn được:**
  - Nếu một trang web thực tế bị chèn mã độc kiểu prompt injection gián tiếp ngay trong vùng văn bản mô tả hợp lệ (không phải phần tử `opacity < 0.05` và vẫn trỏ về cùng tên miền trong `domain_allow_list`, ví dụ sửa nội dung bảng quy chế trên trang để đánh lừa LLM chọn sai phương án không thuộc 3 trường thanh toán nhạy cảm), cổng an ninh tất định `security_gate` sẽ không phát hiện được vì hành động vẫn hợp lệ về mặt DOM và nguồn gốc miền.
