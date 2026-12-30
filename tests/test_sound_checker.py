"""End-to-end verification tests for Windows Sound Checker."""

import array
import io
import json
import math
import subprocess
import sys
import tempfile
import time
import urllib.request
import wave
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR / "src"))

import analyzer  # noqa: E402
import diagnostics  # noqa: E402
import server  # noqa: E402


def _write_wav(path: Path, samples_float: list, sr: int = 48000) -> None:
    pcm = array.array("h", (max(-32768, min(32767, int(round(x * 32767.0)))) for x in samples_float))
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())


def test_dsp_analyzer_synthetic() -> None:
    sr = 48000
    dur = 3.0
    n = int(sr * dur)

    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)

        # 1. Clean 440 Hz tone
        clean = [0.25 * math.sin(2.0 * math.pi * 440.0 * i / sr) for i in range(n)]
        clean_wav = tmp_dir / "clean.wav"
        _write_wav(clean_wav, clean, sr)
        rep_clean = analyzer.analyze_recording(
            clean_wav,
            {
                "mode": "loopback",
                "toneHz": 440.0,
                "deviceName": "Test Speakers",
                "defaultPeriodMs": 10.0,
                "maxPacketGapMs": 10.2,
                "maxTimerJitterMs": 1.2,
                "wasapiDiscontinuities": 0,
                "wasapiEvents": [],
                "jitterSpikes": [],
            },
            {"riskFlags": []},
        )
        assert rep_clean["summary"]["counts"]["dropouts"] == 0, rep_clean["summary"]
        assert rep_clean["summary"]["counts"]["toneGlitches"] == 0, rep_clean["summary"]
        assert rep_clean["summary"]["toneReport"]["purityPercent"] == 100.0
        assert rep_clean["diagnosis"]["status"] == "clean"

        # 1b. Clean loopback + user heard live "puf puf" -> hardware_suspect
        rep_hw = analyzer.build_diagnosis(
            rep_clean["summary"],
            {"mode": "loopback", "toneHz": 0.0, "deviceName": "Speakers (Realtek)", "defaultPeriodMs": 10.0},
            {"riskFlags": []},
            {"heardLive": "yes", "heardInRecording": "no"},
        )
        assert rep_hw["status"] == "hardware_suspect", rep_hw

        # 1c. PCI Audio Controller with MSISupported = 0 triggers MSI fix recommendation
        rep_msi = analyzer.build_diagnosis(
            rep_clean["summary"],
            {"mode": "loopback", "toneHz": 440.0, "deviceName": "Speakers", "defaultPeriodMs": 10.0},
            {
                "pciAudioMsi": [{"name": "Intel High Definition Audio Controller", "msiSupported": 0}],
                "codecPower": [{"driver": "Realtek Audio", "aggressiveSleep": True}],
                "riskFlags": [],
            },
            {},
        )
        assert any("Message Signaled Interrupts" in fx["title"] for fx in rep_msi["fixes"]), rep_msi["fixes"]
        assert any("MSISupported = 0" in ev for ev in rep_msi["evidence"]), rep_msi["evidence"]

        # 2. Glitched audio: 25ms dropout at 1.0s + hard click at 1.8s + DC puf-thump at 2.4s
        glitched = list(clean)
        for i in range(int(1.00 * sr), int(1.025 * sr)):
            glitched[i] = 0.0
        glitched[int(1.80 * sr)] = 0.75
        glitched[int(1.80 * sr) + 1] = -0.65
        for i in range(int(2.40 * sr), int(2.415 * sr)):
            glitched[i] = max(-0.95, min(0.95, glitched[i] + 0.35))

        glitch_wav = tmp_dir / "glitched.wav"
        _write_wav(glitch_wav, glitched, sr)
        rep_gl = analyzer.analyze_recording(
            glitch_wav,
            {
                "mode": "loopback",
                "toneHz": 0.0,
                "deviceName": "Test Speakers",
                "defaultPeriodMs": 10.0,
                "maxPacketGapMs": 72.0,
                "maxTimerJitterMs": 18.0,
                "wasapiDiscontinuities": 1,
                "wasapiEvents": [
                    {
                        "timeSec": 1.01,
                        "type": "wasapi_discontinuity",
                        "valueMs": 25.0,
                        "detail": "Test discontinuity",
                    }
                ],
                "jitterSpikes": [
                    {
                        "timeSec": 1.005,
                        "type": "timer_stall",
                        "valueMs": 18.0,
                        "detail": "Test stall",
                    }
                ],
            },
            {"riskFlags": []},
        )
        c = rep_gl["summary"]["counts"]
        assert c["dropouts"] >= 1, f"Expected dropout, got {c}"
        assert c["clicks"] >= 1, f"Expected click, got {c}"
        assert c["pufThumps"] >= 1, f"Expected puf thump, got {c}"
        assert rep_gl["summary"]["correlatedGlitches"] >= 1, rep_gl["summary"]
        assert rep_gl["diagnosis"]["status"] == "critical", rep_gl["diagnosis"]
        print("[PASS] Synthetic DSP & diagnosis tests passed:", c)

        # 3. Stereo one-sided channel cutout + crackle burst test
        stereo_wav = tmp_dir / "stereo_cutout.wav"
        stereo_pcm = array.array("h")
        for i in range(int(sr * 1.5)):
            val = int(round(0.25 * math.sin(2.0 * math.pi * 440.0 * i / sr) * 32767.0))
            # Right channel drops out between 0.50s and 0.60s
            r_val = 0 if int(0.50 * sr) <= i < int(0.60 * sr) else val
            # Inject sharp crackle cluster around 1.00s
            if int(1.00 * sr) <= i < int(1.004 * sr) and (i % 12 == 0):
                val = 22000 if (i % 24 == 0) else -22000
                r_val = val
            stereo_pcm.append(val)
            stereo_pcm.append(r_val)
        with wave.open(str(stereo_wav), "wb") as wf:
            wf.setnchannels(2)
            wf.setsampwidth(2)
            wf.setframerate(sr)
            wf.writeframes(stereo_pcm.tobytes())
        rep_st = analyzer.analyze_recording(
            stereo_wav,
            {"mode": "loopback", "toneHz": 0.0, "deviceName": "Stereo Speakers", "defaultPeriodMs": 10.0, "maxPacketGapMs": 10.5, "maxTimerJitterMs": 1.0, "wasapiDiscontinuities": 0, "wasapiEvents": [], "jitterSpikes": []},
            {"riskFlags": []},
        )
        sc = rep_st["summary"]["counts"]
        assert sc["channelDrops"] >= 1, f"Expected stereo channel drop, got {sc}"
        assert sc["crackleBursts"] >= 1, f"Expected crackle burst, got {sc}"
        print("[PASS] Stereo channel cutout & crackle burst tests passed:", sc)


def test_diagnostics_and_live_wasapi_manager() -> None:
    diag = diagnostics.collect_full_diagnostics()
    assert len(diag["wasapi"]["renderDevices"]) >= 1, "No render devices detected"
    print(f"[PASS] Diagnostics OK ({len(diag['drivers'])} drivers, {len(diag['riskFlags'])} risk flags)")

    # Run a real 2-second WASAPI loopback capture via RecordingManager
    mgr = server.RecordingManager()
    st0 = mgr.start(mode="loopback", device_id="", duration_sec=2.0, tone_hz=0.0, label="E2E Self-Test")
    rec_id = st0["recordingId"]
    assert st0["state"] == "recording"

    report = None
    for _ in range(80):
        st = mgr.get_status()
        if st["state"] == "done":
            report = st["report"]
            break
        if st["state"] == "error":
            raise RuntimeError("Recording failed: " + st["error"])
        time.sleep(0.2)

    assert report is not None, "Recording did not complete in time"
    wav_path = server.RECORDINGS_DIR / f"{rec_id}.wav"
    assert wav_path.exists() and wav_path.read_bytes()[:4] == b"RIFF"
    print(
        f"[PASS] Live WASAPI loopback capture + analysis OK: {rec_id} "
        f"({report['summary']['durationSec']}s, maxPacketGap={report['summary']['maxPacketGapMs']}ms, "
        f"maxTimerJitter={report['summary']['maxTimerJitterMs']}ms)"
    )

    # Verify saved recording appears in list_saved_recordings()
    saved = server.list_saved_recordings()
    assert any(r["id"] == rec_id for r in saved), "Recording not listed"

    # Verify static files exist and are non-empty
    for rel in ("index.html", "app.js", "styles.css"):
        fp = server.STATIC_DIR / rel
        assert fp.exists() and fp.stat().st_size > 200, f"Missing static asset: {rel}"
    print("[PASS] Static UI assets verified")

    # Clean up test recording artifacts
    for suffix in (".wav", ".telemetry.json", ".report.json"):
        fp = server.RECORDINGS_DIR / f"{rec_id}{suffix}"
        if fp.exists():
            fp.unlink()
    print("[PASS] Test recording cleaned up")


def test_http_handler_routes() -> None:
    """Smoke-test SoundCheckerHandler GET/POST routing with an in-memory mock transport."""

    class _MockHandler(server.SoundCheckerHandler):
        def __init__(self, method: str, path: str, body: bytes = b""):
            self.command = method
            self.path = path
            self.request_version = "HTTP/1.1"
            self.headers = {"Content-Length": str(len(body))}
            self.rfile = io.BytesIO(body)
            self.wfile = io.BytesIO()
            self.responses = []

        def send_response(self, code, message=None):
            self.responses.append(code)

        def send_header(self, keyword, value):
            pass

        def end_headers(self):
            pass

    h_root = _MockHandler("GET", "/")
    h_root.do_GET()
    assert h_root.responses[0] == 200 and b"Windows Sound Checker" in h_root.wfile.getvalue()

    h_recs = _MockHandler("GET", "/api/recordings")
    h_recs.do_GET()
    assert h_recs.responses[0] == 200 and "recordings" in json.loads(h_recs.wfile.getvalue().decode())

    h_stat = _MockHandler("GET", "/api/record/status")
    h_stat.do_GET()
    assert h_stat.responses[0] == 200 and json.loads(h_stat.wfile.getvalue().decode())["state"] == "idle"

    h_af = _MockHandler("GET", "/api/autofix/status")
    h_af.do_GET()
    assert h_af.responses[0] == 200 and "dpcPower" in json.loads(h_af.wfile.getvalue().decode())
    print("[PASS] HTTP handler routes (including /api/autofix/status) verified")


if __name__ == "__main__":
    test_dsp_analyzer_synthetic()
    test_diagnostics_and_live_wasapi_manager()
    test_http_handler_routes()
    print("\nALL SOUND CHECKER TESTS PASSED!")
