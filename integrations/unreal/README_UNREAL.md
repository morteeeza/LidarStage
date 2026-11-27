# LidarStage Unreal Engine 5 Integration (High-Speed UDP)

Receives calibrated LidarStage multi-touch streams directly in UE5 over a single UDP port (`9000` default) with zero third-party plugins. Supports **LSTP Binary v1** (zero-allocation fixed 80B/touch structs) and **Compact JSON**.

## Setup
1. Ensure `"Sockets"`, `"Networking"`, `"Json"` are listed in your game module's `YourProject.Build.cs` `PublicDependencyModuleNames`.
2. Copy `LidarStageUdpComponent.h` and `LidarStageUdpComponent.cpp` into `Source/YourProject/`.
3. Attach **LidarStageUdpComponent** to a PlayerController, GameMode, or Stage Manager Actor.
4. Bind `OnTouchesUpdated`, `OnTouchDown`, and `OnTouchUp` in Blueprint or C++ to feed **Niagara Fluids / Ribbon Trails**, **UMG Interactive Cursors**, or **World-Space LED Wall Projections**.
5. Always set LidarStage Output Format to `BINARY` when pushing large multi-person walls at `120 Hz` or `240 Hz`.
