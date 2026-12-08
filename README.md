# LidarStage

LidarStage is a real-time 2D LiDAR multi-touch tracking and spatial calibration system for interactive LED walls, projection surfaces, and large-format displays. It pairs a compiled C++20 processing core with a Python orchestration server and a web-based workstation UI to convert raw polar LiDAR scans into calibrated, low-jitter touch coordinates streamed at 120–240 Hz.

![LidarStage Workstation](docs/lidarstage-workstation.png)

---

## Core Architecture

- **Native C++20 Core (`backend/native/lidar_core.cpp`)**: Compiled AVX2 DLL loaded via `ctypes` (`backend/native_engine.py`), with automatic Python fallback. Handles polar-to-Cartesian projection, Adaptive Breakpoint Detection (ABD) clustering, Kuhn-Munkres assignment, and NIS-gated Adaptive Kalman + 1-Euro filtering.
- **Multi-Stage Spatial Calibration (`backend/calibration.py`, `backend/manual_grid.py`)**:
  - 4, 9, 16, and 25-point projective homography with local warp compensation and Leave-One-Out Cross-Validation (LOOCV).
  - 20-point Delaunay-triangulated manual grid fine-tuning for localized bezel or optical distortion correction.
  - RANSAC plane/line fitting and sensor pitch/roll parallelism diagnostics.
- **LED Wall Sub-Region ROI (`backend/config.py`, `backend/display.py`)**: Maps active touch areas onto offset sub-rectangles of ultrawide or multi-cabinet LED canvases (e.g., NovaStar controllers), emitting both surface-local (`norm_x/y`) and full-canvas (`canvas_norm_x/y`) coordinates.
- **High-Rate Output & OS Control (`backend/outputs.py`, `backend/pointer.py`)**:
  - Single-port UDP (`9000` default) supporting **LSTP v1** (packed little-endian binary: 32-byte header, 80 bytes per touch record) and compact JSON at 120–240 Hz.
  - Built-in RFC 6455 WebSocket server (`ws://127.0.0.1:8080/ws`).
  - Windows `SendInput` pointer/mouse injection with dwell-click and multi-monitor virtual desktop routing.
- **Deterministic Recording & Replay (`backend/recording.py`)**: Captures raw sensor frames to `.ldf` files for offline calibration, A/B filter tuning, and timeline-scrubbed playback.
- **Supported Hardware (`backend/protocol.py`)**: LDROBOT 2D LiDARs over UART/USB (`LD06`, `LD19`, `STL-19P`, `D500`, `STL_06P` at 230400+ baud), plus an internal mock simulator for offline development.

---

## Comparison with Existing GitHub Projects

Most open-source LiDAR touch tools on GitHub target single-sensor prototyping or act as protocol-only bridges. LidarStage is structured as an integrated production pipeline:

| Capability | Typical GitHub Scripts (`MML0/LiDAR-Touch-Tracking`, `kamiyam/slamtec-rplidar-touch`) | Protocol Bridges (`InteractiveScapeGmbH/TouchBridge`) | LidarStage |
|---|---|---|---|
| **Processing Core** | Pure Python or Processing loop; tied to sensor scan rate (10–15 Hz) | External tracker required (TUIO input only) | C++20 AVX2 core (`lidar_core.dll`) decoupled from sensor rate; 120–240 Hz output |
| **Calibration** | Basic 4-point homography or manual bounds | None (assumes pre-calibrated TUIO) | 4/9/16/25-point homography, LOOCV metrics, RANSAC plane/line fit, 20-point Delaunay grid |
| **Filtering & Prediction** | Distance threshold / simple moving average | None | Adaptive background subtraction, ABD clustering, NIS-gated Kalman + 1-Euro filter |
| **Output Protocols** | Basic OSC or raw JSON | OS `uinput` / touch injection | LSTP v1 binary UDP, JSON UDP, WebSocket, and Windows `SendInput` pointer injection |
| **Sub-Region / Multi-Wall** | Single full-screen normalization | Single screen mapping | Offset ROI sub-region mapping (`norm_x/y` + `canvas_norm_x/y`) and multi-monitor window snapping |
| **Operator Tooling** | CLI or minimal debug canvas | CLI / daemon | 6-stage CAD workstation UI, live diagnostics, presets, and `.ldf` session replay |

---

## Quick Start (Windows)

### 1. Automated Setup
Run [`install.bat`](install.bat) to create `.venv`, install Python dependencies (`numpy`, `pyserial`, `scipy`, `python-osc`), verify `lidar_core.dll`, and check the pre-built frontend bundle.

### 2. Launch Application
Double-click [`LidarStage.bat`](LidarStage.bat) (or run `python desktop.py`) to start the backend and open the standalone workstation window.

To run the server headless and open the UI in any browser at `http://127.0.0.1:8080`:
```bash
python -m backend.server
```

### 3. Workstation Workflow
1. **Setup**: Select serial port (`AUTO` or `COMx`), configure display dimensions, target monitor, and sensor mount pose on the CAD blueprint, then capture the static background model.
2. **Calibrate**: Run 4/9/16/25-point projective calibration on the target display, then refine edge/corner accuracy with the 20-point manual grid if needed.
3. **Tracking**: Tune clustering, Kalman/1-Euro smoothing, and dwell/confidence thresholds.
4. **Stage & Outputs**: Enable UDP (`BINARY` LSTP v1 recommended for 120/240 Hz) or Windows pointer injection.
5. **Diagnostics**: Inspect frame timing, protocol CRC health, and calibration drift.

---

## Engine Integrations

Complete setup instructions, coordinate definitions, and packet schemas are documented in [`INTEGRATION_AND_USAGE_GUIDE.md`](INTEGRATION_AND_USAGE_GUIDE.md).

- **Unity**: [`unity/LidarStageController.cs`](unity/LidarStageController.cs) — zero-dependency double-buffered UDP receiver with object pooling ([Guide](unity/UNITY_USAGE_GUIDE.md)).
- **TouchDesigner**: [`integrations/touchdesigner/LidarStageUDP.py`](integrations/touchdesigner/LidarStageUDP.py) — `UDP In DAT` callback populating `Table DAT` -> `DAT to CHOP` ([Guide](integrations/touchdesigner/README_TOUCHDESIGNER.md)).
- **Unreal Engine 5**: [`integrations/unreal/LidarStageUdpComponent.h`](integrations/unreal/LidarStageUdpComponent.h) — ActorComponent with Blueprint events for Niagara and UMG ([Guide](integrations/unreal/README_UNREAL.md)).

---

## Development & Testing

### Frontend Build
```bash
cd frontend
npm install
npm run build
```

### Native C++ Core Build (Windows MSVC x64)
```bat
backend\native\build.bat
```

### Backend Unit Tests
```bash
python -m unittest discover -s backend/tests
```

---

## Repository Structure

```text
├── backend/
│   ├── native/              # C++20 HyperCore engine source, header, MSVC build script, DLL
│   ├── profiles/            # Saved venue and display calibration profiles
│   ├── tests/               # Unit and integration test suites
│   ├── background.py        # Statistical background subtraction
│   ├── calibration.py       # Homography, RANSAC, LOOCV, and tilt diagnostics
│   ├── config.py            # Configuration schema and atomic persistence
│   ├── display.py           # Windows monitor enumeration and target window routing
│   ├── manual_grid.py       # 20-point Delaunay spatial fine-tuning
│   ├── native_engine.py     # ctypes bridge to lidar_core.dll
│   ├── outputs.py           # Single-port UDP (LSTP v1 / JSON) dispatcher
│   ├── pipeline.py          # Multi-tier coordinate transformation pipeline
│   ├── pointer.py           # Windows SendInput mouse/pointer injection
│   ├── protocol.py          # LDROBOT packet decoder and CRC8 verification
│   ├── recording.py         # .ldf binary session recorder and replay engine
│   ├── server.py            # HTTP & RFC 6455 WebSocket server
│   ├── tracker.py           # ABD clustering, Hungarian assignment, Kalman smoothing
│   └── transport.py         # Serial transport and auto-reconnect watchdog
├── frontend/                # React + TypeScript + Vite workstation UI and dist bundle
├── integrations/            # TouchDesigner and Unreal Engine 5 receivers
├── unity/                   # Unity C# controller and usage guides
├── docs/                    # Documentation assets
├── desktop.py               # Standalone desktop window launcher
├── install.bat              # Windows environment and dependency installer
├── LidarStage.bat           # Desktop application launcher
└── INTEGRATION_AND_USAGE_GUIDE.md
```
