"""Private MediaMTX instance. Camera passwords only enter the in-memory path API."""
import os
import secrets
import socket
import subprocess
import threading
import time
from pathlib import Path

import httpx
import win32api
import win32con
import win32job

BASE = Path(__file__).resolve().parent
RUNTIME = BASE.parent / "runtime"
LOCAL = "127.0.0.1"


def port(kind=socket.SOCK_STREAM):
    with socket.socket(socket.AF_INET, kind) as sock:
        sock.bind((LOCAL, 0))
        return sock.getsockname()[1]


class Media:
    def __init__(self):
        self.lock = threading.RLock()
        self.process = None
        self.job = None
        self.auth_errors = set()
        self.epoch = 0
        self.client = None

    def _spawn(self, args, **opts):
        proc = subprocess.Popen(
            args,
            creationflags=subprocess.CREATE_NO_WINDOW,
            stdin=subprocess.DEVNULL,
            **opts,
        )
        try:
            handle = win32api.OpenProcess(
                win32con.PROCESS_SET_QUOTA | win32con.PROCESS_TERMINATE, False, proc.pid
            )
            try:
                win32job.AssignProcessToJobObject(self.job, handle)
            finally:
                handle.Close()
        except Exception:
            proc.kill()
            proc.wait()
            raise
        return proc

    def ensure(self):
        with self.lock:
            if self.process and self.process.poll() is None:
                return self.epoch
            self.close()
            self.job = win32job.CreateJobObject(
                None, "Sentries-" + secrets.token_hex(16)
            )
            info = win32job.QueryInformationJobObject(
                self.job, win32job.JobObjectExtendedLimitInformation
            )
            info["BasicLimitInformation"][
                "LimitFlags"
            ] |= win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            win32job.SetInformationJobObject(
                self.job, win32job.JobObjectExtendedLimitInformation, info
            )
            self.key = secrets.token_hex(24)
            self.relay = secrets.token_hex(24)
            self.api = f"http://{LOCAL}:{port()}"
            self.whep = f"http://{LOCAL}:{port()}"
            self.rtsp = f"rtsp://relay:{self.relay}@{LOCAL}:{port()}"
            env = {k: v for k, v in os.environ.items() if not k.startswith("MTX_")}
            env.update(
                MTX_AUTHINTERNALUSERS_0_PASS=self.key,
                MTX_AUTHINTERNALUSERS_1_PASS=self.relay,
                MTX_APIADDRESS=self.api[7:],
                MTX_WEBRTCADDRESS=self.whep[7:],
                MTX_RTSPADDRESS=self.rtsp.split("@")[1],
                MTX_WEBRTCLOCALUDPADDRESS=f"{LOCAL}:{port(socket.SOCK_DGRAM)}",
            )
            self.client = httpx.Client(
                auth=("controller", self.key), trust_env=False, timeout=2.0
            )
            self.auth_errors = set()
            self.process = self._spawn(
                [str(RUNTIME / "mediamtx/mediamtx.exe"), str(BASE / "mediamtx.yml")],
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
            )
            threading.Thread(
                target=self._drain,
                args=(self.process.stdout, self.auth_errors),
                daemon=True,
            ).start()
            for _ in range(60):
                if self.process.poll() is not None:
                    break
                try:
                    if self.client.get(self.api + "/v3/info", timeout=0.3).is_success:
                        self.epoch += 1
                        return self.epoch
                except httpx.HTTPError:
                    pass
                time.sleep(0.05)
            self.close()
            raise RuntimeError("MediaMTX 启动失败")

    @staticmethod
    def _drain(pipe, errors):
        # Never write upstream errors or URLs into logs. Stop bad credentials before automatic retries.
        import re

        with pipe:
            for line in pipe:
                if re.search(
                    rb"401 Unauthorized|403 Forbidden|bad status code: (401|403)",
                    line,
                    re.I,
                ):
                    errors.update(
                        m.decode() for m in re.findall(rb"cam-[0-9a-f]{16}", line)
                    )

    def close(self):
        with self.lock:
            if self.job:
                self.job.Close()
                self.job = None
            if self.process:
                self.process.wait(timeout=3)
                self.process = None
            if self.client:
                self.client.close()
                self.client = None

    def add(self, name, config):
        r = self.client.post(self.api + "/v3/config/paths/add/" + name, json=config)
        r.raise_for_status()

    def remove(self, name):
        try:
            if self.client and self.process and self.process.poll() is None:
                r = self.client.delete(self.api + "/v3/config/paths/delete/" + name)
                return r.is_success or r.status_code == 404
            return True
        except (httpx.HTTPError, RuntimeError, AttributeError):
            return False
        finally:
            self.auth_errors.discard(name)

    def info(self, name):
        r = self.client.get(self.api + "/v3/paths/get/" + name)
        if r.status_code == 404:
            return {}
        r.raise_for_status()
        return r.json()

    def transcode(self, source, target, size, hardware=True):
        # A bounded keyframe burst matters for local WebRTC too.
        exe = next((RUNTIME / "python/imageio_ffmpeg/binaries").glob("ffmpeg*.exe"))
        args = [
            str(exe),
            "-nostdin",
            "-loglevel",
            "error",
            "-rtsp_transport",
            "tcp",
            "-timeout",
            "10000000",
            "-analyzeduration",
            "1000000",
            "-probesize",
            "4000000",
        ]
        if hardware:
            args += ["-hwaccel", "cuda", "-hwaccel_output_format", "cuda"]
        else:
            args += ["-threads", "4"]
        args += ["-i", self.rtsp + "/" + source, "-map", "0:v:0", "-an"]
        dims = size.replace(" × ", ":")
        if hardware:
            args += [
                "-vf",
                "scale_cuda=" + dims + ":format=nv12",
                "-c:v",
                "h264_nvenc",
                "-preset",
                "p3",
                "-tune",
                "ull",
                "-rc",
                "cbr",
                "-zerolatency",
                "1",
                "-forced-idr",
                "1",
            ]
        else:
            args += [
                "-vf",
                "scale=" + dims + ":flags=fast_bilinear,format=yuv420p",
                "-c:v",
                "libx264",
                "-preset",
                "ultrafast",
                "-tune",
                "zerolatency",
                "-threads",
                "4",
            ]
        args += [
            "-profile:v",
            "baseline",
            "-bf",
            "0",
            "-g",
            "20",
            "-b:v",
            "6M",
            "-maxrate",
            "6M",
            "-bufsize",
            "2M",
            "-fps_mode",
            "passthrough",
            "-f",
            "rtsp",
            "-rtsp_transport",
            "tcp",
            self.rtsp + "/" + target,
        ]
        with self.lock:
            return self._spawn(
                args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
            )


media = Media()
