# LidarStage — Universal Integration & Usage Guide

This guide explains how to connect **LidarStage** to **any** application or engine:
- **Unity** (`LidarStageController.cs`)
- **TouchDesigner** (`LidarStageUDP.py`)
- **Unreal Engine 5** (`LidarStageUdpComponent`)
- **Any Standard Windows App** (Browser, PowerPoint, Media Players, Kiosks — via built-in Mouse/Pointer emulation, zero code)
- **Web Apps / WebGL / Three.js / Node.js** (via WebSocket `ws://127.0.0.1:8080/ws`)
- **Any Custom App or Language** (Python, C++, C#, Processing, Max/MSP, etc. — via UDP `JSON` or `LSTP v1 Binary`)

---

## 1. LidarStage Output Settings (Common to All Engines)

In the **LidarStage** UI -> **Outputs** panel (or `backend/lidarstage_config.json`):
1. **Enable UDP Output**: Turn on UDP (`udp_enabled = true`).
2. **Host & Port**:
   - Same PC: `127.0.0.1` on port `9000`.
   - Different PC on the same LAN: set `udp_host` to the target PC's IPv4 address and allow UDP port `9000` in Windows Firewall.
3. **UDP Wire Format**:
   - **`BINARY (LSTP v1)`** *(Recommended)*: Zero-GC fixed binary packets (`32B` header + `80B` per touch). Best for `120 Hz` or `240 Hz` multi-touch.
   - **`JSON`**: Human-readable UTF-8 JSON (`{"type":"touches", "touches":[...]}`). Ideal for quick prototyping or languages where parsing JSON is simpler.
4. **UDP Transmit Rate**: `120` or `240 Hz`.

---

## 2. Coordinate Systems Reference

Every touch record emitted by LidarStage includes multiple coordinate spaces so you can pick the one that fits your target app:

| Field | Range / Units | Origin & Direction | Best For |
|---|---|---|---|
| `norm_x`, `norm_y` | `0.0 .. 1.0` | `(0,0)` = Top-Left, `(1,1)` = Bottom-Right | **Recommended default** (includes Homography, LocalWarp, and ManualGrid calibration). |
| `canvas_norm_x`, `canvas_norm_y` | `0.0 .. 1.0` | Normalized across the full multi-wall canvas | NovaStar / sub-region LED walls where the touch zone is a sub-rectangle of a larger canvas. |
| `mm_x`, `mm_y` | Millimeters | Calibrated physical surface coordinates | CAD, physical scale displays, architectural walls. |
| `screen_x`, `screen_y` | Pixels | Active display pixel coordinates | 2D screen-space UIs. |
| `canvas_x`, `canvas_y` | Pixels | Full canvas pixel coordinates | Multi-screen / sub-region canvases. |
| `stage_x`, `stage_y` | Meters | Raw pre-homography sensor stage meters | Only if you intentionally want uncalibrated physical meters. |
| `vx`, `vy`, `speed` | m/s | Physical velocity vector and scalar speed | Fluid sims, particle velocity, swipe/throw mechanics. |
| `dwell_sec`, `radius_m`, `confidence` | sec, m, `0..1` | Hold duration, cluster radius, tracking confidence | Hold-to-click triggers, object size detection. |

> **Y-Axis Note:** `norm_y = 0` is **Top** and `norm_y = 1` is **Bottom**. In bottom-left coordinate systems (OpenGL/GLSL, Unity Viewport, etc.), flip Y using `1.0 - norm_y`.

---

## 3. Unity (`unity/LidarStageController.cs`)

See [`unity/UNITY_USAGE_GUIDE.md`](unity/UNITY_USAGE_GUIDE.md) for the complete Unity Inspector & C# scripting manual.

**Quick Setup:**
1. Copy `unity/LidarStageController.cs` into your Unity project's `Assets/Scripts/` folder (zero external packages required).
2. Add **LidarStage -> Lidar Object Controller** to an empty `GameObject` (e.g., `LidarManager`).
3. Set `udpPort = 9000`, `coordinateSource = Normalized_0_To_1`, and leave `enableSmoothing` **unchecked** (LidarStage already applies Kalman + 1-Euro smoothing in C++).
4. Choose your `mappingMode`:
   - `WallPlane_XY` for vertical LED walls / projections (set `worldScale` X & Y to match aspect ratio).
   - `FloorPlane_XZ` for interactive floors (set `worldScale` X & Z).
   - `UICanvas2D` for Unity UI (`uiCanvasRect` + `uiCursor`).
   - `ViewportToWorld3D` for 3D camera-relative interactions (`targetCamera` + `cameraDistance`).
5. For multi-touch prefabs, enable `enableMultiTouchSpawner`, assign `touchPrefab`, and set `prewarmPoolCount` (e.g., `16`).
6. For physics collisions, attach `Rigidbody` (kinematic) or `Rigidbody2D` and check `usePhysicsMove`.

---

## 4. TouchDesigner (`integrations/touchdesigner/`)

1. Drop a **`UDP In DAT`** (`udpin1`):
   - **Row/Callback Format**: `Per Message` (or `One Per Byte Array`).
   - **Port**: `9000` (match LidarStage Outputs).
   - **Maximum Lines**: `10`.
2. Drop a **`Table DAT`** named `lidar_touches` (and optionally `lidar_meta`) next to `udpin1`.
3. Paste the contents of [`integrations/touchdesigner/LidarStageUDP.py`](integrations/touchdesigner/LidarStageUDP.py) into `udpin1`'s linked Callbacks DAT.
4. Connect `lidar_touches` -> **`DAT to CHOP`** (`First Row is Names`, `First Column is Values`, `Output: Channel per Column`) to drive SOPs, POPs, TOP uniforms, or GPU instancing at 120–240 Hz.
5. In GLSL/TOP shaders, flip Y via `1.0 - norm_y`. Use `vx`, `vy`, and `speed` directly for fluid solvers and particle forces.

---

## 5. Unreal Engine 5 (`integrations/unreal/`)

1. In `YourProject.Build.cs`, add `"Sockets"`, `"Networking"`, `"Json"` to `PublicDependencyModuleNames`.
2. Copy `integrations/unreal/LidarStageUdpComponent.h` and `LidarStageUdpComponent.cpp` into `Source/YourProject/`.
3. Attach **`LidarStageUdpComponent`** to a `PlayerController`, `GameMode`, or Stage Manager `Actor`.
4. Bind `OnTouchesUpdated`, `OnTouchDown`, and `OnTouchUp` in Blueprint or C++ to drive Niagara Fluids/Ribbons, UMG cursors, or world-space LED wall projections.
5. Set LidarStage UDP format to `BINARY (LSTP v1)` when running 120/240 Hz multi-person walls.

---

## 6. Any Standard Windows Application (Zero Code)

If you want to control a **web browser, PowerPoint, media player, kiosk app, or any Windows software** without writing code:
1. In LidarStage -> **Outputs**, enable **Windows Mouse / Pointer Control** (`mouse_enabled = true`).
2. Configure `mouse_screen_width` / `mouse_screen_height` (or Target Display routing) to match your target monitor.
3. Optionally enable `mouse_click_on_dwell` and adjust `mouse_dwell_duration_sec` (e.g., `1.0s`) so holding a hand/finger steady triggers a click.
4. For safety while testing, you can enable `mouse_dry_run` first to verify coordinates without moving the OS cursor.

---

## 7. Web Apps / Browsers / Node.js (WebSocket)

LidarStage hosts an RFC 6455 WebSocket server on **`ws://127.0.0.1:8080/ws`** (the same server used by the built-in web UI).
Any browser app, Three.js, PixiJS, p5.js, or Electron app can connect directly:

```javascript
const ws = new WebSocket("ws://127.0.0.1:8080/ws");
ws.onmessage = (event) => {
  const msg = JSON.parse(event.data);
  if (msg.touches) {
    for (const t of msg.touches) {
      // t.id, t.norm_x, t.norm_y, t.vx, t.vy, t.speed, t.state
      console.log(`Touch #${t.id}: (${t.norm_x.toFixed(3)}, ${t.norm_y.toFixed(3)})`);
    }
  }
};
```

---

## 8. Any Custom Application (UDP JSON or LSTP v1 Binary)

### Option A: UDP JSON (Simplest for any language)
Set LidarStage UDP Format to `JSON` and listen on UDP port `9000`. Each datagram is a UTF-8 JSON object:

```json
{
  "type": "touches",
  "seq": 42,
  "time": 1730000000.1234,
  "fps": 120.0,
  "sensor_hz": 10.0,
  "track_count": 1,
  "touches": [
    {
      "id": 7,
      "logical_id": 1,
      "norm_x": 0.52,
      "norm_y": 0.31,
      "canvas_norm_x": 0.52,
      "canvas_norm_y": 0.31,
      "mm_x": 998.4,
      "mm_y": 334.8,
      "screen_x": 998,
      "screen_y": 334,
      "canvas_x": 998,
      "canvas_y": 334,
      "stage_x": 0.12,
      "stage_y": -0.25,
      "vx": 0.04,
      "vy": -0.01,
      "speed": 0.041,
      "confidence": 0.95,
      "dwell_sec": 0.42,
      "radius_m": 0.06,
      "state": "ACTIVE",
      "event_type": "touch_move"
    }
  ],
  "events": []
}
```

Minimal Python receiver example:
```python
import json, socket

sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
sock.bind(("0.0.0.0", 9000))

while True:
    data, _ = sock.recvfrom(65535)
    frame = json.loads(data.decode("utf-8"))
    for t in frame.get("touches", []):
        print(f"ID={t['id']} norm=({t['norm_x']:.3f}, {t['norm_y']:.3f}) state={t['state']}")
```

### Option B: UDP LSTP v1 Binary (Zero-GC, 120/240 Hz)
Set LidarStage UDP Format to `BINARY`. Every packet starts with the 4-byte ASCII magic `"LSTP"` and uses little-endian (`<`) packing:

- **Header (`32 bytes`, struct `<4sBBHIQHHHHhh`)**:
  - `magic` (`4s`): `b"LSTP"`
  - `version` (`B`): `1`
  - `flags` (`B`)
  - `touch_count` (`H`): number of 80-byte touch records following the header
  - `seq` (`I`): monotonically increasing sequence number (drop packets with `seq <= last_seq`, allowing wrap/restart recovery)
  - `timestamp_us` (`Q`): microseconds
  - `output_fps_x10` (`H`): divide by `10.0` for Hz
  - `sensor_hz_x10` (`H`): divide by `10.0` for Hz
  - `canvas_w`, `canvas_h` (`H`, `H`), `offset_x`, `offset_y` (`h`, `h`)
- **Each Touch Record (`80 bytes`, struct `<IHBBffffffffffffffiiii`)**:
  - `id` (`I`), `logical_id` (`H`), `state_code` (`B`: `0=NEW, 1=CONFIRMING, 2=ACTIVE, 3=PREDICTED, 4=LOST, 5=ENDED`), `event_code` (`B`: `0="", 1=touch_down, 2=touch_move, 3=touch_up, 4=enter, 5=exit, 6=trigger`)
  - 14 floats (`f`): `norm_x`, `norm_y`, `canvas_norm_x`, `canvas_norm_y`, `stage_x`, `stage_y`, `mm_x`, `mm_y`, `vx`, `vy`, `speed`, `confidence`, `dwell_sec`, `radius_m`
  - 4 int32s (`i`): `screen_x`, `screen_y`, `canvas_x`, `canvas_y`

---

## 9. Quick Troubleshooting

- **No data arriving:** Confirm UDP Output is enabled in LidarStage, port `9000` matches, and Windows Firewall allows UDP `9000` if streaming across machines.
- **Flipped or rotated axes:** Enable `invertX`, `invertY`, or `swapXY` in your receiver (or adjust orientation in LidarStage calibration).
- **Jitter or GC spikes at 120/240 Hz:** Switch LidarStage UDP Format from `JSON` to `BINARY (LSTP v1)` and disable redundant client-side smoothing.
