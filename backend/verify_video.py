"""Run manually with python -m backend.verify_video. Two synthetic video sources in an isolated database."""
import tempfile
import sys
import subprocess
import time
from pathlib import Path
import uvicorn
from . import camera, database
from .media import RUNTIME, media
from .main import app


def dynamic_input(exe, codec, opts):
    # Alternate actual SPS dimensions mid-stream without closing the RTSP publisher.
    tmp = database.DB_PATH.parent
    lines = []
    for i, size in enumerate(("1280x720", "960x540")):
        clip = tmp / f"part{i}.ts"
        subprocess.run(
            [
                str(exe),
                "-nostdin",
                "-loglevel",
                "error",
                "-f",
                "lavfi",
                "-i",
                f"testsrc2=size={size}:rate=25",
                "-t",
                "12",
                "-c:v",
                codec,
                "-preset",
                "ultrafast",
                "-tune",
                "zerolatency",
                "-g",
                "25",
                "-pix_fmt",
                "yuv420p",
                *opts,
                "-f",
                "mpegts",
                str(clip),
            ],
            check=True,
        )
        lines.append(f"file '{clip.name}'")
    playlist = tmp / "list.txt"
    playlist.write_text("\n".join(lines * 60), "utf8")
    return ["-f", "concat", "-safe", "0", "-i", str(playlist), "-c:v", "copy"]


def demo():
    media.ensure()
    original = media.add
    sources = {}
    exe = next((RUNTIME / "python/imageio_ffmpeg/binaries").glob("ffmpeg*.exe"))
    for slot, codec, res in [(1, "libx264", "1920x1080"), (2, "libx265", "1280x720")]:
        source = f"compat-fixture{slot}"
        original(source, {})
        url = media.rtsp + "/" + source
        opts = (
            ["-profile:v", "baseline"]
            if slot == 1
            else ["-x265-params", "pools=3:frame-threads=2:log-level=error"]
        )
        args = [
            "-f",
            "lavfi",
            "-i",
            f"testsrc2=size={res}:rate=25",
            "-c:v",
            codec,
            "-preset",
            "ultrafast",
            "-tune",
            "zerolatency",
            "-g",
            "25",
            "-pix_fmt",
            "yuv420p",
            *opts,
        ]
        if slot == 2 and "--dynamic" in sys.argv:
            args = dynamic_input(exe, codec, opts)
        proc = media._spawn(
            [
                str(exe),
                "-nostdin",
                "-loglevel",
                "error",
                "-re",
                *args,
                "-f",
                "rtsp",
                "-rtsp_transport",
                "tcp",
                url,
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        for _ in range(50):
            if media.info(source).get("online"):
                break
            time.sleep(0.1)
        else:
            raise RuntimeError("测试信号启动失败")
        sources[str(slot)] = url
        with database.connection(True) as c:
            c.execute(
                "INSERT INTO cameras VALUES (?,?,?,?,?)",
                (slot, f"192.168.0.{slot}", 554, 101, "测试信号"),
            )

    def local_only(name, config):
        if "source" in config and name.startswith("cam-"):
            ip = config["source"].split("@")[-1].split(":")[0]
            config["source"] = sources[ip.split(".")[-1]]
        original(name, config)

    media.add = local_only
    with database.connection() as c:
        for cfg in camera.configs(c):
            camera.devices[cfg["slot"]].connect(cfg, "test", "test")
    time.sleep(2)
    if "--compat" in sys.argv:
        camera.devices[2].compat = True

    @app.middleware("http")
    async def count_whep(request, call_next):
        if request.url.path.endswith("/whep"):
            print("WHEP", request.url.path, flush=True)
        return await call_next(request)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        database.DB_PATH = Path(tmp) / "demo.db"
        database.init_db()
        try:
            demo()
            uvicorn.run(app, host="127.0.0.1", port=5192, access_log=False)
        finally:
            media.close()
