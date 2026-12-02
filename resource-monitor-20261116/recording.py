"""Disk-backed 1 Hz recording; no third-party packages or in-memory history."""
import csv
from datetime import datetime, timedelta, timezone
import json
import math
import os
from pathlib import Path
import platform
import shutil
import threading
import time
from urllib.parse import urlsplit
import uuid
import zipfile


JST = timezone(timedelta(hours=9), "JST")


def jst(timestamp):
    return datetime.fromtimestamp(timestamp, JST).isoformat(timespec="milliseconds")


def safe_cell(value):
    # Prevent process/sensor names becoming formulas when CSVs are opened in Excel.
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def background(data, identities):
    """Estimate machine-wide CPU percentage after subtracting selected processes."""
    if not identities or not data["processes"]["enabled"]:
        return None, None, "target_pids_not_set" if not identities else "processes_disabled"
    by_pid = {p["pid"]: p for p in data["processes"]["items"]}
    targets = [by_pid.get(pid) for pid in identities]
    if any(p is None or p["start_ticks"] != identities[pid] or p["cpu"] is None
           for pid, p in zip(identities, targets)):
        return None, None, "target_missing_reused_or_warming_up"
    total = data["cpu"]["usage"]
    if total is None or not data["cores"]:
        return None, None, "cpu_warming_up"
    target_cpu = sum(p["cpu"] for p in targets) / len(data["cores"])
    return round(max(0, total - target_cpu), 2), round(target_cpu, 2), "estimate"


SCHEMAS = {
    "summary": ["timestamp_jst", "elapsed_s", "sample_interval_s", "cpu_percent", "iowait_percent",
                "target_cpu_percent_machine", "background_cpu_percent_estimate", "background_status",
                "load_1m", "load_5m", "load_15m", "runnable", "tasks", "memory_used_bytes",
                "memory_total_bytes", "process_count", "processes_unreadable", "missed_intervals"],
    "cpus": ["timestamp_jst", "elapsed_s", "cpu_id", "group", "package", "physical_core_id",
             "usage_percent", "user_percent", "system_percent", "iowait_percent", "frequency_mhz", "frequency_source"],
    "temperatures": ["timestamp_jst", "elapsed_s", "sensor", "celsius"],
    "processes": ["timestamp_jst", "elapsed_s", "pid", "start_ticks", "user", "name", "state",
                  "cpu_percent_one_cpu_100", "memory_percent", "rss_bytes", "threads", "is_target"],
    "power": ["timestamp_jst", "elapsed_s", "domain", "watts", "status"],
}


class Recorder:
    def __init__(self, monitor, root, max_bytes=256 * 1024 * 1024):
        self.monitor, self.root, self.max_bytes = monitor, Path(root), max_bytes
        self.lock = threading.RLock()
        self.state = "idle"
        self.thread = None
        self.event = threading.Event()
        self.count = self.byte_count = self.missed = 0
        self.error = self.reason = None
        self.archive = None
        self.identities = {}
        self.started = self.stopped = None
        self.last_background = None
        self.writers, self.files = {}, {}

    def status(self):
        with self.lock:
            return {"state": self.state, "samples": self.count, "bytes": self.byte_count,
                    "started_jst": jst(self.started) if self.started else None,
                    "stopped_jst": jst(self.stopped) if self.stopped else None,
                    "target_pids": list(self.identities), "background_cpu_percent": self.last_background,
                    "error": self.error, "stop_reason": self.reason, "missed_intervals": self.missed,
                    "download_url": "/api/recording/download" if self.archive else None}

    def start(self, pids):
        with self.lock:
            if self.state in ("recording", "stopping"):
                raise ValueError("記録中です。先にストップしてください。")
            if not isinstance(pids, list) or len(pids) > 256 or any(type(p) is not int or p < 1 for p in pids):
                raise ValueError("対象PIDは正の整数で指定してください（最大256件）。")
            with self.monitor.lock:
                baseline = self.monitor.sample(force=True)
                found = {p["pid"]: p["start_ticks"] for p in baseline["processes"]["items"]}
                if any(pid not in found for pid in pids):
                    raise ValueError("指定PIDが取得できません。プロセス一覧で確認してください。")
                identities = {pid: found[pid] for pid in dict.fromkeys(pids)}
                started = time.time()
                directory = self.root / ("recording-" + datetime.fromtimestamp(started, JST).strftime("%Y%m%d-%H%M%S-JST") + "-" + uuid.uuid4().hex[:8])
                directory.mkdir(parents=True, mode=0o700)
                files = {}
                try:
                    for name in SCHEMAS:
                        files[name] = (directory / (name + ".csv")).open("w", newline="", encoding="utf-8-sig")
                    writers = {name: csv.writer(file) for name, file in files.items()}
                    for name, writer in writers.items():
                        writer.writerow(SCHEMAS[name])
                except Exception:
                    for file in files.values():
                        file.close()
                    raise
                self.directory, self.files, self.writers = directory, files, writers
                self.identities, self.started = identities, started
                self.stopped = self.archive = self.error = self.reason = self.last_background = None
                self.count = self.byte_count = self.missed = 0
                self.event = threading.Event()
                self.metadata = {"schema_version": 2, "timezone": "Asia/Tokyo", "utc_offset": "+09:00",
                                 "started_jst": jst(started), "interval_s": 1,
                                 "hostname": baseline["hostname"], "cpu_model": baseline["model"],
                                 "os": platform.platform(), "python": platform.python_version(),
                                 "classification": baseline["classification"],
                                 "target_processes": [{"pid": pid, "start_ticks": tick} for pid, tick in identities.items()],
                                 "logical_cpu_count": len(baseline["cores"]), "monitor_pid": os.getpid(),
                                 "processes_enabled": self.monitor.processes_enabled,
                                 "background_definition": "max(0, machine CPU% - sum(selected PID CPU%)/logical CPU count); estimate; monitor overhead included; no automatic child PID selection",
                                 "frequency_note": "Kernel reported MHz, not guaranteed effective clock; see frequency_source",
                                 "missing_values": "Empty CSV cells mean unavailable, never inferred as zero",
                                 "temperature_note": "Hardware core IDs may be sparse; sensors are not inferred",
                                 "csv_note": "UTF-8 BOM; potentially formula-like text prefixed with apostrophe",
                                 "max_raw_bytes": self.max_bytes}
                try:
                    self._write_metadata()
                    self.monotonic_start = time.monotonic()
                    self.state = "recording"
                    self.thread = threading.Thread(target=self._run, name="resource-recorder", daemon=True)
                    self.thread.start()
                except Exception as error:
                    self.state, self.error = "error", str(error)
                    self.thread = None
                    for file in self.files.values():
                        file.close()
                    raise
            return self.status()

    def stop(self):
        with self.lock:
            if self.state == "recording":
                self.reason = "user_stop"
                self.state = "stopping"
                self.event.set()
            return self.status()

    def close(self):
        self.stop()
        if self.thread:
            self.thread.join()

    def metrics(self):
        # UI polling must not reset the recording thread's 1-second deltas.
        with self.lock:
            active = self.state in ("recording", "stopping")
            with self.monitor.lock:
                data = self.monitor.cached if active else self.monitor.sample()
            return {**data, "recording": self.status()}

    def _write_metadata(self):
        (self.directory / "metadata.json").write_text(json.dumps(self.metadata, ensure_ascii=False, indent=2), encoding="utf-8")

    def _row(self, name, values):
        self.writers[name].writerow([safe_cell(v) for v in values])

    def _append(self, data, elapsed):
        prefix = [jst(data["timestamp"]), round(elapsed, 6)]
        bg, target, status = background(data, self.identities)
        self._row("summary", prefix + [data["sample_interval_s"], data["cpu"]["usage"], data["cpu"]["wait"],
                   target, bg, status, data["load"]["one"], data["load"]["five"], data["load"]["fifteen"],
                   data["load"]["runnable"], data["load"]["tasks"], data["memory"]["used"], data["memory"]["total"],
                   data["processes"]["total"], data["processes"]["unreadable"], self.missed])
        for c in data["cores"]:
            self._row("cpus", prefix + [c["id"], c["group"], c["package"], c["core"], c["usage"], c["user"],
                                      c["system"], c["wait"], c["mhz"], c["frequency_source"]])
        for sensor in data["temperatures"]:
            self._row("temperatures", prefix + [sensor["label"], sensor["celsius"]])
        for p in data["processes"]["items"]:
            self._row("processes", prefix + [p["pid"], p["start_ticks"], p["user"], p["name"], p["state"], p["cpu"],
                       p["memory"], p["rss"], p["threads"], self.identities.get(p["pid"]) == p["start_ticks"]])
        for p in data["power"]:
            self._row("power", prefix + [p["label"], p["watts"], p["status"]])
        for file in self.files.values():
            file.flush()
        with self.lock:
            self.count += 1
            self.last_background = bg
            self.byte_count = sum((self.directory / (name + ".csv")).stat().st_size for name in SCHEMAS)

    def _run(self):
        deadline = self.monotonic_start + 1
        try:
            while not self.event.wait(max(0, deadline - time.monotonic())):
                if self.event.is_set():
                    break
                data = self.monitor.sample(force=True)
                self._append(data, time.monotonic() - self.monotonic_start)
                if self.byte_count >= self.max_bytes:
                    self.reason = "size_limit"
                    break
                deadline += 1
                now = time.monotonic()
                if deadline <= now:
                    skipped = math.floor(now - deadline) + 1
                    self.missed += skipped
                    deadline += skipped
        except Exception as error:
            self.error, self.reason = str(error), "recording_error"
        finally:
            with self.lock:
                self.state = "stopping"
            for file in self.files.values():
                try:
                    file.close()
                except OSError as error:
                    self.error, self.reason = str(error), "recording_error"
            self.stopped = time.time()
            try:
                self.metadata.update({"stopped_jst": jst(self.stopped), "samples": self.count,
                                      "missed_intervals": self.missed, "stop_reason": self.reason,
                                      "error": self.error, "raw_csv_bytes": self.byte_count})
                self._write_metadata()
                archive = self.directory.with_suffix(".zip")
                partial = self.directory.with_suffix(".zip.partial")
                with zipfile.ZipFile(partial, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as bundle:
                    for path in sorted(self.directory.iterdir()):
                        if path.is_file():
                            bundle.write(path, path.name)
                partial.replace(archive)
                with self.lock:
                    self.archive = archive
            except Exception as error:
                self.error, self.reason = str(error), "packaging_error"
                self.metadata.update({"error": self.error, "stop_reason": self.reason})
                try:
                    self._write_metadata()
                except OSError:
                    pass
            with self.lock:
                self.state = "error" if self.error else "ready"


def make_recording_handler(monitor, recorder, base):
    class Handler(base):
        def _json(self, data, status=200):
            body = json.dumps(data, ensure_ascii=False, allow_nan=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            path = self.path.split("?", 1)[0]
            try:
                if path == "/api/metrics":
                    self._json(recorder.metrics())
                elif path == "/api/recording":
                    self._json(recorder.status())
                elif path == "/api/recording/download":
                    with recorder.lock:
                        archive = recorder.archive
                        active = recorder.state in ("recording", "stopping")
                    if active or archive is None:
                        self._json({"error": "記録を停止してZIPの準備完了を待ってください。"}, 409)
                        return
                    with archive.open("rb") as stream:
                        self.send_response(200)
                        self.send_header("Content-Type", "application/zip")
                        self.send_header("Content-Disposition", f'attachment; filename="{archive.name}"')
                        self.send_header("Content-Length", str(archive.stat().st_size))
                        self.send_header("Cache-Control", "no-store")
                        self.end_headers()
                        shutil.copyfileobj(stream, self.wfile, 64 * 1024)
                else:
                    super().do_GET()
            except (BrokenPipeError, ConnectionResetError, TimeoutError):
                pass
            except (OSError, ValueError, RuntimeError) as error:
                self._json({"error": str(error)}, 503)

        def do_POST(self):
            path = self.path.split("?", 1)[0]
            if path not in ("/api/recording/start", "/api/recording/stop"):
                self.send_error(404)
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 4096 or self.headers.get_content_type() != "application/json":
                    raise ValueError("JSONリクエストが必要です（最大4096 bytes）。")
                payload = self.rfile.read(length)
                origin = self.headers.get("Origin")
                if origin and urlsplit(origin).netloc != self.headers.get("Host"):
                    self._json({"error": "別オリジンからの操作はできません。"}, 403)
                    return
                body = json.loads(payload)
                if not isinstance(body, dict):
                    raise ValueError("JSON object required")
                result = recorder.start(body.get("target_pids", [])) if path.endswith("/start") else recorder.stop()
                self._json(result)
            except (ValueError, UnicodeError) as error:
                self._json({"error": str(error)}, 400)
            except (OSError, RuntimeError) as error:
                self._json({"error": str(error)}, 503)

    return Handler
