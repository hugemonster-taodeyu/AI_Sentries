from pathlib import Path
import sys
import threading
import webbrowser
import urllib.request
import json
import time
import uvicorn
import hashlib
import win32api
import win32event
import win32con
import pywintypes

ROOT=Path(__file__).resolve().parent
EVENT="Local\\AI-Sentries-"+hashlib.sha256(str(ROOT).casefold().encode()).hexdigest()[:24]

def stop():
    try:
        signal=win32event.OpenEvent(win32con.EVENT_MODIFY_STATE,False,EVENT)
        done=win32event.OpenEvent(win32con.SYNCHRONIZE,False,EVENT+"-done")
    except pywintypes.error as exc:
        if exc.winerror!=2: raise
        if available():sys.exit("端口上有旧服务，请在原启动窗口按 Ctrl+C。")
        print("系统未运行")
        return
    win32event.SetEvent(signal)
    if win32event.WaitForSingleObject(done,20000)!=win32event.WAIT_OBJECT_0:
        sys.exit("系统仍在关闭，请检查启动窗口。")
    print("系统已关闭")

def serve():
    signal=win32event.CreateEvent(None,True,False,EVENT)
    if win32api.GetLastError()==183:return
    done=win32event.CreateEvent(None,True,False,EVENT+"-done")
    server=uvicorn.Server(uvicorn.Config("backend.main:app",host="127.0.0.1",port=5188,access_log=False,timeout_graceful_shutdown=5))
    def listen():
        win32event.WaitForSingleObject(signal,win32event.INFINITE)
        server.should_exit=True
    threading.Thread(target=listen,daemon=True).start()
    try:
        server.run()
    finally:
        win32event.SetEvent(done)


URL = "http://127.0.0.1:5188/"


def available():
    try:
        with urllib.request.urlopen(URL + "api/state", timeout=1) as response:
            return "cameras" in json.load(response)
    except (OSError, ValueError):
        return False


def open_when_ready():
    for _ in range(50):
        if available():
            webbrowser.open(URL)
            return
        time.sleep(0.2)


if __name__ == "__main__":
    if "--stop" in sys.argv:
        stop()
        sys.exit(0)
    if not (Path(__file__).parent / "frontend/dist/index.html").exists():
        sys.exit("请先在 frontend 目录运行 npm run build")
    show = "--no-browser" not in sys.argv
    if available():
        if show:
            webbrowser.open(URL)
    else:
        if show:
            threading.Thread(target=open_when_ready, daemon=True).start()
        serve()
