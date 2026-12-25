"""Isolated integration smoke: real DynaCut backend/UI, a fake Relay, no edits or paid calls.

Run from Relay with its Python. Requires a built DynaCut checkout and Patchright's Chromium.
"""
from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import queue
import re
import subprocess
import tempfile
import threading
import urllib.error
import urllib.parse
import urllib.request

from services.integrations.dynacut_runtime import locate_runtime


def main():
    from core.patchright_runtime import sync_playwright
    import psutil
    paths = locate_runtime()
    reports = []
    batch_id = "e" * 32
    with tempfile.TemporaryDirectory(prefix="relay-headless-smoke-") as temporary:
        work = Path(temporary)
        class Relay(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass
            def do_GET(self):
                data = {"output_dir": str(work / "output"), "status": "setup", "videos": []}
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps(data).encode())
            def do_POST(self):
                reports.append(json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0")))))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"ok":true}')
        relay = ThreadingHTTPServer(("127.0.0.1", 0), Relay)
        threading.Thread(target=relay.serve_forever, daemon=True).start()
        token = "smoke-admin-token"
        env = {**os.environ, "PYTHONPATH": str(paths["backend"]), "PYTHONUTF8": "1", "PYTHONUNBUFFERED": "1", "DYNASUB_DATA_DIR": str(work / "runtime"), "DYNACUT_ENGINE_BIN": str(paths["engine"]), "OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1"}
        for tool in (paths["root"] / "bin/ffmpeg", Path("C:/ffmpeg/bin")):
            if (tool / "ffmpeg.exe").is_file():
                env.update(DYNASUB_FFMPEG_PATH=str(tool / "ffmpeg.exe"), DYNASUB_FFPROBE_PATH=str(tool / "ffprobe.exe"))
                env["PATH"] = str(tool) + os.pathsep + env.get("PATH", "")
                break
        helper = Path(__file__).resolve().parents[1] / "dynacut_headless.py"
        config = {"token": token, "relay": {"host": "127.0.0.1", "port": relay.server_port, "token": "mock-relay-token"}, "desktop": str(paths["desktop"]), "root": str(paths["root"])}
        with (work / "host.log").open("w", encoding="utf-8") as log:
            child = subprocess.Popen([str(paths["python"]), "-u", str(helper)], cwd=paths["backend"], env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log, text=True, encoding="utf-8", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            try:
                child.stdin.write(json.dumps(config) + "\n")
                child.stdin.flush()
                ready = queue.Queue()
                def read():
                    for line in child.stdout:
                        if line.startswith("DYNACUT_RELAY_READY "):
                            ready.put(json.loads(line.split(" ", 1)[1]))
                            return
                    ready.put(None)
                threading.Thread(target=read, daemon=True).start()
                value = ready.get(timeout=70)
                if not value:
                    raise AssertionError((work / "host.log").read_text(encoding="utf-8")[-2000:])
                origin = f"http://127.0.0.1:{value['port']}"
                request = urllib.request.Request(origin + "/relay/open", data=json.dumps({"id": batch_id}).encode(), headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
                with urllib.request.urlopen(request, timeout=20) as response:
                    assert json.load(response)["ok"]
                panel, runner = reports[-1]["panel_url"], reports[-1]["runner_url"]
                assert "smoke-admin-token" not in panel and "mock-relay-token" not in panel
                try:
                    urllib.request.urlopen(origin + "/index.html")
                    raise AssertionError("Unscoped page must be refused")
                except urllib.error.HTTPError as error:
                    assert error.code == 401
                scoped = urllib.parse.parse_qs(urllib.parse.urlsplit(panel).query)["token"][0]
                wrong_origin = urllib.request.Request(origin + "/rpc", data=json.dumps({"token": scoped, "method": "storage"}).encode(), headers={"Origin": "https://example.com"})
                try:
                    urllib.request.urlopen(wrong_origin)
                    raise AssertionError("Foreign origin must be refused")
                except urllib.error.HTTPError as error:
                    assert error.code == 403
                with sync_playwright() as playwright:
                    browser = playwright.chromium.launch(headless=True, channel="msedge" if os.name == "nt" else None)
                    page = browser.new_page()
                    errors = []
                    page.on("pageerror", lambda error: errors.append(str(error)))
                    # Exercise the real built UI without contacting the account server or running an edit.
                    page.route("**/rpc", lambda route: route.fulfill(json={"ok": True, "value": {}}) if route.request.post_data_json.get("method") == "storage" else route.continue_())
                    page.goto(panel)
                    page.get_by_role("button", name=re.compile(r"^(Bắt đầu|Start|开始)$")).wait_for(timeout=45000)
                    assert not errors, errors
                    worker = browser.new_page()
                    worker.goto(runner)
                    worker.wait_for_function("document.querySelector('#root')?.childElementCount === 0", timeout=20000)
                    assert not any(p.name().lower() == "electron.exe" for p in psutil.Process(child.pid).children(recursive=True))
                    browser.close()
                print("PASS: built settings and runner loaded; scoped access enforced; no Electron children")
            finally:
                if child.poll() is None:
                    child.stdin.close()
                    try:
                        child.wait(timeout=20)
                    except subprocess.TimeoutExpired:
                        child.kill()
                        raise AssertionError("Host did not exit after parent pipe closed")
                relay.shutdown()
        print("PASS: runtime exited when parent closed stdin")


if __name__ == "__main__":
    main()
