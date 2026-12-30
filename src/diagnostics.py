"""Windows audio & system diagnostics inspector for Sound Checker."""

import json
import os
import platform
import subprocess
import sys
import winreg
from pathlib import Path
from typing import Any, Dict, List

try:
    import psutil  # Optional: provides live CPU/RAM/service telemetry when installed
except ImportError:
    psutil = None


def get_resource_base_dir() -> Path:
    """Return bundled resource root when running as a PyInstaller EXE, else repo root."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)
    return Path(__file__).resolve().parent.parent


def get_writable_data_dir() -> Path:
    """Return writable directory for recordings (next to EXE or LocalAppData fallback)."""
    if getattr(sys, "frozen", False):
        candidate = Path(sys.executable).resolve().parent / "recordings"
        try:
            candidate.mkdir(parents=True, exist_ok=True)
            probe = candidate / ".write_test"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink()
            return candidate
        except OSError:
            local_app = Path(os.environ.get("LOCALAPPDATA", str(Path.home())))
            fallback = local_app / "WindowsSoundChecker" / "recordings"
            fallback.mkdir(parents=True, exist_ok=True)
            return fallback
    rec_dir = Path(__file__).resolve().parent.parent / "recordings"
    rec_dir.mkdir(parents=True, exist_ok=True)
    return rec_dir


BASE_DIR = get_resource_base_dir()
WASAPI_SRC = BASE_DIR / "src" / "WasapiHelper.cs"
WASAPI_EXE = BASE_DIR / "bin" / "WasapiHelper.exe"

CSC_CANDIDATES = [
    Path(r"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"),
    Path(r"C:\Windows\Microsoft.NET\Framework\v4.0.30319\csc.exe"),
]

POWER_PLANS = {
    "381b4222-f694-41f0-9685-ff5bb260df2e": "Balanced",
    "8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c": "High performance",
    "a1841308-3541-4fab-bc81-f71556f20b4a": "Power saver",
    "e9a42b02-d5df-448d-aa00-03f14749eb61": "Ultimate Performance",
}

VIRTUAL_AUDIO_KEYWORDS = [
    ("wo mic", "WO Mic virtual audio driver"),
    ("audiorelay", "AudioRelay virtual audio driver"),
    ("voicemeeter", "Voicemeeter virtual audio mixer"),
    ("vb-audio", "VB-Audio Virtual Cable"),
    ("steam streaming", "Steam Streaming virtual audio"),
    ("camo", "Camo virtual camera/audio driver"),
    ("nahimic", "Nahimic audio enhancement service"),
    ("steelseries", "SteelSeries Sonar virtual audio"),
    ("razer", "Razer THX/Synapse virtual audio"),
    ("sonic studio", "ASUS Sonic Studio audio hook"),
    ("droidcam", "DroidCam virtual audio driver"),
    ("iriun", "Iriun virtual audio driver"),
    ("krisp", "Krisp virtual audio filter"),
]


def _read_reg_str(key, name: str, default: str = "") -> str:
    try:
        val, _ = winreg.QueryValueEx(key, name)
        return str(val)
    except OSError:
        return default


def ensure_wasapi_helper() -> Path:
    """Compile bin/WasapiHelper.exe from src/WasapiHelper.cs on first run if missing."""
    if WASAPI_EXE.exists():
        return WASAPI_EXE
    if not WASAPI_SRC.exists():
        raise FileNotFoundError(f"Missing helper source file: {WASAPI_SRC}")
    csc = next((p for p in CSC_CANDIDATES if p.exists()), None)
    if csc is None:
        raise FileNotFoundError("Windows .NET Framework csc.exe compiler not found.")
    WASAPI_EXE.parent.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        [
            str(csc),
            "/nologo",
            "/target:exe",
            "/optimize+",
            f"/out:{WASAPI_EXE}",
            str(WASAPI_SRC),
        ],
        capture_output=True,
        text=True,
        timeout=30,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if proc.returncode != 0 or not WASAPI_EXE.exists():
        raise RuntimeError(proc.stdout.strip() or proc.stderr.strip() or "Failed to compile WasapiHelper.exe")
    return WASAPI_EXE


def get_wasapi_devices() -> Dict[str, Any]:
    """Query active render/capture endpoints from native WasapiHelper.exe."""
    try:
        exe_path = ensure_wasapi_helper()
    except Exception as exc:
        return {"error": str(exc), "renderDevices": [], "captureDevices": []}
    try:
        proc = subprocess.run(
            [str(exe_path), "list"],
            capture_output=True,
            text=True,
            timeout=10,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if proc.returncode != 0:
            return {
                "error": proc.stderr.strip() or f"WasapiHelper exited with code {proc.returncode}",
                "renderDevices": [],
                "captureDevices": [],
            }
        return json.loads(proc.stdout.strip())
    except Exception as exc:
        return {"error": str(exc), "renderDevices": [], "captureDevices": []}


def get_audio_drivers() -> List[Dict[str, str]]:
    """Read installed Windows MEDIA class audio drivers directly from Registry."""
    drivers: List[Dict[str, str]] = []
    class_path = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e96c-e325-11ce-bfc1-08002be10318}"
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, class_path) as root:
            idx = 0
            while True:
                try:
                    sub_name = winreg.EnumKey(root, idx)
                    idx += 1
                except OSError:
                    break
                if not sub_name.isdigit():
                    continue
                try:
                    with winreg.OpenKey(root, sub_name) as sub:
                        desc = _read_reg_str(sub, "DriverDesc")
                        if not desc:
                            continue
                        drivers.append({
                            "slot": sub_name,
                            "name": desc,
                            "provider": _read_reg_str(sub, "ProviderName", "Unknown"),
                            "version": _read_reg_str(sub, "DriverVersion", "Unknown"),
                            "date": _read_reg_str(sub, "DriverDate", "Unknown"),
                            "inf": _read_reg_str(sub, "InfPath", ""),
                        })
                except OSError:
                    continue
    except OSError:
        pass
    return drivers


def get_power_plan() -> Dict[str, str]:
    """Read active Windows power scheme from powercfg or Registry."""
    try:
        proc = subprocess.run(
            ["powercfg", "/getactivescheme"],
            capture_output=True,
            text=True,
            timeout=5,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        out = (proc.stdout or "").strip()
        if proc.returncode == 0 and ":" in out:
            # Example: Power Scheme GUID: 381b4222-...  (Balanced)
            after = out.split(":", 1)[1].strip()
            guid = after.split()[0].strip().lower()
            name = ""
            if "(" in after and ")" in after:
                name = after[after.rfind("(") + 1 : after.rfind(")")].strip()
            return {"guid": guid, "name": name or POWER_PLANS.get(guid, "Unknown")}
    except Exception:
        pass

    path = r"SYSTEM\CurrentControlSet\Control\Power\User\PowerSchemes"
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path) as key:
            guid = _read_reg_str(key, "ActivePowerScheme").strip().lower()
            name = POWER_PLANS.get(guid, "")
            return {"guid": guid, "name": name or "Unknown"}
    except OSError:
        return {"guid": "", "name": "Unknown"}


def get_audio_enhancements_status(render_device_id: str) -> Dict[str, Any]:
    """Check FxProperties in Registry for the active render endpoint."""
    result: Dict[str, Any] = {"checked": False, "enhancementsDisabled": None, "note": ""}
    if not render_device_id or "}.{" not in render_device_id:
        return result
    guid_part = "{" + render_device_id.split("}.{", 1)[1]
    fx_path = rf"SOFTWARE\Microsoft\Windows\CurrentVersion\MMDevices\Audio\Render\{guid_part}\FxProperties"
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, fx_path) as key:
            result["checked"] = True
            # {1da5d803-d492-4edd-8c23-e0c0ffee7f0e},5 = Disable_SysFx (1 = disabled, 0 = enabled)
            try:
                val, _ = winreg.QueryValueEx(key, "{1da5d803-d492-4edd-8c23-e0c0ffee7f0e},5")
                result["enhancementsDisabled"] = bool(val == 1)
                result["note"] = (
                    "Audio Enhancements are OFF"
                    if val == 1
                    else "Audio Enhancements / APO effects are ENABLED (common cause of Realtek crackling/stutter)"
                )
            except OSError:
                result["enhancementsDisabled"] = False
                result["note"] = "Audio Enhancements appear active (default Windows state)"
    except OSError:
        result["note"] = "Could not inspect endpoint FX registry key"
    return result


def get_audio_services_and_processes() -> Dict[str, Any]:
    """Inspect Windows Audio service, audiodg.exe, CPU, memory, and top CPU consumers."""
    if psutil is None:
        return {
            "cpuPercent": 0.0,
            "cpuCoresLogical": os.cpu_count() or 0,
            "cpuCoresPhysical": 0,
            "cpuFreqMhz": 0,
            "cpuMaxFreqMhz": 0,
            "ramUsedPercent": 0.0,
            "ramTotalGb": 0.0,
            "audiodg": {"running": False},
            "services": {"Audiosrv": "unknown", "AudioEndpointBuilder": "unknown"},
            "topProcesses": [],
            "psutilInstalled": False,
        }

    audiodg_info = None
    top_procs = []

    try:
        for p in psutil.process_iter(["pid", "name", "cpu_percent", "memory_info"]):
            info = p.info
            name = (info.get("name") or "").lower()
            if name == "audiodg.exe":
                mem_mb = round((info["memory_info"].rss / (1024 * 1024)), 1) if info.get("memory_info") else 0
                audiodg_info = {
                    "pid": info.get("pid"),
                    "memoryMb": mem_mb,
                    "running": True,
                }
    except Exception:
        pass

    cpu_percent = psutil.cpu_percent(interval=0.25)
    vm = psutil.virtual_memory()
    freq = psutil.cpu_freq()

    try:
        procs = []
        for p in psutil.process_iter(["pid", "name", "cpu_percent"]):
            try:
                name = p.info.get("name") or ""
                if name.lower() in ("system idle process", "idle", ""):
                    continue
                procs.append({
                    "pid": p.info.get("pid"),
                    "name": name,
                    "cpuPercent": round(p.info.get("cpu_percent") or 0.0, 1),
                })
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        procs.sort(key=lambda x: x["cpuPercent"], reverse=True)
        top_procs = procs[:6]
    except Exception:
        pass

    services = {}
    for svc_name in ("Audiosrv", "AudioEndpointBuilder"):
        try:
            svc = psutil.win_service_get(svc_name)
            services[svc_name] = svc.status()
        except Exception:
            services[svc_name] = "unknown"

    return {
        "cpuPercent": round(cpu_percent, 1),
        "cpuCoresLogical": psutil.cpu_count(logical=True) or 0,
        "cpuCoresPhysical": psutil.cpu_count(logical=False) or 0,
        "cpuFreqMhz": round(freq.current, 0) if freq else 0,
        "cpuMaxFreqMhz": round(freq.max, 0) if freq else 0,
        "ramUsedPercent": round(vm.percent, 1),
        "ramTotalGb": round(vm.total / (1024 ** 3), 1),
        "audiodg": audiodg_info or {"running": False},
        "services": services,
        "topProcesses": top_procs,
    }


def get_audio_controller_msi_status() -> List[Dict[str, Any]]:
    """Inspect PCI High Definition Audio Controllers for Message Signaled Interrupts (MSISupported)."""
    controllers: List[Dict[str, Any]] = []
    pci_root = r"SYSTEM\CurrentControlSet\Enum\PCI"
    vendor_names = {
        "VEN_8086": "Intel",
        "VEN_10DE": "NVIDIA",
        "VEN_1002": "AMD",
        "VEN_1022": "AMD",
        "VEN_10EC": "Realtek",
    }
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, pci_root) as root:
            i = 0
            while True:
                try:
                    dev_id = winreg.EnumKey(root, i)
                    i += 1
                except OSError:
                    break
                try:
                    with winreg.OpenKey(root, dev_id) as dk:
                        j = 0
                        while True:
                            try:
                                inst = winreg.EnumKey(dk, j)
                                j += 1
                            except OSError:
                                break
                            try:
                                with winreg.OpenKey(dk, inst) as ik:
                                    desc = _read_reg_str(ik, "DeviceDesc")
                                    svc = _read_reg_str(ik, "Service")
                                    if "hdaud" not in (svc + " " + desc).lower() and "audio controller" not in desc.lower():
                                        continue
                                    msi_val = None
                                    try:
                                        with winreg.OpenKey(
                                            ik,
                                            r"Device Parameters\Interrupt Management\MessageSignaledInterruptProperties",
                                        ) as mk:
                                            v, _ = winreg.QueryValueEx(mk, "MSISupported")
                                            msi_val = int(v)
                                    except OSError:
                                        pass
                                    clean_desc = desc.split(";")[-1].strip() if ";" in desc else desc
                                    ven_prefix = next((name for code, name in vendor_names.items() if code in dev_id.upper()), "")
                                    label = f"{ven_prefix} {clean_desc}".strip() if ven_prefix and ven_prefix.lower() not in clean_desc.lower() else (clean_desc or dev_id)
                                    controllers.append({
                                        "name": label,
                                        "service": svc,
                                        "msiSupported": msi_val,
                                        "mode": "MSI (Enabled)" if msi_val == 1 else ("Legacy IRQ (MSI OFF)" if msi_val == 0 else "Unknown"),
                                    })
                            except OSError:
                                continue
                except OSError:
                    continue
    except OSError:
        pass
    return controllers


def get_codec_power_settings() -> List[Dict[str, Any]]:
    """Inspect Realtek / HDAudio driver PowerSettings subkeys for aggressive D3 idle sleep."""
    findings: List[Dict[str, Any]] = []
    class_path = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e96c-e325-11ce-bfc1-08002be10318}"
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, class_path) as root:
            idx = 0
            while True:
                try:
                    sub_name = winreg.EnumKey(root, idx)
                    idx += 1
                except OSError:
                    break
                if not sub_name.isdigit():
                    continue
                try:
                    with winreg.OpenKey(root, sub_name) as sub:
                        desc = _read_reg_str(sub, "DriverDesc")
                        try:
                            with winreg.OpenKey(sub, "PowerSettings") as pk:
                                idle_state_raw, _ = winreg.QueryValueEx(pk, "IdlePowerState")
                                cons_raw, _ = winreg.QueryValueEx(pk, "ConservationIdleTime")
                                idle_hex = idle_state_raw.hex() if isinstance(idle_state_raw, (bytes, bytearray)) else str(idle_state_raw)
                                cons_hex = cons_raw.hex() if isinstance(cons_raw, (bytes, bytearray)) else str(cons_raw)
                                aggressive_sleep = (idle_hex.startswith("03") or idle_hex == "3") and not cons_hex.startswith("ff")
                                findings.append({
                                    "driver": desc or f"Audio Slot {sub_name}",
                                    "idlePowerState": idle_hex,
                                    "conservationIdleTime": cons_hex,
                                    "aggressiveSleep": aggressive_sleep,
                                })
                        except OSError:
                            continue
                except OSError:
                    continue
    except OSError:
        pass
    return findings


def get_extra_latency_risks() -> Dict[str, Any]:
    """Detect Windows MPO, USB Wi-Fi adapters, old network/GPU drivers, and CPU idle thresholds."""
    mpo_disabled = False
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\Dwm") as k:
            v, _ = winreg.QueryValueEx(k, "OverlayTestMode")
            mpo_disabled = int(v) == 5
    except OSError:
        pass

    usb_wifi = []
    old_net_drivers = []
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Class\{4d36e972-e325-11ce-bfc1-08002be10318}") as root:
            for i in range(40):
                try:
                    sk = winreg.EnumKey(root, i)
                except OSError:
                    break
                if not sk.isdigit():
                    continue
                try:
                    with winreg.OpenKey(root, sk) as k:
                        desc = _read_reg_str(k, "DriverDesc")
                        dt = _read_reg_str(k, "DriverDate")
                        dl = desc.lower()
                        if "usb" in dl and any(w in dl for w in ("wireless", "wi-fi", "wifi", "8812", "8811", "8821", "wlan")):
                            if desc not in usb_wifi:
                                usb_wifi.append(desc)
                        if any(w in dl for w in ("realtek", "intel", "killer", "ethernet", "gbe", "wi-fi", "wireless")) and any(y in dt for y in ("2016", "2017", "2018", "2019", "2020")):
                            entry = f"{desc} ({dt})"
                            if entry not in old_net_drivers:
                                old_net_drivers.append(entry)
                except OSError:
                    continue
    except OSError:
        pass

    old_gpu_drivers = []
    has_nvidia_or_amd = False
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}") as root:
            for i in range(12):
                try:
                    sk = winreg.EnumKey(root, i)
                except OSError:
                    break
                if not sk.isdigit():
                    continue
                try:
                    with winreg.OpenKey(root, sk) as k:
                        desc = _read_reg_str(k, "DriverDesc")
                        dt = _read_reg_str(k, "DriverDate")
                        dl = desc.lower()
                        if "nvidia" in dl or "amd" in dl or "radeon" in dl:
                            has_nvidia_or_amd = True
                        if desc and any(y in dt for y in ("2017", "2018", "2019", "2020", "2021")):
                            old_gpu_drivers.append(f"{desc} ({dt})")
                except OSError:
                    continue
    except OSError:
        pass

    hvci_enabled = False
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\DeviceGuard\Scenarios\HypervisorEnforcedCodeIntegrity") as k:
            hvci_enabled = int(winreg.QueryValueEx(k, "Enabled")[0]) == 1
    except OSError:
        pass

    vbs_enabled = False
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\DeviceGuard") as k:
            vbs_enabled = int(winreg.QueryValueEx(k, "EnableVirtualizationBasedSecurity")[0]) == 1
    except OSError:
        pass

    # Check CPU Idle Demote threshold via powercfg (matches DPC latency fix!)
    idle_demote = -1
    try:
        proc = subprocess.run(
            ["powercfg", "/qh", "SCHEME_CURRENT", "54533251-82be-4824-96c1-47b60b740d00", "4b92d758-5a24-4851-a470-815d78aee119"],
            capture_output=True,
            text=True,
            timeout=5,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if proc.returncode == 0:
            import re as _re
            m = _re.search(r"Current AC Power Setting Index:\s*0x([0-9a-fA-F]+)", proc.stdout or "")
            if m:
                idle_demote = int(m.group(1), 16)
    except Exception:
        pass

    return {
        "mpoDisabled": mpo_disabled,
        "hasDedicatedGpu": has_nvidia_or_amd,
        "usbWifiAdapters": usb_wifi,
        "oldNetworkDrivers": old_net_drivers,
        "oldGpuDrivers": old_gpu_drivers,
        "hvciEnabled": hvci_enabled,
        "vbsEnabled": vbs_enabled,
        "cpuIdleDemotePercent": idle_demote,
    }


def detect_risk_flags(
    wasapi: Dict[str, Any],
    drivers: List[Dict[str, str]],
    power: Dict[str, str],
    fx: Dict[str, Any],
    sys_stats: Dict[str, Any],
    pci_audio_msi: List[Dict[str, Any]] = None,
    codec_power: List[Dict[str, Any]] = None,
    extra_risks: Dict[str, Any] = None,
) -> List[Dict[str, str]]:
    """Identify known Windows audio trouble spots on this machine."""
    flags: List[Dict[str, str]] = []
    pci_audio_msi = pci_audio_msi or []
    codec_power = codec_power or []
    extra_risks = extra_risks or {}

    if extra_risks.get("cpuIdleDemotePercent", -1) not in (-1, 100):
        flags.append({
            "severity": "warning",
            "title": f"CPU Deep-Idle C-State Switching Active (Idle Demote = {extra_risks['cpuIdleDemotePercent']}%)",
            "detail": (
                "Default CPU idle demote/promote thresholds allow cores to drop into deep C-states between audio packets, "
                "causing 12–20 ms DPC latency stalls. Click 'Auto-Fix Audio Now' to set Idle Demote/Promote & Core Unpark to 100%."
            ),
        })

    if extra_risks.get("hasDedicatedGpu") and not extra_risks.get("mpoDisabled"):
        flags.append({
            "severity": "warning",
            "title": "Windows Multi-Plane Overlay (MPO) Enabled (Chrome/YouTube Stutter Risk)",
            "detail": (
                "Windows MPO flips GPU display layers when scrolling or hovering video controls in Chrome/Edge, "
                "causing brief audio/video hitches on NVIDIA & AMD GPUs. Click 'Auto-Fix Audio Now' to disable MPO safely."
            ),
        })

    for wdev in extra_risks.get("usbWifiAdapters", [])[:2]:
        flags.append({
            "severity": "info",
            "title": f"USB Wi-Fi Adapter Detected: {wdev}",
            "detail": (
                "USB Wi-Fi dongles frequently trigger ndis.sys / USBXHCI DPC latency spikes during YouTube video bursts. "
                "Test pausing Wi-Fi / trying Ethernet if stutters happen mainly during online video streaming."
            ),
        })

    if extra_risks.get("oldNetworkDrivers"):
        flags.append({
            "severity": "warning",
            "title": f"Outdated Network Driver: {extra_risks['oldNetworkDrivers'][0]}",
            "detail": "Very old network drivers can cause high ndis.sys DPC latency spikes during video streaming. Updating them often clears audio stutters.",
        })

    if extra_risks.get("hvciEnabled") or extra_risks.get("vbsEnabled"):
        flags.append({
            "severity": "info",
            "title": "Virtualization-Based Security (VBS / Memory Integrity) Configured",
            "detail": (
                "On older CPUs (e.g. 8th–10th gen Intel) running Windows 11, VBS/Memory Integrity or BIOS SMI settings "
                "(VT-d, C-States, Legacy USB) can cause 10–20 ms interrupt-to-DPC stalls even when all drivers look fast. "
                "Sound Checker never disables security features automatically — check LatencyMon before changing VBS/HVCI."
            ),
        })

    if extra_risks.get("oldGpuDrivers"):
        flags.append({
            "severity": "info",
            "title": f"Outdated Graphics Driver Present: {extra_risks['oldGpuDrivers'][0]}",
            "detail": "Old secondary/integrated GPU drivers can interfere with browser hardware video decoding. Update or disable unused integrated graphics in Device Manager.",
        })

    legacy_irq_controllers = [c for c in pci_audio_msi if c.get("msiSupported") == 0]
    if legacy_irq_controllers:
        names = ", ".join(c["name"] for c in legacy_irq_controllers[:3])
        flags.append({
            "severity": "warning",
            "title": f"Audio Controller Using Legacy IRQ (MSI Interrupt Mode OFF): {names}",
            "detail": (
                "Message Signaled Interrupts (MSI — a standard Windows PCIe interrupt feature for all motherboard brands, "
                "not the MSI brand) is OFF (MSISupported = 0) on your High Definition Audio Controller. "
                "Legacy shared IRQs are a major cause of audio stuttering, 'puf puf' pops, and WASAPI DATA_DISCONTINUITY errors."
            ),
        })

    active_render_text = " ".join(
        (d.get("name", "") + " " + d.get("adapter", "")) for d in wasapi.get("renderDevices", [])
    ).lower()
    sleepy_codecs = [
        c for c in codec_power
        if c.get("aggressiveSleep")
        and (
            not active_render_text
            or any(tok in active_render_text for tok in c.get("driver", "").lower().split() if len(tok) >= 4 and tok not in ("high", "definition", "audio", "device"))
        )
    ]
    if sleepy_codecs:
        names = ", ".join(c["driver"] for c in sleepy_codecs[:2])
        flags.append({
            "severity": "warning",
            "title": f"Audio Codec Aggressive Idle Sleep Enabled ({names})",
            "detail": (
                "Your audio codec driver is configured to drop into D3 power-off sleep on idle "
                "(IdlePowerState = 03). Codec sleep/wake transitions frequently cause audible 'puf puf' popping."
            ),
        })

    all_names = " ".join(
        [d.get("name", "") + " " + d.get("adapter", "") for d in wasapi.get("renderDevices", [])]
        + [d.get("name", "") + " " + d.get("adapter", "") for d in wasapi.get("captureDevices", [])]
        + [d.get("name", "") + " " + d.get("provider", "") for d in drivers]
    ).lower()

    if "realtek" in all_names:
        realtek_date = ""
        realtek_ver = ""
        for d in drivers:
            if "realtek" in d.get("name", "").lower():
                realtek_date = d.get("date", "")
                realtek_ver = d.get("version", "")
                break
        extra = f" (Driver v{realtek_ver}, dated {realtek_date})" if realtek_ver else ""
        flags.append({
            "severity": "warning" if realtek_date and any(y in realtek_date for y in ("2018", "2019", "2020", "2021", "2022")) else "info",
            "title": f"Realtek Audio Driver Detected{extra}",
            "detail": (
                "Realtek audio codecs frequently cause 'puf puf' popping or stuttering when outdated drivers, "
                "Realtek power-saving idle states, Audio Enhancements, or mismatched sample rates are active."
            ),
        })

    seen_virtual = set()
    for kw, label in VIRTUAL_AUDIO_KEYWORDS:
        if kw in all_names and label not in seen_virtual:
            seen_virtual.add(label)
            flags.append({
                "severity": "warning",
                "title": f"Virtual Audio Driver Present: {label}",
                "detail": (
                    f"{label} installs a kernel-level audio driver. Virtual audio drivers can introduce "
                    "DPC latency spikes or audio engine clock conflicts — test temporarily disabling it in Device Manager."
                ),
            })

    if fx.get("checked") and fx.get("enhancementsDisabled") is False:
        flags.append({
            "severity": "warning",
            "title": "Windows Audio Enhancements Enabled",
            "detail": (
                "Audio Processing Objects (APOs / Enhancements) add extra processing inside audiodg.exe "
                "and are one of the #1 causes of crackling, buffering stutters, and popping on Windows."
            ),
        })

    if "power saver" in power.get("name", "").lower():
        flags.append({
            "severity": "warning",
            "title": "Power Saver Plan Active",
            "detail": (
                "Windows 'Power saver' aggressively throttles CPU frequencies and puts audio/USB controllers to sleep, "
                "causing audio buffer underruns and 'puf puf' wake-up pops."
            ),
        })

    if sys_stats.get("cpuPercent", 0) >= 80:
        flags.append({
            "severity": "warning",
            "title": f"High CPU Usage ({sys_stats['cpuPercent']}%)",
            "detail": "Sustained high CPU load can starve the Windows Audio Engine (audiodg.exe) of real-time slices.",
        })

    # Check sample rates across default render devices
    for dev in wasapi.get("renderDevices", []):
        if dev.get("isDefault"):
            sr = dev.get("sampleRate", 0)
            if sr and sr > 96000:
                flags.append({
                    "severity": "warning",
                    "title": f"Very High Sample Rate ({sr} Hz)",
                    "detail": "Sample rates above 48000 Hz increase driver buffer pressure and can cause stuttering. Try 24-bit 48000 Hz.",
                })
            elif sr and sr not in (44100, 48000):
                flags.append({
                    "severity": "info",
                    "title": f"Non-Standard Sample Rate ({sr} Hz)",
                    "detail": "Most videos use 48000 Hz or 44100 Hz. Setting Windows default format to 48000 Hz avoids continuous resampling.",
                })

    return flags


def collect_full_diagnostics() -> Dict[str, Any]:
    """Collect a complete snapshot of Windows audio devices, drivers, settings, and performance."""
    wasapi = get_wasapi_devices()
    drivers = get_audio_drivers()
    power = get_power_plan()
    fx = get_audio_enhancements_status(wasapi.get("defaultRenderId", ""))
    sys_stats = get_audio_services_and_processes()
    pci_audio_msi = get_audio_controller_msi_status()
    codec_power = get_codec_power_settings()
    extra_risks = get_extra_latency_risks()
    risk_flags = detect_risk_flags(wasapi, drivers, power, fx, sys_stats, pci_audio_msi, codec_power, extra_risks)

    return {
        "os": {
            "platform": platform.platform(),
            "release": platform.release(),
            "version": platform.version(),
            "machine": platform.machine(),
            "python": sys.version.split()[0],
        },
        "wasapi": wasapi,
        "drivers": drivers,
        "powerPlan": power,
        "audioEnhancements": fx,
        "pciAudioMsi": pci_audio_msi,
        "codecPower": codec_power,
        "extraRisks": extra_risks,
        "system": sys_stats,
        "riskFlags": risk_flags,
    }


if __name__ == "__main__":
    print(json.dumps(collect_full_diagnostics(), indent=2))
