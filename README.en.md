# Relay

<div align="center">

![Relay](desktop/src-tauri/icons/128x128.png)

### Automated Video Processing and Multi-Platform Publishing

[![Release](https://img.shields.io/github/v/release/kiyu-syna/Relay?style=flat-square&color=blue)](https://github.com/kiyu-syna/Relay/releases)
[![Platform](https://img.shields.io/badge/Platform-Windows%2010%20%7C%2011-0078d7?style=flat-square)](https://www.microsoft.com/windows)
[![Tauri](https://img.shields.io/badge/Tauri-v2-24c8db?style=flat-square)](https://tauri.app/)

[Tiếng Việt](README.md) | **English** | [中文](README.zh.md)

**Relay** is a desktop application for finding, preparing and scheduling vertical videos for TikTok, YouTube Shorts and Facebook Reels.

Relay publishes by **driving a real browser with Playwright**; it does not use the platforms' publishing APIs.

The interface is built with **Tauri v2 (Rust + WebView2 + React)**, and a **Python** backend does the work on your own computer.

[Features](#key-features) • [How It Works](#how-it-works) • [Installation](#installation) • [Quick Start](#quick-start) • [24/7 Operation](#247-background-operation) • [Project Structure](#project-structure)

---

</div>

## Key Features

- **Multi-platform publishing**
  - Drives a real browser with Playwright instead of calling APIs, with a separate signed-in session per profile.
  - Publishes to **TikTok**, **YouTube Shorts** and **Facebook Reels**, immediately or on a schedule.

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
  - DynaCut is a separate program that translates videos automatically. Relay does not require it.
  - When DynaCut is installed, turn the integration on or off under **Settings > Integrations**.

The interface is available in Vietnamese, English, Simplified Chinese and Traditional Chinese.

---

## How It Works

### Browser control, not APIs

Relay does **not** call the TikTok, YouTube or Facebook publishing APIs. It uses **Playwright** to drive a real Chromium and works the website as you would by hand: open the upload page, choose the video file, fill in the caption, press publish and wait for the platform to confirm.

- **No API keys**, no developer app to register and no platform review to wait for.
- **Sign in once** in the profile's browser; the session is kept for next time.
- **A separate browser per profile**, so accounts do not share cookies.
- **The trade-off:** when a platform changes its interface, publishing can break until Relay is updated. When a platform asks for a CAPTCHA or verification, you have to complete it in the browser.

### Architecture

```mermaid
flowchart TD
    UI["React interface"] --> Shell["Tauri shell (Rust)"]
    Shell --> API["Python backend<br/>127.0.0.1"]
    Ext["Douyin extension"] --> API
    API --> Browser["A Chromium per profile"]
    Browser --> Platforms["TikTok / YouTube / Facebook"]
```

The Tauri shell starts the Python backend on your computer and restarts it if it stops. The interface reaches the backend through the shell, using a token generated each time the app starts.

### Life of a video

1. **Queued.** A video comes from a tracked channel (checked at each source's interval) or is added by you. The queue is saved to disk.
2. **Caption.** Relay builds the caption from the profile's settings.
3. **Download and check.** The video is downloaded, then checked to be a valid file with audio.
4. **Processing (optional).** Profiles that use outside processing send the video through DynaCut first.
5. **Publish.** The profile's platforms are published in parallel, using the sessions signed in to that profile's Chromium.
6. **Finish.** Relay records the result for each platform. Once all succeed, the downloaded file is deleted.

### When something goes wrong

- Retrying a failed video skips the platforms that already succeeded.
- Each platform can have a daily limit; a platform that refuses uploads for exceeding its quota is paused.
- A scheduled video missed by more than 30 minutes (for example, the computer was off) moves to the next free slot.

### Updates

The installed app reads `latest.json` from the latest GitHub release. When you press update, it downloads the installer, verifies its signature and only then installs it. It will not install while a video is being processed.

---

## Project Structure

```text
Relay/
├── main.py                      # Starts the application from source
├── Chay_Dyna_TreoMay.bat        # Runs the release build for unattended use
├── Tao_Shortcut_Desktop.bat     # Creates a desktop shortcut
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
├── extensions/                  # Browser extension for Douyin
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

### Browser extension

The extension adds a Relay button to Douyin videos so they can be sent to the application. See [extensions/README.txt](extensions/README.txt) (in Vietnamese) for the steps.

---

## Quick Start

```powershell
.\.venv\Scripts\python.exe main.py
```

Or with npm:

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

2. **Release build on top of the source folder**
   - `Chay_Dyna_TreoMay.bat` opens the built app with your existing profiles and data.
   - `Tao_Shortcut_Desktop.bat` creates a desktop shortcut.

3. **Saving RAM and CPU**
   - Set `MAX_CONCURRENT_UPLOADS` to 1 or 2 in `config/settings.json`.
   - In Windows power settings, keep the computer from sleeping while plugged in.

---

## Building and Releasing

Build the installer (from `desktop`):

```powershell
npm run package:win
```

The installer is written to `desktop/src-tauri/target/release/bundle/nsis/`.

Publish a version that installed copies can update to (requires the GitHub CLI and the signing key at `%USERPROFILE%\.tauri\relay.key`):

```powershell
npm run release -- -Version 0.2.0 -Publish -Notes "What changed"
```

Leave out `-Publish` to build without publishing. Do not mark a release as a pre-release, and keep a backup of the signing key: without it, installed copies cannot be updated.

---

## Testing

```powershell
# Backend (from the project root)
.\.venv\Scripts\python.exe -m unittest discover -s . -p "test_*.py" -q

# Interface
cd desktop
npm run test
```

---

## Security and Privacy

- Sign-in sessions, history, profiles and settings stay on your computer.
- Sensitive files and build output are listed in `.gitignore`.
- Publish only content you have the right to use, and follow the terms of each platform.

---

## Third-Party Credits

- **[Tauri](https://tauri.app/)**: desktop application framework.
- **[Playwright](https://playwright.dev/)**: browser automation.
- **[Douyin_TikTok_Download_API](https://github.com/Evil0ctal/Douyin_TikTok_Download_API)**: Douyin request signing (Apache 2.0), see `services/media_ingest/vendor/douyin`.
