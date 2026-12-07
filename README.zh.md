# Relay

<div align="center">

![Relay](desktop/src-tauri/icons/128x128.png)

### 视频自动处理与多平台发布

[![Release](https://img.shields.io/github/v/release/kiyu-syna/Relay?style=flat-square&color=blue)](https://github.com/kiyu-syna/Relay/releases)
[![Platform](https://img.shields.io/badge/Platform-Windows%2010%20%7C%2011-0078d7?style=flat-square)](https://www.microsoft.com/windows)
[![Tauri](https://img.shields.io/badge/Tauri-v2-24c8db?style=flat-square)](https://tauri.app/)

[Tiếng Việt](README.md) | [English](README.en.md) | **中文**

**Relay** 是一款桌面应用，用于查找、整理竖屏短视频，并定时发布到 TikTok、YouTube Shorts 和 Facebook Reels。

Relay 通过 **Playwright 控制真实浏览器**来发布视频，不使用各平台的发布 API。

界面使用 **Tauri v2（Rust + WebView2 + React）**，处理任务由运行在本机的 **Python** 后端完成。

[主要功能](#主要功能) • [工作原理](#工作原理) • [安装](#安装) • [快速开始](#快速开始) • [全天后台运行](#全天后台运行) • [项目结构](#项目结构)

---

</div>

## 主要功能

- **多平台发布**
  - 使用 Playwright 控制真实浏览器而非调用 API，每个配置文件使用独立的登录会话。
  - 发布到 **TikTok**、**YouTube Shorts** 和 **Facebook Reels**，可立即发布或按计划发布。

- **视频来源**
  - 跟踪抖音账号，新视频自动进入队列。
  - 在“发现”中搜索、筛选和收藏视频。
  - 支持本地文件、链接和手机上传。

- **AI 文案**
  - 使用您在设置中配置的 AI 服务翻译和撰写文案。

- **轻量桌面应用**
  - 关闭窗口后缩小到系统托盘，任务继续运行。
  - 安装版会在有新版本时提示更新。

- **DynaCut 集成（可选）**
  - DynaCut 是用于自动翻译视频的独立软件，Relay 不依赖它。
  - 安装 DynaCut 后，可在 **设置 > 集成** 中开启或关闭。

界面支持越南语、英语、简体中文和繁体中文。

---

## 工作原理

### 控制浏览器，而非调用 API

Relay **不会**调用 TikTok、YouTube 或 Facebook 的发布 API。它使用 **Playwright** 控制真实的 Chromium，像您手动操作一样使用网页：打开上传页面、选择视频文件、填写文案、点击发布，然后等待平台确认。

- **无需 API 密钥**，不必注册开发者应用，也不用等待平台审核。
- 在配置文件的浏览器中**登录一次**即可，会话会保留供下次使用。
- **每个配置文件使用独立浏览器**，账号之间不共享 Cookie。
- **代价：** 平台界面改版后，发布功能可能失效，需要更新 Relay。平台要求验证码或身份验证时，需要您在浏览器中手动完成。

### 架构

```mermaid
flowchart TD
    UI["React 界面"] --> Shell["Tauri 外壳 (Rust)"]
    Shell --> API["Python 后端<br/>127.0.0.1"]
    Ext["抖音扩展"] --> API
    API --> Browser["每个配置文件独立的<br/>Chromium"]
    Browser --> Platforms["TikTok / YouTube / Facebook"]
```

Tauri 外壳在本机启动 Python 后端，后端停止时会自动重启。界面通过外壳访问后端，访问令牌在每次启动应用时重新生成。

### 一个视频的处理流程

1. **进入队列。** 视频来自跟踪的账号（按各来源的间隔检查）或由您手动添加。队列保存在磁盘上。
2. **文案。** Relay 按配置文件的设置生成文案。
3. **下载与检查。** 下载视频后，检查文件是否有效且包含音频。
4. **处理（可选）。** 启用了外部处理的配置文件会先把视频交给 DynaCut。
5. **发布。** 使用该配置文件 Chromium 中已登录的会话，并行发布到各平台。
6. **结束。** Relay 记录各平台结果。全部成功后删除下载的文件。

### 出现问题时

- 重试失败的视频时，会跳过已发布成功的平台。
- 每个平台可设置每日发布上限；因超出配额而拒绝上传的平台会暂停。
- 定时视频错过超过 30 分钟（例如电脑关机）时，会顺延到下一个空闲时段。

### 自动更新

安装版从 GitHub 最新发布中读取 `latest.json`。点击更新后，先下载安装包并校验签名，然后才安装；有视频正在处理时不会安装。

---

## 项目结构

```text
Relay/
├── main.py                      # 从源码启动应用
├── Chay_Dyna_TreoMay.bat        # 运行发布版以长时间挂机
├── Tao_Shortcut_Desktop.bat     # 创建桌面快捷方式
├── application/                 # 业务逻辑：跟踪、发现、发布、处理
├── core/                        # 配置与通用工具
├── services/                    # 浏览器、媒体、集成与运行时服务
├── profile_automation/          # 上传自动化与来源监控
│   ├── uploaders/               # YouTube、TikTok、Facebook
│   └── profiles/                # 各配置文件设置（不纳入 git）
├── desktop/                     # Tauri v2 + React 19 应用
│   ├── src/                     # React 界面
│   └── src-tauri/               # Rust 外壳、系统托盘、自动更新
├── desktop_backend/             # 为界面提供服务的 Python API
├── extensions/                  # 抖音浏览器扩展
└── tests/                       # 测试
```

---

## 系统要求

- **操作系统：** Windows 10 或 11（64 位）
- **FFmpeg：** `ffmpeg` 和 `ffprobe` 位于 `PATH` 或 `C:\ffmpeg\bin`（部分视频操作需要）

从源码运行还需要：

- **Python** 3.11 或更高版本
- **Node.js** 20 或更高版本及 npm
- **Rust**（stable）
- **Visual Studio Build Tools**（含 C++ 工作负载）

---

## 安装

### 1. 使用安装包（推荐）

1. 打开 **[Releases](https://github.com/kiyu-syna/Relay/releases)** 页面。
2. 下载最新的安装包 `Relay_<版本号>_x64-setup.exe`。
3. 运行安装包。Relay 会在应用内自行下载 Chromium。

### 2. 从源码运行

#### 第 1 步：克隆仓库

```powershell
git clone https://github.com/kiyu-syna/Relay.git
cd Relay
```

#### 第 2 步：创建 Python 环境

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

#### 第 3 步：安装界面依赖

```powershell
cd desktop
npm ci
cd ..
```

#### 第 4 步：创建设置文件

```powershell
Copy-Item config/settings.example.json config/settings.json
```

> **安全提示：** 请勿将 `config/settings.json`或 API 密钥提交到 git。

### 浏览器扩展

该扩展会在抖音视频上添加 Relay 按钮，便于把视频发送到应用。安装步骤见 [extensions/README.txt](extensions/README.txt)（越南语）。

---

## 快速开始

```powershell
.\.venv\Scripts\python.exe main.py
```

或使用 npm：

```powershell
cd desktop
npm run dev
```

---

## 全天后台运行

1. **系统托盘**
   - 点击关闭按钮 **`[X]`** 会把窗口隐藏到时钟旁的托盘。
   - 左键单击托盘图标可显示或隐藏窗口。
   - 右键单击可显示、隐藏或完全退出。

2. **在源码目录上运行发布版**
   - `Chay_Dyna_TreoMay.bat` 打开已构建的应用，沿用现有配置文件和数据。
   - `Tao_Shortcut_Desktop.bat` 创建桌面快捷方式。

3. **节省内存和 CPU**
   - 在 `config/settings.json` 中将 `MAX_CONCURRENT_UPLOADS` 设为 1 或 2。
   - 在 Windows 电源设置中，接通电源时不要进入睡眠。

---

## 打包与发布

构建安装包（在 `desktop` 目录中运行）：

```powershell
npm run package:win
```

安装包位于 `desktop/src-tauri/target/release/bundle/nsis/`。

发布可供已安装用户更新的版本（需要 GitHub CLI，以及位于 `%USERPROFILE%\.tauri\relay.key` 的签名密钥）：

```powershell
npm run release -- -Version 0.2.0 -Publish -Notes "更新内容"
```

去掉 `-Publish` 则只构建不发布。请勿将版本标记为预发布，并备份签名密钥：密钥丢失后，已安装的应用将无法再更新。

---

## 测试

```powershell
# 后端（在项目根目录运行）
.\.venv\Scripts\python.exe -m unittest discover -s . -p "test_*.py" -q

# 界面
cd desktop
npm run test
```

---

## 安全与隐私

- 登录会话、历史记录、配置文件和设置都保存在本机。
- 敏感文件和构建产物已列入 `.gitignore`。
- 只发布您有权使用的内容，并遵守各平台的条款。

---

## 第三方致谢

- **[Tauri](https://tauri.app/)**：桌面应用框架。
- **[Playwright](https://playwright.dev/)**：浏览器自动化。
- **[Douyin_TikTok_Download_API](https://github.com/Evil0ctal/Douyin_TikTok_Download_API)**：抖音请求签名（Apache 2.0），见 `services/media_ingest/vendor/douyin`。
