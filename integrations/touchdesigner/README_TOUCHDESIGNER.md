# LidarStage TouchDesigner Integration (120/240 Hz UDP)

Zero OSC/WebSocket overhead. Single UDP port (`9000` default) supporting both **LSTP Binary v1** (recommended for 120–240 Hz instancing) and **Compact JSON**.

## Network Setup in TouchDesigner
1. Drop a **`UDP In DAT`** (`udpin1`):
   - **Row/Callback Format**: `Per Message` (or `One Per Byte Array` / active callbacks).
   - **Port**: `9000` (match LidarStage UI -> Outputs -> Port).
   - **Maximum Lines**: `10` (only latest state needed).
2. Drop a **`Table DAT`** named `lidar_touches` (and optional `lidar_meta`) next to it.
3. Paste the contents of [`LidarStageUDP.py`](./LidarStageUDP.py) into `udpin1`'s linked Callbacks DAT.
4. Connect `lidar_touches` -> **`DAT to CHOP`** (`First Row is Names`, `First Column is Values`, `Output: Channel per Column`) to drive instancing, SOPs, POPs, or TOP uniforms at full 120–240 Hz with sub-millisecond jitter.
5. In TouchDesigner LED wall shaders / TOPs:
   - `norm_x` is `0..1` Left → Right; `norm_y` is `0..1` Top → Bottom (flip Y as `1.0 - norm_y` for OpenGL/GLSL bottom-left UVs).
   - `vx`, `vy`, `speed` give physical meters/sec velocity ready for fluid solvers, particles, and trail ribbons.
