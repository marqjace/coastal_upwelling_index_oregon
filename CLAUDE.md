# CLAUDE.md

Guidance for Claude Code when working in this repository.

## What this project does

Computes the **Cumulative Upwelling Index (CUI)** for the Pacific Northwest coast from NOAA NDBC
standard meteorological buoy/C-MAN data, and plots it per year. Two locations are supported:

| Location     | NDBC station | Data dir                      |
|--------------|--------------|-------------------------------|
| `oregon`     | NWPO3 (Newport, OR) | `data/oregon_data/`     |
| `washington` | DESW1 (Destruction Island, WA) | `data/washington_data/` |

Originally written by Jace Marquardt (OSU); currently being extended (multi-location, auto-download,
config files, experimental upwelling-detection algorithm).

## Running

Scripts import sibling modules (`wind_stress`, `find_upwell`) by bare name, so **run from `scripts/`**:

```bash
cd scripts
python cui.py oregon 2025                    # download + process + plot (default --process all)
python cui.py washington 2024 --process plot # re-plot from existing upwelling_index CSV
python cui.py oregon 2025 --process download # download raw NDBC files ONLY (the only mode besides 'all' that uses the network)
python cui.py oregon 2025 --process process  # offline: recompute year_csv + upwelling_index from downloaded files
python cui.py oregon 2026 --verbose          # also print why each run was accepted/rejected as season start/end
python cui.py oregon 2024 --process plot --climatology           # overlay climatology (default OFF)
python cui.py washington 2024 --process plot --start-date 04-12  # manual spring transition
```

Manual season starts are **per location AND per year**, stored in `data_specs.json` as
`"<location>": {..., "manual_start_dates": {"2024": "2024-04-12"}}`:
- `--start-date` (YYYY-MM-DD or MM-DD, strictly parsed by `cui.parse_start_date`) is saved by
  `cui.set_manual_start` (the date must fall in its key's year), and `--clear-start-date` removes it
  (the empty `manual_start_dates` key is dropped too). `cui.get_manual_start(location, year)` looks
  it up; `calculate_upwelling_index` uses it when no explicit `start_date` is passed, so later runs of
  that year reuse it. A stored date must never apply to other years.
- In `find_upwell(start_date=...)` the start is fixed, the end is the lowest cumulative value after
  it, the start is never refined, validity failures only warn, and `MANUAL_START` is set.
- With `--process plot`, the index is recomputed whenever a manual date is set, cleared or stored.
- `cui.save_dataspecs` rewrites the file keeping LF endings and one-line short lists, so a round trip
  is byte-identical. Keep it that way, since the file is hand-edited too.
- `run_find_upwell` does not pass `manual_start_dates`, so `climatology.py` (climatological and
  `seasons_by_year`) always uses automatic starts.
- `calculate_upwelling_index` also writes `upwelling_index/<stn>_<YYYY>_season.json` (transitions,
  CUI, `manual_start`, flags); `create_plots` reads it to label a manual start.

Download and processing are separate: `download` → `download_data` only; `process` →
`process_data` (`convert_data_to_csv` + `calculate_upwelling_index`, no network); `all` = download +
process + plot. Keep `process` and `plot` network-free.

All network code lives in **`scripts/data_download.py`** (`requests`/`bs4` are imported only there).
`cui.download_data(location)` is a thin wrapper that resolves the station and data directory from the
config files and calls `data_download.download_station_data(station_name, data_basedir, overwrite)`.
`data_download.py` must **not** import `cui` at module level, because `cui` imports it. Its standalone CLI
(`python data_download.py <location> [--overwrite]`) imports `cui` lazily, only for the config loaders.

Dependencies are listed in **`environment.yml`** (conda-forge, env name `cui`): `numpy pandas
matplotlib metpy requests beautifulsoup4`, Python ≥ 3.10 (`str | None` syntax). **Keep it updated
(user's standing request, 2026-12-29):** whenever a change adds, removes or needs a newer version of a
third-party package, edit `environment.yml` in the same change (and the pip line in README.md). Minimum
versions there are the ones last tested (2026-12: Python 3.13.9, numpy 2.3.5, pandas 2.3.3,
matplotlib 3.10.6, metpy 1.7.1, requests 2.32.5, bs4 4.13.5).

There is no test suite.

## Pipeline (`scripts/cui.py`)

1. **`download_data`** → `data_download.py` (`download_historical`, `remove_superseded_recent`,
   `download_recent`) – scrapes NDBC directory listings:
   - Historical: every available year for the station → `data/<loc>_data/historical/<stn>_<YYYY>.txt`.
     Downloads *all* years regardless of the `year` argument; skips existing files unless `overwrite=True`.
   - Recent: monthly files for the last 12 completed months whose year has no historical file yet →
     `data/<loc>_data/recent/<stn>_<YYYYMM>.txt` (so last December is still fetched in January).
     Each NDBC `data/stdmet/<Mon>/` directory is checked for **either** the final
     `<stn><m><YYYY>.txt.gz` or the provisional, undated `<stn>.txt`. Don't assume the previous month
     is the newest: NDBC lags (e.g. on 2026-12-01 October was provisional and Nov/ was empty).
     Provisional downloads are date-checked against their first data row, re-downloaded every run, and
     marked with a `<file>.provisional` sidecar until the final `.gz` replaces them. Provisional files
     can be incomplete (October 2026 started on Oct 10). The current, in-progress month is **not**
     downloaded.
   - Deletes `recent/` files for any year that now has a historical file.
2. **`convert_data_to_csv`** – reads the historical file if one exists for a past year, otherwise the
   concatenated `recent/` monthly files (raises `FileNotFoundError` if neither exists),
   normalizes column names (NDBC formats vary across eras), computes U/V wind with MetPy, rotates them
   to the coast (`rotate_to_coast`, using `coastal_orientation`), converts the **alongshore component**
   to wind stress via `wind_stress.stress` (Large & Pond drag), and writes
   `data/<loc>_data/year_csv/<stn>_<YYYY>.csv` (`ucomp`, `vcomp`, `cross_shore`, `alongshore`, `stress`,
   `coastal_orientation`). `calculate_upwelling_index` warns if a file's `coastal_orientation` differs
   from `data_specs.json`, and `climatology.py` regenerates such files. Files from before this column
   existed count as 0°.
3. **`calculate_upwelling_index`** – daily means of stress, calls `find_upwell` with per-location
   thresholds from `data_specs.json`, cumulative-sums stress over the detected upwelling season, writes
   `data/<loc>_data/upwelling_index/<stn>_<YYYY>_cui.csv` (columns include `stress`, `upwelling`,
   `cumulative_stress`).
4. **`create_plots`** – two-panel figure (daily stress; cumulative stress over the season) →
   `figures/<loc>/<loc>_cui_<YYYY>.png`. Current-year plots get a red "PRELIMINARY" label. The
   cumulative line is broken across in-season data gaps of more than 7 missing days (`max_gap_days`
   in `create_plots`); shorter gaps are bridged. The cumulative panel's y-limits are **fixed on
   purpose** (−5…0 for every figure, user's choice 2026-12-30) so figures can be compared year to year and
   between locations. Don't make them follow the data. Positive excursions (for example early in
   Washington seasons) are therefore cut off at 0. The final-CUI label normally sits above-right of the
   last point (arrow down-left). If its measured extent would cross the right edge (late-ending seasons,
   e.g. Oregon 1987, 1999, 2002, 2018, 2026, Washington 2022), it moves below-left (arrow up-right), or
   above-left if below would fall under −5 (Oregon 2006).

Sign convention: **negative stress = southward wind = upwelling-favorable**. CUI values are negative.

## Climatology (`scripts/climatology.py`)

Separate step, run occasionally (e.g. once a year after NDBC publishes the new historical file):
`python climatology.py <location> [--start-year Y] [--end-year Y] [--min-coverage 0.8] [--smooth-days 15] [--rebuild]`.

- Uses complete years only: those with a `historical/` file, before the current year, and with at
  least `--min-coverage` of days having valid stress. It creates missing or outdated `year_csv/` files via
  `cui.convert_data_to_csv`, and `--rebuild` recreates them all.
- Writes `data/<loc>_data/climatology/`:
  - `<stn>_climatology_stress.csv`: per calendar day (366 rows; Feb 29 uses leap years only), with
    `n_years`, `stress_mean`, `stress_std`, and `*_smooth` versions (circular running mean wrapping Dec↔Jan).
    With `stress_cap` there is also `stress_mean_capped`, the mean of each year's clipped values. The
    climatological season's dates come from it, because capping after averaging has no effect. Its
    intensity still comes from the raw `stress_mean`.
  - `<stn>_climatology_cui.csv`: the climatological season. It is found by running `find_upwell`
    (same `data_specs.json` settings, via `cui.run_find_upwell`) on the **unsmoothed** mean stress year,
    placed on reference year 2000. Each year's cumulative stress over that fixed window is computed, with
    missing days filled with the climatological daily mean, and the file holds the mean and std across years.
  - `<stn>_climatology_season.json`: years used and excluded, settings, the climatological season
    (transitions, length, `intensity_cui` ± std), and mean ± std of the individual years' own seasons.
  - `<stn>_seasons_by_year.csv`: each year's own season and flags.
- The season of the mean year is **weaker and shorter** than a typical year's season, because
  year-to-year timing differences cancel when averaging. For Oregon it is −2.45 against an average of
  −2.93 for individual years; for Washington (30°, cap 0.085), 131 d / −1.31 against about 128 d / −2.08. Both are in the JSON;
  don't mix them up.
- `cui.create_plots(..., show_climatology=True)` (CLI `--climatology`, **off by default**) overlays the climatology (`cui.load_climatology`
  maps month/day onto the plotted year). The overlay is a thin dashed mean with a gray ±1 std band: the
  smoothed stress on the top panel, the cumulative climatology on the bottom.

## Website directory (`scripts/make_web_index.py`)

Offline. Modelled on NANOOS's `uav_list.json`/`glider_info.json`. **Never hand-edit files in `web/`**:
every run rewrites `cui_list.json` and deletes/rebuilds `web/<loc>/`. Put structural changes in the
script (the user's hand edits of 2026-12-29 were lost once this way and then moved into the script).
- `web/cui_list.json`: `live`/`staging` lists. Every location is in `staging`; a location is in `live` only
  if it is passed with `--live <loc>` (default: live is empty). Entry keys: `location_id`, `label`,
  `product_type` (`"cui"`), `station`, `active`, `data_source`, `location_directory_template`,
  `location_info_file` (under `--base-url`, default placeholder `https://data.nanoos.org/wd/cui`).
- `web/<loc>/cui_info.json`, keys in this order: `location` {`location_id`, `label`}, `active`, `updated`,
  `figure_url_template` and `data_url_template` (absolute URLs with a `{year}` placeholder), `station`,
  `station_page`, `first_year`, `last_year`, `climatology` (summary numbers), then `years`: one entry per year
  that has a figure (files are found via the URL templates), with `year`, `has_season`, transitions, CUI, `manual_start`, `preliminary` and flags.
Each `web/<loc>/` is **rebuilt from scratch** and holds only
`figures/<loc>_cui_<YYYY>.png`, `data/<stn>_<YYYY>_cui.csv` and `data/<YYYY>.txt` (user's choice,
2026-12-29). The txt follows the NANOOS format (https://www.nanoos.org/products/cui_oregon/data/2025.txt):
optional `# PRELIMINARY DATA`, then `# Spring/Fall Transition Day: YYYY-MM-DD 00:00:00 (DOY)`, where the
**fall line is the LAST season day** (our `fall_transition` − 1), then the column header block, then tab-separated
yearday, stress and cumulative values (3 decimals, `NaN` outside the season). It says "Northward" for 0°
data and "Alongshore" for rotated data. Years with no season get `NaN (no upwelling season detected)`.
Location titles come from `title` in `data_sources.json`. `web/` is git-ignored. Rerun after processing
or plotting new years.

## Configuration (repo root)

- `pathdirs.json` – absolute paths for `basedir`, `<loc>_data`, `figdir`. **Machine-specific and
  git-ignored** (untracked since 2026-12-30); the repo ships `pathdirs.template.json` with empty values.
  `cui.load_pathdirs` raises a clear error if the file is missing or any value is empty. Never commit
  the real file. When adding a location, add its key to the template too.
- `data_sources.json` – per-location station name and NDBC URLs. Adding a location requires an entry
  here, in `pathdirs.json`, in `data_specs.json`, and in the hard-coded `['oregon', 'washington']`
  checks / argparse `choices` in `cui.py`.
- `data_specs.json` – `coastal_orientation` (degrees the coastline is rotated **anticlockwise/west of
  north**; alongshore = v·cos α − u·sin α, positive poleward; Oregon 0, Washington 30 since
  2026-12-02). Changing it changes all stress values, so rerun `--process process` for every year,
  `climatology.py`, and re-check `stress_cap`/`typical_start_doy`. Then `find_upwell` tuning per
  location. Run tests (used only for refinement):
  `min_duration` (days), `upwell_threshold`, `max_threshold`, `downwell_threshold` (N/m²). Season
  validity/flags: `min_net_drop` (N/m²·days), `min_season_days`, `refine_days`, `ambiguity_ratio`,
  `typical_start_doy` ([lo, hi] yearday, ≈ 5th–95th percentile of 1985–2026 starts), `min_coverage`,
  `stress_cap` (Washington only, 0.085 N/m², provisional). Washington uses `refine_days: 0`, so its run-test
  thresholds (`min_duration`, `upwell_threshold`, `max_threshold`, `downwell_threshold`) are currently unused.
  `cui.py` passes the optional keys through only if present; otherwise `find_upwell` defaults apply.

## Upwelling detection (`scripts/find_upwell.py`)

The header comment is the authoritative technical description. `METHOD.md` (repo root) is the
plain-language explanation for readers, so update it whenever the method or its settings change. In short:

1. **Anchor = largest net drop** ("maximum drawdown") in the Jan 1 cumulative sum of raw daily
   stress: peak `t_peak` and later trough `t_trough` maximizing `cum[t_peak] - cum[t_trough]`. Do
   **not** use global max/min: winter downwelling puts the global max in December in ~half of Oregon
   years and essentially every Washington year (and the DESW1 global min on Jan 1).
2. **Convention: transition = day after the extremum.** Spring transition = `t_peak + 1 d` (first
   season day); fall transition = `t_trough + 1 d` (first day after the season).
3. **Validity:** returns `None` (no season) if net drop < `min_net_drop` or length < `min_season_days`;
   prints an "INSUFFICIENT DATA" note when Mar–Oct coverage is below `min_coverage`.
4. **Bounded refinement:** the old run tests (on a 7-day running mean) may move each transition to the
   nearest qualifying run start within ±`refine_days`; `refine_days = 0` gives the pure anchor.
5. **Flags** in `upwelling_period.attrs['flags']` (printed by `cui.py` as a WARNING): `AMBIGUOUS_START`,
   `AMBIGUOUS_END`, `PROVISIONAL_END`, `GAPS_NEAR_START`, `GAPS_NEAR_END`, `LOW_COVERAGE`,
   `UNUSUAL_START`. Flags are not yet written to the CSV or figure.

6. **`stress_cap`** (optional): daily stress is clipped to ±cap **only for finding the dates** (anchor,
   validity, ambiguity). The reported CUI is still the raw sum, and `min_net_drop` is in capped units.
   It is needed at DESW1, where the summer has many weak upwelling-favourable days plus a few strong
   southerly storms. In 2024, for example, April–September had 16–24 negative days a month but a net
   drop of only 0.40, so the raw largest drop was just 8 Jun–27 Jul.
   **Current value 0.085 (2026-12-01, user's choice, to be reviewed).** It was picked as about the
   smallest cap that keeps the Washington *climatological* mean cumulative curve ≤ 0.
   - *Before the 30° rotation* (north–south stress): with 0.02 the mean curve reached +0.15 (a bump
     around 15 Jun), and 2024 was 12 Apr–4 Oct at 0.02 versus 7 May–28 Jul at 0.085.
   - *With `coastal_orientation` 30* (re-checked 2026-12-02, scratch run):

     | cap | climatological season | mean curve max | 2024 |
     |---|---|---|---|
     | 0.02 | 29 Apr–23 Sep | +0.05 | 30 Mar–4 Oct |
     | 0.05 | 5 May–14 Sep | +0.009 | 30 Mar–18 Aug |
     | 0.085 | 6 May–14 Sep (131 d), CUI −1.31 ± 1.09 | −0.004 | 30 Mar–28 Jul |
     | none | 6 May–10 Sep | −0.004 | 12 Apr–28 Jul |

     `typical_start_doy` was re-derived as [84, 167] for 0.085 + 30°.
   A cap of 0.01 gives positive-CUI seasons (2000, 2010, 2019). The cap is not used for Oregon, where
   it would change some years a lot (2020 would become Feb–Nov). With a cap, an individual season's raw
   cumulative curve can still rise above 0 early on. If the cap changes, rerun
   `climatology.py washington`, re-derive `typical_start_doy` (5th–95th percentile of starts) and
   update METHOD.md §5.

`--verbose` prints coverage, the anchor dates, any refinement shifts and why flags fired.

When changing the algorithm, regenerate all years for both locations and compare the resulting
start/end dates and figures rather than spot-checking a single year.

## NDBC data quirks

- Files before 2007 have no units header row (`hdrcount = 0`); 2007+ have one (`hdrcount = 1`).
- Very old files use 2-digit years (`+1900` fix-up) and alternate column names (`YYYY`, `WD`, `BAR`);
  `_normalize_and_check` maps these and fills missing columns with NaN.
- Missing-value markers: realtime files use the string `MM`; numeric sentinels are handled **per
  column** in `_normalize_and_check` (`wdir` outside 0–360, `wspd >= 99`, `temp >= 999`,
  `pres >= 9999`). Don't reintroduce whole-DataFrame `replace(99.0, ...)`: 99° is a valid wind
  direction. `wdir == 0 and wspd == 0` is treated as missing.
- Stations can lose a sensor for long stretches (e.g. DESW1 reports `WDIR = 999` for all of 2026).
  The pipeline then produces an all-NaN stress series, and the plot says "No upwelling period detected".

## Gotchas

- The `upwelling_index/` CSVs and `figures/<loc>/` PNGs present as of 2026-12-01 were generated with
  an older detection algorithm. `--process plot` alone won't update them (it only re-plots the
  existing CSV); use `--process process` (offline) and then `--process plot`.
- DESW1 has long wind-direction outages (2018, 2019, 2026, and late 2025); those years report
  "no valid upwelling period" / `PROVISIONAL_END` because of missing data, not absent upwelling.
- `wind_stress.stress` accepts `Ta`, but Large & Pond drag doesn't use it, and air density is the
  constant `rho_air = 1.22`. This matches python-airsea. Making density depend on temperature would
  change every CUI value, so treat it as a scientific decision, not a cleanup.
- `create_plots` handles years with no upwelling period by plotting daily stress only.

## Legacy layout

The original per-year folders (`2024/`, `2025/`, `2026/`: manually assembled `nwpo3_<year>.txt` +
`realtime.txt`, Oregon only, processed by the since-removed `cui_test.py`) were deleted upstream; see git
history. Their `<year>.txt` format is reproduced for the website by `make_web_index.py`. New work uses
`data/` + `figures/<loc>/`.

## Repo hygiene

- This repo is `marqjace/coastal_upwelling_index_oregon` (the renamed continuation of `marqjace/cui`).
  NANOOS work lives on the `nanoos_edits` branch, created 2026-12-30 by merging the old `cui` repo's
  `nanoos_edits` branch (shared history).
- `.gitignore` excludes `data/`, `figures/`, `web/` and `scripts/__pycache__/`. Compiled `.pyc` and
  `.ipynb_checkpoints/` files were committed in the past; don't add new ones.
- `data/` and `figures/<loc>/` are untracked (large, regenerable from NDBC). Ask before
  committing them.
