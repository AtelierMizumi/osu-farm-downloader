# osu! farm downloader

Find ranked osu! maps that suit your level and download them straight into your Songs folder. Made for osu!stable on Linux, including installs on an external drive.

[Tiếng Việt, with full details](README.vi.md) · [![CI](https://github.com/AtelierMizumi/osu-farm-downloader/actions/workflows/ci.yml/badge.svg)](https://github.com/AtelierMizumi/osu-farm-downloader/actions/workflows/ci.yml)

- **Searches the open catalogue** instead of a fixed list of mappers, and skips maps you already have.
- **Sorts by how farmable a map is:** pass rate, circle size, approach rate, length and popularity.
- **Preview before you download.** Listen to a clip, or look at an estimated aim and speed strain graph.
- **Downloads in parallel** from several mirrors, with fallbacks.
- **Works offline** on maps it has already seen.
- **Can create an osu! collection** for each batch. This is off by default and backs up `collection.db` first. Close osu! before using it.

## Run it

You need Python 3.9 or newer.

```bash
git clone https://github.com/AtelierMizumi/osu-farm-downloader
cd osu-farm-downloader
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python gui.py        # desktop app
```

The interface is in Vietnamese. To get a single file you can keep anywhere, run `./build_release.sh`; the result lands in `dist/`.

## Command line

```bash
python osu_dl.py --count 30 --threads 4                         # suggested maps, 4 at a time
python osu_dl.py -q "hololive" --min-sr 6.5 --max-sr 7.5        # search by keyword and stars
python osu_dl.py --dt --count 25                                # maps for double time
python osu_dl.py --offline --count 25                           # search the local cache only
python osu_dl.py --songs-path "/path/to/osu!/Songs"             # if your folder isn't found
```

The default star range follows the author's own profile (about 9,100 pp), so set `--min-sr` and `--max-sr` for yours. In osu!, press **F5** at song select to load the new maps.

## License

[MIT](LICENSE). Not affiliated with osu! or ppy.
