#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
osu! Mirror Beatmap Downloader & Open Farm Filter
Dành riêng cho Linux & osu! stable trên ổ cứng ngoài
Tối ưu cho người chơi: Cao Mi Le (Rank #12k, 9.1k PP, SR 6.5* - 7.7*)
Phiên bản 1.3.0: Auto Collection tuỳ chọn (collection.db), Offline Cache (SQLite)
và Strain Graph preview trong GUI.
"""

import os
import sys
import argparse
import time

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import config
import profile_service
import map_finder
import mirror_downloader
import collection_db
import beatmap_cache

# Màu sắc ANSI cho terminal
C_RESET = "\033[0m"
C_BOLD = "\033[1m"
C_RED = "\033[91m"
C_GREEN = "\033[92m"
C_YELLOW = "\033[93m"
C_BLUE = "\033[94m"
C_MAGENTA = "\033[95m"
C_CYAN = "\033[96m"
C_WHITE = "\033[97m"

def print_banner():
    banner = f"""{C_CYAN}{C_BOLD}
  ___  ____  _   _   __  __ ___ ____  ____   ___  ____  
 / _ \\/ ___|| | | | |  \\/  |_ _|  _ \\|  _ \\ / _ \\|  _ \\ 
| | | \\___ \\| | | | | |\\/| || || |_) | |_) | | | | |_) |
| |_| |___) | |_| | | |  | || ||  _ <|  _ <| |_| |  _ < 
 \\___/|____/ \\___/  |_|  |_|___|_| \\_\\_| \\_\\\\___/|_| \\_\\
    {C_YELLOW}osu! Open Ranked Farm Maps Downloader (Linux & External Drive) v1.3.0{C_RESET}
"""
    print(banner)

def print_profile_card(prof, songs_path, installed_count):
    border = f"{C_BLUE}=" * 66 + C_RESET
    print(border)
    print(f" {C_BOLD}👤 Profile:{C_RESET} {C_GREEN}{prof['username']}{C_RESET} (ID: {prof['id']})")
    print(f" {C_BOLD}🏆 Thứ hạng:{C_RESET} #{prof['global_rank']:,} Global | #{prof['country_rank']} {prof['country_code']}")
    print(f" {C_BOLD}⚡ Performance:{C_RESET} {C_YELLOW}{prof['pp']:,} PP{C_RESET} | Accuracy: {prof['hit_accuracy']}% | Plays: {prof['play_count']:,}")

    nm = prof["recommended"]["nomod_hd"]
    hr = prof["recommended"]["hr_hdhr"]
    dt = prof["recommended"]["dt"]
    print(f" {C_BOLD}🎯 Trình độ đề xuất:{C_RESET}")
    print(f"    • {C_CYAN}Nomod / HD Farm:{C_RESET}  {C_BOLD}{nm['min_sr']}* – {nm['max_sr']}*{C_RESET} (Trọng tâm: ~{nm['target_sr']}* | {nm['pp_range']})")
    print(f"    • {C_CYAN}HR / HDHR Farm:{C_RESET}   {C_BOLD}{hr['min_sr']}* – {hr['max_sr']}*{C_RESET} (Trọng tâm: ~{hr['target_sr']}* | {hr['pp_range']})")
    print(f"    • {C_CYAN}DT / NC Farm:{C_RESET}     {C_BOLD}{dt['min_sr']}* – {dt['max_sr']}*{C_RESET} base SR ({dt['pp_range']})")

    print(f" {C_BOLD}💾 Ổ cứng ngoài / Thư mục Songs:{C_RESET} {C_WHITE}{songs_path}{C_RESET}")
    print(f" {C_BOLD}📦 Số map đã có sẵn:{C_RESET} {C_GREEN}{installed_count:,} sets{C_RESET} (sẽ tự động bỏ qua khi tải)")
    print(border)

def build_collection_name(cfg, max_sr):
    """Dựng tên collection từ template trong config (placeholder {sr}, {username})."""
    template = cfg.get("collection_template", "Farm {sr}* - {username}")
    try:
        return template.format(sr=f"{float(max_sr):.1f}", username=cfg.get("player_username", "osu!player"))
    except Exception:
        return f"Farm {max_sr:.1f}* - osu!player"

def get_collection_name_for(cfg, max_sr):
    """Trả về tên Collection nếu người dùng đã bật Auto Collection trong config, ngược lại None."""
    if not cfg.get("auto_collection", False):
        return None
    return build_collection_name(cfg, max_sr)

def apply_collection(maps_results, songs_path, collection_name):
    """Sau khi tải xong: cập nhật collection.db của osu! (chỉ khi có tên Collection)."""
    ok_paths = [path for (m, ok, msg, path) in maps_results if ok and path and os.path.isfile(path)]

    if not (collection_name and ok_paths):
        return

    db_path = collection_db.get_collection_db_path(songs_path)
    if not db_path:
        print(f"{C_RED}[Collection] Không xác định được thư mục gốc osu! (từ {songs_path}). Bỏ qua.{C_RESET}")
        return

    if collection_db.is_osu_running():
        print(f"{C_YELLOW}[Collection] CẢNH BÁO: osu! đang chạy — osu! sẽ GHI ĐÈ collection.db khi thoát!{C_RESET}")
        print(f"{C_YELLOW}             Hãy thoát game trước khi tool cập nhật collection để không mất dữ liệu.{C_RESET}")
    try:
        stats = collection_db.add_sets_to_collection(db_path, collection_name, ok_paths)
        print(f"{C_GREEN}[Collection] Đã cập nhật '{collection_name}': +{stats['added']} diffs "
              f"(tổng {stats['total']} maps) vào {db_path}{C_RESET}")
        if stats["osz_fail"] > 0:
            print(f"{C_YELLOW}[Collection] {stats['osz_fail']} file .osz không đọc được hash (bỏ qua).{C_RESET}")
        print(f"{C_YELLOW}[Collection] Khởi động lại osu! để thấy Collection mới trong game.{C_RESET}")
    except Exception as e:
        print(f"{C_RED}[Collection] Lỗi cập nhật collection.db: {e}{C_RESET}")

def download_selected_maps_parallel(maps, songs_path, max_workers=4, preferred_mirror="auto", no_video=True,
                                    collection_name=None, confirm=True):
    if not maps:
        print(f"{C_YELLOW}Không có map nào cần tải.{C_RESET}")
        return

    print(f"\n{C_BOLD}Danh sách {len(maps)} beatmapsets sẽ được tải về:{C_RESET}")
    print("-" * 75)
    for i, m in enumerate(maps, 1):
        diffs_preview = ", ".join([f"{d['name']} ({d['sr']}*)" for d in m['valid_diffs'][:3]])
        if len(m['valid_diffs']) > 3:
            diffs_preview += f" (+{len(m['valid_diffs']) - 3} diffs)"
        tags_str = " | ".join(m.get("best_tags", [])[:3])
        print(f" {C_CYAN}{i:2d}.{C_RESET} [{m['id']}] {C_BOLD}{m['artist']} - {m['title']}{C_RESET} by {m['creator']}")
        print(f"     Diffs: {C_GREEN}{diffs_preview}{C_RESET} | Điểm: {C_YELLOW}{m['farm_score']}/100{C_RESET} | {C_MAGENTA}{tags_str}{C_RESET}")
    print("-" * 75)

    ans = "y"
    if confirm:
        try:
            ans = input(f"\n{C_BOLD}Xác nhận tải {len(maps)} mapsets (Song song {max_workers} luồng) vào {songs_path}? (Y/n): {C_RESET}").strip().lower()
        except EOFError:
            ans = "n"
    if ans and ans != 'y':
        print(f"{C_YELLOW}Đã hủy quá trình tải.{C_RESET}")
        return

    print(f"\n{C_GREEN}{C_BOLD}Bắt đầu tải song song {max_workers} luồng (Mirror: {preferred_mirror})...{C_RESET}\n")

    start_total_time = time.time()

    def on_item(idx, m, ok, msg, comp, tot):
        status_icon = f"{C_GREEN}✔{C_RESET}" if ok else f"{C_RED}✘{C_RESET}"
        print(f" [{comp:2d}/{tot:2d}] {status_icon} {m['artist']} - {m['title']} ({msg})")

    results, success, fail, total_bytes = mirror_downloader.download_batch_parallel(
        maps,
        songs_path,
        max_workers=max_workers,
        preferred_mirror=preferred_mirror,
        no_video=no_video,
        item_callback=on_item
    )

    elapsed_total = max(time.time() - start_total_time, 0.1)
    total_mb = total_bytes / (1024 * 1024)

    print("\n" + "=" * 66)
    print(f"{C_BOLD}{C_GREEN}HOÀN TẤT TẢI BEATMAPS SONG SONG!{C_RESET}")
    print(f" • Thành công: {C_GREEN}{success} maps{C_RESET} ({total_mb:.1f} MB trong {elapsed_total:.1f}s - TB: {total_mb/elapsed_total:.2f} MB/s)")
    if fail > 0:
        print(f" • Thất bại: {C_RED}{fail} maps{C_RESET}")
    print(f" • Thư mục: {C_WHITE}{songs_path}{C_RESET}")

    # Sau tải: cập nhật Collection trong osu! (nếu người dùng đã bật)
    apply_collection(results, songs_path, collection_name=collection_name)

    print(f"\n{C_BOLD}{C_YELLOW}💡 HƯỚNG DẪN DÀNH CHO OSU! STABLE TRÊN LINUX:{C_RESET}")
    print(f" 1. Mở osu! stable trên Linux.")
    print(f" 2. Vào màn hình chọn bài hát (Solo / Song Select).")
    print(f" 3. Nhấn {C_BOLD}{C_CYAN}F5{C_RESET} trên bàn phím. osu! sẽ tự động giải nén và nạp các map mới vào game ngay lập tức!")
    print("=" * 66 + "\n")

def interactive_menu():
    print_banner()
    cfg = config.load_config()
    songs_path = cfg.get("songs_path")

    if not songs_path or not os.path.isdir(songs_path):
        print(f"{C_RED}[Cảnh báo] Chưa tìm thấy thư mục osu! Songs trên ổ cứng ngoài!{C_RESET}")
        entered = input("Vui lòng nhập đường dẫn thư mục Songs của osu!: ").strip()
        if os.path.isdir(entered):
            songs_path = os.path.abspath(entered)
            cfg["songs_path"] = songs_path
            config.save_config(cfg)
        else:
            print(f"{C_RED}Đường dẫn không tồn tại. Thoát chương trình.{C_RESET}")
            sys.exit(1)

    installed_ids = config.get_installed_beatmap_ids(songs_path)
    player_name = cfg.get("player_username", "Cao Mi Le")
    print(f"{C_CYAN}Đang kết nối lấy chỉ số người chơi {player_name}...{C_RESET}")
    prof = profile_service.fetch_player_profile(player_name)

    nm_rec = prof["recommended"]["nomod_hd"]
    dt_rec = prof["recommended"]["dt"]
    hr_rec = prof["recommended"]["hr_hdhr"]

    max_threads = cfg.get("concurrent_downloads", 4)
    pref_mirror = cfg.get("preferred_mirror", "auto")
    scan_depth = 20

    while True:
        print_profile_card(prof, songs_path, len(installed_ids))
        print(f"{C_BOLD}CHỌN CHỨC NĂNG TẢI MAP (KHÔNG GIỚI HẠN MAPPER/ARTIST):{C_RESET}")
        print(f" {C_GREEN}[1]{C_RESET} {C_BOLD}Quét Mở Toàn Bộ Kho Map ({nm_rec['min_sr']}* – {nm_rec['max_sr']}* Nomod/HD) [KHUYÊN DÙNG]{C_RESET}")
        print(f" {C_CYAN}[2]{C_RESET} Quét Mở Kho Map DT Farm ({dt_rec['min_sr']}* – {dt_rec['max_sr']}* base -> Speed/Jump)")
        print(f" {C_MAGENTA}[3]{C_RESET} Quét Mở Kho Map HR Farm ({hr_rec['min_sr']}* – {hr_rec['max_sr']}* base -> Precision/Flow)")
        print(f" {C_YELLOW}[4]{C_RESET} Tìm kiếm theo từ khóa tự do (anime, j-pop, tên bài, thể loại...)")
        print(f" {C_WHITE}[5]{C_RESET} Tùy chọn khoảng Star Rating, Tình trạng map & Tiêu chí sắp xếp")
        print(f" {C_BLUE}[6]{C_RESET} Cài đặt nâng cao (Luồng tải: {max_threads} | Quét sâu: {scan_depth} trang | Mirror: {pref_mirror})")
        print(f" {C_WHITE}[7]{C_RESET} Mở giao diện đồ họa Desktop GUI")
        print(f" {C_BOLD}{C_WHITE}[8]{C_RESET} ⚡ Tìm kiếm trong Cache Offline (SQLite, không cần mạng)")
        print(f" {C_RED}[0]{C_RESET} Thoát")

        choice = input(f"\n{C_BOLD}Nhập lựa chọn của bạn (0-8): {C_RESET}").strip()

        if choice == "0":
            print("Tạm biệt! Chúc bạn farm PP vui vẻ!")
            break

        elif choice == "7":
            import gui
            gui.main()
            break

        elif choice == "8":
            cache_stats = beatmap_cache.get_stats()
            if cache_stats["sets"] == 0:
                print(f"{C_YELLOW}Cache Offline còn trống! Hãy quét online (lựa chọn 1-5) một lần để nạp dữ liệu vào cache.{C_RESET}")
                continue
            last_seen = time.strftime("%d/%m/%Y %H:%M", time.localtime(cache_stats["last_seen"])) if cache_stats["last_seen"] else "—"
            print(f"\n{C_CYAN}Cache Offline: {cache_stats['sets']:,} sets / {cache_stats['diffs']:,} diffs (nạp gần nhất: {last_seen}){C_RESET}")
            mod_map = {"1": "NM", "2": "DT", "3": "HR"}
            mod_c = input("Chế độ (1=Nomod/HD, 2=DT, 3=HR, mặc định 1): ").strip()
            mod = mod_map.get(mod_c, "NM")
            sr_rec = {"NM": nm_rec, "DT": dt_rec, "HR": hr_rec}[mod]
            amount_str = input(f"Số lượng map muốn tải (mặc định 25): ").strip()
            amount = int(amount_str) if amount_str.isdigit() else 25
            kw = input("Từ khoá lọc (để trống = tất cả): ").strip() or None

            t0 = time.time()
            maps = beatmap_cache.search_cached(
                min_sr=sr_rec["min_sr"], max_sr=sr_rec["max_sr"], mod=mod,
                status_filter="ranked", sort_by="farm_score", keyword=kw,
                limit=amount, already_installed_ids=installed_ids,
            )
            print(f"{C_GREEN}Tìm thấy {len(maps)} maps trong cache sau {(time.time() - t0) * 1000:.0f} ms (offline).{C_RESET}")
            if maps:
                download_selected_maps_parallel(maps, songs_path, max_workers=max_threads, preferred_mirror=pref_mirror, no_video=True,
                                                collection_name=get_collection_name_for(cfg, sr_rec["max_sr"]))
                installed_ids = config.get_installed_beatmap_ids(songs_path)

        elif choice == "1":
            amount_str = input(f"Nhập số lượng map muốn tải (mặc định 30): ").strip()
            amount = int(amount_str) if amount_str.isdigit() else 30
            print(f"\n{C_CYAN}Đang quét mở toàn diện kho beatmap trong khoảng {nm_rec['min_sr']}* – {nm_rec['max_sr']}*...{C_RESET}")
            maps = map_finder.find_ranked_farm_maps(
                min_sr=nm_rec["min_sr"],
                max_sr=nm_rec["max_sr"],
                limit=amount,
                status_filter="ranked",
                sort_by="farm_score",
                scan_depth=scan_depth,
                already_installed_ids=installed_ids,
                progress_callback=lambda c, t, msg: sys.stdout.write(f"\r{msg} ({c}/{t})")
            )
            print()
            download_selected_maps_parallel(maps, songs_path, max_workers=max_threads, preferred_mirror=pref_mirror, no_video=True,
                                            collection_name=get_collection_name_for(cfg, nm_rec["max_sr"]))
            installed_ids = config.get_installed_beatmap_ids(songs_path)

        elif choice == "2":
            amount_str = input(f"Nhập số lượng map muốn tải (mặc định 25): ").strip()
            amount = int(amount_str) if amount_str.isdigit() else 25
            print(f"\n{C_CYAN}Đang quét mở toàn diện kho map DT trong khoảng {dt_rec['min_sr']}* – {dt_rec['max_sr']}*...{C_RESET}")
            maps = map_finder.find_ranked_farm_maps(
                min_sr=dt_rec["min_sr"],
                max_sr=dt_rec["max_sr"],
                limit=amount,
                mod="DT",
                status_filter="ranked",
                sort_by="farm_score",
                scan_depth=scan_depth,
                already_installed_ids=installed_ids,
                progress_callback=lambda c, t, msg: sys.stdout.write(f"\r{msg} ({c}/{t})")
            )
            print()
            download_selected_maps_parallel(maps, songs_path, max_workers=max_threads, preferred_mirror=pref_mirror, no_video=True,
                                            collection_name=get_collection_name_for(cfg, dt_rec["max_sr"]))
            installed_ids = config.get_installed_beatmap_ids(songs_path)

        elif choice == "3":
            amount_str = input(f"Nhập số lượng map muốn tải (mặc định 25): ").strip()
            amount = int(amount_str) if amount_str.isdigit() else 25
            print(f"\n{C_CYAN}Đang quét mở toàn diện kho map HR trong khoảng {hr_rec['min_sr']}* – {hr_rec['max_sr']}*...{C_RESET}")
            maps = map_finder.find_ranked_farm_maps(
                min_sr=hr_rec["min_sr"],
                max_sr=hr_rec["max_sr"],
                limit=amount,
                mod="HR",
                status_filter="ranked",
                sort_by="farm_score",
                scan_depth=scan_depth,
                already_installed_ids=installed_ids,
                progress_callback=lambda c, t, msg: sys.stdout.write(f"\r{msg} ({c}/{t})")
            )
            print()
            download_selected_maps_parallel(maps, songs_path, max_workers=max_threads, preferred_mirror=pref_mirror, no_video=True,
                                            collection_name=get_collection_name_for(cfg, hr_rec["max_sr"]))
            installed_ids = config.get_installed_beatmap_ids(songs_path)

        elif choice == "4":
            kw = input("Nhập từ khóa tìm kiếm tự do (anime, j-pop, tên bài...): ").strip()
            amount_str = input("Số lượng map muốn tải (mặc định 20): ").strip()
            amount = int(amount_str) if amount_str.isdigit() else 20
            print(f"\n{C_CYAN}Đang tìm kiếm map theo từ khóa '{kw}'...{C_RESET}")
            maps = map_finder.find_ranked_farm_maps(
                min_sr=nm_rec["min_sr"] - 0.5,
                max_sr=nm_rec["max_sr"] + 0.5,
                limit=amount,
                keyword=kw,
                scan_depth=scan_depth,
                already_installed_ids=installed_ids,
                progress_callback=lambda c, t, msg: sys.stdout.write(f"\r{msg} ({c}/{t})")
            )
            print()
            download_selected_maps_parallel(maps, songs_path, max_workers=max_threads, preferred_mirror=pref_mirror, no_video=True,
                                            collection_name=get_collection_name_for(cfg, nm_rec["max_sr"] + 0.5))
            installed_ids = config.get_installed_beatmap_ids(songs_path)

        elif choice == "5":
            try:
                min_sr = float(input(f"Nhập Min Star Rating (ví dụ 6.5): ").strip())
                max_sr = float(input(f"Nhập Max Star Rating (ví dụ 7.8): ").strip())
                print("\nChọn tình trạng map:")
                print(" 1. Ranked (Chính thức, có PP)")
                print(" 2. Tất cả có Leaderboard (Ranked + Loved + Approved)")
                print(" 3. Loved (Cộng đồng yêu thích)")
                print(" 4. Qualified (Thử nghiệm)")
                print(" 5. Tất cả trạng thái")
                st_c = input("Chọn tình trạng (1-5, mặc định 1): ").strip()
                st_map = {"1": "ranked", "2": "leaderboard", "3": "loved", "4": "qualified", "5": "all"}
                st_filter = st_map.get(st_c, "ranked")

                print("\nChọn tiêu chí sắp xếp:")
                print(" 1. Dễ farm & Thoải mái nhất (Smart Farm Score)")
                print(" 2. Nhiều người chơi nhất (Playcount)")
                print(" 3. Được yêu thích nhất (Favourites)")
                print(" 4. Mới nhất (Newest Ranked)")
                so_c = input("Chọn sắp xếp (1-4, mặc định 1): ").strip()
                so_map = {"1": "farm_score", "2": "plays", "3": "favs", "4": "newest"}
                sort_choice = so_map.get(so_c, "farm_score")

                amount_str = input("Số lượng map muốn tải (mặc định 25): ").strip()
                amount = int(amount_str) if amount_str.isdigit() else 25
            except ValueError:
                print(f"{C_RED}Giá trị nhập không hợp lệ.{C_RESET}")
                continue

            print(f"\n{C_CYAN}Đang quét các map trong khoảng {min_sr}* – {max_sr}*...{C_RESET}")
            maps = map_finder.find_ranked_farm_maps(
                min_sr=min_sr,
                max_sr=max_sr,
                limit=amount,
                status_filter=st_filter,
                sort_by=sort_choice,
                scan_depth=scan_depth,
                already_installed_ids=installed_ids,
                progress_callback=lambda c, t, msg: sys.stdout.write(f"\r{msg} ({c}/{t})")
            )
            print()
            download_selected_maps_parallel(maps, songs_path, max_workers=max_threads, preferred_mirror=pref_mirror, no_video=True,
                                            collection_name=get_collection_name_for(cfg, max_sr))
            installed_ids = config.get_installed_beatmap_ids(songs_path)

        elif choice == "6":
            print(f"\n{C_BOLD}CÀI ĐẶT NÂNG CAO:{C_RESET}")
            new_threads = input(f"Nhập số luồng tải song song (1-8, hiện tại: {max_threads}): ").strip()
            if new_threads.isdigit() and 1 <= int(new_threads) <= 8:
                max_threads = int(new_threads)
                cfg["concurrent_downloads"] = max_threads

            new_depth = input(f"Nhập độ sâu quét danh mục (10-50 trang, hiện tại: {scan_depth}): ").strip()
            if new_depth.isdigit() and 5 <= int(new_depth) <= 50:
                scan_depth = int(new_depth)

            print(f"\n{C_BOLD}AUTO COLLECTION OSU! (TUỲ CHỌN - MẶC ĐỊNH TẮT):{C_RESET}")
            print(f" Khi bật: sau khi tải, tool sẽ tạo/cập nhật Collection trong collection.db của osu!")
            print(f" (Chỉ ghi khi osu! đã đóng để tránh bị game ghi đè ngược lại.)")
            auto_col = input(f"Bật Auto Collection? (y/N): ").strip().lower()
            cfg["auto_collection"] = (auto_col == "y")
            if cfg["auto_collection"]:
                tpl = input(f"Tên Collection - dùng {{sr}} và {{username}} (hiện tại: {cfg.get('collection_template', 'Farm {sr}* - {username}')}): ").strip()
                if tpl:
                    cfg["collection_template"] = tpl

            config.save_config(cfg)
            print(f"{C_GREEN}Đã lưu cài đặt!{C_RESET}")

def main():
    parser = argparse.ArgumentParser(description="osu! Ranked Farm Maps Downloader for Linux & External Drive")
    parser.add_argument("--gui", action="store_true", help="Mở giao diện đồ họa Desktop GUI")
    parser.add_argument("--profile", type=str, default="Cao Mi Le", help="Tên profile osu! (mặc định: Cao Mi Le)")
    parser.add_argument("--min-sr", type=float, default=None, help="Star Rating tối thiểu")
    parser.add_argument("--max-sr", type=float, default=None, help="Star Rating tối đa")
    parser.add_argument("--count", "-n", type=int, default=30, help="Số lượng mapset cần tải")
    parser.add_argument("--query", "-q", type=str, default="", help="Từ khóa tìm kiếm tự do (để trống = quét mở toàn bộ kho map)")
    parser.add_argument("--status", type=str, default="ranked", choices=["ranked", "leaderboard", "ranked_approved", "loved", "qualified", "all"], help="Lọc theo tình trạng map")
    parser.add_argument("--sort", type=str, default="farm_score", choices=["farm_score", "plays", "favs", "newest", "sr_asc", "sr_desc"], help="Tiêu chí sắp xếp")
    parser.add_argument("--depth", type=int, default=20, help="Độ sâu quét danh mục (số trang, mỗi trang 100 maps)")
    parser.add_argument("--mirror", type=str, default="auto", choices=["auto", "osu.direct", "catboy", "sayobot", "beatconnect", "nerinyan"], help="Nguồn mirror ưu tiên")
    parser.add_argument("--threads", "-t", type=int, default=4, help="Số luồng tải song song (mặc định 4)")
    parser.add_argument("--dt", action="store_true", help="Chế độ tải gói DT Farm")
    parser.add_argument("--hr", action="store_true", help="Chế độ tải gói HR Farm")
    parser.add_argument("--songs-path", type=str, default=None, help="Đường dẫn thư mục Songs của osu!")
    parser.add_argument("--video", action="store_true", help="Tải kèm video (mặc định: no-video)")
    parser.add_argument("--offline", action="store_true", help="Tìm kiếm trong Cache Offline (SQLite) thay vì quét mạng")
    parser.add_argument("--no-cache", action="store_true", help="Không ghi metadata quét được vào Cache Offline")
    parser.add_argument("--collection", action="store_true", help="Tự cập nhật Collection trong collection.db của osu! sau khi tải (tuỳ chọn, mặc định tắt)")
    parser.add_argument("--collection-name", type=str, default=None, help="Tên Collection tùy chỉnh (bao hàm --collection; mặc định theo template trong config)")
    parser.add_argument("--non-interactive", action="store_true", help="Chạy tự động không qua menu tương tác")

    args = parser.parse_args()

    if args.gui:
        import gui
        gui.main()
        return

    if len(sys.argv) == 1:
        interactive_menu()
        return

    cfg = config.load_config()
    songs_path = args.songs_path or cfg.get("songs_path")

    if not songs_path or not os.path.isdir(songs_path):
        print(f"{C_RED}Lỗi: Không tìm thấy thư mục Songs của osu! ({songs_path}). Dùng flag --songs-path để chỉ định.{C_RESET}")
        sys.exit(1)

    prof = profile_service.fetch_player_profile(args.profile)
    installed = config.get_installed_beatmap_ids(songs_path)

    min_sr = args.min_sr
    max_sr = args.max_sr
    mod = "NM"

    if args.dt:
        mod = "DT"
        min_sr = min_sr or prof["recommended"]["dt"]["min_sr"]
        max_sr = max_sr or prof["recommended"]["dt"]["max_sr"]
    elif args.hr:
        mod = "HR"
        min_sr = min_sr or prof["recommended"]["hr_hdhr"]["min_sr"]
        max_sr = max_sr or prof["recommended"]["hr_hdhr"]["max_sr"]
    else:
        min_sr = min_sr or prof["recommended"]["nomod_hd"]["min_sr"]
        max_sr = max_sr or prof["recommended"]["nomod_hd"]["max_sr"]

    print(f"{C_CYAN}Đang quét kho map mở ({min_sr}* – {max_sr}* | Trạng thái: {args.status} | Sắp xếp: {args.sort})...{C_RESET}")

    if args.offline:
        cache_stats = beatmap_cache.get_stats()
        if cache_stats["sets"] == 0:
            print(f"{C_RED}Cache Offline còn trống! Chạy quét online một lần (--offline bỏ qua) để nạp cache.{C_RESET}")
            sys.exit(1)
        t0 = time.time()
        maps = beatmap_cache.search_cached(
            min_sr=min_sr, max_sr=max_sr, mod=mod,
            status_filter=args.status, sort_by=args.sort, keyword=args.query or None,
            limit=args.count, already_installed_ids=installed,
        )
        print(f"{C_GREEN}Tìm thấy {len(maps)} maps trong cache sau {(time.time() - t0) * 1000:.0f} ms (offline, "
              f"{cache_stats['sets']:,} sets đã nạp).{C_RESET}")
    else:
        maps = map_finder.find_ranked_farm_maps(
            min_sr=min_sr,
            max_sr=max_sr,
            limit=args.count,
            mod=mod,
            status_filter=args.status,
            sort_by=args.sort,
            keyword=args.query,
            scan_depth=args.depth,
            already_installed_ids=installed,
            cache_enabled=not args.no_cache,
            progress_callback=lambda c, t, msg: sys.stdout.write(f"\r{msg} ({c}/{t})")
        )
    print()

    # Collection chỉ chạy khi người dùng chủ động bật (--collection hoặc --collection-name)
    collection_name = None
    if args.collection or args.collection_name:
        collection_name = args.collection_name or build_collection_name(cfg, max_sr)

    no_video = not args.video
    download_selected_maps_parallel(
        maps,
        songs_path,
        max_workers=args.threads,
        preferred_mirror=args.mirror,
        no_video=no_video,
        collection_name=collection_name,
        confirm=not args.non_interactive
    )

if __name__ == "__main__":
    main()
