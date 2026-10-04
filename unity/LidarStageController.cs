using System;
using System.Collections.Generic;
using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Threading;
using UnityEngine;

namespace LidarStage
{
    #region Data Structures for JSON Parsing
    [System.Serializable]
    public class LidarTouch
    {
        public int id;
        public float norm_x;       // Normalized coordinate (0.0 to 1.0)
        public float norm_y;       // Normalized coordinate (0.0 to 1.0)
        public float mm_x;         // Millimeters on surface
        public float mm_y;         // Millimeters on surface
        public int screen_x;       // Screen pixels X
        public int screen_y;       // Screen pixels Y
        public float stage_x;      // Physical stage meters X (centered around 0)
        public float stage_y;      // Physical stage meters Y (centered around 0)
        public float x;
        public float y;
        public float vx;           // Velocity X (m/s)
        public float vy;           // Velocity Y (m/s)
        public float speed;        // Speed (m/s)
        public string state;       // "ACTIVE", "CONFIRMING", etc.
    }

    [System.Serializable]
    public class LidarFrame
    {
        public string type;
        public float time;
        public float fps;
        public int track_count;
        public LidarTouch[] touches;
        public LidarTouch[] tracks;
        public string source;
        public bool test;
    }
    #endregion

    public enum MappingMode
    {
        [Tooltip("Maps 0..1 normalized coordinates to 3D World space via Camera Viewport.")]
        ViewportToWorld3D,

        [Tooltip("Floor projection / LED floor: Maps stage meters or normalized coords onto the X/Z horizontal plane.")]
        FloorPlane_XZ,

        [Tooltip("Wall projection / LED wall: Maps stage meters or normalized coords onto the X/Y vertical plane.")]
        WallPlane_XY,

        [Tooltip("UI Canvas: Maps normalized coordinates directly to a UI RectTransform on a Canvas.")]
        UICanvas2D
    }

    public enum CoordinateSource
    {
        [Tooltip("Use norm_x and norm_y (0.0 to 1.0)")]
        Normalized_0_To_1,

        [Tooltip("Use physical stage meters stage_x and stage_y (e.g. -1.0m to +1.0m)")]
        StageMeters
    }

    /// <summary>
    /// LidarStageController for Unity 6 (Unity 2023+ / 6000.x).
    /// Receives real-time 60 FPS LiDAR tracking data over UDP from LidarStage
    /// and smoothly controls 3D GameObjects or UI elements.
    /// Works out-of-the-box with NO third-party packages or plugins needed!
    /// </summary>
    [AddComponentMenu("LidarStage/Lidar Object Controller")]
    public class LidarStageController : MonoBehaviour
    {
        [Header("Network Configuration")]
        [Tooltip("UDP Port configured in LidarStage (default is 9000).")]
        [SerializeField] private int udpPort = 9000;

        [Header("Target & Mapping")]
        [Tooltip("The GameObject to move. Defaults to this transform if not set.")]
        [SerializeField] private Transform singleTargetObject;

        [Tooltip("How LiDAR coordinates are mapped into Unity.")]
        [SerializeField] private MappingMode mappingMode = MappingMode.WallPlane_XY;

        [Tooltip("Source coordinates to read from the LiDAR packet.")]
        [SerializeField] private CoordinateSource coordinateSource = CoordinateSource.Normalized_0_To_1;

        [Header("Axes & Calibration Adjustments")]
        [Tooltip("Invert horizontal movement.")]
        [SerializeField] private bool invertX = false;

        [Tooltip("Invert vertical movement.")]
        [SerializeField] private bool invertY = false;

        [Tooltip("Swap X and Y axes (useful if sensor orientation is rotated 90 degrees).")]
        [SerializeField] private bool swapXY = false;

        [Header("3D World Space Settings")]
        [Tooltip("Reference camera used when mapping mode is ViewportToWorld3D.")]
        [SerializeField] private Camera targetCamera;

        [Tooltip("Distance from camera when using ViewportToWorld3D.")]
        [SerializeField] private float cameraDistance = 5.0f;

        [Tooltip("Scale multiplier for StageMeters or Plane mapping (Width, Height, Depth).")]
        [SerializeField] private Vector3 worldScale = new Vector3(5.0f, 3.0f, 5.0f);

        [Tooltip("Fixed position offset for the stage center.")]
        [SerializeField] private Vector3 stageCenterOffset = Vector3.zero;

        [Header("UI Canvas Settings (When UICanvas2D selected)")]
        [SerializeField] private RectTransform uiCursor;
        [SerializeField] private RectTransform uiCanvasRect;

        [Header("Smoothing & Responsiveness")]
        [Tooltip("Enable smooth dampening to eliminate sensor micro-jitter.")]
        [SerializeField] private bool enableSmoothing = true;

        [Tooltip("Smooth time in seconds (lower = more responsive, higher = smoother).")]
        [Range(0.01f, 0.5f)]
        [SerializeField] private float smoothTime = 0.05f;

        [Header("Physics Interaction")]
        [Tooltip("If true and a Rigidbody/Rigidbody2D is attached, moves using MovePosition() for realistic physical collisions and pushing.")]
        [SerializeField] private bool usePhysicsMove = false;

        [Header("Idle & Visual Behavior")]
        [Tooltip("Hide/disable target renderer when no active touch is detected.")]
        [SerializeField] private bool hideWhenNoTouch = false;

        [Tooltip("Time in seconds before considering LiDAR touch lost.")]
        [SerializeField] private float lostTimeoutSec = 0.35f;

        [Header("Multi-Touch Spawner (Optional)")]
        [Tooltip("If true, spawns a prefab for EACH detected touch (hands, feet, people).")]
        [SerializeField] private bool enableMultiTouchSpawner = false;

        [Tooltip("Prefab to instantiate for each detected touch point.")]
        [SerializeField] private GameObject touchPrefab;

        [Header("Debug")]
        [SerializeField] private bool showOnScreenDebug = true;

        // Internal State
        private UdpClient _udpClient;
        private Thread _receiveThread;
        private volatile bool _isRunning = false;
        private readonly object _lock = new object();

        private LidarFrame _latestFrame;
        private float _lastPacketTime = -100f;
        private int _totalPacketsReceived = 0;
        private Vector3 _currentVelocity;
        private Vector3 _smoothedTargetPosition;
        private Renderer _targetRenderer;
        private Rigidbody _rigidbody;
        private Rigidbody2D _rigidbody2D;

        // Multi-touch tracking
        private readonly Dictionary<int, MultiTouchEntity> _activeEntities = new Dictionary<int, MultiTouchEntity>();

        private class MultiTouchEntity
        {
            public GameObject instance;
            public Rigidbody rb;
            public Rigidbody2D rb2d;
            public Vector3 currentVelocity;
            public float lastSeenTime;
        }

        private void Awake()
        {
            if (singleTargetObject == null)
            {
                singleTargetObject = transform;
            }

            _targetRenderer = singleTargetObject.GetComponent<Renderer>();
            _rigidbody = singleTargetObject.GetComponent<Rigidbody>();
            _rigidbody2D = singleTargetObject.GetComponent<Rigidbody2D>();

            if (targetCamera == null)
            {
                targetCamera = Camera.main;
            }

            _smoothedTargetPosition = singleTargetObject.position;
        }

        private void OnEnable()
        {
            StartUdpListener();
        }

        private void OnDisable()
        {
            StopUdpListener();
        }

        private void OnApplicationQuit()
        {
            StopUdpListener();
        }

        #region UDP Background Receiver
        private void StartUdpListener()
        {
            if (_isRunning) return;

            try
            {
                _udpClient = new UdpClient();
                _udpClient.Client.SetSocketOption(SocketOptionLevel.Socket, SocketOptionName.ReuseAddress, true);
                _udpClient.Client.Bind(new IPEndPoint(IPAddress.Any, udpPort));

                _isRunning = true;
                _receiveThread = new Thread(ReceiveLoop)
                {
                    IsBackground = true,
                    Name = "LidarStage_UdpReceiver"
                };
                _receiveThread.Start();
                Debug.Log($"[LidarStage] Listening for LiDAR data on UDP port {udpPort}...");
            }
            catch (Exception ex)
            {
                Debug.LogError($"[LidarStage] Failed to bind UDP port {udpPort}: {ex.Message}");
            }
        }

        private void StopUdpListener()
        {
            _isRunning = false;

            if (_udpClient != null)
            {
                try
                {
                    _udpClient.Close();
                    _udpClient.Dispose();
                }
                catch { }
                _udpClient = null;
            }

            if (_receiveThread != null && _receiveThread.IsAlive)
            {
                try
                {
                    _receiveThread.Join(200);
                }
                catch { }
                _receiveThread = null;
            }
        }

        private void ReceiveLoop()
        {
            IPEndPoint remoteEndPoint = new IPEndPoint(IPAddress.Any, 0);

            while (_isRunning && _udpClient != null)
            {
                try
                {
                    byte[] data = _udpClient.Receive(ref remoteEndPoint);
                    if (data == null || data.Length == 0) continue;

                    string json = Encoding.UTF8.GetString(data);
                    LidarFrame frame = JsonUtility.FromJson<LidarFrame>(json);

                    if (frame != null)
                    {
                        lock (_lock)
                        {
                            _latestFrame = frame;
                            _totalPacketsReceived++;
                        }
                    }
                }
                catch (SocketException)
                {
                    // Socket closed on shutdown - exit cleanly
                    break;
                }
                catch (ObjectDisposedException)
                {
                    break;
                }
                catch (Exception ex)
                {
                    if (_isRunning)
                    {
                        // JSON parsing or unexpected transient error
                        Debug.LogWarning($"[LidarStage] Error parsing packet: {ex.Message}");
                    }
                }
            }
        }
        #endregion

        #region Unity Main Thread Update
        private void Update()
        {
            LidarFrame frame = null;
            lock (_lock)
            {
                if (_latestFrame != null)
                {
                    frame = _latestFrame;
                    _lastPacketTime = Time.time;
                }
            }

            bool isConnected = (Time.time - _lastPacketTime) < lostTimeoutSec;
            LidarTouch[] activeTouches = GetActiveTouches(frame);
            bool hasTouches = isConnected && activeTouches != null && activeTouches.Length > 0;

            // 1. Single Object Control Mode
            if (!enableMultiTouchSpawner)
            {
                UpdateSingleObject(hasTouches, activeTouches);
            }
            // 2. Multi-Touch Spawner Mode
            else
            {
                UpdateMultiTouchSpawner(isConnected, activeTouches);
            }
        }

        private LidarTouch[] GetActiveTouches(LidarFrame frame)
        {
            if (frame == null) return null;
            if (frame.touches != null && frame.touches.Length > 0) return frame.touches;
            if (frame.tracks != null && frame.tracks.Length > 0) return frame.tracks;
            return null;
        }

        private void UpdateSingleObject(bool hasTouches, LidarTouch[] activeTouches)
        {
            if (singleTargetObject == null) return;

            if (hideWhenNoTouch && _targetRenderer != null)
            {
                _targetRenderer.enabled = hasTouches;
            }

            if (!hasTouches) return;

            // Follow primary touch (index 0)
            LidarTouch primary = activeTouches[0];
            Vector3 worldPos = CalculateTargetPosition(primary);

            if (mappingMode == MappingMode.UICanvas2D)
            {
                ApplyUITarget(primary);
            }
            else
            {
                if (enableSmoothing)
                {
                    _smoothedTargetPosition = Vector3.SmoothDamp(
                        singleTargetObject.position,
                        worldPos,
                        ref _currentVelocity,
                        smoothTime
                    );
                }
                else
                {
                    _smoothedTargetPosition = worldPos;
                }

                ApplyPosition(singleTargetObject, _rigidbody, _rigidbody2D, _smoothedTargetPosition);
            }
        }

        private void ApplyPosition(Transform tr, Rigidbody rb, Rigidbody2D rb2d, Vector3 pos)
        {
            if (usePhysicsMove)
            {
                if (rb != null)
                {
                    rb.MovePosition(pos);
                    return;
                }
                if (rb2d != null)
                {
                    rb2d.MovePosition(new Vector2(pos.x, pos.y));
                    return;
                }
            }
            tr.position = pos;
        }

        private void UpdateMultiTouchSpawner(bool isConnected, LidarTouch[] activeTouches)
        {
            if (touchPrefab == null) return;

            HashSet<int> seenIds = new HashSet<int>();

            if (isConnected && activeTouches != null)
            {
                foreach (var touch in activeTouches)
                {
                    seenIds.Add(touch.id);
                    Vector3 targetPos = CalculateTargetPosition(touch);

                    if (!_activeEntities.TryGetValue(touch.id, out MultiTouchEntity entity))
                    {
                        // Spawn new touch object
                        GameObject inst = Instantiate(touchPrefab, targetPos, Quaternion.identity);
                        inst.name = $"Touch_Track_{touch.id}";
                        entity = new MultiTouchEntity
                        {
                            instance = inst,
                            rb = inst.GetComponent<Rigidbody>(),
                            rb2d = inst.GetComponent<Rigidbody2D>(),
                            lastSeenTime = Time.time
                        };
                        _activeEntities[touch.id] = entity;
                    }

                    entity.lastSeenTime = Time.time;
                    if (entity.instance != null)
                    {
                        Vector3 destPos = targetPos;
                        if (enableSmoothing)
                        {
                            destPos = Vector3.SmoothDamp(
                                entity.instance.transform.position,
                                targetPos,
                                ref entity.currentVelocity,
                                smoothTime
                            );
                        }
                        ApplyPosition(entity.instance.transform, entity.rb, entity.rb2d, destPos);
                    }
                }
            }

            // Remove expired entities
            List<int> toRemove = new List<int>();
            foreach (var kvp in _activeEntities)
            {
                if (!seenIds.Contains(kvp.Key) || (Time.time - kvp.Value.lastSeenTime) > lostTimeoutSec)
                {
                    if (kvp.Value.instance != null)
                    {
                        Destroy(kvp.Value.instance);
                    }
                    toRemove.Add(kvp.Key);
                }
            }

            foreach (int id in toRemove)
            {
                _activeEntities.Remove(id);
            }
        }

        private void ApplyUITarget(LidarTouch touch)
        {
            if (uiCursor == null || uiCanvasRect == null) return;

            float x = invertX ? (1.0f - touch.norm_x) : touch.norm_x;
            float y = invertY ? (1.0f - touch.norm_y) : touch.norm_y;
            if (swapXY) { float tmp = x; x = y; y = tmp; }

            Vector2 canvasSize = uiCanvasRect.sizeDelta;
            Vector2 targetAnchored = new Vector2(
                (x - 0.5f) * canvasSize.x,
                (y - 0.5f) * canvasSize.y
            );

            if (enableSmoothing)
            {
                uiCursor.anchoredPosition = Vector2.Lerp(
                    uiCursor.anchoredPosition,
                    targetAnchored,
                    Time.deltaTime * (1.0f / Mathf.Max(0.001f, smoothTime))
                );
            }
            else
            {
                uiCursor.anchoredPosition = targetAnchored;
            }
        }

        private Vector3 CalculateTargetPosition(LidarTouch touch)
        {
            float normX = invertX ? (1.0f - touch.norm_x) : touch.norm_x;
            float normY = invertY ? (1.0f - touch.norm_y) : touch.norm_y;
            if (swapXY) { float tmp = normX; normX = normY; normY = tmp; }

            float stageX = invertX ? -touch.stage_x : touch.stage_x;
            float stageY = invertY ? -touch.stage_y : touch.stage_y;
            if (swapXY) { float tmp = stageX; stageX = stageY; stageY = tmp; }

            switch (mappingMode)
            {
                case MappingMode.ViewportToWorld3D:
                    if (targetCamera == null) targetCamera = Camera.main;
                    if (targetCamera != null)
                    {
                        Vector3 viewportPoint = new Vector3(normX, normY, cameraDistance);
                        return targetCamera.ViewportToWorldPoint(viewportPoint);
                    }
                    return Vector3.zero;

                case MappingMode.FloorPlane_XZ:
                    // Horizontal interactive floor (X = Stage X, Z = Stage Y)
                    if (coordinateSource == CoordinateSource.StageMeters)
                    {
                        return stageCenterOffset + new Vector3(stageX * worldScale.x, 0.0f, stageY * worldScale.z);
                    }
                    else
                    {
                        return stageCenterOffset + new Vector3((normX - 0.5f) * worldScale.x, 0.0f, (normY - 0.5f) * worldScale.z);
                    }

                case MappingMode.WallPlane_XY:
                default:
                    // Vertical interactive wall/screen (X = Stage X, Y = Stage Y)
                    if (coordinateSource == CoordinateSource.StageMeters)
                    {
                        return stageCenterOffset + new Vector3(stageX * worldScale.x, stageY * worldScale.y, 0.0f);
                    }
                    else
                    {
                        return stageCenterOffset + new Vector3((normX - 0.5f) * worldScale.x, (normY - 0.5f) * worldScale.y, 0.0f);
                    }
            }
        }
        #endregion

        #region Debug UI & Gizmos
        private void OnGUI()
        {
            if (!showOnScreenDebug) return;

            bool isConnected = (Time.time - _lastPacketTime) < lostTimeoutSec;
            int count = 0;
            float sensorFps = 0f;

            lock (_lock)
            {
                if (_latestFrame != null)
                {
                    count = _latestFrame.track_count;
                    sensorFps = _latestFrame.fps;
                }
            }

            GUI.color = Color.black;
            GUI.Box(new Rect(10, 10, 260, 95), "");
            GUI.color = isConnected ? Color.green : Color.red;

            GUI.Label(new Rect(20, 15, 240, 20), $"LiDAR UDP Status: {(isConnected ? "CONNECTED" : "WAITING...")}");
            GUI.color = Color.white;
            GUI.Label(new Rect(20, 35, 240, 20), $"Listening Port: {udpPort} | Packets: {_totalPacketsReceived}");
            GUI.Label(new Rect(20, 55, 240, 20), $"Active Touches: {count} | Sensor FPS: {sensorFps:F1}");
            GUI.Label(new Rect(20, 75, 240, 20), $"Mode: {mappingMode} ({coordinateSource})");
        }

        private void OnDrawGizmos()
        {
            if (mappingMode == MappingMode.FloorPlane_XZ)
            {
                Gizmos.color = Color.cyan;
                Gizmos.DrawWireCube(stageCenterOffset, new Vector3(worldScale.x, 0.05f, worldScale.z));
            }
            else if (mappingMode == MappingMode.WallPlane_XY)
            {
                Gizmos.color = Color.yellow;
                Gizmos.DrawWireCube(stageCenterOffset, new Vector3(worldScale.x, worldScale.y, 0.05f));
            }

            if (Application.isPlaying && singleTargetObject != null)
            {
                Gizmos.color = Color.green;
                Gizmos.DrawWireSphere(singleTargetObject.position, 0.2f);
            }
        }
        #endregion
    }
}
