"""
LidarStage - Digital Output Dispatcher (OSC, UDP, Windows Pointer Engine)
Broadcasts real-time events to TouchDesigner, Unreal, Unity, and exhibition hardware.
Integrates safety-locked Windows Pointer Engine.
"""

import json
import socket
import threading
import time
from typing import List, Optional, Dict, Any

try:
    from pythonosc.udp_client import SimpleUDPClient
    OSC_AVAILABLE = True
except ImportError:
    OSC_AVAILABLE = False

from dataclasses import dataclass, field, asdict
from backend.config import OutputConfig
from backend.tracker import Track
from backend.pointer import PointerEngine, PointerConfig


@dataclass
class NormalizedPointerEvent:
    event_type: str         # "down", "move", "up", "trigger", "hover"
    track_id: int
    logical_id: int
    norm_x: float
    norm_y: float
    screen_x: int
    screen_y: int
    confidence: float
    timestamp: float
    is_predicted: bool = False
    dwell_time_sec: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


class OutputDispatcher:
    def __init__(
        self,
        config: OutputConfig,
        pointer_engine: Optional[PointerEngine] = None,
        display_config: Optional[Any] = None
    ):
        self.config = config
        self.pointer_engine = pointer_engine or PointerEngine()
        self.display_config = display_config
        self._lock = threading.RLock()
        self._sync_screen_dimensions()
        self._osc_client: Optional[SimpleUDPClient] = None
        self._udp_sock: Optional[socket.socket] = None
        with self._lock:
            self._init_transports()

        # Diagnostics counters
        self.osc_messages_sent = 0
        self.udp_packets_sent = 0
        self.mouse_moves_count = 0
        self.last_osc_error = ""
        self.last_udp_error = ""
        self.last_interpolated_dispatch_time = 0.0

    def _close_osc_client(self):
        """Safely closes underlying OSC UDP client socket."""
        if self._osc_client is not None:
            try:
                sock = getattr(self._osc_client, "_sock", None)
                if sock:
                    sock.close()
            except Exception:
                pass
            self._osc_client = None

    def _close_udp_socket(self):
        """Safely closes UDP socket."""
        if self._udp_sock is not None:
            try:
                self._udp_sock.close()
            except Exception:
                pass
            self._udp_sock = None

    def _sync_screen_dimensions(self):
        disp = self.display_config
        self.screen_width = max(1, getattr(disp, "resolution_width", getattr(self.config, "mouse_screen_width", 1920)))
        self.screen_height = max(1, getattr(disp, "resolution_height", getattr(self.config, "mouse_screen_height", 1080)))
        disp_w_m = getattr(disp, "get_width_in_meters", lambda: 2.0)() if hasattr(disp, "get_width_in_meters") else (getattr(disp, "display_width_mm", 2000.0) / 1000.0 if disp else 2.0)
        disp_h_m = getattr(disp, "get_height_in_meters", lambda: 1.125)() if hasattr(disp, "get_height_in_meters") else (getattr(disp, "display_height_mm", 1125.0) / 1000.0 if disp else 1.125)
        self.disp_w_mm = disp_w_m * 1000.0
        self.disp_h_mm = disp_h_m * 1000.0

        # Sub-region / ROI attributes for ultrawide LED walls (e.g. NovaStar)
        self.sub_region_enabled = bool(getattr(disp, "sub_region_enabled", False))
        self.canvas_width = int(getattr(disp, "canvas_width", 0)) if self.sub_region_enabled and getattr(disp, "canvas_width", 0) > 0 else self.screen_width
        self.canvas_height = int(getattr(disp, "canvas_height", 0)) if self.sub_region_enabled and getattr(disp, "canvas_height", 0) > 0 else self.screen_height
        self.touch_offset_x = int(getattr(disp, "touch_offset_x", 0)) if self.sub_region_enabled else 0
        self.touch_offset_y = int(getattr(disp, "touch_offset_y", 0)) if self.sub_region_enabled else 0

    def update_config(self, config: OutputConfig, display_config: Optional[Any] = None):
        with self._lock:
            self.config = config
            if display_config is not None:
                self.display_config = display_config
            self._sync_screen_dimensions()
            self._init_transports()
            # Sync pointer engine screen dimensions and enabled flag
            self.pointer_engine.config.screen_width = self.screen_width
            self.pointer_engine.config.screen_height = self.screen_height
            self.pointer_engine.config.pointer_enabled = self.config.mouse_enabled
            self.pointer_engine.config.click_enabled = self.config.mouse_click_on_dwell
            self.pointer_engine.config.pointer_speed = getattr(self.config, "mouse_pointer_speed", 1.0)
            dry = getattr(self.config, "mouse_dry_run", False)
            self.pointer_engine.config.safe_test_mode = dry
            self.pointer_engine.config.dry_run = dry
            self.pointer_engine.config.max_jump_px = getattr(self.config, "mouse_max_jump_px", 600.0)
            self.pointer_engine.config.min_confidence = getattr(self.config, "mouse_min_confidence", 0.25)
            self.pointer_engine.config.stale_timeout_sec = getattr(self.config, "stale_timeout_sec", 0.40)

    def _init_transports(self):
        # OSC client
        self._close_osc_client()
        if self.config.osc_enabled and OSC_AVAILABLE:
            try:
                self._osc_client = SimpleUDPClient(self.config.osc_host, self.config.osc_port)
            except Exception as e:
                self.last_osc_error = str(e)
                self._osc_client = None

        # UDP socket
        self._close_udp_socket()
        if self.config.udp_enabled:
            try:
                self._udp_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            except Exception as e:
                self.last_udp_error = str(e)
                self._udp_sock = None

    def dispatch_frame(self, tracks: List[Track], events: List[dict], diagnostics: dict):
        """Dispatches continuous tracking updates and discrete lifecycle events."""
        now = time.time()

        with self._lock:
            osc_client = self._osc_client
            udp_sock = self._udp_sock
            osc_enabled = self.config.osc_enabled
            udp_enabled = self.config.udp_enabled
            osc_prefix = self.config.osc_prefix
            udp_host = self.config.udp_host
            udp_port = self.config.udp_port

            # 1. Dispatch OSC
            if osc_enabled and osc_client:
                try:
                    prefix = osc_prefix.rstrip("/")
                    # Heartbeat: timestamp, active touch count, sensor fps
                    fps = float(diagnostics.get("fps", 0.0))
                    osc_client.send_message(f"{prefix}/system/heartbeat", [now, len(tracks), fps])
                    self.osc_messages_sent += 1

                    # Scene summary
                    osc_client.send_message(f"{prefix}/scene", [len(tracks), now])
                    self.osc_messages_sent += 1

                    # Individual tracks
                    for t in tracks:
                        osc_client.send_message(f"{prefix}/track/{t.id}/position", [t.norm_x, t.norm_y, t.x, t.y])
                        osc_client.send_message(f"{prefix}/track/{t.id}/velocity", [t.vx, t.vy, t.speed])
                        osc_client.send_message(f"{prefix}/track/{t.id}/state", [t.state, t.dwell_time_sec])
                        self.osc_messages_sent += 3

                    # Discrete events & Native Multi-touch events
                    for ev in events:
                        ev_type = ev.get("type")
                        t_id = ev.get("track_id")

                        # Native Multi-Touch protocol
                        if ev_type == "touch_down":
                            osc_client.send_message(
                                f"{prefix}/touch/{t_id}/down",
                                [t_id, float(ev.get("norm_x", 0.0)), float(ev.get("norm_y", 0.0)),
                                 float(ev.get("mm_x", 0.0)), float(ev.get("mm_y", 0.0)),
                                 float(ev.get("confidence", 1.0)), now]
                            )
                            self.osc_messages_sent += 1
                        elif ev_type == "touch_move":
                            osc_client.send_message(
                                f"{prefix}/touch/{t_id}/move",
                                [t_id, float(ev.get("norm_x", 0.0)), float(ev.get("norm_y", 0.0)),
                                 float(ev.get("mm_x", 0.0)), float(ev.get("mm_y", 0.0)),
                                 float(ev.get("confidence", 1.0)), now]
                            )
                            self.osc_messages_sent += 1
                        elif ev_type == "touch_up":
                            osc_client.send_message(
                                f"{prefix}/touch/{t_id}/up",
                                [t_id, float(ev.get("norm_x", 0.0)), float(ev.get("norm_y", 0.0)),
                                 float(ev.get("mm_x", 0.0)), float(ev.get("mm_y", 0.0)),
                                 0.0, now]
                            )
                            self.osc_messages_sent += 1

                        # Backward-compatible legacy events
                        elif ev_type == "enter":
                            osc_client.send_message(f"{prefix}/track/{t_id}/enter", [ev.get("norm_x", 0.0), ev.get("norm_y", 0.0)])
                            self.osc_messages_sent += 1
                        elif ev_type == "exit":
                            osc_client.send_message(f"{prefix}/track/{t_id}/exit", [ev.get("dwell_time", 0.0)])
                            self.osc_messages_sent += 1
                        elif ev_type == "trigger":
                            osc_client.send_message(f"{prefix}/track/{t_id}/trigger", [ev.get("norm_x", 0.0), ev.get("norm_y", 0.0)])
                            self.osc_messages_sent += 1

                except Exception as e:
                    self.last_osc_error = str(e)

            # 2. Dispatch UDP JSON (fallback when 60 FPS interpolation loop is not active)
            if udp_enabled and udp_sock:
                if now - self.last_interpolated_dispatch_time > 0.2:
                    try:
                        clean_tracks = []
                        for t in tracks:
                            norm_x = round(t.norm_x, 4)
                            norm_y = round(t.norm_y, 4)
                            mm_x = round(getattr(t, "mm_x", norm_x * self.disp_w_mm), 1)
                            mm_y = round(getattr(t, "mm_y", norm_y * self.disp_h_mm), 1)
                            scr_x = int(round(norm_x * (self.screen_width - 1)))
                            scr_y = int(round(norm_y * (self.screen_height - 1)))
                            canvas_x = self.touch_offset_x + scr_x
                            canvas_y = self.touch_offset_y + scr_y
                            canvas_norm_x = round(canvas_x / max(1, self.canvas_width - 1), 4)
                            canvas_norm_y = round(canvas_y / max(1, self.canvas_height - 1), 4)
                            clean_tracks.append({
                                "id": t.id,
                                "norm_x": norm_x,
                                "norm_y": norm_y,
                                "pred_norm_x": round(getattr(t, "pred_norm_x", norm_x), 4),
                                "pred_norm_y": round(getattr(t, "pred_norm_y", norm_y), 4),
                                "pred_x": round(getattr(t, "pred_x", t.x), 3),
                                "pred_y": round(getattr(t, "pred_y", t.y), 3),
                                "mm_x": mm_x,
                                "mm_y": mm_y,
                                "screen_x": scr_x,
                                "screen_y": scr_y,
                                "canvas_x": canvas_x,
                                "canvas_y": canvas_y,
                                "canvas_norm_x": canvas_norm_x,
                                "canvas_norm_y": canvas_norm_y,
                                "stage_x": round(t.x, 3),
                                "stage_y": round(t.y, 3),
                                "x": round(t.x, 3),
                                "y": round(t.y, 3),
                                "vx": round(t.vx, 3),
                                "vy": round(t.vy, 3),
                                "speed": round(t.speed, 3),
                                "state": t.state,
                            })
                        active_touches = [t for t in clean_tracks if t["state"] in ("CONFIRMING", "ACTIVE")]
                        payload = {
                            "type": "touches",
                            "time": round(now, 3),
                            "track_count": len(clean_tracks),
                            "tracks": clean_tracks,
                            "touches": active_touches if active_touches else clean_tracks,
                            "events": events,
                            "canvas": {
                                "width": self.canvas_width,
                                "height": self.canvas_height,
                                "touch_offset_x": self.touch_offset_x,
                                "touch_offset_y": self.touch_offset_y,
                                "sub_region_enabled": self.sub_region_enabled,
                            },
                        }
                        raw_json = json.dumps(payload, separators=(',', ':')).encode("utf-8")
                        udp_sock.sendto(raw_json, (udp_host, udp_port))
                        self.udp_packets_sent += 1
                    except Exception as e:
                        self.last_udp_error = str(e)

        # 3. Process Windows Pointer & Click Engine
        pointer_state = self.pointer_engine.process_tracks(tracks, now=now)
        self.mouse_moves_count = self.pointer_engine.total_moves

    def send_test_osc(self) -> bool:
        if not OSC_AVAILABLE:
            self.last_osc_error = "python-osc library not installed"
            return False
        client = None
        try:
            client = SimpleUDPClient(self.config.osc_host, self.config.osc_port)
            prefix = self.config.osc_prefix.rstrip("/")
            client.send_message(f"{prefix}/test", ["LidarStage Test Ping", time.time()])
            with self._lock:
                self.osc_messages_sent += 1
            return True
        except Exception as e:
            self.last_osc_error = str(e)
            return False
        finally:
            if client is not None:
                try:
                    sock = getattr(client, "_sock", None)
                    if sock:
                        sock.close()
                except Exception:
                    pass
    def send_test_udp(self) -> bool:
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            msg = json.dumps({"source": "LidarStage", "test": True, "timestamp": time.time()}).encode("utf-8")
            sock.sendto(msg, (self.config.udp_host, self.config.udp_port))
            sock.close()
            self.udp_packets_sent += 1
            return True
        except Exception as e:
            self.last_udp_error = str(e)
            return False

    def dispatch_touch_events(self, events: List[dict]):
        """Directly sends multi-touch lifecycle events via OSC."""
        with self._lock:
            if not self.config.osc_enabled or not self._osc_client:
                return
            osc_client = self._osc_client
            prefix = self.config.osc_prefix.rstrip("/")
            now = time.time()
            for ev in events:
                ev_type = ev.get("type")
                t_id = ev.get("track_id")
                if ev_type == "touch_down":
                    osc_client.send_message(
                        f"{prefix}/touch/{t_id}/down",
                        [t_id, float(ev.get("norm_x", 0.0)), float(ev.get("norm_y", 0.0)),
                         float(ev.get("mm_x", 0.0)), float(ev.get("mm_y", 0.0)),
                         float(ev.get("confidence", 1.0)), now]
                    )
                    self.osc_messages_sent += 1
                elif ev_type == "touch_move":
                    osc_client.send_message(
                        f"{prefix}/touch/{t_id}/move",
                        [t_id, float(ev.get("norm_x", 0.0)), float(ev.get("norm_y", 0.0)),
                         float(ev.get("mm_x", 0.0)), float(ev.get("mm_y", 0.0)),
                         float(ev.get("confidence", 1.0)), now]
                    )
                    self.osc_messages_sent += 1
                elif ev_type == "touch_up":
                    osc_client.send_message(
                        f"{prefix}/touch/{t_id}/up",
                        [t_id, float(ev.get("norm_x", 0.0)), float(ev.get("norm_y", 0.0)),
                         float(ev.get("mm_x", 0.0)), float(ev.get("mm_y", 0.0)),
                         0.0, now]
                    )
                    self.osc_messages_sent += 1

    def send_osc_heartbeat(self, fps: float = 60.0, track_count: int = 0):
        with self._lock:
            if self.config.osc_enabled and self._osc_client:
                prefix = self.config.osc_prefix.rstrip("/")
                self._osc_client.send_message(f"{prefix}/system/heartbeat", [time.time(), track_count, fps])
                self.osc_messages_sent += 1

    def send_udp_touches(self, touches: List[dict], frame_id: int = 0):
        with self._lock:
            if not self.config.udp_enabled or not self._udp_sock:
                return
            payload = {
                "type": "touches",
                "frame_id": frame_id,
                "timestamp": time.time(),
                "touch_count": len(touches),
                "touches": touches
            }
            raw_json = json.dumps(payload, separators=(',', ':')).encode("utf-8")
            self._udp_sock.sendto(raw_json, (self.config.udp_host, self.config.udp_port))
            self.udp_packets_sent += 1

    def dispatch_interpolated_state(self, state: Dict[str, Any]):
        """Dispatches smooth, high-rate (60 FPS) interpolated tracks via UDP."""
        now = time.time()
        self.last_interpolated_dispatch_time = now
        with self._lock:
            if not self.config.udp_enabled or not self._udp_sock:
                return
            udp_sock = self._udp_sock
            udp_host = self.config.udp_host
            udp_port = self.config.udp_port
            try:
                tracks_raw = state.get("tracks", [])
                active_touches = []
                for t in tracks_raw:
                    if isinstance(t, dict):
                        t_state = t.get("state", "ACTIVE")
                        if t_state in ("CONFIRMING", "ACTIVE"):
                            norm_x = round(float(t.get("norm_x", 0.0)), 4)
                            norm_y = round(float(t.get("norm_y", 0.0)), 4)
                            st_x = round(float(t.get("x", 0.0)), 3)
                            st_y = round(float(t.get("y", 0.0)), 3)
                            mm_x = round(float(t.get("mm_x", norm_x * self.disp_w_mm)), 1)
                            mm_y = round(float(t.get("mm_y", norm_y * self.disp_h_mm)), 1)
                            scr_x = int(round(norm_x * (self.screen_width - 1)))
                            scr_y = int(round(norm_y * (self.screen_height - 1)))
                            canvas_x = self.touch_offset_x + scr_x
                            canvas_y = self.touch_offset_y + scr_y
                            canvas_norm_x = round(canvas_x / max(1, self.canvas_width - 1), 4)
                            canvas_norm_y = round(canvas_y / max(1, self.canvas_height - 1), 4)
                            active_touches.append({
                                "id": t.get("id"),
                                "norm_x": norm_x,
                                "norm_y": norm_y,
                                "mm_x": mm_x,
                                "mm_y": mm_y,
                                "screen_x": scr_x,
                                "screen_y": scr_y,
                                "canvas_x": canvas_x,
                                "canvas_y": canvas_y,
                                "canvas_norm_x": canvas_norm_x,
                                "canvas_norm_y": canvas_norm_y,
                                "stage_x": st_x,
                                "stage_y": st_y,
                                "x": st_x,
                                "y": st_y,
                                "vx": round(float(t.get("vx", 0.0)), 3),
                                "vy": round(float(t.get("vy", 0.0)), 3),
                                "speed": round(float(t.get("speed", 0.0)), 3),
                                "state": t_state,
                            })
                    else:
                        if getattr(t, "state", "ACTIVE") in ("CONFIRMING", "ACTIVE"):
                            norm_x = round(float(t.norm_x), 4)
                            norm_y = round(float(t.norm_y), 4)
                            st_x = round(float(t.x), 3)
                            st_y = round(float(t.y), 3)
                            mm_x = round(float(getattr(t, "mm_x", norm_x * self.disp_w_mm)), 1)
                            mm_y = round(float(getattr(t, "mm_y", norm_y * self.disp_h_mm)), 1)
                            scr_x = int(round(norm_x * (self.screen_width - 1)))
                            scr_y = int(round(norm_y * (self.screen_height - 1)))
                            canvas_x = self.touch_offset_x + scr_x
                            canvas_y = self.touch_offset_y + scr_y
                            canvas_norm_x = round(canvas_x / max(1, self.canvas_width - 1), 4)
                            canvas_norm_y = round(canvas_y / max(1, self.canvas_height - 1), 4)
                            active_touches.append({
                                "id": t.id,
                                "norm_x": norm_x,
                                "norm_y": norm_y,
                                "mm_x": mm_x,
                                "mm_y": mm_y,
                                "screen_x": scr_x,
                                "screen_y": scr_y,
                                "canvas_x": canvas_x,
                                "canvas_y": canvas_y,
                                "canvas_norm_x": canvas_norm_x,
                                "canvas_norm_y": canvas_norm_y,
                                "stage_x": st_x,
                                "stage_y": st_y,
                                "x": st_x,
                                "y": st_y,
                                "vx": round(float(getattr(t, "vx", 0.0)), 3),
                                "vy": round(float(getattr(t, "vy", 0.0)), 3),
                                "speed": round(float(getattr(t, "speed", 0.0)), 3),
                                "state": t.state,
                            })

                payload = {
                    "type": "touches",
                    "time": round(float(state.get("time", now)), 3),
                    "fps": round(float(state.get("fps", 60.0)), 1),
                    "track_count": len(active_touches),
                    "touches": active_touches,
                    "tracks": active_touches,
                    "canvas": {
                        "width": self.canvas_width,
                        "height": self.canvas_height,
                        "touch_offset_x": self.touch_offset_x,
                        "touch_offset_y": self.touch_offset_y,
                        "sub_region_enabled": self.sub_region_enabled,
                    },
                }
                raw_json = json.dumps(payload, separators=(',', ':')).encode("utf-8")
                udp_sock.sendto(raw_json, (udp_host, udp_port))
                self.udp_packets_sent += 1
            except Exception as e:
                self.last_udp_error = str(e)

    def close(self):
        with self._lock:
            self._close_udp_socket()
            self._close_osc_client()
