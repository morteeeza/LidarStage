using System;
using System.Collections.Generic;
using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Threading;
using UnityEngine;
using UnityEngine.Events;

namespace LidarStage
{
    #region Data Structures (JSON & LSTP Binary v1 Compatible)
    [System.Serializable]
    public class LidarTouch
    {
        public int id;
        public int logical_id;
        public float norm_x;          // Normalized X [0..1] on active surface
        public float norm_y;          // Normalized Y [0..1] on active surface
        public float canvas_norm_x;   // Normalized X [0..1] on full canvas (NovaStar sub-region aware)
        public float canvas_norm_y;   // Normalized Y [0..1] on full canvas
        public float mm_x;            // Surface millimeters X
        public float mm_y;            // Surface millimeters Y
        public int screen_x;          // Touch surface pixel X
        public int screen_y;          // Touch surface pixel Y
        public int canvas_x;          // Canvas pixel X
        public int canvas_y;          // Canvas pixel Y
        public float stage_x;         // Physical stage meters X
        public float stage_y;         // Physical stage meters Y
        public float x;
        public float y;
        public float vx;              // Stage velocity X (m/s)
        public float vy;              // Stage velocity Y (m/s)
        public float speed;           // Stage speed (m/s)
        public float confidence;
        public float dwell_sec;
        public float radius_m;
        public string state;          // NEW, CONFIRMING, ACTIVE, PREDICTED, LOST, ENDED
        public string event_type;     // touch_down, touch_move, touch_up
    }

    [System.Serializable]
    public class LidarEvent
    {
        public string type;
        public int track_id;
        public int logical_id;
        public float norm_x;
        public float norm_y;
        public float mm_x;
        public float mm_y;
        public float x;
        public float y;
        public float confidence;
    }

    [System.Serializable]
    public class LidarFrame
    {
        public string type;
        public uint seq;
        public float time;
        public float fps;
        public float sensor_hz;
        public float latency_ms;
        public int track_count;
        public LidarTouch[] touches;
        public LidarEvent[] events;
        public string source;
        public bool test;
    }

    [System.Serializable]
    public class LidarTouchUnityEvent : UnityEvent<LidarTouch> { }
    #endregion

    public enum MappingMode
    {
        [Tooltip("Maps 0..1 normalized coordinates to 3D World space via Camera Viewport.")]
        ViewportToWorld3D,
        [Tooltip("Floor projection / LED floor: Maps stage meters or normalized coords onto X/Z plane.")]
        FloorPlane_XZ,
        [Tooltip("Wall projection / LED wall: Maps stage meters or normalized coords onto X/Y plane.")]
        WallPlane_XY,
        [Tooltip("UI Canvas: Maps normalized coordinates directly to a UI RectTransform.")]
        UICanvas2D
    }

    public enum CoordinateSource
    {
        [Tooltip("Use norm_x and norm_y (0.0 to 1.0)")]
        Normalized_0_To_1,
        [Tooltip("Use canvas_norm_x and canvas_norm_y for sub-region / multi-wall canvases")]
        CanvasNormalized_0_To_1,
        [Tooltip("Use physical stage meters stage_x and stage_y")]
        StageMeters
    }

    /// <summary>
    /// High-Speed LidarStage UDP Receiver for Unity (120-240 Hz Ready).
    /// Auto-detects packed LSTP v1 Binary datagrams (zero-GC, 32B header + 80B/touch)
    /// and compact JSON ("touches[]") seamlessly on a single UDP port.
    /// </summary>
    [AddComponentMenu("LidarStage/Lidar Object Controller")]
    public class LidarStageController : MonoBehaviour
    {
        [Header("Network Configuration")]
        [Tooltip("Single UDP port configured in LidarStage (default: 9000).")]
        [SerializeField] private int udpPort = 9000;

        [Header("Target & Mapping")]
        [SerializeField] private Transform singleTargetObject;
        [SerializeField] private MappingMode mappingMode = MappingMode.WallPlane_XY;
        [SerializeField] private CoordinateSource coordinateSource = CoordinateSource.Normalized_0_To_1;

        [Header("Axes & Calibration Adjustments")]
        [SerializeField] private bool invertX = false;
        [SerializeField] private bool invertY = false;
        [SerializeField] private bool swapXY = false;

        [Header("3D World Space Settings")]
        [SerializeField] private Camera targetCamera;
        [SerializeField] private float cameraDistance = 5.0f;
        [SerializeField] private Vector3 worldScale = new Vector3(5.0f, 3.0f, 5.0f);
        [SerializeField] private Vector3 stageCenterOffset = Vector3.zero;

        [Header("UI Canvas Settings (When UICanvas2D selected)")]
        [SerializeField] private RectTransform uiCursor;
        [SerializeField] private RectTransform uiCanvasRect;

        [Header("Smoothing (Optional - Backend already runs Kalman + 1-Euro)")]
        [SerializeField] private bool enableSmoothing = false;
        [Range(0.005f, 0.25f)]
        [SerializeField] private float smoothTime = 0.015f;

        [Header("Physics Interaction")]
        [SerializeField] private bool usePhysicsMove = false;

        [Header("Idle & Visual Behavior")]
        [SerializeField] private bool hideWhenNoTouch = false;
        [SerializeField] private float lostTimeoutSec = 0.35f;

        [Header("Multi-Touch Object Pool")]
        [SerializeField] private bool enableMultiTouchSpawner = false;
        [SerializeField] private GameObject touchPrefab;
        [SerializeField] private int prewarmPoolCount = 16;

        [Header("Touch Lifecycle Events")]
        public LidarTouchUnityEvent onTouchDown = new LidarTouchUnityEvent();
        public LidarTouchUnityEvent onTouchUp = new LidarTouchUnityEvent();

        [Header("Debug")]
        [SerializeField] private bool showOnScreenDebug = true;

        // Exposed read-only state
        public IReadOnlyList<LidarTouch> ActiveTouches => _activeTouchesReadonly;
        public float OutputFps { get; private set; }
        public float SensorHz { get; private set; }
        public int TotalPacketsReceived => _totalPacketsReceived;

        private const int LstpHeaderSize = 32;
        private const int LstpTouchSize = 80;
        private static readonly string[] StateNames = { "NEW", "CONFIRMING", "ACTIVE", "PREDICTED", "LOST", "ENDED" };
        private static readonly string[] EventNames = { "", "touch_down", "touch_move", "touch_up" };

        private UdpClient _udpClient;
        private Thread _receiveThread;
        private volatile bool _isRunning = false;
        private readonly object _lock = new object();

        // Reusable lock-swapped state to avoid GC spikes during 120/240 Hz Binary RX
        private LidarTouch[] _poolTouches = new LidarTouch[64];
        private int _latestCount = 0;
        private int _latestActiveCount = 0;
        private uint _latestSeq = 0;
        private float _latestFps = 0f;
        private float _latestSensorHz = 0f;
        private bool _hasNewPacket = false;
        private bool _lastWasBinary = false;

        private float _lastPacketTime = -100f;
        private int _totalPacketsReceived = 0;
        private Vector3 _currentVelocity;
        private Vector3 _smoothedTargetPosition;
        private Renderer _targetRenderer;
        private Rigidbody _rigidbody;
        private Rigidbody2D _rigidbody2D;

        private readonly List<LidarTouch> _activeTouchesReadonly = new List<LidarTouch>(32);
        private readonly Dictionary<int, MultiTouchEntity> _activeEntities = new Dictionary<int, MultiTouchEntity>(32);
        private readonly Stack<GameObject> _inactivePool = new Stack<GameObject>(32);
        private readonly HashSet<int> _prevActiveIds = new HashSet<int>();
        private readonly HashSet<int> _currActiveIds = new HashSet<int>();
        private readonly Dictionary<int, LidarTouch> _lastKnownTouchById = new Dictionary<int, LidarTouch>(32);
        private readonly List<int> _removeList = new List<int>(32);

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
            if (singleTargetObject == null) singleTargetObject = transform;
            _targetRenderer = singleTargetObject.GetComponent<Renderer>();
            _rigidbody = singleTargetObject.GetComponent<Rigidbody>();
            _rigidbody2D = singleTargetObject.GetComponent<Rigidbody2D>();
            if (targetCamera == null) targetCamera = Camera.main;
            _smoothedTargetPosition = singleTargetObject.position;

            for (int i = 0; i < _poolTouches.Length; i++)
            {
                _poolTouches[i] = new LidarTouch();
            }

            if (enableMultiTouchSpawner && touchPrefab != null)
            {
                for (int i = 0; i < prewarmPoolCount; i++)
                {
                    GameObject inst = Instantiate(touchPrefab);
                    inst.SetActive(false);
                    _inactivePool.Push(inst);
                }
            }
        }

        private void OnEnable() => StartUdpListener();
        private void OnDisable() => StopUdpListener();
        private void OnApplicationQuit() => StopUdpListener();

        #region UDP Receiver (Auto-Detect JSON & LSTP v1 Binary)
        private void StartUdpListener()
        {
            if (_isRunning) return;
            try
            {
                _udpClient = new UdpClient();
                _udpClient.Client.SetSocketOption(SocketOptionLevel.Socket, SocketOptionName.ReuseAddress, true);
                _udpClient.Client.ReceiveBufferSize = 262144;
                _udpClient.Client.Bind(new IPEndPoint(IPAddress.Any, udpPort));

                _isRunning = true;
                _receiveThread = new Thread(ReceiveLoop)
                {
                    IsBackground = true,
                    Priority = System.Threading.ThreadPriority.AboveNormal,
                    Name = "LidarStage_UdpReceiver"
                };
                _receiveThread.Start();
                Debug.Log($"[LidarStage] Listening on UDP :{udpPort} (JSON + LSTP Binary auto-detect)");
            }
            catch (Exception ex)
            {
                Debug.LogError($"[LidarStage] Failed to bind UDP :{udpPort}: {ex.Message}");
            }
        }

        private void StopUdpListener()
        {
            _isRunning = false;
            if (_udpClient != null)
            {
                try { _udpClient.Close(); _udpClient.Dispose(); } catch { }
                _udpClient = null;
            }
            if (_receiveThread != null && _receiveThread.IsAlive)
            {
                try { _receiveThread.Join(200); } catch { }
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

                    // Binary "LSTP" magic check
                    if (data.Length >= LstpHeaderSize &&
                        data[0] == (byte)'L' && data[1] == (byte)'S' &&
                        data[2] == (byte)'T' && data[3] == (byte)'P')
                    {
                        ParseLstpBinary(data);
                    }
                    else
                    {
                        string json = Encoding.UTF8.GetString(data);
                        LidarFrame frame = JsonUtility.FromJson<LidarFrame>(json);
                        if (frame != null)
                        {
                            lock (_lock)
                            {
                                _lastWasBinary = false;
                                _latestFps = frame.fps;
                                _latestSensorHz = frame.sensor_hz;
                                _latestSeq = frame.seq;
                                int cnt = frame.touches != null ? Math.Min(frame.touches.Length, _poolTouches.Length) : 0;
                                _latestCount = cnt;
                                _latestActiveCount = cnt;
                                for (int i = 0; i < cnt; i++)
                                {
                                    CopyTouch(frame.touches[i], _poolTouches[i]);
                                }
                                _hasNewPacket = true;
                                _totalPacketsReceived++;
                            }
                        }
                    }
                }
                catch (SocketException) { break; }
                catch (ObjectDisposedException) { break; }
                catch (Exception ex)
                {
                    if (_isRunning) Debug.LogWarning($"[LidarStage] UDP parse warning: {ex.Message}");
                }
            }
        }

        private void ParseLstpBinary(byte[] buf)
        {
            ushort count = BitConverter.ToUInt16(buf, 6);
            uint seq = BitConverter.ToUInt32(buf, 8);
            float outFps = BitConverter.ToUInt16(buf, 20) * 0.1f;
            float sensHz = BitConverter.ToUInt16(buf, 22) * 0.1f;

            int maxPossible = Math.Min((int)count, (buf.Length - LstpHeaderSize) / LstpTouchSize);
            int clamped = Math.Min(maxPossible, _poolTouches.Length);

            lock (_lock)
            {
                _lastWasBinary = true;
                _latestSeq = seq;
                _latestFps = outFps;
                _latestSensorHz = sensHz;
                int activeCnt = 0;

                for (int i = 0; i < clamped; i++)
                {
                    int o = LstpHeaderSize + i * LstpTouchSize;
                    LidarTouch t = _poolTouches[i];
                    t.id = (int)BitConverter.ToUInt32(buf, o);
                    t.logical_id = BitConverter.ToUInt16(buf, o + 4);
                    byte stCode = buf[o + 6];
                    byte evCode = buf[o + 7];
                    t.state = stCode < StateNames.Length ? StateNames[stCode] : "ENDED";
                    t.event_type = evCode < EventNames.Length ? EventNames[evCode] : "touch_move";

                    t.norm_x = BitConverter.ToSingle(buf, o + 8);
                    t.norm_y = BitConverter.ToSingle(buf, o + 12);
                    t.canvas_norm_x = BitConverter.ToSingle(buf, o + 16);
                    t.canvas_norm_y = BitConverter.ToSingle(buf, o + 20);
                    t.stage_x = BitConverter.ToSingle(buf, o + 24);
                    t.stage_y = BitConverter.ToSingle(buf, o + 28);
                    t.x = t.stage_x;
                    t.y = t.stage_y;
                    t.mm_x = BitConverter.ToSingle(buf, o + 32);
                    t.mm_y = BitConverter.ToSingle(buf, o + 36);
                    t.vx = BitConverter.ToSingle(buf, o + 40);
                    t.vy = BitConverter.ToSingle(buf, o + 44);
                    t.speed = BitConverter.ToSingle(buf, o + 48);
                    t.confidence = BitConverter.ToSingle(buf, o + 52);
                    t.dwell_sec = BitConverter.ToSingle(buf, o + 56);
                    t.radius_m = BitConverter.ToSingle(buf, o + 60);
                    t.screen_x = BitConverter.ToInt32(buf, o + 64);
                    t.screen_y = BitConverter.ToInt32(buf, o + 68);
                    t.canvas_x = BitConverter.ToInt32(buf, o + 72);
                    t.canvas_y = BitConverter.ToInt32(buf, o + 76);

                    if (stCode != 5 && evCode != 3) activeCnt++;
                }
                _latestCount = clamped;
                _latestActiveCount = activeCnt;
                _hasNewPacket = true;
                _totalPacketsReceived++;
            }
        }

        private static void CopyTouch(LidarTouch src, LidarTouch dst)
        {
            dst.id = src.id;
            dst.logical_id = src.logical_id;
            dst.norm_x = src.norm_x;
            dst.norm_y = src.norm_y;
            dst.canvas_norm_x = src.canvas_norm_x;
            dst.canvas_norm_y = src.canvas_norm_y;
            dst.mm_x = src.mm_x;
            dst.mm_y = src.mm_y;
            dst.screen_x = src.screen_x;
            dst.screen_y = src.screen_y;
            dst.canvas_x = src.canvas_x;
            dst.canvas_y = src.canvas_y;
            dst.stage_x = src.stage_x;
            dst.stage_y = src.stage_y;
            dst.x = src.x != 0f ? src.x : src.stage_x;
            dst.y = src.y != 0f ? src.y : src.stage_y;
            dst.vx = src.vx;
            dst.vy = src.vy;
            dst.speed = src.speed;
            dst.confidence = src.confidence;
            dst.dwell_sec = src.dwell_sec;
            dst.radius_m = src.radius_m;
            dst.state = src.state;
            dst.event_type = src.event_type;
        }
        #endregion

        #region Unity Main Thread Update
        private void Update()
        {
            _activeTouchesReadonly.Clear();
            lock (_lock)
            {
                if (_hasNewPacket)
                {
                    _hasNewPacket = false;
                    _lastPacketTime = Time.time;
                    OutputFps = _latestFps;
                    SensorHz = _latestSensorHz;
                }
                if ((Time.time - _lastPacketTime) < lostTimeoutSec)
                {
                    for (int i = 0; i < _latestCount; i++)
                    {
                        var t = _poolTouches[i];
                        if (t.state != "ENDED" && t.event_type != "touch_up")
                        {
                            _activeTouchesReadonly.Add(t);
                        }
                    }
                }
            }

            bool isConnected = (Time.time - _lastPacketTime) < lostTimeoutSec;
            bool hasTouches = isConnected && _activeTouchesReadonly.Count > 0;

            EmitLifecycleEvents();

            if (!enableMultiTouchSpawner)
            {
                UpdateSingleObject(hasTouches);
            }
            else
            {
                UpdateMultiTouchSpawner(isConnected);
            }
        }

        private void EmitLifecycleEvents()
        {
            _currActiveIds.Clear();
            for (int i = 0; i < _activeTouchesReadonly.Count; i++)
            {
                var t = _activeTouchesReadonly[i];
                _currActiveIds.Add(t.id);
                _lastKnownTouchById[t.id] = t;
                if (!_prevActiveIds.Contains(t.id))
                {
                    onTouchDown?.Invoke(t);
                }
            }
            foreach (int prevId in _prevActiveIds)
            {
                if (!_currActiveIds.Contains(prevId) && _lastKnownTouchById.TryGetValue(prevId, out var oldTouch))
                {
                    onTouchUp?.Invoke(oldTouch);
                    _lastKnownTouchById.Remove(prevId);
                }
            }
            _prevActiveIds.Clear();
            foreach (int id in _currActiveIds) _prevActiveIds.Add(id);
        }

        private void UpdateSingleObject(bool hasTouches)
        {
            if (singleTargetObject == null) return;
            if (hideWhenNoTouch && _targetRenderer != null) _targetRenderer.enabled = hasTouches;
            if (!hasTouches) return;

            LidarTouch primary = _activeTouchesReadonly[0];
            if (mappingMode == MappingMode.UICanvas2D)
            {
                ApplyUITarget(primary);
                return;
            }

            Vector3 worldPos = CalculateTargetPosition(primary);
            if (enableSmoothing)
            {
                _smoothedTargetPosition = Vector3.SmoothDamp(
                    singleTargetObject.position, worldPos, ref _currentVelocity, smoothTime);
            }
            else
            {
                _smoothedTargetPosition = worldPos;
            }
            ApplyPosition(singleTargetObject, _rigidbody, _rigidbody2D, _smoothedTargetPosition);
        }

        private void ApplyPosition(Transform tr, Rigidbody rb, Rigidbody2D rb2d, Vector3 pos)
        {
            if (usePhysicsMove)
            {
                if (rb != null) { rb.MovePosition(pos); return; }
                if (rb2d != null) { rb2d.MovePosition(new Vector2(pos.x, pos.y)); return; }
            }
            tr.position = pos;
        }

        private void UpdateMultiTouchSpawner(bool isConnected)
        {
            if (touchPrefab == null) return;

            if (isConnected)
            {
                for (int i = 0; i < _activeTouchesReadonly.Count; i++)
                {
                    LidarTouch touch = _activeTouchesReadonly[i];
                    Vector3 targetPos = CalculateTargetPosition(touch);

                    if (!_activeEntities.TryGetValue(touch.id, out MultiTouchEntity entity))
                    {
                        GameObject inst = _inactivePool.Count > 0
                            ? _inactivePool.Pop()
                            : Instantiate(touchPrefab);
                        inst.SetActive(true);
                        inst.transform.position = targetPos;
                        inst.name = $"Touch_Track_{touch.id}";
                        entity = new MultiTouchEntity
                        {
                            instance = inst,
                            rb = inst.GetComponent<Rigidbody>(),
                            rb2d = inst.GetComponent<Rigidbody2D>(),
                            lastSeenTime = Time.time,
                        };
                        _activeEntities[touch.id] = entity;
                    }

                    entity.lastSeenTime = Time.time;
                    if (entity.instance != null)
                    {
                        Vector3 destPos = enableSmoothing
                            ? Vector3.SmoothDamp(entity.instance.transform.position, targetPos, ref entity.currentVelocity, smoothTime)
                            : targetPos;
                        ApplyPosition(entity.instance.transform, entity.rb, entity.rb2d, destPos);
                    }
                }
            }

            _removeList.Clear();
            foreach (var kvp in _activeEntities)
            {
                if (!_currActiveIds.Contains(kvp.Key) || (Time.time - kvp.Value.lastSeenTime) > lostTimeoutSec)
                {
                    if (kvp.Value.instance != null)
                    {
                        kvp.Value.instance.SetActive(false);
                        _inactivePool.Push(kvp.Value.instance);
                    }
                    _removeList.Add(kvp.Key);
                }
            }
            for (int i = 0; i < _removeList.Count; i++) _activeEntities.Remove(_removeList[i]);
        }

        private void ApplyUITarget(LidarTouch touch)
        {
            if (uiCursor == null || uiCanvasRect == null) return;
            float nx = coordinateSource == CoordinateSource.CanvasNormalized_0_To_1 ? touch.canvas_norm_x : touch.norm_x;
            float ny = coordinateSource == CoordinateSource.CanvasNormalized_0_To_1 ? touch.canvas_norm_y : touch.norm_y;
            float x = invertX ? (1.0f - nx) : nx;
            float y = invertY ? (1.0f - ny) : ny;
            if (swapXY) { float tmp = x; x = y; y = tmp; }

            Vector2 canvasSize = uiCanvasRect.sizeDelta;
            Vector2 targetAnchored = new Vector2((x - 0.5f) * canvasSize.x, (y - 0.5f) * canvasSize.y);
            uiCursor.anchoredPosition = enableSmoothing
                ? Vector2.Lerp(uiCursor.anchoredPosition, targetAnchored, Time.deltaTime / Mathf.Max(0.001f, smoothTime))
                : targetAnchored;
        }

        private Vector3 CalculateTargetPosition(LidarTouch touch)
        {
            float baseX = coordinateSource == CoordinateSource.CanvasNormalized_0_To_1 ? touch.canvas_norm_x : touch.norm_x;
            float baseY = coordinateSource == CoordinateSource.CanvasNormalized_0_To_1 ? touch.canvas_norm_y : touch.norm_y;
            float normX = invertX ? (1.0f - baseX) : baseX;
            float normY = invertY ? (1.0f - baseY) : baseY;
            if (swapXY) { float tmp = normX; normX = normY; normY = tmp; }

            float stageX = invertX ? -touch.stage_x : touch.stage_x;
            float stageY = invertY ? -touch.stage_y : touch.stage_y;
            if (swapXY) { float tmp = stageX; stageX = stageY; stageY = tmp; }

            switch (mappingMode)
            {
                case MappingMode.ViewportToWorld3D:
                    if (targetCamera == null) targetCamera = Camera.main;
                    return targetCamera != null
                        ? targetCamera.ViewportToWorldPoint(new Vector3(normX, 1.0f - normY, cameraDistance))
                        : Vector3.zero;
                case MappingMode.FloorPlane_XZ:
                    return coordinateSource == CoordinateSource.StageMeters
                        ? stageCenterOffset + new Vector3(stageX * worldScale.x, 0.0f, stageY * worldScale.z)
                        : stageCenterOffset + new Vector3((normX - 0.5f) * worldScale.x, 0.0f, (0.5f - normY) * worldScale.z);
                case MappingMode.WallPlane_XY:
                default:
                    return coordinateSource == CoordinateSource.StageMeters
                        ? stageCenterOffset + new Vector3(stageX * worldScale.x, stageY * worldScale.y, 0.0f)
                        : stageCenterOffset + new Vector3((normX - 0.5f) * worldScale.x, (0.5f - normY) * worldScale.y, 0.0f);
            }
        }
        #endregion

        #region Debug HUD & Gizmos
        private void OnGUI()
        {
            if (!showOnScreenDebug) return;
            bool isConnected = (Time.time - _lastPacketTime) < lostTimeoutSec;

            GUI.color = new Color(0f, 0f, 0f, 0.8f);
            GUI.Box(new Rect(10, 10, 310, 96), "");
            GUI.color = isConnected ? Color.green : Color.red;
            GUI.Label(new Rect(20, 15, 290, 20), $"LidarStage UDP : {udpPort} [{(isConnected ? (_lastWasBinary ? "LSTP BINARY" : "JSON LIVE") : "WAITING")}]");
            GUI.color = Color.white;
            GUI.Label(new Rect(20, 35, 290, 20), $"Packets: {_totalPacketsReceived} | Active Touches: {_activeTouchesReadonly.Count}");
            GUI.Label(new Rect(20, 55, 290, 20), $"UDP TX: {OutputFps:F1} Hz | Sensor: {SensorHz:F1} Hz");
            GUI.Label(new Rect(20, 75, 290, 20), $"Mapping: {mappingMode} ({coordinateSource})");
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
        }
        #endregion
    }
}
