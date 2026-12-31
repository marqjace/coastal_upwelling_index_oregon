# Cumulative Upwelling Index (CUI)

Calculates and plots the yearly Cumulative Upwelling Index for the Oregon and Washington coasts
from NOAA National Data Buoy Center (NDBC) wind observations.

| Location     | NDBC station                                                              |
|--------------|---------------------------------------------------------------------------|
| `oregon`     | [NWPO3](https://www.ndbc.noaa.gov/station_history.php?station=nwpo3) – Newport, OR |
| `washington` | [DESW1](https://www.ndbc.noaa.gov/station_history.php?station=desw1) – Destruction Island, WA |

Hourly winds are rotated to the local coastline, converted to alongshore wind stress, averaged to
daily values, and summed over the detected upwelling season. Negative stress (equatorward wind) is
upwelling-favorable, so the CUI is reported as a negative number in N/m²·days.

The original code was written by Jace Marquardt (Oregon State University). The method was revised by
Seth Travis (University of Washington Applied Physics Laboratory, UW-APL).

## Requirements

Python 3.10+. The easiest way is the conda environment in [environment.yml](environment.yml):

```bash
conda env create -f environment.yml
conda activate cui
```

If the file changes later, update with `conda env update -f environment.yml --prune`.
Without conda:

```bash
pip install numpy pandas matplotlib metpy requests beautifulsoup4
```

## Setup

`pathdirs.json` holds the folder paths for your machine. It isn't tracked in git, so create it from
the template and fill in absolute paths:

```bash
cp pathdirs.template.json pathdirs.json
```

```json
{"basedir": "/path/to/coastal_upwelling_index_oregon/",
 "oregon_data": "/path/to/coastal_upwelling_index_oregon/data/oregon_data",
 "washington_data": "/path/to/coastal_upwelling_index_oregon/data/washington_data",
 "figdir": "/path/to/coastal_upwelling_index_oregon/figures"}
```

The scripts stop with a message if the file is missing or any path is left empty.

## Usage

Run from the `scripts/` directory:

```bash
cd scripts
python cui.py <location> <year> [--process all|download|process|plot]
```

Examples:

```bash
python cui.py oregon 2025                        # download data, compute the index, and plot
python cui.py oregon 2025 --process download     # only download/update the raw data
python cui.py oregon 2025 --process process      # recompute from downloaded data, no download
python cui.py washington 2024 --process plot     # re-plot from previously computed results
python cui.py oregon 2024 --process plot --climatology            # add the climatology to the plot
python cui.py washington 2024 --process plot --start-date 04-12   # set the season start manually
```

| `--process` | What it runs | Needs the internet? |
|-------------|--------------|---------------------|
| `all` (default) | download → process → plot | yes |
| `download`  | Downloads or updates the raw NDBC files only | yes |
| `process`   | Recomputes wind stress, the upwelling season and the CUI from the files already downloaded, and updates the stored CSVs (no download) | no |
| `plot`      | Plots from the stored results (needs an existing `upwelling_index` CSV) | no |

Use `process` after changing the detection settings in `data_specs.json`, or after updating the
scripts, to bring the stored results up to date without downloading again.

Other options:

- `--climatology`: draws the climatology on the figure (dashed line with a gray ±1 standard
  deviation band). It is **off by default**. The climatology must first be built with
  `climatology.py` (see below).
- `--start-date YYYY-MM-DD` or `--start-date MM-DD`: sets the start of the upwelling season (the
  spring transition) yourself, for **that location and year only**. The end is still found
  automatically, as the lowest point of the cumulative wind stress after your start date. The figure
  is labelled "Start set manually", and the season is flagged `MANUAL_START`.
  - The date is **saved in `data_specs.json`** under that location's `manual_start_dates`, keyed by
    year (for example `"2024": "2024-04-12"`). Later runs of that year reuse it automatically; other
    years are not affected.
  - Running `--start-date` again for the same year replaces the saved date.
  - `--clear-start-date` removes the saved date for that year, which goes back to the automatic start.
  - With `--process plot`, the index is recomputed from the already-downloaded data whenever a
    manual date is set, saved or cleared, so the figure always matches `data_specs.json`.
- `--verbose`: prints how the season dates were chosen.

Data are downloaded from NDBC automatically:

- **Past years:** the station's yearly historical files. All available years are fetched on the
  first run, and files already on disk are skipped after that.
- **Current year:** monthly files up to the end of last month. The current month is not included,
  and current-year figures are labelled **PRELIMINARY**. If NDBC hasn't yet published the yearly
  file for a year that just ended, that year's monthly files are used instead.

## Outputs

For each location (`<stn>` is the lowercase station ID):

| Path | Contents |
|------|----------|
| `data/<loc>_data/historical/<stn>_<YYYY>.txt` | Raw NDBC yearly files |
| `data/<loc>_data/recent/<stn>_<YYYYMM>.txt` | Raw NDBC monthly files for the current year |
| `data/<loc>_data/year_csv/<stn>_<YYYY>.csv` | Hourly wind, U/V components, and wind stress |
| `data/<loc>_data/upwelling_index/<stn>_<YYYY>_cui.csv` | Daily stress, upwelling flag, cumulative stress |
| `data/<loc>_data/climatology/` | Climatology files (see below) |
| `figures/<loc>/<loc>_cui_<YYYY>.png` | Two-panel figure: daily wind stress and cumulative upwelling |

## Climatology

`climatology.py` builds a climatological ("average") year from all complete historical years.
Run it from `scripts/` when a new full year becomes available:

```bash
python climatology.py oregon
python climatology.py washington --start-year 1991 --end-year 2020   # optional fixed base period
```

Years with less than 80% of days covered are left out (`--min-coverage` changes this). The output
goes to `data/<loc>_data/climatology/`:

| File | Contents |
|------|----------|
| `<stn>_climatology_stress.csv` | Mean and standard deviation of daily wind stress for each calendar day, plus smoothed versions (`--smooth-days`, default 15) |
| `<stn>_climatology_cui.csv` | Climatological cumulative wind stress (mean ± std across years) over the climatological upwelling season |
| `<stn>_climatology_season.json` | Climatological spring and fall transitions, season length and intensity (CUI), the years used, and summary statistics of the individual years' seasons |
| `<stn>_seasons_by_year.csv` | Each year's own upwelling season, for comparison |

The climatological season is found the same way as each year's, but applied to the average stress
year. Its intensity is weaker than the average of the individual years' intensities, because their
timing varies from year to year. The JSON reports both.

Once these files exist, run `cui.py` with `--climatology` to add the climatology to the figure as a
thin dashed line with a gray ±1 standard deviation band, on both the daily stress panel and the
cumulative panel.

## Rebuilding everything on a new server

These commands rebuild all data, figures and website files for Oregon from scratch (Linux, conda).
For Washington, run the same steps with `washington`, starting the year loops at 1984.

```bash
# 1. Get the code and the environment
git clone https://github.com/marqjace/coastal_upwelling_index_oregon.git && cd coastal_upwelling_index_oregon
git checkout nanoos_edits
conda env create -f environment.yml
conda activate cui

# 2. Create pathdirs.json for this server (not tracked in git; see pathdirs.template.json)
D=$(pwd)
cat > pathdirs.json <<EOF
{"basedir": "$D/",
 "oregon_data": "$D/data/oregon_data",
 "washington_data": "$D/data/washington_data",
 "figdir": "$D/figures"}
EOF

cd scripts
Y=$(date +%Y)

# 3. Download all NDBC data for the station (one call fetches every year)
python cui.py oregon $Y --process download

# 4. Recompute wind stress and the upwelling season for every year (offline)
for y in $(seq 1985 $Y); do python cui.py oregon $y --process process; done

# 5. Build the climatology (complete years only)
python climatology.py oregon

# 6. Make the figures, with the climatology
for y in $(seq 1985 $Y); do python cui.py oregon $y --process plot --climatology; done

# 7. Build the website folder (cui_list.json, cui_info.json, figures, CSVs, txt files)
python make_web_index.py --base-url https://data.nanoos.org/wd/cui --output ../web
```

Notes:

- The detection settings, including manual start dates such as Oregon 1989, come from the committed
  `data_specs.json`, so the server reproduces the same results.
- Step 5 must run before step 6, so that the figures can include the climatology.
- Step 7 builds `web/` for every location that has figures.
- Afterwards, a routine update of the current year needs only two commands:

  ```bash
  python cui.py oregon $Y --climatology          # download, process and plot
  python make_web_index.py --base-url https://data.nanoos.org/wd/cui --output ../web
  ```

## Configuration

- `data_sources.json`: station ID and NDBC URLs for each location.
- `data_specs.json`: upwelling-season detection settings for each location (see below).

## How the upwelling season is found

[METHOD.md](METHOD.md) explains the reasoning behind the method step by step, and
[CHANGES.md](CHANGES.md) lists how it differs from the original scripts at
[github.com/marqjace/cui](https://github.com/marqjace/cui). In short, daily wind
stress is summed from 1 January. The upwelling season is the period with the **largest
net drop** in that running total:

- **Spring transition:** the day after the running total peaks.
- **Fall transition:** the day after it reaches its lowest point (the first day after the season).

The settings in `data_specs.json` control the rest:

| Setting | Meaning |
|---------|---------|
| `min_net_drop` | Smallest net drop (N/m²·days) that counts as an upwelling season |
| `min_season_days` | Shortest season, in days |
| `refine_days` | How far (days) sustained-wind-event tests may shift each transition; `0` disables |
| `min_duration`, `upwell_threshold`, `max_threshold`, `downwell_threshold` | Sustained-event tests used for that shift |
| `ambiguity_ratio` | Flags a year when a separate drop before or after the season is at least this fraction of the main one |
| `typical_start_doy` | Normal range of spring-transition yeardays; starts outside it are flagged |
| `min_coverage` | Fraction of March–October days that must have data; lower coverage is flagged |
| `coastal_orientation` | Degrees the coastline is rotated anticlockwise (toward the west) from true north. The wind is rotated by this angle so that only the alongshore part drives the upwelling index. Oregon 0 (coast runs north–south); Washington 30 (coast runs NNW–SSE). Changing it requires `--process process` for every year and rebuilding the climatology. |
| `stress_cap` | Optional (Washington: 0.085 N/m², provisional). When finding the season dates, daily stress is limited to ±this value, so a few strong storms can't outweigh many days of weak upwelling-favourable winds. The reported CUI still uses the full stress values. |

Years that need a closer look print a `WARNING` with one or more flags: `AMBIGUOUS_START`,
`AMBIGUOUS_END`, `PROVISIONAL_END` (data ends before the season does), `GAPS_NEAR_START`,
`GAPS_NEAR_END`, `LOW_COVERAGE` and `UNUSUAL_START`. Add `--verbose` to see how the dates were chosen.

## Scripts

| File | Purpose |
|------|---------|
| `scripts/cui.py` | Main pipeline (download, process, compute index, plot) |
| `scripts/data_download.py` | Downloads the raw NDBC data; used by `cui.py`, or run on its own with `python data_download.py <location> [--overwrite]` |
| `scripts/find_upwell.py` | Finds the upwelling season (see above) |
| `scripts/climatology.py` | Builds the climatological wind stress year and upwelling season |
| `scripts/make_web_index.py` | Builds the website directory: `cui_list.json` (live/staging list of locations) and a `cui_info.json` per location listing each year's figure, data files and season. Fills `web/<location>/` with only the figures, the CUI CSVs and a `<year>.txt` upwelling-index file in the [NANOOS text format](https://www.nanoos.org/products/cui_oregon/data/2025.txt), ready to upload. Set the web location with `--base-url` |
| `scripts/wind_stress.py` | Wind stress (Large & Pond drag), adapted from [python-airsea](https://github.com/pyoceans/python-airsea) |

## Legacy workflow

The original Oregon-only workflow processed a hand-assembled `nwpo3_<year>.txt` (plus an optional
45-day `realtime.txt`) kept in a per-year folder. Those folders and `cui_test.py` have been removed;
they remain in the git history. `cui.py` replaces that workflow.

## Credits

Original script by Jace Marquardt (Oregon State University); season-detection method revised by Seth Travis (University of Washington Applied Physics Laboratory). Wind stress functions adapted from
Filipe Fernandes ([@ocefpaf](https://github.com/ocefpaf)).
