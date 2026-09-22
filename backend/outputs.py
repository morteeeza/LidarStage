"""
LidarStage - Digital Output Dispatcher (OSC, UDP, Windows Pointer Engine)
Broadcasts real-time events to TouchDesigner, Unreal, Unity, and exhibition hardware.
Integrates safety-locked Windows Pointer Engine.
"""

import json
import socket
import time
from typing import List, Optional, Dict, Any

try:
    from pythonosc.udp_client import SimpleUDPClient
    OSC_AVAILABLE = True
except ImportError:
    OSC_AVAILABLE = False

from backend.config import OutputConfig
from backend.tracker import Track
from backend.pointer import PointerEngine, PointerConfig


class OutputDispatcher:
    def __init__(self, config: OutputConfig, pointer_engine: Optional[PointerEngine] = None):
        self.config = config
        self.pointer_engine = pointer_engine or PointerEngine()
        self._osc_client: Optional[SimpleUDPClient] = None
        self._udp_sock: Optional[socket.socket] = None
        self._init_transports()

        # Diagnostics counters
        self.osc_messages_sent = 0
        self.udp_packets_sent = 0
        self.mouse_moves_count = 0
        self.last_osc_error = ""
        self.last_udp_error = ""

    def update_config(self, config: OutputConfig):
        self.config = config
        self._init_transports()
        # Sync pointer engine screen dimensions and enabled flag
        self.pointer_engine.config.screen_width = self.config.mouse_screen_width
        self.pointer_engine.config.screen_height = self.config.mouse_screen_height
        self.pointer_engine.config.pointer_enabled = self.config.mouse_enabled
        self.pointer_engine.config.click_enabled = self.config.mouse_click_on_dwell
        self.pointer_engine.config.pointer_speed = getattr(self.config, "mouse_pointer_speed", 1.0)

    def _init_transports(self):
        # OSC client
        if self.config.osc_enabled and OSC_AVAILABLE:
            try:
                self._osc_client = SimpleUDPClient(self.config.osc_host, self.config.osc_port)
            except Exception as e:
                self.last_osc_error = str(e)
                self._osc_client = None
        else:
            self._osc_client = None

        # UDP socket
        if self.config.udp_enabled:
            try:
                self._udp_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            except Exception as e:
                self.last_udp_error = str(e)
                self._udp_sock = None
        else:
            if self._udp_sock:
                try:
                    self._udp_sock.close()
                except Exception:
                    pass
                self._udp_sock = None

    def dispatch_frame(self, tracks: List[Track], events: List[dict], diagnostics: dict):
        """Dispatches continuous tracking updates and discrete lifecycle events."""
        now = time.time()

        # 1. Dispatch OSC
        # 1. Dispatch OSC
        if self.config.osc_enabled and self._osc_client:
            try:
                prefix = self.config.osc_prefix.rstrip("/")
                # Heartbeat: timestamp, active touch count, sensor fps
                fps = float(diagnostics.get("fps", 0.0))
                self._osc_client.send_message(f"{prefix}/system/heartbeat", [now, len(tracks), fps])
                self.osc_messages_sent += 1

                # Scene summary
                self._osc_client.send_message(f"{prefix}/scene", [len(tracks), now])
                self.osc_messages_sent += 1

                # Individual tracks
                for t in tracks:
                    self._osc_client.send_message(f"{prefix}/track/{t.id}/position", [t.norm_x, t.norm_y, t.x, t.y])
                    self._osc_client.send_message(f"{prefix}/track/{t.id}/velocity", [t.vx, t.vy, t.speed])
                    self._osc_client.send_message(f"{prefix}/track/{t.id}/state", [t.state, t.dwell_time_sec])
                    self.osc_messages_sent += 3

                # Discrete events & Native Multi-touch events
                for ev in events:
                    ev_type = ev.get("type")
                    t_id = ev.get("track_id")

                    # Native Multi-Touch protocol
                    if ev_type == "touch_down":
                        self._osc_client.send_message(
                            f"{prefix}/touch/{t_id}/down",
                            [t_id, float(ev.get("norm_x", 0.0)), float(ev.get("norm_y", 0.0)),
                             float(ev.get("mm_x", 0.0)), float(ev.get("mm_y", 0.0)),
                             float(ev.get("confidence", 1.0)), now]
                        )
                        self.osc_messages_sent += 1
                    elif ev_type == "touch_move":
                        self._osc_client.send_message(
                            f"{prefix}/touch/{t_id}/move",
                            [t_id, float(ev.get("norm_x", 0.0)), float(ev.get("norm_y", 0.0)),
                             float(ev.get("mm_x", 0.0)), float(ev.get("mm_y", 0.0)),
                             float(ev.get("confidence", 1.0)), now]
                        )
                        self.osc_messages_sent += 1
                    elif ev_type == "touch_up":
                        self._osc_client.send_message(
                            f"{prefix}/touch/{t_id}/up",
                            [t_id, float(ev.get("norm_x", 0.0)), float(ev.get("norm_y", 0.0)),
                             float(ev.get("mm_x", 0.0)), float(ev.get("mm_y", 0.0)),
                             0.0, now]
                        )
                        self.osc_messages_sent += 1

                    # Backward-compatible legacy events
                    elif ev_type == "enter":
                        self._osc_client.send_message(f"{prefix}/track/{t_id}/enter", [ev.get("norm_x", 0.0), ev.get("norm_y", 0.0)])
                        self.osc_messages_sent += 1
                    elif ev_type == "exit":
                        self._osc_client.send_message(f"{prefix}/track/{t_id}/exit", [ev.get("dwell_time", 0.0)])
                        self.osc_messages_sent += 1
                    elif ev_type == "trigger":
                        self._osc_client.send_message(f"{prefix}/track/{t_id}/trigger", [ev.get("norm_x", 0.0), ev.get("norm_y", 0.0)])
                        self.osc_messages_sent += 1

            except Exception as e:
                self.last_osc_error = str(e)

        # 2. Dispatch UDP JSON
        if self.config.udp_enabled and self._udp_sock:
            try:
                active_touches = [
                    {
                        "id": t.id,
                        "norm_x": round(t.norm_x, 4),
                        "norm_y": round(t.norm_y, 4),
                        "mm_x": round(t.mm_x, 1),
                        "mm_y": round(t.mm_y, 1),
                        "state": t.state,
                        "confidence": round(t.confidence, 2)
                    }
                    for t in tracks if t.state in ("CONFIRMING", "ACTIVE")
                ]
                payload = {
                    "time": round(now, 3),
                    "track_count": len(tracks),
                    "tracks": [t.to_dict() for t in tracks],
                    "touches": active_touches,
                    "events": events,
                }
                raw_json = json.dumps(payload, separators=(',', ':')).encode("utf-8")
                self._udp_sock.sendto(raw_json, (self.config.udp_host, self.config.udp_port))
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
        try:
            client = SimpleUDPClient(self.config.osc_host, self.config.osc_port)
            prefix = self.config.osc_prefix.rstrip("/")
            client.send_message(f"{prefix}/test", ["LidarStage Test Ping", time.time()])
            self.osc_messages_sent += 1
            return True
        except Exception as e:
            self.last_osc_error = str(e)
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
        if not self.config.osc_enabled or not self._osc_client:
            return
        prefix = self.config.osc_prefix.rstrip("/")
        now = time.time()
        for ev in events:
            ev_type = ev.get("type")
            t_id = ev.get("track_id")
            if ev_type == "touch_down":
                self._osc_client.send_message(
                    f"{prefix}/touch/{t_id}/down",
                    [t_id, float(ev.get("norm_x", 0.0)), float(ev.get("norm_y", 0.0)),
                     float(ev.get("mm_x", 0.0)), float(ev.get("mm_y", 0.0)),
                     float(ev.get("confidence", 1.0)), now]
                )
                self.osc_messages_sent += 1
            elif ev_type == "touch_move":
                self._osc_client.send_message(
                    f"{prefix}/touch/{t_id}/move",
                    [t_id, float(ev.get("norm_x", 0.0)), float(ev.get("norm_y", 0.0)),
                     float(ev.get("mm_x", 0.0)), float(ev.get("mm_y", 0.0)),
                     float(ev.get("confidence", 1.0)), now]
                )
                self.osc_messages_sent += 1
            elif ev_type == "touch_up":
                self._osc_client.send_message(
                    f"{prefix}/touch/{t_id}/up",
                    [t_id, float(ev.get("norm_x", 0.0)), float(ev.get("norm_y", 0.0)),
                     float(ev.get("mm_x", 0.0)), float(ev.get("mm_y", 0.0)),
                     0.0, now]
                )
                self.osc_messages_sent += 1

    def send_osc_heartbeat(self, fps: float = 60.0, track_count: int = 0):
        if self.config.osc_enabled and self._osc_client:
            prefix = self.config.osc_prefix.rstrip("/")
            self._osc_client.send_message(f"{prefix}/system/heartbeat", [time.time(), track_count, fps])
            self.osc_messages_sent += 1

    def send_udp_touches(self, touches: List[dict], frame_id: int = 0):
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

    def close(self):
        if self._udp_sock:
            try:
                self._udp_sock.close()
            except Exception:
                pass
            self._udp_sock = None
