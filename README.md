# Relay

<div align="center">

![Relay](desktop/src-tauri/icons/128x128.png)

### Tự động xử lý và đăng video lên TikTok, YouTube Shorts và Facebook Reels

[![Release](https://img.shields.io/github/v/release/kiyu-syna/Relay?style=flat-square&color=blue)](https://github.com/kiyu-syna/Relay/releases)
[![Platform](https://img.shields.io/badge/Platform-Windows%2010%20%7C%2011-0078d7?style=flat-square)](https://www.microsoft.com/windows)
[![Tauri](https://img.shields.io/badge/Tauri-v2-24c8db?style=flat-square)](https://tauri.app/)

**Tiếng Việt** | [English](README.en.md) | [中文](README.zh.md)

Cơ chế: **điều khiển trình duyệt thật qua Playwright**, không dùng API.

Giao diện viết bằng **Tauri v2 (Rust + WebView2 + React)**,chạy **Python** 100% locally.

---

</div>

## Tính năng chính

- **Đăng lên nhiều nền tảng**
  - Điều khiển trình duyệt thật bằng Playwright thay vì gọi API, mỗi hồ sơ một phiên đăng nhập riêng.
  - Đăng lên **TikTok**, **YouTube Shorts** và **Facebook Reels**, ngay hoặc theo lịch.
  - Gán proxy riêng cho từng hồ sơ (HTTP, HTTPS, SOCKS5), áp dụng cả lúc đăng nhập lẫn đăng bài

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
  - DynaCut là phần mềm riêng để tự động dịch video và lồng tiếng. Link tải: https://dynacut.site/

Giao diện hỗ trợ tiếng Việt, tiếng Anh, tiếng Trung giản thể và phồn thể.

---

## Cơ chế hoạt động

### Điều khiển trình duyệt, không dùng API

Relay **không** gọi bất kỳ API đăng bài chính thức hay không chính thức nào của TikTok, YouTube hay Facebook. Nó dùng **Playwright** điều khiển một trình duyệt Chromium thật và thao tác trên trang web giống như bạn làm tay: mở trang đăng, chọn tệp video, điền caption, bấm đăng rồi chờ nền tảng xác nhận như một người thật.

- **Không cần API key**, không phải đăng ký ứng dụng nhà phát triển hay chờ nền tảng xét duyệt.
- **Đăng nhập một lần** trong trình duyệt của hồ sơ, phiên đăng nhập được giữ lại cho các lần sau.
- **Mỗi hồ sơ một trình duyệt riêng**, các tài khoản không dùng chung cookie.
- **Đánh đổi:** khi nền tảng đổi giao diện, phần đăng bài có thể lỗi và cần cập nhật Relay. Hãy mở PR hoặc Issue nếu có.

### Fingerprint

- **Phần cứng giữ thông số thật của máy** (canvas, WebGL, font).
- **Ẩn dấu hiệu tự động hóa:** tắt cờ `AutomationControlled` và `--enable-automation`, trang web không thấy `navigator.webdriver`.
- **Khi chạy ẩn (headless), User-Agent được thay** bằng của Chrome thường, không còn chữ `HeadlessChrome`.
- **Đăng nhập trong Chrome hoặc Edge** cài trên máy, mở ở chế độ bình thường, Playwright không can thiệp lúc đăng nhập.
- **Mỗi hồ sơ một thư mục dữ liệu riêng** (cookie, phiên đăng nhập), fingerprint ổn định qua các lần chạy.
- **Lưu ý:** các hồ sơ trên cùng một máy có chung fingerprint. Relay không phải trình duyệt antidetect.

---

## Cấu trúc dự án

```text
Relay/
├── run.bat                      # Mở Relay từ mã nguồn, không hiện terminal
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

Bấm đúp `run.bat`, hoặc chạy trong terminal để xem log trực tiếp:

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

2. **Tiết kiệm RAM và CPU**
   - Đặt `MAX_CONCURRENT_UPLOADS` là 1 hoặc 2 trong `config/settings.json`.
   - Trong cài đặt nguồn của Windows, để máy không Sleep khi đang cắm sạc.

3. **Khởi động cùng Windows**
   - Nhấn `Win + R`, gõ `shell:startup`, tạo shortcut tới `run.bat` trong thư mục đó và thêm `tray` vào cuối ô Target.

---

## Ghi nhận bên thứ ba

- **[Tauri](https://tauri.app/)**: nền tảng ứng dụng desktop.
- **[Playwright](https://playwright.dev/)**: tự động hóa trình duyệt.
- **[Douyin_TikTok_Download_API](https://github.com/Evil0ctal/Douyin_TikTok_Download_API)**: phần ký yêu cầu Douyin (Apache 2.0), xem `services/media_ingest/vendor/douyin`.
- Tiện ích `extensions/relay_douyin` còn dùng mã của một tiện ích bên thứ ba, phần đó không thuộc giấy phép MIT của Relay.

---

## Giấy phép

Mã của Relay phát hành theo giấy phép [MIT](LICENSE). Phần của bên thứ ba ở trên giữ giấy phép riêng.
