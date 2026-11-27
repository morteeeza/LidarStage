"""
LidarStage - High-Speed Single-Port UDP Receiver for TouchDesigner (DAT Callbacks)
Attach this script to the Callback DAT linked to a `udpIn` DAT set to:
  - Network Address: 127.0.0.1 (or All Interfaces)
  - Port: 9000 (matching LidarStage Outputs -> UDP Destination Port)
  - Format / Active: On
Auto-detects both LSTP Binary v1 (32B header + 80B/touch, recommended for 120/240 Hz)
and compact JSON payloads. Writes rows cleanly into an adjacent Table DAT named `lidar_touches`
for zero-overhead Table -> CHOP or GPU Instancing pipelines.
"""

import json
import struct

LSTP_HDR = struct.Struct("<4sBBHIQHHHHhh")
LSTP_TOUCH = struct.Struct("<IHBBffffffffffffffiiii")
STATE_NAMES = ("NEW", "CONFIRMING", "ACTIVE", "PREDICTED", "LOST", "ENDED")
EVENT_NAMES = ("", "touch_down", "touch_move", "touch_up", "enter", "exit", "trigger")

COLUMNS = [
    "id", "logical_id", "state", "event_type",
    "norm_x", "norm_y", "canvas_norm_x", "canvas_norm_y",
    "stage_x", "stage_y", "mm_x", "mm_y",
    "vx", "vy", "speed", "confidence", "dwell_sec", "radius_m",
    "screen_x", "screen_y", "canvas_x", "canvas_y",
]


def _get_or_create_table():
    tbl = op("lidar_touches")
    if tbl is None:
        return None
    if tbl.numRows == 0:
        tbl.appendRow(COLUMNS)
    return tbl


def _write_rows(tbl, rows, seq, fps, sensor_hz):
    tbl.clear()
    tbl.appendRow(COLUMNS)
    for r in rows:
        tbl.appendRow(r)
    meta = op("lidar_meta")
    if meta is not None:
        meta.clear()
        meta.appendRow(["key", "value"])
        meta.appendRow(["seq", seq])
        meta.appendRow(["fps", round(fps, 1)])
        meta.appendRow(["sensor_hz", round(sensor_hz, 1)])
        meta.appendRow(["touch_count", len(rows)])


def onReceive(dat, rowIndex, message, bytes, peer):
    tbl = _get_or_create_table()
    if tbl is None or not bytes:
        return

    # 1. Binary LSTP v1 fast path
    if len(bytes) >= LSTP_HDR.size and bytes[:4] == b"LSTP":
        magic, ver, flags, count, seq, ts_us, fps_x10, sens_x10, cw, ch, ox, oy = LSTP_HDR.unpack_from(bytes, 0)
        rows = []
        off = LSTP_HDR.size
        max_recs = min(count, (len(bytes) - LSTP_HDR.size) // LSTP_TOUCH.size)
        for _ in range(max_recs):
            rec = LSTP_TOUCH.unpack_from(bytes, off)
            off += LSTP_TOUCH.size
            tid, lid, st, ev = rec[0], rec[1], rec[2], rec[3]
            if st == 5 or ev == 3:
                continue  # Ignore ended/touch_up cleanup records in active table
            st_s = STATE_NAMES[st] if st < len(STATE_NAMES) else "ACTIVE"
            ev_s = EVENT_NAMES[ev] if ev < len(EVENT_NAMES) else "touch_move"
            rows.append([
                tid, lid, st_s, ev_s,
                round(rec[4], 4), round(rec[5], 4), round(rec[6], 4), round(rec[7], 4),
                round(rec[8], 4), round(rec[9], 4), round(rec[10], 1), round(rec[11], 1),
                round(rec[12], 3), round(rec[13], 3), round(rec[14], 3), round(rec[15], 2),
                round(rec[16], 2), round(rec[17], 3),
                rec[18], rec[19], rec[20], rec[21],
            ])
        _write_rows(tbl, rows, seq, fps_x10 * 0.1, sens_x10 * 0.1)
        return

    # 2. Compact JSON path
    try:
        payload = json.loads(message)
    except Exception:
        return
    if payload.get("type") != "touches":
        return

    rows = []
    for t in payload.get("touches", []):
        rows.append([
            t.get("id", 0), t.get("logical_id", 1), t.get("state", "ACTIVE"), "touch_move",
            t.get("norm_x", 0.5), t.get("norm_y", 0.5),
            t.get("canvas_norm_x", t.get("norm_x", 0.5)), t.get("canvas_norm_y", t.get("norm_y", 0.5)),
            t.get("stage_x", 0.0), t.get("stage_y", 0.0),
            t.get("mm_x", 0.0), t.get("mm_y", 0.0),
            t.get("vx", 0.0), t.get("vy", 0.0), t.get("speed", 0.0),
            t.get("confidence", 1.0), t.get("dwell_sec", 0.0), t.get("radius_m", 0.05),
            t.get("screen_x", 0), t.get("screen_y", 0),
            t.get("canvas_x", 0), t.get("canvas_y", 0),
        ])
    _write_rows(tbl, rows, payload.get("seq", 0), float(payload.get("fps", 0.0)), float(payload.get("sensor_hz", 0.0)))
