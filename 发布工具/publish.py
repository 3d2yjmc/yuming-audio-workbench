"""Build and publish signed updates from the authoring installation."""
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "workbench"
sys.path.insert(0, str(ROOT))
import audio_update

SIGN = """
$ErrorActionPreference='Stop'
$rsa=New-Object System.Security.Cryptography.RSACryptoServiceProvider
$rsa.FromXmlString([IO.File]::ReadAllText($env:YM_SIGNING_KEY))
[Convert]::ToBase64String($rsa.SignData([Convert]::FromBase64String($env:YM_DATA),'SHA256'))
$rsa.Dispose()
"""
FILES = (
    "launch.py", "store.py", "bridge.py", "index.html", "LICENSE", "NOTICE",
    "web/index.html", "web/drama.css", "web/studio.css", "web/studio.js",
    "web/folders.css", "web/folders.js", "web/wave.css", "web/wave.js",
    "web/shell.css", "web/shell.js", "web/downloads.js", "downloads.py",
    "film.py", "film_media.py", "JianyingAudio.exe", "web/film.html", "web/film.css", "web/film.js", "web/film-player.js", "web/audio-import.js",
    "desktop/AudioWorkbench.exe", "desktop/audio.ico", "desktop/Microsoft.Web.WebView2.Core.dll",
    "desktop/Microsoft.Web.WebView2.WinForms.dll", "desktop/WebView2Loader.dll",
    "desktop/WebView2-LICENSE.txt", "desktop/WebView2-NOTICE.txt",
)


def build(version, folder):
    package = folder / f"workbench-{version}.zip"
    starter = folder / "first-install.zip"
    manifest = folder / "workbench-update.json"
    folder.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(package, "w", zipfile.ZIP_DEFLATED) as update:
        for name in FILES:
            update.write(SOURCE / name, name)
        update.writestr("version.txt", f"{version}\n")
    record = dict(app=audio_update.APPLICATION, version=version, sha256=hashlib.sha256(package.read_bytes()).hexdigest())
    canonical = json.dumps(record, sort_keys=True, separators=(",", ":")).encode()
    key = Path(os.environ["LOCALAPPDATA"]) / "YumingAudioWorkbenchPublisher/release-key.xml"
    if not key.is_file():
        raise RuntimeError("这台电脑没有屿明音频工作台的发布签名密钥。")
    env = {**os.environ, "YM_SIGNING_KEY": str(key), "YM_DATA": base64.b64encode(canonical).decode()}
    powershell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    signature = subprocess.check_output(
        [str(powershell), "-NoProfile", "-NonInteractive", "-Command", SIGN], env=env, timeout=15,
    ).decode("ascii").strip()
    envelope = {"manifest": record, "signature": signature}
    audio_update.verify(envelope)
    manifest.write_text(json.dumps(envelope, indent=2) + "\n", encoding="utf-8")
    with zipfile.ZipFile(starter, "w", zipfile.ZIP_DEFLATED) as first, zipfile.ZipFile(package) as source:
        for name in ("audio_update.py", "start.bat", "启动屿明音频工作台.cmd", "屿明音频工作台使用说明.md"):
            first.write(ROOT / name, name)
        for name in source.namelist():
            first.writestr("workbench/" + name, source.read(name))
    return [package, manifest, starter]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--version", type=int)
    parser.add_argument("--build-only", action="store_true")
    parser.add_argument("--notes-file", type=Path)
    args = parser.parse_args()
    gh = shutil.which("gh") or str(Path(os.environ["LOCALAPPDATA"]) / "YumingStudioPublisher/gh.exe")
    if args.build_only and args.version is None:
        parser.error("--build-only 需要指定 --version")
    version = args.version
    if version is None:
        tags = json.loads(subprocess.check_output(
            [gh, "release", "list", "-R", audio_update.REPOSITORY, "--limit", "100", "--json", "tagName"]
        ))
        numbers = [int(tag["tagName"][1:]) for tag in tags if re.fullmatch(r"v[1-9]\d*", tag["tagName"])]
        version = max(numbers, default=0) + 1
    if not 0 < version < 10**9:
        parser.error("版本号超出范围")
    folder = Path(__file__).parent / "发布文件" / f"v{version}"
    assets = build(version, folder)
    if args.build_only:
        print(folder)
        return
    notes = args.notes_file
    if not notes:
        notes = folder / "release-notes.md"
        notes.write_text(
            f"屿明音频工作台 V{version}\n\n已安装的设备关闭工作台后重新启动，即可自动检查更新。\n\n"
            "第一次安装请按照仓库首页说明，把 first-install.zip 解压到 Drama 3 Studio v1.5.1 Windows NVIDIA 一键包根目录。\n",
            encoding="utf-8",
        )
    subprocess.run(
        [gh, "release", "create", f"v{version}", *(str(asset) for asset in assets),
         "-R", audio_update.REPOSITORY, "--title", f"屿明音频工作台 V{version}", "--notes-file", str(notes), "--latest"],
        check=True,
    )
    (SOURCE / "version.txt").write_text(f"{version}\n", encoding="ascii")
    print(f"V{version} 已发布")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        print(f"发布失败：{exc}", file=sys.stderr)
        sys.exit(1)
