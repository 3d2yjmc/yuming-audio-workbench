"""Attach the voice workspace to Drama 3's local server and native design queue."""
import ipaddress
import os
import re
import secrets
import sqlite3
import time
import tempfile
import subprocess
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import unquote, urlsplit

import soundfile as sf
from store import Studio, StudioError, parse_roles, waveform
from film import FilmEditor, MEDIA
from downloads import AudioDownloads

APP_DIR = Path(__file__).resolve().parent
WEB = APP_DIR / "web"


def existing_folder(value):
    path = Path(value.strip())
    if not path.is_absolute() or not path.is_dir():
        raise StudioError("请填写已有文件夹的完整路径。")
    return path


def list_folder(path):
    folders = []
    if path is not None:
        with os.scandir(path) as entries:
            for item in entries:
                try:
                    if item.is_dir():
                        folders.append(item.name)
                except OSError:
                    continue
    return {"path": str(path or ""), "parent": str(path.parent) if path and path != path.parent else "",
            "folders": sorted(folders, key=str.casefold), "drives": os.listdrives()}


def workbench_handler(original, state, root):
    def generate(identity, control, target):
        name = re.split(r"[-—–－]", identity, 1)[0].strip()
        job_id = state.create_job({
            "mode": "design", "character_name": name[:80].replace(":", "：") or "角色",
            "voice_description": control, "text": target, "automatic_length": True,
            "seed": secrets.randbelow(2**31),
        })
        while True:
            job = state.job(job_id)
            if not job:
                raise StudioError("生成任务已移除。")
            if job["status"] not in {"queued", "running"}:
                break
            time.sleep(.35)
        if job["status"] != "complete":
            raise StudioError(str(job.get("error") or "Drama 3 未完成本次生成。"))
        file = state.jobs_root / job_id / "result.wav"
        samples, rate = sf.read(file, dtype="float32")
        return rate, samples

    studio = Studio(generate, state.data_root / "workbench-location.json")
    film = FilmEditor(state, root)
    downloads = AudioDownloads(root, state.data_root)

    class Handler(original):
        def do_GET(self):
            path = unquote(urlsplit(self.path).path)
            if path == "/":
                return self._file(APP_DIR / "index.html", "text/html; charset=utf-8")
            if path.startswith("/studio/"):
                return self.workspace(path, False)
            return super().do_GET()

        def do_POST(self):
            path = unquote(urlsplit(self.path).path)
            if path.startswith("/studio/"):
                return self.workspace(path, True)
            return super().do_POST()

        def workspace(self, path, write):
            host = self.headers.get("Host", "")
            origin = self.headers.get("Origin")
            if (not ipaddress.ip_address(self.client_address[0]).is_loopback
                    or urlsplit("//"+host).hostname not in {"localhost","127.0.0.1","::1"}
                    or (write and (self.headers.get("X-Voice-Studio") != "1"
                                   or (origin and origin != "http://"+host)))):
                return self._json(403, {"error":"请从本机工作台提交操作。"})
            try:
                if not write and path == "/studio/film/":
                    return self._file(WEB/"film.html","text/html; charset=utf-8")
                if path == "/studio/api/film/upload" and write:
                    name = Path(unquote(self.headers.get("X-Film-Name", ""))).name
                    output = existing_folder(unquote(self.headers.get("X-Film-Output", "")))
                    length = int(self.headers.get("Content-Length", "0"))
                    if (not 0 < length <= 4 * 1024**3 or Path(name).suffix.lower() not in MEDIA
                            or Path(name).is_reserved() or re.search(r'[<>:"/\\|?*\x00-\x1f]', name)):
                        raise ValueError("请选择 4 GB 以内的视频或音频。")
                    with tempfile.NamedTemporaryFile(dir=output, delete=False) as target:
                        pending = Path(target.name)
                    try:
                        with pending.open("wb") as target:
                            while length:
                                block = self.rfile.read(min(length, 1024*1024))
                                if not block:
                                    raise ValueError("素材传输中断。")
                                target.write(block)
                                length -= len(block)
                        return self._json(200,film.create(name,output,pending))
                    finally:
                        pending.unlink(missing_ok=True)
                if not write and path == "/studio/":
                    return self._file(WEB/"index.html","text/html; charset=utf-8")
                if not write and path.startswith("/studio/assets/"):
                    name = path.removeprefix("/studio/assets/")
                    if not re.fullmatch(r"[\w-]+\.(js|css)",name):
                        return self._json(404,{"error":"文件不存在"})
                    return self._file(WEB/name)
                body = self._payload() if write else {}
                if not isinstance(body,dict):
                    raise StudioError("请求格式不正确。")
                route = path.removeprefix("/studio/api/")
                result = self.dispatch(route, body, write)
                if isinstance(result, Path):
                    return self._file(result,"audio/wav")
                return self._json(200,result)
            except (ValueError, OSError, KeyError, TypeError, RuntimeError, subprocess.SubprocessError, sqlite3.Error) as exc:
                return self._json(400,{"error":str(exc)})

        def dispatch(self, route, b, write):
            if route == "downloads/location":
                return downloads.choose(b.get("path")) if write else downloads.location()
            if route == "downloads/save" and write:
                return downloads.save(b.get("path"), b.get("source"), b.get("filename"))
            if route.startswith("film/"):
                action = route[5:]
                if not write:
                    if action == "about":
                        return {"app":"yuming-film-edit","protocol":2,
                                "desktop": (APP_DIR / "desktop/AudioWorkbench.exe").relative_to(root).as_posix()}
                    if action in {"state","view"}:
                        return film.snapshot(action=="view")
                    match = re.fullmatch(r"(audio|wave)/([a-f0-9]{32})/(source|original|[a-f0-9]{32})", action)
                    if match:
                        method, key, item = match.groups()
                        return film.file(key,item) if method=="audio" else film.wave(key,item)
                elif action == "link":
                    return film.create(b["source"], b["output"])
                elif action in {"save","import"}:
                    return film.save(b, action=="import")
                elif action in {"crop","restore","generate","retry","transcribe"}:
                    return film.action(action,b)
                raise ValueError("不支持的音频操作。")
            if route == "library":
                if write:
                    studio.use_root(b["path"])
                return studio.catalog()
            if write and route == "folders/list":
                return list_folder(existing_folder(b["path"]) if b["path"].strip() else None)
            if write and route == "folders/create":
                name = b["name"]
                if (not name or name != name.strip() or name.endswith(".") or Path(name).is_reserved()
                        or re.search(r'[<>:"/\\|?*\x00-\x1f]',name)):
                    raise StudioError("请输入有效的文件夹名称。")
                child = existing_folder(b["path"]) / name
                try:
                    child.mkdir()
                except FileExistsError:
                    raise StudioError("已有同名文件夹或文件。")
                return list_folder(child)
            if write and route == "preview":
                rows=parse_roles(b["text"])
                return dict(count=len(rows), first=rows[0][0], last=rows[-1][0])
            if write and route == "projects":
                with studio.condition:
                    if not studio.root:
                        parse_roles(b["text"])
                        studio.use_root(b["root"])
                    if Path(b["root"]).resolve() != studio.root:
                        raise StudioError("数据目录已切换，请刷新后重试。")
                    return {"id":studio.create(b["name"],b["output"],b["text"])}
            match = re.fullmatch(r"projects/([a-f0-9]{32})(?:/(batch)|/roles/(\d+)/(edit|queue|priority|cancel|save|audio)(?:/(\d+)(?:/(wave|trim))?)?)?",route)
            if not match or not studio.db:
                raise StudioError("找不到对应的项目或操作。")
            pid,batch,role,action,take,detail=match.groups()
            if not role:
                if write and batch:
                    return {"count":studio.enqueue(pid)}
                if not write and not batch:
                    return studio.snapshot(pid)
            else:
                rid=int(role)
                if action == "audio" and take:
                    if write and detail=="trim":
                        return {"take":studio.trim(pid,rid,int(take),int(b["first"]),int(b["last"]))}
                    if not write:
                        file=studio.audio(pid,rid,int(take))
                        if not detail:
                            return file
                        if detail=="wave":
                            stat=file.stat()
                            return waveform(file,stat.st_mtime_ns,stat.st_size)
                elif write and not take:
                    if action=="edit":
                        return {"revision":studio.edit(pid,rid,SimpleNamespace(**b))}
                    if action=="queue":
                        return {"count":studio.enqueue(pid,rid)}
                    if action in {"priority","cancel"}:
                        studio.change_queue(pid,rid,action)
                        return {}
                    if action=="save":
                        return studio.save(pid,rid,int(b["take"]),b.get("replace") is True)
            raise StudioError("不支持此操作。")

    return Handler
