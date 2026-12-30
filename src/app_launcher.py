"""Desktop EXE entry point for Windows Sound Checker.

Launches the local HTTP dashboard on 127.0.0.1, opens the user's browser,
and shows a compact dark-mode control window (no black console window)
so closing the window cleanly shuts down the local server.
"""

import argparse
import json
import subprocess
import sys
import threading
import webbrowser
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parent
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

import audio_fix_switch  # noqa: E402
import diagnostics  # noqa: E402
import server  # noqa: E402


def run_self_test(out_path: str = "") -> int:
    """Headless verification mode for validating the standalone EXE bundle."""
    base = diagnostics.get_resource_base_dir()
    rec_dir = diagnostics.get_writable_data_dir()
    static_ok = all((base / "static" / f).exists() for f in ("index.html", "app.js", "styles.css"))
    wasapi = diagnostics.get_wasapi_devices()
    payload = {
        "frozen": bool(getattr(sys, "frozen", False)),
        "staticBundleOk": static_ok,
        "wasapiHelperExists": (base / "bin" / "WasapiHelper.exe").exists(),
        "recordingsDirWritable": rec_dir.exists(),
        "renderDevicesCount": len(wasapi.get("renderDevices", [])),
        "error": wasapi.get("error", ""),
    }
    text = json.dumps(payload)
    if out_path:
        Path(out_path).write_text(text, encoding="utf-8")
    try:
        print(text)
    except Exception:
        pass
    if not static_ok or not payload["wasapiHelperExists"] or payload["error"]:
        return 1
    return 0


def run_desktop_app(preferred_port: int = 8765, open_browser: bool = True) -> int:
    """Start local Sound Checker server and show compact native control window."""
    try:
        diagnostics.ensure_wasapi_helper()
    except Exception:
        pass  # Reported gracefully in dashboard diagnostics if missing

    try:
        httpd, port = server.create_server("127.0.0.1", preferred_port)
    except OSError as exc:
        _show_error("Windows Sound Checker", f"Could not start local server:\n{exc}")
        return 1

    url = f"http://127.0.0.1:{port}"
    srv_thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    srv_thread.start()

    if open_browser:
        threading.Timer(0.4, lambda: webbrowser.open(url)).start()

    try:
        import tkinter as tk

        root = tk.Tk()
        root.title("Windows Sound Checker")
        root.geometry("410x245")
        root.resizable(False, False)
        root.configure(bg="#0b0f17")

        # Center window on screen
        root.update_idletasks()
        x = (root.winfo_screenwidth() - 410) // 2
        y = (root.winfo_screenheight() - 245) // 2
        root.geometry(f"410x245+{x}+{y}")

        tk.Label(
            root,
            text="Windows Sound Checker",
            font=("Segoe UI", 14, "bold"),
            fg="#e6edf7",
            bg="#0b0f17",
        ).pack(pady=(18, 4))

        tk.Label(
            root,
            text=f"Running locally at {url}",
            font=("Segoe UI", 10),
            fg="#10b981",
            bg="#0b0f17",
        ).pack()

        tk.Label(
            root,
            text="100% local — nothing leaves your PC.\nKeep this window open while checking your audio.",
            font=("Segoe UI", 9),
            fg="#93a4be",
            bg="#0b0f17",
            justify="center",
        ).pack(pady=(6, 16))

        btn_frame = tk.Frame(root, bg="#0b0f17")
        btn_frame.pack(fill="x", padx=28)

        tk.Button(
            btn_frame,
            text="Open Dashboard in Browser",
            font=("Segoe UI", 10, "bold"),
            bg="#2563eb",
            fg="#ffffff",
            activebackground="#1d4ed8",
            activeforeground="#ffffff",
            relief="flat",
            cursor="hand2",
            pady=7,
            command=lambda: webbrowser.open(url),
        ).pack(fill="x", pady=(0, 8))

        row = tk.Frame(btn_frame, bg="#0b0f17")
        row.pack(fill="x")

        tk.Button(
            row,
            text="Recordings Folder",
            font=("Segoe UI", 9, "bold"),
            bg="#192233",
            fg="#e6edf7",
            activebackground="#233049",
            activeforeground="#ffffff",
            relief="flat",
            cursor="hand2",
            pady=6,
            command=lambda: subprocess.Popen(["explorer.exe", str(server.RECORDINGS_DIR)]),
        ).pack(side="left", expand=True, fill="x", padx=(0, 5))

        def on_close() -> None:
            try:
                httpd.shutdown()
                httpd.server_close()
            except Exception:
                pass
            root.destroy()

        tk.Button(
            row,
            text="Stop & Exit",
            font=("Segoe UI", 9, "bold"),
            bg="#991b1b",
            fg="#ffffff",
            activebackground="#b91c1c",
            activeforeground="#ffffff",
            relief="flat",
            cursor="hand2",
            pady=6,
            command=on_close,
        ).pack(side="right", expand=True, fill="x", padx=(5, 0))

        root.protocol("WM_DELETE_WINDOW", on_close)
        root.mainloop()
    except Exception:
        # Fallback if Tk display is unavailable
        try:
            srv_thread.join()
        except KeyboardInterrupt:
            pass
        finally:
            httpd.shutdown()
            httpd.server_close()

    return 0


def _show_error(title: str, msg: str) -> None:
    try:
        import ctypes

        ctypes.windll.user32.MessageBoxW(0, msg, title, 0x10)
    except Exception:
        sys.stderr.write(f"{title}: {msg}\n")


def main() -> int:
    parser = argparse.ArgumentParser(description="Windows Sound Checker Standalone App")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--self-test-out", default="")
    parser.add_argument("--autofix-worker", choices=["apply", "restore"], default="")
    parser.add_argument("--opts-file", default="")
    parser.add_argument("--result-file", default="")
    args = parser.parse_args()

    if args.autofix_worker:
        return audio_fix_switch.execute_worker_command(args.autofix_worker, args.opts_file, args.result_file)

    if args.self_test:
        return run_self_test(args.self_test_out)
    return run_desktop_app(preferred_port=args.port, open_browser=not args.no_browser)


if __name__ == "__main__":
    raise SystemExit(main())
