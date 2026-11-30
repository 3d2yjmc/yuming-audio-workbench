import json
import logging
import os
import re
import shutil
import sqlite3
import threading
import unicodedata
import uuid
from functools import lru_cache
from pathlib import Path

import soundfile as sf
import numpy as np

LOG = logging.getLogger(__name__)
CONTROL = re.compile(r"^\s*Control\s+Instruction\s*[:：]\s*(.*)$", re.I)
TARGET = re.compile(r"^\s*Target\s+Text\s*[:：]\s*(.*)$", re.I)


class StudioError(ValueError):
    pass


def clean_text(lines):
    value = "\n".join(lines).strip()
    for left, right in [('"', '"'), ("“", "”"), ("'", "'"), ("‘", "’")]:
        if value.startswith(left) and value.endswith(right):
            return value[1:-1].strip()
    return value


def parse_roles(text):
    lines = text.lstrip("\ufeff").splitlines()
    starts = []
    for i, line in enumerate(lines):
        if CONTROL.match(line):
            header = i - 1
            while header >= 0 and not lines[header].strip():
                header -= 1
            if header < 0 or CONTROL.match(lines[header]) or TARGET.match(lines[header]):
                raise StudioError(f"第 {i + 1} 行声音描述前缺少角色身份。")
            starts.append((header, i))
    if not starts:
        raise StudioError("请按角色身份、Control Instruction、Target Text 三项导入。")
    if any(line.strip() for line in lines[:starts[0][0]]):
        raise StudioError("首个角色前有未识别的文字，请从角色身份开始粘贴。")
    roles = []
    for idx, (header, i) in enumerate(starts):
        end = starts[idx + 1][0] if idx + 1 < len(starts) else len(lines)
        targets = [j for j in range(i + 1, end) if TARGET.match(lines[j])]
        identity = lines[header].strip()
        if len(targets) != 1:
            raise StudioError(f"第 {header + 1} 行「{identity}」需要一项 Target Text。")
        j = targets[0]
        control = clean_text([CONTROL.match(lines[i])[1], *lines[i + 1:j]])
        target = clean_text([TARGET.match(lines[j])[1], *lines[j + 1:end]])
        if not control or not target:
            raise StudioError(f"「{identity}」的声音描述和试音台词都需要填写。")
        name = re.split(r"[（(—–－-]", identity, 1)[0].strip()
        roles.append((identity, control, target, name))
    return roles


def filename_key(name):
    return unicodedata.normalize("NFKC", name).strip().casefold()


def check_name(name):
    if (not name.strip() or name != name.strip() or name.endswith(".")
        or len(name) > 100 or re.search(r'[<>:"/\\|?*\x00-\x1f]', name)
        or Path(name).is_reserved() or name in {".", ".."}):
        raise StudioError("请使用有效的 Windows 文件名，最多 100 个字符。")


def folder(value):
    path = Path(value.strip()).expanduser()
    if not path.is_absolute():
        raise StudioError("请选择文件夹或填写完整的绝对路径。")
    path.mkdir(parents=True, exist_ok=True)
    return path.resolve()


SCHEMA = """
CREATE TABLE IF NOT EXISTS projects (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, output TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS roles (
    id INTEGER PRIMARY KEY, project TEXT NOT NULL REFERENCES projects(id), seq INTEGER NOT NULL,
    identity TEXT NOT NULL, control TEXT NOT NULL, target TEXT NOT NULL, name TEXT NOT NULL,
    revision INTEGER NOT NULL DEFAULT 0, error TEXT NOT NULL DEFAULT '',
    saved_take INTEGER, saved_name TEXT
);
CREATE INDEX IF NOT EXISTS roles_project ON roles(project, seq);
CREATE TABLE IF NOT EXISTS jobs (
    role INTEGER PRIMARY KEY REFERENCES roles(id), rank INTEGER NOT NULL,
    control TEXT NOT NULL, target TEXT NOT NULL, running INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS takes (
    id INTEGER PRIMARY KEY, role INTEGER NOT NULL REFERENCES roles(id), file TEXT NOT NULL,
    control TEXT NOT NULL, target TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS takes_role ON takes(role, id);
CREATE TABLE IF NOT EXISTS trims (
    source INTEGER NOT NULL REFERENCES takes(id), first INTEGER NOT NULL, last INTEGER NOT NULL,
    result INTEGER UNIQUE NOT NULL REFERENCES takes(id), PRIMARY KEY(source,first,last)
);
"""


@lru_cache(maxsize=256)
def waveform(path, modified, size, bins=160):
    with sf.SoundFile(path) as audio:
        peaks = []
        edges = np.linspace(0, audio.frames, min(bins, audio.frames) + 1, dtype=int)
        for count in np.diff(edges):
            block = audio.read(int(count), dtype="float32")
            peaks.append(round(float(np.abs(block).max()), 4))
        return dict(rate=audio.samplerate, frames=audio.frames, peaks=peaks)


class Studio:
    def __init__(self, generate, settings_file):
        self.generate = generate
        self.settings = Path(settings_file)
        self.condition = threading.Condition()
        self.db = None
        self.root = None
        self.lease = None
        self.worker = None
        self.default_root = str(self.settings.parent / "音色工作区数据")
        self.startup_error = ""
        if self.settings.exists():
            try:
                root = Path(json.loads(self.settings.read_text("utf-8"))["root"])
                if not root.is_dir():
                    raise StudioError("上次的数据目录不可用，请重新选择。")
                self.use_root(str(root))
            except (OSError, ValueError, KeyError, sqlite3.Error) as exc:
                self.startup_error = str(exc)

    def use_root(self, value):
        import msvcrt

        path = folder(value)
        with self.condition:
            if path == self.root:
                return
            if self.db and self.db.execute("SELECT 1 FROM jobs LIMIT 1").fetchone():
                raise StudioError("当前目录还有生成任务，待队列完成或取消后即可切换。")
            lease = (path / ".voxcpm-studio.lock").open("a+b")
            lease.seek(0)
            try:
                msvcrt.locking(lease.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                lease.close()
                raise StudioError("另一个工作区正在使用这个数据目录。请在原窗口继续，或选择其他目录。")
            conn = None
            try:
                conn = sqlite3.connect(path / "音色项目.sqlite3", check_same_thread=False)
                conn.row_factory = sqlite3.Row
                conn.executescript(SCHEMA)
                with conn:
                    conn.execute("UPDATE jobs SET running=0")
                self.settings.parent.mkdir(parents=True, exist_ok=True)
                tmp = self.settings.with_name(f".{uuid.uuid4().hex}.tmp")
                tmp.write_text(json.dumps({"root": str(path)}, ensure_ascii=False), "utf-8")
                tmp.replace(self.settings)
            except Exception:
                lease.close()
                if conn:
                    conn.close()
                raise
            if self.db:
                self.db.close()
                self.lease.close()
            self.db, self.root, self.lease = conn, path, lease
            self.startup_error = ""
            if self.worker is None:
                self.worker = threading.Thread(target=self._work, daemon=True, name="voice-studio")
                self.worker.start()
            self.condition.notify()

    def catalog(self):
        with self.condition:
            projects = []
            if self.db:
                projects = [dict(row) for row in self.db.execute(
                    "SELECT p.*, COUNT(r.id) AS count FROM projects p JOIN roles r ON r.project=p.id "
                    "GROUP BY p.id ORDER BY p.rowid DESC")]
            return dict(root=str(self.root or ""), suggested=self.default_root, projects=projects,
                        version=os.environ.get("YUMING_STUDIO_VERSION", ""),
                        warning=self.startup_error)

    def create(self, name, output, text):
        roles = parse_roles(text)
        if not name.strip():
            raise StudioError("请填写项目名称。")
        directory = folder(output)
        for sub in ["临时音色", "保存音色"]:
            (directory / sub).mkdir(exist_ok=True)
        project = uuid.uuid4().hex
        with self.condition, self.db:
            self.db.execute("INSERT INTO projects VALUES (?,?,?)", (project, name.strip(), str(directory)))
            self.db.executemany("INSERT INTO roles(project,seq,identity,control,target,name) "
                                "VALUES (?,?,?,?,?,?)",
                                [(project, i, *role) for i, role in enumerate(roles, 1)])
        return project

    def project(self, pid):
        if self.db:
            row = self.db.execute("SELECT * FROM projects WHERE id=?", (pid,)).fetchone()
            if row:
                return row
        raise StudioError("当前数据目录中找不到该项目，请返回项目列表。")

    def role(self, pid, rid):
        self.project(pid)
        row = self.db.execute("SELECT * FROM roles WHERE project=? AND id=?", (pid, rid)).fetchone()
        if not row:
            raise StudioError("找不到该角色。")
        return row

    def snapshot(self, pid):
        with self.condition:
            project = dict(self.project(pid))
            roles = [dict(r) for r in self.db.execute("SELECT * FROM roles WHERE project=? ORDER BY seq", (pid,))]
            jobs = self.db.execute("SELECT role,running FROM jobs ORDER BY running DESC,rank")
            queue = {}
            pos = 0
            for job in jobs:
                if not job["running"]:
                    pos += 1
                queue[job["role"]] = (bool(job["running"]), pos)
            takes = self.db.execute("SELECT t.id,t.role,t.control,t.target,m.source AS trimmed_from "
                                    "FROM takes t JOIN roles r ON t.role=r.id LEFT JOIN trims m ON m.result=t.id "
                                    "WHERE r.project=? ORDER BY t.id DESC", (pid,))
            history = {}
            for take in takes:
                history.setdefault(take["role"], []).append(dict(take))
            for role in roles:
                role["running"], role["position"] = queue.get(role["id"], (False, 0))
                role["takes"] = history.get(role["id"], [])
            return dict(**project, roles=roles)

    def edit(self, pid, rid, values):
        with self.condition, self.db:
            row = self.role(pid, rid)
            if row["revision"] != values.revision:
                raise StudioError("该角色已在其他窗口修改。请刷新查看最新内容。")
            self.db.execute("UPDATE roles SET control=?,target=?,name=?,revision=revision+1 WHERE id=?",
                            (values.control, values.target, values.name, rid))
            return values.revision + 1

    def enqueue(self, pid, rid=None):
        with self.condition, self.db:
            self.project(pid)
            if rid is None:
                rows = self.db.execute("SELECT * FROM roles WHERE project=? AND "
                                       "NOT EXISTS(SELECT 1 FROM takes WHERE role=roles.id) ORDER BY seq",
                                       (pid,)).fetchall()
            else:
                rows = [self.role(pid, rid)]
            rank = self.db.execute("SELECT COALESCE(MAX(rank),0) FROM jobs").fetchone()[0]
            count = 0
            for row in rows:
                if not row["control"].strip() or not row["target"].strip():
                    raise StudioError(f"请补全第 {row['seq']} 个角色的声音描述和台词。")
                rank += 1
                new = self.db.execute("INSERT OR IGNORE INTO jobs(role,rank,control,target) VALUES(?,?,?,?)",
                                      (row["id"], rank, row["control"], row["target"]))
                count += new.rowcount
                self.db.execute("UPDATE roles SET error='' WHERE id=?", (row["id"],))
            self.condition.notify()
            return count

    def change_queue(self, pid, rid, action):
        with self.condition, self.db:
            self.role(pid, rid)
            if action == "cancel":
                changed = self.db.execute("DELETE FROM jobs WHERE role=? AND running=0", (rid,)).rowcount
            else:
                changed = self.db.execute("UPDATE jobs SET rank=(SELECT MIN(rank)-1 FROM jobs) "
                                          "WHERE role=? AND running=0", (rid,)).rowcount
            if not changed:
                raise StudioError("这条任务已离开等待队列。")

    def _work(self):
        while True:
            with self.condition:
                job = self.db.execute("SELECT j.*,p.output,r.identity FROM jobs j JOIN roles r ON r.id=j.role "
                                      "JOIN projects p ON p.id=r.project ORDER BY rank LIMIT 1").fetchone()
                if not job:
                    self.condition.wait()
                    continue
                with self.db:
                    self.db.execute("UPDATE jobs SET running=1 WHERE role=?", (job["role"],))
            try:
                sr, audio = self.generate(job["identity"], job["control"], job["target"])
                directory = Path(job["output"]) / "临时音色"
                directory.mkdir(parents=True, exist_ok=True)
                number = max((int(p.stem) for p in directory.glob("*.wav") if p.stem.isascii()
                              and p.stem.isdecimal() and len(p.stem) <= 18), default=0) + 1
                while True:
                    file = directory / f"{number:06d}.wav"
                    try:
                        stream = file.open("xb")
                        break
                    except FileExistsError:
                        number += 1
                try:
                    with stream:
                        sf.write(stream, audio, sr, format="WAV", subtype="PCM_16")
                except Exception:
                    file.unlink(missing_ok=True)
                    raise
                with self.condition, self.db:
                    self.db.execute("INSERT INTO takes(role,file,control,target) VALUES(?,?,?,?)",
                                    (job["role"], file.name, job["control"], job["target"]))
                    self.db.execute("DELETE FROM jobs WHERE role=?", (job["role"],))
            except Exception as exc:
                LOG.exception("生成音色失败")
                with self.condition, self.db:
                    self.db.execute("UPDATE roles SET error=? WHERE id=?", (str(exc) or type(exc).__name__,job["role"]))
                    self.db.execute("DELETE FROM jobs WHERE role=?", (job["role"],))

    def audio(self, pid, rid, take):
        with self.condition:
            project = self.project(pid)
            row = self.db.execute("SELECT file FROM takes t JOIN roles r ON t.role=r.id "
                                  "WHERE t.id=? AND r.id=? AND r.project=?", (take, rid, pid)).fetchone()
            if not row:
                raise StudioError("找不到这次试音。")
            path = Path(project["output"]) / "临时音色" / row[0]
            if not path.is_file():
                raise StudioError("这份临时音频已被移动或删除，请重新生成。")
            return path

    def trim(self, pid, rid, take, first, last):
        with self.condition:
            source = self.audio(pid, rid, take)
            previous = self.db.execute("SELECT result,file FROM trims JOIN takes ON takes.id=result "
                                       "WHERE source=? AND first=? AND last=?",
                                       (take,first,last)).fetchone()
            if previous and (source.parent / previous["file"]).is_file():
                return previous[0]
            output = source.with_name(f"trim-{uuid.uuid4().hex}.wav")
            try:
                with sf.SoundFile(source) as audio:
                    if not 0 <= first < last <= audio.frames:
                        raise StudioError("请选择有效的保留区间。")
                    if first == 0 and last == audio.frames:
                        return take
                    audio.seek(first)
                    remaining = last - first
                    with sf.SoundFile(output, mode="x", samplerate=audio.samplerate, channels=audio.channels,
                                      subtype=audio.subtype, format="WAV") as clip:
                        while remaining:
                            block = audio.read(min(remaining, 65536), dtype="float64")
                            if len(block) == 0:
                                raise StudioError("原音频不完整。")
                            clip.write(block)
                            remaining -= len(block)
                with self.db:
                    if previous:
                        self.db.execute("UPDATE takes SET file=? WHERE id=?", (output.name,previous["result"]))
                        return previous["result"]
                    result = self.db.execute("INSERT INTO takes(role,file,control,target) "
                                             "SELECT role,?,control,target FROM takes WHERE id=?",
                                             (output.name,take)).lastrowid
                    self.db.execute("INSERT INTO trims VALUES(?,?,?,?)", (take,first,last,result))
                return result
            except Exception:
                output.unlink(missing_ok=True)
                raise

    def save(self, pid, rid, take, replace):
        with self.condition, self.db:
            role = self.role(pid, rid)
            name = role["name"]
            check_name(name)
            others = self.db.execute("SELECT name FROM roles WHERE project=? AND id<>?", (pid, rid))
            if any(filename_key(row[0]) == filename_key(name) for row in others):
                raise StudioError("项目内有重名角色，请先修改导出名。")
            source = self.audio(pid, rid, take)
            dest = source.parent.parent / "保存音色" / (name + ".wav")
            dest.parent.mkdir(exist_ok=True)
            owned = role["saved_name"] == name and role["saved_take"] is not None
            if dest.exists() and not owned:
                raise StudioError("保存目录中已有同名文件，请更改导出名。")
            if dest.exists() and role["saved_take"] == take and owned:
                return dict(file=str(dest))
            if dest.exists() and not replace:
                return dict(confirm=True, file=str(dest))
            tmp = dest.with_name(f".{uuid.uuid4().hex}.tmp")
            try:
                shutil.copyfile(source, tmp)
                if owned and replace:
                    tmp.replace(dest)
                else:
                    tmp.rename(dest)  # On Windows this never overwrites an existing file.
            finally:
                tmp.unlink(missing_ok=True)
            self.db.execute("UPDATE roles SET saved_take=?,saved_name=? WHERE id=?", (take,name,rid))
            return dict(file=str(dest))
