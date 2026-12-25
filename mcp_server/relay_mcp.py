"""MCP server that lets an AI agent drive Relay's publishing queue.

Speaks MCP over stdio and calls Relay's backend, found through the link file it writes on start (the
same one DynaCut uses). When Relay is not running, the backend is started without a window on the first
call and stopped again when the agent session ends, unless it still has videos to publish. Only the
standard library is needed:

    claude mcp add relay -- python C:\\path\\to\\Relay\\mcp_server\\relay_mcp.py   (source)
    "%LOCALAPPDATA%\\Relay\\backend\\DynaBackend.exe" agent-setup                  (installed app)

Nothing is published unless the call says so: a new video is a draft by default, and every call that
makes a post go out needs ``confirm_publish: true``.
"""
from __future__ import annotations

import base64
import json
import os
import secrets
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
START_TIMEOUT_SECONDS = 90
_started: subprocess.Popen | None = None  # the backend this process started, if any
PROTOCOL_VERSION = "2025-06-18"
PLATFORMS = ["tiktok", "youtube", "facebook", "x", "instagram", "threads"]


class ToolError(Exception):
    pass


def _link_path() -> Path:
    base = os.environ.get("DYNA_LINK_DIR") or os.environ.get("LOCALAPPDATA") or str(Path.home() / ".local" / "share")
    return Path(base) / "Dyna" / "relay-link.json"


class NotRunning(ToolError):
    pass


def _request(method: str, path: str, payload: dict | None = None) -> dict:
    """One call to the backend named in the link file, which is read every time."""
    try:
        link = json.loads(_link_path().read_text(encoding="utf-8"))
        url = f"http://{link['host']}:{int(link['port'])}{path}"
        token = str(link["token"])
    except (OSError, ValueError, KeyError) as exc:
        raise NotRunning("Relay chưa chạy.") from exc
    request = urllib.request.Request(
        url,
        data=None if payload is None else json.dumps(payload).encode("utf-8"),
        method=method,
        headers={"X-Dyna-Token": token, "Content-Type": "application/json"},
    )
    # A proxy configured for the internet must not catch a call to this computer.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(request, timeout=300) as response:
            return json.loads(response.read() or b"{}")
    except urllib.error.HTTPError as exc:
        try:
            detail = json.loads(exc.read()).get("detail")
        except (ValueError, AttributeError):
            detail = None
        if exc.code == 401:  # the port now belongs to a backend with another token
            raise NotRunning("Relay đã khởi động lại.") from exc
        raise ToolError(f"Relay trả lỗi {exc.code}: {detail or exc.reason}") from exc
    except urllib.error.URLError as exc:
        if isinstance(exc.reason, ConnectionRefusedError):
            raise NotRunning("Relay chưa chạy.") from exc
        raise ToolError(f"Không kết nối được Relay: {exc.reason}") from exc
    except OSError as exc:
        # The request may have arrived, so it is not sent again: that could publish a video twice.
        raise ToolError(f"Relay không trả lời ({exc}). Xem list_queue trước khi gọi lại.") from exc


def _frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def _recorded_data_dir(path: Path) -> str:
    try:
        folder = str(json.loads(path.read_text(encoding="utf-8")).get("data_dir") or "")
    except (OSError, ValueError, AttributeError):
        return ""
    return folder if folder and Path(folder).is_dir() else ""


def _start_data_dir() -> str:
    """The data folder a backend started from here should use: the same one the app uses."""
    if os.environ.get("DYNA_DATA_DIR"):
        return os.environ["DYNA_DATA_DIR"]
    if not _frozen():
        return str(ROOT)
    recorded = _recorded_data_dir(_link_path().with_name("relay-data.json"))
    if recorded:
        return recorded
    appdata = Path(os.environ.get("APPDATA") or Path.home())
    legacy = appdata / "Dyna"  # the same choice the app makes for data left by earlier versions
    if any((legacy / "profile_automation" / "profiles").glob("*.json")):
        return str(legacy)
    return str(appdata / "com.dynatool.desktop")


def _data_dir() -> str:
    """Where the backend in use keeps its files (pictures, browser mode)."""
    return os.environ.get("DYNA_DATA_DIR") or _recorded_data_dir(_link_path()) or _start_data_dir()


def _backend_command(port: str) -> tuple[list[str], Path, dict[str, str]]:
    """Program, working folder and extra environment that start the backend."""
    if _frozen():
        program = Path(sys.executable)
        driver = program.resolve().parent.parent / "patchright-driver"
        Path(_start_data_dir()).mkdir(parents=True, exist_ok=True)
        return [str(program), "--port", port], Path(_start_data_dir()), {"DYNA_PATCHRIGHT_DRIVER_DIR": str(driver)}
    python = ROOT / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    program = python if python.exists() else Path(sys.executable)
    return [str(program), "-u", "-m", "desktop_backend.api", "--port", port], ROOT, {}


def start_backend() -> None:
    """Run Relay's backend from this source tree, without the app window."""
    global _started
    token = secrets.token_hex(32)
    data_dir = _start_data_dir()
    log_path = Path(data_dir) / "runtime" / "mcp_backend.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    # The same port as the app, so two backends (two schedulers, double posts) can never run at once.
    port = os.environ.get("DYNA_EXTENSION_PORT") or "8765"
    command, folder, extra = _backend_command(port)
    flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
    with open(log_path, "ab") as log:
        _started = subprocess.Popen(
            command,
            cwd=folder,
            env={**os.environ, **extra, "DYNA_DATA_DIR": data_dir, "DYNA_DESKTOP_TOKEN": token, "PYTHONIOENCODING": "utf-8"},
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=log,
            creationflags=flags,
            start_new_session=os.name != "nt",
        )
    deadline = time.monotonic() + START_TIMEOUT_SECONDS
    while time.monotonic() < deadline and _started.poll() is None:
        try:
            if json.loads(_link_path().read_text(encoding="utf-8")).get("token") == token:
                return
        except (OSError, ValueError):
            pass
        time.sleep(0.2)
    stop_backend()
    raise ToolError(f"Không bật được Relay (cổng {port} có thể đang bận). Xem {log_path}.")


def stop_backend() -> None:
    global _started
    process, _started = _started, None
    if process is None or process.poll() is not None:
        return
    if os.name == "nt":  # the venv's python.exe is a launcher; the backend is its child
        subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True, check=False)
    else:
        process.terminate()


def api(method: str, path: str, payload: dict | None = None) -> dict:
    """Call Relay, starting it first when it is not running."""
    try:
        return _request(method, path, payload)
    except NotRunning:
        start_backend()
        return _request(method, path, payload)


def has_work(jobs: list[dict], now: datetime | None = None) -> bool:
    """True while a video is being published or is due within a few minutes."""
    soon = (now or datetime.now().astimezone()) + timedelta(minutes=5)
    for job in jobs:
        status = str(job.get("status") or "")
        if status in {"uploading", "downloading", "processing"}:
            return True
        if status in {"unscheduled", "completed", "failed", "cancelled", "ignored"} or status.startswith("failed"):
            continue
        try:
            due = datetime.fromisoformat(str(job.get("scheduled_at"))).astimezone()
        except ValueError:
            return True
        if due <= soon:
            return True
    return False


def _busy() -> bool:
    try:
        return has_work(_request("GET", "/api/publisher/jobs?limit=500").get("jobs") or [])
    except ToolError:
        return False


def _short_job(job: dict) -> dict:
    """The fields an agent needs; the stored job also carries long download links."""
    platforms = {
        name: {key: state[key] for key in ("status", "last_error", "post_url") if state.get(key)}
        for name, state in (job.get("platforms") or {}).items()
        if state.get("status") != "disabled"
    }
    result = {
        key: job.get(key)
        for key in ("profile_id", "video_id", "status", "caption", "scheduled_at", "last_error", "batch_name", "updated_at")
        if job.get(key)
    }
    return {**result, "platforms": platforms}


def _require_confirm(args: dict) -> None:
    if args.get("confirm_publish") is not True:
        raise ToolError("Thao tác này đăng video công khai. Hỏi người dùng, rồi gọi lại với confirm_publish=true.")


def _ids(args: dict) -> dict:
    return {"profile_id": str(args["profile_id"]), "video_id": str(args["video_id"])}


def list_profiles(args: dict) -> dict:
    return api("GET", "/api/publisher/profiles")


def list_queue(args: dict) -> dict:
    result = api("GET", f"/api/publisher/jobs?limit={int(args.get('limit') or 30)}")
    return {"total": result.get("total"), "jobs": [_short_job(job) for job in result.get("jobs") or []]}


def add_video(args: dict) -> dict:
    mode = str(args.get("mode") or "draft")
    scheduled_at = str(args.get("scheduled_at") or "")
    if mode not in {"draft", "schedule", "now"}:
        raise ToolError("mode phải là draft, schedule hoặc now.")
    if mode == "schedule" and not scheduled_at:
        raise ToolError("mode=schedule cần scheduled_at (ISO 8601).")
    if mode != "draft":
        _require_confirm(args)
    result = api(
        "POST",
        "/api/publisher/jobs",
        {
            "batch_name": str(args.get("batch_name") or ""),
            "hold_unscheduled": mode == "draft",
            "items": [
                {
                    "file_path": str(args["file_path"]),
                    "caption": str(args["caption"]),
                    "scheduled_at": scheduled_at if mode == "schedule" else "",
                }
            ],
            "targets": args["targets"],
        },
    )
    result["jobs"] = [_short_job(item.get("job") or {}) for item in result.get("jobs") or []]
    return result


def set_caption(args: dict) -> dict:
    result = api("POST", "/api/jobs/caption", {**_ids(args), "caption": str(args["caption"])})
    return {"job": _short_job(result.get("job") or {})}


def write_caption(args: dict) -> dict:
    return api(
        "POST",
        "/api/assistant/captions/generate",
        {
            "original_description": str(args.get("original_description") or ""),
            "instruction": str(args.get("instruction") or ""),
            "video_label": str(args.get("video_label") or ""),
        },
    )


def schedule(args: dict) -> dict:
    _require_confirm(args)
    now = bool(args.get("publish_now"))
    result = api(
        "POST",
        "/api/publisher/jobs/schedule",
        {**_ids(args), "scheduled_at": "" if now else str(args.get("scheduled_at") or ""), "publish_now": now},
    )
    return {"job": _short_job(result.get("job") or {})}


def retry(args: dict) -> dict:
    _require_confirm(args)
    return {"job": _short_job(api("POST", "/api/publisher/jobs/retry", _ids(args)).get("job") or {})}


def cancel(args: dict) -> dict:
    return {"job": _short_job(api("POST", "/api/publisher/jobs/cancel", _ids(args)).get("job") or {})}


def publish_status(args: dict) -> dict:
    """Queue rows in progress plus the latest picture of each upload page."""
    pictures = []
    now = time.time()
    for path in sorted(Path(_data_dir(), "runtime", "state", "live").glob("*.jpg")):
        age = int(now - path.stat().st_mtime)
        if age <= int(args.get("max_age_seconds") or 600):
            pictures.append({"file": str(path), "seconds_old": age})
    jobs = api("GET", "/api/publisher/jobs?limit=30").get("jobs") or []
    active = [_short_job(job) for job in jobs if job.get("status") in {"uploading", "downloading", "processing"}]
    return {"active_jobs": active, "pictures": pictures}


def set_browser_mode(args: dict) -> dict:
    mode = args.get("mode")
    if mode not in {"shown", "headless", "profile"}:
        raise ToolError("mode phải là shown, headless hoặc profile.")
    path = Path(_data_dir(), "runtime", "state", "browser_mode.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    if mode == "profile":
        path.unlink(missing_ok=True)
    else:
        path.write_text(json.dumps({"headless": mode == "headless"}), encoding="utf-8")
    return {"mode": mode, "note": "Áp dụng từ lần mở trình duyệt tiếp theo."}


# Relay hands videos that need translating to an "outside processor" and publishes what comes back. Nothing
# else on this computer does that job yet, so the agent does it, with DynaCut's tools.
PROCESSOR_ID = "relay-mcp-agent"
HEARTBEAT_SECONDS = 20  # Relay takes a video back after 120 s of silence
_claim: dict | None = None  # the translation this session is working on


def _heartbeat(claim: dict) -> None:
    body = {"processor_id": PROCESSOR_ID, "name": "Agent", "presets": [], "active": [claim["request_id"]]}
    while not claim["stop"].is_set():
        try:
            reply = _request("POST", "/api/processing/heartbeat", body)
            if claim["request_id"] in (reply.get("cancel") or []):
                claim["cancelled"] = True
                return
        except ToolError:
            pass
        claim["stop"].wait(HEARTBEAT_SECONDS)


def _release() -> None:
    global _claim
    if _claim is not None:
        _claim["stop"].set()
        _claim = None


def _held() -> dict:
    if _claim is None:
        raise ToolError("Chưa nhận video nào để dịch. Gọi take_translation trước.")
    if _claim.get("cancelled"):
        _release()
        raise ToolError("Video này đã bị huỷ trong Relay. Dừng việc dịch nó.")
    return _claim


def _ref(claim: dict) -> dict:
    return {key: claim[key] for key in ("profile_id", "video_id", "request_id")}


def _translation_row(job: dict) -> dict:
    processing = job.get("processing") or {}
    row = {key: job.get(key) for key in ("profile_id", "video_id", "status", "caption", "last_error") if job.get(key)}
    for key in ("state", "step", "progress", "message", "preset_name", "input_path", "output_path"):
        if processing.get(key) not in (None, ""):
            row[key] = processing[key]
    return row


def translation_queue(args: dict) -> dict:
    jobs = api("GET", "/api/jobs?limit=500").get("jobs") or []
    rows = [
        _translation_row(job) for job in jobs
        if job.get("status") in {"processing", "failed_processing"}
    ]
    holding = _ref(_claim) if _claim else None
    return {"videos": rows, "held_by_this_session": holding}


def take_translation(args: dict) -> dict:
    global _claim
    if _claim is None or _claim.get("cancelled"):
        _release()
        # Says "a processor is here" first, so Relay does not give up on the video while it is being claimed.
        api("POST", "/api/processing/heartbeat", {"processor_id": PROCESSOR_ID, "name": "Agent", "presets": [], "active": []})
        reply = api("POST", "/api/processing/claim", {"processor_id": PROCESSOR_ID})
        if not reply.get("job"):
            busy = reply.get("reason") == "uploading"
            return {"video": None, "reason": "Relay đang đăng video khác, thử lại sau." if busy else "Không có video nào chờ dịch."}
        _claim = {**reply["job"], "stop": threading.Event()}
        threading.Thread(target=_heartbeat, args=(_claim,), daemon=True).start()
    return {"video": {
        **_ref(_claim),
        "input_path": _claim.get("input_path"),
        "preset_name": _claim.get("preset_name"),
    }}


def translation_progress(args: dict) -> dict:
    claim = _held()
    api("POST", "/api/processing/progress", {
        **_ref(claim),
        "step": str(args.get("step") or "")[:40],
        "progress": min(100, max(0, float(args.get("progress") or 0))),
        "message": str(args.get("message") or "")[:300],
    })
    return {"ok": True}


def finish_translation(args: dict) -> dict:
    claim = _held()
    error = str(args.get("error") or "").strip()
    if error:
        api("POST", "/api/processing/fail", {**_ref(claim), "message": error[:600]})
        _release()
        return {"ok": True, "state": "failed"}
    _require_confirm(args)  # Relay publishes the result as soon as it has it
    source = Path(str(args.get("output_path") or ""))
    if not source.is_file():
        raise ToolError(f"Không thấy tệp kết quả: {source}")
    folder = Path(str(claim.get("output_dir") or ""))
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"{claim['video_id']}_dich{source.suffix.lower()}"
    if source.resolve() != target.resolve():
        shutil.copy2(source, target)  # Relay only accepts a result from its own processing folder
    api("POST", "/api/processing/complete", {**_ref(claim), "output_path": str(target)})
    _release()
    return {"ok": True, "state": "done", "file": str(target)}


def retry_translation(args: dict) -> dict:
    _require_confirm(args)
    return {"video": _translation_row(api("POST", "/api/jobs/retry", _ids(args)).get("job") or {})}


def cancel_translation(args: dict) -> dict:
    job = api("POST", "/api/jobs/cancel", _ids(args)).get("job") or {}
    if _claim and (_claim["profile_id"], _claim["video_id"]) == (str(args["profile_id"]), str(args["video_id"])):
        _release()
    return {"video": _translation_row(job)}


def set_auto_translate(args: dict) -> dict:
    """Relay's window has no switch for this, so it is set here. Both ways change what gets published."""
    _require_confirm(args)
    path = f"/api/profiles/{int(args['profile_id'])}"
    profile = api("GET", path).get("profile") or {}
    profile["processing"] = {"enabled": bool(args["enabled"]), "preset_id": "", "preset_name": ""}
    saved = api("PUT", path, {"profile": profile}).get("profile") or {}
    return {
        "profile_id": str(args["profile_id"]),
        "auto_translate": bool((saved.get("processing") or {}).get("enabled")),
        "note": "Theo dõi đang chạy thì dừng rồi chạy lại mới áp dụng.",
    }


def stop_relay(args: dict) -> dict:
    if _started is None:
        return {"stopped": False, "reason": "Phiên này không tự bật Relay, nên không tắt."}
    if _busy():
        return {"stopped": False, "reason": "Relay đang đăng hoặc sắp đến giờ đăng."}
    stop_backend()
    return {"stopped": True}


def _schema(properties: dict, required: list[str]) -> dict:
    return {"type": "object", "properties": properties, "required": required, "additionalProperties": False}


_TEXT = {"type": "string"}
_CONFIRM = {"type": "boolean", "description": "true only after the user agreed to publish publicly."}
_JOB = {"profile_id": _TEXT, "video_id": _TEXT}

TOOLS = {
    "list_profiles": (list_profiles, "Relay profiles (accounts), their enabled platforms and sign-in state.", _schema({}, [])),
    "list_queue": (
        list_queue,
        "Videos in the publish queue with per-platform status, errors and post links.",
        _schema({"limit": {"type": "integer", "minimum": 1, "maximum": 100}}, []),
    ),
    "add_video": (
        add_video,
        "Add a local video to the queue. mode 'draft' (default) publishes nothing; 'schedule' and 'now' publish publicly.",
        _schema(
            {
                "file_path": {"type": "string", "description": "Absolute path of the video file."},
                "caption": {"type": "string", "description": "Caption with hashtags; you may write it yourself."},
                "targets": {
                    "type": "array",
                    "items": _schema(
                        {"profile_id": _TEXT, "platforms": {"type": "array", "items": {"enum": PLATFORMS}}},
                        ["profile_id", "platforms"],
                    ),
                },
                "mode": {"enum": ["draft", "schedule", "now"]},
                "scheduled_at": {"type": "string", "description": "ISO 8601, e.g. 2027-01-05T17:00:00+07:00"},
                "batch_name": _TEXT,
                "confirm_publish": _CONFIRM,
            },
            ["file_path", "caption", "targets"],
        ),
    ),
    "set_caption": (
        set_caption,
        "Change the caption of a queued video that is not publishing yet.",
        _schema({**_JOB, "caption": _TEXT}, ["profile_id", "video_id", "caption"]),
    ),
    "write_caption": (
        write_caption,
        "Write a caption with the AI service configured in Relay's Settings.",
        _schema({"original_description": _TEXT, "instruction": _TEXT, "video_label": _TEXT}, []),
    ),
    "schedule": (
        schedule,
        "Give a queued draft or failed video a publish time, or publish it now.",
        _schema(
            {**_JOB, "scheduled_at": _TEXT, "publish_now": {"type": "boolean"}, "confirm_publish": _CONFIRM},
            ["profile_id", "video_id", "confirm_publish"],
        ),
    ),
    "retry": (
        retry,
        "Publish a failed video again; platforms that already succeeded are skipped.",
        _schema({**_JOB, "confirm_publish": _CONFIRM}, ["profile_id", "video_id", "confirm_publish"]),
    ),
    "cancel": (cancel, "Stop or cancel a queued video.", _schema(_JOB, ["profile_id", "video_id"])),
    "publish_status": (
        publish_status,
        "Progress of running uploads with a screenshot of each upload page (file paths and images).",
        _schema({"max_age_seconds": {"type": "integer", "minimum": 1}}, []),
    ),
    "set_browser_mode": (
        set_browser_mode,
        "Run upload browsers shown, headless, or as each profile is set ('profile'). Stays until changed.",
        _schema({"mode": {"enum": ["shown", "headless", "profile"]}}, ["mode"]),
    ),
    "translation_queue": (
        translation_queue,
        "Videos waiting for, or in, translation (profiles with video processing on), with state and progress.",
        _schema({}, []),
    ),
    "take_translation": (
        take_translation,
        "Take the oldest video waiting for translation. Translate its input_path (DynaCut tools), then finish_translation.",
        _schema({}, []),
    ),
    "translation_progress": (
        translation_progress,
        "Report progress on the taken video; it shows in Relay's window.",
        _schema({"progress": {"type": "number"}, "step": _TEXT, "message": _TEXT}, ["progress"]),
    ),
    "finish_translation": (
        finish_translation,
        "Hand the translated file to Relay, which then publishes it (needs confirm_publish), or give error to mark it failed.",
        _schema({"output_path": _TEXT, "error": _TEXT, "confirm_publish": _CONFIRM}, []),
    ),
    "retry_translation": (
        retry_translation,
        "Queue a video that failed translation again.",
        _schema({**_JOB, "confirm_publish": _CONFIRM}, ["profile_id", "video_id", "confirm_publish"]),
    ),
    "cancel_translation": (cancel_translation, "Cancel a video that is waiting for or in translation.", _schema(_JOB, ["profile_id", "video_id"])),
    "set_auto_translate": (
        set_auto_translate,
        "Make videos from this profile's tracked sources wait to be translated (take_translation) before publishing.",
        _schema({"profile_id": _TEXT, "enabled": {"type": "boolean"}, "confirm_publish": _CONFIRM}, ["profile_id", "enabled", "confirm_publish"]),
    ),
    "stop_relay": (
        stop_relay,
        "Close the background Relay this session started. Scheduled videos only go out while Relay runs.",
        _schema({}, []),
    ),
}


def _images(pictures: list[dict]) -> list[dict]:
    content = []
    for picture in pictures[:3]:
        try:
            data = base64.b64encode(Path(picture["file"]).read_bytes()).decode("ascii")
        except OSError:
            continue
        content.append({"type": "image", "data": data, "mimeType": "image/jpeg"})
    return content


def handle(message: dict) -> dict | None:
    """One JSON-RPC message in, the reply out; None for notifications."""
    method, request_id = message.get("method"), message.get("id")
    if request_id is None:
        return None
    params = message.get("params") or {}

    def reply(result: dict) -> dict:
        return {"jsonrpc": "2.0", "id": request_id, "result": result}

    if method == "initialize":
        return reply(
            {
                "protocolVersion": params.get("protocolVersion") or PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "relay", "version": "1.0.0"},
            }
        )
    if method == "ping":
        return reply({})
    if method == "tools/list":
        return reply(
            {
                "tools": [
                    {"name": name, "description": description, "inputSchema": schema}
                    for name, (_function, description, schema) in TOOLS.items()
                ]
            }
        )
    if method == "tools/call":
        tool = TOOLS.get(params.get("name"))
        if tool is None:
            return {"jsonrpc": "2.0", "id": request_id, "error": {"code": -32602, "message": "Unknown tool"}}
        try:
            result = tool[0](params.get("arguments") or {})
            text, failed = json.dumps(result, ensure_ascii=False), False
            images = _images(result.get("pictures") or [])
        except ToolError as exc:
            text, failed = str(exc), True
        except (KeyError, TypeError, ValueError) as exc:
            text, failed = f"Tham số không hợp lệ: {exc}", True
        return reply({"content": [{"type": "text", "text": text}, *([] if failed else images)], "isError": failed})
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": -32601, "message": "Method not found"}}


def install_for_claude() -> int:
    """Register the MCP server for every Claude Code project and copy the ``relay`` skill."""
    for stream in (sys.stdout, sys.stderr):  # a Windows console cannot print Vietnamese by default
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    if _frozen():
        server = [sys.executable, "mcp"]
        skill = Path(getattr(sys, "_MEIPASS", ".")) / "mcp_server" / "SKILL.md"
    else:
        server = [sys.executable, str(Path(__file__).resolve())]
        skill = Path(__file__).with_name("SKILL.md")
    target = Path.home() / ".claude" / "skills" / "relay" / "SKILL.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(skill.read_bytes())
    print(f"Đã chép skill vào {target}")
    command = ["claude", "mcp", "add", "--scope", "user", "relay", "--", *server]
    claude = shutil.which("claude")
    if claude:
        subprocess.run([claude, "mcp", "remove", "--scope", "user", "relay"], capture_output=True, check=False)
        if subprocess.run([claude, *command[1:]], check=False).returncode == 0:
            return 0
    print("Chưa đăng ký được tự động. Chạy lệnh sau:\n" + subprocess.list2cmdline(command))
    return 1


def main() -> None:
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    try:
        for line in sys.stdin:
            if not line.strip():
                continue
            try:
                response = handle(json.loads(line))
            except ValueError:
                response = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
            if response is not None:
                print(json.dumps(response, ensure_ascii=False), flush=True)
    finally:
        if _started is not None and not _busy():
            stop_backend()


if __name__ == "__main__":
    if sys.argv[1:] == ["agent-setup"]:
        raise SystemExit(install_for_claude())
    main()
