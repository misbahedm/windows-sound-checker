"""Local HTTP server for Windows Sound Checker."""

import argparse
import datetime
import json
import mimetypes
import os
import re
import subprocess
import sys
import threading
import time
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, Optional
from urllib.parse import urlparse

SRC_DIR = Path(__file__).resolve().parent
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))
import analyzer  # noqa: E402
import audio_fix_switch  # noqa: E402
import diagnostics  # noqa: E402

BASE_DIR = diagnostics.get_resource_base_dir()
STATIC_DIR = BASE_DIR / "static"
RECORDINGS_DIR = diagnostics.get_writable_data_dir()
WASAPI_EXE = BASE_DIR / "bin" / "WasapiHelper.exe"


SAFE_ID_RE = re.compile(r"^[a-zA-Z0-9_\-]+$")


class RecordingManager:
    """Manages active WASAPI capture job and background analysis."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.state: str = "idle"  # idle | recording | analyzing | done | error
        self.recording_id: str = ""
        self.mode: str = "loopback"
        self.tone_hz: float = 0.0
        self.duration_sec: float = 15.0
        self.started_at: float = 0.0
        self.stop_file: Optional[Path] = None
        self.error: str = ""
        self.latest_report: Optional[Dict[str, Any]] = None

    def get_status(self) -> Dict[str, Any]:
        with self.lock:
            elapsed = round(time.time() - self.started_at, 2) if self.state in ("recording", "analyzing") else 0.0
            return {
                "state": self.state,
                "recordingId": self.recording_id,
                "mode": self.mode,
                "toneHz": self.tone_hz,
                "durationSec": self.duration_sec,
                "elapsedSec": elapsed,
                "error": self.error,
                "report": self.latest_report if self.state == "done" else None,
            }

    def start(
        self,
        mode: str,
        device_id: str,
        duration_sec: float,
        tone_hz: float,
        label: str = "",
        test_pattern: str = "none",
    ) -> Dict[str, Any]:
        with self.lock:
            if self.state in ("recording", "analyzing"):
                raise RuntimeError("A recording is already in progress.")

            if not WASAPI_EXE.exists():
                diagnostics.ensure_wasapi_helper()

            mode = "mic" if mode == "mic" else "loopback"
            duration_sec = max(2.0, min(60.0, float(duration_sec)))
            tone_hz = max(0.0, min(2000.0, float(tone_hz)))
            test_pattern = test_pattern.lower() if test_pattern in ("none", "tone", "sweep", "wakeup") else "none"
            if test_pattern == "none" and tone_hz > 0:
                test_pattern = "tone"

            stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
            tag = test_pattern if test_pattern != "none" else mode
            rec_id = f"rec_{stamp}_{tag}"

            self.state = "recording"
            self.recording_id = rec_id
            self.mode = mode
            self.tone_hz = tone_hz
            self.duration_sec = duration_sec
            self.started_at = time.time()
            self.error = ""
            self.latest_report = None
            self.stop_file = RECORDINGS_DIR / f".stop_{rec_id}"
            if self.stop_file.exists():
                self.stop_file.unlink()

        t = threading.Thread(
            target=self._run_worker,
            args=(rec_id, mode, device_id, duration_sec, tone_hz, test_pattern, label, self.stop_file),
            daemon=True,
        )
        t.start()
        return self.get_status()

    def stop(self) -> Dict[str, Any]:
        with self.lock:
            if self.state == "recording" and self.stop_file is not None:
                self.stop_file.write_text("stop", encoding="utf-8")
        return self.get_status()

    def _run_worker(
        self,
        rec_id: str,
        mode: str,
        device_id: str,
        duration_sec: float,
        tone_hz: float,
        test_pattern: str,
        label: str,
        stop_file: Path,
    ) -> None:
        wav_path = RECORDINGS_DIR / f"{rec_id}.wav"
        telem_path = RECORDINGS_DIR / f"{rec_id}.telemetry.json"
        report_path = RECORDINGS_DIR / f"{rec_id}.report.json"

        cmd = [
            str(WASAPI_EXE),
            "record",
            "--mode",
            mode,
            "--duration",
            str(duration_sec),
            "--wav",
            str(wav_path),
            "--telemetry",
            str(telem_path),
            "--stop-file",
            str(stop_file),
        ]
        if device_id:
            cmd.extend(["--device", device_id])
        if tone_hz > 0:
            cmd.extend(["--tone-hz", str(tone_hz)])
        if test_pattern != "none":
            cmd.extend(["--test-pattern", test_pattern])

        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=duration_sec + 20,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if stop_file.exists():
                try:
                    stop_file.unlink()
                except OSError:
                    pass

            if proc.returncode != 0 or not wav_path.exists():
                err_msg = (proc.stderr or proc.stdout or f"Capture exited with code {proc.returncode}").strip()
                with self.lock:
                    self.state = "error"
                    self.error = err_msg
                return

            with self.lock:
                self.state = "analyzing"

            telemetry = json.loads(telem_path.read_text(encoding="utf-8-sig")) if telem_path.exists() else {}
            diag_snapshot = diagnostics.collect_full_diagnostics()
            report = analyzer.analyze_recording(wav_path, telemetry, diag_snapshot, {})
            report["id"] = rec_id
            report["createdAt"] = datetime.datetime.now().isoformat(timespec="seconds")
            default_label = (
                "Frequency Sweep Test (180–1800 Hz)"
                if test_pattern == "sweep"
                else (
                    "Wake-Up 'Puf-Puf' Pop Test"
                    if test_pattern == "wakeup"
                    else (
                        f"Clean Tone Test ({int(tone_hz or 440)} Hz)"
                        if test_pattern == "tone" or tone_hz > 0
                        else ("Speaker Output Capture (Loopback)" if mode == "loopback" else "Microphone Capture")
                    )
                )
            )
            report["label"] = label.strip() or default_label
            report["wavFile"] = wav_path.name
            report["diagnosticsSnapshot"] = {
                "powerPlan": diag_snapshot.get("powerPlan"),
                "audioEnhancements": diag_snapshot.get("audioEnhancements"),
                "pciAudioMsi": diag_snapshot.get("pciAudioMsi"),
                "codecPower": diag_snapshot.get("codecPower"),
                "extraRisks": diag_snapshot.get("extraRisks"),
                "riskFlags": diag_snapshot.get("riskFlags"),
            }

            report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")

            with self.lock:
                self.latest_report = report
                self.state = "done"

        except Exception as exc:
            with self.lock:
                self.state = "error"
                self.error = str(exc)


MANAGER = RecordingManager()


def list_saved_recordings() -> list:
    items = []
    for rp in sorted(RECORDINGS_DIR.glob("*.report.json"), key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            data = json.loads(rp.read_text(encoding="utf-8"))
            summary = data.get("summary", {})
            diag = data.get("diagnosis", {})
            items.append({
                "id": data.get("id", rp.stem.replace(".report", "")),
                "label": data.get("label", rp.stem),
                "createdAt": data.get("createdAt", ""),
                "mode": data.get("telemetry", {}).get("mode", "loopback"),
                "toneHz": data.get("telemetry", {}).get("toneHz", 0),
                "deviceName": data.get("telemetry", {}).get("deviceName", ""),
                "durationSec": summary.get("durationSec", 0),
                "status": diag.get("status", "unknown"),
                "counts": summary.get("counts", {}),
                "maxPacketGapMs": summary.get("maxPacketGapMs", 0),
                "maxTimerJitterMs": summary.get("maxTimerJitterMs", 0),
            })
        except Exception:
            continue
    return items


def run_safe_windows_action(action_name: str) -> Dict[str, Any]:
    """Launch allowlisted Windows diagnostic panels requested by the user."""
    if action_name == "open_mmsys":
        subprocess.Popen(["control.exe", "mmsys.cpl,,0"])
        return {"ok": True, "message": "Opened Windows Sound Control Panel (Playback tab)."}
    if action_name == "open_devmgmt":
        subprocess.Popen(["mmc.exe", "devmgmt.msc"])
        return {"ok": True, "message": "Opened Device Manager."}
    if action_name == "open_power":
        subprocess.Popen(["control.exe", "powercfg.cpl"])
        return {"ok": True, "message": "Opened Windows Power Options."}
    if action_name == "open_recordings":
        subprocess.Popen(["explorer.exe", str(RECORDINGS_DIR)])
        return {"ok": True, "message": f"Opened recordings folder: {RECORDINGS_DIR}"}
    return {"ok": False, "message": f"Unknown action: {action_name}"}


class SoundCheckerHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt: str, *args: Any) -> None:
        pass  # Keep console clean

    def _send_json(self, payload: Any, status: int = 200) -> None:
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def _read_json_body(self) -> Dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0") or "0")
        if length <= 0:
            return {}
        raw = self.rfile.read(min(length, 1024 * 1024))
        return json.loads(raw.decode("utf-8"))

    def _serve_file(self, path: Path, support_range: bool = False) -> None:
        if not path.exists() or not path.is_file():
            self.send_error(HTTPStatus.NOT_FOUND, "File not found")
            return
        ctype, _ = mimetypes.guess_type(str(path))
        if not ctype:
            ctype = "application/octet-stream"
        size = path.stat().st_size

        if support_range and self.headers.get("Range"):
            rng = self.headers["Range"].replace("bytes=", "").strip()
            parts = rng.split("-")
            start = int(parts[0]) if parts[0] else 0
            end = int(parts[1]) if len(parts) > 1 and parts[1] else size - 1
            start = max(0, min(start, size - 1))
            end = max(start, min(end, size - 1))
            chunk_len = end - start + 1

            self.send_response(HTTPStatus.PARTIAL_CONTENT)
            self.send_header("Content-Type", ctype)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.send_header("Content-Length", str(chunk_len))
            self.end_headers()
            with path.open("rb") as f:
                f.seek(start)
                self.wfile.write(f.read(chunk_len))
            return

        data = path.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", ctype)
        if support_range:
            self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path

        if path == "/" or path == "/index.html":
            self._serve_file(STATIC_DIR / "index.html")
            return

        if path.startswith("/static/"):
            rel = path[len("/static/"):]
            target = (STATIC_DIR / rel).resolve()
            if STATIC_DIR.resolve() not in target.parents:
                self.send_error(HTTPStatus.FORBIDDEN)
                return
            self._serve_file(target)
            return

        if path == "/api/diagnostics":
            self._send_json(diagnostics.collect_full_diagnostics())
            return

        if path == "/api/autofix/status":
            self._send_json(audio_fix_switch.scan_all_status())
            return

        if path == "/api/record/status":
            self._send_json(MANAGER.get_status())
            return

        if path == "/api/recordings":
            self._send_json({"recordings": list_saved_recordings()})
            return

        if path.startswith("/api/recordings/"):
            parts = path[len("/api/recordings/"):].strip("/").split("/")
            rec_id = parts[0]
            if not SAFE_ID_RE.match(rec_id):
                self._send_json({"error": "Invalid recording ID"}, 400)
                return
            if len(parts) == 1:
                rp = RECORDINGS_DIR / f"{rec_id}.report.json"
                if not rp.exists():
                    self._send_json({"error": "Recording report not found"}, 404)
                    return
                self._send_json(json.loads(rp.read_text(encoding="utf-8")))
                return
            if len(parts) == 2 and parts[1] == "audio":
                wp = RECORDINGS_DIR / f"{rec_id}.wav"
                self._serve_file(wp, support_range=True)
                return

        self.send_error(HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path

        try:
            body = self._read_json_body()
        except Exception:
            self._send_json({"error": "Invalid JSON body"}, 400)
            return

        if path == "/api/record/start":
            try:
                status = MANAGER.start(
                    mode=str(body.get("mode", "loopback")),
                    device_id=str(body.get("deviceId", "")),
                    duration_sec=float(body.get("durationSec", 15)),
                    tone_hz=float(body.get("toneHz", 0)),
                    label=str(body.get("label", "")),
                    test_pattern=str(body.get("testPattern", "none")),
                )
                self._send_json(status)
            except Exception as exc:
                self._send_json({"error": str(exc)}, 409)
            return

        if path == "/api/record/stop":
            self._send_json(MANAGER.stop())
            return

        if path == "/api/action":
            act = str(body.get("action", ""))
            res = run_safe_windows_action(act)
            self._send_json(res, 200 if res.get("ok") else 400)
            return

        if path == "/api/autofix/apply":
            opts = {
                "dpcPower": bool(body.get("dpcPower", True)),
                "pciMsi": bool(body.get("pciMsi", True)),
                "codecSleep": bool(body.get("codecSleep", True)),
                "audioFx": bool(body.get("audioFx", True)),
                "mpo": bool(body.get("mpo", True)),
            }
            res = audio_fix_switch.run_autofix_with_elevation("apply", opts)
            self._send_json(res, 200 if res.get("ok") else 400)
            return

        if path == "/api/autofix/restore":
            res = audio_fix_switch.run_autofix_with_elevation("restore")
            self._send_json(res, 200 if res.get("ok") else 400)
            return

        if path.startswith("/api/recordings/") and path.endswith("/feedback"):
            parts = path[len("/api/recordings/"):].strip("/").split("/")
            rec_id = parts[0]
            if not SAFE_ID_RE.match(rec_id):
                self._send_json({"error": "Invalid recording ID"}, 400)
                return
            rp = RECORDINGS_DIR / f"{rec_id}.report.json"
            if not rp.exists():
                self._send_json({"error": "Recording not found"}, 404)
                return
            data = json.loads(rp.read_text(encoding="utf-8"))
            feedback = {
                "heardLive": str(body.get("heardLive", "unknown")),
                "heardInRecording": str(body.get("heardInRecording", "unknown")),
            }
            data["userFeedback"] = feedback
            diag_snap = data.get("diagnosticsSnapshot") or diagnostics.collect_full_diagnostics()
            data["diagnosis"] = analyzer.build_diagnosis(
                data["summary"], data["telemetry"], diag_snap, feedback
            )
            rp.write_text(json.dumps(data, indent=2), encoding="utf-8")
            self._send_json(data)
            return

        self.send_error(HTTPStatus.NOT_FOUND)

    def do_DELETE(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        if path.startswith("/api/recordings/"):
            rec_id = path[len("/api/recordings/"):].strip("/")
            if not SAFE_ID_RE.match(rec_id):
                self._send_json({"error": "Invalid recording ID"}, 400)
                return
            removed = 0
            for suffix in (".wav", ".telemetry.json", ".report.json"):
                fp = RECORDINGS_DIR / f"{rec_id}{suffix}"
                if fp.exists():
                    fp.unlink()
                    removed += 1
            self._send_json({"ok": True, "removedFiles": removed})
            return
        self.send_error(HTTPStatus.NOT_FOUND)


def create_server(host: str = "127.0.0.1", preferred_port: int = 8765) -> tuple:
    """Bind ThreadingHTTPServer to preferred_port, falling back to the next free local port."""
    for port in list(range(preferred_port, preferred_port + 20)) + [0]:
        try:
            srv = ThreadingHTTPServer((host, port), SoundCheckerHandler)
            actual_port = srv.server_address[1]
            return srv, actual_port
        except OSError:
            continue
    raise OSError(f"Could not bind local server on {host} near port {preferred_port}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Windows Sound Checker Web Dashboard")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()

    srv, actual_port = create_server(args.host, args.port)
    url = f"http://{args.host}:{actual_port}"
    print(f"Sound Checker running at {url}")
    print("Press Ctrl+C to stop.")

    if not args.no_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()

    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping Sound Checker...")
    finally:
        srv.server_close()


if __name__ == "__main__":
    main()
