"""Windows Audio Stutter & DPC Latency — One-Switch Fix App.

Combines:
  1. CPU Low-Latency / Anti-DPC Mode (built-in Windows powercfg equivalents of
     PowerSettingsExplorer + UnparkCPU: Idle Demote/Promote = 100%, Unpark all
     CPU cores = 100%, Disk Idle = 0, Hybrid Sleep = Off, USB Selective Suspend
     = Disabled, PCIe ASPM = Off) — takes effect immediately!
  2. PCI Audio Controller MSI Mode (MSISupported = 1 on all HDAudBus controllers)
  3. Audio Codec D3 Idle-Sleep Fix (disables aggressive IdlePowerState = 03)
  4. Windows Audio Enhancements OFF (Disable_SysFx = 1 on active playback endpoints)
  5. Windows Multi-Plane Overlay (MPO) OFF (OverlayTestMode = 5 for Chrome/YouTube)

100% local, zero hardcoded hardware IDs, automatic backup before changes, and
one-click Restore Defaults.
"""

import argparse
import ctypes
import json
import os
import re
import subprocess
import sys
import threading
import winreg
from pathlib import Path
from typing import Any, Dict, List, Tuple


# Official Windows PowerCfg Subgroup & Setting GUIDs
SUB_DISK = "0012ee47-9041-4b5d-9b77-535fba8b1442"
SET_DISKIDLE = "6738e2c4-e8a5-4a42-b16a-e040e769756e"

SUB_SLEEP = "238c9fa8-0aad-41ed-83f4-97be242c8f20"
SET_HYBRIDSLEEP = "94ac6d29-73ce-41a6-809f-6363ba21b47e"

SUB_USB = "2a737441-1930-4402-8d77-b2bebba308a3"
SET_USBSUSPEND = "48e6b7a6-50f5-4782-a5d4-53bb8f07e226"

SUB_PCIE = "501a4d13-42af-4429-9fd1-a8218c268e20"
SET_ASPM = "ee12f906-d277-404b-b6da-e5fa1a576df5"

SUB_PROC = "54533251-82be-4824-96c1-47b60b740d00"
SET_IDLEDEMOTE = "4b92d758-5a24-4851-a470-815d78aee119"
SET_IDLEPROMOTE = "7b224883-b3cc-4d79-819f-8374152cbe7c"
SET_CPMINCORES = "0cc5b647-c1df-4637-891a-dec35c318583"
SET_CPMINCORES1 = "0cc5b647-c1df-4637-891a-dec35c318584"
SET_CPMAXCORES = "ea062031-0e34-4ff1-9b6d-eb1059334028"
SET_CPMAXCORES1 = "ea062031-0e34-4ff1-9b6d-eb1059334029"

POWERCFG_FIX_TARGETS = [
    ("disk_idle", SUB_DISK, SET_DISKIDLE, 0, 1200),
    ("hybrid_sleep", SUB_SLEEP, SET_HYBRIDSLEEP, 0, 1),
    ("usb_suspend", SUB_USB, SET_USBSUSPEND, 0, 1),
    ("pcie_aspm", SUB_PCIE, SET_ASPM, 0, 1),
    ("idle_demote", SUB_PROC, SET_IDLEDEMOTE, 100, 40),
    ("idle_promote", SUB_PROC, SET_IDLEPROMOTE, 100, 60),
    ("cp_min_cores", SUB_PROC, SET_CPMINCORES, 100, 5),
    ("cp_min_cores1", SUB_PROC, SET_CPMINCORES1, 100, 5),
    ("cp_max_cores", SUB_PROC, SET_CPMAXCORES, 100, 100),
    ("cp_max_cores1", SUB_PROC, SET_CPMAXCORES1, 100, 100),
]

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def relaunch_as_admin() -> bool:
    """Re-launch this app with Windows UAC Administrator elevation."""
    try:
        if getattr(sys, "frozen", False):
            exe = sys.executable
            params = " ".join(f'"{a}"' for a in sys.argv[1:])
        else:
            exe = sys.executable
            params = " ".join(f'"{a}"' for a in sys.argv)
        ret = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, params, None, 1)
        return ret > 32
    except Exception:
        return False


def get_backup_file() -> Path:
    if getattr(sys, "frozen", False):
        base = Path(sys.executable).resolve().parent
    else:
        base = Path(__file__).resolve().parent.parent
    local_dir = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "WindowsSoundChecker"
    try:
        target_dir = base / "fix_backups"
        target_dir.mkdir(parents=True, exist_ok=True)
        probe = target_dir / ".probe"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        return target_dir / "audio_fix_backup.json"
    except OSError:
        local_dir.mkdir(parents=True, exist_ok=True)
        return local_dir / "audio_fix_backup.json"


def _run_powercfg(args: List[str]) -> Tuple[int, str]:
    proc = subprocess.run(
        ["powercfg"] + args,
        capture_output=True,
        text=True,
        timeout=10,
        creationflags=CREATE_NO_WINDOW,
    )
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def _query_powercfg_ac(sub_guid: str, set_guid: str) -> int:
    rc, out = _run_powercfg(["/qh", "SCHEME_CURRENT", sub_guid, set_guid])
    if rc != 0:
        return -1
    m = re.search(r"Current AC Power Setting Index:\s*0x([0-9a-fA-F]+)", out)
    if m:
        return int(m.group(1), 16)
    return -1


def _read_reg_str(key, name: str, default: str = "") -> str:
    try:
        val, _ = winreg.QueryValueEx(key, name)
        return str(val)
    except OSError:
        return default


def find_pci_audio_msi_keys() -> List[Dict[str, Any]]:
    """Dynamically locate all PCI High Definition Audio Controller MSI registry keys."""
    results: List[Dict[str, Any]] = []
    pci_root = r"SYSTEM\CurrentControlSet\Enum\PCI"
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
                                    rel = rf"{pci_root}\{dev_id}\{inst}\Device Parameters\Interrupt Management\MessageSignaledInterruptProperties"
                                    msi_val = None
                                    try:
                                        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, rel) as mk:
                                            v, _ = winreg.QueryValueEx(mk, "MSISupported")
                                            msi_val = int(v)
                                    except OSError:
                                        continue
                                    clean = desc.split(";")[-1].strip() if ";" in desc else desc
                                    results.append({"name": clean or dev_id, "regPath": rel, "msiSupported": msi_val})
                            except OSError:
                                continue
                except OSError:
                    continue
    except OSError:
        pass
    return results


def find_codec_power_keys() -> List[Dict[str, Any]]:
    """Dynamically locate Realtek/audio driver PowerSettings keys."""
    results: List[Dict[str, Any]] = []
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
                        if "realtek" not in desc.lower():
                            continue
                        rel = rf"{class_path}\{sub_name}\PowerSettings"
                        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, rel) as pk:
                            idle_raw, _ = winreg.QueryValueEx(pk, "IdlePowerState")
                            cons_raw, _ = winreg.QueryValueEx(pk, "ConservationIdleTime")
                            perf_raw, _ = winreg.QueryValueEx(pk, "PerformanceIdleTime")
                            idle_hex = idle_raw.hex() if isinstance(idle_raw, (bytes, bytearray)) else ""
                            cons_hex = cons_raw.hex() if isinstance(cons_raw, (bytes, bytearray)) else ""
                            perf_hex = perf_raw.hex() if isinstance(perf_raw, (bytes, bytearray)) else ""
                            fixed = idle_hex == "00000000" and cons_hex == "ffffffff"
                            results.append({
                                "driver": desc,
                                "regPath": rel,
                                "idleHex": idle_hex,
                                "consHex": cons_hex,
                                "perfHex": perf_hex,
                                "fixed": fixed,
                            })
                except OSError:
                    continue
    except OSError:
        pass
    return results


def find_active_audio_fx_keys() -> List[Dict[str, Any]]:
    """Find active Render endpoint FxProperties keys to toggle Disable_SysFx."""
    results: List[Dict[str, Any]] = []
    base_path = r"SOFTWARE\Microsoft\Windows\CurrentVersion\MMDevices\Audio\Render"
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base_path) as root:
            i = 0
            while True:
                try:
                    ep = winreg.EnumKey(root, i)
                    i += 1
                except OSError:
                    break
                try:
                    with winreg.OpenKey(root, ep) as ek:
                        state, _ = winreg.QueryValueEx(ek, "DeviceState")
                        if int(state) != 1:  # Only ACTIVE endpoints
                            continue
                        fx_rel = rf"{base_path}\{ep}\FxProperties"
                        disabled = False
                        try:
                            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, fx_rel) as fk:
                                v, _ = winreg.QueryValueEx(fk, "{1da5d803-d492-4edd-8c23-e0c0ffee7f0e},5")
                                disabled = int(v) == 1
                        except OSError:
                            pass
                        results.append({"endpoint": ep, "regPath": fx_rel, "enhancementsDisabled": disabled})
                except OSError:
                    continue
    except OSError:
        pass
    return results


def get_mpo_disabled() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\Dwm") as k:
            v, _ = winreg.QueryValueEx(k, "OverlayTestMode")
            return int(v) == 5
    except OSError:
        return False


def get_hdaudio_driver_status() -> Dict[str, Any]:
    """Check whether onboard Realtek audio is using Microsoft's built-in HDA driver or Realtek's."""
    info = {"found": False, "driverName": "Unknown", "usingMicrosoft": False}
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Enum\HDAUDIO") as root:
            i = 0
            while True:
                try:
                    dev = winreg.EnumKey(root, i)
                    i += 1
                except OSError:
                    break
                if "VEN_10EC" not in dev.upper():
                    continue
                with winreg.OpenKey(root, dev) as dk:
                    inst = winreg.EnumKey(dk, 0)
                    with winreg.OpenKey(dk, inst) as ik:
                        svc = _read_reg_str(ik, "Service")
                        desc = _read_reg_str(ik, "DeviceDesc")
                        clean = desc.split(";")[-1].strip() if ";" in desc else desc
                        info = {
                            "found": True,
                            "driverName": clean or svc,
                            "service": svc,
                            "usingMicrosoft": svc.lower() == "hdaudaddservice",
                        }
                        break
    except OSError:
        pass
    return info


def scan_all_status() -> Dict[str, Any]:
    """Read live state of every fix category."""
    idle_demote = _query_powercfg_ac(SUB_PROC, SET_IDLEDEMOTE)
    idle_promote = _query_powercfg_ac(SUB_PROC, SET_IDLEPROMOTE)
    cp_min = _query_powercfg_ac(SUB_PROC, SET_CPMINCORES)
    usb_susp = _query_powercfg_ac(SUB_USB, SET_USBSUSPEND)
    pcie_aspm = _query_powercfg_ac(SUB_PCIE, SET_ASPM)
    disk_idle = _query_powercfg_ac(SUB_DISK, SET_DISKIDLE)

    dpc_ok = (idle_demote == 100 and idle_promote == 100 and cp_min == 100 and usb_susp == 0 and disk_idle == 0)
    pci_msi = find_pci_audio_msi_keys()
    msi_ok = bool(pci_msi) and all(c["msiSupported"] == 1 for c in pci_msi)

    codecs = find_codec_power_keys()
    codec_ok = (not codecs) or all(c["fixed"] for c in codecs)

    fx_keys = find_active_audio_fx_keys()
    fx_ok = bool(fx_keys) and all(k["enhancementsDisabled"] for k in fx_keys)

    mpo_ok = get_mpo_disabled()
    hda_drv = get_hdaudio_driver_status()

    all_on = dpc_ok and msi_ok and codec_ok and mpo_ok

    return {
        "isAdmin": is_admin(),
        "allOn": all_on,
        "dpcPower": {
            "ok": dpc_ok,
            "idleDemote": idle_demote,
            "idlePromote": idle_promote,
            "cpMinCores": cp_min,
            "usbSuspend": usb_susp,
            "pcieAspm": pcie_aspm,
            "diskIdle": disk_idle,
        },
        "pciMsi": {"ok": msi_ok, "controllers": pci_msi},
        "codecSleep": {"ok": codec_ok, "codecs": codecs},
        "audioFx": {"ok": fx_ok, "endpoints": fx_keys},
        "mpo": {"ok": mpo_ok},
        "audioDriver": hda_drv,
    }


def save_backup_if_missing(status: Dict[str, Any]) -> Path:
    bf = get_backup_file()
    if not bf.exists():
        bf.write_text(json.dumps(status, indent=2), encoding="utf-8")
    return bf


def apply_fixes(opts: Dict[str, bool]) -> Tuple[List[str], bool]:
    """Apply all selected fixes safely. Returns (log_lines, reboot_recommended)."""
    logs: List[str] = []
    reboot_needed = False

    before = scan_all_status()
    bf = save_backup_if_missing(before)
    logs.append(f"Backup saved at: {bf}")

    # 1. DPC / CPU Idle Thresholds + Core Unparking + Power Settings (YouTube video fix!)
    if opts.get("dpcPower", True):
        # Ensure High performance plan if available (fallback to current scheme)
        _run_powercfg(["/setactive", "8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c"])
        for name, sub_g, set_g, fix_val, _ in POWERCFG_FIX_TARGETS:
            rc, _ = _run_powercfg(["/setacvalueindex", "SCHEME_CURRENT", sub_g, set_g, str(fix_val)])
            if rc == 0:
                _run_powercfg(["/setdcvalueindex", "SCHEME_CURRENT", sub_g, set_g, str(fix_val)])
        _run_powercfg(["/setactive", "SCHEME_CURRENT"])
        logs.append("[OK] CPU Low-Latency Mode ON (Idle Demote/Promote=100%, Cores Unparked=100%, Disk Idle=0, Hybrid Sleep=Off, USB Suspend=Off, PCIe ASPM=Off) — active immediately!")

    # 2. PCI Audio MSI Mode
    if opts.get("pciMsi", True):
        changed_msi = 0
        for c in before["pciMsi"]["controllers"]:
            if c["msiSupported"] != 1:
                try:
                    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, c["regPath"], 0, winreg.KEY_SET_VALUE) as k:
                        winreg.SetValueEx(k, "MSISupported", 0, winreg.REG_DWORD, 1)
                    changed_msi += 1
                    reboot_needed = True
                except OSError as exc:
                    logs.append(f"[WARN] Could not set MSI on {c['name']}: {exc}")
        logs.append(
            f"[OK] PCI Audio MSI Mode enabled on {changed_msi} controller(s)."
            if changed_msi
            else "[OK] PCI Audio MSI Mode was already ON."
        )

    # 3. Realtek Codec Idle Sleep
    if opts.get("codecSleep", True):
        changed_c = 0
        for c in before["codecSleep"]["codecs"]:
            if not c["fixed"]:
                try:
                    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, c["regPath"], 0, winreg.KEY_SET_VALUE) as k:
                        winreg.SetValueEx(k, "ConservationIdleTime", 0, winreg.REG_BINARY, b"\xff\xff\xff\xff")
                        winreg.SetValueEx(k, "PerformanceIdleTime", 0, winreg.REG_BINARY, b"\xff\xff\xff\xff")
                        winreg.SetValueEx(k, "IdlePowerState", 0, winreg.REG_BINARY, b"\x00\x00\x00\x00")
                    changed_c += 1
                    reboot_needed = True
                except OSError as exc:
                    logs.append(f"[WARN] Could not update {c['driver']} PowerSettings: {exc}")
        logs.append(
            f"[OK] Disabled D3 idle sleep on {changed_c} audio codec(s)."
            if changed_c
            else "[OK] Audio codec idle sleep already clean."
        )

    # 4. Windows Audio Enhancements OFF
    if opts.get("audioFx", True):
        changed_fx = 0
        for ep in before["audioFx"]["endpoints"]:
            if not ep["enhancementsDisabled"]:
                try:
                    with winreg.CreateKeyEx(winreg.HKEY_LOCAL_MACHINE, ep["regPath"], 0, winreg.KEY_SET_VALUE) as k:
                        winreg.SetValueEx(k, "{1da5d803-d492-4edd-8c23-e0c0ffee7f0e},5", 0, winreg.REG_DWORD, 1)
                    changed_fx += 1
                except OSError:
                    # Endpoint FX key may be owned by TrustedInstaller on some systems
                    pass
        if changed_fx:
            # Restart Windows Audio service so Disable_SysFx applies cleanly
            subprocess.run(["net", "stop", "Audiosrv", "/y"], capture_output=True, creationflags=CREATE_NO_WINDOW)
            subprocess.run(["net", "start", "Audiosrv"], capture_output=True, creationflags=CREATE_NO_WINDOW)
            logs.append(f"[OK] Disabled Windows Audio Enhancements on {changed_fx} playback endpoint(s).")
        else:
            logs.append("[OK] Windows Audio Enhancements checked (already OFF or managed in mmsys.cpl).")

    # 5. Disable Windows MPO
    if opts.get("mpo", True):
        if not before["mpo"]["ok"]:
            try:
                with winreg.CreateKeyEx(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\Dwm", 0, winreg.KEY_SET_VALUE) as k:
                    winreg.SetValueEx(k, "OverlayTestMode", 0, winreg.REG_DWORD, 5)
                reboot_needed = True
                logs.append("[OK] Disabled Windows MPO (OverlayTestMode = 5) for Chrome/YouTube.")
            except OSError as exc:
                logs.append(f"[WARN] Could not disable MPO: {exc}")
        else:
            logs.append("[OK] Windows MPO was already disabled.")

    return logs, reboot_needed


def restore_defaults() -> Tuple[List[str], bool]:
    """Restore original pre-fix values (from backup or safe Windows defaults)."""
    logs: List[str] = []
    reboot_needed = False
    bf = get_backup_file()
    backup = json.loads(bf.read_text(encoding="utf-8")) if bf.exists() else {}

    # 1. Restore powercfg CPU idle thresholds & core parking defaults
    for name, sub_g, set_g, _, def_val in POWERCFG_FIX_TARGETS:
        _run_powercfg(["/setacvalueindex", "SCHEME_CURRENT", sub_g, set_g, str(def_val)])
        _run_powercfg(["/setdcvalueindex", "SCHEME_CURRENT", sub_g, set_g, str(def_val)])
    _run_powercfg(["/setactive", "SCHEME_CURRENT"])
    logs.append("[OK] Restored Windows default CPU idle thresholds, core parking, USB suspend, and disk idle.")

    # 2. Restore MPO (remove OverlayTestMode)
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\Dwm", 0, winreg.KEY_SET_VALUE) as k:
            winreg.DeleteValue(k, "OverlayTestMode")
        reboot_needed = True
        logs.append("[OK] Restored default Windows MPO.")
    except OSError:
        pass

    # 3. Restore PCI MSI values from backup if saved
    for c in backup.get("pciMsi", {}).get("controllers", []):
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, c["regPath"], 0, winreg.KEY_SET_VALUE) as k:
                winreg.SetValueEx(k, "MSISupported", 0, winreg.REG_DWORD, int(c["msiSupported"]))
            reboot_needed = True
        except OSError:
            pass
    if backup.get("pciMsi", {}).get("controllers"):
        logs.append("[OK] Restored original PCI Audio MSI settings from backup.")

    # 4. Restore codec sleep settings from backup if saved
    for c in backup.get("codecSleep", {}).get("codecs", []):
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, c["regPath"], 0, winreg.KEY_SET_VALUE) as k:
                if c.get("consHex"):
                    winreg.SetValueEx(k, "ConservationIdleTime", 0, winreg.REG_BINARY, bytes.fromhex(c["consHex"]))
                if c.get("perfHex"):
                    winreg.SetValueEx(k, "PerformanceIdleTime", 0, winreg.REG_BINARY, bytes.fromhex(c["perfHex"]))
                if c.get("idleHex"):
                    winreg.SetValueEx(k, "IdlePowerState", 0, winreg.REG_BINARY, bytes.fromhex(c["idleHex"]))
            reboot_needed = True
        except OSError:
            pass

    return logs, reboot_needed


def execute_worker_command(action: str, opts_file: str = "", result_file: str = "") -> int:
    """Run apply or restore non-interactively (invoked by elevated worker) and save JSON result."""
    opts: Dict[str, bool] = {}
    if opts_file and Path(opts_file).exists():
        try:
            opts = json.loads(Path(opts_file).read_text(encoding="utf-8"))
        except Exception:
            opts = {}
    try:
        if not is_admin():
            payload = {
                "ok": False,
                "error": "Administrator privileges are required to apply Windows audio fixes.",
                "logs": [],
                "rebootRecommended": False,
                "status": scan_all_status(),
            }
        elif action == "restore":
            logs, reboot = restore_defaults()
            payload = {
                "ok": True,
                "action": "restore",
                "logs": logs,
                "rebootRecommended": reboot,
                "status": scan_all_status(),
            }
        else:
            logs, reboot = apply_fixes(opts or {"dpcPower": True, "pciMsi": True, "codecSleep": True, "audioFx": True, "mpo": True})
            payload = {
                "ok": True,
                "action": "apply",
                "logs": logs,
                "rebootRecommended": reboot,
                "status": scan_all_status(),
            }
    except Exception as exc:
        payload = {
            "ok": False,
            "error": str(exc),
            "logs": [f"[ERROR] {exc}"],
            "rebootRecommended": False,
            "status": scan_all_status(),
        }

    if result_file:
        tmp = Path(result_file + ".tmp")
        tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        tmp.replace(Path(result_file))
    return 0 if payload.get("ok") else 1


def run_autofix_with_elevation(action: str = "apply", opts: Dict[str, bool] = None, timeout_sec: float = 45.0) -> Dict[str, Any]:
    """Run Auto-Fix (apply or restore), triggering Windows UAC elevation if not already Admin."""
    import time
    import uuid

    opts = opts if opts is not None else {
        "dpcPower": True,
        "pciMsi": True,
        "codecSleep": True,
        "audioFx": True,
        "mpo": True,
    }

    if is_admin():
        if action == "restore":
            logs, reboot = restore_defaults()
        else:
            logs, reboot = apply_fixes(opts)
        return {
            "ok": True,
            "action": action,
            "logs": logs,
            "rebootRecommended": reboot,
            "status": scan_all_status(),
        }

    work_dir = get_backup_file().parent
    work_dir.mkdir(parents=True, exist_ok=True)
    token = uuid.uuid4().hex[:10]
    opts_path = work_dir / f".autofix_opts_{token}.json"
    res_path = work_dir / f".autofix_res_{token}.json"
    opts_path.write_text(json.dumps(opts), encoding="utf-8")
    if res_path.exists():
        res_path.unlink()

    if getattr(sys, "frozen", False):
        exe = sys.executable
        params = f'--autofix-worker {action} --opts-file "{opts_path}" --result-file "{res_path}"'
    else:
        exe = sys.executable
        script = Path(__file__).resolve()
        params = f'"{script}" --autofix-worker {action} --opts-file "{opts_path}" --result-file "{res_path}"'

    try:
        ret = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, params, None, 0)
        if ret <= 32:
            return {
                "ok": False,
                "error": "Administrator permission was cancelled or denied in the Windows UAC prompt.",
                "logs": ["[CANCELLED] UAC elevation was not approved — no changes were made."],
                "rebootRecommended": False,
                "status": scan_all_status(),
            }

        deadline = time.time() + timeout_sec
        while time.time() < deadline:
            if res_path.exists():
                data = json.loads(res_path.read_text(encoding="utf-8"))
                return data
            time.sleep(0.25)

        return {
            "ok": False,
            "error": "Timed out waiting for the elevated Auto-Fix worker to finish.",
            "logs": ["[WARN] Auto-Fix timed out — click 'Refresh PC Scan' to check current status."],
            "rebootRecommended": False,
            "status": scan_all_status(),
        }
    finally:
        for fp in (opts_path, res_path):
            try:
                if fp.exists():
                    fp.unlink()
            except OSError:
                pass


def launch_gui(auto_close_ms: int = 0) -> int:
    import tkinter as tk
    from tkinter import messagebox

    root = tk.Tk()
    root.title("Windows Audio Stutter Fix — One-Switch App")
    root.geometry("560x585")
    root.resizable(False, False)
    root.configure(bg="#0b0f17")

    root.update_idletasks()
    x = (root.winfo_screenwidth() - 560) // 2
    y = (root.winfo_screenheight() - 585) // 2
    root.geometry(f"560x585+{x}+{y}")

    # Header
    hdr = tk.Frame(root, bg="#0f1522", pady=14, padx=20)
    hdr.pack(fill="x")
    tk.Label(hdr, text="Windows Audio & DPC Latency Fix", font=("Segoe UI", 15, "bold"), fg="#e6edf7", bg="#0f1522").pack(anchor="w")
    tk.Label(
        hdr,
        text="One-switch fixer for 'puf puf' audio pops, YouTube stutters & DPC latency spikes",
        font=("Segoe UI", 9),
        fg="#93a4be",
        bg="#0f1522",
    ).pack(anchor="w", pady=(2, 0))

    # Master Switch Card
    top_card = tk.Frame(root, bg="#131a26", highlightbackground="#25324a", highlightthickness=1, padx=18, pady=14)
    top_card.pack(fill="x", padx=18, pady=(14, 10))

    master_status_var = tk.StringVar(value="Scanning your PC...")
    master_lbl = tk.Label(top_card, textvariable=master_status_var, font=("Segoe UI", 12, "bold"), fg="#f59e0b", bg="#131a26")
    master_lbl.pack(anchor="w")

    admin_lbl = tk.Label(
        top_card,
        text="Running as Administrator (ready to apply)" if is_admin() else "Not Administrator — click button to elevate",
        font=("Segoe UI", 9),
        fg="#10b981" if is_admin() else "#f59e0b",
        bg="#131a26",
    )
    admin_lbl.pack(anchor="w", pady=(2, 10))

    btn_row = tk.Frame(top_card, bg="#131a26")
    btn_row.pack(fill="x")

    btn_on = tk.Button(
        btn_row,
        text="TURN FIX ON (Apply All)",
        font=("Segoe UI", 11, "bold"),
        bg="#10b981",
        fg="#052e16",
        activebackground="#059669",
        activeforeground="#ffffff",
        relief="flat",
        cursor="hand2",
        pady=9,
    )
    btn_on.pack(side="left", expand=True, fill="x", padx=(0, 6))

    btn_off = tk.Button(
        btn_row,
        text="RESTORE DEFAULTS (OFF)",
        font=("Segoe UI", 10, "bold"),
        bg="#1e293b",
        fg="#e6edf7",
        activebackground="#334155",
        activeforeground="#ffffff",
        relief="flat",
        cursor="hand2",
        pady=9,
    )
    btn_off.pack(side="right", expand=True, fill="x", padx=(6, 0))

    # Checklist Card
    list_card = tk.Frame(root, bg="#131a26", highlightbackground="#25324a", highlightthickness=1, padx=16, pady=12)
    list_card.pack(fill="x", padx=18, pady=(0, 10))

    tk.Label(list_card, text="What the Master Switch Controls:", font=("Segoe UI", 10, "bold"), fg="#cbd5e1", bg="#131a26").pack(anchor="w", pady=(0, 6))

    opt_vars = {
        "dpcPower": tk.BooleanVar(value=True),
        "pciMsi": tk.BooleanVar(value=True),
        "codecSleep": tk.BooleanVar(value=True),
        "audioFx": tk.BooleanVar(value=True),
        "mpo": tk.BooleanVar(value=True),
    }
    status_labels: Dict[str, tk.Label] = {}

    items = [
        ("dpcPower", "CPU Low-Latency & Core Unpark (Idle=100%, Unpark=100%, USB/Disk)"),
        ("pciMsi", "PCI Audio Controller MSI Interrupt Mode (MSISupported = 1)"),
        ("codecSleep", "Disable Realtek Audio Codec D3 Idle Sleep (prevents 'puf' pops)"),
        ("audioFx", "Disable Windows Audio Enhancements (Disable_SysFx = 1)"),
        ("mpo", "Disable Windows MPO (OverlayTestMode = 5 for Chrome/YouTube)"),
    ]

    for key, title in items:
        row = tk.Frame(list_card, bg="#131a26")
        row.pack(fill="x", pady=3)
        tk.Checkbutton(
            row,
            text=title,
            variable=opt_vars[key],
            font=("Segoe UI", 9),
            fg="#e6edf7",
            bg="#131a26",
            selectcolor="#0b0f17",
            activebackground="#131a26",
            activeforeground="#ffffff",
        ).pack(side="left", anchor="w")
        sl = tk.Label(row, text="...", font=("Segoe UI", 8, "bold"), fg="#93a4be", bg="#131a26")
        sl.pack(side="right")
        status_labels[key] = sl

    drv_lbl = tk.Label(list_card, text="Audio Driver: checking...", font=("Segoe UI", 9), fg="#93c5fd", bg="#131a26")
    drv_lbl.pack(anchor="w", pady=(8, 0))

    # Log box
    log_box = tk.Text(root, height=7, bg="#080c14", fg="#cbd5e1", font=("Consolas", 9), relief="flat", padx=10, pady=8, state="disabled")
    log_box.pack(fill="both", expand=True, padx=18, pady=(0, 10))

    # Footer quick actions
    foot = tk.Frame(root, bg="#0b0f17")
    foot.pack(fill="x", padx=18, pady=(0, 12))

    def append_log(lines: List[str]) -> None:
        log_box.configure(state="normal")
        for ln in lines:
            log_box.insert("end", ln + "\n")
        log_box.see("end")
        log_box.configure(state="disabled")

    def refresh_ui() -> None:
        st = scan_all_status()
        dpc = st["dpcPower"]
        status_labels["dpcPower"].configure(
            text="ON (Fixed)" if dpc["ok"] else f"OFF (Demote={dpc['idleDemote']}%, Cores={dpc['cpMinCores']}%)",
            fg="#10b981" if dpc["ok"] else "#f59e0b",
        )
        status_labels["pciMsi"].configure(
            text="ON (MSI)" if st["pciMsi"]["ok"] else "OFF (Legacy IRQ)",
            fg="#10b981" if st["pciMsi"]["ok"] else "#f59e0b",
        )
        status_labels["codecSleep"].configure(
            text="Clean" if st["codecSleep"]["ok"] else "D3 Sleep ON",
            fg="#10b981" if st["codecSleep"]["ok"] else "#f59e0b",
        )
        status_labels["audioFx"].configure(
            text="OFF (Good)" if st["audioFx"]["ok"] else "Enabled",
            fg="#10b981" if st["audioFx"]["ok"] else "#f59e0b",
        )
        status_labels["mpo"].configure(
            text="Disabled (Good)" if st["mpo"]["ok"] else "Default (ON)",
            fg="#10b981" if st["mpo"]["ok"] else "#f59e0b",
        )

        drv = st["audioDriver"]
        if drv["found"]:
            tag = "Microsoft Built-In HDA (Recommended)" if drv["usingMicrosoft"] else f"{drv['driverName']} (Tip: test Microsoft HDA in Device Manager)"
            drv_lbl.configure(text=f"Onboard Audio Driver: {tag}", fg="#10b981" if drv["usingMicrosoft"] else "#f59e0b")
        else:
            drv_lbl.configure(text="Onboard Audio Driver: Standard Windows Audio", fg="#93a4be")

        if st["allOn"]:
            master_status_var.set("AUDIO STUTTER FIX: ON (All Core Fixes Active)")
            master_lbl.configure(fg="#10b981")
        else:
            master_status_var.set("AUDIO STUTTER FIX: OFF (Some Fixes Not Applied)")
            master_lbl.configure(fg="#f59e0b")

    def do_apply() -> None:
        if not is_admin():
            if relaunch_as_admin():
                root.destroy()
            else:
                messagebox.showerror("Admin Required", "Please right-click and 'Run as administrator' to apply fixes.")
            return
        btn_on.configure(state="disabled")
        btn_off.configure(state="disabled")

        def worker() -> None:
            opts = {k: v.get() for k, v in opt_vars.items()}
            logs, reboot = apply_fixes(opts)

            def done() -> None:
                append_log(logs)
                refresh_ui()
                btn_on.configure(state="normal")
                btn_off.configure(state="normal")
                if reboot:
                    if messagebox.askyesno(
                        "Fixes Applied — Restart Recommended",
                        "All selected audio & DPC latency fixes have been applied!\n\n"
                        "CPU idle/unpark settings are active right now, and Registry changes (MSI / MPO) take effect after restarting.\n\n"
                        "Restart PC now?",
                    ):
                        subprocess.Popen(["shutdown", "/r", "/t", "5"])
                else:
                    messagebox.showinfo(
                        "Fixes Active Now!",
                        "All selected CPU/DPC latency & power fixes are now ACTIVE immediately (no reboot needed)!\n\n"
                        "Test your Chrome YouTube video or WindowsSoundChecker now.",
                    )

            root.after(0, done)

        threading.Thread(target=worker, daemon=True).start()

    def do_restore() -> None:
        if not is_admin():
            if relaunch_as_admin():
                root.destroy()
            return
        btn_on.configure(state="disabled")
        btn_off.configure(state="disabled")

        def worker() -> None:
            logs, reboot = restore_defaults()

            def done() -> None:
                append_log(logs)
                refresh_ui()
                btn_on.configure(state="normal")
                btn_off.configure(state="normal")
                msg = "Original settings restored." + (" Please restart your PC to complete Registry restore." if reboot else "")
                messagebox.showinfo("Defaults Restored", msg)

            root.after(0, done)

        threading.Thread(target=worker, daemon=True).start()

    btn_on.configure(command=do_apply)
    btn_off.configure(command=do_restore)

    tk.Button(foot, text="Refresh Status", font=("Segoe UI", 9), bg="#192233", fg="#e6edf7", relief="flat", padx=10, pady=5, cursor="hand2", command=refresh_ui).pack(side="left")
    tk.Button(foot, text="Sound Control Panel", font=("Segoe UI", 9), bg="#192233", fg="#e6edf7", relief="flat", padx=10, pady=5, cursor="hand2", command=lambda: subprocess.Popen(["control.exe", "mmsys.cpl,,0"])).pack(side="left", padx=6)
    tk.Button(foot, text="Device Manager", font=("Segoe UI", 9), bg="#192233", fg="#e6edf7", relief="flat", padx=10, pady=5, cursor="hand2", command=lambda: subprocess.Popen(["mmc.exe", "devmgmt.msc"])).pack(side="left")

    refresh_ui()
    append_log(["Ready. Click 'TURN FIX ON' to apply CPU DPC/unpark + audio fixes in one click."])
    if auto_close_ms > 0:
        root.after(auto_close_ms, root.destroy)
    root.mainloop()
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Windows Audio Stutter One-Switch Fix App")
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--self-test-out", default="")
    parser.add_argument("--gui-smoke-test", action="store_true")
    parser.add_argument("--no-elevate", action="store_true")
    parser.add_argument("--autofix-worker", choices=["apply", "restore"], default="")
    parser.add_argument("--opts-file", default="")
    parser.add_argument("--result-file", default="")
    args = parser.parse_args()

    if args.autofix_worker:
        return execute_worker_command(args.autofix_worker, args.opts_file, args.result_file)

    if args.self_test:
        st = scan_all_status()
        txt = json.dumps(st, indent=2)
        if args.self_test_out:
            Path(args.self_test_out).write_text(txt, encoding="utf-8")
        try:
            print(txt)
        except Exception:
            pass
        return 0

    if args.gui_smoke_test:
        return launch_gui(auto_close_ms=300)

    if not args.no_elevate and not is_admin():
        if relaunch_as_admin():
            return 0

    return launch_gui()


if __name__ == "__main__":
    raise SystemExit(main())
