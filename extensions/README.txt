Relay - tiện ích trình duyệt Douyin
=================================

Thư mục extension:
  extensions/douyin_downloader_9.0.58

Quy trình sử dụng:
1. Mở Relay Desktop. Bridge nội bộ sẽ chạy tại 127.0.0.1:8765.
2. Mở chrome://extensions trong trình duyệt chính dùng để lướt Douyin.
3. Bật Developer mode (Chế độ dành cho nhà phát triển).
4. Tắt hoặc xóa bản cũ của downloader để tránh chạy trùng hai extension.
5. Chọn Load unpacked (Tải tiện ích đã giải nén) và chọn thư mục phía trên.
6. Mở hoặc tải lại trang video Douyin.
7. Nút tải gốc màu xanh trên video sẽ đổi thành nút Relay (logo Relay).
8. Bấm nút Relay: video được lưu vào tab "Đã lưu" của Relay và tải về máy.
9. Shift + bấm nút Relay: lưu như trên, cửa sổ Relay hiện lên với cài đặt dịch tự động của
   video đó. Chưa có gì chạy cho tới khi bấm Bắt đầu.
10. Ctrl + bấm nút Relay: chỉ tải video về thư mục Tải xuống/Relay (không cần mở Relay).

Chọn nhiều video để đăng: ở trang Đăng bài của Relay chọn video từ một trang cá nhân Douyin,
extension bật chế độ tích chọn trên trang đó và gửi danh sách về bản nháp.

Sau mỗi lần sửa mã extension, nhấn Reload tại chrome://extensions và tải lại các
tab Douyin đang mở.

Popup của extension chỉ hiển thị trạng thái kết nối với Relay và cách dùng nút.
Các tính năng tải ảnh, lọc, đổi định dạng và các website khác đã được bỏ; extension chỉ phục vụ
Douyin, TikTok (nút tải) và kết nối với Relay.
