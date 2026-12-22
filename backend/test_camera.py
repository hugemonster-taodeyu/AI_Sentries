import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from time import monotonic
import httpx
from fastapi.testclient import TestClient
from . import camera, database, accounts
from .main import app
from .media import Media


class AccountTest(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(database, "DB_PATH", Path(tmp) / "accounts.db"))
        self.cam = camera.Camera()
        self.enterContext(
            patch.object(camera, "devices", {1: self.cam, 2: camera.Camera()})
        )
        self.api = self.enterContext(TestClient(app, headers={"X-Sentries": "local"}))
        self.path = "/api/cameras/1"
        self.cfg = dict(host="192.168.1.10", port=554, channel=101)
        self.assertEqual(self.api.put(self.path, json=self.cfg).status_code, 200)

    def test_remember_and_forget(self):
        config = {**self.cfg, "slot": 1}
        accounts.save(config, "demo-user", "fake-secret", lambda: True)
        database.init_db()
        with database.connection() as c:
            data = c.execute("SELECT payload FROM camera_accounts").fetchone()[0]
            self.assertNotIn(b"fake-secret", data)
            self.assertNotIn(b"demo-user", data)
            self.assertEqual(accounts.load(c, config), ["demo-user", "fake-secret"])
            self.assertIsNone(accounts.load(c, {**config, "port": 4554}))
        state = self.api.get("/api/state")
        self.assertTrue(state.json()["cameras"][0]["saved"])
        self.assertNotIn("fake-secret", state.text)
        self.assertNotIn("demo-user", state.text)
        self.cfg["channel"] = 102
        self.api.put(self.path, json=self.cfg)
        login = {**self.cfg, "use_saved": True}
        with patch.object(self.cam, "connect") as connect:
            self.assertEqual(
                self.api.post(self.path + "/connect", json=login).status_code, 200
            )
            self.assertEqual(connect.call_args.args[1:], ("demo-user", "fake-secret"))
        self.assertEqual(self.api.delete(self.path + "/account").status_code, 200)
        self.assertEqual(
            self.api.post(self.path + "/connect", json=login).status_code, 409
        )
        accounts.save(config, "test", "test", lambda: True)
        self.api.put(self.path, json={**self.cfg, "host": "192.168.1.11"})
        self.assertFalse(self.api.get("/api/state").json()["cameras"][0]["saved"])

    def test_offline_and_expired_session(self):
        self.assertEqual(
            self.api.post(
                self.path + "/whep", json={"stream": "old", "sdp": "v=0"}
            ).status_code,
            409,
        )
        self.cam.state = "在线"
        self.cam.name = "new"
        self.cam.last_frame = monotonic()
        self.assertEqual(self.api.post(self.path + "/playing/old").status_code, 409)
        self.assertFalse(self.cam.playing())
        self.assertEqual(self.api.post(self.path + "/playing/new").status_code, 200)
        self.assertTrue(self.cam.playing())
        self.cam.disconnect()
        self.assertFalse(self.cam.playing())
        self.assertEqual(self.api.post(self.path + "/playing/new").status_code, 409)

    def test_opt_in_and_source(self):
        cfg = {**self.cfg, "slot": 1}
        for remember in (False, True):
            with patch("backend.camera.media") as m:
                m.ensure.return_value = 1
                m.auth_errors = set()
                m.info.return_value = {
                    "online": True,
                    "inboundBytes": 128,
                    "tracks2": [
                        {"codec": "H264", "codecProps": {"width": 3840, "height": 2160}}
                    ],
                }
                self.cam.stop.clear()
                self.cam.remember = remember
                with patch.object(self.cam.stop, "wait", return_value=True):
                    self.cam._run(self.cam.stop, cfg, "u", "test@abc")
                self.assertIn("test%40abc", m.add.call_args.args[1]["source"])
                self.assertEqual(
                    self.api.get("/api/state").json()["cameras"][0]["saved"], remember
                )

    def test_auto_restart_pause_and_forget(self):
        config = {**self.cfg, "slot": 1}
        endpoint = self.path + "/startup"
        pref = {"enabled": True, "host": config["host"], "port": config["port"]}
        self.assertEqual(self.api.put(endpoint, json=pref).status_code, 409)
        accounts.save(config, "test", "local", lambda: True)
        with patch.object(self.cam, "connect") as connect:
            camera.restore()
            connect.assert_not_called()
            self.assertEqual(self.api.put(endpoint, json=pref).status_code, 200)
            database.init_db()
            camera.restore()
            self.assertTrue(connect.call_args.kwargs["restoring"])
            connect.reset_mock()
            self.cam.disconnect()  # Service shutdown is not an operator pause.
            camera.restore()
            connect.assert_called_once()
            connect.reset_mock()
            self.api.post(self.path + "/disconnect")
            camera.restore()
            connect.assert_not_called()
            self.assertTrue(self.api.get("/api/state").json()["cameras"][0]["paused"])
            accounts.resumed(1, lambda: False)
            camera.restore()
            connect.assert_not_called()
            accounts.resumed(1, lambda: True)
            camera.restore()
            connect.assert_called_once()
            connect.reset_mock()
            self.api.put(endpoint, json={**pref, "enabled": False})
            camera.restore()
            connect.assert_not_called()
            self.api.put(endpoint, json=pref)
            self.api.delete(self.path + "/account")
            camera.restore()
            connect.assert_not_called()
            self.assertFalse(
                self.api.get("/api/state").json()["cameras"][0]["auto_connect"]
            )

    def test_credential_failure_isolated(self):
        cfg = {**self.cfg, "slot": 1}
        accounts.save(cfg, "u", "p", lambda: True, True)
        cfg2 = {**self.cfg, "host": "192.168.1.20"}
        self.api.put("/api/cameras/2", json=cfg2)
        accounts.save({**cfg2, "slot": 2}, "u", "p", lambda: True, True)
        with database.connection(True) as c:
            c.execute(
                "UPDATE camera_accounts SET payload=? WHERE slot=1", (b"invalid",)
            )
        with patch.object(camera.devices[2], "connect") as connect:
            camera.restore()
            connect.assert_called_once()
        self.assertIn("解密", self.cam.warning)
        self.assertEqual(self.cam.status()["state"], "连接失败")

    def test_saved_auto_enabled_only_after_frames(self):
        cfg = {**self.cfg, "slot": 1}
        with patch("backend.camera.media") as m:
            m.ensure.return_value = 1
            m.auth_errors = set()
            m.info.return_value = {}
            self.cam.stop.clear()
            self.cam.remember = True
            with patch.object(self.cam.stop, "wait", return_value=True):
                self.cam._run(self.cam.stop, cfg, "u", "test", auto=True)
            self.assertFalse(self.api.get("/api/state").json()["cameras"][0]["saved"])
            m.info.return_value = {
                "online": True,
                "inboundBytes": 128,
                "tracks2": [
                    {"codec": "H265", "codecProps": {"width": 2560, "height": 1440}}
                ],
            }
            with patch.object(self.cam.stop, "wait", return_value=True):
                self.cam._run(self.cam.stop, cfg, "u", "test", auto=True)
            self.assertTrue(
                self.api.get("/api/state").json()["cameras"][0]["auto_connect"]
            )

    def test_compat_size_keeps_aspect_and_never_upscales(self):
        self.assertEqual(camera.preview_size("3840 × 2160"), "1920 × 1080")
        self.assertEqual(camera.preview_size("2560 × 1920"), "1440 × 1080")
        self.assertEqual(camera.preview_size("960 × 540"), "960 × 540")
        self.assertEqual(camera.preview_size(""), "")

    def test_format_debounce(self):
        change = camera.FormatChange()
        self.assertFalse(change.restart_needed("A", "A", 1))
        self.assertFalse(change.restart_needed("B", "A", 2))
        self.assertFalse(change.restart_needed("B", "B", 3))
        self.assertFalse(change.restart_needed("C", "B", 4))
        self.assertTrue(change.restart_needed("C", "B", 6.1))
        self.assertFalse(change.restart_needed("C", "B", 7))
        self.assertTrue(change.restart_needed("C", "B", 20))
        self.assertFalse(change.restart_needed("C", "B", 40))
        self.assertFalse(change.restart_needed("C", "C", 41))
        self.assertFalse(change.restart_needed("D", "C", 42))
        self.assertTrue(change.restart_needed("D", "C", 45))


class MediaTest(unittest.TestCase):
    def test_private_local_service(self):
        service = Media()
        self.addCleanup(service.close)
        epoch = service.ensure()
        self.assertEqual(epoch, service.ensure())
        with httpx.Client(trust_env=False) as c:
            self.assertEqual(
                c.get(service.api + "/v3/config/paths/list").status_code, 401
            )
        service.add("check", {})
        self.assertFalse(service.info("check")["online"])
        service.remove("check")
        self.assertFalse(service.info("check"))
        proc = service.process
        service.close()
        self.assertIsNotNone(proc.poll())
