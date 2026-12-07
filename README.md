# Relay

Relay is a Windows desktop application for finding, preparing and publishing short vertical videos to TikTok, YouTube Shorts and Facebook Reels.

The interface is built with Tauri 2 and React. A local Python service does the work: it follows sources, downloads videos, drives the browser for uploads and keeps the job queue.

## Features

- **Profiles.** Each profile has its own browser session, target platforms, caption settings and schedule.
- **Douyin tracking.** Watches the sources of a profile and queues new videos.
- **Discovery.** Searches Douyin, filters and ranks the results, and keeps selected videos for later.
- **Publishing.** Posts local files, links or videos sent from a phone, immediately or on a calendar, to several platforms in parallel.
- **Captions.** Translates and writes captions with an AI provider configured in Settings.
- **Telegram.** Sends job results and alerts, and accepts remote actions.
- **Background operation.** Closing the window keeps Relay running in the system tray.
- **Updates.** The installed application checks for new releases and installs them when you ask.

The interface is available in Vietnamese, English, Simplified Chinese and Traditional Chinese.

### Optional integration: DynaCut

DynaCut is a separate program that translates videos automatically. Relay does not require it. When it is installed on the same computer, the integration can be turned on or off under **Settings > Integrations**, and the translation actions appear in Discovery and Saved.

## Installation

Requirements: Windows 10 or 11 (64-bit).

1. Download `Relay_<version>_x64-setup.exe` from the [Releases](https://github.com/kiyu-syna/Dyna-Tool/releases) page.
2. Run the installer.

Relay downloads its own Chromium runtime from within the application. Some media operations also need `ffmpeg` and `ffprobe`, available on `PATH` or in `C:\ffmpeg\bin`.

### Browser extension

The extension adds a Relay button to Douyin videos so they can be sent to the application. It is loaded unpacked from `extensions/douyin_downloader_9.0.58`; see [extensions/README.txt](extensions/README.txt) for the steps.

## Development

Requirements:

- Python 3.11 or later
- Node.js 20 or later
- Rust (stable)
- Visual Studio Build Tools with the C++ workload

```powershell
git clone https://github.com/kiyu-syna/Dyna-Tool.git
cd Dyna-Tool
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
cd desktop
npm ci
npm run dev
```

Development builds never update themselves.

### Tests

From the project root:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s . -p "test_*.py"
```

From `desktop`:

```powershell
npm test
```

```powershell
npm run lint
```

### Building an installer

From `desktop`:

```powershell
npm run package:win
```

The installer is written to `desktop/src-tauri/target/release/bundle/nsis/`.

### Releasing

Installed copies read `latest.json` from the latest GitHub release and accept only installers signed with the release key. The release script expects that key at `%USERPROFILE%\.tauri\relay.key`.

Build a signed installer without publishing it:

```powershell
npm run release -- -Version 0.2.0
```

Build and publish it as a GitHub release (requires the GitHub CLI):

```powershell
npm run release -- -Version 0.2.0 -Publish -Notes "What changed"
```

Do not mark a release as a pre-release, or installed copies will not see it. Keep a backup of the key: without it, installed copies cannot receive further updates.

## Project layout

| Path | Contents |
| --- | --- |
| `desktop/src` | React interface |
| `desktop/src-tauri` | Tauri shell, tray icon and updater |
| `desktop_backend` | Local HTTP API used by the interface |
| `application` | Use cases: tracking, discovery, publishing, processing |
| `services` | Browser, media, integration and runtime services |
| `profile_automation` | Upload automation and source watchers |
| `core` | Configuration and shared utilities |
| `cloud/telegram-relay` | Cloudflare Worker behind the Telegram bot |
| `extensions` | Browser extension |

## Data and privacy

Profiles, browser sessions, settings and queue state stay on your computer. Profile configurations and `config/settings.json` are excluded from version control; do not commit credentials.

## Third-party code

The Douyin request signing in `services/media_ingest/vendor/douyin` is adapted from [Douyin_TikTok_Download_API](https://github.com/Evil0ctal/Douyin_TikTok_Download_API) under the Apache License 2.0. See the notice and license in that folder.

Use Relay only with content you have the right to publish, and follow the terms of each platform.
