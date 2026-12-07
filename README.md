# FishEye · Street Fighter 6 Post-Match Review

[中文版 README](README.zh-CN.md)

Run the app, then just play Training Mode or watch replays — **recording starts automatically when a match starts, and a report pops up when it ends**.
The report tells you: one thing to fix next match, what your opponent's habits are, and whether you're actually improving.

**All data stays on your own PC. Nothing is uploaded.**

## Features

- **Auto capture**: reads game memory for per-frame data (health / Drive gauge / actions / inputs / hitstop / positions). No record button.
- **One prescription per match**: what happened, how to drill it, how to verify it next match — a closed improvement loop.
- **Opponent habits**: do they delay-tech, mash, Drive Parry, or Drive Impact? Conclusions only when samples support them.
- **Pre-match scouting**: aggregates those habits into a scouting sheet — how they tend to act in throw mixups, close pressure, and after blocking you, with sample counts and confidence. Read it before the match.
- **Progress curves**: punish rate, late-block rate, missed whiff punishes — accumulated match by match.
- **Reports in two formats**: Markdown + Word (.docx), ready to forward.
- **Fighting model + knowledge base**: character counters, punish routes, whiff punishes, shimmy payoff, pressure counters — all built on measured frame data. One unified database with per-entry source tags (measured > native > frame tables); numbers match the in-game display.
- **Community combo library (one-click install)**: combo drills from the Tunjinshou (Xiaotun) training-MOD community, installed into Training Mode with one click. All content belongs to [Xiaotun and his community authors](https://sf6cm.sctrip.asia/) — fetched live, cached only on your PC, every entry keeps author credit and a source link. Nothing is rehosted in this repo. If it helps you, [support the author](https://sf6cm.sctrip.asia/support-author).
- **Community dummy library (one-click install)**: dummy training configs (pressure / anti-air / punish drills) from the same community, installed straight into the MOD's Dummy Library. Requires Xiaotun MOD v1.2.1+; FishEye checks each config against the MOD's real limits before installing and never modifies your MOD files. Same rules: live fetch, local cache only, author credit + backlinks, nothing rehosted. [Support the author](https://sf6cm.sctrip.asia/support-author).
- **Opt-in data contribution** (OFF by default): when enabled, each match auto-sends an anonymous summary to the public collection service ([fisheye-data](https://fisheye-data-eo7kc0704vn.qoder.zone)). No nicknames, no exact timestamps, no raw replays; the server rejects any field outside the whitelist. Offline matches queue and retry. A local copy stays in `contrib/`.
- **中文 / English**: toggle on the panel; reports follow the panel language. All translations live in one editable file (`locale/en.json`) — PRs welcome.

## Install (players)

1. Download the zip from [Releases](https://github.com/zaizaihengxing/fisheye-sf6/releases) and **extract the whole folder** anywhere (don't copy just the exe).
2. You only need SF6 on Steam. Nothing else to install.
3. Double-click `sf6tool.exe`; the panel opens in your browser.
4. Enter Training Mode or play a replay. Recording is automatic; the report pops up when the match ends.

Details in `USAGE.txt` (English) / `使用说明.txt` (Chinese) inside the package.

### Antivirus false positives

The tool reads game memory, so AV software may flag it. All analysis logic is open-source Python sitting right in the folder — inspect it yourself.
Windows Defender: Settings → Virus & threat protection → Exclusions → add this folder.

### Boundaries (important)

- This is a **training / review tool**. Running it during online ranked matches carries a ban risk — your call, your responsibility.
- The app only **adds** two files to the game directory (REFramework core + capture bridge). Your existing mods are never touched.
- Uninstall: delete `dinput8.dll` (only if this tool installed it) and `reframework\plugins\sf6-web-bridge.dll` from the game directory, then delete this folder. If you already had REFramework, just delete the bridge plugin.

## Run from source / build

```
pip install -r requirements.txt
python app/sf6tool.py            # logic modules are external; edit and restart
```

Build the exe (optional):

```
pip install pyinstaller
cd app
pyinstaller sf6tool.spec --noconfirm
```

The exe is just a shell; analysis logic lives in root `.py` files, the database in `data/`, the knowledge base in `LIBRARIES/`.
Personal match data (`captures/`, `data/*.jsonl`) is gitignored and never committed.

## Layout

- `app/sf6tool.py` — app shell (panel / auto-listen / component install)
- `app/bundle/` — bundled components (see THIRD-PARTY.md)
- `yuyan.py` capture; `_build_report.py` report generation; `md2word.py` MD→Word
- `sf6db.py` + `data/sf6db.json` — unified database (measured > native > frame table, every record source-labeled)
- `timeline_lib.py` timeline / input reconstruction / defense reads; `habit_lib.py` habit profiles; `scout_lib.py` pre-match scouting sheet (cross-match habit aggregation)
- `kpi_lib.py` / `prescription_lib.py` / `counter_lib.py` / `mixup_lib.py` — fighting model
- `contrib_lib.py` — opt-in anonymous contribution export
- `community_lib.py` — Tunjinshou community combo library (local cache + one-click install; content never in this repo)
- `dummy_lib.py` — Tunjinshou community dummy library (needs MOD v1.2.1+; same local-only rules)
- `lang.py` + `locale/en.json` — translation layer (edit this one file to improve English)
- `LIBRARIES/` — fighting knowledge base (character libraries / punish routes / whiff-punish library / counter matrix…)

## Third-party components

See [THIRD-PARTY.md](THIRD-PARTY.md). Core components are MIT-licensed.

## License

**Code: MIT** (see [LICENSE](LICENSE)). **Borrowed frame-data layer: CC-BY-SA-4.0** (from SuperCombo Wiki; full attribution and obligations in [DATA-SOURCES.md](DATA-SOURCES.md)).
Issues and PRs welcome — especially character counter rules, punish routes, and habit rules.