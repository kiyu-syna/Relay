"""Writes the licences of everything inside the installer to desktop/build/THIRD_PARTY_NOTICES.txt.

Run with the project's virtual environment, which is what build-backend.ps1 does.
"""
from __future__ import annotations

import json
import re
import subprocess
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DESKTOP = ROOT / "desktop"
LICENCE_FILE = re.compile(r"(licen[cs]e|copying|notice)", re.IGNORECASE)


def texts(folder: Path) -> list[str]:
    if not folder.is_dir():
        return []
    return [path.read_text(encoding="utf-8", errors="replace") for path in sorted(folder.iterdir())
            if path.is_file() and LICENCE_FILE.search(path.name) and path.suffix not in {".py", ".js", ".rs"}]


def normal(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def python_packages():
    runtime = (ROOT / "requirements.txt").read_text(encoding="utf-8").split("# Tests")[0]
    todo = [normal(re.split(r"[=<>\[; ]", line)[0]) for line in runtime.splitlines() if line.strip() and not line.startswith("#")]
    seen: dict[str, tuple] = {}
    while todo:
        name = todo.pop()
        if name in seen:
            continue
        try:
            package = metadata.distribution(name)
        except metadata.PackageNotFoundError:
            continue
        files = [Path(package.locate_file(item)) for item in package.files or []
                 if ".dist-info" in str(item) and LICENCE_FILE.search(Path(str(item)).name)]
        seen[name] = (name, package.version, package.metadata.get("License-Expression") or "",
                      [path.read_text(encoding="utf-8", errors="replace") for path in files if path.is_file()])
        todo += [normal(re.split(r"[ =<>!~\[;(]", item)[0]) for item in package.requires or [] if "extra ==" not in item]
    return sorted(seen.values())


def node_packages():
    modules = DESKTOP / "node_modules"
    todo = list(json.loads((DESKTOP / "package.json").read_text(encoding="utf-8"))["dependencies"])
    seen: dict[str, tuple] = {}
    while todo:
        name = todo.pop()
        manifest = modules / name / "package.json"
        if name in seen or not manifest.is_file():
            continue
        data = json.loads(manifest.read_text(encoding="utf-8"))
        seen[name] = (name, data.get("version", ""), str(data.get("license", "")), texts(manifest.parent))
        todo += list(data.get("dependencies", {}))
    return sorted(seen.values())


def rust_packages():
    found = json.loads(subprocess.check_output(
        ["cargo", "metadata", "--format-version", "1", "--filter-platform", "x86_64-pc-windows-msvc"],
        cwd=DESKTOP / "src-tauri",
    ))
    used = {node["id"] for node in found["resolve"]["nodes"]}
    return sorted(
        (item["name"], item["version"], item.get("license") or "", texts(Path(item["manifest_path"]).parent))
        for item in found["packages"] if item["id"] in used and item["source"]
    )


def extras():
    vendor = ROOT / "services" / "media_ingest" / "vendor" / "douyin"
    driver = Path(metadata.distribution("patchright").locate_file("patchright/driver"))
    return [
        ("Douyin request signing (adapted)", "", "Apache-2.0", texts(vendor)),
        ("Node.js and Patchright driver", "", "", texts(driver) + texts(driver / "package")
         + [(driver / "package" / "ThirdPartyNotices.txt").read_text(encoding="utf-8", errors="replace")]),
    ]


def main() -> None:
    parts = ["Relay includes the following software made by others."]
    for title, packages in (("Python", python_packages()), ("Interface", node_packages()),
                            ("Desktop shell", rust_packages()), ("Other", extras())):
        parts.append(f"\n{'=' * 72}\n{title}\n{'=' * 72}")
        for name, version, licence, found in packages:
            parts.append(f"\n--- {name} {version} {licence}".rstrip())
            parts += list(dict.fromkeys(text.strip() for text in found))
    target = DESKTOP / "build" / "THIRD_PARTY_NOTICES.txt"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("\n".join(parts) + "\n", encoding="utf-8")
    print(f"Wrote {target}")


if __name__ == "__main__":
    main()
