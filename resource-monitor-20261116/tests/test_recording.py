import csv
import io
import json
import threading
import unittest
from unittest.mock import patch
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from http.server import HTTPServer
import zipfile

import test_monitor as fixtures
from recording import Recorder, background, safe_cell, jst


class RecordingTest(unittest.TestCase):
    def test_jst_format_and_date_rollover(self):
        self.assertEqual(jst(0), "1970-01-01T09:00:00.000+09:00")
        self.assertEqual(jst(16 * 3600), "1970-01-02T01:00:00.000+09:00")

    def setUp(self):
        self.fixture = fixtures.MonitorTest()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)

    def recorder(self, max_bytes=256 * 1024 * 1024):
        recorder = Recorder(self.fixture.monitor(), self.fixture.root / "recordings", max_bytes)
        self.addCleanup(recorder.close)
        return recorder

    def test_frequency_sources_and_missing_values(self):
        self.fixture.write("proc/cpuinfo", "processor : 0\ncpu MHz : 1700.5\n\nprocessor : 1\ncpu MHz : 1200\n")
        self.fixture.write("sys/devices/system/cpu/cpu0/cpufreq/scaling_cur_freq", "2300000")
        monitor = self.fixture.monitor()
        cores = monitor.sample()["cores"]
        self.assertEqual(cores[0]["mhz"], 2300)
        self.assertEqual(cores[0]["frequency_source"], "scaling_cur_freq")
        self.assertEqual(cores[1]["mhz"], 1200)
        self.assertEqual(cores[1]["frequency_source"], "proc_cpu_mhz")
        self.fixture.write("sys/devices/system/cpu/cpu0/cpufreq/cpuinfo_cur_freq", "2400000")
        self.assertEqual(monitor.sample(force=True)["cores"][0]["frequency_source"], "cpuinfo_cur_freq")
        self.fixture.write("proc/cpuinfo", "")
        self.assertIsNone(monitor.sample(force=True)["cores"][1]["mhz"])

    def test_background_estimate_and_reused_target(self):
        self.fixture.put_process(ticks=100)
        data = self.fixture.monitor().sample()
        data["cpu"]["usage"] = 70
        data["processes"]["items"][0]["cpu"] = 40
        self.assertEqual(background(data, {123: 1000}), (50, 20, "estimate"))
        self.assertEqual(background(data, {})[2], "target_pids_not_set")
        self.assertIsNone(background(data, {123: 999})[0])
        data["processes"]["items"].clear()
        self.assertIsNone(background(data, {123: 1000})[0])

    def test_autonomous_recording_limit_and_zip_contents(self):
        self.fixture.put_process(name="=unsafe()")
        self.fixture.write("proc/loadavg", "1.20 0.80 0.50 2/99 123")
        recorder = self.recorder(max_bytes=1)
        result = recorder.start([123])
        self.assertEqual(result["state"], "recording")
        # Viewing metrics must not alter the sampler's baseline during recording.
        baseline = recorder.monitor.sampled
        recorder.metrics()
        self.assertEqual(recorder.monitor.sampled, baseline)
        recorder.thread.join(timeout=5)
        self.assertFalse(recorder.thread.is_alive())
        status = recorder.status()
        self.assertEqual(status["state"], "ready")
        self.assertEqual(status["stop_reason"], "size_limit")
        self.assertEqual(status["samples"], 1)
        with zipfile.ZipFile(recorder.archive) as bundle:
            self.assertEqual(set(bundle.namelist()), {"metadata.json", "summary.csv", "cpus.csv", "temperatures.csv", "processes.csv", "power.csv"})
            self.assertIsNone(bundle.testzip())
            metadata = json.loads(bundle.read("metadata.json"))
            self.assertEqual(metadata["interval_s"], 1)
            self.assertEqual(metadata["schema_version"], 2)
            self.assertEqual(metadata["timezone"], "Asia/Tokyo")
            self.assertTrue(metadata["started_jst"].endswith("+09:00"))
            self.assertTrue(metadata["stopped_jst"].endswith("+09:00"))
            self.assertIn("-JST-", recorder.archive.name)
            for name in ("summary", "cpus", "temperatures", "processes", "power"):
                rows = list(csv.DictReader(io.StringIO(bundle.read(name + ".csv").decode("utf-8-sig"))))
                self.assertTrue(rows)
                self.assertTrue(all(row["timestamp_jst"].endswith("+09:00") for row in rows))
            self.assertEqual(metadata["target_processes"], [{"pid": 123, "start_ticks": 1000}])
            summary = list(csv.DictReader(io.StringIO(bundle.read("summary.csv").decode("utf-8-sig"))))
            self.assertGreater(float(summary[0]["elapsed_s"]), 0.9)
            self.assertEqual(summary[0]["load_1m"], "1.2")
            cpus = list(csv.DictReader(io.StringIO(bundle.read("cpus.csv").decode("utf-8-sig"))))
            self.assertEqual(cpus[0]["frequency_mhz"], "")
            processes = list(csv.DictReader(io.StringIO(bundle.read("processes.csv").decode("utf-8-sig"))))
            self.assertEqual(processes[0]["name"], "'=unsafe()")

    def test_start_validation_and_stop_without_samples(self):
        recorder = self.recorder()
        for pids in ([999999], [True], [0], "123"):
            with self.assertRaises(ValueError):
                recorder.start(pids)
        recorder.start([])
        with self.assertRaises(ValueError):
            recorder.start([])
        recorder.stop()
        recorder.thread.join(timeout=4)
        self.assertEqual(recorder.status()["state"], "ready")
        self.assertEqual(recorder.status()["samples"], 0)
        first_archive = recorder.archive
        recorder.start([])
        recorder.close()
        self.assertTrue(first_archive.exists())
        self.assertNotEqual(first_archive, recorder.archive)

    def test_recording_api_and_download(self):
        recorder = self.recorder()
        server = HTTPServer(("127.0.0.1", 0), fixtures.m.make_handler(recorder.monitor, recorder))
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{server.server_port}"
        try:
            def post(route, body, origin=None):
                headers = {"Content-Type": "application/json"}
                if origin:
                    headers["Origin"] = origin
                return urlopen(Request(base + route, json.dumps(body).encode(), headers), timeout=3)
            with self.assertRaises(HTTPError) as error:
                post("/api/recording/start", {}, "https://other.example")
            self.assertEqual(error.exception.code, 403)
            with post("/api/recording/start", {}) as response:
                self.assertEqual(json.load(response)["state"], "recording")
            with self.assertRaises(HTTPError) as error:
                urlopen(base + "/api/recording/download", timeout=3)
            self.assertEqual(error.exception.code, 409)
            with post("/api/recording/stop", {}) as response:
                self.assertIn(json.load(response)["state"], ("stopping", "ready"))
            recorder.thread.join(timeout=4)
            with urlopen(base + "/api/recording/download", timeout=3) as response:
                self.assertEqual(response.headers["Content-Type"], "application/zip")
                with zipfile.ZipFile(io.BytesIO(response.read())) as bundle:
                    self.assertIsNone(bundle.testzip())
            with urlopen(base + "/api/metrics", timeout=3) as response:
                self.assertEqual(json.load(response)["recording"]["state"], "ready")
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=3)

    def test_safe_csv(self):
        self.assertEqual(safe_cell("  @formula"), "'  @formula")
        self.assertEqual(safe_cell(-3), -3)
        self.assertIsNone(safe_cell(None))

    def test_disk_failure_is_visible_and_thread_finishes(self):
        recorder = self.recorder()
        with patch.object(recorder, "_append", side_effect=OSError("disk full")):
            recorder.start([])
            recorder.thread.join(timeout=5)
        self.assertFalse(recorder.thread.is_alive())
        self.assertEqual(recorder.status()["state"], "error")
        self.assertEqual(recorder.status()["error"], "disk full")
        self.assertEqual(recorder.status()["samples"], 0)


if __name__ == "__main__":
    unittest.main()
