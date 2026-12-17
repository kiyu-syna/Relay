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

## Xem thử

**Ra lệnh cho Claude, Relay tự hẹn đăng (MCP)**

![Ra lệnh cho Claude, Relay tự hẹn đăng (MCP)](image/demo/claude-mcp.webp)

QAntigravity, Codex (ChatGPT) và các agent hỗ trợ MCP trên máy cũng tương tự.

### Tích hợp DynaCut: đang lướt Douyin, dịch và lồng tiếng ngay trong Relay

![Cài đặt dịch của DynaCut mở ngay cạnh video đang xem](image/demo/dynacut-trong-relay.webp)

**Kết quả sau khi DynaCut lồng tiếng**

https://github.com/user-attachments/assets/4a76c84c-e5e2-40a5-9655-6fe375819331

**Chiều ngược lại: xuất trong DynaCut, đăng thẳng qua Relay**

![Xuất xong trong DynaCut rồi đăng luôn qua Relay](image/demo/dynacut-dang-qua-relay.webp)

**Tìm video Douyin theo từ khóa, lướt xem và dịch tự động với DynaCut**

![Tìm video Douyin theo từ khóa, lướt xem và dịch tự động](image/demo/relay-kham-pha.webp)

**Lấy video từ điện thoại rồi đăng**

![Lấy video từ điện thoại rồi đăng](image/demo/relay-tu-dien-thoai.webp)

**Tải từ link nhiều nền tảng (TikTok, YouTube) rồi đăng**

![Tải từ link nhiều nền tảng (TikTok, YouTube) rồi đăng](image/demo/relay-tu-link.webp)

**Đăng một video lên nhiều hồ sơ, nhiều nền tảng**

![Đăng một video lên nhiều hồ sơ, nhiều nền tảng](image/demo/relay-dang-bai.webp)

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

## Cho AI agent điều khiển (MCP)

Relay kèm một MCP server (`mcp_server/`) để agent như Claude Code xem hồ sơ, thêm video, viết caption, hẹn giờ và theo dõi hàng đợi. Video mới mặc định là **nháp**; lệnh nào làm bài được đăng đều phải có `confirm_publish: true`. Relay chưa chạy thì lần gọi đầu tự bật bản chạy ngầm.

Chạy từ mã nguồn:

```powershell
claude mcp add relay -- python C:\path\to\Relay\mcp_server\relay_mcp.py
```

Bản cài sẵn (từ 0.3.2), lệnh này đăng ký MCP và chép kèm skill `relay`:

```powershell
& "$env:LOCALAPPDATA\Relay\backend\DynaBackend.exe" agent-setup
```

Gửi ảnh trang đang đăng và bật, ẩn trình duyệt cũng có từ bản 0.3.2.

---

## Cổng kết nối với DynaCut

Relay và [DynaCut](https://dynacut.site/) là hai app chạy riêng, nói chuyện với nhau ngay trên máy bạn.

| Mục | Giá trị |
| --- | --- |
| Địa chỉ | `127.0.0.1` (chỉ máy này, không mở ra mạng) |
| Cổng | `8765`, đổi bằng biến môi trường `DYNA_EXTENSION_PORT` |
| File liên kết | `%LOCALAPPDATA%\Dyna\relay-link.json` (đổi thư mục bằng `DYNA_LINK_DIR`) |
| Xác thực | header `X-Dyna-Token` |

Mỗi lần khởi động, Relay ghi địa chỉ, cổng, mã truy cập và PID vào file liên kết; DynaCut đọc file đó để kết nối. Chỉ cần mở Relay trước, không phải cấu hình gì. **Không chia sẻ file này**, ai có mã trong đó đều điều khiển được Relay trên máy bạn.

---

## Ghi nhận bên thứ ba

- **[Tauri](https://tauri.app/)**: nền tảng ứng dụng desktop.
- **[Playwright](https://playwright.dev/)**: tự động hóa trình duyệt.

---

## Ủng hộ và liên hệ

<div align="center">

Thấy Relay có ích? Mời tác giả một ly cà phê.

<img src="image/support/card-vietqr.png" width="250" alt="Mã VietQR ủng hộ">&nbsp;&nbsp;&nbsp;&nbsp;<img src="image/support/card-wechat.png" width="250" alt="Mã WeChat ủng hộ và liên hệ">

</div>

---

## Giấy phép

Mã của Relay phát hành theo giấy phép [MIT](LICENSE). Phần của bên thứ ba ở trên giữ giấy phép riêng.
