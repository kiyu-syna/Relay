# Relay

<div align="center">

![Relay](desktop/src-tauri/icons/128x128.png)

### Automatically process and publish videos to TikTok, YouTube Shorts and Facebook Reels

[![Release](https://img.shields.io/github/v/release/kiyu-syna/Relay?style=flat-square&color=blue)](https://github.com/kiyu-syna/Relay/releases)
[![Platform](https://img.shields.io/badge/Platform-Windows%2010%20%7C%2011-0078d7?style=flat-square)](https://www.microsoft.com/windows)
[![Tauri](https://img.shields.io/badge/Tauri-v2-24c8db?style=flat-square)](https://tauri.app/)

[Tiếng Việt](README.md) | **English** | [中文](README.zh.md)

How it works: **driving a real browser with Playwright**, no APIs.

The interface is built with **Tauri v2 (Rust + WebView2 + React)**, and **Python** runs 100% locally.

---

</div>

## See it

**Tell Claude what to publish, Relay schedules it (MCP)**

![Tell Claude what to publish, Relay schedules it (MCP)](image/demo/claude-mcp.webp)

Recorded from Claude Code, with the waiting shortened and account notices hidden. Antigravity, Codex (ChatGPT) and other agents that run local MCP servers can be connected the same way.

**Translate and dub with DynaCut, publish with Relay**

https://github.com/user-attachments/assets/4a76c84c-e5e2-40a5-9655-6fe375819331

Need translation and dubbing before publishing? **[Get DynaCut](https://dynacut.site/)**

Turn the sound on to hear the dubbing. Here DynaCut translates into Vietnamese. The original video belongs to its Douyin publisher.

**Export in DynaCut, then publish straight through Relay**

![Export in DynaCut, then publish straight through Relay](image/demo/dynacut-dang-qua-relay.webp)

**Search Douyin by keyword, flip through and translate automatically**

![Search Douyin by keyword, flip through and translate automatically](image/demo/relay-kham-pha.webp)

**Send a video from your phone, then publish**

![Send a video from your phone, then publish](image/demo/relay-tu-dien-thoai.webp)

**Download from links on several platforms (TikTok, YouTube), then publish**

![Download from links on several platforms (TikTok, YouTube), then publish](image/demo/relay-tu-link.webp)

**Publish one video to several profiles and platforms**

![Publish one video to several profiles and platforms](image/demo/relay-dang-bai.webp)

Douyin videos shown belong to their creators; profile names are made up. The interface is in Vietnamese here.

## Key Features

- **Multi-platform publishing**
  - Drives a real browser with Playwright instead of calling APIs, with a separate signed-in session per profile.
  - Publishes to **TikTok**, **YouTube Shorts** and **Facebook Reels**, immediately or on a schedule.
  - A separate proxy per profile (HTTP, HTTPS, SOCKS5), used for both signing in and publishing

- **Video sources**
  - Tracks Douyin channels and queues new videos.
  - Searches, filters and saves videos in Discovery.
  - Accepts local files, links and uploads from a phone.

- **AI captions**
  - Translates and writes captions with the AI provider you configure in Settings.

- **Lightweight desktop app**
  - Closing the window keeps Relay working from the system tray.
  - The installed app tells you when a new version is available.

- **DynaCut integration (optional)**
  - DynaCut is a separate program that translates and dubs videos automatically. Download: https://dynacut.site/

The interface is available in Vietnamese, English, Simplified Chinese and Traditional Chinese.

---

## How It Works

### Browser control, not APIs

Relay does **not** call any TikTok, YouTube or Facebook publishing API, official or unofficial. It uses **Playwright** to drive a real Chromium browser and works the website as you would by hand: open the upload page, choose the video file, fill in the caption, press publish and wait for the platform to confirm, like a real person.

- **No API keys**, no developer app to register and no platform review to wait for.
- **Sign in once** in the profile's browser; the session is kept for next time.
- **A separate browser per profile**, so accounts do not share cookies.
- **The trade-off:** when a platform changes its interface, publishing can break until Relay is updated. Please open a PR or an Issue if that happens.

### Fingerprint

- **Hardware values are your machine's own** (canvas, WebGL, fonts).
- **Automation markers are hidden:** the `AutomationControlled` and `--enable-automation` switches are turned off, so sites do not see `navigator.webdriver`.
- **In headless runs the User-Agent is replaced** with a normal Chrome one, without `HeadlessChrome`.
- **Sign-in happens in the Chrome or Edge** installed on your computer, opened normally, without Playwright involved.
- **Each profile has its own data folder** (cookies, sessions), and the fingerprint stays stable between runs.
- **Note:** profiles on the same computer share one fingerprint. Relay is not an antidetect browser.

---

## Project Structure

```text
Relay/
├── run.bat                      # Opens Relay from source, without a terminal
├── application/                 # Use cases: tracking, discovery, publishing, processing
├── core/                        # Configuration and shared utilities
├── services/                    # Browser, media, integration and runtime services
├── profile_automation/          # Upload automation and source watchers
│   ├── uploaders/               # YouTube, TikTok, Facebook
│   └── profiles/                # Per-profile settings (not tracked by git)
├── desktop/                     # Tauri v2 + React 19 application
│   ├── src/                     # React interface
│   └── src-tauri/               # Rust shell, system tray, updater
├── desktop_backend/             # Python API serving the interface
└── tests/                       # Tests
```

---

## System Requirements

- **Operating system:** Windows 10 or 11 (64-bit)
- **FFmpeg:** `ffmpeg` and `ffprobe` on `PATH` or in `C:\ffmpeg\bin` (needed for some video operations)

Additionally, to run from source:

- **Python** 3.11 or later
- **Node.js** 20 or later and npm
- **Rust** (stable)
- **Visual Studio Build Tools** with the C++ workload

---

## Installation

### 1. Pre-built release (recommended)

1. Open the **[Releases](https://github.com/kiyu-syna/Relay/releases)** page.
2. Download the latest installer, `Relay_<version>_x64-setup.exe`.
3. Run it. Relay downloads its own Chromium from within the application.

### 2. From source

#### Step 1: Clone the repository

```powershell
git clone https://github.com/kiyu-syna/Relay.git
cd Relay
```

#### Step 2: Create the Python environment

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

#### Step 3: Install the interface dependencies

```powershell
cd desktop
npm ci
cd ..
```

#### Step 4: Create the settings file

```powershell
Copy-Item config/settings.example.json config/settings.json
```

> **Security notice:** never commit `config/settings.json` or API keys.

---

## Quick Start

Double-click `run.bat`, or run it in a terminal to watch the log:

```powershell
cd desktop
npm run dev
```

---

## 24/7 Background Operation

1. **System tray**
   - The close button **`[X]`** hides the window to the tray next to the clock.
   - Left-click the tray icon to show or hide the window.
   - Right-click it to show, hide or quit completely.

2. **Saving RAM and CPU**
   - Set `MAX_CONCURRENT_UPLOADS` to 1 or 2 in `config/settings.json`.
   - In Windows power settings, keep the computer from sleeping while plugged in.

3. **Start with Windows**
   - Press `Win + R`, type `shell:startup`, create a shortcut to `run.bat` in that folder and add `tray` at the end of its Target.

---

## Driving Relay from an AI agent (MCP)

Relay ships an MCP server (`mcp_server/`) so an agent such as Claude Code can list profiles, add videos, write captions, schedule and watch the queue. A new video is a **draft** by default; any call that makes a post go out needs `confirm_publish: true`. If Relay is not running, the first call starts it in the background.

From source:

```powershell
claude mcp add relay -- python C:\path\to\Relay\mcp_server\relay_mcp.py
```

Installed app (0.3.2 and later), which registers the MCP server and copies the `relay` skill:

```powershell
& "$env:LOCALAPPDATA\Relay\backend\DynaBackend.exe" agent-setup
```

Screenshots of the page being published and showing or hiding the browser also arrive with 0.3.2.

---

## Connecting with DynaCut

Relay and [DynaCut](https://dynacut.site/) run as separate apps and talk to each other on your computer.

| Item | Value |
| --- | --- |
| Address | `127.0.0.1` (this computer only, not exposed to the network) |
| Port | `8765`, change with the `DYNA_EXTENSION_PORT` environment variable |
| Link file | `%LOCALAPPDATA%\Dyna\relay-link.json` (folder set by `DYNA_LINK_DIR`) |
| Authentication | `X-Dyna-Token` header |

On every start Relay writes the address, port, access token and PID to the link file; DynaCut reads it to connect. Just open Relay first, nothing to configure. **Do not share this file**: anyone with the token can control Relay on your computer.

---

## Third-Party Credits

- **[Tauri](https://tauri.app/)**: desktop application framework.
- **[Playwright](https://playwright.dev/)**: browser automation.

---

## Support and Contact

<div align="center">

Find Relay useful? Buy the author a coffee. VietQR works with Vietnamese banking apps.

<img src="image/support/card-vietqr.png" width="250" alt="VietQR support code">&nbsp;&nbsp;&nbsp;&nbsp;<img src="image/support/card-wechat.png" width="250" alt="WeChat support and contact code">

</div>

---

## License

Relay's own code is released under the [MIT license](LICENSE). The third-party parts above keep their own terms.
