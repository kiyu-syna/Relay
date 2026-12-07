from __future__ import annotations

import html
import json
import os
import re
import secrets
import socket
import subprocess
import threading
import time
import uuid
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import BinaryIO, Callable
from urllib.parse import parse_qs, unquote, urlparse

from fastapi import HTTPException, Query

from .runtime import logger, runtime_dir


DEFAULT_SESSION_TTL_SECONDS = 10 * 60
DEFAULT_MAX_BYTES = 10 * 1024 * 1024 * 1024

EXTENSION_MIME = {
    ".mp4": "video/mp4",
    ".m4v": "video/mp4",
    ".mov": "video/quicktime",
    ".webm": "video/webm",
    ".mkv": "video/x-matroska",
    ".avi": "video/x-msvideo",
}

MIME_EXTENSION = {mime: extension for extension, mime in EXTENSION_MIME.items()}


class MobileUploadError(RuntimeError):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


@dataclass
class MobileUploadRecord:
    id: str
    name: str
    mime: str
    bytes: int
    path: str
    created_at: int

    def snapshot(self) -> dict[str, object]:
        return {
            "id": self.id,
            "name": self.name,
            "mime": self.mime,
            "bytes": self.bytes,
            "path": self.path,
            "createdAt": self.created_at,
        }


@dataclass
class MobileUploadSession:
    id: str
    token: str
    locale: str
    urls: list[str]
    expires_at: int
    files: list[MobileUploadRecord] = field(default_factory=list)
    closing: bool = False
    active_uploads: int = 0
    condition: threading.Condition = field(
        default_factory=lambda: threading.Condition(threading.RLock())
    )
    timer: threading.Timer | None = None

    def snapshot(self) -> dict[str, object]:
        with self.condition:
            return {
                "id": self.id,
                "urls": list(self.urls),
                "expiresAt": self.expires_at,
                "files": [record.snapshot() for record in self.files],
            }


def _is_private_ipv4(address: str) -> bool:
    try:
        parts = [int(part) for part in address.split(".")]
    except ValueError:
        return False
    if len(parts) != 4 or any(part < 0 or part > 255 for part in parts):
        return False
    return (
        parts[0] == 10
        or (parts[0] == 172 and 16 <= parts[1] <= 31)
        or (parts[0] == 192 and parts[1] == 168)
    )


def local_ipv4_addresses() -> list[str]:
    candidates: set[str] = set()
    # The address the computer uses to reach the internet is the real Wi-Fi/Ethernet one: it goes first,
    # ahead of virtual adapters (VMware, VPN) that a phone cannot reach.
    primary = ""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(("8.8.8.8", 80))
            primary = str(probe.getsockname()[0])
            candidates.add(primary)
    except OSError:
        pass
    try:
        for item in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            candidates.add(str(item[4][0]))
    except OSError:
        pass
    return sorted(
        (address for address in candidates if address != "127.0.0.1"),
        key=lambda address: (address != primary, not _is_private_ipv4(address), address),
    )


def _safe_original_name(value: str) -> str:
    name = unquote(value).replace("\\", "/").rsplit("/", 1)[-1].strip()[:180]
    if not name or name in {".", ".."} or any(ord(char) < 32 for char in name):
        raise MobileUploadError(400, "Tên file không hợp lệ")
    return name


def _available_stored_name(directory: Path, name: str, extension: str) -> str:
    raw_stem = Path(name).stem
    safe_stem = re.sub(r'[<>:"/\\|?*]+', "_", raw_stem).strip(" .")[:120]
    safe_stem = safe_stem or "media"
    candidate = f"{safe_stem}{extension}"
    if not (directory / candidate).exists():
        return candidate
    return f"{safe_stem}-{uuid.uuid4().hex[:8]}{extension}"


def _media_descriptor(name: str, raw_mime: str) -> tuple[str, str]:
    extension = Path(name).suffix.lower()
    mime = raw_mime.split(";", 1)[0].strip().lower()
    if extension in EXTENSION_MIME:
        return extension, EXTENSION_MIME[extension]
    mime_extension = MIME_EXTENSION.get(mime)
    if mime_extension:
        return mime_extension, mime
    raise MobileUploadError(415, "Định dạng media không được hỗ trợ")


def _convert_heic_to_jpeg(source: Path, destination: Path) -> None:
    from .ffmpeg_utils import find_ffmpeg_binary

    ffmpeg = find_ffmpeg_binary()
    if not ffmpeg:
        raise MobileUploadError(503, "Không thể chuyển đổi ảnh HEIC trên thiết bị này")
    completed = subprocess.run(
        [ffmpeg, "-y", "-i", str(source), "-frames:v", "1", "-q:v", "2", str(destination)],
        capture_output=True,
        timeout=90,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        check=False,
    )
    if completed.returncode != 0 or not destination.is_file():
        raise MobileUploadError(415, "Không thể chuyển đổi ảnh HEIC")


def _matches_signature(data: bytes, mime: str, extension: str) -> bool:
    segment = lambda start, length: data[start : start + length]
    iso_brand = segment(8, 32) if len(data) >= 12 and segment(4, 4) == b"ftyp" else b""
    if mime == "image/jpeg":
        return data.startswith(b"\xff\xd8\xff")
    if mime == "image/png":
        return data.startswith(b"\x89PNG\r\n\x1a\n")
    if mime == "image/gif":
        return data.startswith((b"GIF87a", b"GIF89a"))
    if mime == "image/webp":
        return segment(0, 4) == b"RIFF" and segment(8, 4) == b"WEBP"
    if mime == "image/bmp":
        return data.startswith(b"BM")
    if mime == "image/avif":
        return b"avif" in iso_brand or b"avis" in iso_brand
    if mime in {"image/heic", "image/heif"}:
        return any(
            brand in iso_brand
            for brand in (b"heic", b"heix", b"hevc", b"hevx", b"mif1", b"msf1")
        )
    if mime in {"video/mp4", "video/quicktime", "audio/mp4"}:
        return bool(iso_brand)
    if mime == "video/webm" or extension == ".mkv":
        return data.startswith(b"\x1a\x45\xdf\xa3")
    if extension == ".avi":
        return segment(0, 4) == b"RIFF" and segment(8, 4) == b"AVI "
    if mime == "audio/mpeg":
        return data.startswith(b"ID3") or (
            len(data) > 1 and data[0] == 0xFF and data[1] & 0xE0 == 0xE0
        )
    if mime == "audio/wav":
        return segment(0, 4) == b"RIFF" and segment(8, 4) == b"WAVE"
    if mime == "audio/aac":
        return len(data) > 1 and data[0] == 0xFF and data[1] & 0xF6 == 0xF0
    if mime in {"audio/ogg", "audio/opus"}:
        return data.startswith(b"OggS")
    if mime == "audio/flac":
        return data.startswith(b"fLaC")
    return False


def _mobile_copy(locale: str) -> dict[str, str]:
    copies = {
        "vi": {
            "page": "Tải media từ điện thoại",
            "title": "Gửi video tới Relay",
            "hint": "Điện thoại và máy tính cần kết nối cùng mạng Wi-Fi.",
            "choose": "Chọn media từ điện thoại",
            "note": "Chỉ nhận video. Có thể chọn nhiều file.",
            "waiting": "Đang chờ...",
            "sent": "Đã gửi vào Relay",
            "failed": "Tải lên thất bại",
            "interrupted": "Mất kết nối",
            "connected_status": "Wi-Fi LAN · Đã kết nối",
            "drop_hint": "hoặc chạm vào đây để duyệt file",
            "video_badge": "Video",
            "image_badge": "Hình ảnh",
            "audio_badge": "Âm thanh",
            "all_done_title": "Tất cả file đã sẵn sàng!",
            "all_done_desc": "Đã chuyển toàn bộ video vào Relay thành công.",
            "upload_more": "Tải thêm file khác",
            "retry": "Thử lại",
            "uploading_batch": "Đang tải",
            "files": "file",
            "of": "trên",
            "done": "Hoàn tất",
        },
        "en": {
            "page": "Upload from phone",
            "title": "Send videos to Relay",
            "hint": "Keep your phone and computer on the same Wi-Fi network.",
            "choose": "Choose media from this device",
            "note": "Videos only. You can pick several files.",
            "waiting": "Waiting...",
            "sent": "Sent to Relay",
            "failed": "Upload failed",
            "interrupted": "Connection interrupted",
            "connected_status": "Wi-Fi LAN · Connected",
            "drop_hint": "or tap here to browse files",
            "video_badge": "Video",
            "image_badge": "Photos",
            "audio_badge": "Audio",
            "all_done_title": "All files ready!",
            "all_done_desc": "All videos were sent to Relay.",
            "upload_more": "Upload more files",
            "retry": "Retry",
            "uploading_batch": "Uploading",
            "files": "files",
            "of": "of",
            "done": "Done",
        },
        "zh": {
            "page": "手机上传素材",
            "title": "发送视频到 Relay",
            "hint": "手机和电脑需要连接同一个 Wi-Fi 网络。",
            "choose": "选择手机中的素材",
            "note": "仅接收视频，可多选。",
            "waiting": "等待上传...",
            "sent": "已发送到 Relay",
            "failed": "上传失败",
            "interrupted": "网络中断",
            "connected_status": "局域网 Wi-Fi · 已连接",
            "drop_hint": "或点击此处浏览文件",
            "video_badge": "视频",
            "image_badge": "图片",
            "audio_badge": "音频",
            "all_done_title": "全部素材已就绪！",
            "all_done_desc": "全部视频已成功发送到 Relay。",
            "upload_more": "继续上传更多",
            "retry": "重试",
            "uploading_batch": "正在上传",
            "files": "个文件",
            "of": "/",
            "done": "已完成",
        },
    }
    return copies.get(locale, copies["en"])


def _mobile_page(locale: str) -> bytes:
    copy = _mobile_copy(locale)
    escaped = {key: html.escape(value) for key, value in copy.items()}
    script_copy = json.dumps(copy, ensure_ascii=True)
    document = f"""<!doctype html>
<html lang="{html.escape(locale)}">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no,viewport-fit=cover">
  <meta name="theme-color" content="#161a21">
  <meta name="apple-mobile-web-app-capable" content="yes">
  <meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
  <title>Relay · {escaped['page']}</title>
  <style>
    :root {{
      color-scheme: dark;
      --app: #161a21;
      --surface: #202631;
      --surface-2: #252c38;
      --surface-3: #2c3441;
      --border: #343d4c;
      --border-strong: #465164;
      --accent: #62a0ff;
      --accent-soft: #213551;
      --success: #58c697;
      --success-soft: #203b32;
      --danger: #ff7c86;
      --danger-soft: #472a30;
      --text: #e8edf5;
      --text-2: #b1bac9;
      --muted: #8490a2;
      font-family: "Inter", "Segoe UI", "Microsoft YaHei UI", "Microsoft YaHei", sans-serif;
    }}
    * {{ box-sizing: border-box; -webkit-tap-highlight-color: transparent; margin: 0; padding: 0; }}
    body {{
      background: var(--app);
      color: var(--text);
      min-height: 100vh;
      min-height: 100dvh;
      display: flex;
      flex-direction: column;
      align-items: center;
      justify-content: flex-start;
      padding: 16px 16px max(24px, env(safe-area-inset-bottom)) 16px;
      touch-action: manipulation;
    }}
    .app-shell {{
      width: min(480px, 100%);
      display: flex;
      flex-direction: column;
      gap: 16px;
    }}
    .top-header {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      padding: 6px 4px;
    }}
    .brand {{
      display: flex;
      align-items: center;
      gap: 10px;
      text-decoration: none;
    }}
    .brand-logo {{
      width: 32px;
      height: 32px;
      border-radius: 7px;
      background: var(--accent-soft);
      border: 1px solid var(--accent);
      display: grid;
      place-items: center;
    }}
    .brand-logo svg {{ width: 18px; height: 18px; fill: var(--accent); }}
    .brand-name {{
      font-size: 17px;
      font-weight: 700;
      letter-spacing: -0.3px;
      color: var(--text);
    }}
    .status-pill {{
      display: inline-flex;
      align-items: center;
      gap: 6px;
      padding: 4px 10px;
      border-radius: 5px;
      background: var(--success-soft);
      border: 1px solid var(--success);
      font-size: 11px;
      font-weight: 500;
      color: var(--success);
    }}
    .live-dot {{
      width: 6px;
      height: 6px;
      border-radius: 50%;
      background: var(--success);
      animation: pulse-dot 2s infinite;
    }}
    @keyframes pulse-dot {{
      0% {{ opacity: .7; }}
      50% {{ opacity: 1; }}
      100% {{ opacity: .7; }}
    }}
    .main-panel {{
      background: var(--surface);
      border: 1px solid var(--border-strong);
      border-radius: 8px;
      padding: 22px 18px;
      box-shadow: 0 20px 54px color-mix(in srgb, var(--app) 72%, transparent);
      display: flex;
      flex-direction: column;
      gap: 18px;
    }}
    .heading-group {{
      text-align: center;
      display: flex;
      flex-direction: column;
      gap: 5px;
    }}
    h1 {{
      font-size: 20px;
      font-weight: 700;
      letter-spacing: -0.4px;
      color: var(--text);
    }}
    p.hint {{
      font-size: 13px;
      color: var(--text-2);
      line-height: 1.45;
    }}
    .pick-zone {{
      display: flex;
      flex-direction: column;
      align-items: center;
      justify-content: center;
      gap: 12px;
      padding: 24px 16px;
      border: 1.5px dashed var(--border-strong);
      border-radius: 7px;
      background: var(--surface-2);
      cursor: pointer;
      transition: all 0.2s cubic-bezier(0.4, 0, 0.2, 1);
      position: relative;
      overflow: hidden;
    }}
    .pick-zone:active {{
      background: var(--accent-soft);
      border-color: var(--accent);
      transform: scale(0.99);
    }}
    .pick-zone input[type="file"] {{
      position: absolute;
      inset: 0;
      opacity: 0;
      cursor: pointer;
      width: 100%;
      height: 100%;
      font-size: 16px;
    }}
    .pick-icon-wrap {{
      width: 52px;
      height: 52px;
      border-radius: 7px;
      background: var(--accent-soft);
      border: 1px solid var(--accent);
      display: grid;
      place-items: center;
      color: var(--accent);
    }}
    .pick-icon-wrap svg {{ width: 26px; height: 26px; stroke: currentColor; fill: none; stroke-width: 2; }}
    .pick-btn {{
      display: inline-flex;
      align-items: center;
      gap: 8px;
      padding: 12px 24px;
      border-radius: 5px;
      background: var(--accent);
      color: var(--app);
      font-weight: 600;
      font-size: 15px;
      pointer-events: none;
    }}
    .format-chips {{
      display: flex;
      flex-wrap: wrap;
      justify-content: center;
      gap: 6px;
    }}
    .chip {{
      display: inline-flex;
      align-items: center;
      gap: 5px;
      padding: 4px 9px;
      border-radius: 4px;
      background: var(--surface-3);
      border: 1px solid var(--border);
      font-size: 11px;
      font-weight: 500;
      color: var(--text-2);
    }}
    .chip svg {{ width: 13px; height: 13px; color: var(--accent); fill: none; stroke: currentColor; stroke-width: 2; }}
    .note-text {{
      font-size: 12px;
      color: var(--muted);
      text-align: center;
      line-height: 1.4;
    }}
    .batch-status {{
      display: none;
      flex-direction: column;
      gap: 8px;
      padding: 12px 14px;
      border-radius: 6px;
      background: var(--accent-soft);
      border: 1px solid color-mix(in srgb, var(--accent) 45%, var(--border));
    }}
    .batch-header {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      font-size: 12px;
      font-weight: 600;
      color: var(--text);
    }}
    .overall-progress-bar {{
      width: 100%;
      height: 5px;
      border-radius: 3px;
      background: var(--surface-3);
      overflow: hidden;
    }}
    .overall-progress-fill {{
      height: 100%;
      width: 0%;
      background: var(--accent);
      border-radius: 3px;
      transition: width 0.25s ease;
    }}
    .queue-list {{
      display: flex;
      flex-direction: column;
      gap: 8px;
    }}
    .queue-card {{
      display: grid;
      grid-template-columns: 46px minmax(0, 1fr) auto;
      align-items: center;
      gap: 12px;
      padding: 10px 12px;
      border-radius: 6px;
      background: var(--surface-2);
      border: 1px solid var(--border);
      transition: border-color 0.2s ease, background 0.2s ease;
    }}
    .queue-card.done {{
      border-color: var(--success);
      background: var(--success-soft);
    }}
    .queue-card.error {{
      border-color: var(--danger);
      background: var(--danger-soft);
    }}
    .thumb-wrap {{
      width: 46px;
      height: 46px;
      border-radius: 8px;
      background: var(--surface-3);
      overflow: hidden;
      display: grid;
      place-items: center;
      flex-shrink: 0;
      position: relative;
    }}
    .thumb-wrap img {{
      width: 100%;
      height: 100%;
      object-fit: cover;
      display: block;
    }}
    .thumb-wrap svg {{
      width: 22px;
      height: 22px;
      color: var(--muted);
    }}
    .file-info {{
      min-width: 0;
      display: flex;
      flex-direction: column;
      gap: 4px;
    }}
    .file-name {{
      font-size: 13px;
      font-weight: 600;
      color: var(--text);
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
    }}
    .file-meta {{
      display: flex;
      align-items: center;
      gap: 6px;
      font-size: 11px;
      color: var(--muted);
    }}
    .file-progress-bar {{
      width: 100%;
      height: 4px;
      border-radius: 2px;
      background: var(--surface-3);
      overflow: hidden;
      margin-top: 2px;
    }}
    .file-progress-fill {{
      height: 100%;
      width: 0%;
      background: var(--accent);
      border-radius: 2px;
      transition: width 0.15s ease;
    }}
    .status-action {{
      display: flex;
      align-items: center;
      justify-content: flex-end;
      flex-shrink: 0;
    }}
    .badge-icon {{
      width: 28px;
      height: 28px;
      border-radius: 50%;
      display: grid;
      place-items: center;
    }}
    .badge-icon.ok {{
      background: var(--success-soft);
      color: var(--success);
    }}
    .badge-icon.bad {{
      background: var(--danger-soft);
      color: var(--danger);
    }}
    .badge-icon svg {{ width: 16px; height: 16px; stroke: currentColor; fill: none; stroke-width: 2.2; }}
    .spin {{
      animation: spin 1s linear infinite;
    }}
    @keyframes spin {{
      from {{ transform: rotate(0deg); }}
      to {{ transform: rotate(360deg); }}
    }}
    .retry-btn {{
      padding: 5px 10px;
      border-radius: 6px;
      background: var(--danger-soft);
      border: 1px solid var(--danger);
      color: var(--danger);
      font-size: 11px;
      font-weight: 600;
      cursor: pointer;
    }}
    .all-done-banner {{
      display: none;
      flex-direction: column;
      align-items: center;
      gap: 8px;
      padding: 16px;
      border-radius: 7px;
      background: var(--success-soft);
      border: 1px solid var(--success);
      text-align: center;
    }}
    .all-done-banner strong {{
      font-size: 15px;
      color: var(--success);
      display: flex;
      align-items: center;
      gap: 6px;
    }}
    .all-done-banner span {{
      font-size: 12px;
      color: var(--text-2);
    }}
    .upload-more-btn {{
      margin-top: 4px;
      padding: 8px 16px;
      border-radius: 5px;
      background: var(--accent);
      color: var(--app);
      font-size: 13px;
      font-weight: 600;
      border: none;
      cursor: pointer;
    }}
  </style>
</head>
<body>
  <div class="app-shell">
    <header class="top-header">
      <div class="brand">
        <div class="brand-logo">
          <svg viewBox="0 0 24 24"><path d="M4 6.75A2.75 2.75 0 0 1 6.75 4h10.5A2.75 2.75 0 0 1 20 6.75v10.5A2.75 2.75 0 0 1 17.25 20H6.75A2.75 2.75 0 0 1 4 17.25V6.75zm3 1.5v7.5l6-3.75-6-3.75z"/></svg>
        </div>
        <span class="brand-name">Relay</span>
      </div>
      <div class="status-pill">
        <span class="live-dot"></span>
        <span>{escaped['connected_status']}</span>
      </div>
    </header>

    <main class="main-panel">
      <div class="heading-group">
        <h1>{escaped['title']}</h1>
        <p class="hint">{escaped['hint']}</p>
      </div>

      <label class="pick-zone" id="drop-zone">
        <input id="files" type="file" multiple accept="video/*">
        <div class="pick-icon-wrap">
          <svg viewBox="0 0 24 24"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4M17 8l-5-5-5 5M12 3v12"/></svg>
        </div>
        <span class="pick-btn">{escaped['choose']}</span>
        <div class="format-chips">
          <span class="chip"><svg viewBox="0 0 24 24"><rect x="2" y="2" width="20" height="20" rx="2"/><path d="M7 2v20M17 2v20M2 12h20"/></svg>{escaped['video_badge']}</span>
        </div>
        <small class="note-text">{escaped['note']}</small>
      </label>

      <section class="batch-status" id="batch-status" aria-live="polite">
        <div class="batch-header">
          <span id="batch-label">{escaped['uploading_batch']}</span>
          <span id="batch-percent">0%</span>
        </div>
        <div class="overall-progress-bar">
          <div class="overall-progress-fill" id="overall-progress-fill"></div>
        </div>
      </section>

      <section class="queue-list" id="queue-list" aria-live="polite"></section>

      <div class="all-done-banner" id="all-done-banner">
        <strong>
          <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><path d="M20 6L9 17l-5-5"/></svg>
          {escaped['all_done_title']}
        </strong>
        <span>{escaped['all_done_desc']}</span>
        <button type="button" class="upload-more-btn" id="upload-more-btn">{escaped['upload_more']}</button>
      </div>
    </main>
  </div>

  <script>
    const COPY = {script_copy};
    const fileInput = document.querySelector('#files');
    const queueList = document.querySelector('#queue-list');
    const batchStatus = document.querySelector('#batch-status');
    const batchLabel = document.querySelector('#batch-label');
    const batchPercent = document.querySelector('#batch-percent');
    const overallFill = document.querySelector('#overall-progress-fill');
    const allDoneBanner = document.querySelector('#all-done-banner');
    const uploadMoreBtn = document.querySelector('#upload-more-btn');
    const dropZone = document.querySelector('#drop-zone');

    let queue = [];
    let isProcessing = false;

    function formatBytes(bytes) {{
      if (bytes < 1024) return bytes + ' B';
      if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + ' KB';
      if (bytes < 1024 * 1024 * 1024) return (bytes / (1024 * 1024)).toFixed(1) + ' MB';
      return (bytes / (1024 * 1024 * 1024)).toFixed(2) + ' GB';
    }}

    function getFileIcon(type, name) {{
      const lower = name.toLowerCase();
      if (type.startsWith('video/') || lower.endsWith('.mp4') || lower.endsWith('.mov') || lower.endsWith('.mkv') || lower.endsWith('.webm')) {{
        return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="2" y="2" width="20" height="20" rx="2.18" ry="2.18"></rect><line x1="7" y1="2" x2="7" y2="22"></line><line x1="17" y1="2" x2="17" y2="22"></line><line x1="2" y1="12" x2="22" y2="12"></line><line x1="2" y1="7" x2="7" y2="7"></line><line x1="2" y1="17" x2="7" y2="17"></line><line x1="17" y1="17" x2="22" y2="17"></line><line x1="17" y1="7" x2="22" y2="7"></line></svg>';
      }}
      if (type.startsWith('audio/') || lower.endsWith('.mp3') || lower.endsWith('.wav') || lower.endsWith('.aac') || lower.endsWith('.ogg') || lower.endsWith('.flac')) {{
        return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M9 18V5l12-2v13"></path><circle cx="6" cy="18" r="3"></circle><circle cx="18" cy="16" r="3"></circle></svg>';
      }}
      return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="3" width="18" height="18" rx="2" ry="2"></rect><circle cx="8.5" cy="8.5" r="1.5"></circle><polyline points="21 15 16 10 5 21"></polyline></svg>';
    }}

    function createQueueCard(item) {{
      const card = document.createElement('div');
      card.className = 'queue-card';
      card.id = 'card-' + item.id;

      let thumbHtml = '';
      if (item.previewUrl) {{
        thumbHtml = '<img src="' + item.previewUrl + '" alt="preview">';
      }} else {{
        thumbHtml = getFileIcon(item.file.type, item.file.name);
      }}

      card.innerHTML = `
        <div class="thumb-wrap">${{thumbHtml}}</div>
        <div class="file-info">
          <span class="file-name" title="${{item.file.name}}">${{item.file.name}}</span>
          <div class="file-meta">
            <span class="file-size">${{formatBytes(item.file.size)}}</span>
            <span>·</span>
            <span class="file-status-text" id="status-${{item.id}}">${{COPY.waiting}}</span>
          </div>
          <div class="file-progress-bar">
            <div class="file-progress-fill" id="progress-${{item.id}}"></div>
          </div>
        </div>
        <div class="status-action" id="action-${{item.id}}">
          <div class="badge-icon">
            <svg viewBox="0 0 24 24" class="spin"><circle cx="12" cy="12" r="10" stroke="currentColor" stroke-width="3" stroke-dasharray="32" stroke-linecap="round" fill="none"></circle></svg>
          </div>
        </div>
      `;
      return card;
    }}

    function updateOverallProgress() {{
      if (queue.length === 0) {{
        batchStatus.style.display = 'none';
        return;
      }}
      batchStatus.style.display = 'flex';
      const completed = queue.filter(q => q.status === 'done').length;
      const total = queue.length;
      let totalLoaded = 0;
      let totalBytes = 0;
      queue.forEach(q => {{
        totalBytes += q.file.size;
        totalLoaded += (q.loaded || 0);
      }});
      const pct = totalBytes > 0 ? Math.round((totalLoaded / totalBytes) * 100) : 0;
      batchLabel.textContent = `${{COPY.uploading_batch}} (${{completed}}/${{total}} ${{COPY.files}})`;
      batchPercent.textContent = pct + '%';
      overallFill.style.width = pct + '%';

      if (completed === total && total > 0) {{
        allDoneBanner.style.display = 'flex';
      }} else {{
        allDoneBanner.style.display = 'none';
      }}
    }}

    function uploadItem(item) {{
      return new Promise((resolve) => {{
        item.status = 'uploading';
        const statusEl = document.querySelector('#status-' + item.id);
        const progressEl = document.querySelector('#progress-' + item.id);
        const actionEl = document.querySelector('#action-' + item.id);
        const cardEl = document.querySelector('#card-' + item.id);

        if (statusEl) statusEl.textContent = '0%';
        let lastTime = Date.now();
        let lastLoaded = 0;

        const xhr = new XMLHttpRequest();
        xhr.open('POST', location.pathname + '/upload?name=' + encodeURIComponent(item.file.name));
        xhr.setRequestHeader('Content-Type', item.file.type || 'application/octet-stream');

        xhr.upload.onprogress = (e) => {{
          if (e.lengthComputable) {{
            item.loaded = e.loaded;
            const pct = Math.round((e.loaded / e.total) * 100);
            if (progressEl) progressEl.style.width = pct + '%';
            const now = Date.now();
            const elapsed = (now - lastTime) / 1000;
            let speedText = '';
            if (elapsed >= 0.5) {{
              const speed = (e.loaded - lastLoaded) / elapsed;
              speedText = ' · ' + formatBytes(speed) + '/s';
              lastTime = now;
              lastLoaded = e.loaded;
            }}
            if (statusEl) statusEl.textContent = pct + '%' + speedText;
            updateOverallProgress();
          }}
        }};

        xhr.onload = () => {{
          if (xhr.status >= 200 && xhr.status < 300) {{
            item.status = 'done';
            item.loaded = item.file.size;
            if (statusEl) statusEl.textContent = COPY.sent;
            if (progressEl) progressEl.style.width = '100%';
            if (cardEl) cardEl.classList.add('done');
            if (actionEl) {{
              actionEl.innerHTML = `
                <div class="badge-icon ok">
                  <svg viewBox="0 0 24 24"><path d="M20 6L9 17l-5-5"/></svg>
                </div>
              `;
            }}
          }} else {{
            item.status = 'failed';
            if (statusEl) statusEl.textContent = COPY.failed;
            if (cardEl) cardEl.classList.add('error');
            if (actionEl) {{
              actionEl.innerHTML = `<button type="button" class="retry-btn">${{COPY.retry}}</button>`;
              const btn = actionEl.querySelector('button');
              if (btn) btn.onclick = () => retryItem(item.id);
            }}
          }}
          updateOverallProgress();
          resolve();
        }};

        xhr.onerror = () => {{
          item.status = 'failed';
          if (statusEl) statusEl.textContent = COPY.interrupted;
          if (cardEl) cardEl.classList.add('error');
          if (actionEl) {{
            actionEl.innerHTML = `<button type="button" class="retry-btn">${{COPY.retry}}</button>`;
            const btn = actionEl.querySelector('button');
            if (btn) btn.onclick = () => retryItem(item.id);
          }}
          updateOverallProgress();
          resolve();
        }};

        xhr.send(item.file);
      }});
    }}

    async function processQueue() {{
      if (isProcessing) return;
      isProcessing = true;
      try {{
        while (true) {{
          const pending = queue.find(q => q.status === 'pending');
          if (!pending) break;
          await uploadItem(pending);
        }}
      }} finally {{
        isProcessing = false;
        updateOverallProgress();
      }}
    }}

    function retryItem(id) {{
      const item = queue.find(q => q.id === id);
      if (!item) return;
      item.status = 'pending';
      item.loaded = 0;
      const statusEl = document.querySelector('#status-' + item.id);
      const progressEl = document.querySelector('#progress-' + item.id);
      const actionEl = document.querySelector('#action-' + item.id);
      const cardEl = document.querySelector('#card-' + item.id);

      if (cardEl) {{
        cardEl.classList.remove('error', 'done');
      }}
      if (statusEl) statusEl.textContent = COPY.waiting;
      if (progressEl) progressEl.style.width = '0%';
      if (actionEl) {{
        actionEl.innerHTML = `
          <div class="badge-icon">
            <svg viewBox="0 0 24 24" class="spin"><circle cx="12" cy="12" r="10" stroke="currentColor" stroke-width="3" stroke-dasharray="32" stroke-linecap="round" fill="none"></circle></svg>
          </div>
        `;
      }}
      updateOverallProgress();
      void processQueue();
    }}

    function handleFiles(files) {{
      if (!files || files.length === 0) return;
      allDoneBanner.style.display = 'none';

      for (let i = 0; i < files.length; i++) {{
        const file = files[i];
        let previewUrl = null;
        if (file.type.startsWith('image/')) {{
          try {{ previewUrl = URL.createObjectURL(file); }} catch (_) {{}}
        }}
        const item = {{
          id: Math.random().toString(36).slice(2, 10),
          file: file,
          status: 'pending',
          loaded: 0,
          previewUrl: previewUrl,
        }};
        queue.push(item);
        const card = createQueueCard(item);
        queueList.appendChild(card);
      }}
      updateOverallProgress();
      void processQueue();
    }}

    fileInput.addEventListener('change', () => {{
      handleFiles(fileInput.files);
      fileInput.value = '';
    }});

    uploadMoreBtn.addEventListener('click', () => {{
      fileInput.click();
    }});

    // Drag & drop support
    ['dragenter', 'dragover'].forEach(name => {{
      dropZone.addEventListener(name, (e) => {{
        e.preventDefault();
        dropZone.style.borderColor = 'var(--accent)';
      }});
    }});
    ['dragleave', 'drop'].forEach(name => {{
      dropZone.addEventListener(name, (e) => {{
        e.preventDefault();
        dropZone.style.borderColor = '';
      }});
    }});
    dropZone.addEventListener('drop', (e) => {{
      if (e.dataTransfer && e.dataTransfer.files) {{
        handleFiles(e.dataTransfer.files);
      }}
    }});
  </script>
</body>
</html>"""
    return document.encode("utf-8")


class _MobileUploadHttpServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address: tuple[str, int], service: "MobileUploadService") -> None:
        self.service = service
        super().__init__(address, _MobileUploadHandler)


class _MobileUploadHandler(BaseHTTPRequestHandler):
    server: _MobileUploadHttpServer

    def log_message(self, _format: str, *_args: object) -> None:
        return

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        try:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
                "img-src 'self' data: blob:; media-src 'self' blob:; "
                "connect-src 'self'; base-uri 'none'; frame-ancestors 'none'",
            )
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            return

    def _json(self, status: int, value: object) -> None:
        self._send(
            status,
            json.dumps(value, ensure_ascii=False).encode("utf-8"),
            "application/json; charset=utf-8",
        )

    def do_GET(self) -> None:
        match = re.fullmatch(r"/s/([A-Za-z0-9_-]+)", urlparse(self.path).path)
        session = self.server.service.session_by_token(match.group(1)) if match else None
        if not session:
            self._json(404, {"error": "session not found or expired"})
            return
        self._send(200, _mobile_page(session.locale), "text/html; charset=utf-8")

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        match = re.fullmatch(r"/s/([A-Za-z0-9_-]+)/upload", parsed.path)
        session = self.server.service.session_by_token(match.group(1)) if match else None
        if not session:
            self._json(404, {"error": "session not found or expired"})
            return
        try:
            record = self.server.service.receive_upload(
                session,
                (parse_qs(parsed.query).get("name") or [""])[0],
                self.headers.get("Content-Type", "application/octet-stream"),
                self.headers.get("Content-Length", ""),
                self.rfile,
            )
            self._json(200, record.snapshot())
        except MobileUploadError as exc:
            self._json(exc.status, {"error": str(exc)})
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            return
        except Exception as exc:
            logger.exception("[Mobile Upload] Không thể nhận file: %s", exc)
            self._json(500, {"error": "Không thể lưu file"})


class MobileUploadService:
    def __init__(
        self,
        *,
        bind_host: str = "0.0.0.0",
        addresses: Callable[[], list[str]] = local_ipv4_addresses,
        upload_directory: Callable[[], Path] | None = None,
        max_bytes: int = DEFAULT_MAX_BYTES,
        session_ttl_seconds: float = DEFAULT_SESSION_TTL_SECONDS,
    ) -> None:
        self.bind_host = bind_host
        self.addresses = addresses
        self.upload_directory = upload_directory or (
            lambda: runtime_dir() / "media" / "mobile-uploads"
        )
        self.max_bytes = max_bytes
        self.session_ttl_seconds = session_ttl_seconds
        self.sessions: dict[str, MobileUploadSession] = {}
        self.server: _MobileUploadHttpServer | None = None
        self.server_thread: threading.Thread | None = None
        self.lock = threading.RLock()

    def create_session(self, locale: str = "vi") -> dict[str, object]:
        addresses = self.addresses()
        if not addresses:
            raise RuntimeError("Không tìm thấy địa chỉ IPv4 trong mạng LAN")
        with self.lock:
            self._ensure_server()
            assert self.server is not None
            session_id = str(uuid.uuid4())
            token = secrets.token_urlsafe(24)
            expires_at = int((time.time() + self.session_ttl_seconds) * 1000)
            port = self.server.server_address[1]
            session = MobileUploadSession(
                id=session_id,
                token=token,
                locale=locale if locale in {"vi", "en", "zh"} else "en",
                urls=[f"http://{address}:{port}/s/{token}" for address in addresses],
                expires_at=expires_at,
            )
            timer = threading.Timer(
                self.session_ttl_seconds,
                self.close_session,
                args=(session_id,),
            )
            timer.daemon = True
            session.timer = timer
            self.sessions[session_id] = session
            timer.start()
            return session.snapshot()

    def get_session(self, session_id: str) -> dict[str, object] | None:
        with self.lock:
            session = self.sessions.get(session_id)
        if not session:
            return None
        if session.expires_at <= int(time.time() * 1000):
            self.close_session(session_id)
            return None
        return session.snapshot()

    def close_session(self, session_id: str) -> dict[str, object] | None:
        with self.lock:
            session = self.sessions.get(session_id)
        if not session:
            return None
        with session.condition:
            session.closing = True
            if session.timer:
                session.timer.cancel()
            while session.active_uploads:
                session.condition.wait(timeout=0.25)
            snapshot = session.snapshot()
        with self.lock:
            self.sessions.pop(session_id, None)
            should_stop = not self.sessions
        if should_stop:
            self._stop_server()
        return snapshot

    def stop(self) -> None:
        with self.lock:
            session_ids = list(self.sessions)
        for session_id in session_ids:
            self.close_session(session_id)
        self._stop_server()

    def session_by_token(self, token: str) -> MobileUploadSession | None:
        now = int(time.time() * 1000)
        with self.lock:
            for session in self.sessions.values():
                if (
                    session.token == token
                    and not session.closing
                    and session.expires_at > now
                ):
                    return session
        return None

    def receive_upload(
        self,
        session: MobileUploadSession,
        raw_name: str,
        raw_mime: str,
        raw_content_length: str,
        stream: BinaryIO,
    ) -> MobileUploadRecord:
        try:
            content_length = int(raw_content_length)
        except (TypeError, ValueError) as exc:
            raise MobileUploadError(411, "Thiếu kích thước file") from exc
        if content_length <= 0:
            raise MobileUploadError(400, "File rỗng")
        if content_length > self.max_bytes:
            raise MobileUploadError(413, "File vượt quá giới hạn dung lượng")
        name = _safe_original_name(raw_name)
        extension, mime = _media_descriptor(name, raw_mime)
        directory = self.upload_directory().expanduser().resolve()
        directory.mkdir(parents=True, exist_ok=True)
        output_extension = ".jpg" if mime in {"image/heic", "image/heif"} else extension
        stored_name = _available_stored_name(directory, name, output_extension)
        part_path = directory / f".{uuid.uuid4().hex}{extension}.part"
        final_path = directory / stored_name
        converted_path = directory / f".{uuid.uuid4().hex}.jpg"
        with session.condition:
            if session.closing:
                raise MobileUploadError(410, "Phiên tải lên đã đóng")
            session.active_uploads += 1
        try:
            remaining = content_length
            written = 0
            with part_path.open("wb") as target:
                while remaining:
                    chunk = stream.read(min(1024 * 1024, remaining))
                    if not chunk:
                        raise MobileUploadError(
                            400,
                            "Kết nối bị ngắt trước khi tải xong",
                        )
                    target.write(chunk)
                    written += len(chunk)
                    remaining -= len(chunk)
                    if written > self.max_bytes:
                        raise MobileUploadError(413, "File vượt quá giới hạn dung lượng")
            with part_path.open("rb") as source:
                signature = source.read(64)
            if not _matches_signature(signature, mime, extension):
                raise MobileUploadError(
                    415,
                    "Nội dung file không đúng định dạng media",
                )
            if mime in {"image/heic", "image/heif"}:
                _convert_heic_to_jpeg(part_path, converted_path)
                os.replace(converted_path, final_path)
                mime = "image/jpeg"
            else:
                os.replace(part_path, final_path)
            approve = getattr(self, "on_media_ready", None)
            if approve is not None:
                try:
                    approve(str(final_path))
                except Exception:
                    final_path.unlink(missing_ok=True)
                    raise MobileUploadError(400, "Không thể xác minh file phương tiện.")
            record = MobileUploadRecord(
                id=str(uuid.uuid4()),
                name=name,
                mime=mime,
                bytes=written,
                path=str(final_path),
                created_at=int(time.time() * 1000),
            )
            with session.condition:
                session.files.append(record)
            return record
        finally:
            part_path.unlink(missing_ok=True)
            converted_path.unlink(missing_ok=True)
            with session.condition:
                session.active_uploads -= 1
                session.condition.notify_all()

    def _ensure_server(self) -> None:
        if self.server:
            return
        server = _MobileUploadHttpServer((self.bind_host, 0), self)
        thread = threading.Thread(
            target=server.serve_forever,
            daemon=True,
            name="dynacut-mobile-upload",
        )
        self.server = server
        self.server_thread = thread
        thread.start()

    def _stop_server(self) -> None:
        with self.lock:
            server = self.server
            thread = self.server_thread
            self.server = None
            self.server_thread = None
        if server:
            server.shutdown()
            server.server_close()
        if thread and thread is not threading.current_thread():
            thread.join(timeout=2)


def register_mobile_upload_routes(app, protected) -> MobileUploadService:
    service = MobileUploadService()
    app.state.mobile_upload_service = service

    @app.post("/api/mobile-upload/sessions", dependencies=protected, status_code=201)
    def create_mobile_upload_session(
        locale: str = Query(default="vi"),
    ) -> dict[str, object]:
        try:
            return service.create_session(locale)
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    @app.get("/api/mobile-upload/sessions/{session_id}", dependencies=protected)
    def get_mobile_upload_session(session_id: str) -> dict[str, object]:
        snapshot = service.get_session(session_id)
        if not snapshot:
            raise HTTPException(
                status_code=404,
                detail="Phiên tải lên không tồn tại hoặc đã hết hạn",
            )
        return snapshot

    @app.delete("/api/mobile-upload/sessions/{session_id}", dependencies=protected)
    def close_mobile_upload_session(session_id: str) -> dict[str, object]:
        snapshot = service.close_session(session_id)
        if not snapshot:
            raise HTTPException(
                status_code=404,
                detail="Phiên tải lên không tồn tại hoặc đã hết hạn",
            )
        return snapshot

    app.router.add_event_handler("shutdown", service.stop)
    return service
