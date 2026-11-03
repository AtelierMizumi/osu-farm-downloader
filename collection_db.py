#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
Đọc / ghi file nhị phân collection.db của osu! stable.

Định dạng (osu! stable file format):
    Int32  version
    Int32  số lượng collections
    Mỗi collection:
        String  tên collection   (0x0b + ULEB128 độ dài + UTF-8 bytes)
        Int32   số beatmap hash
        Mỗi beatmap: String MD5 hash (32 ký tự hex)

LƯU Ý QUAN TRỌNG: osu! stable chỉ đọc collection.db lúc khởi động game và
GHI ĐÈ file này khi thoát. Vì vậy phải cập nhật collection khi osu! đang ĐÓNG,
nếu không dữ liệu sẽ bị game ghi đè mất.
"""

import hashlib
import os
import shutil
import struct
import subprocess
import zipfile

# Version hiện tại mà osu! stable trên máy người dùng ghi ra (20260711).
# Khi đọc được file có sẵn thì luôn giữ nguyên version cũ để an toàn.
DEFAULT_COLLECTION_VERSION = 20260711


# ----------------- Binary primitives (osu! string: 0x0b + ULEB128 + UTF-8) -----------------

def _write_uleb128(buf, value):
    while True:
        byte = value & 0x7F
        value >>= 7
        if value:
            buf.append(byte | 0x80)
        else:
            buf.append(byte)
            break


def _write_string(buf, text):
    data = (text or "").encode("utf-8")
    buf.append(0x0B)
    _write_uleb128(buf, len(data))
    buf.extend(data)


def _read_uleb128(f):
    result = 0
    shift = 0
    while True:
        b = f.read(1)
        if not b:
            raise EOFError("Hết dữ liệu giữa chừng khi đọc ULEB128")
        b = b[0]
        result |= (b & 0x7F) << shift
        if not (b & 0x80):
            return result
        shift += 7


def _read_string(f):
    prefix = f.read(1)
    if not prefix or prefix == b"\x00":
        return ""
    if prefix != b"\x0b":
        raise ValueError("Định dạng collection.db không hợp lệ (thiếu prefix 0x0b)")
    length = _read_uleb128(f)
    return f.read(length).decode("utf-8", errors="ignore")


def _read_int32(f):
    data = f.read(4)
    if len(data) != 4:
        raise EOFError("Hết dữ liệu giữa chừng khi đọc Int32")
    return struct.unpack("<i", data)[0]


# ----------------- Đường dẫn -----------------

def get_collection_db_path(songs_path):
    """
    Trả về đường dẫn collection.db: nằm ở thư mục gốc osu! (thư mục CHA của Songs).
    Trả về None nếu không xác định được.
    """
    if not songs_path:
        return None
    songs_abs = os.path.abspath(songs_path)
    osu_root = os.path.dirname(songs_abs)
    if not osu_root or osu_root == os.path.sep:
        return None
    return os.path.join(osu_root, "collection.db")


# ----------------- Đọc / ghi -----------------

def read_collections(db_path):
    """
    Đọc toàn bộ collections từ collection.db.
    Trả về (version, [(tên_collection, [md5_hash, ...]), ...]).
    Nếu file không tồn tại hoặc rỗng: (DEFAULT_COLLECTION_VERSION, []).
    """
    if not db_path or not os.path.isfile(db_path) or os.path.getsize(db_path) < 8:
        return DEFAULT_COLLECTION_VERSION, []

    collections = []
    with open(db_path, "rb") as f:
        version = _read_int32(f)
        count = _read_int32(f)
        for _ in range(count):
            name = _read_string(f)
            n_hashes = _read_int32(f)
            hashes = []
            for _ in range(n_hashes):
                h = _read_string(f).strip()
                if h:
                    hashes.append(h)
            collections.append((name, hashes))
    return version, collections


def write_collections(db_path, collections, version=None):
    """
    Ghi lại toàn bộ collections vào collection.db (atomic write, có backup trước khi ghi).
    Nếu version=None thì giữ nguyên version của file cũ (nếu đọc được).
    """
    if version is None:
        try:
            version, _ = read_collections(db_path)
        except Exception:
            version = DEFAULT_COLLECTION_VERSION

    buf = bytearray()
    buf.extend(struct.pack("<i", version))
    buf.extend(struct.pack("<i", len(collections)))
    for name, hashes in collections:
        _write_string(buf, name)
        buf.extend(struct.pack("<i", len(hashes)))
        for h in hashes:
            _write_string(buf, h)

    # Backup file cũ trước khi ghi (1 bản duy nhất, luôn là trạng thái gần nhất còn tốt)
    if os.path.isfile(db_path):
        try:
            shutil.copy2(db_path, db_path + ".bak")
        except Exception:
            pass

    tmp_path = db_path + ".tmp-farm-downloader"
    os.makedirs(os.path.dirname(db_path) or ".", exist_ok=True)
    with open(tmp_path, "wb") as f:
        f.write(bytes(buf))
    os.replace(tmp_path, db_path)


def is_osu_running():
    """Kiểm tra osu!.exe có đang chạy không (qua pgrep). osu! đang chạy sẽ ghi đè collection.db khi thoát."""
    try:
        r = subprocess.run(
            ["pgrep", "-f", "osu!.exe"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=5,
        )
        return r.returncode == 0
    except Exception:
        return False


# ----------------- Trích MD5 hash từ file .osz -----------------

def _parse_beatmap_id(osu_text):
    for line in osu_text.splitlines():
        line = line.strip()
        if line.startswith("BeatmapID:"):
            try:
                return int(line.split(":", 1)[1].strip())
            except ValueError:
                return None
    return None


def extract_osz_hashes(osz_path):
    """
    Mở file .osz (định dạng zip) và tính MD5 của từng file .osu bên trong.
    MD5 này chính là hash mà osu! dùng để ánh xạ beatmap trong collection.db.
    Trả về dict {beatmap_id: md5_hex}.
    """
    hashes = {}
    with zipfile.ZipFile(osz_path, "r") as zf:
        for member in zf.namelist():
            if not member.lower().endswith(".osu"):
                continue
            try:
                raw = zf.read(member)
            except Exception:
                continue
            md5_hex = hashlib.md5(raw).hexdigest()
            beatmap_id = _parse_beatmap_id(raw.decode("utf-8", errors="ignore"))
            if beatmap_id:
                hashes[beatmap_id] = md5_hex
    return hashes


# ----------------- API chính: thêm map tải về vào 1 collection -----------------

def add_sets_to_collection(db_path, collection_name, osz_paths):
    """
    Thêm tất cả MD5 hash của các file .osz vào collection tên `collection_name`.
    Các collection khác được giữ nguyên. Hash trùng lặp sẽ bị bỏ qua.

    Trả về dict thống kê:
        added: số hash MỚI được thêm vào collection
        total: tổng số hash trong collection sau khi cập nhật
        osz_ok: số file .osz đọc hash thành công
        osz_fail: số file .osz lỗi
    """
    new_hashes = set()
    osz_ok = 0
    osz_fail = 0

    for path in osz_paths:
        if not path or not os.path.isfile(path):
            osz_fail += 1
            continue
        try:
            hashes = extract_osz_hashes(path)
            if hashes:
                osz_ok += 1
                new_hashes.update(hashes.values())
            else:
                osz_fail += 1
        except Exception:
            osz_fail += 1

    try:
        version, collections = read_collections(db_path)
    except Exception:
        version, collections = DEFAULT_COLLECTION_VERSION, []

    result_collections = []
    old_count = 0
    total = 0
    for name, hashes in collections:
        if name == collection_name:
            old_count = len(hashes)
            merged_hashes = list(dict.fromkeys(hashes + sorted(new_hashes)))
            result_collections.append((name, merged_hashes))
            total = len(merged_hashes)
        else:
            result_collections.append((name, hashes))
    if not old_count and new_hashes:
        # Collection chưa tồn tại và có hash mới → tạo mới
        result_collections.append((collection_name, sorted(new_hashes)))
        total = len(new_hashes)

    write_collections(db_path, result_collections, version)
    return {
        "added": max(total - old_count, 0),
        "total": total,
        "osz_ok": osz_ok,
        "osz_fail": osz_fail,
    }
