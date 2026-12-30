"""Build standalone AudioFixSwitch.exe (One-Switch Audio & DPC Latency Fix App)."""

import subprocess
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
SRC_DIR = BASE_DIR / "src"
sys.path.insert(0, str(BASE_DIR))
import build_exe  # noqa: E402


def main() -> int:
    print("1/2 Generating app icon...")
    icon_path = build_exe.create_app_icon(BASE_DIR / "build" / "switch_icon.ico")

    print("2/2 Packaging standalone AudioFixSwitch.exe via PyInstaller...")
    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onefile",
        "--windowed",
        "--name",
        "AudioFixSwitch",
        "--icon",
        str(icon_path),
        str(SRC_DIR / "audio_fix_switch.py"),
    ]
    proc = subprocess.run(cmd, cwd=str(BASE_DIR))
    if proc.returncode != 0:
        print("ERROR: PyInstaller build failed.")
        return proc.returncode

    spec_file = BASE_DIR / "AudioFixSwitch.spec"
    if spec_file.exists():
        spec_file.unlink()

    out_exe = BASE_DIR / "dist" / "AudioFixSwitch.exe"
    if not out_exe.exists():
        print("ERROR: AudioFixSwitch.exe not found.")
        return 1

    size_mb = out_exe.stat().st_size / (1024 * 1024)
    print(f"\nBUILD SUCCESS: {out_exe} ({size_mb:.1f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
