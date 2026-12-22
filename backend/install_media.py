"""Install pinned upstream binaries into the project, never into PATH."""
from pathlib import Path
import hashlib
import io
import subprocess
import sys
import urllib.request
import zipfile

RUNTIME = Path(__file__).resolve().parent.parent / "runtime"
VERSION = "v1.22.1"
SHA = "6e089bab90e6bc95ac1493665935c27c6f0c317df085785f14ed704c366b80a2"

if __name__ == "__main__":
    dest = RUNTIME / "mediamtx"
    if not (dest/"mediamtx.exe").exists():
        url = f"https://github.com/bluenviron/mediamtx/releases/download/{VERSION}/mediamtx_{VERSION}_windows_amd64.zip"
        with urllib.request.urlopen(url, timeout=90) as response:
            data=response.read()
        if hashlib.sha256(data).hexdigest()!=SHA:
            sys.exit("MediaMTX 校验失败")
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            z.extractall(dest, members=["mediamtx.exe","LICENSE","mediamtx.yml"])
    if not list((RUNTIME/"python/imageio_ffmpeg/binaries").glob("ffmpeg*.exe")):
        subprocess.check_call([sys.executable,"-m","pip","install","--target",str(RUNTIME/"python"),"--no-deps","imageio-ffmpeg==0.6.0"])
    subprocess.check_call([str(dest/"mediamtx.exe"),"--version"])
