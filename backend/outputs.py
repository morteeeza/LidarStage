"""
LidarStage - High-Speed Single-Port UDP Dispatcher & Windows Pointer Integration
Broadcasts calibrated low-latency touch frames in compact JSON or zero-GC 'LSTP' Binary
to TouchDesigner, Unity, and Unreal Engine over a single clean UDP port.
"""

from dataclasses import dataclass, asdict
import json
import socket
import struct
import threading
import time
from typing import List, Optional, Dict, Any

from backend.config import OutputConfig
from backend.tracker import Track
from backend.pointer import PointerEngine, PointerConfig

LSTP_HEADER_STRUCT = struct.Struct("<4sBBHIQHHHHhh")  # 32 bytes packed
LSTP_TOUCH_STRUCT = struct.Struct("<IHBBffffffffffffffiiii")  # 80 bytes packed

_STATE_CODE = {
    "NEW": 0,
    "CONFIRMING": 1,
    "ACTIVE": 2,
    "PREDICTED": 3,
    "LOST": 4,
    "ENDED": 5,
}
_EVENT_CODE = {
    "touch_down": 1,
    "touch_move": 2,
    "touch_up": 3,
    "enter": 4,
    "exit": 5,
    "trigger": 6,
}


@dataclass
class NormalizedPointerEvent:
    event_type: str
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
    """Streamlined single-port UDP output dispatcher supporting JSON and LSTP v1 Binary."""

    def __init__(
        self,
        config: OutputConfig,
        pointer_engine: Optional[PointerEngine] = None,
        display_config: Optional[Any] = None,
    ):
        self.config = config
        self.pointer_engine = pointer_engine or PointerEngine()
        self.display_config = display_config
        self._lock = threading.RLock()
        self._sync_screen_dimensions()
        self._udp_sock: Optional[socket.socket] = None
        self._udp_seq = 0

        with self._lock:
            self._init_transports()

        # Diagnostics counters (legacy attributes kept zeroed so diagnostics dicts never break)
        self.osc_messages_sent = 0
        self.udp_packets_sent = 0
        self.mouse_moves_count = 0
        self.last_osc_error = ""
        self.last_udp_error = ""
        self.last_interpolated_dispatch_time = 0.0

    def _close_udp_socket(self):
        if self._udp_sock is not None:
            try:
                self._udp_sock.close()
            except Exception:
                pass
            self._udp_sock = None

    def _sync_screen_dimensions(self):
        disp = self.display_config
        self.sub_region_enabled = bool(getattr(disp, "sub_region_enabled", False)) if disp else False
        if disp is not None and hasattr(disp, "get_effective_touch_res"):
            tw, th = disp.get_effective_touch_res()
            self.screen_width = max(1, int(tw))
            self.screen_height = max(1, int(th))
        else:
            self.screen_width = max(1, getattr(disp, "resolution_width", getattr(self.config, "mouse_screen_width", 1920)))
            self.screen_height = max(1, getattr(disp, "resolution_height", getattr(self.config, "mouse_screen_height", 1080)))

        disp_w_m = (
            getattr(disp, "get_width_in_meters", lambda: 2.0)()
            if hasattr(disp, "get_width_in_meters")
            else (getattr(disp, "display_width_mm", 2000.0) / 1000.0 if disp else 2.0)
        )
        disp_h_m = (
            getattr(disp, "get_height_in_meters", lambda: 1.125)()
            if hasattr(disp, "get_height_in_meters")
            else (getattr(disp, "display_height_mm", 1125.0) / 1000.0 if disp else 1.125)
        )
        self.disp_w_mm = disp_w_m * 1000.0
        self.disp_h_mm = disp_h_m * 1000.0

        self.canvas_width = (
            int(getattr(disp, "canvas_width", 0))
            if self.sub_region_enabled and getattr(disp, "canvas_width", 0) > 0
            else self.screen_width
        )
        self.canvas_height = (
            int(getattr(disp, "canvas_height", 0))
            if self.sub_region_enabled and getattr(disp, "canvas_height", 0) > 0
            else self.screen_height
        )
        self.touch_offset_x = int(getattr(disp, "touch_offset_x", 0)) if self.sub_region_enabled else 0
        self.touch_offset_y = int(getattr(disp, "touch_offset_y", 0)) if self.sub_region_enabled else 0

    def _init_transports(self):
        self._close_udp_socket()
        if self.config.udp_enabled:
            try:
                sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                try:
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 262144)
                except OSError:
                    pass
                self._udp_sock = sock
            except Exception as e:
                self.last_udp_error = str(e)

    def update_config(self, config: OutputConfig, display_config: Optional[Any] = None):
        with self._lock:
            self.config = config
            if display_config is not None:
                self.display_config = display_config
            self._sync_screen_dimensions()
            self._init_transports()

        # Update OutputConfig-owned fields in-place so display offsets,
        # prediction flag, and emergency-stop state are preserved.
        pcfg = self.pointer_engine.config
        pcfg.screen_width = self.screen_width
        pcfg.screen_height = self.screen_height
        pcfg.pointer_enabled = config.mouse_enabled
        pcfg.click_enabled = config.mouse_click_on_dwell
        pcfg.pointer_speed = config.mouse_pointer_speed
        pcfg.smoothing_factor = config.mouse_smoothing_factor
        pcfg.dwell_duration_sec = config.mouse_dwell_duration_sec
        pcfg.edge_dead_zone_px = config.mouse_edge_dead_zone_px
        pcfg.allow_edge_clicks = getattr(config, "allow_edge_clicks", False)
        pcfg.safe_test_mode = config.mouse_dry_run
        pcfg.dry_run = config.mouse_dry_run
        pcfg.max_jump_px = config.mouse_max_jump_px
        pcfg.min_confidence = config.mouse_min_confidence
        pcfg.stale_timeout_sec = config.stale_timeout_sec
        self.pointer_engine.pointer_filter.alpha = max(0.01, min(1.0, pcfg.smoothing_factor))

    def _next_seq(self) -> int:
        self._udp_seq = (self._udp_seq + 1) & 0xFFFFFFFF
        return self._udp_seq

    def _pack_lstp_binary(
        self,
        touches: List[Dict[str, Any]],
        fps: float,
        sensor_hz: float,
        events: Optional[List[Dict[str, Any]]] = None,
    ) -> bytes:
        seq = self._next_seq()
        ts_us = time.perf_counter_ns() // 1000
        out_fps_x10 = max(0, min(65535, int(round(fps * 10.0))))
        sens_x10 = max(0, min(65535, int(round(sensor_hz * 10.0))))

        down_or_move: Dict[int, int] = {}
        up_list: List[Dict[str, Any]] = []
        active_ids = {int(t.get("id", 0)) for t in touches}
        if events:
            for ev in events:
                etype = str(ev.get("type", ""))
                tid = int(ev.get("track_id", 0))
                if etype == "touch_down":
                    down_or_move[tid] = 1
                elif etype == "touch_up" and tid not in active_ids:
                    up_list.append(ev)

        records = touches[:255]
        remaining = 255 - len(records)
        up_extras = up_list[:remaining]
        total_cnt = len(records) + len(up_extras)

        buf = bytearray(LSTP_HEADER_STRUCT.size + total_cnt * LSTP_TOUCH_STRUCT.size)
        LSTP_HEADER_STRUCT.pack_into(
            buf,
            0,
            b"LSTP",
            1,
            1 if self.sub_region_enabled else 0,
            total_cnt,
            seq,
            ts_us,
            out_fps_x10,
            sens_x10,
            min(65535, self.canvas_width),
            min(65535, self.canvas_height),
            self.touch_offset_x,
            self.touch_offset_y,
        )

        offset = LSTP_HEADER_STRUCT.size
        for t in records:
            tid = int(t.get("id", 0))
            st_code = _STATE_CODE.get(str(t.get("state", "ACTIVE")), 2)
            ev_code = down_or_move.get(tid, 2)
            LSTP_TOUCH_STRUCT.pack_into(
                buf,
                offset,
                tid,
                int(t.get("logical_id", max(1, tid))),
                st_code,
                ev_code,
                float(t.get("norm_x", 0.5)),
                float(t.get("norm_y", 0.5)),
                float(t.get("canvas_norm_x", t.get("norm_x", 0.5))),
                float(t.get("canvas_norm_y", t.get("norm_y", 0.5))),
                float(t.get("stage_x", 0.0)),
                float(t.get("stage_y", 0.0)),
                float(t.get("mm_x", 0.0)),
                float(t.get("mm_y", 0.0)),
                float(t.get("vx", 0.0)),
                float(t.get("vy", 0.0)),
                float(t.get("speed", 0.0)),
                float(t.get("confidence", 1.0)),
                float(t.get("dwell_time_sec", t.get("dwell_sec", 0.0))),
                float(t.get("radius", t.get("radius_m", 0.05))),
                int(t.get("screen_x", 0)),
                int(t.get("screen_y", 0)),
                int(t.get("canvas_x", 0)),
                int(t.get("canvas_y", 0)),
            )
            offset += LSTP_TOUCH_STRUCT.size

        inv_cw = 1.0 / max(1, self.canvas_width - 1)
        inv_ch = 1.0 / max(1, self.canvas_height - 1)
        for ev in up_extras:
            tid = int(ev.get("track_id", 0))
            nx = max(0.0, min(1.0, float(ev.get("norm_x", 0.5))))
            ny = max(0.0, min(1.0, float(ev.get("norm_y", 0.5))))
            sx = int(round(nx * max(1, self.screen_width - 1)))
            sy = int(round(ny * max(1, self.screen_height - 1)))
            cx = self.touch_offset_x + sx
            cy = self.touch_offset_y + sy
            cnx = max(0.0, min(1.0, (self.touch_offset_x + nx * max(1, self.screen_width - 1)) * inv_cw)) if self.sub_region_enabled else nx
            cny = max(0.0, min(1.0, (self.touch_offset_y + ny * max(1, self.screen_height - 1)) * inv_ch)) if self.sub_region_enabled else ny
            LSTP_TOUCH_STRUCT.pack_into(
                buf,
                offset,
                tid,
                int(ev.get("logical_id", max(1, tid))),
                5,  # ENDED
                3,  # UP
                nx,
                ny,
                cnx,
                cny,
                float(ev.get("x", 0.0)),
                float(ev.get("y", 0.0)),
                float(ev.get("mm_x", nx * self.disp_w_mm)),
                float(ev.get("mm_y", ny * self.disp_h_mm)),
                0.0,
                0.0,
                0.0,
                float(ev.get("confidence", 0.0)),
                float(ev.get("dwell_time", 0.0)),
                0.05,
                sx,
                sy,
                cx,
                cy,
            )
            offset += LSTP_TOUCH_STRUCT.size

        return bytes(buf)

    def _build_touch_record_from_track(self, t: Any) -> Dict[str, Any]:
        raw_nx = max(0.0, min(1.0, float(t.norm_x)))
        raw_ny = max(0.0, min(1.0, float(t.norm_y)))
        norm_x = round(raw_nx, 5)
        norm_y = round(raw_ny, 5)
        mm_x = round(float(getattr(t, "mm_x", raw_nx * self.disp_w_mm)), 1)
        mm_y = round(float(getattr(t, "mm_y", raw_ny * self.disp_h_mm)), 1)
        scr_x = int(round(raw_nx * max(1, self.screen_width - 1)))
        scr_y = int(round(raw_ny * max(1, self.screen_height - 1)))
        canvas_x = self.touch_offset_x + scr_x
        canvas_y = self.touch_offset_y + scr_y
        if self.sub_region_enabled:
            cnx_f = (self.touch_offset_x + raw_nx * max(1, self.screen_width - 1)) / max(1, self.canvas_width - 1)
            cny_f = (self.touch_offset_y + raw_ny * max(1, self.screen_height - 1)) / max(1, self.canvas_height - 1)
            canvas_norm_x = round(max(0.0, min(1.0, cnx_f)), 5)
            canvas_norm_y = round(max(0.0, min(1.0, cny_f)), 5)
        else:
            canvas_norm_x = norm_x
            canvas_norm_y = norm_y
        st_x = round(float(t.x), 4)
        st_y = round(float(t.y), 4)
        return {
            "id": int(t.id),
            "logical_id": int(getattr(t, "logical_id", t.id)),
            "norm_x": norm_x,
            "norm_y": norm_y,
            "pred_norm_x": round(max(0.0, min(1.0, float(getattr(t, "pred_norm_x", norm_x)))), 5),
            "pred_norm_y": round(max(0.0, min(1.0, float(getattr(t, "pred_norm_y", norm_y)))), 5),
            "pred_x": round(float(getattr(t, "pred_x", st_x)), 4),
            "pred_y": round(float(getattr(t, "pred_y", st_y)), 4),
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
            "confidence": round(float(getattr(t, "confidence", 1.0)), 2),
            "dwell_sec": round(float(getattr(t, "dwell_time_sec", 0.0)), 2),
            "radius_m": round(float(getattr(t, "radius", 0.05)), 3),
            "state": str(t.state),
        }

    def dispatch_frame(self, tracks: List[Track], events: List[dict], diagnostics: dict, is_calibrating: bool = False):
        """Dispatches unified UDP frame when interpolated/native TX loop is inactive."""
        now = time.time()

        with self._lock:
            udp_enabled = self.config.udp_enabled
            udp_sock = self._udp_sock
            udp_host = self.config.udp_host
            udp_port = self.config.udp_port
            udp_fmt = str(getattr(self.config, "udp_format", "JSON")).upper()

            if udp_enabled and udp_sock and (now - self.last_interpolated_dispatch_time > 0.2):
                try:
                    clean_touches = [self._build_touch_record_from_track(t) for t in tracks]
                    emit_list = [t for t in clean_touches if t["state"] in ("CONFIRMING", "ACTIVE", "PREDICTED")]
                    if udp_fmt in ("BINARY", "LSTP"):
                        raw_bytes = self._pack_lstp_binary(
                            emit_list,
                            fps=float(getattr(self.config, "udp_rate_hz", 120)),
                            sensor_hz=float(diagnostics.get("last_speed_hz", 10.0)),
                            events=events,
                        )
                    else:
                        seq = self._next_seq()
                        payload = {
                            "type": "touches",
                            "seq": seq,
                            "time": round(now, 4),
                            "fps": float(getattr(self.config, "udp_rate_hz", 120)),
                            "sensor_hz": round(float(diagnostics.get("last_speed_hz", 10.0)), 2),
                            "track_count": len(emit_list),
                            "touches": emit_list,
                            "events": [ev for ev in events if ev.get("type") != "touch_move"],
                            "canvas": {
                                "width": self.canvas_width,
                                "height": self.canvas_height,
                                "touch_offset_x": self.touch_offset_x,
                                "touch_offset_y": self.touch_offset_y,
                                "sub_region_enabled": self.sub_region_enabled,
                            },
                        }
                        raw_bytes = json.dumps(payload, separators=(",", ":")).encode("utf-8")

                    udp_sock.sendto(raw_bytes, (udp_host, udp_port))
                    self.udp_packets_sent += 1
                except Exception as e:
                    self.last_udp_error = str(e)

        if not is_calibrating and self.config.mouse_enabled:
            pointer_tracks = [
                t for t in tracks
                if getattr(t, "state", "ACTIVE") in ("CONFIRMING", "ACTIVE", "PREDICTED")
            ]
            self.pointer_engine.process_tracks(pointer_tracks, now=now)
            self.mouse_moves_count = self.pointer_engine.total_moves

    def send_test_udp(self) -> bool:
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            fmt = str(getattr(self.config, "udp_format", "JSON")).upper()
            if fmt in ("BINARY", "LSTP"):
                msg = self._pack_lstp_binary(
                    [{
                        "id": 999,
                        "logical_id": 1,
                        "state": "ACTIVE",
                        "norm_x": 0.5,
                        "norm_y": 0.5,
                        "canvas_norm_x": 0.5,
                        "canvas_norm_y": 0.5,
                        "stage_x": 0.0,
                        "stage_y": 0.0,
                        "mm_x": self.disp_w_mm * 0.5,
                        "mm_y": self.disp_h_mm * 0.5,
                        "vx": 0.0,
                        "vy": 0.0,
                        "speed": 0.0,
                        "confidence": 1.0,
                        "dwell_sec": 0.0,
                        "radius_m": 0.05,
                        "screen_x": self.screen_width // 2,
                        "screen_y": self.screen_height // 2,
                        "canvas_x": self.touch_offset_x + self.screen_width // 2,
                        "canvas_y": self.touch_offset_y + self.screen_height // 2,
                    }],
                    fps=float(getattr(self.config, "udp_rate_hz", 120)),
                    sensor_hz=10.0,
                )
            else:
                msg = json.dumps({
                    "type": "touches",
                    "source": "LidarStage",
                    "test": True,
                    "seq": self._next_seq(),
                    "timestamp": time.time(),
                    "track_count": 0,
                    "touches": [],
                }).encode("utf-8")
            sock.sendto(msg, (self.config.udp_host, self.config.udp_port))
            sock.close()
            self.udp_packets_sent += 1
            return True
        except Exception as e:
            self.last_udp_error = str(e)
            return False

    def send_udp_touches(self, touches: List[dict], frame_id: int = 0):
        with self._lock:
            if not self.config.udp_enabled or not self._udp_sock:
                return
            payload = {
                "type": "touches",
                "seq": frame_id or self._next_seq(),
                "frame_id": frame_id,
                "timestamp": time.time(),
                "track_count": len(touches),
                "touches": touches,
            }
            raw_json = json.dumps(payload, separators=(",", ":")).encode("utf-8")
            self._udp_sock.sendto(raw_json, (self.config.udp_host, self.config.udp_port))
            self.udp_packets_sent += 1

    def dispatch_interpolated_state(self, state: Dict[str, Any]):
        """Dispatches smooth high-rate (60/120/240 Hz) UDP packets in JSON or LSTP Binary."""
        now = time.time()
        self.last_interpolated_dispatch_time = now
        with self._lock:
            if not self.config.udp_enabled or not self._udp_sock:
                return
            udp_sock = self._udp_sock
            udp_host = self.config.udp_host
            udp_port = self.config.udp_port
            udp_fmt = str(getattr(self.config, "udp_format", "JSON")).upper()
            try:
                tracks_raw = state.get("tracks", [])
                active_touches = []
                for t in tracks_raw:
                    if isinstance(t, dict):
                        t_state = t.get("state", "ACTIVE")
                        if t_state in ("CONFIRMING", "ACTIVE", "PREDICTED"):
                            raw_nx = max(0.0, min(1.0, float(t.get("norm_x", 0.0))))
                            raw_ny = max(0.0, min(1.0, float(t.get("norm_y", 0.0))))
                            norm_x = round(raw_nx, 5)
                            norm_y = round(raw_ny, 5)
                            st_x = round(float(t.get("x", 0.0)), 4)
                            st_y = round(float(t.get("y", 0.0)), 4)
                            mm_x = round(float(t.get("mm_x", raw_nx * self.disp_w_mm)), 1)
                            mm_y = round(float(t.get("mm_y", raw_ny * self.disp_h_mm)), 1)
                            scr_x = int(round(raw_nx * max(1, self.screen_width - 1)))
                            scr_y = int(round(raw_ny * max(1, self.screen_height - 1)))
                            canvas_x = self.touch_offset_x + scr_x
                            canvas_y = self.touch_offset_y + scr_y
                            if self.sub_region_enabled:
                                cnx_f = (self.touch_offset_x + raw_nx * max(1, self.screen_width - 1)) / max(1, self.canvas_width - 1)
                                cny_f = (self.touch_offset_y + raw_ny * max(1, self.screen_height - 1)) / max(1, self.canvas_height - 1)
                                canvas_norm_x = round(max(0.0, min(1.0, cnx_f)), 5)
                                canvas_norm_y = round(max(0.0, min(1.0, cny_f)), 5)
                            else:
                                canvas_norm_x = norm_x
                                canvas_norm_y = norm_y
                            active_touches.append({
                                "id": int(t.get("id", 0)),
                                "logical_id": int(t.get("logical_id", max(1, int(t.get("id", 1))))),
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
                                "confidence": round(float(t.get("confidence", 1.0)), 2),
                                "state": t_state,
                            })
                    else:
                        if getattr(t, "state", "ACTIVE") in ("CONFIRMING", "ACTIVE", "PREDICTED"):
                            active_touches.append(self._build_touch_record_from_track(t))

                if udp_fmt in ("BINARY", "LSTP"):
                    raw_bytes = self._pack_lstp_binary(
                        active_touches,
                        fps=float(state.get("fps", getattr(self.config, "udp_rate_hz", 120))),
                        sensor_hz=float(state.get("speed_hz", 10.0)),
                    )
                else:
                    seq = self._next_seq()
                    payload = {
                        "type": "touches",
                        "seq": seq,
                        "time": round(float(state.get("time", now)), 4),
                        "fps": round(float(state.get("fps", getattr(self.config, "udp_rate_hz", 120))), 1),
                        "sensor_hz": round(float(state.get("speed_hz", 10.0)), 2),
                        "track_count": len(active_touches),
                        "touches": active_touches,
                        "canvas": {
                            "width": self.canvas_width,
                            "height": self.canvas_height,
                            "touch_offset_x": self.touch_offset_x,
                            "touch_offset_y": self.touch_offset_y,
                            "sub_region_enabled": self.sub_region_enabled,
                        },
                    }
                    raw_bytes = json.dumps(payload, separators=(",", ":")).encode("utf-8")

                udp_sock.sendto(raw_bytes, (udp_host, udp_port))
                self.udp_packets_sent += 1
            except Exception as e:
                self.last_udp_error = str(e)

    def close(self):
        with self._lock:
            self._close_udp_socket()

    def __del__(self):
        try:
            self.close()
        except Exception:
            pass
