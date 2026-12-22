"""Per-camera acquisition survives navigation. Preview conversion is isolated by slot."""
import secrets
import threading
import time
from urllib.parse import quote

import httpx

from . import accounts, database
from .media import media

FRAME_TTL = 3.0
BACKOFF = (2, 5, 10, 30)
VIDEO_CODECS = {"H264", "H265", "VP8", "VP9", "AV1", "M-JPEG", "MPEG-4 Video"}


def video_track(info):
    for track in info.get("tracks2") or []:
        if track["codec"] in VIDEO_CODECS:
            props = track.get("codecProps") or {}
            width, height = props.get("width"), props.get("height")
            return track["codec"], f"{width} × {height}" if width and height else ""
    return "", ""


def preview_size(raw_size):
    # Only the compatibility encoder scales. Recording always reads the original.
    if not raw_size:
        return ""
    w, h = map(int, raw_size.split(" × "))
    factor = min(1, 1920 / w, 1080 / h)
    return f"{max(2,int(w*factor)//2*2)} × {max(2,int(h*factor)//2*2)}"


class FormatChange:
    """Allow an in-band format change to settle before replacing a stuck encoder."""

    def __init__(self):
        self.expected = ""
        self.since = None
        self.attempts = 0

    def restart_needed(self, source, output, now):
        if not source:
            return False
        if self.expected != source:
            self.expected = source
            self.since = None
            self.attempts = 0
        if output == source:
            self.since = None
            self.attempts = 0
            return False
        if self.since is None:
            self.since = now
        if self.attempts >= 2 or now - self.since < (
            2 if output and not self.attempts else 12
        ):
            return False
        self.since = now
        self.attempts += 1
        return True


def kill_encoder(proc):
    if proc and proc.poll() is None:
        proc.kill()
        proc.wait(timeout=3)


class Camera:
    def __init__(self):
        self.lock = threading.RLock()
        self.worker = None
        self.stop = threading.Event()
        self.disconnect()

    def status(self):
        with self.lock:
            state = self.state
            if state == "在线" and time.monotonic() - self.last_frame >= FRAME_TTL:
                state = "信号中断"
            return dict(
                state=state,
                resolution=self.resolution if state == "在线" else "",
                stream=self.name if state == "在线" else "",
                codec=self.codec,
                compat=self.compat,
                hardware=self.hardware,
                source_resolution=self.source_resolution,
                source_codec=self.source_codec,
                warning=self.warning,
                format_pending=self.format_pending,
            )

    def playing(self):
        with self.lock:
            return (
                self.status()["state"] == "在线"
                and not self.format_pending
                and time.monotonic() - self.last_display < FRAME_TTL
            )

    def disconnect(self):
        with self.lock:
            self.stop.set()
            self.raw_stream = ""
            self.state = "未连接"
            self.name = self.codec = self.resolution = self.warning = ""
            self.source_resolution = self.source_codec = ""
            self.last_frame = self.last_display = 0
            self.remember = self.compat = self.format_pending = self.hardware = False

    def connect(
        self,
        config,
        user,
        password,
        remember=False,
        *,
        auto=False,
        resume=False,
        restoring=False,
    ):
        with self.lock:
            self.disconnect()
            self.stop = threading.Event()
            self.remember = remember
            self.state = "连接中"
            self.worker = threading.Thread(
                target=self._run,
                args=(self.stop, config, user, password, auto, resume, restoring),
                daemon=True,
            )
            self.worker.start()

    def _run(
        self, stop, cfg, user, password, auto=False, resume=False, restoring=False
    ):
        auth = quote(user, safe="") + ":" + quote(password, safe="")
        url = f"rtsp://{auth}@{cfg['host']}:{cfg['port']}/Streaming/Channels/{cfg['channel']}"
        source = "cam-" + secrets.token_hex(8)
        target = None
        hardware = True
        encoder = None
        encoder_size = ""
        launched = 0
        epoch = 0
        seen = False
        clock = time.monotonic
        started = clock()
        prev = None
        retries = 0
        missing_since = None
        change = FormatChange()
        failure = "请检查机位地址、RTSP 端口及设备账号。"
        try:
            while not stop.is_set():
                try:
                    current = media.ensure()
                    if current != epoch:
                        media.add(source, dict(source=url, rtspTransport="tcp"))
                        epoch = current
                        prev = target = encoder = None
                        change = FormatChange()
                    if source in media.auth_errors:
                        failure = "设备拒绝登录，请检查账号、密码和预览权限。"
                        if restoring or resume:
                            with database.connection(True) as db:
                                if not stop.is_set():
                                    accounts.pause(db, cfg["slot"])
                        break
                    if not seen and not restoring and clock() - started > 10:
                        break
                    # MediaMTX owns retries for an unavailable physical source.
                    # Never create a second RTSP pull while it is reconnecting.
                    raw = media.info(source)
                    # A missing path is different from an offline camera. Restore a lost
                    # MediaMTX configuration without disturbing ordinary RTSP retries.
                    if not raw:
                        missing_since = missing_since or clock()
                        if clock() - missing_since > 5:
                            if media.remove(source):
                                kill_encoder(encoder)
                                if target:
                                    media.remove(target)
                                epoch = 0
                                missing_since = None
                                continue
                    else:
                        missing_since = None
                    raw_codec, raw_size = video_track(raw)
                    path = source
                    info = raw
                    expected = preview_size(raw_size) if self.compat else raw_size
                    with self.lock:
                        if stop.is_set():
                            return
                        self.raw_stream = (
                            source if raw.get("online") and raw_codec else ""
                        )
                        if self.raw_stream:
                            self.source_resolution, self.source_codec = (
                                raw_size,
                                raw_codec,
                            )
                    if self.compat:
                        if encoder and expected and encoder_size != expected:
                            kill_encoder(encoder)
                            media.remove(target)
                            encoder = target = prev = None
                        if not target:
                            new_target = "compat-" + secrets.token_hex(8)
                            media.add(new_target, {})
                            target = new_target
                        info = media.info(target)
                        stalled = (
                            encoder
                            and clock() - max(launched, self.last_frame) > 12
                            and raw.get("online")
                        )
                        if encoder and (encoder.poll() is not None or stalled):
                            kill_encoder(encoder)
                            if hardware and (stalled or clock() - launched < 15):
                                hardware = False
                            media.remove(target)
                            encoder = target = prev = None
                            if stop.wait(0.6 if not hardware else 1):
                                return
                            continue
                        if not encoder and raw.get("online") and expected:
                            encoder = media.transcode(
                                source, target, expected, hardware
                            )
                            encoder_size = expected
                            launched = clock()
                            with self.lock:
                                self.hardware = hardware
                        path = target
                    codec, size = video_track(info)
                    now = clock()
                    changed = bool(
                        self.compat
                        and raw_size
                        and expected != size
                        and (size or self.format_pending)
                    )
                    if (
                        self.compat
                        and raw.get("online")
                        and change.restart_needed(expected, size, now)
                    ):
                        with self.lock:
                            if stop.is_set():
                                return
                            self.format_pending = True
                            self.state = "重连中"
                            self.last_display = 0
                        kill_encoder(encoder)
                        media.remove(target)
                        encoder = target = prev = None
                        continue
                    marker = (path, info.get("onlineTime"), info.get("inboundBytes"))
                    first = False
                    with self.lock:
                        if stop.is_set():
                            return
                        self.format_pending = changed
                        if changed and change.attempts >= 2:
                            self.warning = "转码分辨率未能同步，请重新连接本机位。"
                        elif not changed and self.warning.startswith("转码分辨率"):
                            self.warning = ""
                        if (
                            raw.get("online")
                            and info.get("online")
                            and codec
                            and marker[2]
                            and marker != prev
                        ):
                            if (
                                path != self.name
                                or self.state != "在线"
                                or self.resolution != size
                                or changed
                            ):
                                self.last_display = 0
                            self.name = path
                            self.codec = codec
                            self.state = "在线"
                            self.resolution = size
                            self.last_frame = now
                            prev = marker
                            first = not seen
                            seen = True
                        elif now - (self.last_frame or started) > FRAME_TTL:
                            self.state = "重连中"
                            self.last_display = 0
                    if first:
                        try:
                            if self.remember:
                                accounts.save(
                                    cfg,
                                    user,
                                    password,
                                    lambda: not stop.is_set() and self.remember,
                                    auto,
                                )
                            elif resume:
                                accounts.resumed(cfg["slot"], lambda: not stop.is_set())
                        except Exception:
                            with self.lock:
                                if not stop.is_set():
                                    self.warning = "无法保存账号或连接偏好，请检查 Windows 用户和数据库。"
                    retries = 0
                except (httpx.HTTPError, RuntimeError, AttributeError):
                    if not seen and not restoring and clock() - started > 10:
                        failure = "媒体服务无法连接，请检查本机 MediaMTX。"
                        break
                    with self.lock:
                        if stop.is_set():
                            return
                        self.state = "重连中"
                        self.last_display = 0
                    if stop.wait(BACKOFF[min(retries, len(BACKOFF) - 1)]):
                        return
                    retries += 1
                    continue
                if stop.wait(0.55):
                    return
        except Exception:
            failure = "媒体服务异常，请检查 MediaMTX 和 FFmpeg 安装。"
        finally:
            with self.lock:
                if not stop.is_set():
                    self.raw_stream = ""
                    self.state = "连接失败"
                    self.last_display = 0
                    self.warning = failure
            kill_encoder(encoder)
            if target:
                media.remove(target)
            media.remove(source)


devices = {1: Camera(), 2: Camera()}


def configs(db):
    stored = {r["slot"]: dict(r) for r in db.execute("SELECT * FROM cameras")}
    return [
        stored.get(i, dict(slot=i, host="", port=554, channel=101, name=""))
        for i in devices
    ]


def preferences(db):
    return {
        r["slot"]: dict(
            saved=True, auto_connect=bool(r["enabled"]), paused=bool(r["paused"])
        )
        for r in db.execute(
            """SELECT slot,enabled,paused FROM camera_accounts
                                    LEFT JOIN camera_startup USING(slot)"""
        )
    }


def restore():
    with database.connection() as db:
        prefs = preferences(db)
        for cfg in configs(db):
            slot = cfg["slot"]
            pref = prefs.get(slot)
            if (
                not cfg["host"]
                or not pref
                or not pref["auto_connect"]
                or pref["paused"]
            ):
                continue
            pair = accounts.load(db, cfg)
            if pair:
                devices[slot].connect(cfg, *pair, restoring=True)
            else:
                devices[slot].state = "连接失败"
                devices[slot].warning = "无法解密账号，请在当前 Windows 用户下重新保存。"


def statuses(db):
    prefs = preferences(db)
    result = []
    for cfg in configs(db):
        info = devices[cfg["slot"]].status()
        if not cfg["host"]:
            info["state"] = "未配置"
        pref = prefs.get(
            cfg["slot"], dict(saved=False, auto_connect=False, paused=False)
        )
        result.append({**cfg, **info, **pref})
    return result
