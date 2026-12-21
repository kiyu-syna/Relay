"""Own DynaCut's headless backend; never dispatch its Electron URL handler."""
from __future__ import annotations

import atexit
import json
import os
from pathlib import Path
import secrets
import subprocess
import threading
import urllib.request

from core.runtime_paths import data_root, logs_dir


def locate_runtime() -> dict[str, Path]:
    candidates = []
    if os.environ.get("DYNACUT_HOME"):
        candidates.append(Path(os.environ["DYNACUT_HOME"]))
    candidates.append(data_root().parent / "DynaCut")
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, r"dynacut\shell\open\command") as key:
            command = winreg.QueryValue(key, None)
        executable = command.split('"')[1] if command.startswith('"') else command.split()[0]
        candidates.append(Path(executable).parent)
    except (ImportError, OSError, IndexError):
        pass
    for root in candidates:
        for backend, desktop, engine in (
            (root / "src/backend", root / "src/desktop", root / "src/engine/target/release/dynacut-engine.exe"),
            (root / "resources/backend", root / "resources/relay-panel", root / "resources/engine/dynacut-engine.exe"),
        ):
            python = next((p for p in (root / ".venv/Scripts/python.exe", root / "python-runtime/python.exe", root / "resources/python/python.exe") if p.is_file()), None)
            if python and (backend / "dynasub").is_dir() and any((backend / "dynasub").glob("api.*")) and (desktop / "dist/index.html").is_file() and any((desktop / "dist/assets").glob("relayHeadlessRunner-*.js")) and engine.is_file():
                return {"root": root, "python": python, "backend": backend, "desktop": desktop, "engine": engine}
    raise RuntimeError("Chưa tìm thấy bộ xử lý và bảng cài đặt DynaCut. Hãy cập nhật DynaCut.")


def _json_request(url: str, body: dict, token: str) -> dict:
    request = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.load(response)


class DynaCutRuntime:
    def __init__(self):
        self.child = None
        self.url = ""
        self.token = secrets.token_hex(32)
        self.lock = threading.Lock()
        self.pending: set[str] = set()
        atexit.register(self.close)

    def open_batch(self, batch_id: str) -> None:
        paths = locate_runtime()  # Report a missing installation to the caller immediately.
        with self.lock:
            if batch_id in self.pending:
                return
            self.pending.add(batch_id)
        threading.Thread(target=self._open, args=(batch_id, paths), daemon=True, name="dynacut-headless").start()

    def _open(self, batch_id: str, paths: dict[str, Path]) -> None:
        try:
            with self.lock:
                if not self.child or self.child.poll() is not None:
                    self._start(paths)
                _json_request(f"{self.url}/relay/open", {"id": batch_id}, self.token)
        except Exception:
            # Credentials and backend tracebacks must never become an on-screen message.
            from core.utils import logger
            logger.exception("Không khởi động được bộ xử lý DynaCut cho Relay")
            try:
                link = self._link()
                request = urllib.request.Request(f"http://127.0.0.1:{link['port']}/api/edit-batches/{batch_id}/report", data=json.dumps({"status": "setup", "message": "Không mở được bộ xử lý DynaCut. Kiểm tra runtime/logs/dynacut-headless.log rồi thử lại.", "panel_url": "", "runner_url": ""}).encode(), headers={"Content-Type": "application/json", "X-Dyna-Token": link["token"]})
                urllib.request.urlopen(request, timeout=5).close()
            except Exception:
                pass
        finally:
            with self.lock:
                self.pending.discard(batch_id)

    @staticmethod
    def _link() -> dict:
        base = Path(os.environ.get("DYNA_LINK_DIR") or os.environ["LOCALAPPDATA"])
        link = json.loads((base / "Dyna/relay-link.json").read_text(encoding="utf-8"))
        if link.get("host") not in {"127.0.0.1", "localhost"}:
            raise RuntimeError("Relay link must be loopback")
        return link

    def _start(self, paths: dict[str, Path]) -> None:
        env = {**os.environ, "PYTHONPATH": os.pathsep.join((str(data_root()), str(paths["backend"]))), "PYTHONUTF8": "1", "PYTHONUNBUFFERED": "1", "PYTHONDONTWRITEBYTECODE": "1", "DYNASUB_DATA_DIR": str(paths["root"] / "runtime"), "DYNACUT_ENGINE_BIN": str(paths["engine"]), "OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1"}
        for tool in (paths["root"] / "bin/ffmpeg", paths["root"] / "resources/ffmpeg"):
            if (tool / "ffmpeg.exe").is_file():
                env.update(DYNASUB_FFMPEG_PATH=str(tool / "ffmpeg.exe"), DYNASUB_FFPROBE_PATH=str(tool / "ffprobe.exe"), DYNASUB_FFMPEG_DIR=str(tool))
                env["PATH"] = str(tool) + os.pathsep + env.get("PATH", "")
                break
        if not (paths["root"] / "src/backend").is_dir():
            env["DYNASUB_DATA_DIR"] = str(Path(os.environ["APPDATA"]) / "DynaCut AI/runtime")
        log_path = logs_dir() / "dynacut-headless.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with log_path.open("a", encoding="utf-8") as log:
            helper = Path(__file__).resolve().parents[2] / "application/processing/dynacut_headless.py"
            self.child = subprocess.Popen([str(paths["python"]), "-u", str(helper)], cwd=paths["backend"], env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log, text=True, encoding="utf-8", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        config = {"token": self.token, "relay": self._link(), "desktop": str(paths["desktop"]), "root": str(paths["root"])}
        self.child.stdin.write(json.dumps(config) + "\n")
        self.child.stdin.flush()
        # Read on a helper thread so an import failure or a hung backend cannot block forever.
        import queue
        ready = queue.Queue()
        child = self.child
        def read_ready():
            announced = False
            for line in child.stdout:
                if not announced and line.startswith("DYNACUT_RELAY_READY "):
                    ready.put(json.loads(line.split(" ", 1)[1]))
                    announced = True
                else:
                    # Keep draining stdout after startup: model output must not fill a pipe and stall the backend.
                    with log_path.open("a", encoding="utf-8") as output:
                        output.write(line)
            if not announced:
                ready.put(None)
        threading.Thread(target=read_ready, daemon=True).start()
        try:
            info = ready.get(timeout=55)
            if not info:
                raise RuntimeError("DynaCut runtime exited before ready")
            self.url = f"http://127.0.0.1:{int(info['port'])}"
        except Exception:
            self.close()
            raise

    def close(self) -> None:
        child, self.child = self.child, None
        self.url = ""
        if child and child.poll() is None:
            try:
                child.stdin.close()  # EOF asks the host to shut down its backend and engine.
                child.wait(timeout=8)
            except (OSError, subprocess.TimeoutExpired):
                child.kill()


runtime = DynaCutRuntime()
