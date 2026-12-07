# Relay

<div align="center">

![Relay](desktop/src-tauri/icons/128x128.png)

### Tự động xử lý và đăng video lên nhiều nền tảng

[![Release](https://img.shields.io/github/v/release/kiyu-syna/Relay?style=flat-square&color=blue)](https://github.com/kiyu-syna/Relay/releases)
[![Platform](https://img.shields.io/badge/Platform-Windows%2010%20%7C%2011-0078d7?style=flat-square)](https://www.microsoft.com/windows)
[![Tauri](https://img.shields.io/badge/Tauri-v2-24c8db?style=flat-square)](https://tauri.app/)

**Tiếng Việt** | [English](README.en.md) | [中文](README.zh.md)

**Relay** là ứng dụng desktop giúp tìm, chuẩn bị và lên lịch đăng video dọc lên TikTok, YouTube Shorts và Facebook Reels.

Relay đăng bài bằng cách **điều khiển trình duyệt thật qua Playwright**, không dùng API đăng bài của các nền tảng.

Giao diện viết bằng **Tauri v2 (Rust + WebView2 + React)**, phần xử lý chạy bằng **Python** ngay trên máy bạn.

[Tính năng](#tính-năng-chính) • [Cơ chế](#cơ-chế-hoạt-động) • [Cài đặt](#cài-đặt) • [Chạy nhanh](#chạy-nhanh) • [Chạy nền 24/7](#chạy-nền-247) • [Cấu trúc dự án](#cấu-trúc-dự-án)

---

</div>

## Tính năng chính

- **Đăng lên nhiều nền tảng**
  - Điều khiển trình duyệt thật bằng Playwright thay vì gọi API, mỗi hồ sơ một phiên đăng nhập riêng.
  - Đăng lên **TikTok**, **YouTube Shorts** và **Facebook Reels**, ngay hoặc theo lịch.

- **Nguồn video**
  - Theo dõi kênh Douyin và tự đưa video mới vào hàng đợi.
  - Tìm, lọc và lưu video ở mục Khám phá.
  - Nhận video từ tệp trên máy, đường link hoặc điện thoại.

- **Caption bằng AI**
  - Dịch và viết caption bằng dịch vụ AI bạn cấu hình trong Cài đặt.

- **Ứng dụng desktop gọn nhẹ**
  - Đóng cửa sổ là thu về khay hệ thống, công việc vẫn chạy.
  - Bản cài đặt tự báo khi có phiên bản mới.

- **Tích hợp DynaCut (tùy chọn)**
  - DynaCut là phần mềm riêng để tự động dịch video. Relay không bắt buộc phải có nó.
  - Khi máy đã cài DynaCut, bạn bật hoặc tắt ở **Cài đặt > Tích hợp**.

Giao diện hỗ trợ tiếng Việt, tiếng Anh, tiếng Trung giản thể và phồn thể.

---

## Cơ chế hoạt động

### Điều khiển trình duyệt, không dùng API

Relay **không** gọi API đăng bài của TikTok, YouTube hay Facebook. Nó dùng **Playwright** điều khiển một Chromium thật và thao tác trên trang web giống như bạn làm tay: mở trang đăng, chọn tệp video, điền caption, bấm đăng rồi chờ nền tảng xác nhận.

- **Không cần API key**, không phải đăng ký ứng dụng nhà phát triển hay chờ nền tảng xét duyệt.
- **Đăng nhập một lần** trong trình duyệt của hồ sơ, phiên đăng nhập được giữ lại cho các lần sau.
- **Mỗi hồ sơ một trình duyệt riêng**, các tài khoản không dùng chung cookie.
- **Đánh đổi:** khi nền tảng đổi giao diện, phần đăng bài có thể lỗi và cần cập nhật Relay. Khi nền tảng đòi CAPTCHA hoặc xác minh, bạn phải tự xử lý trong trình duyệt.

### Kiến trúc

```mermaid
flowchart TD
    UI["Giao diện React"] --> Shell["Vỏ Tauri (Rust)"]
    Shell --> API["Backend Python<br/>127.0.0.1"]
    Ext["Tiện ích Douyin"] --> API
    API --> Browser["Chromium riêng<br/>của từng hồ sơ"]
    Browser --> Platforms["TikTok / YouTube / Facebook"]
```

Vỏ Tauri khởi động backend Python trên máy và tự khởi động lại nếu backend dừng. Giao diện gọi backend qua vỏ Tauri bằng một token tạo mới mỗi lần mở ứng dụng.

### Vòng đời của một video

1. **Vào hàng đợi.** Video đến từ kênh đang theo dõi (kiểm tra theo chu kỳ của từng nguồn) hoặc do bạn thêm thủ công. Hàng đợi được lưu xuống đĩa.
2. **Caption.** Relay tạo caption theo cài đặt của hồ sơ.
3. **Tải và kiểm tra.** Video được tải về, rồi kiểm tra tệp có hợp lệ và có âm thanh.
4. **Xử lý (tùy chọn).** Hồ sơ có bật xử lý ngoài thì video đi qua DynaCut trước.
5. **Đăng.** Các nền tảng của hồ sơ được đăng song song, dùng phiên đăng nhập sẵn trong Chromium của hồ sơ đó.
6. **Kết thúc.** Relay ghi lại kết quả từng nền tảng. Đăng thành công hết thì tệp tải về được xóa.

### Khi có sự cố

- Đăng lại một video lỗi sẽ bỏ qua các nền tảng đã đăng thành công.
- Mỗi nền tảng có thể đặt giới hạn số video mỗi ngày; nền tảng từ chối vì vượt hạn mức sẽ được tạm dừng.
- Video hẹn giờ bị lỡ quá 30 phút (ví dụ máy tắt) được xếp sang khung giờ trống tiếp theo.

### Tự cập nhật

Bản cài đặt đọc `latest.json` từ bản phát hành mới nhất trên GitHub. Khi bạn bấm cập nhật, Relay tải bộ cài, kiểm tra chữ ký rồi mới cài, và không cài khi đang có video xử lý.

---

## Cấu trúc dự án

```text
Relay/
├── main.py                      # Khởi động ứng dụng từ mã nguồn
├── Chay_Dyna_TreoMay.bat        # Chạy bản release để treo máy
├── Tao_Shortcut_Desktop.bat     # Tạo shortcut ngoài Desktop
├── application/                 # Nghiệp vụ: theo dõi, khám phá, đăng bài, xử lý
├── core/                        # Cấu hình và tiện ích dùng chung
├── services/                    # Trình duyệt, media, tích hợp, runtime
├── profile_automation/          # Tự động hóa đăng bài và theo dõi nguồn
│   ├── uploaders/               # YouTube, TikTok, Facebook
│   └── profiles/                # Cấu hình từng hồ sơ (không đưa lên git)
├── desktop/                     # Ứng dụng Tauri v2 + React 19
│   ├── src/                     # Giao diện React
│   └── src-tauri/               # Vỏ Rust, khay hệ thống, tự cập nhật
├── desktop_backend/             # API Python phục vụ giao diện
├── extensions/                  # Tiện ích trình duyệt cho Douyin
└── tests/                       # Kiểm thử
```

---

## Yêu cầu hệ thống

- **Hệ điều hành:** Windows 10 hoặc 11 (64-bit)
- **FFmpeg:** `ffmpeg` và `ffprobe` trong `PATH` hoặc `C:\ffmpeg\bin` (cần cho một số thao tác video)

Chỉ cần thêm khi chạy từ mã nguồn:

- **Python** 3.11 trở lên
- **Node.js** 20 trở lên và npm
- **Rust** (stable)
- **Visual Studio Build Tools** với workload C++

---

## Cài đặt

### 1. Dùng bản cài sẵn (khuyên dùng)

1. Mở trang **[Releases](https://github.com/kiyu-syna/Relay/releases)**.
2. Tải bộ cài `Relay_<phiên bản>_x64-setup.exe` mới nhất.
3. Chạy bộ cài. Relay tự tải Chromium riêng ngay trong ứng dụng.

### 2. Chạy từ mã nguồn

#### Bước 1: Tải mã nguồn

```powershell
git clone https://github.com/kiyu-syna/Relay.git
cd Relay
```

#### Bước 2: Tạo môi trường Python

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

#### Bước 3: Cài thư viện giao diện

```powershell
cd desktop
npm ci
cd ..
```

#### Bước 4: Tạo file cấu hình

```powershell
Copy-Item config/settings.example.json config/settings.json
```

> **Lưu ý bảo mật:** không đưa `config/settings.json` hay API key lên git.

### Tiện ích trình duyệt

Tiện ích thêm nút Relay vào video Douyin để gửi sang ứng dụng. Cách cài xem tại [extensions/README.txt](extensions/README.txt).

---

## Chạy nhanh

```powershell
.\.venv\Scripts\python.exe main.py
```

Hoặc chạy bằng npm:

```powershell
cd desktop
npm run dev
```

---

## Chạy nền 24/7

1. **Khay hệ thống**
   - Nút đóng **`[X]`** ẩn cửa sổ xuống khay cạnh đồng hồ.
   - Bấm chuột trái vào biểu tượng để ẩn hoặc hiện cửa sổ.
   - Bấm chuột phải để hiện, ẩn hoặc thoát hẳn.

2. **Chạy bản release trên thư mục mã nguồn**
   - `Chay_Dyna_TreoMay.bat` mở bản đã build, dùng chung hồ sơ và dữ liệu hiện có.
   - `Tao_Shortcut_Desktop.bat` tạo shortcut ngoài Desktop.

3. **Tiết kiệm RAM và CPU**
   - Đặt `MAX_CONCURRENT_UPLOADS` là 1 hoặc 2 trong `config/settings.json`.
   - Trong cài đặt nguồn của Windows, để máy không Sleep khi đang cắm sạc.

---

## Đóng gói và phát hành

Tạo bộ cài (chạy trong thư mục `desktop`):

```powershell
npm run package:win
```

Bộ cài nằm ở `desktop/src-tauri/target/release/bundle/nsis/`.

Phát hành một phiên bản để các máy đã cài tự cập nhật (cần GitHub CLI và khóa ký tại `%USERPROFILE%\.tauri\relay.key`):

```powershell
npm run release -- -Version 0.2.0 -Publish -Notes "Nội dung thay đổi"
```

Bỏ `-Publish` nếu chỉ muốn build thử. Không đánh dấu bản phát hành là pre-release, và giữ bản sao lưu của khóa ký: mất khóa thì các máy đã cài không cập nhật được nữa.

---

## Kiểm thử

```powershell
# Backend (chạy ở thư mục gốc)
.\.venv\Scripts\python.exe -m unittest discover -s . -p "test_*.py" -q

# Giao diện
cd desktop
npm run test
```

---

## Bảo mật và quyền riêng tư

- Phiên đăng nhập, lịch sử, hồ sơ và cài đặt đều nằm trên máy bạn.
- File nhạy cảm và bản build đã được khai báo trong `.gitignore`.
- Chỉ đăng nội dung bạn có quyền sử dụng và tuân thủ điều khoản của từng nền tảng.

---

## Ghi nhận bên thứ ba

- **[Tauri](https://tauri.app/)**: nền tảng ứng dụng desktop.
- **[Playwright](https://playwright.dev/)**: tự động hóa trình duyệt.
- **[Douyin_TikTok_Download_API](https://github.com/Evil0ctal/Douyin_TikTok_Download_API)**: phần ký yêu cầu Douyin (Apache 2.0), xem `services/media_ingest/vendor/douyin`.
