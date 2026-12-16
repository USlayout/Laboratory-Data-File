"""Disk-backed 1 Hz recording; no third-party packages or in-memory history."""
import csv
from datetime import datetime, timedelta, timezone
import json
import math
import os
from pathlib import Path
import platform
import re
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


def sanitize_label(value):
    if not value:
        return ""
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", str(value).strip()).strip("-.")
    return cleaned[:64]


def parse_target_cpus(value):
    if value is None or value == "" or value == []:
        return []
    if isinstance(value, str):
        result = set()
        for part in value.split(","):
            part = part.strip()
            if not part:
                continue
            if not re.fullmatch(r"\d+(?:-\d+)?", part):
                raise ValueError("対象CPUは 0,2,4,6 や 0-3 の形式で指定してください。")
            ends = [int(x) for x in part.split("-")]
            start, end = ends[0], ends[-1]
            if start > end or end > 65535:
                raise ValueError("対象CPUの範囲が不正です。")
            result.update(range(start, end + 1))
        return sorted(result)
    if isinstance(value, list):
        if len(value) > 1024 or any(type(c) is not int or c < 0 or c > 65535 for c in value):
            raise ValueError("対象CPUは0以上の整数リストで指定してください。")
        return sorted(set(value))
    raise ValueError("対象CPUの形式が不正です。")


def parse_target_names(value):
    if value is None or value == "" or value == []:
        return []
    if isinstance(value, str):
        items = [x.strip() for x in re.split(r"[\s,]+", value) if x.strip()]
    elif isinstance(value, list):
        if len(value) > 128 or any(not isinstance(x, str) for x in value):
            raise ValueError("対象プロセス名は文字列の配列で指定してください（最大128件）。")
        items = [x.strip() for x in value if x.strip()]
    else:
        raise ValueError("対象プロセス名の形式が不正です。")
    if len(items) > 128 or any(len(x) > 160 for x in items):
        raise ValueError("対象プロセス名は160文字以内、最大128件までです。")
    return list(dict.fromkeys(items))


def match_target_processes(items, identities, target_names=None, track_children=True):
    """Identify target processes by root PIDs (+ descendants) and/or dynamic name patterns."""
    target_names = target_names or []
    by_pid = {p["pid"]: p for p in items}
    children_map = {}
    for p in items:
        ppid = p.get("ppid")
        if ppid is not None:
            children_map.setdefault(ppid, []).append(p["pid"])

    matched_pids = set()
    missing_roots = []

    for pid, expected_start in identities.items():
        proc = by_pid.get(pid)
        if proc is None or proc.get("start_ticks") != expected_start:
            missing_roots.append(pid)
            continue
        matched_pids.add(pid)
        if track_children:
            stack = [pid]
            while stack:
                parent = stack.pop()
                for child_pid in children_map.get(parent, ()):
                    if child_pid not in matched_pids:
                        matched_pids.add(child_pid)
                        stack.append(child_pid)

    lowered_patterns = [name.lower() for name in target_names]
    if lowered_patterns:
        for p in items:
            proc_name = (p.get("name") or "").lower()
            if any(pat in proc_name for pat in lowered_patterns):
                matched_pids.add(p["pid"])
                if track_children:
                    stack = [p["pid"]]
                    while stack:
                        parent = stack.pop()
                        for child_pid in children_map.get(parent, ()):
                            if child_pid not in matched_pids:
                                matched_pids.add(child_pid)
                                stack.append(child_pid)

    return matched_pids, missing_roots


def background(data, identities, target_names=None, track_children=False, monitor_pid=None):
    """Estimate machine-wide CPU percentage after subtracting selected processes.

    Kept backward-compatible for 2-arg calls: background(data, identities) -> (bg, target, status).
    """
    target_names = target_names or []
    if not data["processes"]["enabled"]:
        return None, None, "processes_disabled"
    if not identities and not target_names:
        return None, None, "target_pids_not_set"
    total = data["cpu"]["usage"]
    if total is None or not data["cores"]:
        return None, None, "cpu_warming_up"

    items = data["processes"]["items"]
    by_pid = {p["pid"]: p for p in items}
    matched_pids, missing_roots = match_target_processes(
        items, identities, target_names=target_names, track_children=track_children
    )
    if identities and missing_roots and not target_names:
        return None, None, "target_missing_reused_or_warming_up"

    targets = [by_pid[pid] for pid in matched_pids if pid in by_pid]
    if identities and any(p.get("cpu") is None for p in targets if p["pid"] in identities):
        return None, None, "target_missing_reused_or_warming_up"

    # For newly spawned dynamic/child processes whose first sample has cpu=None, treat as 0 until next tick
    target_cpu_sum = sum((p["cpu"] or 0.0) for p in targets)
    target_cpu = target_cpu_sum / len(data["cores"])
    bg = max(0.0, total - target_cpu)
    if identities and target_names:
        status = "estimate_pid_and_name"
    elif target_names:
        status = "estimate_by_name" if targets else "estimate_by_name_idle"
    elif track_children:
        status = "estimate_pid_tree"
    else:
        status = "estimate"
    return round(bg, 2), round(target_cpu, 2), status


def core_group_stats(cores, target_cpus=None):
    """Compute summary usage/MHz for target CPUs, non-target CPUs, P-cores, and E-cores."""
    target_set = set(target_cpus or [])

    def avg_usage(subset):
        vals = [c["usage"] for c in subset if c.get("usage") is not None]
        return round(sum(vals) / len(vals), 2) if vals else None

    def max_usage(subset):
        vals = [c["usage"] for c in subset if c.get("usage") is not None]
        return round(max(vals), 2) if vals else None

    def avg_mhz(subset):
        vals = [c["mhz"] for c in subset if c.get("mhz") is not None]
        return round(sum(vals) / len(vals), 1) if vals else None

    p_cores = [c for c in cores if c.get("group") == "P"]
    e_cores = [c for c in cores if c.get("group") == "E"]

    result = {
        "target_cpus_avg_usage": None,
        "target_cpus_avg_mhz": None,
        "other_cpus_avg_usage": None,
        "other_cpus_max_usage": None,
        "p_core_avg_usage": avg_usage(p_cores),
        "p_core_avg_mhz": avg_mhz(p_cores),
        "e_core_avg_usage": avg_usage(e_cores),
        "e_core_avg_mhz": avg_mhz(e_cores),
    }
    if target_set:
        t_cores = [c for c in cores if c.get("id") in target_set]
        o_cores = [c for c in cores if c.get("id") not in target_set]
        result["target_cpus_avg_usage"] = avg_usage(t_cores)
        result["target_cpus_avg_mhz"] = avg_mhz(t_cores)
        result["other_cpus_avg_usage"] = avg_usage(o_cores)
        result["other_cpus_max_usage"] = max_usage(o_cores)
    return result


SCHEMAS = {
    "summary": [
        "timestamp_jst", "elapsed_s", "sample_interval_s", "cpu_percent", "iowait_percent",
        "target_cpu_percent_machine", "background_cpu_percent_estimate", "background_status",
        "load_1m", "load_5m", "load_15m", "runnable", "tasks", "memory_used_bytes",
        "memory_total_bytes", "process_count", "processes_unreadable", "missed_intervals",
        "monitor_cpu_percent_machine", "background_excl_monitor_percent", "target_matched_count",
        "target_cpus_avg_usage_percent", "target_cpus_avg_mhz",
        "other_cpus_avg_usage_percent", "other_cpus_max_usage_percent",
        "p_core_avg_usage_percent", "p_core_avg_mhz",
        "e_core_avg_usage_percent", "e_core_avg_mhz",
        "memory_available_bytes", "swap_used_bytes",
        "ctxt_per_s", "intr_per_s", "pgmajfault_per_s", "pswpin_per_s", "pswpout_per_s",
    ],
    "cpus": [
        "timestamp_jst", "elapsed_s", "cpu_id", "group", "package", "physical_core_id",
        "usage_percent", "user_percent", "system_percent", "iowait_percent",
        "frequency_mhz", "frequency_source", "is_target_cpu",
    ],
    "temperatures": ["timestamp_jst", "elapsed_s", "sensor", "celsius"],
    "processes": [
        "timestamp_jst", "elapsed_s", "pid", "ppid", "start_ticks", "user", "name", "state",
        "cpu_percent_one_cpu_100", "memory_percent", "rss_bytes", "threads", "processor", "is_target",
    ],
    "power": ["timestamp_jst", "elapsed_s", "domain", "watts", "status"],
    "events": [
        "timestamp_jst", "elapsed_s", "event", "workload", "run_number",
        "phase", "environment", "core_type", "note",
    ],
}


class Recorder:
    def __init__(self, monitor, root, max_bytes=256 * 1024 * 1024):
        self.monitor, self.root, self.max_bytes = monitor, Path(root), max_bytes
        self.lock = threading.RLock()
        self.state = "idle"
        self.thread = None
        self.event = threading.Event()
        self.count = self.byte_count = self.missed = self.event_count = 0
        self.error = self.reason = None
        self.archive = None
        self.identities = {}
        self.target_names = []
        self.target_cpus = []
        self.track_children = True
        self.process_log_mode = "all"
        self.label = ""
        self.started = self.stopped = None
        self.last_background = None
        self.last_background_excl_monitor = None
        self.last_monitor_cpu = None
        self.last_other_cpus_usage = None
        self.last_target_cpus_usage = None
        self.writers, self.files = {}, {}

    def status(self):
        with self.lock:
            return {
                "state": self.state, "samples": self.count, "bytes": self.byte_count,
                "started_jst": jst(self.started) if self.started else None,
                "stopped_jst": jst(self.stopped) if self.stopped else None,
                "label": self.label,
                "target_pids": list(self.identities),
                "target_names": list(self.target_names),
                "target_cpus": list(self.target_cpus),
                "track_children": self.track_children,
                "process_log_mode": self.process_log_mode,
                "background_cpu_percent": self.last_background,
                "background_excl_monitor_percent": self.last_background_excl_monitor,
                "monitor_cpu_percent": self.last_monitor_cpu,
                "target_cpus_avg_usage_percent": self.last_target_cpus_usage,
                "other_cpus_avg_usage_percent": self.last_other_cpus_usage,
                "events": self.event_count,
                "error": self.error, "stop_reason": self.reason, "missed_intervals": self.missed,
                "download_url": "/api/recording/download" if self.archive else None,
            }

    def start(self, pids, target_names=None, target_cpus=None, track_children=True,
              process_log_mode="all", label="", context=None):
        with self.lock:
            if self.state in ("recording", "stopping"):
                raise ValueError("記録中です。先にストップしてください。")
            if not isinstance(pids, list) or len(pids) > 256 or any(type(p) is not int or p < 1 for p in pids):
                raise ValueError("対象PIDは正の整数で指定してください（最大256件）。")
            if not isinstance(track_children, bool):
                raise ValueError("track_children は真偽値で指定してください。")
            if process_log_mode not in ("all", "active", "none"):
                raise ValueError("process_log_mode は all / active / none のいずれかにしてください。")
            parsed_names = parse_target_names(target_names)
            parsed_cpus = parse_target_cpus(target_cpus)
            safe_label = sanitize_label(label)
            if context is not None and not isinstance(context, dict):
                raise ValueError("context はJSONオブジェクトで指定してください。")

            with self.monitor.lock:
                baseline = self.monitor.sample(force=True)
                found = {p["pid"]: p["start_ticks"] for p in baseline["processes"]["items"]}
                if any(pid not in found for pid in pids):
                    raise ValueError("指定PIDが取得できません。プロセス一覧で確認してください。")
                identities = {pid: found[pid] for pid in dict.fromkeys(pids)}
                started = time.time()
                stamp = datetime.fromtimestamp(started, JST).strftime("%Y%m%d-%H%M%S-JST")
                label_part = f"-{safe_label}" if safe_label else ""
                directory = self.root / f"recording-{stamp}{label_part}-{uuid.uuid4().hex[:8]}"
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
                self.target_names, self.target_cpus = parsed_names, parsed_cpus
                self.track_children = track_children
                self.process_log_mode = process_log_mode
                self.label = safe_label
                self.stopped = self.archive = self.error = self.reason = None
                self.last_background = self.last_background_excl_monitor = None
                self.last_monitor_cpu = self.last_other_cpus_usage = self.last_target_cpus_usage = None
                self.count = self.byte_count = self.missed = self.event_count = 0
                self.event = threading.Event()
                self.metadata = {
                    "schema_version": 3, "timezone": "Asia/Tokyo", "utc_offset": "+09:00",
                    "started_jst": jst(started), "interval_s": 1,
                    "label": safe_label,
                    "context": context or {},
                    "hostname": baseline["hostname"], "cpu_model": baseline["model"],
                    "os": platform.platform(), "python": platform.python_version(),
                    "classification": baseline["classification"],
                    "target_processes": [{"pid": pid, "start_ticks": tick} for pid, tick in identities.items()],
                    "target_names": parsed_names,
                    "target_cpus": parsed_cpus,
                    "track_children": track_children,
                    "process_log_mode": process_log_mode,
                    "logical_cpu_count": len(baseline["cores"]), "monitor_pid": os.getpid(),
                    "processes_enabled": self.monitor.processes_enabled,
                    "background_definition": (
                        "background_cpu_percent_estimate = max(0, machine CPU% - sum(matched target PIDs incl. optional children/names)/logical CPUs); "
                        "background_excl_monitor_percent additionally subtracts monitor_pid CPU%; "
                        "other_cpus_avg_usage_percent directly measures average CPU% on non-target CPUs"
                    ),
                    "frequency_note": "Kernel reported MHz, not guaranteed effective clock; see frequency_source",
                    "missing_values": "Empty CSV cells mean unavailable, never inferred as zero",
                    "temperature_note": "Hardware core IDs may be sparse; sensors are not inferred",
                    "csv_note": "UTF-8 BOM; potentially formula-like text prefixed with apostrophe",
                    "max_raw_bytes": self.max_bytes,
                }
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

    def mark(self, event, workload="", run_number="", phase="", environment="", core_type="", note=""):
        with self.lock:
            if self.state != "recording":
                raise ValueError("記録中のみマーカーを追加できます。")
            if not isinstance(event, str) or not event.strip():
                raise ValueError("event 名が必要です。")
            now_ts = time.time()
            elapsed = round(time.monotonic() - self.monotonic_start, 6)
            self._row("events", [
                jst(now_ts), elapsed, event.strip()[:120],
                str(workload)[:120], str(run_number)[:32], str(phase)[:120],
                str(environment)[:64], str(core_type)[:32], str(note)[:300],
            ])
            self.files["events"].flush()
            self.event_count += 1
            return {"recorded": True, "events": self.event_count, "timestamp_jst": jst(now_ts), "elapsed_s": elapsed}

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
        monitor_pid = os.getpid()
        items = data["processes"]["items"]
        matched_pids, _ = match_target_processes(
            items, self.identities, target_names=self.target_names, track_children=self.track_children
        )
        bg, target, status = background(
            data, self.identities, target_names=self.target_names,
            track_children=self.track_children, monitor_pid=monitor_pid,
        )

        # Monitor process own CPU overhead (machine-wide %)
        n_cores = len(data["cores"])
        monitor_cpu = None
        if data["processes"]["enabled"] and n_cores:
            mon_proc = next((p for p in items if p["pid"] == monitor_pid), None)
            if mon_proc and mon_proc.get("cpu") is not None:
                monitor_cpu = round(mon_proc["cpu"] / n_cores, 3)

        bg_excl_mon = None
        if bg is not None:
            bg_excl_mon = round(max(0.0, bg - (monitor_cpu or 0.0)), 2)

        gstats = core_group_stats(data["cores"], self.target_cpus)
        rates = data.get("system_rates") or {}

        with self.lock:
            self._row("summary", prefix + [
                data["sample_interval_s"], data["cpu"]["usage"], data["cpu"]["wait"],
                target, bg, status, data["load"]["one"], data["load"]["five"], data["load"]["fifteen"],
                data["load"]["runnable"], data["load"]["tasks"], data["memory"]["used"], data["memory"]["total"],
                data["processes"]["total"], data["processes"]["unreadable"], self.missed,
                monitor_cpu, bg_excl_mon, len(matched_pids),
                gstats["target_cpus_avg_usage"], gstats["target_cpus_avg_mhz"],
                gstats["other_cpus_avg_usage"], gstats["other_cpus_max_usage"],
                gstats["p_core_avg_usage"], gstats["p_core_avg_mhz"],
                gstats["e_core_avg_usage"], gstats["e_core_avg_mhz"],
                data["memory"].get("available"), data["memory"].get("swap_used"),
                rates.get("ctxt_per_s"), rates.get("intr_per_s"),
                rates.get("pgmajfault_per_s"), rates.get("pswpin_per_s"), rates.get("pswpout_per_s"),
            ])
            target_cpu_set = set(self.target_cpus)
            for c in data["cores"]:
                self._row("cpus", prefix + [
                    c["id"], c["group"], c["package"], c["core"], c["usage"], c["user"],
                    c["system"], c["wait"], c["mhz"], c["frequency_source"], c["id"] in target_cpu_set,
                ])
            for sensor in data["temperatures"]:
                self._row("temperatures", prefix + [sensor["label"], sensor["celsius"]])
            if self.process_log_mode != "none":
                for p in items:
                    is_target = p["pid"] in matched_pids
                    if self.process_log_mode == "active":
                        if not (is_target or p["pid"] == monitor_pid or p["state"] == "R" or (p.get("cpu") or 0) > 0):
                            continue
                    self._row("processes", prefix + [
                        p["pid"], p.get("ppid"), p["start_ticks"], p["user"], p["name"], p["state"], p["cpu"],
                        p["memory"], p["rss"], p["threads"], p.get("processor"), is_target,
                    ])
            for p in data["power"]:
                self._row("power", prefix + [p["label"], p["watts"], p["status"]])
            for file in self.files.values():
                file.flush()
            self.count += 1
            self.last_background = bg
            self.last_background_excl_monitor = bg_excl_mon
            self.last_monitor_cpu = monitor_cpu
            self.last_other_cpus_usage = gstats["other_cpus_avg_usage"]
            self.last_target_cpus_usage = gstats["target_cpus_avg_usage"]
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
                self.metadata.update({
                    "stopped_jst": jst(self.stopped), "samples": self.count,
                    "events": self.event_count,
                    "missed_intervals": self.missed, "stop_reason": self.reason,
                    "error": self.error, "raw_csv_bytes": self.byte_count,
                })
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
            if path not in ("/api/recording/start", "/api/recording/stop", "/api/recording/mark"):
                self.send_error(404)
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 8192 or self.headers.get_content_type() != "application/json":
                    raise ValueError("JSONリクエストが必要です（最大8192 bytes）。")
                payload = self.rfile.read(length)
                origin = self.headers.get("Origin")
                if origin and urlsplit(origin).netloc != self.headers.get("Host"):
                    self._json({"error": "別オリジンからの操作はできません。"}, 403)
                    return
                body = json.loads(payload)
                if not isinstance(body, dict):
                    raise ValueError("JSON object required")
                if path.endswith("/start"):
                    result = recorder.start(
                        body.get("target_pids", []),
                        target_names=body.get("target_names", []),
                        target_cpus=body.get("target_cpus", []),
                        track_children=body.get("track_children", True),
                        process_log_mode=body.get("process_log_mode", "all"),
                        label=body.get("label", ""),
                        context=body.get("context"),
                    )
                elif path.endswith("/mark"):
                    result = recorder.mark(
                        body.get("event", ""),
                        workload=body.get("workload", ""),
                        run_number=body.get("run_number", ""),
                        phase=body.get("phase", ""),
                        environment=body.get("environment", ""),
                        core_type=body.get("core_type", ""),
                        note=body.get("note", ""),
                    )
                else:
                    result = recorder.stop()
                self._json(result)
            except (ValueError, UnicodeError) as error:
                self._json({"error": str(error)}, 400)
            except (OSError, RuntimeError) as error:
                self._json({"error": str(error)}, 503)

    return Handler
