#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Strain Graph — tải file .osu của một difficulty, parse hit objects và tính
biểu đồ strain ước lượng (Aim vs Speed) để hiển thị preview trong GUI.

Đây là ƯỚC LƯỢNG dựa trên mật độ note + quãng nhảy (không phải thuật toán pp
chính xác của osu!), đủ dùng để nhìn nhịp độ và điểm căng của map trước khi tải.
"""

import urllib.request

OSU_FILE_ENDPOINTS = [
    "https://osu.direct/api/osu/{id}",
    "https://catboy.best/osu/{id}",
]

TYPE_CIRCLE = 1
TYPE_SLIDER = 2
TYPE_SPINNER = 8
TYPE_HOLD = 128


def fetch_osu_file(beatmap_id, timeout=8):
    """Tải file .osu của beatmap từ các mirror. Trả về text, raise nếu tất cả lỗi."""
    last_err = ""
    for endpoint in OSU_FILE_ENDPOINTS:
        try:
            url = endpoint.format(id=beatmap_id)
            req = urllib.request.Request(
                url, headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"}
            )
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read().decode("utf-8", errors="ignore")
        except Exception as e:
            last_err = str(e)
    raise RuntimeError(f"Không tải được file .osu ({last_err})")


def parse_hit_objects(osu_text):
    """
    Parse section [HitObjects].
    Trả về list [(time_ms, x, y, type_mask)] theo thứ tự thời gian.
    """
    objects = []
    section = None
    for line in osu_text.splitlines():
        line = line.strip()
        if not line or line.startswith("//"):
            continue
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1].strip()
            continue
        if section != "HitObjects":
            continue
        parts = line.split(",")
        if len(parts) < 4:
            continue
        try:
            x = int(float(parts[0]))
            y = int(float(parts[1]))
            t = int(float(parts[2]))
            tmask = int(parts[3])
        except ValueError:
            continue
        objects.append((t, x, y, tmask))
    objects.sort(key=lambda o: o[0])
    return objects


def _percentile95(values):
    if not values:
        return 0.0
    s = sorted(values)
    return s[int(len(s) * 0.95)]


def compute_strain(objects, bucket_ms=500.0):
    """
    Tính strain ước lượng theo bucket thời gian (mặc định 0.5s):

    - Speed: mật độ note (circle = 1.0, slider head = 0.5, spinner/bỏ qua).
    - Aim: tổng quãng di chuyển giữa các object liên tiếp (chuẩn hoá /80 px),
      circle - circle tính đầy đủ, slider head tính 0.5.

    Trả về dict: {"duration_s", "aim", "speed", "notes"} với aim/speed
    đã chuẩn hoá 0..1 (chia theo p95) và làm mượt moving-average.
    """
    notes = [o for o in objects if o[3] & (TYPE_CIRCLE | TYPE_SLIDER)]
    if not notes:
        return {"duration_s": 0.0, "aim": [], "speed": [], "notes": 0}

    first_t, last_t = notes[0][0], notes[-1][0]
    duration_ms = max(last_t - first_t, bucket_ms)
    nbuckets = int(duration_ms / bucket_ms) + 1

    speed = [0.0] * nbuckets
    aim = [0.0] * nbuckets

    prev = None
    for t, x, y, tmask in notes:
        idx = min(int((t - first_t) / bucket_ms), nbuckets - 1)
        weight = 1.0 if tmask & TYPE_CIRCLE else 0.5
        speed[idx] += weight

        if prev is not None:
            dist = ((x - prev[1]) ** 2 + (y - prev[2]) ** 2) ** 0.5
            aim[idx] += weight * (dist / 80.0)
        prev = (t, x, y)

    def smooth(series):
        out = []
        for i in range(len(series)):
            lo = max(0, i - 1)
            hi = min(len(series), i + 2)
            out.append(sum(series[lo:hi]) / (hi - lo))
        return out

    aim = smooth(aim)
    speed = smooth(speed)

    aim_p95 = _percentile95(aim)
    speed_p95 = _percentile95(speed)

    aim = [min(v / aim_p95, 1.0) if aim_p95 > 0 else 0.0 for v in aim]
    speed = [min(v / speed_p95, 1.0) if speed_p95 > 0 else 0.0 for v in speed]

    return {
        "duration_s": round(duration_ms / 1000.0, 1),
        "aim": aim,
        "speed": speed,
        "notes": len(notes),
        "bucket_ms": bucket_ms,
    }


def get_strain_data(beatmap_id):
    """Tải .osu + trả về strain data đầy đủ cho 1 beatmap difficulty."""
    text = fetch_osu_file(beatmap_id)
    objects = parse_hit_objects(text)
    if not objects:
        raise RuntimeError("File .osu không có hit objects để phân tích")
    data = compute_strain(objects)
    data["beatmap_id"] = beatmap_id
    return data
