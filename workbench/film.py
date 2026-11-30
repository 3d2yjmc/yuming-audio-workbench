"""One active film edit per workbench, with session-scoped media and ordered exports."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import threading
import time
from uuid import uuid4

import soundfile as sf
from film_media import prepare
from store import waveform

MEDIA = {".mp4", ".m4v", ".mov", ".webm", ".mkv", ".avi", ".ts", ".wav", ".mp3", ".aac", ".flac", ".ogg", ".m4a", ".wma"}


class FilmEditor:
    def __init__(self, state, root):
        self.state = state
        self.cache = Path(root) / ".cache/film-tools"
        self.marker = state.data_root / "film-current.json"
        self.lock = threading.RLock()
        self.preparing = threading.Lock()
        self.exporting = threading.Lock()
        self.current = None
        self.last_view = 0
        try:
            old = json.loads(self.marker.read_text("utf-8"))
            if Path(old["folder"]).is_dir():
                self.current = old
                if old["stage"] == "prepare":
                    old.update(stage="error", message="上次素材准备中断，请点重新准备。")
                old["busy"] = ""
        except (OSError, ValueError, KeyError, TypeError):
            pass

    def persist(self):
        tmp = self.marker.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.current, ensure_ascii=False), "utf-8")
        tmp.replace(self.marker)

    def snapshot(self, viewing=False):
        with self.lock:
            if viewing:
                self.last_view = time.monotonic()
            if not self.current:
                return {}
            return {k: v for k, v in self.current.items() if k not in {"folder", "source", "upload"}}

    def active(self, key):
        if not self.current or self.current["id"] != key:
            raise ValueError("素材已切换，请使用当前工作区。")
        return self.current

    def create(self, source, directory, uploaded=None):
        base = Path(directory)
        if not base.is_absolute() or not base.is_dir():
            raise ValueError("请选择已有的保存位置。")
        file = Path(source)
        if file.suffix.lower() not in MEDIA or (uploaded is None and (not file.is_absolute() or not file.is_file())):
            raise ValueError("请选择支持的视频或音频文件。")
        key = uuid4().hex
        folder = base / "临时音频" / key
        folder.mkdir(parents=True)
        (base / "保存音频").mkdir(exist_ok=True)
        if uploaded is not None:
            media = folder / "素材"
            media.mkdir()
            file = media / file.name
            shutil.move(str(uploaded), str(file))
        with self.lock:
            old = self.current or {}
            self.current = dict(id=key, name=file.stem, source=str(file), output=str(base), folder=str(folder),
                                stage="prepare", message="准备提取声音", busy="", revision=0, current="",
                                results=[], request="", upload="", frames=0, rate=44100)
            self.persist()
            if old.get("request"):
                try:
                    self.state.cancel(old["request"])
                except (ValueError, KeyError, RuntimeError):
                    pass
            threading.Thread(target=self._prepare, args=(key, file, folder), daemon=True).start()
            return {"id":key, "viewing":time.monotonic()-self.last_view < 4}

    def _prepare(self, key, source, folder):
        def progress(text):
            with self.lock:
                self.active(key)["message"] = text
        try:
            with self.preparing:
                progress("准备素材")
                path = prepare(source, folder, self.cache, progress)
            with self.lock:
                s = self.active(key)
                self._set_source(s, path)
                s.update(stage="ready", message="已分离完整人声")
                self.persist()
        except Exception as exc:
            with self.lock:
                if self.current and self.current["id"] == key:
                    self.current.update(stage="error", message=str(exc))
                    self.persist()

    def _set_source(self, s, file):
        info = sf.info(file)
        s.update(current=file.name, frames=info.frames, rate=info.samplerate,
                 revision=s["revision"]+1, upload="")

    def file(self, key, item):
        with self.lock:
            s = self.active(key)
            folder = Path(s["folder"])
            if item == "source" and s["current"]:
                return folder / s["current"]
            if item == "original":
                return folder / "原声.wav"
            if item in {r["id"] for r in s["results"]}:
                return folder / (item + ".wav")
            raise ValueError("无法找到这份音频。")

    def action(self, action, body):
        with self.lock:
            s = self.active(body["id"])
            if action == "retry" and s["stage"] == "error":
                s.update(stage="prepare", message="重新准备素材")
                threading.Thread(target=self._prepare, args=(s["id"], Path(s["source"]), Path(s["folder"])), daemon=True).start()
                return {}
            if s["stage"] != "ready" or body.get("revision") != s["revision"]:
                raise ValueError("音频已变化，请刷新选区。")
            if s["busy"]:
                raise ValueError("请等待当前编辑任务完成。")
            folder = Path(s["folder"])
            if action in {"crop", "restore"}:
                file = folder / "完整人声.wav"
                if action == "crop":
                    start, end = body["first"], body["last"]
                    if not (type(start) is int and type(end) is int and 0 <= start < end <= s["frames"]):
                        raise ValueError("裁剪区间无效。")
                    if end-start < s["rate"]*.5:
                        raise ValueError("请至少保留 0.5 秒。")
                    file = folder / ("裁剪-" + uuid4().hex + ".wav")
                    with sf.SoundFile(folder / s["current"]) as src, sf.SoundFile(
                            file, "w", samplerate=src.samplerate, channels=src.channels, subtype=src.subtype) as out:
                        src.seek(start)
                        for block in src.blocks(blocksize=65536, frames=end-start):
                            out.write(block)
                self._set_source(s, file)
                self.persist()
                return self.snapshot()
            if not .5 <= s["frames"]/s["rate"] <= 120:
                raise ValueError("Drama 3 支持 0.5 至 120 秒的音频，请先裁剪。")
            if not s["upload"]:
                file = folder / s["current"]
                s["upload"] = self.state.add_reference_upload(file.name, file.read_bytes())["id"]
            if action == "transcribe":
                return self.state.start_transcription({"upload_id":s["upload"], "local_only":True})
            if action != "generate":
                raise ValueError("未知编辑操作。")
            original = str(body["original"]).strip()
            text = str(body["text"]).strip()
            payload = dict(upload_id=s["upload"], original_transcript=original, text=text, direction=body.get("direction",""),
                           operation="revision" if original == text else "reword", automatic_length=True,
                           seed=int.from_bytes(os.urandom(4), "little") % 2147483647)
            if body.get("segment"):
                start, end = body["first"], body["last"]
                if type(start) is not int or type(end) is not int or not 0 <= start < end <= s["frames"]:
                    raise ValueError("请在波形中选择替换区间。")
                payload.update(operation="infill", direction="", start_frame=start//2048, end_frame=(end+2047)//2048)
            job = self.state.start_uploaded_audio_edit(payload)["id"]
            s.update(busy="正在生成修改版", message="", request=job)
            self.persist()
            threading.Thread(target=self._finish, args=(s["id"],job,text), daemon=True).start()
            return {"job":job}

    def _finish(self, key, job, text):
        try:
            while True:
                with self.lock:
                    self.active(key)
                row = self.state.job(job)
                if not row or row["status"] not in {"running","queued"}:
                    break
                time.sleep(.4)
            if not row or row["status"] != "complete":
                raise ValueError((row or {}).get("error") or "本次生成未完成。")
            with self.lock:
                s = self.active(key)
                file = Path(s["folder"]) / (job+".wav")
                shutil.copyfile(self.state.jobs_root/job/"result.wav", file)
                info = sf.info(file)
                s["results"].insert(0, dict(id=job, number=len(s["results"])+1, text=text,
                                             duration=info.duration, saved="", imported=False))
                s.update(busy="", request="", message="已生成新版本")
                self.persist()
        except Exception as exc:
            with self.lock:
                if self.current and self.current["id"] == key:
                    self.current.update(busy="", request="", message=str(exc))
                    self.persist()

    def save(self, body, send=False):
        with self.exporting:
            with self.lock:
                s = self.active(body["id"])
                ids = body.get("items")
                if not isinstance(ids, list) or not ids:
                    raise ValueError("请先勾选需要保存的结果。")
                selected = [r for r in reversed(s["results"]) if r["id"] in ids]
                if len(selected) != len(set(ids)):
                    raise ValueError("所选版本已失效。")
                folder = Path(s["output"]) / "保存音频"
                for r in selected:
                    if r["saved"] and (folder/r["saved"]).is_file():
                        continue
                    stem = s["name"] + "音频修改"
                    number = 1
                    tmp = folder / (uuid4().hex+".tmp")
                    try:
                        shutil.copyfile(self.file(s["id"], r["id"]), tmp)
                        while True:
                            target = folder / (stem + (str(number) if number>1 else "") + ".wav")
                            try:
                                tmp.rename(target)  # Windows refuses to overwrite an existing file.
                                break
                            except FileExistsError:
                                number += 1
                    finally:
                        tmp.unlink(missing_ok=True)
                    r["saved"] = target.name
                    self.persist()
            if send:
                helper = Path(__file__).with_name("JianyingAudio.exe")
                window = ""
                for r in selected:
                    with self.lock:
                        self.active(body["id"])
                        if r["imported"]:
                            continue
                        if r.get("uncertain") and not body.get("allow_retry"):
                            raise ValueError("上次导入可能已经落轨。请核对剪映时间线，再决定是否重新导入。")
                    proc = subprocess.run([str(helper), str(folder/r["saved"]), window], capture_output=True,
                                          encoding="utf-8", errors="replace", timeout=35, creationflags=subprocess.CREATE_NO_WINDOW)
                    if proc.returncode:
                        if proc.returncode == 2:
                            with self.lock:
                                self.active(body["id"])
                                r["uncertain"] = True
                                self.persist()
                        raise ValueError("音频已保存。" + proc.stderr.strip())
                    window = proc.stdout.strip()
                    with self.lock:
                        self.active(body["id"])
                        r["imported"] = True
                        r["uncertain"] = False
                        self.persist()
            return {"files":[r["saved"] for r in selected]}

    def wave(self, key, item):
        file = self.file(key, item)
        stat = file.stat()
        return waveform(file, stat.st_mtime_ns, stat.st_size, bins=8192)
