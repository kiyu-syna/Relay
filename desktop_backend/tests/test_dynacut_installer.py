import pytest

from services.integrations.dynacut_installer import DynaCutInstaller


class Response:
    def __init__(self, version, body, length=None):
        self.url = f"https://github.example.test/releases/DynaCut-AI-Setup-{version}-x64.exe"
        self.headers = {"Content-Length": str(len(body) if length is None else length)}
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def raise_for_status(self):
        pass

    def iter_content(self, _size):
        yield self.body


def run(tmp_path, response):
    opened = []
    installer = DynaCutInstaller(tmp_path, get=lambda *_, **__: response, launch=opened.append)
    installer.start()
    installer.wait()
    return installer.status(), opened


def test_a_complete_installer_is_opened(tmp_path):
    status, opened = run(tmp_path, Response("0.8.6", b"MZ installer"))
    assert status["phase"] == "installing"
    assert [path.name for path in opened] == ["DynaCut-AI-Setup-0.8.6-x64.exe"]
    assert opened[0].read_bytes() == b"MZ installer"


@pytest.mark.parametrize("response, said", [
    (Response("0.8.2", b"MZ old"), "chưa phát hành"),
    (Response("0.9.0", b"<html>not a program"), "hỏng"),
    (Response("0.9.0", b"MZ cut", length=100), "hỏng"),
])
def test_nothing_unusable_is_opened(tmp_path, response, said):
    status, opened = run(tmp_path, response)
    assert status["phase"] == "failed" and said in status["error"]
    assert not opened
    assert not list(tmp_path.glob("*"))
