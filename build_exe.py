"""Build standalone WindowsSoundChecker.exe using built-in csc.exe + PyInstaller."""

import shutil
import struct
import subprocess
import sys
import zlib
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
SRC_DIR = BASE_DIR / "src"
sys.path.insert(0, str(SRC_DIR))
import diagnostics  # noqa: E402


def create_app_icon(ico_path: Path) -> Path:
    """Generate a crisp 64x64 waveform PNG wrapped in a valid Windows .ico file (pure stdlib)."""
    w, h = 64, 64
    rows = []
    bars = [12, 22, 38, 28, 48, 34, 20, 14]
    for y in range(h):
        row = bytearray([0])  # PNG filter type 0
        for x in range(w):
            # Rounded dark-blue gradient background
            dx = min(x, w - 1 - x)
            dy = min(y, h - 1 - y)
            in_corner = dx < 12 and dy < 12 and ((12 - dx) ** 2 + (12 - dy) ** 2 > 144)
            if in_corner:
                row.extend((0, 0, 0, 0))
                continue

            # Background gradient (deep blue -> cyan accent)
            r = int(15 + (x / w) * 18)
            g = int(28 + (y / h) * 42)
            b = int(68 + ((x + y) / (w + h)) * 120)
            a = 255

            # Waveform bars in center
            if 12 <= x < 52:
                slot = (x - 12) // 5
                pos_in_slot = (x - 12) % 5
                if 0 <= slot < len(bars) and pos_in_slot < 3:
                    half = bars[slot] // 2
                    if abs(y - h // 2) <= half:
                        r, g, b = 56, 210, 248

            row.extend((r, g, b, a))
        rows.append(bytes(row))

    raw_img = b"".join(rows)

    def _chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)
    png_data = (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", ihdr)
        + _chunk(b"IDAT", zlib.compress(raw_img, 9))
        + _chunk(b"IEND", b"")
    )

    # Wrap PNG inside ICO container (Vista/Win10/Win11 native PNG-in-ICO format)
    ico_header = struct.pack("<HHH", 0, 1, 1)
    ico_entry = struct.pack("<BBBBHHII", w, h, 0, 0, 1, 32, len(png_data), 6 + 16)
    ico_path.parent.mkdir(parents=True, exist_ok=True)
    ico_path.write_bytes(ico_header + ico_entry + png_data)
    return ico_path


def main() -> int:
    print("1/3 Compiling native Windows WASAPI helper (bin/WasapiHelper.exe)...")
    helper_exe = diagnostics.ensure_wasapi_helper()
    print(f"    OK: {helper_exe.name} ({helper_exe.stat().st_size:,} bytes)")

    print("2/3 Generating Windows app icon...")
    icon_path = create_app_icon(BASE_DIR / "build" / "app_icon.ico")

    print("3/3 Packaging standalone single-file WindowsSoundChecker.exe via PyInstaller...")
    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onefile",
        "--windowed",
        "--name",
        "WindowsSoundChecker",
        "--icon",
        str(icon_path),
        "--paths",
        str(SRC_DIR),
        "--add-data",
        f"{BASE_DIR / 'static'};static",
        "--add-data",
        f"{helper_exe};bin",
        "--hidden-import",
        "analyzer",
        "--hidden-import",
        "audio_fix_switch",
        "--hidden-import",
        "diagnostics",
        "--hidden-import",
        "server",
        str(SRC_DIR / "app_launcher.py"),
    ]

    proc = subprocess.run(cmd, cwd=str(BASE_DIR))
    if proc.returncode != 0:
        print("ERROR: PyInstaller build failed.")
        return proc.returncode

    out_exe = BASE_DIR / "dist" / "WindowsSoundChecker.exe"
    if not out_exe.exists():
        print("ERROR: Expected output EXE not found.")
        return 1

    # Remove generated .spec clutter
    spec_file = BASE_DIR / "WindowsSoundChecker.spec"
    if spec_file.exists():
        spec_file.unlink()

    size_mb = out_exe.stat().st_size / (1024 * 1024)
    print(f"\nBUILD SUCCESS: {out_exe} ({size_mb:.1f} MB)")
    print("Double-click dist\\WindowsSoundChecker.exe on any Windows 10/11 PC (no Python required)!")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
