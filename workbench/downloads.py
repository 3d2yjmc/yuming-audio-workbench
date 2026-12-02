"""Explicit, per-installation destination for audio exports on Windows."""
import os
from pathlib import Path
import re
import shutil
import tempfile
from urllib.parse import unquote


class AudioDownloads:
    def __init__(self, root, data_root):
        self.root = Path(root)
        self.settings = Path(data_root) / "audio-download-folder.txt"
        self.sources = tuple(p.resolve() for p in (
            Path(data_root) / "jobs", Path(data_root) / "uploads", self.root / "outputs",
        ))

    def location(self):
        try:
            value = self.settings.read_text(encoding="utf-8")
        except FileNotFoundError:
            value = ""
        folder = Path(value)
        return {"path": value, "valid": bool(value and folder.is_absolute()
                                             and folder.is_dir() and os.access(folder, os.W_OK))}

    def choose(self, value):
        if not isinstance(value, str) or not value.strip():
            raise ValueError("请先选择音频下载文件夹。")
        folder = Path(value.strip())
        if not folder.is_absolute() or not folder.is_dir():
            raise ValueError("下载文件夹不存在，请重新选择。")
        folder = folder.resolve(strict=True)
        try:
            with tempfile.TemporaryFile(dir=folder):
                pass
        except OSError as error:
            raise ValueError("无法写入该文件夹，请选择有写入权限的位置。") from error
        self.settings.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=self.settings.parent, delete=False) as pending:
            name = Path(pending.name)
        try:
            name.write_text(str(folder), encoding="utf-8")
            name.replace(self.settings)
        finally:
            name.unlink(missing_ok=True)
        return {"path": str(folder), "valid": True}

    def save(self, value, url, suggested=""):
        selected = self.location()
        if not selected["valid"] or value != selected["path"]:
            raise ValueError("下载位置尚未选择、已更改或已失效，请重新选择文件夹。")
        if not isinstance(url, str) or not url.startswith("/files/"):
            raise ValueError("找不到要下载的音频。")
        relative = unquote(url[len("/files/"):])
        if any(part in ("", ".", "..") or ":" in part or "\\" in part for part in relative.split("/")):
            raise ValueError("音频地址无效。")
        source = (self.root / relative).resolve(strict=True)
        if (source.suffix.lower() != ".wav" or not source.is_file()
                or not any(source.is_relative_to(parent) for parent in self.sources)):
            raise ValueError("请选择工作台中的 WAV 音频。")
        filename = suggested or source.name
        if (not isinstance(filename, str) or Path(filename).suffix.lower() != ".wav"
                or filename != filename.strip() or re.search(r'[<>:"/\\|?*\x00-\x1f]', filename)
                or Path(filename).is_reserved()):
            raise ValueError("音频文件名无效。")
        folder = Path(value)
        with tempfile.NamedTemporaryFile(dir=folder, prefix=".ym-audio-", suffix=".tmp", delete=False) as tmp:
            pending = Path(tmp.name)
        try:
            shutil.copyfile(source, pending)
            index = 1
            while True:
                name = filename if index == 1 else f"{Path(filename).stem} ({index}){Path(filename).suffix}"
                destination = folder / name
                try:
                    # Windows rename rejects an existing destination atomically.
                    pending.rename(destination)
                    return {"file": str(destination)}
                except FileExistsError:
                    index += 1
        finally:
            pending.unlink(missing_ok=True)
