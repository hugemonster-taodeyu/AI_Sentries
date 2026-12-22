"""Continuous, per-camera recording from the private MediaMTX relay."""
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
from datetime import datetime, date, timedelta
from pathlib import Path

import win32api
import win32file
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from . import database, camera, fragments
from .media import media, RUNTIME

router = APIRouter(prefix="/api/recording")
RESERVE = 2 * 1024**3
SEGMENT_SEC = 24 * 60 * 60
STAMP = "%Y%m%d-%H%M%S-%f"
FILE_PATTERN = re.compile(r"^\d{8}-\d{6}-\d{6}\.mp4$")
EXE = next((RUNTIME / "python/imageio_ffmpeg/binaries").glob("ffmpeg*.exe"), None)


def config(db):
    row = db.execute("SELECT root,enabled FROM recording_config WHERE id=1").fetchone()
    return (
        dict(root=row[0], enabled=bool(row[1]))
        if row
        else dict(root=str(database.DB_PATH.parent / "history"), enabled=False)
    )


def local_path(value):
    text = value.strip().replace("/", "\\")
    if (
        not re.match(r"^[A-Za-z]:\\", text)
        or any(c in text[2:] for c in '<>:"|?*%\0')
        or any(
            p.endswith((" ", ".")) or Path(p).is_reserved()
            for p in Path(text).parts[1:]
        )
    ):
        raise HTTPException(422, "请选择有效的本地文件夹，请勿使用网络路径、上级路径或 % 符号")
    try:
        path = Path(text)
        for part in [*reversed(path.parents), path]:
            if win32file.GetDriveType(str(part.anchor)) not in (2, 3) or (
                part.exists() and part.lstat().st_file_attributes & 0x400
            ):
                raise HTTPException(422, "请使用本地磁盘的实际目录")
        return path.resolve()
    except (ValueError, OSError, RuntimeError):
        raise HTTPException(422, "目录不可访问，请检查盘符和读写权限")


def validate(value, enabled):
    path = local_path(value)
    if len(str(path)) > 170:
        raise HTTPException(422, "路径过长，请使用较短的文件夹路径")
    try:
        path.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryFile(dir=path) as f:
            f.write(b"1")
            f.flush()
        if enabled and shutil.disk_usage(path).free < RESERVE:
            raise HTTPException(409, "剩余空间不足 2 GiB，请更换存储位置")
    except (ValueError, OSError):
        raise HTTPException(422, "无法创建或写入该文件夹，请检查路径和权限")
    return path


class Preference(BaseModel):
    root: str
    enabled: bool


@router.put("")
def save(body: Preference):
    with database.connection() as c:
        previous = config(c)
    # A removed disk must not prevent the operator from switching off.
    if not body.enabled and body.root == previous["root"]:
        root = body.root
    else:
        root = str(validate(body.root, body.enabled))
    with database.connection(True) as c:
        c.execute(
            "INSERT OR REPLACE INTO recording_config VALUES(1,?,?)",
            (body.enabled, root),
        )
    recorder.wake.set()


class Folder(BaseModel):
    path: str = ""


@router.post("/folders")
def folders(body: Folder):
    if not body.path:
        drives = [
            x
            for x in win32api.GetLogicalDriveStrings().split("\0")
            if x and win32file.GetDriveType(x) in (2, 3)
        ]
        return dict(path="", parent="", folders=drives)
    path = local_path(body.path)
    try:
        names = []
        for f in path.iterdir():
            try:
                if f.is_dir() and not f.lstat().st_file_attributes & (0x400 | 2 | 4):
                    names.append(f.name)
            except OSError:
                continue
        return dict(
            path=str(path),
            parent=str(path.parent) if path.parent != path else "",
            folders=sorted(names, key=str.casefold),
        )
    except OSError:
        raise HTTPException(422, "目录不存在或不可访问，请从磁盘重新选择")


def probe(path):
    """Read metadata from a closed fMP4, including a recoverable crash tail."""
    idx = fragments.inspect(path)
    if idx.windows:
        return idx.ms(idx.end), idx.codec, idx.fps
    if idx.track and not idx.invalid:
        return None
    if not EXE:
        raise RuntimeError("missing ffmpeg")
    result = subprocess.run(
        [
            str(EXE),
            "-nostdin",
            "-hide_banner",
            "-protocol_whitelist",
            "file",
            "-f",
            "mov",
            "-i",
            str(path),
        ],
        capture_output=True,
        creationflags=subprocess.CREATE_NO_WINDOW,
        timeout=8,
    )
    meta = result.stderr.decode("utf-8", "replace")
    duration = re.search(r"Duration: (\d+):(\d+):([\d.]+)", meta)
    video = re.search(r"Video: (\w+)", meta)
    fps = re.search(r"([\d.]+) fps", meta)
    if not duration or not video:
        return None
    h, m, s = map(float, duration.groups())
    ms = round((h * 3600 + m * 60 + s) * 1000)
    if ms <= 0:
        return None
    return ms, video[1], float(fps[1]) if fps else 0


def save_index(run, f, meta, size):
    start = int(datetime.strptime(f.stem, STAMP).timestamp() * 1000)
    duration, codec, fps = meta
    with database.connection(True) as db:
        db.execute(
            """INSERT INTO recording_segments
            (run,file,start_ms,end_ms,codec,size,fps) VALUES(?,?,?,?,?,?,?)
            ON CONFLICT(run,file) DO UPDATE SET end_ms=excluded.end_ms, size=excluded.size, fps=excluded.fps""",
            (run, f.name, start, start + duration, codec, size, fps),
        )


def index(run, folder, active=False, known=None):
    folder = Path(folder)
    if not folder.is_dir():
        if not active and folder.parent.is_dir():
            with database.connection(True) as db:
                db.execute("UPDATE recording_runs SET closed=1 WHERE id=?", (run,))
        return None
    # Directory entries on Windows include attributes. Only stat/probe new files.
    with os.scandir(folder) as entries:
        files = sorted(
            folder / f.name
            for f in entries
            if (known is None or f.name not in known)
            and FILE_PATTERN.fullmatch(f.name)
            and f.is_file(follow_symlinks=False)
        )
    if known is None:
        known = set()
    # At startup include previously indexed open files: a crash can leave a valid tail.
    for f in files[:-1] if active else files:
        meta = probe(f)
        if meta:
            save_index(run, f, meta, f.stat().st_size)
        elif active:
            raise RuntimeError("unreadable recording")
        known.add(f.name)
    if not active:
        with database.connection(True) as db:
            db.execute("UPDATE recording_runs SET closed=1 WHERE id=?", (run,))
    return files[-1] if files else None


class Run:
    def __init__(self, slot, key):
        root, source, epoch, codec, size, day = key
        self.key = key
        self.id = f"CAM-{slot:02}-{day}-{uuid.uuid4().hex[:12]}"
        self.folder = Path(root) / self.id
        self.known = set()
        self.last_size = None
        self.last_file = None
        self.change = time.monotonic()
        self.live = self.has_video = False
        self.next_check = self.next_publish = 0
        with database.connection(True) as c:
            c.execute(
                "INSERT INTO recording_runs(id,slot,folder) VALUES(?,?,?)",
                (self.id, slot, str(self.folder)),
            )
        try:
            # Separate local path: changing storage never restarts the live pull.
            media.add(
                self.id,
                dict(
                    source=media.rtsp + "/" + source,
                    rtspTransport="tcp",
                    record=True,
                    recordPath=Path(root).as_posix().rstrip("/")
                    + "/%path/%Y%m%d-%H%M%S-%f",
                    recordFormat="fmp4",
                    recordPartDuration="1s",
                    recordSegmentDuration=f"{SEGMENT_SEC}s",
                    recordDeleteAfter="0s",
                ),
            )
        except Exception:
            media.remove(self.id)
            raise

    def check(self):
        now = time.monotonic()
        if now < self.next_check:
            return
        self.next_check = now + 1
        # As long as the current file grows we need no directory scan.
        last = self.last_file
        size = last.stat().st_size if last and last.is_file() else 0
        if not size or self.last_size == (last.name, size):
            last = self.last_file = index(self.id, self.folder, True, self.known)
            size = last.stat().st_size if last else 0
        if size:
            current = (last.name, size)
            if current != self.last_size:
                self.live = True
                self.change = now
                self.last_size = current
                if now >= self.next_publish:
                    idx = fragments.inspect(last)
                    if idx.windows:
                        self.has_video = True
                        save_index(
                            self.id,
                            last,
                            (idx.ms(idx.end), idx.codec, idx.fps),
                            idx.pos,
                        )
                    self.next_publish = now + 4
        if now - self.change > 12:
            raise RuntimeError("no new media")
        if now - self.change > 4:
            self.live = False

    def finish(self):
        if media.remove(self.id) is False:
            return False
        index(self.id, self.folder, False, self.known)
        return True


class Recorder:
    def __init__(self):
        self.wake = threading.Event()
        self.done = threading.Event()
        self.thread = None
        self.runs = {}
        self.stopping = {}
        self.previous_day = {}
        self.snapshot = {}
        self.retry = {}

    def status(self, db):
        cfg = config(db)
        return {**cfg, "active": [], "warning": "", "free": None, **self.snapshot}

    def start(self):
        self.snapshot = {}
        self.done.clear()
        self.retry.clear()
        self.thread = threading.Thread(target=self._loop, name="recording", daemon=True)
        self.thread.start()

    def stop(self):
        self.done.set()
        self.wake.set()
        global _cache
        self.thread.join(timeout=12)
        if _cache is not None:
            _cache.cleanup()
            _cache = None

    def _recover(self):
        with database.connection() as db:
            pending = db.execute(
                "SELECT id,folder FROM recording_runs WHERE closed=0"
            ).fetchall()
        for row in pending:
            if self.done.is_set():
                return
            try:
                index(*row)
            except Exception:
                continue

    def _loop(self):
        try:
            self._recover()
            while not self.done.is_set():
                self.wake.clear()
                try:
                    with database.connection() as c:
                        cfg = config(c)
                    self.tick(**cfg)
                except Exception:
                    self.snapshot = dict(warning="录像服务异常，请检查存储路径")
                self.wake.wait(0.55)
        finally:
            for run in [
                *self.runs.values(),
                *self.stopping.values(),
                *self.previous_day.values(),
            ]:
                try:
                    run.finish()
                except Exception:
                    pass
            self.runs.clear()
            self.stopping.clear()
            self.previous_day.clear()
            self.snapshot = {}

    def tick(self, root, enabled):
        warnings = []
        free = None
        try:
            path = Path(root)
            if path.is_dir():
                free = shutil.disk_usage(path).free
            elif not enabled:
                free = shutil.disk_usage(path.anchor).free
        except OSError:
            pass
        if enabled and (free is None or free < RESERVE):
            warnings.append("录像目录不可访问" if free is None else "剩余不足 2 GiB，录像已暂停")
        for slot, device in camera.devices.items():
            with device.lock:
                src = device.raw_stream
                key = (
                    root,
                    src,
                    media.epoch,
                    device.source_codec,
                    device.source_resolution,
                    date.today().isoformat(),
                )
            if not enabled or not src or free is None or free < RESERVE:
                key = None
            run = self.runs.get(slot)
            # Keep yesterday's writer until the new file contains a full video fragment.
            carry = self.previous_day.get(slot)
            if carry and (
                not key or carry.key[:-1] != key[:-1] or (run and run.has_video)
            ):
                try:
                    if carry.finish():
                        self.previous_day.pop(slot)
                    else:
                        warnings.append(f"CAM-0{slot} 正在结束跨日录像")
                except Exception:
                    self.previous_day.pop(slot, None)
                    warnings.append(f"CAM-0{slot} 前一天的录像索引待恢复")
            if (
                run
                and key
                and run.key != key
                and run.key[:-1] == key[:-1]
                and slot not in self.previous_day
            ):
                self.previous_day[slot] = self.runs.pop(slot)
                run = None
            try:
                if run and run.key != key:
                    self.stopping[slot] = self.runs.pop(slot)
                    run = None
                if slot in self.stopping:
                    closing = self.stopping.pop(slot)
                    if not closing.finish():
                        self.stopping[slot] = closing
                        warnings.append(f"CAM-0{slot} 正在重试停止录像")
                        continue
                if key:
                    if not run:
                        if self.retry.get(slot, 0) > time.monotonic():
                            warnings.append(f"CAM-0{slot} 等待重试")
                            continue
                        run = self.runs[slot] = Run(slot, key)
                    run.check()
            except Exception:
                broken = self.runs.pop(slot, None)
                if broken:
                    self.stopping[slot] = broken
                self.retry[slot] = time.monotonic() + 6
                warnings.append(f"CAM-0{slot} 录像异常，请检查磁盘与码流")
        self.snapshot = dict(
            active=sorted(
                {
                    i
                    for pool in (self.runs, self.previous_day)
                    for i, r in pool.items()
                    if r.live
                }
            ),
            warning="，".join(warnings),
            free=free,
        )


recorder = Recorder()


def segment_file(folder, name):
    if not FILE_PATTERN.fullmatch(name):
        return None
    f = Path(folder) / name
    try:
        if f.is_file() and not f.is_symlink():
            return f
    except OSError:
        pass
    return None


@router.get("/timeline")
def timeline(day: date):
    if not 1971 <= day.year <= 9998:
        raise HTTPException(422, "录像日期超出可查询范围")
    start = int(datetime.combine(day, datetime.min.time()).timestamp() * 1000)
    end = int(
        datetime.combine(day + timedelta(days=1), datetime.min.time()).timestamp()
        * 1000
    )
    with database.connection() as db:
        rows = db.execute(
            """SELECT s.id,slot,folder,file,start_ms,end_ms,codec,fps FROM recording_segments s
        JOIN recording_runs r ON r.id=s.run WHERE start_ms<? AND end_ms>? ORDER BY start_ms""",
            (end, start),
        ).fetchall()
        latest = db.execute("SELECT max(end_ms) FROM recording_segments").fetchone()[0]
    segments = []
    for row in rows:
        path = segment_file(row["folder"], row["file"])
        try:
            idx = fragments.inspect(path) if path else None
        except OSError:
            path = idx = None
        entry = dict(
            id=row["id"],
            slot=row["slot"],
            start=row["start_ms"],
            end=row["end_ms"],
            codec=row["codec"],
            fps=row["fps"],
            missing=not path,
        )
        if idx and idx.windows:
            for w in idx.windows:
                a = row["start_ms"] + idx.ms(w.offset)
                b = row["start_ms"] + idx.ms(w.until)
                if b > start and a < end:
                    segments.append(
                        {
                            **entry,
                            "start": a,
                            "end": b,
                            "offset": w.offset,
                            "until": w.until,
                        }
                    )
        else:
            segments.append(entry)
    segments.sort(key=lambda e: e["start"])
    valid = [s for s in segments if not s["missing"]]
    if valid and latest and start <= latest - 1 < end:
        last = max(valid, key=lambda e: e["end"])
        latest = max(last["start"], last["end"] - 10000)
    elif latest:
        latest -= 1
    return dict(start=start, end=end, latest=latest, segments=segments)


_cache_lock = threading.Lock()
_cache = None
_convert_locks = [threading.Lock(), threading.Lock()]


def render(idx, original, window, until, tmp, compat):
    """Feed a bounded, complete range to FFmpeg. Never convert a whole day."""
    if (
        window.stop - window.pos > 512 * 1024**2
        or until - window.offset > idx.scale * 180
    ):
        raise HTTPException(422, "录像关键帧间隔过长，可下载原片查看")
    with original.open("rb") as src, tempfile.TemporaryFile(dir=tmp.parent) as feed:
        feed.write(src.read(idx.header))
        src.seek(window.pos)
        left = window.stop - window.pos
        while left:
            data = src.read(min(left, 1024 * 1024))
            if not data:
                raise OSError("incomplete fragment")
            feed.write(data)
            left -= len(data)
        for hw in [True, False] if compat else [False]:
            feed.seek(0)
            args = [
                str(EXE),
                "-nostdin",
                "-y",
                "-loglevel",
                "error",
                "-copyts",
                "-protocol_whitelist",
                "pipe",
            ]
            if hw:
                args += ["-hwaccel", "cuda", "-hwaccel_output_format", "cuda"]
            args += [
                "-f",
                "mov",
                "-i",
                "pipe:0",
                "-ss",
                f"{window.offset/idx.scale:.8f}",
                "-t",
                str((until - window.offset) / idx.scale),
                "-map",
                "0:v:0",
                "-map",
                "0:a:0?",
            ]
            if not compat:
                args += ["-c:v", "copy"]
                if idx.codec == "hevc":
                    args += ["-tag:v", "hvc1"]
            elif hw:
                args += [
                    "-vf",
                    "scale_cuda=w=min(1920\\,iw):h=-2:format=nv12",
                    "-c:v",
                    "h264_nvenc",
                    "-preset",
                    "p3",
                    "-b:v",
                    "7M",
                    "-bf",
                    "0",
                ]
            else:
                args += [
                    "-vf",
                    "scale=w=min(1920\\,iw):h=-2:flags=fast_bilinear",
                    "-c:v",
                    "libx264",
                    "-threads",
                    "4",
                    "-preset",
                    "ultrafast",
                    "-pix_fmt",
                    "yuv420p",
                    "-crf",
                    "19",
                ]
            args += ["-c:a", "aac", "-ar", "48000", "-movflags", "+faststart", str(tmp)]
            result = subprocess.run(
                args,
                stdin=feed,
                timeout=110,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            if result.returncode == 0 and tmp.stat().st_size > 512:
                return
    raise HTTPException(422, "此录像无法解码")


def playback(row, original, offset, until, compat):
    global _cache
    with _convert_locks[row["slot"] - 1]:
        idx = fragments.inspect(original)
        window = next((w for w in idx.windows if w.offset == offset), None)
        if window is None or not window.offset < until <= window.until:
            raise HTTPException(404, "录像时间范围已变化，请刷新")
        with _cache_lock:
            if _cache is None:
                _cache = tempfile.TemporaryDirectory(
                    prefix="sentries-player-", ignore_cleanup_errors=True
                )
            cache = Path(_cache.name)
        out = (
            cache
            / f"{row['slot']}-{row['run']}-{row['id']}-{offset}-{until}-{int(compat)}.mp4"
        )
        if out.is_file():
            return out
        if not EXE or shutil.disk_usage(cache).free < RESERVE:
            raise HTTPException(503, "回放需要 FFmpeg 及足够的临时磁盘空间")
        tmp = out.with_suffix(".partial.mp4")
        try:
            render(idx, original, window, until, tmp, compat)
            tmp.replace(out)
            others = sorted(
                cache.glob(f"{row['slot']}-*.mp4"),
                key=lambda f: f.stat().st_mtime,
                reverse=True,
            )
            for f in others[3:]:
                try:
                    f.unlink()
                except OSError:
                    pass
            return out
        except (OSError, subprocess.SubprocessError):
            raise HTTPException(422, "此录像无法解码")
        finally:
            tmp.unlink(missing_ok=True)


@router.get("/segments/{segment_id}")
def video(
    segment_id: int,
    compat: bool = False,
    download: bool = False,
    offset: int | None = None,
    until: int | None = None,
):
    with database.connection() as db:
        row = db.execute(
            """SELECT s.*,slot,folder FROM recording_segments s
          JOIN recording_runs r ON r.id=s.run WHERE s.id=?""",
            (segment_id,),
        ).fetchone()
    original = segment_file(row["folder"], row["file"]) if row else None
    if not original:
        raise HTTPException(404, "录像文件已移走或不可用")
    path = original
    if not download and (offset is not None or compat):
        if offset is None:
            idx = fragments.inspect(original)
            if not idx.windows:
                raise HTTPException(422, "原片没有可播放的视频帧")
            offset, until = idx.windows[0].offset, idx.windows[0].until
        if until is None:
            raise HTTPException(422, "缺少时间范围")
        path = playback(row, original, offset, until, compat)
    return FileResponse(
        path,
        media_type="video/mp4",
        filename=f"CAM-0{row['slot']}-{original.name}" if download else None,
    )
