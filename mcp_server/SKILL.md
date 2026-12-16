---
name: relay
description: Đăng video lên TikTok, YouTube, Facebook qua Relay, viết caption, hẹn giờ, xem hàng đợi. Dùng khi người dùng bảo dịch video rồi đăng, đăng video, lên lịch đăng, viết hoặc sửa caption, hỏi video đã đăng chưa hay vì sao đăng lỗi. Use when asked to publish or schedule a video, write its caption, or check Relay's publish queue.
---

# Relay

Dùng các công cụ `mcp__relay__*` (nếu chưa nạp: ToolSearch "relay"). Không cần mở app Relay: lần gọi đầu tự bật bản chạy ngầm.

## Đăng một video

1. `list_profiles`: chọn hồ sơ và nền tảng. Người dùng chưa nói rõ tài khoản nào thì hỏi.
2. Viết caption và hashtag (tự viết; `write_caption` chỉ chạy khi Relay đã có khoá API AI).
3. `add_video` với `mode` mặc định `draft`: chỉ lưu, không đăng.
4. Cho người dùng xem hồ sơ, nền tảng, caption, giờ đăng. Chỉ khi họ đồng ý mới gọi `schedule` (hoặc `add_video` với `mode` `now`/`schedule`) kèm `confirm_publish=true`.
5. `list_queue`: xem trạng thái, link bài, hoặc lỗi.

## Dịch video (DynaCut)

Dịch, lồng tiếng, che chữ cũ do DynaCut làm. Cần app DynaCut đang mở và MCP `dynacut` đã kết nối (ToolSearch "+dynacut"). Không có thì báo người dùng mở DynaCut, đừng đăng bản chưa dịch thay thế.

**Dịch và lồng tiếng đều tốn số dư DynaCut.** Chỉ `automation_start` khi người dùng đã bảo dịch; nói rõ số video và ngôn ngữ trước.

Chạy một lần dịch:

1. `automation_status`: đang có lô khác thì hỏi người dùng, đừng tự xoá.
2. `automation_add_videos` (đường dẫn tuyệt đối), rồi `automation_set_settings`: `source_language`, `target_language`, `recognition` (`speech` nghe lời nói, `ocr` đọc chữ trên hình), `dubbing`, `cover_old_subtitles`, `subtitles_on_video`. Người dùng không nói gì thì giữ cài đặt đang có.
3. `automation_start`, rồi theo dõi bằng `automation_status` khoảng 30 giây một lần; báo tiến độ cho người dùng. `needs_review` là đang chờ họ xem trong DynaCut. Huỷ: `automation_cancel`.
4. Lấy đường dẫn tệp kết quả của từng video trong `automation_status`.

**Video người dùng đưa:** dịch xong thì `add_video` tệp kết quả như bình thường (mặc định nháp).

**Tự động với nguồn theo dõi:** `set_auto_translate` bật cho một hồ sơ (cần người dùng đồng ý). Không có ai tự nhận video: phải có agent chạy `take_translation`, không thì video bị đánh lỗi sau 15 phút.

**Video Relay đang chờ dịch** (hồ sơ bật dịch tự động): `translation_queue` để xem; `take_translation` nhận một video, dịch `input_path` theo các bước trên, `translation_progress` trong lúc chạy, rồi `finish_translation` với tệp kết quả. Relay **đăng ngay** bản đó, nên phải được người dùng đồng ý (`confirm_publish=true`). Dịch hỏng thì `finish_translation` với `error`. Làm lại: `retry_translation`; bỏ: `cancel_translation`.

Video chờ dịch mà 15 phút không ai nhận sẽ bị Relay đánh lỗi; dùng `retry_translation`.

## Theo dõi khi đang đăng

Ngay sau khi gọi đăng, không im lặng chờ. Cứ khoảng 30 giây:

1. Chờ 30 giây (Bash `sleep 30`).
2. Gọi `publish_status`. Mỗi ảnh trong `pictures` là trang đăng đang chạy.
3. Gửi ảnh cho người dùng bằng `SendUserFile` (đường dẫn `file`), caption một câu: nền tảng, đang ở bước nào. Không có `SendUserFile` thì tả ngắn những gì ảnh cho thấy.
4. Dừng khi `list_queue` báo xong hoặc lỗi, và gửi ảnh cuối kèm kết quả.

Ảnh có hộp thoại lạ, CAPTCHA, yêu cầu xác minh: báo ngay cho người dùng.

## Hiện hay ẩn trình duyệt

Người dùng muốn xem cửa sổ thì `set_browser_mode` `shown`; muốn chạy ẩn thì `headless`; trả về mặc định của hồ sơ thì `profile`. Gọi trước khi đăng. Ảnh theo dõi có ở cả hai chế độ.

## Lưu ý

- Video hẹn giờ chỉ được đăng khi Relay đang chạy. Bản chạy ngầm tắt khi phiên kết thúc nếu không còn video đang đăng hoặc sắp đến giờ. Muốn hẹn xa thì bảo người dùng mở app Relay và để đó.
- Lỗi báo xác minh danh tính hoặc tài khoản bị khoá: không thử lại, báo người dùng tự xử lý.
- Không đăng thử trên tài khoản thật khi người dùng chưa đồng ý.
- Log bản chạy ngầm: `runtime\mcp_backend.log` trong thư mục dữ liệu của Relay.
