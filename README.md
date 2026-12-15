# Mahjong Log Parser

Turns Tenhou game logs into verified, tagged hands, and builds from them the trainer bundle: the practice questions the Scoring Trainer, a separate website for learning to score riichi mahjong, ships.

This repo holds only the logic: the code, the tests and the trainer bundle's schema. No logs or other data are ever committed: Tenhou forbids redistributing its logs. Everything the pipeline reads and writes is built locally.

Terms such as *hand*, *answer key*, *quarantined hand* and *tag* are defined in [GLOSSARY.md](GLOSSARY.md). Decisions that need context are recorded in [docs/adr](docs/adr).

## How it works

```
Tenhou scc lists ─── download ──────┐
Log ID lists ─────── download --ids ┤
Database dumps ───── import-dump ───┼─► Log store ──(stage 1: ingest)──► Hand store ──(stage 2: export)──► Trainer bundle
<logId>.xml files ── add-logs ──────┘
```

**Log store.** The unparsed Tenhou logs, one `<logId>.xml` file per game, exactly as Tenhou serves it. A log ID such as `2012060420gm-0009-10011-acfd4b57` names one game, and Tenhou's replay viewer plays it at `https://tenhou.net/0/?log=<logId>`. That ID is the example game in Tenhou's manual, and its [replay link](https://tenhou.net/0/?log=2012060420gm-0009-10011-acfd4b57) still plays. Three commands fill the log store: `download` fetches Phoenix-room games from Tenhou, or the games a list of log IDs names, `import-dump` reads an existing database dump, and `add-logs` adds log files you already have.

**Stage 1: ingest** parses every win in the log store into a hand and keeps it in the hand store. Only 4-player games with open tanyao and red fives are taken; sanma and other rulesets are skipped. Each hand records:

- its ID, `<logId>/<roundIndex>/<winIndex>`, which depends only on the source log, so re-running ingest never changes it
- its tiles and calls, in `mpsz` notation, with each call also as its call string, such as `c423p` (below)
- its situation (winds, dealer, honba, riichi sticks, tsumo or ron, riichi, ippatsu, last tile, rinshan, chankan, first draw), worked out from the game's moves, and whether it is the second winner of a double ron, which collects none of the honba and riichi sticks on the table
- its answer key: the yaku, han, fu, limit tier, points and payments Tenhou recorded, plus the raw fu and the fu breakdown once the cross-check (below) has matched
- once the cross-check has matched, its splits: every way of reading the tiles as four sets and a pair that has a yaku, each with its sets, the set the winning tile completed, and its han, fu and points
- its plain values, the facts drills filter on directly: han, fu, raw fu, limit tier, dealer, tsumo or ron, open or closed, yaku, dora count, honba, riichi sticks and call types
- its tags, such as `kuisagari`, or `ambiguous-wait` for a hand whose splits differ in fu. An ambiguous-wait hand also has at most one tag naming the kind of fork: `pinfu-beats-wait-fu` (the pinfu split beats a split with more fu), `regrouped-sets` (a cheaper split regroups the tiles into other sets), `triplet-or-sequence` (the winning tile completes a triplet in one split and a sequence in another) or `hidden-wait-fu` (the same sets, won on a wait that gives fu). A hand whose splits all pay the same points has none of the four
- a link to the round in Tenhou's replay viewer, for debugging

Every hand then goes through these checks:

1. **Tile total.** The concealed and called tiles come to 14, plus one per kan.
2. **Tile limits.** No tile appears more than 4 times, and there is at most one red five per suit.
3. **Winning tile.** The winning tile is the one actually drawn or discarded.
4. **Situation.** The situation worked out from the moves agrees with the situational yaku Tenhou gave.
5. **Payments.** The score changes Tenhou recorded match the points, honba and riichi sticks.
6. **Cross-check.** The [`mahjong`](https://github.com/MahjongRepository/mahjong) library, set to Tenhou rules, recalculates the hand and must match the answer key exactly: yaku, han, fu, limit tier and points.

A hand that fails any check is quarantined: it stays in the hand store with a reason code per failed check and never reaches the trainer bundle.

**Stage 2: export** builds the trainer bundle from the verified hands. Each drill in the drill catalogue ([`src/logparser/drills.toml`](src/logparser/drills.toml)) draws its hands by searching the whole hand store, and the bundle stores every hand once, even when it is in several drills: a `manifest.json` plus chunk files of hands. The manifest lists each drill's key with the IDs of its hands and the chunks that hold them, and counts hands per drill, tag and limit tier. The hands lie in the order of the first drill that holds them, as the catalogue lists its drills: a drill's hands fill few chunks and the first drill's fill the first ones, so the trainer can deal a drill's first hand before every chunk has arrived. The bundle's contract is the JSON Schema in [`src/logparser/schema/trainer-bundle.schema.json`](src/logparser/schema/trainer-bundle.schema.json). It never holds player names, replay links or quarantined hands.

The trainer leaves out double riichi, haitei, houtei, rinshan, chankan, tenhou and chiihou. A hand won in one of those situations stays in the hand store and never reaches the bundle, so a bundle hand's situation gives only its winds, dealer, honba, riichi sticks, second winner, tsumo or ron, riichi and ippatsu.

Export also leaves out the second winner of a double ron, which collects none of the honba and riichi sticks on the table, and the double yakuman, a yakuman of more than 13 han, which the trainer does not score. Those hands stay in the hand store too and reach no drill.

In the bundle each call is its call string: the call's tiles as they lie on the table, left to right, then the suit.

| Call string | Call |
|---|---|
| `c423p` | Chi of 234p, calling the 4p |
| `c555p`, `5c55p`, `55c5p` | Pon of 5p from the player on the left (kamicha), across (toimen), on the right (shimocha) |
| `c1111z`, `1c111z`, `111c1z` | Open kan of East from the left, across, the right |
| `c5c055p` | Added kan: the 5p called from the left, the red 5p added to it |
| `f505f5m` | Closed kan of 5m |

`c` goes before a turned tile: the called tile, and for an added kan the added tile, which follows it. The turned tile's place says whose discard it was. `f` goes before a face-down tile, the two outer tiles of a closed kan; its red five lies second so that it shows.

Only `download` uses the network. Ingest and export read and write local files only.

## Running it

Install [uv](https://docs.astral.sh/uv/), then set up the project from the repo root:

```
uv sync
```

Every command runs as `uv run logparser COMMAND`, and `uv run logparser COMMAND --help` lists its options.

### Fill the log store

From Tenhou:

```
uv run logparser download
```

The downloader reads Tenhou's FileIndex and the `scc` lists of Phoenix-room games it names, then fetches every listed log the log store lacks. It skips games that ingest would skip (sanma, other rulesets). It follows Tenhou's rules for automatic downloads (https://tenhou.net/sc/raw/): one request at a time, the FileIndex at most every 20 minutes, and an scc list again only when its size has changed. Requests start 2 s apart by default; `--interval` changes that, and `--max-logs` caps how many logs one run fetches. It stops when Tenhou asks it to wait, and running it again carries on where it stopped. While it runs it prints a timestamped progress line to stderr every 500 logs, such as `2026-11-20 03:15:02 1500/175480 done: 1500 fetched, 0 failed`.

From a list of log IDs:

```
uv run logparser download --ids local/log-ids.txt
```

`--ids FILE` fetches the logs a file names, one log ID per line, instead of reading the scc lists. Blank lines and spaces around an ID are ignored; a line that is not a log ID is reported with its line number and skipped. The logs are fetched in log ID order, oldest game first, and the same logs are skipped as above: those the log store already holds, games ingest would skip, and logs Tenhou could not give in an earlier run. Everything else works as above too: one request at a time, `--interval` and `--max-logs`, the same downloader state and lock, so it never runs alongside another download, and stopping when Tenhou asks it to wait.

Keep an ID list under `local/`, which git ignores, and never commit one: a list of log IDs is an index of Tenhou's logs, and Tenhou doesn't allow redistributing those.

From a database dump:

```
uv run logparser import-dump path/to/dump.db
```

A dump is an SQLite file with a table `logs(log_id, log_content)` holding each log's XML, bz2-compressed. Other columns are ignored and the dump is never changed. Logs the log store already holds are left as they are, and a row that holds no usable log is skipped with a reason.

From log files:

```
uv run logparser add-logs path/to/<logId>.xml ...
```

Each file must be named after its log ID.

### Stage 1: ingest

```
uv run logparser ingest
```

Parses every log in the log store and prints how many logs were skipped and why, and how many hands are verified and quarantined. Running it again replaces each log's hands, so a parser fix reaches every hand already stored. The hand store holds only hands parsed from logs still in the log store: the hands of a log that has left it are dropped. A missing or empty log store would drop every hand, so ingest refuses it with an error and changes nothing.

Every ingest also writes an ingest report, in a folder of its own named after the time it ran, under `local/ingest-reports/` (`--reports` picks another folder):

- `report.json`: the logs read and skipped; the hands parsed, verified, quarantined, changed and removed; the IDs of the quarantined hands, by reason code; and how many verified hands have each tag and reach each limit tier.
- `diff.jsonl`: one line per hand whose answer key, plain values or tags changed since the previous run, by hand ID, with each changed value before and after and the tags added and removed. It also lists each hand removed since the previous run, `{"id": ..., "removed": true}`: a hand its log no longer gives, after a parser or filter change, or whose log has left the log store. The previous run is what the hand store held, so the first run's diff is empty, and hands from logs new to the log store are not listed.

A report shows how often each tag and limit tier occurs. After a parser change, the diff shows which hands it changed and how.

`--high-fu` sets the fewest fu, after rounding, that a hand tagged `high-fu` has (default 50). Only hands with 4 han or fewer get the tag: from 5 han a hand is mangan or more whatever its fu. The threshold is still being tuned against a year of logs: re-running ingest with another value retags every hand, the report counts the hands tagged at that value, and the diff lists the hands that gained or lost the tag.

### Stage 2: export

```
uv run logparser export
```

Writes the trainer bundle, replacing any bundle already in its folder. A hand store ingested before calls had call strings is refused: run ingest again first. `--catalogue` uses another drill catalogue, `--chunk-size` sets how many hands go in each chunk file, and `--seed` changes how hands are drawn at random.

The drill catalogue is configuration: adding or retuning a drill means editing [`drills.toml`](src/logparser/drills.toml) and exporting again, with no code changes. Its format is described at the top of that file. Each drill names:

- its **pool**, the hands it may take, as conditions on plain values and tags (`pool = { tsumo = true }`, `pool = { limitTier = ["sanbaiman", "kazoe-yakuman"] }`, `pool = { tags = "kuisagari" }`). With no pool it takes any hand, at real-game frequency. One more condition, `kuisagariChangesPoints`, is worked out for drills alone and is no tag, so it is not in the bundle: it takes hands that hold a yaku worth 1 han less when open and would pay other points if they were open when closed, or closed when open.
- its **target**, how many hands its base has.
- optionally **quotas**, a count of hands (or a share of the target) kept for the pool hands that also meet some conditions, so rarer hands appear more often than in real games. A hand goes to the first quota that takes it.
- optionally a **split**, a share of every part of the drill, each quota, the rest and each yakuman extra, kept for the hands that also meet a condition, such as 40% dealer hands in every cell.
- optionally **yakuman extras**, a count of yakuman hands per condition, drawn on top of the target. The base of a drill never takes a yakuman hand; only its extras do, from the yakuman hands that meet their conditions whatever the pool says. A kazoe yakuman is no yakuman, so the base can hold one.

Export leaves out the second winner of a double ron and double yakuman before any drill is drawn. The drills are meant for the trainer with kiriage mangan off.

The catalogue holds every drill in the drill table, in this order:

| Drill | Pool | Base and extras |
|---|---|---|
| `everything` | Any non-yakuman hand, at real-game frequency | 1,000, with floors for 9 han, 10 han, sanbaiman, kazoe yakuman and 60, 70 and 80 fu or more at 1–4 han. Extras: suuankou, kokushi musou, daisangen, 1 each |
| `balanced` | Any non-yakuman hand | 1,000: 750 with 1–4 han, 28 for each han and fu cell from 20 to 70 fu and 22 for 80 fu or more; 250 with 5 han or more, 28 for each han from 5 to 12 and 26 kazoe yakuman. Extras: 1 of each of the 11 single yakuman |
| `fu-rounding-edge` | `knife-edge-fu` | 1,000 by raw fu: 30, 32, 40 or 42, 50 or more, closed and open, ron and tsumo |
| `tricky-waits` | `regrouped-sets`, `triplet-or-sequence`, `hidden-wait-fu` or `pinfu-beats-wait-fu` | 1,000: 550 `hidden-wait-fu`, 200 `pinfu-beats-wait-fu`, 150 `triplet-or-sequence`, 100 `regrouped-sets` |
| `high-fu` | Hands with 1–3 han and 40 fu or more | 1,000: 100 of 40 fu with a kan, 300 of 50 fu, 300 of 60, 250 of 70, 50 of 80 or more |
| `open-hand-fu` | Open hands with 1–4 han | 1,000: 200 raw fu 20, 250 raw fu 22 to 30, 350 of 40 fu, 100 of 50 fu or more, 100 any |
| `mangan-or-not` | Hands with 3–4 han | 1,000 by han, fu, open or closed, tsumo and kan, about half of them mangan |
| `open-hand-han` | Hands with sanshoku, ittsu, chanta, junchan, honitsu or chinitsu whose points change when open or closed | 1,000, each yaku open and closed |
| `big-hands` | Haneman and above | 850 by han from 6 to 12 and 45 kazoe yakuman. Extras: 150 yakuman across the 11 kinds |
| `tsumo-payments` | Tsumo hands | 1,000 over the payments of the table, 40% dealer in every part. Extras: 20 yakuman tsumo |
| `ron-payments` | Ron hands | 1,000 over the payments of the table, 40% dealer in every part. Extras: 20 yakuman rons |

Every part of a drill draws at random from the hands of all years of logs at once. A drill is never shrunk to fit. When the hand store still leaves one part of a drill's base short, such as its kazoe yakuman, the drill's other parts make up the difference. A drill falls short of its target only when its whole pool does. A yakuman extra that falls short is not made up from the base. The manifest's count for a drill is its base and its extras together. Export lists each drill with a part that ran out after the summary line, with how many hands the drill has and how many each short part found. For example, on a small hand store:

```
Short of hands in the hand store:
  big-hands: 850 of 850 hands, made up from its other parts (limitTier = kazoe-yakuman: 20 of 45)
  high-fu: 960 of 1000 hands, 40 short
  everything: 1000 of 1000 hands, yakuman extras not made up (yaku = daisangen (extra): 0 of 1)
```

The rare parts need the logs of many games: kazoe yakuman and the rarer yakuman are about 1 in 25,000 hands, so a hand store of a year of Phoenix games, about 200,000 of them, may leave some parts of a drill short.

### Where data lives

By default everything lives under `local/` in the current folder, which git ignores. Each location can be changed on the command line:

| Data | Default | Option |
|---|---|---|
| Log store | `local/log-store/` | `--log-store` |
| Downloader state | `local/downloader.sqlite` | `--state` |
| Hand store | `local/hand-store.sqlite` | `--hand-store` |
| Ingest reports | `local/ingest-reports/` | `--reports` |
| Trainer bundle | `local/bundle/` | `--bundle` |

## Tests

```
uv run pytest
```

Committed tests use only inputs built by hand, never copied from a log. Tests against real logs use fixtures kept in `local/fixtures/` (or the folder `LOGPARSER_FIXTURES` names): see [`tests/test_fixtures.py`](tests/test_fixtures.py) for their layout. Without fixtures those tests are skipped.

## Thanks to
```
Euophrys
https://github.com/Euophrys/

ApplySci
https://github.com/ApplySci

Nihisil
https://github.com/MahjongRepository/mahjong

NegativeMjark
https://github.com/NegativeMjark/
```
