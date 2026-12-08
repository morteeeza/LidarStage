# LidarStage Unity Usage Guide (`LidarStageController.cs`)

This guide explains how to use `LidarStageController.cs` for **any** Unity project: interactive LED walls, interactive floors, 2D UI menus, physics-based games, 3D camera-space interactions, multi-touch particle/ripple systems, and custom C# scripts.

---

## 1. Quick Setup

1. Copy [`LidarStageController.cs`](LidarStageController.cs) into your Unity project's `Assets/Scripts/` folder (zero external packages required).
2. Create an empty `GameObject` in your scene (e.g., `LidarManager`).
3. Click **Add Component** -> **`LidarStage > Lidar Object Controller`**.
4. In **LidarStage** (Outputs panel):
   - Set **UDP Port** to `9000` (must match `udpPort` in Unity).
   - Set **UDP Wire Format** to **`BINARY (LSTP v1)`** (zero GC allocation; `LidarStageController` auto-detects both `LSTP` Binary and `JSON`).
   - Set **UDP Transmit Rate** to **`120`** or **`240 Hz`**.
5. In the Unity Inspector:
   - Set `Coordinate Source` to **`Normalized_0_To_1`** (or **`CanvasNormalized_0_To_1`** for sub-region / NovaStar LED walls). Avoid `StageMeters` unless you intentionally want uncalibrated raw meters.
   - Leave `Enable Smoothing` **unchecked** (LidarStage already runs NIS-Adaptive Kalman + 1-Euro smoothing in C++).

---

## 2. Inspector Reference

| Section | Field | Description |
|---|---|---|
| **Network Configuration** | `udpPort` | UDP port to listen on (default `9000`). |
| **Target & Mapping** | `singleTargetObject` | Transform to move in single-touch mode (defaults to this GameObject if left empty). |
| | `mappingMode` | `WallPlane_XY`, `FloorPlane_XZ`, `ViewportToWorld3D`, or `UICanvas2D`. |
| | `coordinateSource` | `Normalized_0_To_1` (calibrated), `CanvasNormalized_0_To_1` (sub-region canvas), or `StageMeters` (raw pre-homography). |
| **Axes & Calibration** | `invertX`, `invertY`, `swapXY` | Flip X/Y or swap X and Y axes if your scene orientation differs. |
| **3D World Space** | `targetCamera`, `cameraDistance` | Used by `ViewportToWorld3D` to project touches at a fixed depth in front of the camera. |
| | `worldScale` | Play-area size in Unity world units (`X, Y` for `WallPlane_XY`; `X, Z` for `FloorPlane_XZ`). |
| | `stageCenterOffset` | World-space center offset for the play area. |
| **UI Canvas Settings** | `uiCursor`, `uiCanvasRect` | Used by `UICanvas2D` to move a UI `RectTransform` cursor inside a target Canvas/panel `RectTransform`. |
| **Smoothing** | `enableSmoothing`, `smoothTime` | Optional extra `SmoothDamp` / `Lerp` damping (keep disabled unless needed). |
| **Physics Interaction** | `usePhysicsMove` | Applies positions inside `FixedUpdate()` via `Rigidbody.MovePosition` / `Rigidbody2D.MovePosition`. |
| **Idle & Visual** | `hideWhenNoTouch`, `lostTimeoutSec` | Hides `singleTargetObject`'s `Renderer` when idle; clears touches after `lostTimeoutSec` (default `0.35s`). |
| **Multi-Touch Pool** | `enableMultiTouchSpawner` | Spawns and recycles `touchPrefab` instances for every simultaneous touch ID. |
| | `touchPrefab`, `prewarmPoolCount` | Prefab to spawn and initial pooled count (e.g., `16`). |
| **Lifecycle Events** | `onTouchDown`, `onTouchUp` | `UnityEvent<LidarTouch>` invoked on the main thread when a touch starts or ends. |
| **Debug** | `showOnScreenDebug` | Shows live HUD overlay (format, packet count, OOO drops, Hz, active touches) and Scene Gizmos. |

---

## 3. Common Project Recipes

### A. Interactive Wall / LED Wall (`WallPlane_XY`)
1. Set `Mapping Mode` = **`WallPlane_XY`**.
2. Set `World Scale` X & Y to match your wall's aspect ratio (e.g., `(1.92, 1.08, 1)` or `(16, 9, 1)`).
3. Use the yellow wireframe Gizmo in the Scene view and `stageCenterOffset` to align the play area.

### B. Interactive Floor (`FloorPlane_XZ`)
1. Set `Mapping Mode` = **`FloorPlane_XZ`**.
2. Set `World Scale` X & Z to your floor dimensions in Unity units (e.g., `(6, 1, 4)`).
3. Use the cyan wireframe Gizmo in the Scene view to align the floor bounds.

### C. Unity UI Menus & Cursors (`UICanvas2D`)
1. Set `Mapping Mode` = **`UICanvas2D`**.
2. Assign your root Canvas or target panel `RectTransform` to `uiCanvasRect`.
3. Assign your cursor image `RectTransform` to `uiCursor`.
4. `norm_y = 0` (Top) to `1` (Bottom) is automatically mapped to Unity UI's `RectTransform` space regardless of `CanvasScaler` or anchors.

### D. Physics Games & Collisions (`usePhysicsMove`)
1. Attach a `Collider` and `Rigidbody` (recommended: `Is Kinematic = true`) or `Rigidbody2D` to your target object or `touchPrefab`.
2. Check **`Use Physics Move`** so movement is applied in `FixedUpdate()` without missing triggers or collisions.

### E. 3D Camera Viewport (`ViewportToWorld3D`)
1. Set `Mapping Mode` = **`ViewportToWorld3D`**.
2. Assign `targetCamera` (defaults to `Camera.main`) and set `cameraDistance` (e.g., `5.0`).

### F. Multi-Touch Effects / Multiple Players (`enableMultiTouchSpawner`)
1. Create a prefab (e.g., glowing orb, ripple emitter, trail, or physics collider).
2. Enable **`Enable Multi Touch Spawner`**, assign `touchPrefab`, and set `prewarmPoolCount` (e.g., `16`).
3. Each active `touch.id` gets its own pooled instance automatically with zero `Instantiate`/`Destroy` GC spikes.

---

## 4. Custom C# Scripting API

### Reading Active Touches in `Update()`
```csharp
using UnityEngine;
using LidarStage;

public class LidarCustomBehavior : MonoBehaviour
{
    public LidarStageController lidar;

    void Update()
    {
        if (lidar == null) return;

        foreach (LidarTouch t in lidar.ActiveTouches)
        {
            // Available fields:
            // t.id, t.logical_id, t.norm_x, t.norm_y, t.canvas_norm_x, t.canvas_norm_y
            // t.mm_x, t.mm_y, t.screen_x, t.screen_y, t.canvas_x, t.canvas_y
            // t.stage_x, t.stage_y, t.vx, t.vy, t.speed, t.dwell_sec, t.radius_m, t.confidence
            Debug.Log($"Touch #{t.id} norm=({t.norm_x:F2}, {t.norm_y:F2}) speed={t.speed:F2} m/s");
        }
    }
}
```

### Handling `onTouchDown` / `onTouchUp` + 3D Raycast
```csharp
using UnityEngine;
using LidarStage;

public class LidarRaycastClick : MonoBehaviour
{
    public LidarStageController lidar;
    public Camera targetCamera;

    void OnEnable()
    {
        if (lidar == null) return;
        lidar.onTouchDown.AddListener(HandleTouchDown);
        lidar.onTouchUp.AddListener(HandleTouchUp);
    }

    void OnDisable()
    {
        if (lidar == null) return;
        lidar.onTouchDown.RemoveListener(HandleTouchDown);
        lidar.onTouchUp.RemoveListener(HandleTouchUp);
    }

    private void HandleTouchDown(LidarTouch touch)
    {
        if (targetCamera == null) targetCamera = Camera.main;
        if (targetCamera == null) return;

        // Unity Viewport has Y=0 at bottom and Y=1 at top, so flip norm_y:
        Ray ray = targetCamera.ViewportPointToRay(new Vector3(touch.norm_x, 1f - touch.norm_y, 0f));
        if (Physics.Raycast(ray, out RaycastHit hit, 100f))
        {
            Debug.Log($"Clicked {hit.collider.name} with Touch #{touch.id}");
        }
    }

    private void HandleTouchUp(LidarTouch touch)
    {
        Debug.Log($"Touch #{touch.id} released after {touch.dwell_sec:F2}s");
    }
}
```

---

## 5. Troubleshooting

- **HUD shows `[WAITING]`**: Check that UDP Output is enabled in LidarStage, `udpPort` matches (`9000`), and Windows Firewall allows UDP `9000` if running across two PCs.
- **Flipped or rotated movement**: Toggle `invertX`, `invertY`, or `swapXY` in the Inspector.
- **Laggy or jittery motion**: Set LidarStage UDP Format to `BINARY (LSTP v1)` at `120` or `240 Hz` and keep `enableSmoothing` unchecked.
