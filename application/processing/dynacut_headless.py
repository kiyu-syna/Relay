"""DynaCut's Python API and embedded batch bridge, without an Electron process.

Run with DynaCut's Python environment. The parent supplies credentials over stdin,
keeps that pipe open, and owns the lifetime of this server.
"""
from __future__ import annotations

import base64
import ctypes
import json
import os
from pathlib import Path
import re
import secrets
import socket
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request


def read_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def unprotect_windows(blob: bytes) -> bytes:
    """Use the signed-in Windows user's DPAPI, preserving its access checks."""
    from ctypes import wintypes
    class Blob(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_ubyte))]
    source = ctypes.create_string_buffer(blob)
    incoming = Blob(len(blob), ctypes.cast(source, ctypes.POINTER(ctypes.c_ubyte)))
    outgoing = Blob()
    crypt = ctypes.WinDLL("crypt32", use_last_error=True)
    crypt.CryptUnprotectData.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
    crypt.CryptUnprotectData.restype = wintypes.BOOL
    if not crypt.CryptUnprotectData(ctypes.byref(incoming), None, None, None, None, 1, ctypes.byref(outgoing)):
        raise OSError("Windows không cho phép mở phiên đăng nhập DynaCut.")
    try:
        return ctypes.string_at(outgoing.data, outgoing.size)
    finally:
        kernel = ctypes.WinDLL("kernel32")
        kernel.LocalFree.argtypes = [ctypes.c_void_p]
        kernel.LocalFree(ctypes.cast(outgoing.data, ctypes.c_void_p))


def saved_session(user_data: Path) -> dict:
    """Interoperate with DynaCut's existing OS-protected credential cache.

    Secrets remain in the host and are never returned to the embedded page.
    Unknown storage formats and unavailable OS credentials fail closed.
    """
    cache = read_json(user_data / "license-cache.json")
    saved = cache.get("key") or {}
    if not saved.get("protected"):
        raise RuntimeError("Hãy đăng nhập DynaCut để sử dụng dịch video tự động.")
    blob = base64.b64decode(saved.get("value") or "", validate=True)
    if blob.startswith(b"v10"):
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        wrapped = base64.b64decode(read_json(user_data / "Local State").get("os_crypt", {}).get("encrypted_key", ""), validate=True)
        if not wrapped.startswith(b"DPAPI"):
            raise RuntimeError("Không đọc được phiên đăng nhập DynaCut đã lưu.")
        key = unprotect_windows(wrapped[5:])
        token = AESGCM(key).decrypt(blob[3:15], blob[15:], None).decode("utf-8")
    else:
        token = unprotect_windows(blob).decode("utf-8")
    device = read_json(user_data / "device-id.json").get("device_id", "")
    if not token.startswith("dynasub_sess_") or not device:
        raise RuntimeError("Phiên đăng nhập DynaCut không còn hợp lệ. Hãy đăng nhập lại.")
    return {"license_key": token, "device_id": device, "device_name": socket.gethostname(), "app_version": "0.9.1"}


def json_http(url: str, *, headers: dict, method="GET", body=None, timeout=60):
    data = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(url, data=data, method=method, headers={**headers, **({"Content-Type": "application/json"} if data is not None else {})})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.load(response)
    except urllib.error.HTTPError as exc:
        try:
            payload = json.load(exc)
            detail = payload.get("detail") or payload.get("error") or f"HTTP {exc.code}"
            if isinstance(detail, dict):
                detail = detail.get("message") or detail.get("code")
        except (ValueError, AttributeError):
            detail = f"HTTP {exc.code}"
        error = RuntimeError(str(detail))
        error.status = exc.code
        raise error from None


class EmbeddedRuntime:
    def __init__(self, config: dict, app):
        self.config, self.app = config, app
        self.token = config["token"]
        self.origin = config["origin"]
        self.sessions: dict[str, dict] = {}
        self.lock = threading.RLock()
        self.user_data = Path(os.environ["DYNACUT_USER_DATA"]) if os.environ.get("DYNACUT_USER_DATA") else Path(os.environ.get("APPDATA", str(Path.home()))) / "DynaCut AI"
        self.storage_file = self.user_data / "relay-panel-settings.json"
        self.credentials = None
        self.entitlement_cache = None
        self.configured_key = ""
        self.leases: dict[str, dict[str, int]] = {}
        self.media_aliases: dict[str, str] = {}
        root = Path(config.get("root") or ".")
        server_config = read_json(root / "server-config.json") or read_json(root / "resources/server-config.json")
        self.server_url = os.environ.get("DYNASUB_SERVER_URL") or server_config.get("server_url") or "https://dynacut-worker-serverless-1987.dynacut.workers.dev"
        parsed = urllib.parse.urlsplit(self.server_url)
        if parsed.scheme != "https" and not (parsed.scheme == "http" and parsed.hostname in {"127.0.0.1", "localhost"}):
            raise ValueError("DynaCut server must use HTTPS")

    def relay(self, route: str, body=None):
        link = self.config["relay"]
        return json_http(f"http://127.0.0.1:{int(link['port'])}/api/edit-batches/{route}", headers={"X-Dyna-Token": link["token"]}, method="POST" if body is not None else "GET", body=body, timeout=30)

    def local(self, path: str, body=None, method="GET", timeout=180):
        return json_http(self.origin + path, headers={"Authorization": f"Bearer {self.token}"}, method=method, body=body, timeout=timeout)

    def identity(self):
        try:
            credentials = saved_session(self.user_data)
        except Exception:
            raise RuntimeError("Không đọc được phiên đăng nhập DynaCut. Hãy đăng nhập DynaCut rồi thử lại.") from None
        self.credentials = credentials
        return credentials

    def central(self, path, body=None, method="GET"):
        credentials = self.identity()
        return json_http(self.server_url.rstrip("/") + path, headers={"Authorization": f"Bearer {credentials['license_key']}", "X-Device-ID": credentials["device_id"], "User-Agent": "DynaCut-AI/0.9.1"}, method=method, body=body, timeout=30)

    def license_body(self, **extra):
        return {**self.identity(), **extra}

    def entitlement(self, force=False):
        with self.lock:
            if not force and self.entitlement_cache and time.monotonic() - self.entitlement_cache[0] < 60:
                return self.entitlement_cache[1]
        result = self.central("/api/licensing/validate", self.license_body(), "POST")
        license = result.get("license") or {}
        if result.get("valid") is not True or license.get("status") not in {"active", "free"}:
            raise RuntimeError("Không xác nhận được tài khoản DynaCut. Hãy đăng nhập lại.")
        pro = license.get("status") == "active"
        quota = license.get("export_quota")
        value = {"canExport": pro or bool(quota and quota.get("remaining", 0) > 0), "plan": (license.get("raw_plan") or "pro") if pro else "free", "expiresAt": license.get("expires_at"), "quota": quota, "batchQuota": license.get("batch_quota")}
        with self.lock:
            self.entitlement_cache = (time.monotonic(), value)
        return value

    def configure_license(self, force=False):
        credentials = self.identity()
        with self.lock:
            if not force and self.configured_key == credentials["license_key"]:
                return
            if not self.local("/api/runtime/license-context", credentials, "POST").get("configured"):
                raise RuntimeError("Không đồng bộ được tài khoản với bộ xử lý DynaCut.")
            self.configured_key = credentials["license_key"]

    def urls(self, session):
        query = urllib.parse.urlencode({"relayPanel": "1", "headless": "1", "bridge": self.origin, "token": session["token"]})
        return self.origin + "/index.html?" + query, self.origin + "/index.html?" + query + "&runner=1"

    def open(self, batch_id):
        if not re.fullmatch(r"[a-f0-9]{32}", batch_id):
            raise ValueError("Mã lượt edit không hợp lệ.")
        self.relay(batch_id + "/handoff")
        with self.lock:
            for old_id, old in list(self.sessions.items()):
                if old["status"] in {"done", "cancelled"}:
                    self.sessions.pop(old_id, None)
            session = self.sessions.get(batch_id)
            if not session or session["status"] in {"done", "cancelled"}:
                session = {"id": batch_id, "token": secrets.token_hex(24), "status": "setup", "files": {}, "projects": set(), "settings": None, "owner": "", "last_ping": time.monotonic()}
                self.sessions[batch_id] = session
            panel, runner = self.urls(session)
        self.relay(batch_id + "/report", {"status": "setup", "panel_url": panel, "runner_url": runner})
        return {"ok": True}

    def session(self, token):
        with self.lock:
            session = next((s for s in self.sessions.values() if secrets.compare_digest(s["token"], token)), None)
        if not session:
            raise RuntimeError("Bảng cài đặt đã đóng. Hãy mở lại từ Relay.")
        return session

    def grant_file(self, session, value):
        path = str(Path(value).resolve())
        handoff = self.relay(session["id"] + "/handoff")
        output = Path(handoff["output_dir"]).resolve()
        allowed = path in session["files"] or Path(path).is_relative_to(output)
        # Project artifacts are granted by DynaCut's own media registry, never by a page-supplied arbitrary path.
        if not allowed:
            record = self.local("/api/runtime/media/resolve", {"src": value}, "POST")
        else:
            record = self.local("/api/runtime/media/grant", {"path": path}, "POST")
        url = self.origin + f"/api/video-ai/media/streams/{record['handle']}?" + urllib.parse.urlencode({"cap": record["capability"]})
        self.media_aliases[url] = record["url"]
        return url

    def reserve_batch(self, key):
        if not isinstance(key, str) or len(key) > 300:
            raise ValueError("Mã video không hợp lệ.")
        with self.lock:
            if key in self.leases:
                return {"ok": True}
        result = self.central("/api/licensing/batch-reserve", self.license_body(item_key=key), "POST")
        if not result.get("ok"):
            raise RuntimeError("BATCH_LIMIT_REACHED: Tài khoản đã hết lượt chạy hàng loạt.")
        with self.lock:
            self.leases[key] = {"video": 2, "project": 3}
            self.entitlement_cache = None
        return result

    def request(self, session, options):
        path = options.get("path", "")
        decoded = urllib.parse.unquote(path)
        if not path.startswith("/api/") or any(x in decoded for x in ("..", "\\", "\r", "\n", "#")):
            raise ValueError("Địa chỉ yêu cầu không hợp lệ.")
        method = options.get("method", "GET")
        if method not in {"GET", "POST", "PUT", "DELETE", "PATCH"}:
            raise ValueError("Phương thức không hợp lệ.")
        if path.startswith("/api/billing/") and method == "GET":
            return self.central(path)
        if not path.startswith("/api/video-ai/"):
            raise ValueError("Bảng cài đặt không được gọi chức năng này.")
        project_path = re.match(r"/api/video-ai/projects/([a-f0-9]{32})(?:/|$|\?)", path)
        if project_path and project_path[1] not in session["projects"]:
            raise ValueError("Dự án không thuộc lượt edit.")
        self.configure_license(force=method != "GET")
        def rewrite(value):
            if isinstance(value, str):
                return self.media_aliases.get(value, value)
            if isinstance(value, list):
                return [rewrite(item) for item in value]
            if isinstance(value, dict):
                return {key: rewrite(item) for key, item in value.items()}
            return value
        body = rewrite(options.get("body"))
        handoff = self.relay(session["id"] + "/handoff")
        output = Path(handoff["output_dir"]).resolve()
        # Only this edit's selected media may be imported by its embedded page.
        if path.rstrip("/") == "/api/video-ai/projects" and method == "POST":
            source = str(Path((body or {}).get("source_path") or "").resolve())
            if source not in session["files"]:
                raise ValueError("Video không thuộc lượt edit này.")
        if path.rstrip("/") == "/api/video-ai/batches" and method == "POST":
            if Path((body or {}).get("output_folder", "")).resolve() != output or any(str(Path(item.get("path", "")).resolve()) not in session["files"] for item in (body or {}).get("items", [])):
                raise ValueError("Tệp hoặc thư mục không thuộc lượt edit này.")
        reservation = None
        export = method != "GET" and re.search(r"/(render|export-audio)$", path)
        if export:
            target = Path((body or {}).get("output_path") or "").resolve()
            if not target.is_relative_to(output) or target.suffix.lower() not in {".mp4", ".mov", ".wav", ".mp3", ".aac"}:
                raise ValueError("Chỉ được lưu kết quả trong thư mục của lượt edit.")
            key = options.get("batchItem", "")
            with self.lock:
                lease = self.leases.get(key)
                if lease and lease.get("video", 0) > 0:
                    lease["video"] -= 1
                else:
                    reservation = self.central("/api/licensing/export-reserve", self.license_body(kind="video"), "POST")
                    if not reservation.get("ok"):
                        raise RuntimeError("EXPORT_LIMIT_REACHED: Đã hết lượt xuất video.")
            grant = self.local("/api/runtime/media/output-grant", {"path": str(target)}, "POST")
            body = {**body, "output_capability": grant["capability"]}
        try:
            result = self.local(path, body, method, min(600, max(5, int(options.get("timeoutMs", 180000)) / 1000)))
            project = result.get("project") if isinstance(result, dict) else None
            if project and project.get("id"):
                session["projects"].add(project["id"])
            return result
        except Exception:
            if reservation and reservation.get("reservation_id"):
                self.central("/api/licensing/export-release", self.license_body(reservation_id=reservation["reservation_id"]), "POST")
            raise

    def rpc(self, token, method, args):
        session = self.session(token)
        batch_id = session["id"]
        if method == "storage":
            return read_json(self.storage_file)
        if method == "save-storage":
            values = args[0] if args and isinstance(args[0], dict) else {}
            allowed = {key: str(value) for key, value in values.items() if key in {"dynasub-workflow-preset-v2", "dynasub-language"} and len(str(value)) < 500_000}
            self.storage_file.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.storage_file.with_suffix(".tmp")
            with self.lock:
                temporary.write_text(json.dumps(allowed, ensure_ascii=False), encoding="utf-8")
                temporary.replace(self.storage_file)
            return {"ok": True}
        if method == "ping":
            session["last_ping"] = time.monotonic()
            if session["status"] == "setup":
                panel, runner = self.urls(session)
                self.relay(batch_id + "/report", {"status": "setup", "panel_url": panel, "runner_url": runner})
            return {"ok": True}
        if method == "start":
            with self.lock:
                if session["status"] != "setup":
                    raise RuntimeError("Lượt edit đã bắt đầu.")
                self.entitlement(True)
                self.relay(batch_id + "/start", {})
                session["settings"] = args[0]
                session["status"] = "starting"
                session["last_ping"] = time.monotonic()
            return {"outcome": "started"}
        if method == "take":
            with self.lock:
                session["last_ping"] = time.monotonic()
                if session["status"] != "starting":
                    return None
                handoff = self.relay(batch_id + "/handoff")
                if handoff["status"] == "downloading":
                    return None
                files = []
                for video in handoff.get("videos", []):
                    path = Path(video.get("input_path") or "")
                    if video.get("state") == "waiting" and path.is_file():
                        source = str(path.resolve())
                        session["files"][source] = video["video_id"]
                        self.local("/api/runtime/media/grant", {"path": source}, "POST")
                        files.append({"path": source, "name": path.name, "size": path.stat().st_size})
                if not files:
                    session["status"] = "done"
                    self.relay(batch_id + "/report", {"status": "done", "runner_url": ""})
                    return None
                session["status"] = "running"
                return {**session["settings"], "files": files, "outputFolder": handoff["output_dir"]}
        if method == "report":
            update = args[0]
            status = update.get("status")
            if status not in {"running", "paused", "done", "cancelled"}:
                raise ValueError("Trạng thái không hợp lệ.")
            videos = []
            output = Path(self.relay(batch_id + "/handoff")["output_dir"]).resolve()
            for item in update.get("videos", []):
                video_id = session["files"].get(str(Path(item.get("path", "")).resolve()))
                if not video_id:
                    continue
                target = item.get("outputPath") or ""
                if target and not Path(target).resolve().is_relative_to(output):
                    raise ValueError("Tệp kết quả không thuộc lượt edit.")
                videos.append({"video_id": video_id, "state": item.get("state"), "progress": item.get("progress"), "message": item.get("message", ""), "output_path": target})
            body = {"status": status, "videos": videos, "message": str(update.get("message") or "")[:300]}
            if status in {"done", "cancelled"}:
                body["runner_url"] = ""
            try:
                self.relay(batch_id + "/report", body)
            except RuntimeError as error:
                if getattr(error, "status", None) == 404:
                    return {"cancel": True}
                raise
            session["status"] = status
            session["last_ping"] = time.monotonic()
            return {"delivered": True, "cancel": False}
        if method != "call" or not args:
            raise ValueError("Yêu cầu không hợp lệ.")
        name, *values = args
        if name == "request":
            return self.request(session, values[0])
        if name == "exportEntitlement":
            return self.entitlement(bool(values and values[0]))
        if name == "batchReserveVideo":
            return self.reserve_batch(values[0])
        if name in {"localFileUrl", "ensureMediaAccess"}:
            if name == "ensureMediaAccess":
                for value in values[0]:
                    self.grant_file(session, value)
                return values[0]
            return self.grant_file(session, values[0]) if values[0] else ""
        if name in {"localMediaUrl", "localDubbingUrl"}:
            if values[0] not in session["projects"]:
                raise ValueError("Dự án không thuộc lượt edit.")
            project = self.local(f"/api/video-ai/projects/{values[0]}")["project"]
            path = project.get("source_path") if name == "localMediaUrl" else (project.get("dubbing_options") or {}).get("audio_path")
            return self.grant_file(session, path) if path else ""
        if name == "localTtsPreviewUrl":
            if not re.fullmatch(r"[a-f0-9]{32}", values[0]):
                raise ValueError("Mã nghe thử không hợp lệ.")
            record = self.local(f"/api/video-ai/tts/previews/{values[0]}/access")
            return self.origin + f"/api/video-ai/media/streams/{record['handle']}?" + urllib.parse.urlencode({"cap": record["capability"]})
        if name == "keepAwake":
            if os.name == "nt":
                # Keep a running batch alive using the same OS request as a desktop video application.
                ctypes.windll.kernel32.SetThreadExecutionState(0x80000001 if values and values[0] else 0x80000000)
            return None
        if name == "selectBackgroundMusic":
            if os.name != "nt":
                raise RuntimeError("Chọn nhạc nền chưa được hỗ trợ trên hệ điều hành này.")
            import subprocess
            script = "Add-Type -AssemblyName System.Windows.Forms; $picker = New-Object System.Windows.Forms.OpenFileDialog; $picker.Filter = 'Audio|*.mp3;*.wav;*.m4a;*.aac;*.flac;*.ogg'; $picker.Multiselect = $true; if ($picker.ShowDialog() -eq 'OK') { ConvertTo-Json -InputObject @($picker.FileNames) -Compress } else { '[]' }"
            result = subprocess.run(["powershell.exe", "-NoProfile", "-STA", "-WindowStyle", "Hidden", "-Command", script], capture_output=True, text=True, encoding="utf-8", creationflags=subprocess.CREATE_NO_WINDOW, timeout=300, check=True)
            files = json.loads(result.stdout.strip() or "[]")
            for file in files:
                session["files"][str(Path(file).resolve())] = ""  # Explicitly selected by the person, not supplied by the iframe.
                self.grant_file(session, file)
            return files
        if name == "exportEditableProject":
            raise RuntimeError("Xuất dự án chỉnh sửa chưa được hỗ trợ trong Relay. Hãy chọn xuất video.")
        raise ValueError("Chức năng này chưa được hỗ trợ trong bảng nhúng.")

    def cancel_lost_runners(self):
        """Do not keep working after a worker page was closed or crashed."""
        with self.lock:
            stale = [session for session in self.sessions.values() if session["status"] in {"starting", "running", "paused"} and time.monotonic() - session["last_ping"] > 90]
            for session in stale:
                session["status"] = "cancelled"
        for session in stale:
            for project in session["projects"]:
                try:
                    self.local(f"/api/video-ai/projects/{project}/cancel", {}, "POST")
                except Exception:
                    pass
            try:
                self.relay(session["id"] + "/report", {"status": "cancelled", "runner_url": "", "message": "Mất kết nối với lượt xử lý. Hãy mở lại cài đặt để tiếp tục."})
            except Exception:
                pass


def build_app(config):
    from fastapi import Header, HTTPException, Request
    from fastapi.responses import FileResponse
    from fastapi.staticfiles import StaticFiles
    from dynasub.api import create_app
    app = create_app(config["token"], cors_origins=[])
    runtime = EmbeddedRuntime(config, app)
    app.state.relay_runtime = runtime

    @app.post("/relay/open")
    def open_batch(payload: dict, authorization: str = Header(default="")):
        if not secrets.compare_digest(authorization, "Bearer " + config["token"]):
            raise HTTPException(401)
        return runtime.open(str(payload.get("id", "")))

    # FastAPI resolves Request from this module's global namespace with future annotations.
    globals()["Request"] = Request
    @app.post("/rpc")
    async def rpc(request: Request):
        if request.headers.get("origin") != config["origin"] or request.headers.get("host") != urllib.parse.urlsplit(config["origin"]).netloc:
            raise HTTPException(403)
        data = await request.body()
        if len(data) > 2_000_000:
            raise HTTPException(413)
        try:
            payload = json.loads(data)
            import asyncio
            result = await asyncio.to_thread(runtime.rpc, str(payload.get("token") or ""), str(payload.get("method") or ""), payload.get("args") or [])
            return {"ok": True, "value": result}
        except Exception as error:
            return {"ok": False, "error": str(error)}

    dist = Path(config["desktop"]) / "dist"
    @app.get("/index.html")
    @app.get("/")
    def index(token: str = ""):
        try:
            runtime.session(token)
        except RuntimeError:
            raise HTTPException(401) from None
        return FileResponse(dist / "index.html", headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})

    app.mount("/assets", StaticFiles(directory=dist / "assets"), name="panel-assets")
    @app.get("/remotion-cache.js")
    def remotion_cache():
        return FileResponse(dist / "remotion-cache.js")
    return app


def main():
    import uvicorn
    config = json.loads(sys.stdin.readline())
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    config["origin"] = f"http://127.0.0.1:{port}"
    app = build_app(config)
    class Server(uvicorn.Server):
        async def startup(self, sockets=None):
            await super().startup(sockets=sockets)
            if self.started:
                print("DYNACUT_RELAY_READY " + json.dumps({"port": port}), flush=True)
    server = Server(uvicorn.Config(app, host="127.0.0.1", port=port, access_log=False, log_level="warning"))
    def owner_closed():
        for _ in sys.stdin:
            pass
        server.should_exit = True
    threading.Thread(target=owner_closed, daemon=True).start()
    def watch_runners():
        while not server.should_exit:
            time.sleep(5)
            app.state.relay_runtime.cancel_lost_runners()
    threading.Thread(target=watch_runners, daemon=True).start()
    server.run(sockets=[sock])


if __name__ == "__main__":
    main()
