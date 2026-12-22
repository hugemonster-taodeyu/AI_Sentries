import tempfile
from pathlib import Path
from time import monotonic
from unittest import TestCase
from unittest.mock import patch

from fastapi.testclient import TestClient
from . import database, camera
from .main import app


class ServiceTests(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(patch.object(database, "DB_PATH", Path(tmp.name) / "test.db"))
        self.enterContext(
            patch.object(camera, "devices", {i: camera.Camera() for i in (1, 2)})
        )
        self.client = self.enterContext(
            TestClient(app, headers={"X-Sentries": "local"})
        )

    def state(self):
        r = self.client.get("/api/state")
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def create_task(self):
        c = self.client
        for i, role in enumerate(["操作人", "监护人"], 1):
            p = dict(
                name="test" + str(i),
                code=str(i) * 9,
                type="白名单",
                role=role,
                enabled=True,
            )
            self.assertEqual(c.post("/api/people", json=p).status_code, 200)
            self.assertEqual(c.post("/api/people", json=p).status_code, 409)
        task = dict(object="obj", equipment="item", station="site", operator=1, guard=2)
        res = c.post("/api/tasks", json=task)
        self.assertEqual(res.status_code, 200, res.text)
        self.assertEqual(c.post("/api/tasks", json=task).status_code, 409)
        return "/api/tasks/" + res.json()["id"]

    def test_empty(self):
        s = self.state()
        self.assertEqual([s[k] for k in ["alarms", "tasks", "people"]], [[], [], []])
        self.assertEqual([c["state"] for c in s["cameras"]], ["未配置", "未配置"])
        self.assertEqual(self.client.post("/api/cameras/1/playing/expired").status_code, 409)

    def test_pending_restart_cancel(self):
        path = self.create_task()
        database.init_db()
        t = self.state()["tasks"][0]
        self.assertIsNone(t["step"])
        self.assertIsNone(t["started_at"])
        self.assertEqual(
            self.client.post(
                path + "/action", json=dict(action="开始", step=None)
            ).status_code,
            409,
        )
        self.assertEqual(
            self.client.post(
                path + "/action", json=dict(action="确认", step=0)
            ).status_code,
            409,
        )
        self.assertEqual(
            self.client.post(
                path + "/action", json=dict(action="取消", step=None)
            ).status_code,
            200,
        )
        t = self.state()["tasks"][0]
        self.assertEqual(t["status"], "已取消")
        self.assertEqual(t["times"], [])

    def test_config(self):
        c = self.client
        config = dict(host="192.168.1.35", port=554, channel=101, name="")
        self.assertEqual(c.put("/api/cameras/1", json=config).status_code, 200)
        self.assertEqual(c.put("/api/cameras/2", json=config).status_code, 409)
        self.assertEqual(
            c.put("/api/cameras/2", json={**config, "host": "bad"}).status_code, 422
        )
        self.assertEqual(self.state()["cameras"][0]["state"], "未连接")
        r = c.post("/api/cameras/1/connect", json=dict(password="never-return"))
        self.assertNotIn("never-return", r.text)

    def test_manual_steps_and_signal_loss(self):
        path = self.create_task()

        def act(action, step):
            return self.client.post(
                path + "/action", json=dict(action=action, step=step)
            ).status_code

        for i, cam in camera.devices.items():
            self.client.put(
                "/api/cameras/" + str(i),
                json=dict(host=f"192.168.1.{i}", port=554, channel=101),
            )
            cam.state = "在线"
            cam.name = "test" + str(i)
            cam.last_frame = monotonic()
            if i == 1:
                self.assertEqual(act("开始", None), 409)
        self.assertEqual(act("开始", None), 409)
        for i in (1,2):
            self.assertEqual(self.client.post(f"/api/cameras/{i}/playing/test{i}").status_code,200)
        self.assertEqual(act("开始", None), 200)
        self.assertEqual(act("确认", 0), 200)
        self.assertEqual(act("确认", 0), 409)
        cam.last_frame -= 10
        self.assertEqual(self.state()["cameras"][1]["state"], "信号中断")
        self.assertEqual(self.client.post("/api/cameras/2/playing/expired").status_code, 409)
        self.assertEqual(act("确认", 1), 409)
        self.assertEqual(self.state()["tasks"][0]["step"], 1)
        self.assertEqual(
            self.client.post(
                path + "/alarms",
                json=dict(step=1, title="test", level="一般", detail="test"),
            ).status_code,
            200,
        )
        self.assertEqual(
            self.client.post(
                "/api/alarms/1/review", json=dict(status="已复核", note="test")
            ).status_code,
            200,
        )
        cam.last_frame = monotonic()
        cam.last_display -= 10
        self.assertEqual(act("确认",1),409)
        cam.last_display = monotonic()
        for step in range(1, 7):
            self.assertEqual(act("确认", step), 200)
        s = self.state()
        self.assertEqual(s["tasks"][0]["status"], "已完成")
        self.assertEqual(len(s["tasks"][0]["times"]), 7)
        self.assertEqual(s["tasks"][0]["count"], 1)
        self.assertEqual(s["alarms"][0]["status"], "已复核")
