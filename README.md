# LidarStage

**LidarStage** is a high-performance interactive LiDAR touch, gesture, and tracking engine designed for interactive exhibitions, projection mapping, LED walls, and multi-touch surface displays using 2D LiDAR sensors (such as LD19, D300, LD06, STL27L).

---

## Features

- **High-Rate 2D LiDAR Pipeline**: Low-latency parsing of LD-LiDAR packets over high-speed serial (230400+ baud), frame assembling, and point filtering.
- **Advanced Calibration & Warping**:
  - 4-point, 8-point, and 16-point homography & affine transformations.
  - Multi-zone interaction boundary clipping (rectangular, circular, polygon).
  - Local Grid Warping and RANSAC outlier rejection for non-linear optical distortion.
- **Dynamic Background Subtraction**: Adaptive temporal statistical baseline with ring buffer averaging to filter out static objects and room boundaries.
- **Multi-Touch & Pointer Emulation**:
  - Windows multi-touch injection and mouse cursor emulation.
  - Kuhn-Munkres (Hungarian algorithm) cluster tracking with Kalman filtering and velocity estimation.
- **Broad Output Protocols**:
  - Native RFC 6455 WebSocket streaming.
  - Open Sound Control (OSC) for TouchDesigner, Resolume, Unity, and Unreal Engine.
- **Recording & Deterministic Replay**: Capture raw sessions into `.ldf` format with playback speed adjustment, timeline scrubbing, and loop modes.
- **Standalone Desktop App**: Launchable directly as a native-feel desktop application window or via web browser at `http://localhost:8080`.

---

## Project Structure

```
├── backend/                  # Core Python engine
│   ├── background.py         # Adaptive background subtraction model
│   ├── calibration.py        # Homography, grid warping & calibration state machine
│   ├── config.py             # Configuration schemas & preset management
│   ├── display.py            # Windows display monitor enumeration & mapping
│   ├── outputs.py            # OSC & external network dispatchers
│   ├── pipeline.py           # Real-time LiDAR point processing pipeline
│   ├── pointer.py            # Windows pointer and touch input injection
│   ├── protocol.py           # LD-LiDAR packet framer and CRC verification
│   ├── recording.py          # Session recording and deterministic replay
│   ├── sensor_master.py      # Hardware profile and factory calibration
│   ├── server.py             # Pure-Python RFC 6455 WebSocket & HTTP server
│   ├── tracker.py            # Multi-object clustering & Hungarian tracker
│   ├── transport.py          # Serial port communication & auto-reconnect watchdog
│   ├── profiles/             # Stored calibration profiles
│   └── tests/                # Pipeline, tracking, and calibration unit tests
├── frontend/                 # Web visualizer & calibration UI
│   ├── src/                  # React & TypeScript source files
│   ├── dist/                 # Pre-compiled static assets
│   ├── package.json          # Node dependencies
│   └── vite.config.ts        # Vite build configuration
├── ldlidar_sdk-master/       # Reference C++ SDK and sample tools
├── recordings/               # Recorded session datasets (.ldf)
├── desktop.py                # Standalone desktop application launcher
├── LidarStage.bat            # Windows batch shortcut for desktop app
├── run.bat                   # Batch execution script
├── start.ps1                 # PowerShell startup script
└── requirements.txt          # Python dependencies
```

---

## Quick Start

### 1. Requirements

- **Python 3.10+** (64-bit recommended)
- **Windows 10 / 11** (for native multi-touch & pointer injection)
- Supported 2D LiDAR connected via USB-UART (e.g., COM3)

### 2. Install Dependencies

```powershell
pip install -r requirements.txt
```

### 3. Run LidarStage

#### Option A: Standalone Desktop Window (Recommended)
Double-click `run.bat` or run:
```powershell
python desktop.py
```

#### Option B: Headless / Browser Mode
```powershell
python -m backend.server
```
Then open [http://localhost:8080](http://localhost:8080) in your browser.

---

## Building the Frontend (Optional)

The pre-compiled frontend is included in `frontend/dist/`. If you want to modify or rebuild the UI:

```powershell
cd frontend
npm install
npm run build
```

---

## Testing

Run unit tests across the processing pipeline:

```powershell
python -m unittest discover -s backend/tests -p "test_*.py"
```

---

## License

MIT License. See individual files for licensing details.
