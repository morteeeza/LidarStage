# LidarStage Unity Integration (High-Speed UDP — 120/240 Hz)

`LidarStageController.cs` connects Unity directly to LidarStage's dedicated single-port UDP stream (default `127.0.0.1:9000`) with zero external packages.

## Quick Setup
1. Copy `LidarStageController.cs` into your Unity `Assets/Scripts/` folder.
2. Attach **Lidar Object Controller** to an empty GameObject (e.g., `LidarManager`).
3. Match `udpPort` (`9000` by default) to the Output panel in LidarStage.
4. Set **UDP Wire Format** in LidarStage to `BINARY (LSTP v1)` and **UDP Transmit Rate** to `120` or `240 Hz` for zero GC allocation and lowest jitter (`LidarStageController` auto-detects `LSTP` Binary and `JSON` automatically).
5. Set **Coordinate Source** to `Normalized_0_To_1` (or `CanvasNormalized_0_To_1` if using sub-region LED walls). Avoid `StageMeters` unless you intentionally want uncalibrated pre-homography raw meters.
6. Leave **Enable Smoothing** unchecked unless you need extra visual damping—LidarStage already runs NIS-Adaptive Kalman + 1-Euro smoothing in C++.

## Coordinate Mapping Tips
- **WallPlane_XY / FloorPlane_XZ**: Set `worldScale` to match your Unity play area width/height (e.g., `1.92, 1.08, 1` or your real display aspect ratio).
- **ViewportToWorld3D**: Assign `targetCamera` and set `cameraDistance` to your desired depth plane in front of the camera.
- **UICanvas2D**: Assign `uiCanvasRect` (your root Canvas or target panel RectTransform) and `uiCursor` (the UI pointer RectTransform). Note `norm_y = 0` is the **top** edge and `norm_y = 1` is the **bottom** edge.
- **Physics (`usePhysicsMove`)**: Attach a `Rigidbody` (kinematic recommended) or `Rigidbody2D` and check `usePhysicsMove`; positions are applied cleanly in `FixedUpdate()`.

## Features
- **Thread-Safe Double Buffering & Sequence Guard**: Prevents torn reads and out-of-order jumps between the 120–240 Hz UDP receive thread and Unity's main thread.
- **Zero-GC Binary Protocol (`LSTP` v1)**: 32-byte header + 80 bytes per touch record.
- **Object Pooling (`Prewarm Pool Count`)**: Reuses touch prefabs cleanly across multi-hand installations without `Instantiate/Destroy` GC hitches.
- **Unity Events**: Bind `onTouchDown` and `onTouchUp` directly in the Inspector or read `controller.ActiveTouches`.
