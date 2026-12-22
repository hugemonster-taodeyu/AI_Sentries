import json
import sqlite3
from contextlib import asynccontextmanager
from datetime import date, datetime
from ipaddress import IPv4Address, IPv4Network
from pathlib import Path
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, SecretStr, StringConstraints
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import camera, accounts, database as db
from .media import media
from . import recordings
import httpx
import time
from uuid import UUID
from urllib.parse import urlsplit


def now():
    return datetime.now().isoformat(" ", timespec="seconds")


@asynccontextmanager
async def lifespan(app):
    db.init_db()
    camera.restore()
    recordings.recorder.start()
    yield
    recordings.recorder.stop()
    for device in camera.devices.values():
        device.disconnect()
    for device in camera.devices.values():
        if device.worker:
            device.worker.join(timeout=4)
    media.close()


app = FastAPI(title="AI 哨兵", lifespan=lifespan, docs_url=None, redoc_url=None)
app.include_router(recordings.router)
app.add_middleware(
    TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"]
)


@app.middleware("http")
async def local(request: Request, call_next):
    if request.url.path.startswith("/api/"):
        origin = request.headers.get("origin")
        if origin and origin != "http://" + request.headers["host"]:
            return Response(status_code=403)
        if request.method != "GET" and request.headers.get("x-sentries") != "local":
            return Response(status_code=403)
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["Cross-Origin-Resource-Policy"] = "same-origin"
    response.headers["X-Frame-Options"] = "DENY"
    return response


@app.exception_handler(RequestValidationError)
async def invalid(request, exc):
    return JSONResponse({"detail": "请核对必填项、数字范围和字段格式"}, status_code=422)


@app.exception_handler(sqlite3.IntegrityError)
async def duplicate(request, exc):
    return JSONResponse({"detail": "记录冲突，请核对工号及当前任务状态"}, status_code=409)


Text = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)
]


class Form(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Person(Form):
    name: Text
    code: str = Field(pattern=r"^[0-9]{9}$")
    type: Literal["白名单", "黑名单"]
    role: Literal["操作人", "监护人"]
    expiry: str = ""
    badge: str = Field(default="", max_length=64)
    enabled: bool
    reason: str = Field(default="", max_length=200)


class Settings(Form):
    voice: bool = False
    volume: int = Field(default=80, ge=0, le=100)
    location: str = Field(default="", max_length=60)
    flow: Text = "变压器检测"


class Device(Form):
    host: str = ""
    port: int = Field(ge=1, le=65535)
    channel: Literal[101, 102]
    name: str = Field(default="", max_length=40)


class Login(BaseModel):
    user: Text | None = None
    password: SecretStr | None = Field(default=None, min_length=1, max_length=128)
    remember: bool = False
    use_saved: bool = False
    auto_connect: bool = False
    host: Text
    port: int
    channel: int


class Task(Form):
    object: Text
    equipment: Text
    station: Text
    operator: int
    guard: int


class Action(Form):
    action: Literal["开始", "确认", "取消", "终止"]
    step: int | None


class Alarm(Form):
    step: int
    title: Text
    level: Literal["一般", "重要", "严重"]
    detail: str = Field(min_length=1, max_length=1500)


class Review(Form):
    status: Literal["整改中", "误报关闭", "已复核"]
    note: str = Field(min_length=1, max_length=1500)


def settings(conn):
    return Settings(
        **{
            r["key"]: json.loads(r["value"])
            for r in conn.execute("SELECT * FROM settings")
        }
    )


@app.get("/api/state")
def state():
    with db.connection() as c:
        tasks, alarms = db.records(c)
        return dict(
            people=db.people(c),
            settings=settings(c),
            tasks=tasks,
            alarms=alarms,
            cameras=camera.statuses(c),
            recording=recordings.recorder.status(c),
            today=date.today().isoformat(),
        )


@app.put("/api/settings")
def save(config: Settings):
    with db.connection(True) as c:
        c.executemany(
            "INSERT OR REPLACE INTO settings VALUES (?,?)",
            [(k, json.dumps(v)) for k, v in config.model_dump().items()],
        )


@app.post("/api/people")
@app.put("/api/people/{person_id}")
def person(body: Person, person_id: int | None = None):
    if body.expiry:
        try:
            if date.fromisoformat(body.expiry).isoformat() != body.expiry:
                raise ValueError
        except ValueError:
            raise HTTPException(422, "资质日期无效")
    if body.type == "黑名单" and not body.reason:
        raise HTTPException(422, "请填写列入原因")
    fields = (
        body.name,
        body.code,
        body.type,
        body.role,
        body.expiry,
        body.badge,
        body.enabled,
        body.reason,
    )
    with db.connection(True) as c:
        if person_id is None:
            c.execute(
                """INSERT INTO people(name,employee_no,list_type,role,qualification_expiry,
                badge_no,enabled,reason) VALUES (?,?,?,?,?,?,?,?)""",
                fields,
            )
        else:
            if c.execute(
                "SELECT 1 FROM tasks WHERE ended_at IS NULL AND ? IN(operator_id,guard_id)",
                (person_id,),
            ).fetchone():
                raise HTTPException(409, "该人员已关联当前任务，请先结束或取消任务")
            if not c.execute(
                """UPDATE people SET name=?,employee_no=?,list_type=?,role=?,
                    qualification_expiry=?,badge_no=?,enabled=?,reason=? WHERE id=?""",
                fields + (person_id,),
            ).rowcount:
                raise HTTPException(404, "人员已不存在")


def device(slot):
    if slot not in camera.devices:
        raise HTTPException(404, "无此机位")
    return camera.devices[slot]


@app.put("/api/cameras/{slot}")
def configure(slot: int, body: Device):
    cam = device(slot)
    if body.host:
        try:
            ip = IPv4Address(body.host)
            if not any(
                ip in IPv4Network(n)
                for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
            ):
                raise ValueError
        except ValueError:
            raise HTTPException(422, "请输入内网 IPv4 地址")
    with db.connection(True) as c:
        if c.execute("SELECT 1 FROM tasks WHERE status='进行中'").fetchone():
            raise HTTPException(409, "任务进行中，不能更换机位")
        if (
            body.host
            and c.execute(
                "SELECT 1 FROM cameras WHERE slot!=? AND host=? AND port=?",
                (slot, body.host, body.port),
            ).fetchone()
        ):
            raise HTTPException(409, "该摄像机已配置在另一机位")
        prev = camera.configs(c)[slot - 1]
        if (prev["host"], prev["port"]) != (body.host, body.port):
            accounts.forget(c, slot)
        c.execute(
            """INSERT INTO cameras(slot,host,port,channel,name) VALUES (?,?,?,?,?)
                ON CONFLICT(slot) DO UPDATE SET host=excluded.host,port=excluded.port,
                channel=excluded.channel,name=excluded.name""",
            (slot, body.host, body.port, body.channel, body.name),
        )
        cam.disconnect()


@app.post("/api/cameras/{slot}/connect")
def connect(slot: int, login: Login):
    cam = device(slot)
    with db.connection(True) as c:
        cfg = camera.configs(c)[slot - 1]
        if not cfg["host"] or (cfg["host"], cfg["port"], cfg["channel"]) != (
            login.host,
            login.port,
            login.channel,
        ):
            raise HTTPException(409, "请先保存并核对摄像机地址")
        if cam.status()["state"] in ("连接中", "在线", "重连中", "信号中断"):
            raise HTTPException(409, "该机位已在使用")
        if login.use_saved:
            pair = accounts.load(c, cfg)
            if not pair:
                raise HTTPException(409, "本机无法读取已保存的账号，请忘记后重新输入")
            cam.connect(cfg, *pair, resume=True)
        else:
            if not login.user or not login.password:
                raise HTTPException(422, "请填写用户名和密码")
            if login.auto_connect and not login.remember:
                raise HTTPException(422, "请先勾选保存账号和密码")
            cam.connect(
                cfg,
                login.user,
                login.password.get_secret_value(),
                login.remember,
                auto=login.auto_connect,
            )


class Startup(Form):
    enabled: bool
    host: Text
    port: int


@app.put("/api/cameras/{slot}/startup")
def startup(slot: int, body: Startup):
    device(slot)
    with db.connection(True) as c:
        cfg = camera.configs(c)[slot - 1]
        if (cfg["host"], cfg["port"]) != (body.host, body.port):
            raise HTTPException(409, "地址已更换，请刷新设置")
        if not c.execute(
            "SELECT 1 FROM camera_accounts WHERE slot=?", (slot,)
        ).fetchone():
            raise HTTPException(409, "请先保存设备账号")
        if body.enabled and not accounts.load(c, cfg):
            raise HTTPException(409, "无法读取已保存的账号，请重新登录")
        accounts.set_startup(c, slot, body.enabled)


@app.delete("/api/cameras/{slot}/account")
def forget(slot: int):
    cam = device(slot)
    with db.connection(True) as c:
        with cam.lock:
            cam.remember = False
        accounts.forget(c, slot)


@app.post("/api/cameras/{slot}/disconnect")
def disconnect(slot: int):
    with db.connection(True) as c:
        device(slot).disconnect()
        accounts.pause(c, slot)


class Offer(Form):
    stream: Text
    sdp: str = Field(max_length=65536)
    fallback: bool = False
    model_config = ConfigDict(str_strip_whitespace=False)


@app.post("/api/cameras/{slot}/whep")
def offer(slot: int, body: Offer):
    cam = device(slot)
    with cam.lock:
        if cam.status()["stream"] != body.stream:
            raise HTTPException(409, "视频源已切换")
        if not cam.compat and (
            body.fallback
            or cam.codec not in ("H264", "H265", "AV1", "VP8", "VP9")
            or (cam.codec == "H265" and "H265/90000" not in body.sdp.upper())
        ):
            cam.compat = True
            cam.state = "重连中"
            cam.last_frame = cam.last_display = 0
            raise HTTPException(409, "正在切换兼容编码")
    try:
        r = media.client.post(
            f"{media.whep}/{body.stream}/whep",
            content=body.sdp.encode(),
            headers={"Content-Type": "application/sdp"},
            timeout=8,
        )
        if r.status_code != 201:
            raise HTTPException(502, "视频协商失败")
        session = UUID(urlsplit(r.headers["location"]).path.split("/")[-1])
        return {"sdp": r.text, "session": str(session)}
    except (httpx.HTTPError, ValueError, KeyError, AttributeError, RuntimeError):
        raise HTTPException(503, "视频协商暂时不可用")


@app.delete("/api/cameras/{slot}/whep/{stream}/{session}")
def end(
    slot: int,
    stream: Annotated[str, StringConstraints(pattern=r"^(cam|compat)-[a-f0-9]{16}$")],
    session: UUID,
):
    device(slot)
    try:
        if media.client:
            media.client.delete(f"{media.whep}/{stream}/whep/{session}")
    except (httpx.HTTPError, RuntimeError, AttributeError):
        pass


@app.post("/api/cameras/{slot}/playing/{stream}")
def playing(slot: int, stream: str):
    cam = device(slot)
    with cam.lock:
        if cam.status()["stream"] != stream:
            raise HTTPException(409, "画面已失效")
        cam.last_display = time.monotonic()


def eligible(c, person_id, role):
    p = c.execute(
        """SELECT * FROM people WHERE id=? AND enabled=1 AND list_type='白名单'
        AND role=? AND (qualification_expiry='' OR qualification_expiry>=date('now','localtime'))""",
        (person_id, role),
    ).fetchone()
    if not p:
        raise HTTPException(409, role + "未登记、未启用或资质已过期")
    return p["name"]


@app.post("/api/tasks")
def create(body: Task):
    with db.connection(True) as c:
        if c.execute("SELECT 1 FROM tasks WHERE ended_at IS NULL").fetchone():
            raise HTTPException(409, "请先处理当前任务")
        operator = eligible(c, body.operator, "操作人")
        guard = eligible(c, body.guard, "监护人")
        task_id = "JC-" + uuid4().hex[:10].upper()
        c.execute(
            """INSERT INTO tasks(id,object,equipment,station,flow,operator_id,guard_id,
            operator,guard,created_at,status) VALUES(?,?,?,?,?,?,?,?,?,?,'待开始')""",
            (
                task_id,
                body.object,
                body.equipment,
                body.station,
                settings(c).flow,
                body.operator,
                body.guard,
                operator,
                guard,
                now(),
            ),
        )
        return {"id": task_id}


def pending(c, task_id, step):
    task = c.execute(
        "SELECT * FROM tasks WHERE id=? AND ended_at IS NULL", (task_id,)
    ).fetchone()
    if not task or task["step"] != step:
        raise HTTPException(409, "任务状态已变化，请刷新后重试")
    return task


@app.post("/api/tasks/{task_id}/action")
def act(task_id: str, body: Action):
    with db.connection(True) as c:
        t = pending(c, task_id, body.step)
        if (body.step is None) != (body.action in ("开始", "取消")):
            raise HTTPException(409, "该操作与当前任务状态不符")
        stamp = now()
        if body.action in ("取消", "终止"):
            c.execute(
                "UPDATE tasks SET status=?,ended_at=? WHERE id=?",
                ("已" + body.action, stamp, task_id),
            )
            return
        if any(
            cam["state"] != "在线" or not device(cam["slot"]).playing()
            for cam in camera.statuses(c)
        ):
            raise HTTPException(409, "需两路摄像机均有实时画面，当前无法开始或推进工序")
        eligible(c, t["operator_id"], "操作人")
        eligible(c, t["guard_id"], "监护人")
        if body.action == "开始":
            c.execute(
                "UPDATE tasks SET status='进行中',started_at=?,step=0 WHERE id=?",
                (stamp, task_id),
            )
            return
        c.execute("INSERT INTO task_steps VALUES(?,?,?)", (task_id, body.step, stamp))
        if body.step == 6:
            c.execute(
                "UPDATE tasks SET status='已完成',ended_at=?,step=NULL WHERE id=?",
                (stamp, task_id),
            )
        else:
            c.execute("UPDATE tasks SET step=step+1 WHERE id=?", (task_id,))


@app.post("/api/tasks/{task_id}/alarms")
def record(task_id: str, body: Alarm):
    with db.connection(True) as c:
        pending(c, task_id, body.step)
        c.execute(
            """INSERT INTO alarms(task_id,time,step,title,detail,level) VALUES(?,?,?,?,?,?)""",
            (task_id, now(), body.step, body.title, body.detail, body.level),
        )


@app.post("/api/alarms/{alarm_id}/review")
def review(alarm_id: int, body: Review):
    with db.connection(True) as c:
        if not c.execute(
            "UPDATE alarms SET status=? WHERE id=?", (body.status, alarm_id)
        ).rowcount:
            raise HTTPException(404, "报警不存在")
        c.execute(
            "INSERT INTO alarm_reviews(alarm_id,status,note,reviewed_at) VALUES(?,?,?,?)",
            (alarm_id, body.status, body.note, now()),
        )


dist = Path(__file__).resolve().parents[1] / "frontend" / "dist"
if dist.is_dir():
    app.mount("/", StaticFiles(directory=dist, html=True), name="frontend")
