"""
LidarStage - Recording & Replay Engine
Records raw packets and decoded point cloud frames. Replays sessions deterministically
with speed scaling, timeline scrubbing, seeking, and looping.
"""

from dataclasses import dataclass, asdict
import json
import os
import threading
import time
from typing import List, Optional, Callable, Dict, Any


@dataclass
class RecordedFrame:
    timestamp_s: float
    points: List[dict]  # {"angle": float, "dist": int, "intensity": int}
    speed_hz: float


class SessionRecorder:
    def __init__(self, record_dir: str = "recordings"):
        self.record_dir = record_dir
        os.makedirs(self.record_dir, exist_ok=True)
        self.is_recording = False
        self._raw_file = None
        self._json_file = None
        self.current_filename = ""
        self.frame_count = 0
        self.start_time = 0.0

    def start(self, name_prefix: str = "capture") -> str:
        if self.is_recording:
            return self.current_filename
        timestamp_str = time.strftime("%Y%m%d_%H%M%S")
        self.current_filename = f"{name_prefix}_{timestamp_str}.ldf"
        file_path = os.path.join(self.record_dir, self.current_filename)
        self._json_file = open(file_path, "w", encoding="utf-8")
        self.is_recording = True
        self.frame_count = 0
        self.start_time = time.time()
        return self.current_filename

    def record_frame(self, points: list, speed_hz: float):
        if not self.is_recording or not self._json_file:
            return
        frame_data = {
            "t": round(time.time() - self.start_time, 4),
            "hz": round(speed_hz, 2),
            "pts": [{"a": round(p.angle, 1), "d": p.distance, "i": p.intensity} for p in points]
        }
        self._json_file.write(json.dumps(frame_data) + "\n")
        self.frame_count += 1

    def stop(self) -> dict:
        if not self.is_recording:
            return {}
        self.is_recording = False
        duration = time.time() - self.start_time
        if self._json_file:
            self._json_file.close()
            self._json_file = None
        return {
            "filename": self.current_filename,
            "frames": self.frame_count,
            "duration_sec": round(duration, 2)
        }


class ReplayEngine:
    def __init__(self, on_frame: Callable[[list, float], None]):
        self.on_frame = on_frame
        self.frames: List[dict] = []
        self.is_playing = False
        self.is_paused = False
        self.loop = True
        self.speed_multiplier = 1.0
        self.current_index = 0
        self._thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self.loaded_filename = ""

    def load_recording(self, file_path: str) -> bool:
        if not os.path.exists(file_path):
            return False
        loaded = []
        try:
            with open(file_path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line:
                        loaded.append(json.loads(line))
            self.frames = loaded
            self.current_index = 0
            self.loaded_filename = os.path.basename(file_path)
            return True
        except Exception as e:
            print(f"[Replay] Failed to load {file_path}: {e}")
            return False

    def play(self):
        if not self.frames:
            return
        self.is_playing = True
        self.is_paused = False
        self._stop_event.clear()
        if self._thread is None or not self._thread.is_alive():
            self._thread = threading.Thread(target=self._replay_loop, name="ReplayThread", daemon=True)
            self._thread.start()

    def pause(self):
        self.is_paused = True

    def resume(self):
        self.is_paused = False

    def stop(self):
        self.is_playing = False
        self.is_paused = False
        self._stop_event.set()
        self.current_index = 0

    def seek_percent(self, pct: float):
        if not self.frames:
            return
        pct = max(0.0, min(1.0, pct))
        self.current_index = int(pct * (len(self.frames) - 1))

    def set_speed(self, speed: float):
        self.speed_multiplier = max(0.1, min(5.0, speed))

    def _replay_loop(self):
        from backend.protocol import RawPoint
        while self.is_playing and not self._stop_event.is_set():
            if self.is_paused:
                time.sleep(0.05)
                continue

            if self.current_index >= len(self.frames):
                if self.loop:
                    self.current_index = 0
                else:
                    self.is_playing = False
                    break

            frame_data = self.frames[self.current_index]
            speed_hz = frame_data.get("hz", 10.0)
            now_ns = time.perf_counter_ns()

            # Reconstruct RawPoint objects
            pts = []
            for p in frame_data.get("pts", []):
                pts.append(RawPoint(
                    angle=p.get("a", 0.0),
                    distance=p.get("d", 0),
                    intensity=p.get("i", 0),
                    timestamp_ns=now_ns,
                    is_valid=p.get("d", 0) > 0
                ))

            t_start = time.perf_counter()
            self.on_frame(pts, speed_hz)
            self.current_index += 1

            # Dynamic delay between frames based on recorded timestamps or scan frequency
            if self.current_index < len(self.frames) and "t" in self.frames[self.current_index] and "t" in frame_data:
                dt_rec = float(self.frames[self.current_index]["t"]) - float(frame_data["t"])
                target_delay = (dt_rec / self.speed_multiplier) if 0.0005 <= dt_rec <= 5.0 else ((1.0 / max(1.0, speed_hz)) / self.speed_multiplier)
            else:
                target_delay = (1.0 / max(1.0, speed_hz)) / self.speed_multiplier

            # Subtract callback processing duration to prevent timing drift
            elapsed = time.perf_counter() - t_start
            sleep_time = max(0.0005, target_delay - elapsed)
            time.sleep(sleep_time)

    def get_state(self) -> dict:
        total = len(self.frames)
        pct = (self.current_index / total) if total > 0 else 0.0
        is_loaded = total > 0 and bool(self.loaded_filename)
        return {
            "is_loaded": is_loaded,
            "filename": self.loaded_filename or "",
            "loaded_file": self.loaded_filename or "",
            "total_frames": total,
            "current_frame": self.current_index,
            "progress": round(pct, 4),
            "progress_percent": round(pct * 100, 1),
            "is_playing": self.is_playing,
            "is_paused": self.is_paused,
            "loop": self.loop,
            "speed": self.speed_multiplier
        }
