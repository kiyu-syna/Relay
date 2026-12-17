# Relay

<div align="center">

![Relay](desktop/src-tauri/icons/128x128.png)

### 自动处理视频并发布到 TikTok、YouTube Shorts 和 Facebook Reels

[![Release](https://img.shields.io/github/v/release/kiyu-syna/Relay?style=flat-square&color=blue)](https://github.com/kiyu-syna/Relay/releases)
[![Platform](https://img.shields.io/badge/Platform-Windows%2010%20%7C%2011-0078d7?style=flat-square)](https://www.microsoft.com/windows)
[![Tauri](https://img.shields.io/badge/Tauri-v2-24c8db?style=flat-square)](https://tauri.app/)

[Tiếng Việt](README.md) | [English](README.en.md) | **中文**

工作原理：**通过 Playwright 控制真实浏览器**，不使用 API。

界面使用 **Tauri v2（Rust + WebView2 + React）** 编写，**Python** 100% 在本地运行。

---

</div>

## 演示

**告诉 Claude 要发布什么，由 Relay 定时发布（MCP）**

![告诉 Claude 要发布什么，由 Relay 定时发布（MCP）](image/demo/claude-mcp.webp)

录自 Claude Code，已缩短等待时间并隐藏账号提示。Antigravity、Codex (ChatGPT) 等支持本地 MCP 的智能体也可用同样方式连接。

### 内置 DynaCut 联动：刷抖音时直接在 Relay 里翻译配音

![DynaCut 的翻译设置在正在观看的视频旁打开](image/demo/dynacut-trong-relay.webp)

**DynaCut 配音后的效果**

https://github.com/user-attachments/assets/4a76c84c-e5e2-40a5-9655-6fe375819331

**反向联动：在 DynaCut 导出，直接经 Relay 发布**

![在 DynaCut 导出后直接通过 Relay 发布](image/demo/dynacut-dang-qua-relay.webp)

**按关键词搜索抖音，逐个浏览并自动翻译**

![按关键词搜索抖音，逐个浏览并自动翻译](image/demo/relay-kham-pha.webp)

**从手机发送视频后发布**

![从手机发送视频后发布](image/demo/relay-tu-dien-thoai.webp)

**从多个平台的链接下载（TikTok、YouTube）后发布**

![从多个平台的链接下载（TikTok、YouTube）后发布](image/demo/relay-tu-link.webp)

**一个视频发布到多个账号和平台**

![一个视频发布到多个账号和平台](image/demo/relay-dang-bai.webp)

图中抖音视频版权归原作者所有，账号名称为示例，界面为越南语。

## 主要功能

- **多平台发布**
  - 使用 Playwright 控制真实浏览器而非调用 API，每个配置文件使用独立的登录会话。
  - 发布到 **TikTok**、**YouTube Shorts** 和 **Facebook Reels**，可立即发布或按计划发布。
  - 每个配置文件可单独设置代理（HTTP、HTTPS、SOCKS5），登录和发布都经过代理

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
  - DynaCut 是用于自动翻译视频并配音的独立软件。下载地址：https://dynacut.site/

界面支持越南语、英语、简体中文和繁体中文。

---

## 工作原理

### 控制浏览器，而非调用 API

Relay **不会**调用 TikTok、YouTube 或 Facebook 的任何发布 API，无论官方还是非官方。它使用 **Playwright** 控制真实的 Chromium 浏览器，像您手动操作一样使用网页：打开上传页面、选择视频文件、填写文案、点击发布，然后像真人一样等待平台确认。

- **无需 API 密钥**，不必注册开发者应用，也不用等待平台审核。
- 在配置文件的浏览器中**登录一次**即可，会话会保留供下次使用。
- **每个配置文件使用独立浏览器**，账号之间不共享 Cookie。
- **代价：** 平台界面改版后，发布功能可能失效，需要更新 Relay。如遇到问题，欢迎提交 PR 或 Issue。

### 浏览器指纹

- **硬件参数保持本机真实值**（canvas、WebGL、字体）。
- **隐藏自动化特征：** 关闭 `AutomationControlled` 和 `--enable-automation`，网站看不到 `navigator.webdriver`。
- **无头运行时替换 User-Agent** 为普通 Chrome 的标识，不带 `HeadlessChrome`。
- **登录在本机安装的 Chrome 或 Edge 中完成**，以普通方式打开，登录时 Playwright 不介入。
- **每个配置文件有独立的数据目录**（Cookie、登录会话），指纹在多次运行间保持稳定。
- **注意：** 同一台电脑上的各配置文件指纹相同。Relay 不是指纹浏览器（antidetect）。

---

## 项目结构

```text
Relay/
├── run.bat                      # 从源码启动 Relay，不显示终端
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

---

## 快速开始

双击 `run.bat`，或在终端中运行以查看实时日志：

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

2. **节省内存和 CPU**
   - 在 `config/settings.json` 中将 `MAX_CONCURRENT_UPLOADS` 设为 1 或 2。
   - 在 Windows 电源设置中，接通电源时不要进入睡眠。

3. **开机自启**
   - 按 `Win + R`，输入 `shell:startup`，在该文件夹中为 `run.bat` 创建快捷方式，并在“目标”末尾加上 `tray`。

---

## 让 AI 代理操作 Relay（MCP）

Relay 附带一个 MCP 服务器（`mcp_server/`），Claude Code 等代理可以查看账号配置、添加视频、撰写文案、定时发布并查看队列。新视频默认是**草稿**；任何会实际发布的调用都需要 `confirm_publish: true`。如果 Relay 未运行，首次调用会在后台启动它。

从源码运行：

```powershell
claude mcp add relay -- python C:\path\to\Relay\mcp_server\relay_mcp.py
```

安装版（0.3.2 起），下面的命令注册 MCP 服务器并复制 `relay` 技能：

```powershell
& "$env:LOCALAPPDATA\Relay\backend\DynaBackend.exe" agent-setup
```

发布页面截图以及显示或隐藏浏览器同样从 0.3.2 起提供。

---

## 与 DynaCut 的连接

Relay 和 [DynaCut](https://dynacut.site/) 是两个独立运行的应用，在本机上相互通信。

| 项目 | 值 |
| --- | --- |
| 地址 | `127.0.0.1`（仅本机，不对网络开放） |
| 端口 | `8765`，可用环境变量 `DYNA_EXTENSION_PORT` 修改 |
| 链接文件 | `%LOCALAPPDATA%\Dyna\relay-link.json`（目录可用 `DYNA_LINK_DIR` 修改） |
| 认证 | `X-Dyna-Token` 请求头 |

Relay 每次启动时把地址、端口、访问令牌和 PID 写入链接文件，DynaCut 读取它来连接。先打开 Relay 即可，无需任何配置。**请勿分享此文件**：拿到令牌的人可以控制你电脑上的 Relay。

---

## 第三方致谢

- **[Tauri](https://tauri.app/)**：桌面应用框架。
- **[Playwright](https://playwright.dev/)**：浏览器自动化。

---

## 支持与联系

<div align="center">

觉得 Relay 有用？请作者喝杯咖啡。VietQR 需使用越南的银行应用。

<img src="image/support/card-vietqr.png" width="250" alt="VietQR 赞助码">&nbsp;&nbsp;&nbsp;&nbsp;<img src="image/support/card-wechat.png" width="250" alt="微信赞助与联系码">

</div>

---

## 许可证

Relay 自身的代码以 [MIT 许可证](LICENSE) 发布。上述第三方部分适用其各自的条款。
