"""Recording tests use only temporary storage and synthetic sources."""
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch, Mock

from fastapi.testclient import TestClient
from . import camera, database, recordings as rec
from .main import app


class RecordingTests(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(database, "DB_PATH", self.root / "test.db"))
        self.enterContext(
            patch.object(camera, "devices", {i: camera.Camera() for i in (1, 2)})
        )
        database.init_db()

    def test_default_save_and_validation(self):
        with TestClient(app, headers={"X-Sentries": "local"}) as c:

            def status():
                return c.get("/api/state").json()["recording"]

            def update(path, on):
                return c.put(
                    "/api/recording", json=dict(root=str(path), enabled=on)
                ).status_code

            self.assertEqual(status()["root"], str(self.root / "history"))
            self.assertFalse(status()["enabled"])
            for value in (
                "",
                r"..\disk",
                r"\\server\share",
                str(self.root / r"..\outside"),
                str(self.root / "%path"),
            ):
                self.assertEqual(update(value, True), 422)
            for_save = self.root / "录像 测试"
            self.assertEqual(update(for_save, True), 200)
            self.assertTrue(for_save.is_dir())
            self.assertIn(
                for_save.name,
                c.post("/api/recording/folders", json={"path": str(self.root)}).json()[
                    "folders"
                ],
            )
            self.assertTrue(status()["enabled"])
            self.assertEqual(status()["active"], [])
            with patch.object(rec.shutil, "disk_usage", return_value=Mock(free=1024)):
                self.assertEqual(update(self.root, True), 409)
            self.assertEqual(status()["root"], str(for_save))
        with TestClient(app, headers={"X-Sentries": "local"}) as c:
            self.assertTrue(status()["enabled"])
            for_save.rmdir()
            self.assertEqual(update(for_save, False), 200)
            self.assertFalse(status()["enabled"])

    def test_independent_cameras_and_reserve(self):
        recorder = rec.Recorder()
        with patch.object(rec, "media") as relay:
            relay.rtsp = "rtsp://127.0.0.1"
            relay.epoch = 1
            for i, device in camera.devices.items():
                device.raw_stream = f"cam-{i}"

            def tick(on=True):
                recorder.tick(str(self.root), on)

            tick(False)
            relay.add.assert_not_called()
            tick()
            self.assertEqual(relay.add.call_count, 2)
            first, second = recorder.runs.values()
            for r in (first, second):
                r.folder.mkdir()
                (r.folder / "20261222-180000-000000.mp4").write_bytes(b"record")
                r.next_check = 0
            with patch.object(rec, "probe", return_value=(10000, "hevc", 25)):
                tick()
                self.assertEqual(recorder.snapshot["active"], [1, 2])
                camera.devices[1].disconnect()
                tick()
                self.assertEqual(recorder.snapshot["active"], [2])
                self.assertIs(recorder.runs[2], second)
                camera.devices[1].raw_stream = "cam-new"
                tick()
                self.assertEqual(relay.add.call_count, 3)
                with patch.object(
                    rec.shutil, "disk_usage", return_value=Mock(free=rec.RESERVE - 1)
                ):
                    tick()
                    self.assertFalse(recorder.runs)
                    self.assertIn("暂停", recorder.snapshot["warning"])
                tick()
                self.assertEqual(len(recorder.runs), 2)
                relay.remove.return_value = False
                tick(False)
                self.assertIn("重试", recorder.snapshot["warning"])
                relay.remove.return_value = True
                tick(False)
                self.assertFalse(recorder.stopping)
                self.assertFalse(recorder.runs)

    def test_midnight_tail_recovery_and_ranges(self):
        with database.connection(True) as c:
            c.execute(
                "INSERT INTO recording_runs(id,slot,folder) VALUES('one',1,?)",
                (str(self.root),),
            )
        first = self.root / "20261221-235955-000000.mp4"
        tail = self.root / "20261222-000005-000000.mp4"
        first.write_bytes(b"0123456789")
        tail.write_bytes(b"abcdefgh")
        (self.root / "unrelated.mp4").write_bytes(b"ignored")
        before = date(2026, 12, 21)
        after = date(2026, 12, 22)
        with patch.object(rec, "probe", return_value=(10000, "h264", 25)):
            known = set()
            self.assertEqual(rec.index("one", self.root, True, known), tail)
            self.assertEqual(len(rec.timeline(before)["segments"]), 1)
            self.assertEqual(len(rec.timeline(after)["segments"]), 1)
            rec.Recorder()._recover()
            rec.Recorder()._recover()
        rows = rec.timeline(after)["segments"]
        self.assertEqual(len(rows), 2)
        url = "/api/recording/segments/" + str(rows[0]["id"])
        with TestClient(app) as client:
            resp = client.get(url, headers={"Range": "bytes=1-3"})
            self.assertEqual(resp.status_code, 206)
            self.assertEqual(resp.content, b"123")
            first.unlink()
            self.assertTrue(rec.timeline(after)["segments"][0]["missing"])
            self.assertEqual(client.get(url).status_code, 404)
            self.assertEqual(
                client.get("/api/recording/segments/9876").status_code, 404
            )

    def test_day_change_overlaps_until_first_complete_video(self):
        recorder = rec.Recorder()
        camera.devices[1].raw_stream = "cam-one"
        with patch.object(rec, "media") as relay, patch.object(rec, "date") as today:
            relay.rtsp = "rtsp://127.0.0.1"
            relay.epoch = 1
            today.today.return_value = date(2026, 12, 21)
            recorder.tick(str(self.root), True)
            old = recorder.runs[1]
            self.assertEqual(
                relay.add.call_args.args[1]["recordSegmentDuration"], "86400s"
            )
            recorder.tick(str(self.root), True)
            self.assertEqual(relay.add.call_count, 1)
            today.today.return_value = date(2026, 12, 22)
            recorder.tick(str(self.root), True)
            recorder.tick(str(self.root), True)
            self.assertIs(recorder.previous_day[1], old)
            self.assertIn("2026-12-22", recorder.runs[1].id)
            relay.remove.assert_not_called()
            recorder.runs[1].has_video = True
            recorder.tick(str(self.root), True)
            self.assertFalse(recorder.previous_day)
            relay.remove.assert_called_once_with(old.id)
            recorder.tick(str(self.root), False)
            self.assertFalse(recorder.runs)

    def test_video_clock_and_partial_write(self):
        import struct

        def box(name, content):
            return struct.pack(">I4s", len(content) + 8, name) + content

        def words(*args):
            return struct.pack(">" + "I" * len(args), *args)

        def fragment(track, dts):
            header = box(b"tfhd", words(0x20000, track)) + box(
                b"tfdt", words(0x1000000, 0, dts)
            )
            run = box(b"trun", words(0x1000701, 1, 100, 90000, 1, 0))
            return box(b"moof", box(b"traf", header + run)) + box(b"mdat", b"x")

        md = box(b"hdlr", words(0, 0) + b"vide") + box(b"mdhd", words(0, 0, 0, 90000))
        md += box(b"minf", box(b"stbl", box(b"stsd", words(0, 1, 8) + b"hvc1")))
        init = box(
            b"moov", box(b"trak", box(b"tkhd", words(3, 0, 0, 1)) + box(b"mdia", md))
        )
        dest = self.root / "20261221-010000-000000.mp4"
        last = fragment(1, 58 * 90000)
        dest.write_bytes(
            init
            + fragment(2, 0)
            + b"".join(fragment(1, n * 90000) for n in range(3, 58))
            + last[:-1]
        )
        idx = rec.fragments.inspect(dest)
        self.assertEqual(idx.ms(idx.windows[0].offset), 3000)
        self.assertEqual(idx.ms(idx.windows[0].until), 58000)
        self.assertEqual(len(idx.windows), 1)
        with dest.open("ab") as f:
            f.write(last[-1:])
        idx = rec.fragments.inspect(dest)
        self.assertEqual(idx.count, 56)
        self.assertEqual(len(idx.windows), 2)
        self.assertEqual(idx.ms(idx.windows[1].offset), 58000)
        self.assertEqual(idx.ms(idx.windows[1].until), 59000)
        self.assertEqual(rec.probe(dest), (59000, "hevc", 1.0))
