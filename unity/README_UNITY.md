# LidarStage Unity Integration (High-Speed UDP — 120/240 Hz)

`LidarStageController.cs` connects Unity directly to LidarStage's dedicated single-port UDP stream (default `127.0.0.1:9000`) with zero external packages.

## Quick Setup
1. Copy `LidarStageController.cs` into your Unity `Assets/Scripts/` folder.
2. Attach **Lidar Object Controller** to an empty GameObject (e.g., `LidarManager`).
3. Match `udpPort` (`9000` by default) to the Output panel in LidarStage.
4. For maximum throughput and **zero GC heap allocation** at 120–240 Hz, set **UDP Wire Format** in LidarStage to `BINARY (LSTP v1)`. `LidarStageController` auto-detects `LSTP` Binary vs `JSON` automatically without changing any Unity setting.

## Features
- **Auto-detects Binary (`LSTP` v1) and JSON (`touches[]`)** on the same UDP port.
- **Object Pooling (`Prewarm Pool Count`)**: reuses touch prefabs cleanly across multi-hand installations without `Instantiate/Destroy` GC hitches.
- **Unity Events**: bind `onTouchDown` and `onTouchUp` directly in the Inspector or read `controller.ActiveTouches`.
- **Sub-region / NovaStar Canvas Support**: switch `Coordinate Source` to `CanvasNormalized_0_To_1` to map directly into multi-screen wall layouts.
