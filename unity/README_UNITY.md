# Controlling Objects in Unity 3D 6 with LidarStage

This guide explains how to connect **Unity 3D 6 (Unity 6000.x / 2023+)** to **LidarStage** to control 3D objects, interactive walls, LED floors, physics bodies, or 2D UI elements using LiDAR data.

---

## Why Native UDP JSON?

LidarStage broadcasts high-rate, temporally smoothed tracking data at **60 FPS** over local **UDP (Port 9000)**. 
Using the provided `LidarStageController.cs`:
- **Zero Third-Party Plugins or Packages**: Uses Unity's built-in `UdpClient` and `JsonUtility`.
- **Works in Unity 6 Out of the Box**: 100% compatible with modern .NET / CoreCLR runtimes.
- **Thread-Safe**: UDP reception runs asynchronously in the background and safely updates Unity transforms on the main thread.
- **Physics Compatible**: Supports standard `Transform` moves as well as `Rigidbody.MovePosition()` for pushing objects.

---

## 1. Quick Setup in Unity 6

1. **Import the Script**:
   - Copy [`LidarStageController.cs`](file:///h:/lidar%20new/unity/LidarStageController.cs) into your Unity project's `Assets/Scripts/` directory.

2. **Create a Controllable Object**:
   - In Unity, go to **GameObject > 3D Object > Sphere** (or Cube).
   - Name it `LidarTarget` or `PlayerCursor`.

3. **Attach the Component**:
   - Select the object in the Hierarchy.
   - In the Inspector, click **Add Component** and choose **Lidar Object Controller** (`LidarStageController`).

4. **Press Play**:
   - Run LidarStage (`python desktop.py` or `run.bat`).
   - Press **Play** in Unity.
   - Move your hand/body in the LiDAR zone. The object in Unity will follow your touch in real time!

---

## 2. Choosing Your Interaction Mode

Configure the **Mapping Mode** in the Inspector to match your real-world setup:

| Mapping Mode | Best Used For | Coordinate Behavior |
| :--- | :--- | :--- |
| **`WallPlane_XY`** | Interactive Walls, LED displays, projection walls | Maps LiDAR to Unity's horizontal X and vertical Y plane. |
| **`FloorPlane_XZ`** | Interactive Floors, walking surfaces | Maps LiDAR to Unity's ground plane (X and Z axes). |
| **`ViewportToWorld3D`** | Camera-relative 3D interaction | Maps normalized (0..1) coords directly through `Camera.main.ViewportToWorldPoint()`. |
| **`UICanvas2D`** | Menus, touch buttons, UI cursors | Maps coordinates directly to an `anchoredPosition` on a UI Canvas `RectTransform`. |

---

## 3. Configuration & Inspector Settings

### Network & Coordinates
- **UDP Port**: `9000` (matches LidarStage default).
- **Coordinate Source**:
  - `Normalized_0_To_1`: Uses relative `[0.0, 1.0]` coordinates. Best for screens and viewport mapping.
  - `StageMeters`: Uses real-world physical metric coordinates (`stage_x`, `stage_y`). $1.0\text{ unit} = 1.0\text{ meter}$.

### Physical Orientation Alignment
- **Invert X / Invert Y**: Toggle if movement is mirrored relative to your display or projector.
- **Swap XY**: Toggle if your LiDAR sensor is mounted sideways ($90^\circ$ orientation).

### Smoothing & Physics
- **Enable Smoothing**: Eliminates sensor jitter with `Vector3.SmoothDamp`.
- **Smooth Time**: Recommended `0.03` to `0.08` seconds.
- **Use Physics Move**: Enable this if your object has a `Rigidbody` or `Rigidbody2D` and you want it to push dominoes, balls, or trigger physics triggers without glitching through colliders!

### Multi-Touch Spawner (Multiple Hands / People)
If multiple people interact simultaneously:
1. Check **Enable Multi Touch Spawner**.
2. Assign a prefab (e.g. a small sphere with a Trail Renderer or Particle System) to **Touch Prefab**.
3. Unity will spawn an instance for each active track ID and destroy it when the person leaves the interaction zone.

---

## 4. Verifying Communication

### Test 1: In-App UDP Ping
In LidarStage:
1. Open the **Outputs / Settings** tab.
2. Under **UDP Settings**, click **Send Test Packet**.
3. In Unity's top-left corner, the debug overlay will display:
   ```text
   LiDAR UDP Status: CONNECTED
   Listening Port: 9000 | Packets: 1
   ```

### Test 2: Hardware Replay
You can test Unity without physical LiDAR hardware:
1. Open LidarStage.
2. Go to the **Recording / Replay** tab.
3. Load any recorded `.ldf` session file and click **Play**.
4. LidarStage will broadcast the replayed touch frames to Unity in real time.

---

## 5. Alternative: OSC (Open Sound Control)

If you already use an OSC package in Unity (such as `extOSC` or `OscJack`):
- **OSC IP**: `127.0.0.1`
- **OSC Port**: `8000`
- **Address Structure**:
  - `/lidarstage/track/{id}/position` $\rightarrow$ `[norm_x, norm_y, stage_x, stage_y]`
  - `/lidarstage/track/{id}/velocity` $\rightarrow$ `[vx, vy, speed]`
  - `/lidarstage/touch/{id}/down` $\rightarrow$ `[id, norm_x, norm_y, mm_x, mm_y, confidence, timestamp]`
  - `/lidarstage/touch/{id}/move` $\rightarrow$ `[id, norm_x, norm_y, mm_x, mm_y, confidence, timestamp]`
  - `/lidarstage/touch/{id}/up` $\rightarrow$ `[id, norm_x, norm_y, mm_x, mm_y, 0.0, timestamp]`
