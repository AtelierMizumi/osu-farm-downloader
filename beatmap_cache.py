#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Offline Beatmap Cache (SQLite) — lưu metadata beatmap đã quét vào
~/.cache/osu-farm-downloader/beatmaps.db để cho phép tìm kiếm / lọc tức thì
(không cần mạng) dưới 0.1s.

Dữ liệu được nạp tự động mỗi khi quét online (map_finder.find_ranked_farm_maps).
Với mỗi diff, cache lưu sẵn 3 biến thể mod (NM / DT / HR) gồm: Star Rating,
AR, BPM, Hit Length và Farm Score — để truy vấn không phải tính toán lại.
"""

import json
import os
import sqlite3
import time

CACHE_DIR = os.path.join(
    os.environ.get("XDG_CACHE_HOME", os.path.expanduser("~/.cache")),
    "osu-farm-downloader",
)
CACHE_FILE = os.path.join(CACHE_DIR, "beatmaps.db")

SR_MULTIPLIER = {"NM": None, "DT": 1.38, "HR": 1.08}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS sets (
    set_id        INTEGER PRIMARY KEY,
    title         TEXT,
    artist        TEXT,
    creator       TEXT,
    favs          INTEGER,
    status_id     INTEGER,
    searchable    TEXT,
    preview_audio TEXT,
    last_seen     INTEGER
);
CREATE TABLE IF NOT EXISTS diffs (
    beatmap_id    INTEGER PRIMARY KEY,
    set_id        INTEGER,
    name          TEXT,
    sr            REAL, sr_dt REAL, sr_hr REAL,
    ar            REAL, ar_dt REAL, ar_hr REAL,
    cs            REAL,
    bpm           REAL, bpm_dt REAL,
    hit_length    INTEGER, hit_length_dt INTEGER,
    playcount     INTEGER,
    passcount     INTEGER,
    farm_nm       REAL, farm_dt REAL, farm_hr REAL,
    tags_nm       TEXT, tags_dt TEXT, tags_hr TEXT
);
CREATE INDEX IF NOT EXISTS idx_diffs_set   ON diffs(set_id);
CREATE INDEX IF NOT EXISTS idx_diffs_sr    ON diffs(sr);
CREATE INDEX IF NOT EXISTS idx_diffs_sr_dt ON diffs(sr_dt);
CREATE INDEX IF NOT EXISTS idx_diffs_sr_hr ON diffs(sr_hr);
CREATE INDEX IF NOT EXISTS idx_sets_search ON sets(searchable);
CREATE INDEX IF NOT EXISTS idx_sets_status ON sets(status_id);
"""


def _connect():
    os.makedirs(CACHE_DIR, exist_ok=True)
    conn = sqlite3.connect(CACHE_FILE)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.executescript(_SCHEMA)
    return conn


# ----------------- Ghi cache (được map_finder gọi sau mỗi đợt quét) -----------------

def _diff_variants(diff, set_info):
    """
    Tính 3 biến thể mod (NM / DT / HR) cho một diff, dùng chính các hàm
    chấm điểm của map_finder để đảm bảo kết quả cache khớp kết quả quét online.
    Trả về dict các cột cho bảng diffs.
    """
    from map_finder import calculate_objective_farm_score, calculate_dt_ar

    raw_sr = float(diff.get("DifficultyRating", 0) or 0)
    raw_ar = float(diff.get("AR", 9.0) or 9.0)
    raw_bpm = float(diff.get("BPM", 180) or 180)
    raw_len = int(diff.get("HitLength", 90) or 90)
    cs = float(diff.get("CS", 4.0) or 4.0)
    playcount = int(diff.get("Playcount", 0) or 0)
    passcount = int(diff.get("Passcount", 0) or 0)

    variants = {}
    for mod in ("NM", "DT", "HR"):
        sr, ar, bpm, length = raw_sr, raw_ar, raw_bpm, raw_len
        if mod == "DT":
            sr = raw_sr * SR_MULTIPLIER["DT"]
            ar = calculate_dt_ar(raw_ar)
            bpm = round(raw_bpm * 1.5, 1)
            length = int(raw_len / 1.5)
        elif mod == "HR":
            sr = raw_sr * SR_MULTIPLIER["HR"]
            ar = min(round(raw_ar * 1.4, 1), 10.0)

        d = {
            "CS": cs, "AR": ar, "HitLength": length, "Playcount": playcount,
            "Passcount": passcount, "DifficultyRating": sr,
        }
        score, tags = calculate_objective_farm_score(d, set_info)
        variants[mod] = {
            "sr": round(sr, 2), "ar": ar, "bpm": bpm, "hit_length": length,
            "farm": score, "tags": json.dumps(tags, ensure_ascii=False),
        }

    return {
        "beatmap_id": diff.get("BeatmapID"),
        "name": diff.get("DiffName") or "",
        "cs": cs, "playcount": playcount, "passcount": passcount,
        "sr": variants["NM"]["sr"], "ar": variants["NM"]["ar"],
        "bpm": raw_bpm, "hit_length": raw_len,
        "sr_dt": variants["DT"]["sr"], "ar_dt": variants["DT"]["ar"],
        "bpm_dt": variants["DT"]["bpm"], "hit_length_dt": variants["DT"]["hit_length"],
        "sr_hr": variants["HR"]["sr"], "ar_hr": variants["HR"]["ar"],
        "farm_nm": variants["NM"]["farm"], "farm_dt": variants["DT"]["farm"],
        "farm_hr": variants["HR"]["farm"],
        "tags_nm": variants["NM"]["tags"], "tags_dt": variants["DT"]["tags"],
        "tags_hr": variants["HR"]["tags"],
    }


def upsert_sets(api_sets):
    """
    Nạp metadata beatmapsets (dạng JSON thô trả về từ API Cheesegull/osu.direct)
    vào cache. Chỉ osu!standard (mode 0). Ghi theo transaction từng đợt.
    """
    if not api_sets:
        return 0

    now = int(time.time())
    conn = _connect()
    try:
        with conn:
            for s in api_sets:
                sid = s.get("SetID")
                if not sid:
                    continue

                osu_diffs = [b for b in s.get("ChildrenBeatmaps", []) if b.get("Mode", 0) == 0]
                variant_rows = []
                for b in osu_diffs:
                    if not b.get("BeatmapID"):
                        continue
                    try:
                        variant_rows.append(_diff_variants(b, s))
                    except Exception:
                        continue

                searchable = " ".join(
                    str(s.get(k) or "").lower()
                    for k in ("Artist", "Title", "Creator", "ArtistUnicode", "TitleUnicode")
                ).strip()

                conn.execute(
                    """INSERT OR REPLACE INTO sets
                       (set_id, title, artist, creator, favs, status_id, searchable,
                        preview_audio, last_seen)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        sid, s.get("Title") or "", s.get("Artist") or "",
                        s.get("Creator") or "", int(s.get("Favourites", 0) or 0),
                        int(s.get("RankedStatus", 1) or 1), searchable,
                        f"https://b.ppy.sh/preview/{sid}.mp3", now,
                    ),
                )
                conn.execute("DELETE FROM diffs WHERE set_id = ?", (sid,))
                for v in variant_rows:
                    conn.execute(
                        """INSERT OR REPLACE INTO diffs
                           (beatmap_id, set_id, name, sr, sr_dt, sr_hr,
                            ar, ar_dt, ar_hr, cs, bpm, bpm_dt, hit_length, hit_length_dt,
                            playcount, passcount, farm_nm, farm_dt, farm_hr,
                            tags_nm, tags_dt, tags_hr)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                        (
                            v["beatmap_id"], sid, v["name"],
                            v["sr"], v["sr_dt"], v["sr_hr"],
                            v["ar"], v["ar_dt"], v["ar_hr"], v["cs"],
                            v["bpm"], v["bpm_dt"], v["hit_length"], v["hit_length_dt"],
                            v["playcount"], v["passcount"],
                            v["farm_nm"], v["farm_dt"], v["farm_hr"],
                            v["tags_nm"], v["tags_dt"], v["tags_hr"],
                        ),
                    )
    finally:
        conn.close()
    return len(api_sets)


# ----------------- Đọc cache (tìm kiếm offline) -----------------

def search_cached(min_sr=6.5, max_sr=7.65, mod="NM", status_filter="ranked",
                  sort_by="farm_score", keyword=None, limit=30, already_installed_ids=None):
    """
    Tìm kiếm trong cache offline, trả về danh sách dict cùng định dạng với
    map_finder.find_ranked_farm_maps để GUI/CLI dùng lại không cần đổi gì.
    """
    from map_finder import STATUS_PRESETS

    preset = STATUS_PRESETS.get(status_filter, STATUS_PRESETS["ranked"])
    allowed = preset["values"]

    sr_col = {"NM": "d.sr", "DT": "d.sr_dt", "HR": "d.sr_hr"}[mod]
    farm_col = {"NM": "d.farm_nm", "DT": "d.farm_dt", "HR": "d.farm_hr"}[mod]

    where = [f"{sr_col} BETWEEN ? AND ?"]
    params = [float(min_sr), float(max_sr)]

    if allowed is not None:
        where.append(f"s.status_id IN ({','.join('?' * len(allowed))})")
        params.extend(allowed)

    kw = (keyword or "").strip().lower()
    if kw:
        escaped = kw.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        where.append("s.searchable LIKE ? ESCAPE '\\'")
        params.append(f"%{escaped}%")

    installed = already_installed_ids or set()

    order_expr = {
        "farm_score": "best_farm DESC, total_plays DESC",
        "plays": "total_plays DESC",
        "favs": "s.favs DESC",
        "newest": "s.set_id DESC",
        "sr_asc": "min_sr ASC",
        "sr_desc": "max_sr DESC",
    }.get(sort_by, "best_farm DESC, total_plays DESC")

    query = f"""
        SELECT s.set_id, s.title, s.artist, s.creator, s.favs, s.status_id,
               MIN({sr_col}) AS min_sr, MAX({sr_col}) AS max_sr,
               SUM(CASE WHEN {sr_col} BETWEEN ? AND ? THEN d.playcount ELSE 0 END) AS total_plays,
               MAX(CASE WHEN {sr_col} BETWEEN ? AND ? THEN {farm_col} END) AS best_farm
        FROM sets s
        JOIN diffs d ON d.set_id = s.set_id
        WHERE {' AND '.join(where)}
        GROUP BY s.set_id
        ORDER BY {order_expr}
        LIMIT ?
    """
    # Tham số của SELECT (min/max 2 lần) phải đứng TRƯỚC tham số WHERE
    select_params = [float(min_sr), float(max_sr), float(min_sr), float(max_sr)]
    full_params = select_params + params + [int(limit)]

    conn = _connect()
    try:
        rows = conn.execute(query, full_params).fetchall()
        if not rows:
            return []

        set_ids = [r[0] for r in rows if r[0] not in installed]
        if not set_ids:
            return []

        placeholders = ",".join("?" * len(set_ids))
        diff_rows = conn.execute(
            f"SELECT * FROM diffs WHERE set_id IN ({placeholders})", set_ids
        ).fetchall()
        diff_cols = [c[0] for c in conn.execute("SELECT * FROM diffs LIMIT 0").description]

        diffs_by_set = {}
        for dr in diff_rows:
            d = dict(zip(diff_cols, dr))
            d_sr = d[{"NM": "sr", "DT": "sr_dt", "HR": "sr_hr"}[mod]]
            if not (min_sr <= d_sr <= max_sr):
                continue
            d_farm = d[{"NM": "farm_nm", "DT": "farm_dt", "HR": "farm_hr"}[mod]]
            d_ar = d[{"NM": "ar", "DT": "ar_dt", "HR": "ar_hr"}[mod]]
            d["sr_out"] = d_sr
            d["farm_out"] = d_farm
            d["ar_out"] = d_ar
            d["bpm_out"] = d["bpm_dt"] if mod == "DT" else d["bpm"]
            d["len_out"] = d["hit_length_dt"] if mod == "DT" else d["hit_length"]
            diffs_by_set.setdefault(d["set_id"], []).append(d)
    finally:
        conn.close()

    results = []
    for r in rows:
        sid, title, artist, creator, favs, status_id, min_s, max_s, total_plays, best_farm = r
        if sid in installed:
            continue
        valid = sorted(diffs_by_set.get(sid, []), key=lambda x: x["sr_out"])
        if not valid:
            continue
        best = max(valid, key=lambda x: x["farm_out"])
        results.append({
            "id": sid,
            "title": title,
            "artist": artist,
            "creator": creator,
            "favs": favs,
            "plays": int(total_plays or 0),
            "status_id": status_id,
            "cover_url": f"https://assets.ppy.sh/beatmaps/{sid}/covers/card.jpg",
            "preview_audio": f"https://b.ppy.sh/preview/{sid}.mp3",
            "farm_score": best["farm_out"],
            "best_tags": json.loads(best[f"tags_{mod.lower()}"] or "[]"),
            "valid_diffs": [
                {
                    "id": d["beatmap_id"],
                    "name": d["name"],
                    "sr": d["sr_out"],
                    "raw_sr": d["sr"],
                    "cs": d["cs"],
                    "ar": d["ar_out"],
                    "bpm": d["bpm_out"],
                    "hit_length": d["len_out"],
                    "playcount": d["playcount"],
                    "passcount": d["passcount"],
                    "farm_score": d["farm_out"],
                    "tags": json.loads(d[f"tags_{mod.lower()}"] or "[]"),
                }
                for d in valid
            ],
        })
    return results


def get_stats():
    """Thống kê cache: tổng số beatmapsets, số diffs và lần nạp gần nhất."""
    if not os.path.isfile(CACHE_FILE):
        return {"sets": 0, "diffs": 0, "last_seen": None}
    conn = _connect()
    try:
        sets = conn.execute("SELECT COUNT(*) FROM sets").fetchone()[0]
        diffs = conn.execute("SELECT COUNT(*) FROM diffs").fetchone()[0]
        last = conn.execute("SELECT MAX(last_seen) FROM sets").fetchone()[0]
        return {"sets": sets, "diffs": diffs, "last_seen": last}
    finally:
        conn.close()
