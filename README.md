# Windows Sound Checker

A free, open-source, **100% local** Windows diagnostic tool that records your PC's audio output and pinpoints why video or system sound stutters, pops, crackles, or makes **"puf puf"** buffering noises.

> **Privacy First:** Everything runs locally on your PC at `http://127.0.0.1:8765`. No audio recordings, driver lists, or system details are ever uploaded or sent anywhere. The native Windows capture helper is compiled right on your own PC from plain, readable C# source (`src/WasapiHelper.cs`) — no prebuilt binaries included.

---

## What It Helps You Solve

When Windows audio stutters or pops during video playback, it is usually hard to tell *where* the fault actually happens:
- Is it your **browser or video player** (GPU hardware acceleration / decoder)?
- Is it the **Windows Audio Engine / audio driver / virtual audio driver conflict**?
- Is it **system DPC / thread scheduling latency** starving the audio buffer?
- Or is the digital audio inside Windows completely clean, meaning the fault is **downstream** (codec power-saving sleep/wake pops, USB/Bluetooth transport, cable, or speaker hardware)?

**Windows Sound Checker** captures the exact digital audio stream leaving Windows (via native **WASAPI Loopback**) together with Windows Audio Engine packet telemetry and OS scheduling jitter, then visualizes every glitch and gives you a tailored fix checklist.

---

## How It Works

### 1. Capture & Analysis Pipeline

```mermaid
flowchart TD
    A["Video Player / Browser OR Built-in 440 Hz Clean Tone"] --> B["Windows Audio Engine (audiodg.exe)"]
    B --> C["Audio Driver & Hardware (Speakers / Headphones / USB / BT)"]
    B -->|"Digital Stream (WASAPI Loopback + Silent Clock Anchor)"| D["WasapiHelper.exe (Native Windows Core Audio)"]
    E["High-Res OS Timer Monitor"] -->|"Thread Scheduling & DPC Stall Spikes"| D
    D --> F["Recorded 16-bit PCM .wav"]
    D --> G["Packet & Latency .telemetry.json"]
    H["Windows Registry & Audio Scan (diagnostics.py)"] -->|"Drivers, Virtual Audio, Power Plan, Enhancements"| I["DSP Glitch Analyzer & Diagnosis Engine (analyzer.py)"]
    F -->|"Dropouts, Puf Thumps, Clicks, Tone Purity"| I
    G -->|"WASAPI Discontinuities & Packet Gaps"| I
    I --> J["Local Web Dashboard (127.0.0.1:8765) — Zoomable Waveform, Replay & Tailored Fixes"]
```

### 2. How It Pinpoints Your Root Cause

```mermaid
flowchart TD
    S["Record 15s Video Output (WASAPI Loopback)"] --> Q1{"Glitches or WASAPI/OS stalls captured in recording?"}
    Q1 -->|"No — Digital WAV is 100% clean"| Q2{"Did you still hear 'puf puf' live from speakers?"}
    Q2 -->|"Yes"| R1["Downstream Hardware / Driver Buffer — Check codec power-saving, USB/BT link, jack, or speakers"]
    Q2 -->|"No"| R2["Audio was clean during this test"]
    Q1 -->|"Yes — Glitch is inside Windows"| T["Run Built-in 8s Clean Tone Test (440 Hz)"]
    T --> Q3{"Does the pure 440 Hz tone ALSO glitch?"}
    Q3 -->|"Yes"| R3["System-Wide Windows Issue — Fix audio driver, disable virtual audio drivers, or reduce DPC latency"]
    Q3 -->|"No — Pure tone is smooth"| R4["Browser / Video Player Issue — Disable GPU hardware acceleration or update GPU drivers"]
```

---

## Key Features

- **5 Built-In Diagnostic Test Modes**:
  - **Record Video / Speaker Output (WASAPI Loopback)** — Captures the exact digital output leaving Windows with a silent clock anchor so real-time silence dropouts are preserved accurately.
  - **Clean Tone Test (440 Hz, 8s)** — Separates **system-wide Windows/driver issues** from **browser/video player issues** in 8 seconds.
  - **Frequency Sweep Test (180–1800 Hz, 10s)** — Catches resampling artifacts, buzzing, stereo cutouts, and buffer phase tears.
  - **Wake-Up "Puf-Puf" Pop Test (12s)** — Alternates tone and 2s silence cycles to expose codec sleep/wake DC pops.
  - **Microphone Capture** — Record what physically comes out of your speakers if the digital loopback stream is clean.
- **DSP Glitch & Stutter Detection**:
  - Audio dropouts / buffer underrun gaps
  - Low-frequency **"puf"** thumps / DC-offset pops
  - Hard waveform clicks, **high-frequency crackle/static bursts**, and **one-sided Left/Right stereo channel cutouts**
  - Digital clipping, **hardware audio clock drift (`ppm`)**, periodic glitch cadence, and pure tone purity %
- **1-Click Auto-Fix Audio (Reversible)**:
  - Automatically backs up your current Windows settings and fixes **CPU Low-Latency & Core Unpark** (`Idle Demote/Promote = 100%`, `Core Parking = 100%`, disk/USB/PCIe power), **PCI Audio Controller MSI Mode (`MSISupported = 1`)**, **Audio Codec D3 Idle Sleep**, **Windows Audio Enhancements**, and **Windows MPO (`OverlayTestMode = 5`)** with one click (after your Windows UAC approval) — plus **1-Click Restore Defaults**.
- **Windows Audio Engine Telemetry**:
  - Captures official WASAPI `DATA_DISCONTINUITY`, `TIMESTAMP_ERROR`, hardware position jumps, and packet delivery stalls (`ms`)
  - Runs a concurrent high-resolution OS thread-scheduling jitter monitor to spot DPC/CPU stalls
- **Interactive Web Dashboard**:
  - Zoomable waveform (`1x`–`8x`) with color-coded glitch markers
  - Built-in WAV playback with one-click **Jump to Glitch** buttons
  - Listening confirmation ("Heard live?" vs. "Heard in recorded WAV?") that automatically refines the diagnosis
  - Local PC audio risk scan (installed audio drivers, **PCI Audio Controller MSI Interrupt Mode (`MSISupported`)**, **codec D3 idle sleep**, **CPU deep-idle C-states**, **Windows MPO**, **VBS / Memory Integrity & BIOS SMI stall guidance**, **USB Wi-Fi DPC risk**, outdated network/GPU drivers, virtual audio drivers, sample rate, audio enhancements, power plan)
  - Saved recording history (`recordings/`) so you can compare **Before Fix** vs. **After Fix**

---

## Requirements

- **Windows 10 or Windows 11** (uses built-in Windows WASAPI & `.NET Framework 4.x csc.exe`)
- **Python 3.8 or newer** ([python.org/downloads](https://www.python.org/downloads/) — check *"Add python.exe to PATH"* during install)
- **No external Python packages required!** *(Optional: run `pip install -r requirements.txt` if you also want live CPU/RAM metrics in the sidebar.)*

---

## Quick Start

### Option A — Standalone App (`.exe`, No Python Needed)
1. Download **`WindowsSoundChecker.exe`** from the [Releases page](https://github.com/misbahedm/windows-sound-checker/releases).
2. Double-click **`WindowsSoundChecker.exe`** — it starts a compact control window and opens the Sound Checker dashboard automatically in your browser.
3. Close the control window (or click **Stop & Exit**) when finished. Recordings are saved locally in a `recordings/` folder next to the `.exe`.

*(Note: Because it is a free, unsigned open-source `.exe`, Windows SmartScreen may show "Windows protected your PC" on first run — click **More info → Run anyway**, or build the `.exe` yourself from source below.)*

### Option B — Run Directly From Source (Python 3.8+)
1. **Download or clone this repository:**
   ```bash
   git clone https://github.com/misbahedm/windows-sound-checker.git
   cd windows-sound-checker
   ```
   *(Or click **Code → Download ZIP** on GitHub and extract the folder.)*

2. **Start the app:**
   - Double-click **`Start Sound Checker.bat`**
   - *Or run from a terminal:*
     ```bash
     python src/server.py
     ```
   On first run, the app automatically compiles `bin/WasapiHelper.exe` from `src/WasapiHelper.cs` (takes ~1 second) and opens your browser to **`http://127.0.0.1:8765`**.

### Build Your Own `WindowsSoundChecker.exe`
```bash
pip install pyinstaller psutil
python build_exe.py
```
*(Or double-click **`Build Exe.bat`**.)* The single-file executable is created at `dist/WindowsSoundChecker.exe`.  
This repository also includes a GitHub Actions workflow (`.github/workflows/build-release.yml`) that builds `WindowsSoundChecker.exe` cleanly in GitHub's cloud Windows runner whenever you push a version tag (e.g., `git tag v1.0.0 && git push origin v1.0.0`).

---

## How to Diagnose Your Sound Problem (3 Steps)

### Step 1 — Record Your Video Output (15s)
1. Start playing the video where you hear the stuttering or **"puf puf"** sound.
2. In the Sound Checker dashboard, click **Record Output Audio**.
3. When analysis finishes, replay the recorded `.wav` directly in the dashboard and click **Yes / No** on the two listening questions:
   - *Did you hear the "puf puf" / stutter live?*
   - *Can you hear it inside the recorded WAV?*

### Step 2 — Run the Built-In Clean Tone Test (8s)
1. Pause your video so nothing else is playing.
2. Click **Run 8s Clean Tone Test**.

### Step 3 — Read Your Verdict & Apply One Fix at a Time

| What You Observe | Likely Root Cause | Where to Start |
|---|---|---|
| **Glitches appear in BOTH Video & Clean Tone recordings** (or WASAPI packet gaps > 45 ms / OS stalls > 15 ms) | **System-wide Windows audio driver, virtual audio conflict, or DPC latency** | Update or switch audio driver to Microsoft's generic `High Definition Audio Device`, temporarily disable virtual audio drivers, set High Performance power plan, disable USB selective suspend & PCIe Link State Power Management. |
| **Video recording glitches, but Clean Tone Test is 100% clean** | **Browser / video player / GPU hardware acceleration** | Disable hardware/graphics acceleration in your browser, update GPU drivers, or test a local player (like VLC). |
| **Recorded WAV & WASAPI telemetry are 100% clean, yet you STILL hear "puf puf" from your speakers/headphones** | **Downstream of Windows** (codec power-saving sleep/wake pop, driver hardware buffer, USB/Bluetooth link, or physical cable/speaker) | Test a different headphone/jack/HDMI output, disable audio enhancements & exclusive mode, set format to `24-bit, 48000 Hz`, and turn off USB/codec power saving. |

After each fix, run another recording and compare the glitch counts and **Max Packet Gap (ms)** against your previous saved tests!

---

## Project Structure

```text
.
├── Start Sound Checker.bat      # One-click Windows launcher
├── requirements.txt             # Optional psutil dependency
├── LICENSE                      # MIT License
├── README.md                    # Documentation
├── src/
│   ├── WasapiHelper.cs          # Native C# Windows WASAPI loopback/mic capture & tone generator
│   ├── analyzer.py              # Pure-Python DSP glitch detector & diagnosis engine
│   ├── diagnostics.py           # Local Windows audio device, driver, & settings inspector
│   └── server.py                # Local HTTP server (127.0.0.1:8765)
├── static/
│   ├── index.html               # Dashboard layout
│   ├── styles.css               # Dark-mode styling
│   └── app.js                   # Interactive waveform, playback & API client
└── tests/
    └── test_sound_checker.py    # Synthetic DSP, live WASAPI, and HTTP route tests
```

*(Runtime folders `bin/` and `recordings/` are created automatically and ignored by `.gitignore`.)*

---

## Running Tests

```bash
python tests/test_sound_checker.py
```

This verifies:
- Synthetic audio glitch detection (dropouts, "puf" thumps, clicks, clean tone purity, and diagnosis verdicts)
- Live Windows WASAPI device detection and 2-second loopback capture/analysis
- HTTP API route handlers

---

## Safety & Disclaimer

- Sound Checker **never modifies your system in the background**. Changes are only made if you explicitly click **Auto-Fix Audio Now** (or **Restore Defaults**) and approve the standard Windows Administrator (UAC) prompt.
- Before applying any Auto-Fix change, your original values are automatically backed up locally (`fix_backups/audio_fix_backup.json`) so you can click **Restore Defaults** anytime.
- Quick-action buttons (`Sound Control Panel`, `Device Manager`, `Power Options`) simply open standard built-in Windows control panels.

---

## License

Released under the [MIT License](LICENSE).
