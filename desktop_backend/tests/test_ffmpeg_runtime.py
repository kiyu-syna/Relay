import os
import shutil

from core.ffmpeg_runtime import configure_packaged_ffmpeg


def test_the_shipped_ffmpeg_comes_first(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", "")
    assert configure_packaged_ffmpeg(str(tmp_path / "backend" / "DynaBackend.exe")) is None
    shipped = tmp_path / "ffmpeg"
    shipped.mkdir()
    (shipped / "ffprobe.exe").write_bytes(b"MZ")
    assert configure_packaged_ffmpeg(str(tmp_path / "backend" / "DynaBackend.exe")) == shipped.resolve()
    assert os.environ["PATH"].split(os.pathsep)[0] == str(shipped.resolve())
    assert shutil.which("ffprobe.exe")


def test_running_from_the_source_changes_nothing(monkeypatch):
    monkeypatch.setenv("PATH", "")
    assert configure_packaged_ffmpeg() is None
    assert os.environ["PATH"] == ""
