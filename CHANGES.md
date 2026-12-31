# Changes from the original CUI scripts

This document compares the current version of this repository (`nanoos_edits`) with the original
scripts at [github.com/marqjace/cui](https://github.com/marqjace/cui) (`main`, commit `e9d987b`,
"added manual start date functionality", 27 Oct 2026). It focuses on **differences in method** and
on how they change the results. For how the current method works, see [METHOD.md](METHOD.md); for
how to run it, see [README.md](README.md).

## Summary

| Topic | Original (`marqjace/cui`) | Current (`nanoos_edits`) |
|---|---|---|
| Locations | Oregon (NWPO3) only | Oregon (NWPO3) and Washington (DESW1), set by config files |
| Data acquisition | Files downloaded and joined by hand into a `<year>/` folder; optional 45-day realtime file | Automatic download from NDBC (yearly archive and monthly files) |
| Data cleaning | `99` and `MM` replaced in every column; `999` direction kept; calm records kept as zero wind | Missing-value markers handled per column; calm (0°, 0 m/s) records treated as missing |
| Alongshore wind | North–south component (*v*) | Wind rotated to the coastline (`coastal_orientation`: Oregon 0°, Washington 30°) |
| Short data gaps | Linearly interpolated (up to 3 days) | Not filled; missing days add nothing to the sum |
| Daily stress precision | Rounded to 3 decimals before detection and summing | 6 decimals |
| **Season detection** | First sustained negative run that passes threshold tests; end at first sustained positive run | **Largest net drop in the cumulative stress summed from 1 January** (Section 5) |
| No season found | Whole dataset used | Reported as "no upwelling season" (with a note if data are insufficient) |
| Manual start date | One hard-coded date in `find_upwell.py`, applied to whatever year is run | Stored per location **and** per year in `data_specs.json`; set or cleared from the command line |
| Quality flags | None | Ambiguous start/end, provisional end, gaps, low coverage, unusual start, manual start |
| Climatology | None | Mean ± std daily stress, climatological season and cumulative curve; optional on figures |
| Outputs | `<year>.txt` (transition days, daily stress, cumulative), `_tmp.txt`, `_with_stress.txt` | Hourly CSV, daily upwelling-index CSV, season JSON per year |
| Figure label | Most negative value of the cumulative curve | Value at the end of the season |

## 1. Scope and data acquisition

**Original.** Oregon only. For each year the user downloads NDBC files by hand and places them in a
`<year>/` folder: the yearly or concatenated monthly `nwpo3_<year>.txt`, plus optionally a
`realtime.txt` made from the 45-day realtime feed. The two files are concatenated without removing
overlapping rows. File paths are relative to the script (`../<year>/`).

**Current.**
- Two locations, configured in `data_sources.json`, `pathdirs.json` and `data_specs.json`.
- `data_download.py` downloads every yearly archive file NDBC has for the station. For years without
  an archive file, it downloads the last 12 completed months, using finished files where available and
  NDBC's provisional files for the newest months.
- Downloading and processing are separate steps (`--process download` / `process` / `plot` / `all`),
  so results can be recalculated without downloading again.

**Difference to be aware of.** The current version does **not** use the 45-day realtime feed, and
skips the month in progress. The original's current-year figures are therefore more up to date (to
within hours), and can include days that NDBC's provisional monthly files lack. For example, the
provisional October 2026 file starts on 10 October, so 1–9 October 2026 are missing in the current
version.

## 2. Data cleaning

| | Original | Current |
|---|---|---|
| `MM` (missing, realtime files) | Replaced with NaN | Replaced with NaN |
| `99` | Replaced with NaN in **every** column, so valid 99° wind directions are also removed | Wind speed ≥ 99 only; 99° directions are kept |
| `999` wind direction (missing) | Not replaced; treated as a real direction | Replaced with NaN |
| Calm records (0°, 0 m/s) | Kept as zero wind | Treated as missing |
| Files before 2007 (no units header row) | Misread (always skips one header row) | Read correctly |
| Very old files (2-digit years, other column names) | Not supported | Supported |

In 2024 the calm records alone (130 hourly values at NWPO3) pull daily means toward zero in the
original. This is the main reason the two versions' 2024 CUI differs by about 1% (Section 9).

## 3. Wind stress

Both versions use the Large & Pond (1981) drag coefficient with constant air density (1.22 kg/m³).
The current version fixes an argument-order slip in `wind_stress.stress`, which has no effect on the
numbers because the Large & Pond formula does not use air temperature.

**Main change: rotation to the coastline.** The original uses the north–south wind component (*v*)
as the alongshore wind. The current version rotates the wind by `coastal_orientation` (degrees the
coastline is turned anticlockwise from north) and uses the alongshore component:

```
alongshore = v·cos α − u·sin α
```

- **Oregon:** α = 0°, so the result is identical to the original.
- **Washington:** α = 30°. The coast at Destruction Island runs NNW–SSE, so summer northwesterlies now
  count in full. This roughly **doubles** the Washington CUI compared with using *v* alone.

## 4. Daily values and data gaps

| | Original | Current |
|---|---|---|
| Gaps of up to 3 days | Filled by linear interpolation | Not filled |
| Longer gaps | Left as NaN; `nancumsum` skips them in the figure. The `<year>.txt` cumulative column still uses `cumsum`, so it becomes NaN after a gap | Missing days add nothing; the season is found from valid days only |
| Gaps in figures | Line drawn straight across | Cumulative line broken where more than 7 days in a row are missing |
| Rounding of daily stress | 3 decimals, before detection and summing. Days with \|stress\| < 0.0005 become exactly 0 and count as zero crossings | 6 decimals |

## 5. Finding the upwelling season (the main change)

### Original: threshold tests on runs of daily stress

1. Group consecutive days of **negative** stress into runs.
2. A run qualifies if it spans at least `min_duration` (7 days) **and** reaches `upwell_threshold`
   (−0.075 N/m²), **or** if any day reaches `max_threshold` (−0.1 N/m²).
3. The **spring transition** is the first day of the first qualifying run.
4. Starting there, group runs of **positive** stress. The first that spans at least 7 days and reaches
   `downwell_threshold` (+0.025 N/m²) ends the season. If none qualifies, the season runs to the end of
   the data. If no spring run qualifies at all, the whole year is used.

Consequences seen in the data:
- **Any day with stress ≥ 0 ends a run**, even +0.001. In years when spring winds come in short bursts,
  no run qualifies until summer. Oregon 2026, for example, gets a mid-June start, which is why the
  original now hard-codes a manual 25 March start.
- **"7 days" requires 8 consecutive days**, because span is measured as last day minus first day.
- **Near misses fail outright** (e.g. a run reaching −0.0996 against the −0.1 limit).

### Current: largest net drop of the cumulative stress

1. Sum the daily stress from 1 January. The curve rises during winter downwelling and falls during
   upwelling.
2. The season is the period over which this curve **falls the most** (the "maximum drawdown").
   - Spring transition = the day after its peak.
   - Fall transition = the day after its low point (the first day after the season).
3. Reject the season if the net drop is too small (`min_net_drop`) or it is shorter than
   `min_season_days`.
4. For Oregon only, the run tests above may shift each date by up to 14 days (`refine_days`).
   Washington uses the pure cumulative result.
5. For Washington only, daily stress is capped at ±0.085 N/m² **when finding the dates**
   (`stress_cap`, provisional), so a few strong storms can't outweigh many weak upwelling days. The
   reported CUI still uses the uncapped stress.
6. Flags are attached for review: `AMBIGUOUS_START`/`AMBIGUOUS_END`, `PROVISIONAL_END`,
   `GAPS_NEAR_START`/`GAPS_NEAR_END`, `LOW_COVERAGE`, `UNUSUAL_START`, `MANUAL_START`.

Why: a single brief reversal can't delay the season, no thresholds decide the start, and the season
never contains net downwelling that climbs back above its starting level. In years when the original
works well, both methods agree (Section 9).

**Date convention.** Both versions report the spring transition as the first day of the season. The
original's "Fall Transition Day" is the **last** day of the season; the current version's fall
transition is the **first day after** it. So an original fall date of 10 October matches a current
fall transition of 11 October.

## 6. Manual start date

| | Original | Current |
|---|---|---|
| How it is set | Edit `MANUAL_START_DATE` in `find_upwell.py` | `--start-date YYYY-MM-DD` (or `MM-DD`) on the command line |
| Scope | **One** date, applied to whichever year is run. Processing any other year while it is set raises an error (date outside the data) | Stored per location **and** per year in `data_specs.json`; never applies to other years |
| End of season | First qualifying positive run after the start | Lowest point of the cumulative curve after the start |
| Removing it | Edit the file back to `None` | `--clear-start-date` |
| Shown on figure | No | "Start set manually (date)" label and `MANUAL_START` flag |

## 7. Climatology (new)

The original has no climatology. The current version (`climatology.py`) builds one per location from
all complete years with at least 80% data coverage:
- mean and standard deviation of daily stress for each calendar day;
- the climatological upwelling season (the same detection applied to the mean year) and its intensity;
- the mean ± standard deviation of the cumulative stress over that season;
- each year's own season, for comparison.

Figures can show it as a dashed line with a gray ±1 standard deviation band (`--climatology`).

| | Climatological season | CUI (N/m²·days) |
|---|---|---|
| Oregon (1985–2025, 41 years) | 28 Apr → 26 Sep | −2.45 ± 0.82 |
| Washington (1985–2024, 37 years) | 6 May → 14 Sep | −1.31 ± 1.09 |

## 8. Outputs and figures

**Files.**
- **Original:** `<year>/<year>.txt` has a header with the spring and fall transition days, then
  yearday, daily stress and cumulative stress. `<year>_tmp.txt` and `<year>_with_stress.txt` are
  intermediate tables.
- **Current:** `data/<loc>_data/year_csv/` (hourly wind, rotated components and stress),
  `upwelling_index/<stn>_<year>_cui.csv` (daily stress, season flag and cumulative stress) and
  `<stn>_<year>_season.json` (transitions, CUI, flags).
- **Not yet reproduced:** the original's `<year>.txt` format. Anything downstream that reads it needs
  updating or a compatible export.

**Figures.**

| | Original | Current |
|---|---|---|
| Number shown | **Minimum** of the cumulative curve | Value **at the end** of the season. The two differ when the curve rises before the season ends; for Oregon 2025 the original showed −4.681 at its minimum, but the season ended at −4.32 |
| Lower-panel y-axis | Fixed −4…0 (−5…0 below −4.4) | Fixed −5…0 for every figure |
| "PRELIMINARY" label | Hard-coded to 2026 | Current year, automatically |
| File name | `figures/cui_<year>_<timestamp>.png` (new file each run) | `figures/<loc>/<loc>_cui_<year>.png` (replaced each run) |
| Additions | — | Climatology overlay (optional), gaps in the cumulative line, manual-start label, "No upwelling period detected" when there is no season |

## 9. Effect on results (Oregon)

| Year | Original | Current | Main reasons |
|---|---|---|---|
| 2024 | 30 Mar – 10 Oct, −3.359 | 30 Mar – 10 Oct, −3.400 | Same dates. CUI differs by about 1%, mostly from the calm-record handling (Section 2) |
| 2025 | 11 Apr – 7 Oct, −4.32 (data ended 7 Oct, so the end is a fallback) | 12 Apr – 27 Sep, −4.51 | The current version had the full year of data; spring date differs by one day |
| 2026 | 25 Mar (manual) – 19 Oct (end of data), −3.20 | 21 Mar – 22 Oct, −2.92, preliminary | The current start is automatic. The current version lacks 1–9 October (not yet in NDBC's monthly files), and its October data end later |

Dates above are the first and **last** days of the season for both versions, for comparison.

For **Washington** there is no original to compare with. Its results also depend on the provisional
choices described above (30° rotation and ±0.085 stress cap).
