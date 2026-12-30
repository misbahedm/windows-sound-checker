"""Pure-Python DSP audio glitch analyzer & root-cause diagnosis engine."""

import array
import math
import statistics
import wave
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


SCALE_16 = 32768.0


def _db(val: float) -> float:
    if val <= 1e-9:
        return -96.0
    return round(20.0 * math.log10(val), 1)


def _merge_events(events: List[Dict[str, Any]], gap_sec: float = 0.06) -> List[Dict[str, Any]]:
    """Merge adjacent events of the same type within gap_sec."""
    if not events:
        return []
    events.sort(key=lambda e: (e["timeSec"], e["type"]))
    merged: List[Dict[str, Any]] = []
    for ev in events:
        if (
            merged
            and merged[-1]["type"] == ev["type"]
            and (ev["timeSec"] - (merged[-1]["timeSec"] + merged[-1].get("durationMs", 0) / 1000.0)) <= gap_sec
        ):
            prev = merged[-1]
            end_t = max(
                prev["timeSec"] + prev.get("durationMs", 0) / 1000.0,
                ev["timeSec"] + ev.get("durationMs", 0) / 1000.0,
            )
            prev["durationMs"] = round((end_t - prev["timeSec"]) * 1000.0, 1)
            prev["severityScore"] = max(prev.get("severityScore", 1.0), ev.get("severityScore", 1.0))
            if ev.get("valueMs", 0) > prev.get("valueMs", 0):
                prev["valueMs"] = ev["valueMs"]
        else:
            merged.append(dict(ev))
    return merged


def _detect_cadence(event_times: List[float]) -> Optional[Dict[str, Any]]:
    """Check if glitches repeat at a regular periodic interval (typical of DPC polling or power cycling)."""
    if len(event_times) < 4:
        return None
    times = sorted(event_times)
    intervals = [times[i] - times[i - 1] for i in range(1, len(times)) if 0.08 <= (times[i] - times[i - 1]) <= 3.0]
    if len(intervals) < 3:
        return None
    med = statistics.median(intervals)
    if med <= 0:
        return None
    near = [iv for iv in intervals if abs(iv - med) <= med * 0.25]
    if len(near) >= max(3, int(len(intervals) * 0.6)):
        return {
            "isPeriodic": True,
            "intervalMs": round(med * 1000.0, 1),
            "matches": len(near),
            "totalIntervals": len(intervals),
        }
    return None


def analyze_recording(
    wav_path: Path,
    telemetry: Dict[str, Any],
    diagnostics: Optional[Dict[str, Any]] = None,
    user_feedback: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    """Run waveform DSP glitch detection + telemetry correlation + root-cause diagnosis."""
    with wave.open(str(wav_path), "rb") as wf:
        channels = wf.getnchannels()
        sampwidth = wf.getsampwidth()
        sample_rate = wf.getframerate()
        n_frames = wf.getnframes()
        raw = wf.readframes(n_frames)

    if sampwidth != 2:
        raise ValueError(f"Expected 16-bit PCM WAV, got {sampwidth * 8}-bit")

    samples = array.array("h")
    samples.frombytes(raw)
    if channels == 2:
        # Build mono mix quickly via interleaved slices
        left = samples[0::2]
        right = samples[1::2]
        mono = array.array("f", ((left[i] + right[i]) * (0.5 / SCALE_16) for i in range(len(left))))
    else:
        mono = array.array("f", (s / SCALE_16 for s in samples))

    total_samples = len(mono)
    duration_sec = total_samples / float(sample_rate) if sample_rate > 0 else 0.0

    # --- 1. 5ms window analysis ---
    win_size = max(1, int(sample_rate * 0.005))  # 5ms = 240 samples at 48kHz
    n_wins = total_samples // win_size

    win_rms: List[float] = []
    win_peak: List[float] = []
    win_mean: List[float] = []
    win_max_diff: List[float] = []
    win_zcr: List[float] = []
    win_zero_run_max: List[int] = []
    win_clip_count: List[int] = []

    overall_sq = 0.0
    overall_peak = 0.0
    clip_events: List[Dict[str, Any]] = []

    for w in range(n_wins):
        start = w * win_size
        end = start + win_size
        seg = mono[start:end]

        sq_sum = 0.0
        s_sum = 0.0
        pk = 0.0
        max_d = 0.0
        zcr = 0
        zero_run = 0
        max_zr = 0
        clips = 0
        prev = seg[0]

        for x in seg:
            ax = abs(x)
            sq_sum += x * x
            s_sum += x
            if ax > pk:
                pk = ax
            d = abs(x - prev)
            if d > max_d:
                max_d = d
            if (x >= 0.0 and prev < 0.0) or (x < 0.0 and prev >= 0.0):
                zcr += 1
            if ax < 0.00015:
                zero_run += 1
                if zero_run > max_zr:
                    max_zr = zero_run
            else:
                zero_run = 0
            if ax >= 0.992:
                clips += 1
            prev = x

        rms = math.sqrt(sq_sum / win_size)
        overall_sq += sq_sum
        if pk > overall_peak:
            overall_peak = pk

        win_rms.append(rms)
        win_peak.append(pk)
        win_mean.append(s_sum / win_size)
        win_max_diff.append(max_d)
        win_zcr.append(zcr)
        win_zero_run_max.append(max_zr)
        win_clip_count.append(clips)

        if clips >= 4:
            clip_events.append({
                "timeSec": round(w * 0.005, 3),
                "durationMs": 5.0,
                "type": "clipping",
                "label": "Audio Clipping / Distortion",
                "severity": "medium",
                "severityScore": 2.0,
                "detail": f"Signal hit digital ceiling ({clips} saturated samples in 5ms)",
            })

    overall_rms = math.sqrt(overall_sq / max(1, total_samples))
    active_wins = sum(1 for r in win_rms if r >= 0.004)
    active_pct = round((active_wins / max(1, n_wins)) * 100.0, 1)

    # --- 1b. Stereo Left/Right Channel Cutout Detector ---
    channel_drop_events: List[Dict[str, Any]] = []
    if channels == 2 and n_wins > 20:
        # Check every 20ms (4x 5ms windows) for one channel going dead while the other plays loudly
        ch_step = win_size * 4
        n_ch_wins = len(left) // ch_step
        for cw in range(2, n_ch_wins - 2):
            s0 = cw * ch_step
            s1 = s0 + ch_step
            l_seg = left[s0:s1]
            r_seg = right[s0:s1]
            l_rms = math.sqrt(sum((v / SCALE_16) ** 2 for v in l_seg) / ch_step)
            r_rms = math.sqrt(sum((v / SCALE_16) ** 2 for v in r_seg) / ch_step)
            # Only flag sudden one-sided cutout (previously both channels active, now one drops >24dB below other)
            if (l_rms > 0.025 and r_rms < 0.0012) or (r_rms > 0.025 and l_rms < 0.0012):
                # Check previous 20ms window to avoid intentional hard-panned stereo music tracks
                p0 = (cw - 1) * ch_step
                pl = math.sqrt(sum((v / SCALE_16) ** 2 for v in left[p0:s0]) / ch_step)
                pr = math.sqrt(sum((v / SCALE_16) ** 2 for v in right[p0:s0]) / ch_step)
                if pl > 0.015 and pr > 0.015:
                    side = "Right" if r_rms < 0.0012 else "Left"
                    channel_drop_events.append({
                        "timeSec": round(cw * 0.02, 3),
                        "durationMs": 20.0,
                        "type": "channel_drop",
                        "label": f"{side} Channel Cutout",
                        "severity": "high",
                        "severityScore": 3.6,
                        "detail": f"{side} stereo channel suddenly dropped out while opposite channel stayed active",
                    })

    # --- 1c. High-Frequency Crackle / Static Burst Detector ---
    crackle_events: List[Dict[str, Any]] = []
    if n_wins > 24:
        for w in range(6, n_wins - 6):
            # Look for clusters of sharp micro-jumps inside a 5ms window (classic static/crackle)
            if win_rms[w] > 0.006:
                start = w * win_size
                seg = mono[start : start + win_size]
                spike_thresh = max(0.06, win_rms[w] * 2.4)
                sharp_steps = sum(1 for k in range(1, len(seg)) if abs(seg[k] - seg[k - 1]) > spike_thresh)
                if sharp_steps >= 6:
                    nbr_diffs = statistics.median(win_max_diff[w - 6 : w - 1] + win_max_diff[w + 2 : w + 7])
                    if win_max_diff[w] > max(0.09, nbr_diffs * 2.6):
                        crackle_events.append({
                            "timeSec": round(w * 0.005, 3),
                            "durationMs": 5.0,
                            "type": "crackle_burst",
                            "label": "Static / Crackle Burst",
                            "severity": "medium",
                            "severityScore": 2.9,
                            "detail": f"Detected {sharp_steps} rapid high-frequency impulse spikes in 5 ms",
                        })

    # --- 2. Dropout / Buffer Underrun Detector ---
    test_pattern = str(telemetry.get("testPattern") or ("tone" if float(telemetry.get("toneHz") or 0) > 0 else "none")).lower()
    dropout_events: List[Dict[str, Any]] = []
    # Skip full-silence gap check during intentional wakeup silence cycles
    if test_pattern != "wakeup":
        # 2a. Full silent gap during active audio (5ms to 450ms)
        i = 0
        while i < n_wins:
            if win_rms[i] < 0.0009:
                j = i
                while j < n_wins and win_rms[j] < 0.0009:
                    j += 1
                gap_wins = j - i
                gap_ms = gap_wins * 5.0
                if 5.0 <= gap_ms <= 450.0 and i >= 6 and j <= n_wins - 6:
                    before_rms = sum(win_rms[max(0, i - 20):i]) / min(20, i)
                    after_rms = sum(win_rms[j:min(n_wins, j + 20)]) / min(20, n_wins - j)
                    immediate_before = max(win_rms[max(0, i - 3):i])
                    immediate_after = max(win_rms[j:min(n_wins, j + 3)])
                    if before_rms > 0.012 and after_rms > 0.012 and immediate_before > 0.015 and immediate_after > 0.015:
                        dropout_events.append({
                            "timeSec": round(i * 0.005, 3),
                            "durationMs": round(gap_ms, 1),
                            "type": "dropout",
                            "label": "Audio Dropout / Buffer Gap",
                            "severity": "high",
                            "severityScore": 4.0,
                            "detail": f"Sudden {gap_ms:.0f} ms silence dropout in the middle of active audio",
                        })
                i = j
            else:
                i += 1

    # 2b. Micro-dropouts (flatline digital zero runs >= 1.5ms inside loud audio)
    min_zero_samples = max(48, int(sample_rate * 0.0015))
    for w in range(2, n_wins - 2):
        if win_zero_run_max[w] >= min_zero_samples and win_rms[w] >= 0.0009:
            nbr_rms = 0.5 * (win_rms[w - 1] + win_rms[w + 1])
            if nbr_rms > 0.018:
                zr_ms = (win_zero_run_max[w] / float(sample_rate)) * 1000.0
                dropout_events.append({
                    "timeSec": round(w * 0.005, 3),
                    "durationMs": round(zr_ms, 1),
                    "type": "dropout",
                    "label": "Micro-Dropout (Zero Flatline)",
                    "severity": "high",
                    "severityScore": 3.5,
                    "detail": f"Signal flatlined to exact zero for {zr_ms:.1f} ms during active audio",
                })

    # --- 3. Click / Hard Discontinuity & "Puf-Puf" DC-Thump Detector ---
    pop_events: List[Dict[str, Any]] = []
    click_events: List[Dict[str, Any]] = []

    if n_wins > 24:
        for w in range(6, n_wins - 6):
            # Local neighborhood excluding [w-1, w, w+1]
            nbr_diffs = win_max_diff[w - 6 : w - 1] + win_max_diff[w + 2 : w + 7]
            med_diff = statistics.median(nbr_diffs)
            nbr_rms = statistics.median(win_rms[w - 6 : w - 1] + win_rms[w + 2 : w + 7])

            # Hard digital discontinuity / click (sharp vertical jump disproportionate to window RMS)
            if (
                win_max_diff[w] > 0.14
                and win_max_diff[w] > max(0.08, med_diff * 4.5)
                and (win_max_diff[w] / max(0.005, win_rms[w])) > 3.2
            ):
                click_events.append({
                    "timeSec": round(w * 0.005, 3),
                    "durationMs": 5.0,
                    "type": "click_discontinuity",
                    "label": "Waveform Click / Buffer Cut",
                    "severity": "high",
                    "severityScore": 3.2,
                    "detail": f"Sharp waveform jump ({win_max_diff[w]:.2f} FS, {win_max_diff[w]/max(0.001, med_diff):.1f}x local slope)",
                })

            # Low-frequency "puf" / DC-offset thump (abrupt mean shift of the 5ms window)
            mean_jump = abs(win_mean[w] - win_mean[w - 1])
            nbr_mean_jumps = [
                abs(win_mean[k] - win_mean[k - 1])
                for k in range(w - 5, w + 6)
                if k not in (w - 1, w, w + 1)
            ]
            med_mj = statistics.median(nbr_mean_jumps) if nbr_mean_jumps else 0.0
            if mean_jump > 0.045 and mean_jump > max(0.025, med_mj * 5.0) and mean_jump > nbr_rms * 0.45:
                pop_events.append({
                    "timeSec": round(w * 0.005, 3),
                    "durationMs": 10.0,
                    "type": "puf_thump",
                    "label": "'Puf' Low-Freq Thump / DC Pop",
                    "severity": "high",
                    "severityScore": 3.4,
                    "detail": f"Abrupt DC/sub-bass impulse shift ({mean_jump:.3f} FS) characteristic of buffer reset or pop",
                })

    # --- 4. Built-In Test Signal Purity Check (Clean Tone / Frequency Sweep / Wake-Up Pop) ---
    tone_hz = float(telemetry.get("toneHz") or 0.0)
    tone_events: List[Dict[str, Any]] = []
    tone_report: Optional[Dict[str, Any]] = None
    if (test_pattern == "tone" or (test_pattern == "none" and tone_hz > 0.0)) and n_wins > 120:
        # Ignore first/last 250ms (fade edges)
        margin = 50
        stable_rms = win_rms[margin : n_wins - margin]
        med_tone_rms = statistics.median(stable_rms) if stable_rms else 0.0
        expected_zcr_per_5ms = ((tone_hz or 440.0) * 2.0) * 0.005
        glitched_wins = 0
        if med_tone_rms > 0.01:
            for w in range(margin, n_wins - margin):
                r = win_rms[w]
                z = win_zcr[w]
                rms_dev = abs(r - med_tone_rms) / med_tone_rms
                zcr_dev = abs(z - expected_zcr_per_5ms) / max(1.0, expected_zcr_per_5ms)
                if rms_dev > 0.20 or zcr_dev > 0.35:
                    glitched_wins += 1
                    tone_events.append({
                        "timeSec": round(w * 0.005, 3),
                        "durationMs": 5.0,
                        "type": "tone_glitch",
                        "label": "Clean Tone Distortion / Stutter",
                        "severity": "high",
                        "severityScore": 4.5,
                        "detail": f"Pure {tone_hz:.0f} Hz tone deviated (level {rms_dev*100:.0f}%, pitch/phase {zcr_dev*100:.0f}%)",
                    })
        tone_report = {
            "pattern": "tone",
            "toneHz": tone_hz or 440.0,
            "medianRmsDb": _db(med_tone_rms),
            "glitchedWindows": glitched_wins,
            "purityPercent": round(max(0.0, 100.0 * (1.0 - glitched_wins / max(1, n_wins - 2 * margin))), 2),
        }
    elif test_pattern == "sweep" and n_wins > 120:
        margin = 50
        stable_rms = win_rms[margin : n_wins - margin]
        med_rms = statistics.median(stable_rms) if stable_rms else 0.0
        glitched_wins = 0
        if med_rms > 0.01:
            for w in range(margin, n_wins - margin):
                rms_dev = abs(win_rms[w] - med_rms) / med_rms
                if rms_dev > 0.25:
                    glitched_wins += 1
                    tone_events.append({
                        "timeSec": round(w * 0.005, 3),
                        "durationMs": 5.0,
                        "type": "tone_glitch",
                        "label": "Frequency Sweep Glitch / Level Drop",
                        "severity": "high",
                        "severityScore": 4.3,
                        "detail": f"Continuous 180–1800 Hz sweep deviated in level by {rms_dev*100:.0f}%",
                    })
        tone_report = {
            "pattern": "sweep",
            "toneHz": 0,
            "medianRmsDb": _db(med_rms),
            "glitchedWindows": glitched_wins,
            "purityPercent": round(max(0.0, 100.0 * (1.0 - glitched_wins / max(1, n_wins - 2 * margin))), 2),
        }
    elif test_pattern == "wakeup" and n_wins > 120:
        active_level = [r for r in win_rms if r > 0.02]
        med_rms = statistics.median(active_level) if active_level else 0.0
        tone_report = {
            "pattern": "wakeup",
            "toneHz": 330.0,
            "medianRmsDb": _db(med_rms),
            "glitchedWindows": len(pop_events) + len(click_events),
            "purityPercent": round(max(0.0, 100.0 - (len(pop_events) + len(click_events)) * 5.0), 1),
        }

    # --- 5. Merge Telemetry Events (WASAPI & OS Timer Jitter) ---
    telemetry_events: List[Dict[str, Any]] = []
    for ev in telemetry.get("wasapiEvents", []):
        etype = ev.get("type", "wasapi_event")
        lbl_map = {
            "wasapi_discontinuity": "WASAPI Buffer Discontinuity",
            "packet_gap": "WASAPI Audio Packet Stall",
            "timestamp_error": "WASAPI Clock Timestamp Error",
            "device_pos_jump": "Audio Hardware Position Jump",
        }
        telemetry_events.append({
            "timeSec": round(float(ev.get("timeSec", 0.0)), 3),
            "durationMs": round(float(ev.get("valueMs", 10.0)), 1),
            "valueMs": round(float(ev.get("valueMs", 0.0)), 1),
            "type": etype,
            "label": lbl_map.get(etype, etype),
            "severity": "high" if etype in ("wasapi_discontinuity", "timestamp_error") or ev.get("valueMs", 0) >= 60 else "medium",
            "severityScore": 4.2 if etype == "wasapi_discontinuity" else 3.0,
            "detail": ev.get("detail", ""),
        })

    for ev in telemetry.get("jitterSpikes", []):
        val_ms = float(ev.get("valueMs", 0.0))
        telemetry_events.append({
            "timeSec": round(float(ev.get("timeSec", 0.0)), 3),
            "durationMs": round(val_ms, 1),
            "valueMs": round(val_ms, 1),
            "type": "timer_stall",
            "label": "OS Scheduling / DPC Latency Spike",
            "severity": "high" if val_ms >= 25.0 else "medium",
            "severityScore": 3.5 if val_ms >= 25.0 else 2.2,
            "detail": ev.get("detail", ""),
        })

    merged_dropouts = _merge_events(dropout_events, 0.04)
    merged_pops = _merge_events(pop_events, 0.06)
    merged_clicks = _merge_events(click_events, 0.06)
    merged_ch_drops = _merge_events(channel_drop_events, 0.08)
    merged_crackles = _merge_events(crackle_events, 0.08)
    merged_clips = _merge_events(clip_events, 0.08)
    merged_tone = _merge_events(tone_events, 0.05)
    merged_telem = _merge_events(telemetry_events, 0.08)

    all_events = merged_dropouts + merged_pops + merged_clicks + merged_ch_drops + merged_crackles + merged_tone + merged_clips + merged_telem
    all_events.sort(key=lambda e: e["timeSec"])

    # Correlate waveform glitches with WASAPI/timer stalls
    waveform_glitches = merged_dropouts + merged_pops + merged_clicks + merged_ch_drops + merged_crackles + merged_tone
    system_stalls = [e for e in merged_telem if e["type"] in ("packet_gap", "wasapi_discontinuity", "timer_stall", "device_pos_jump")]
    correlated_count = 0
    for wg in waveform_glitches:
        if any(abs(wg["timeSec"] - st["timeSec"]) <= 0.18 for st in system_stalls):
            correlated_count += 1

    cadence = _detect_cadence([e["timeSec"] for e in (waveform_glitches + [e for e in merged_telem if e["type"] in ("packet_gap", "wasapi_discontinuity")])])

    # --- 6. Build Downsampled Waveform (900 buckets for fast crisp UI rendering) ---
    num_buckets = min(900, max(100, n_wins))
    waveform_bins: List[Dict[str, float]] = []
    if total_samples > 0:
        bucket_len = total_samples / float(num_buckets)
        for b in range(num_buckets):
            s0 = int(b * bucket_len)
            s1 = min(total_samples, max(s0 + 1, int((b + 1) * bucket_len)))
            seg = mono[s0:s1]
            mn = min(seg)
            mx = max(seg)
            # Quick RMS on sub-stride for speed
            step = max(1, (s1 - s0) // 32)
            sub = seg[::step]
            rms_b = math.sqrt(sum(v * v for v in sub) / max(1, len(sub)))
            waveform_bins.append({
                "t": round(s0 / float(sample_rate), 3),
                "min": round(mn, 4),
                "max": round(mx, 4),
                "rms": round(rms_b, 4),
            })

    summary = {
        "durationSec": round(duration_sec, 2),
        "sampleRate": sample_rate,
        "channels": channels,
        "overallRmsDb": _db(overall_rms),
        "overallPeakDb": _db(overall_peak),
        "activeAudioPercent": active_pct,
        "counts": {
            "dropouts": len(merged_dropouts),
            "pufThumps": len(merged_pops),
            "clicks": len(merged_clicks),
            "channelDrops": len(merged_ch_drops),
            "crackleBursts": len(merged_crackles),
            "toneGlitches": len(merged_tone),
            "clipping": len(merged_clips),
            "wasapiDiscontinuities": int(telemetry.get("wasapiDiscontinuities", 0)),
            "packetGaps": sum(1 for e in merged_telem if e["type"] == "packet_gap"),
            "timerStalls": sum(1 for e in merged_telem if e["type"] == "timer_stall"),
            "waveformTotal": len(waveform_glitches),
            "allTotal": len(all_events),
        },
        "clockDriftPpm": round(float(telemetry.get("clockDriftPpm", 0.0)), 1),
        "testPattern": test_pattern,
        "maxPacketGapMs": round(float(telemetry.get("maxPacketGapMs", 0.0)), 1),
        "maxTimerJitterMs": round(float(telemetry.get("maxTimerJitterMs", 0.0)), 1),
        "avgTimerJitterMs": round(float(telemetry.get("avgTimerJitterMs", 0.0)), 2),
        "correlatedGlitches": correlated_count,
        "cadence": cadence,
        "toneReport": tone_report,
    }

    diagnosis = build_diagnosis(summary, telemetry, diagnostics or {}, user_feedback or {})

    return {
        "summary": summary,
        "events": all_events[:250],
        "waveform": waveform_bins,
        "telemetry": telemetry,
        "diagnosis": diagnosis,
        "userFeedback": user_feedback or {},
    }


def build_diagnosis(
    summary: Dict[str, Any],
    telemetry: Dict[str, Any],
    diagnostics: Dict[str, Any],
    user_feedback: Dict[str, str],
) -> Dict[str, Any]:
    """Produce a plain-English root-cause diagnosis and prioritized fix plan."""
    counts = summary["counts"]
    mode = telemetry.get("mode", "loopback")
    tone_hz = float(telemetry.get("toneHz") or 0.0)
    active_pct = summary["activeAudioPercent"]
    max_gap_ms = summary["maxPacketGapMs"]
    max_jitter_ms = summary["maxTimerJitterMs"]
    default_period = float(telemetry.get("defaultPeriodMs") or 10.0)

    heard_live = (user_feedback.get("heardLive") or "unknown").lower()
    heard_rec = (user_feedback.get("heardInRecording") or "unknown").lower()

    evidence: List[str] = []
    fixes: List[Dict[str, Any]] = []

    has_wasapi_stalls = counts["wasapiDiscontinuities"] > 0 or counts["packetGaps"] > 0 or max_gap_ms >= max(45.0, default_period * 4.5)
    has_timer_stalls = counts["timerStalls"] > 0 or max_jitter_ms >= 15.0
    has_waveform_glitches = counts["waveformTotal"] > 0
    has_clipping = counts["clipping"] >= 3 or float(telemetry.get("maxRawPeak", 0)) >= 0.998

    # Gather machine context
    risk_flags = diagnostics.get("riskFlags", [])
    has_realtek = any("realtek" in (f.get("title", "")).lower() for f in risk_flags) or "realtek" in (telemetry.get("deviceName", "")).lower()
    virtual_drivers = [f["title"].replace("Virtual Audio Driver Present: ", "") for f in risk_flags if "Virtual Audio Driver" in f.get("title", "")]
    legacy_msi_controllers = [c for c in diagnostics.get("pciAudioMsi", []) if c.get("msiSupported") == 0]
    has_legacy_msi = bool(legacy_msi_controllers) or any("msi interrupt mode off" in (f.get("title", "")).lower() for f in risk_flags)
    has_codec_sleep = any(c.get("aggressiveSleep") for c in diagnostics.get("codecPower", [])) or any("aggressive idle sleep" in (f.get("title", "")).lower() for f in risk_flags)
    fx_enabled = diagnostics.get("audioEnhancements", {}).get("enhancementsDisabled") is False
    power_name = diagnostics.get("powerPlan", {}).get("name", "")

    # Build factual evidence bullets
    if active_pct < 3.0 and tone_hz <= 0:
        evidence.append(f"Almost no audio signal was detected ({active_pct}% active, peak {summary['overallPeakDb']} dBFS).")
    else:
        evidence.append(f"Captured {summary['durationSec']}s of audio ({active_pct}% active, peak {summary['overallPeakDb']} dBFS) on {telemetry.get('deviceName', 'default device')}.")

    if counts["dropouts"] > 0:
        evidence.append(f"Detected {counts['dropouts']} audio dropout(s) / buffer underrun gap(s) inside active sound.")
    if counts["pufThumps"] > 0:
        evidence.append(f"Detected {counts['pufThumps']} low-frequency 'puf' thump / DC-pop impulse(s).")
    if counts["clicks"] > 0:
        evidence.append(f"Detected {counts['clicks']} hard waveform click / buffer-cut discontinuity event(s).")
    if counts.get("channelDrops", 0) > 0:
        evidence.append(f"Detected {counts['channelDrops']} one-sided Left/Right stereo channel cutout(s) (common sign of loose 3.5mm jack or stereo codec glitch).")
    if counts.get("crackleBursts", 0) > 0:
        evidence.append(f"Detected {counts['crackleBursts']} high-frequency crackle / static burst(s).")
    if abs(float(summary.get("clockDriftPpm", 0.0))) >= 1500.0:
        evidence.append(f"Hardware audio clock drifted by {summary['clockDriftPpm']} ppm relative to wall clock (can cause video/audio desync or periodic buffer drops).")
    if counts["toneGlitches"] > 0 and summary.get("toneReport"):
        evidence.append(f"Pure {tone_hz:.0f} Hz test tone had {counts['toneGlitches']} distortion/stutter event(s) (purity {summary['toneReport']['purityPercent']}%).")
    if counts["wasapiDiscontinuities"] > 0:
        evidence.append(f"Windows WASAPI explicitly reported {counts['wasapiDiscontinuities']} DATA_DISCONTINUITY error(s).")
    if has_wasapi_stalls:
        evidence.append(f"WASAPI audio packets stalled up to {max_gap_ms} ms (normal device period is {default_period} ms).")
    if has_timer_stalls:
        evidence.append(f"OS thread scheduling / DPC latency spiked up to {max_jitter_ms} ms ({counts['timerStalls']} stall(s) >= 10 ms).")
    if summary.get("cadence"):
        cad = summary["cadence"]
        evidence.append(f"Glitches repeated rhythmically roughly every {cad['intervalMs']} ms — strong sign of a periodic driver/power/DPC poll.")
    if has_realtek:
        evidence.append("Output runs through Realtek High Definition Audio.")
    if has_legacy_msi:
        ctrl_names = ", ".join(c["name"] for c in legacy_msi_controllers[:2]) if legacy_msi_controllers else "High Definition Audio Controller"
        evidence.append(f"PCI Audio Controller has Message Signaled Interrupts OFF (MSISupported = 0, legacy IRQ): {ctrl_names}.")
    if has_codec_sleep:
        evidence.append("Audio codec driver has aggressive D3 idle power-saving sleep enabled (IdlePowerState = 03).")
    if virtual_drivers:
        evidence.append(f"Virtual audio drivers installed: {', '.join(virtual_drivers)}.")

    # Decide root-cause verdict
    if active_pct < 3.0 and tone_hz <= 0 and not has_wasapi_stalls:
        status = "no_audio"
        where = "No Audio Captured"
        confidence = "Low"
        headline = "Very little audio was playing during this capture — play your video (or run the Built-In Clean Tone Test) and record again."
    elif has_waveform_glitches or has_wasapi_stalls or (heard_rec == "yes"):
        status = "critical" if (has_waveform_glitches or counts["wasapiDiscontinuities"] > 0 or max_gap_ms >= 65.0) else "warning"
        if tone_hz > 0:
            where = "Windows Audio Engine / Audio Driver / System DPC Latency (System-Wide)"
            confidence = "High"
            headline = (
                "Confirmed SYSTEM-WIDE audio stutter/buffering inside Windows! Even the pure test tone glitched "
                "— this rules out your browser, YouTube, and video files."
            )
        elif has_wasapi_stalls and has_timer_stalls:
            where = "System DPC Latency / Driver Starvation (Windows Audio Engine)"
            confidence = "High"
            headline = (
                f"Detected audio stalls (up to {max_gap_ms} ms packet gaps) alongside OS scheduling spikes "
                f"(up to {max_jitter_ms} ms). A driver or power-management stall is starving Windows audio buffers!"
            )
        elif has_waveform_glitches:
            where = "Windows Digital Audio Pipeline (Driver, Virtual Audio, or Video Decoder)"
            confidence = "High"
            headline = (
                f"Captured {counts['waveformTotal']} glitch(es) directly in the digital output stream! "
                "Because the glitch is inside the recording, it is a Windows software/driver/decoder problem — NOT broken speakers."
            )
        else:
            where = "Windows Audio Engine / Driver Timing Jitter"
            confidence = "Medium"
            headline = (
                f"Audio delivery stalled up to {max_gap_ms} ms between packets. "
                "The audio driver or system latency is delaying audio buffers, causing 'puf puf' / buffering stutters."
            )
    elif heard_live == "yes" and heard_rec in ("no", "unknown") and mode == "loopback":
        status = "hardware_suspect"
        where = "Downstream of Windows (Audio Driver Buffer / Codec Power-Saving / Cable / Speaker)"
        confidence = "High" if heard_rec == "no" else "Medium"
        headline = (
            "The digital audio inside Windows was CLEAN, yet you heard 'puf puf' out of your speakers! "
            "This pinpoints the problem downstream: Realtek/codec power-saving pop, audio driver buffer, USB/Bluetooth transport, or speaker/jack."
        )
    elif has_clipping:
        status = "warning"
        where = "Audio Overdrive / Digital Clipping"
        confidence = "Medium"
        headline = "No dropouts detected, but the output audio is digitally clipping (hitting 0 dBFS), which causes crackling/popping."
    else:
        status = "clean"
        where = "Digital Output Clean During This Test"
        confidence = "Medium" if heard_live == "unknown" else "High"
        headline = (
            "No stutters, dropouts, or timing stalls were captured in Windows digital audio during this test. "
            "Replay the recording below and tell the checker if you STILL heard 'puf puf' live from your speakers."
        )

    # --- Build Prioritized Fix Checklist ---
    if status == "no_audio":
        fixes.append({
            "priority": "Step 1",
            "title": "Run the 8-Second Clean Tone Test (or Play a Video While Recording)",
            "why": "We need active sound flowing through your default speakers to measure dropouts and 'puf puf' transients.",
            "steps": [
                "Click 'Clean Tone Test (8s)' to test Windows audio independently of your browser/video player.",
                "Or start playing a video where you hear the 'puf puf' stutter, then click 'Record Video Output (15s)'.",
            ],
            "action": "run_tone_test",
            "actionLabel": "Run 8s Clean Tone Test",
        })
        return {"status": status, "whereIsProblem": where, "confidence": confidence, "headline": headline, "evidence": evidence, "fixes": fixes}

    # Suggest 1-Click Auto-Fix right at the top whenever audio/DPC issues are detected
    if status in ("critical", "warning", "hardware_suspect") or has_legacy_msi or has_codec_sleep or fx_enabled:
        fixes.append({
            "priority": "Auto-Fix (1-Click)",
            "title": "Automatically Apply Core Windows Audio & DPC Latency Fixes",
            "why": "Applies CPU Low-Latency & Core Unpark (Idle Demote/Promote=100%, Unpark=100%, USB/PCIe/Disk power), PCI Audio MSI Mode, Codec Idle-Sleep fix, Audio Enhancements OFF, and Windows MPO OFF in one click — with automatic backup and 1-click Restore Defaults.",
            "steps": [
                "Click 'Auto-Fix Audio Now' and approve the Windows Administrator (UAC) prompt.",
                "CPU/DPC latency & Audio Enhancements take effect immediately; restart PC if prompted for MSI / MPO changes.",
                "Run another 8s Clean Tone Test to verify the improvement (or click 'Restore Defaults' anytime to undo).",
            ],
            "action": "run_autofix",
            "actionLabel": "Auto-Fix Audio Now",
        })

    # Suggest Clean Tone Test if they only did video loopback so far
    if tone_hz <= 0 and mode == "loopback":
        fixes.append({
            "priority": "Diagnostic Next Step",
            "title": "Run the 8-Second Built-In Clean Tone Test to Isolate Browser vs Windows",
            "why": "If the pure 440 Hz tone ALSO stutters, the bug is 100% a Windows driver/latency issue. If the pure tone is perfectly smooth, the bug is your browser/video player GPU hardware acceleration!",
            "steps": [
                "Pause your video so nothing else is playing.",
                "Click 'Clean Tone Test (8s)' above and listen closely for any 'puf puf' or hiccup.",
            ],
            "action": "run_tone_test",
            "actionLabel": "Run 8s Clean Tone Test",
        })

    # PCI Message Signaled Interrupts (MSI mode) fix — works on ALL motherboard brands!
    if has_legacy_msi:
        ctrl_names = ", ".join(c["name"] for c in legacy_msi_controllers[:2]) if legacy_msi_controllers else "High Definition Audio Controller"
        fixes.append({
            "priority": "Fix #1 (High Impact)",
            "title": f"Enable Message Signaled Interrupts (MSI Mode) on {ctrl_names}",
            "why": "MSI (Message Signaled Interrupts — a standard Windows PCIe feature for ALL motherboard brands, not the MSI brand) is OFF (MSISupported = 0). Legacy shared IRQs cause audio DMA stalls, 'puf puf' pops, and WASAPI DATA_DISCONTINUITY errors.",
            "steps": [
                "Back up your Registry first, or use the open-community 'MSI Utility v3' tool (Run as Administrator).",
                "Locate every 'High Definition Audio Controller' entry and enable MSI mode (sets MSISupported = 1 in PCI Device Parameters\\Interrupt Management\\MessageSignaledInterruptProperties).",
                "Click Apply, RESTART your PC, and run another 8s Clean Tone Test in Sound Checker.",
            ],
            "action": "open_devmgmt",
            "actionLabel": "Open Device Manager",
        })

    # Realtek-specific fixes (very high relevance for "puf puf" sound!)
    if has_realtek:
        fixes.append({
            "priority": "Fix #1 (High Impact)",
            "title": "Switch Realtek Driver to Microsoft Generic 'High Definition Audio Device' (or Update Realtek Driver)",
            "why": "Outdated or buggy Realtek drivers on Windows 11 are the #1 cause of 'puf puf' popping, buffer underruns, and audio codec sleep/wake clicks. Switching temporarily to Microsoft's built-in HD Audio driver tests this in 60 seconds.",
            "steps": [
                "Open Device Manager -> expand 'Sound, video and game controllers'.",
                "Right-click 'Realtek(R) Audio' -> Update driver -> 'Browse my computer for drivers' -> 'Let me pick from a list of available drivers'.",
                "Select 'High Definition Audio Device' (Microsoft) -> Next -> Restart PC and re-test in Sound Checker.",
                "If Microsoft's driver fixes the 'puf puf', keep it OR download the latest Realtek UAD driver from your motherboard/laptop manufacturer.",
            ],
            "action": "open_devmgmt",
            "actionLabel": "Open Device Manager",
        })

    # Virtual audio drivers conflict
    if virtual_drivers:
        fixes.append({
            "priority": "Fix #2 (High Impact)",
            "title": f"Temporarily Disable Virtual Audio Drivers ({', '.join(virtual_drivers[:3])})",
            "why": "Virtual audio drivers hook into the Windows kernel audio stack and can cause 50–100ms WASAPI packet stalls and clock drift.",
            "steps": [
                "Open Device Manager -> 'Sound, video and game controllers'.",
                f"Right-click and Disable: {', '.join(virtual_drivers[:4])}.",
                "Restart Windows Audio (or reboot) and run another 10s test in Sound Checker to check if packet stalls disappear.",
            ],
            "action": "open_devmgmt",
            "actionLabel": "Open Device Manager",
        })

    # Sample rate + Exclusive mode + Enhancements
    fixes.append({
        "priority": "Fix #3",
        "title": "Reset Speaker Format (24-bit 48000 Hz), Disable Exclusive Mode & Spatial Sound",
        "why": "Sample-rate resampling, Spatial Sound, or Exclusive Mode contention causes buffer resets that sound like 'puf puf'.",
        "steps": [
            "Open classic Sound Control Panel (mmsys.cpl) -> Playback tab -> double-click your Speakers.",
            "Advanced tab: set Default Format to '24 bit, 48000 Hz (Studio Quality)' (or try '16 bit, 48000 Hz' if already on 24-bit).",
            "Uncheck 'Allow applications to take exclusive control of this device'.",
            "Spatial sound tab: set to 'Off'. Enhancements tab (if present): check 'Disable all enhancements'. Click Apply.",
        ],
        "action": "open_mmsys",
        "actionLabel": "Open Sound Control Panel",
    })

    # Power management / DPC latency / USB / Realtek idle power
    if has_wasapi_stalls or has_timer_stalls or status == "hardware_suspect" or "power saver" in power_name.lower():
        fixes.append({
            "priority": "Fix #4",
            "title": "Stop Power-Saving Audio Stalls (High Performance Plan + Disable USB/PCIe Power Saving)",
            "why": "Aggressive CPU C-states, PCIe Link State Power Management, and USB Selective Suspend cause both DPC scheduling spikes and Realtek/DAC 'puf puf' wake-up pops.",
            "steps": [
                "Open Power Options (powercfg.cpl) -> choose 'High performance' (or click 'Change plan settings' -> 'Change advanced power settings').",
                "Set 'Processor power management -> Minimum processor state' to 20%–50% (prevents deep sleep audio stalls).",
                "Set 'PCI Express -> Link State Power Management' to 'Off'.",
                "Set 'USB settings -> USB selective suspend setting' to 'Disabled'. Click OK and re-test.",
            ],
            "action": "open_power",
            "actionLabel": "Open Power Options",
        })

    # Invisible Ring -1 (VBS/HVCI) & Ring -2 (BIOS SMI) stall fix card
    extra_risks = diagnostics.get("extraRisks", {})
    if has_timer_stalls or extra_risks.get("hvciEnabled") or extra_risks.get("vbsEnabled"):
        fixes.append({
            "priority": "Advanced Fix (If 10–20 ms Stalls Persist)",
            "title": "Eliminate Hidden BIOS SMI & Hypervisor (VBS / Memory Integrity) Stalls",
            "why": "If Windows drivers look fast (<0.5 ms in LatencyMon) yet you still see 10–20 ms scheduling stalls, something below Windows (BIOS System Management Interrupts or VBS/Hyper-V VM-exits on older CPUs) is halting CPU 0.",
            "steps": [
                "In BIOS (Advanced Mode): test disabling CPU C-States (C1E, C3/C6/C7/C8/C10), Legacy USB Support (keep XHCI Hand-off Enabled), and unused Internal Graphics (if using a dedicated GPU).",
                "Optional (Security Trade-off): If stalls still exceed 10 ms, test turning OFF Windows Security -> Device Security -> Core Isolation -> Memory Integrity (and BIOS VT-d / 'bcdedit /set hypervisorlaunchtype off'). Note: only keep VBS/Memory Integrity off if it fixes severe stalls, and avoid untrusted downloads.",
                "Re-test with LatencyMon & Sound Checker — interrupt-to-process latency should drop below 500 µs (0.5 ms).",
            ],
        })

    # Browser / Video player hardware acceleration
    if tone_hz <= 0:
        fixes.append({
            "priority": "Fix #5 (Video-Specific)",
            "title": "Test Disabling Browser Hardware Acceleration & Switching Audio Output",
            "why": "GPU video-decode/audio-sync conflicts (especially on NVIDIA/Intel hybrid graphics) cause video audio to stutter like buffering even when network is fine.",
            "steps": [
                "In Chrome/Edge: Settings -> System -> toggle 'Use graphics acceleration when available' OFF and relaunch.",
                "Test if the same video stutters in a local player (like VLC) or on headphones/HDMI monitor audio.",
                "If audio is clean on headphones/HDMI/Bluetooth but stutters on speakers, the issue is specifically your Realtek analog port or speaker amp.",
            ],
        })

    # Hardware / Mic capture follow-up if loopback was clean
    if status in ("hardware_suspect", "clean") and mode == "loopback":
        fixes.append({
            "priority": "Hardware Isolation",
            "title": "Record With Your Microphone Next to Speaker (or Test Headphones)",
            "why": "If Windows loopback WAV sounds 100% clean on replay, testing headphones vs speakers immediately tells you whether it's the physical speaker/cable/3.5mm jack or the motherboard codec.",
            "steps": [
                "Plug in a different pair of headphones or test another jack (rear motherboard green jack vs front panel).",
                "Check if the 3.5mm cable is loose or picking up power/ground interference (try unplugging speaker USB power from PC and plugging into a phone charger).",
            ],
        })

    return {
        "status": status,
        "whereIsProblem": where,
        "confidence": confidence,
        "headline": headline,
        "evidence": evidence,
        "fixes": fixes,
    }
