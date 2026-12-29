# make_web_index.py
# Builds the JSON directory a website uses to find the CUI plots and data files, modelled on
# NANOOS's uav_list.json / glider_info.json:
#
#   cui_list.json                     top level: "live" and "staging" lists, one entry per location
#   <location_id>/cui_info.json       per location: station details, climatology and one entry per year
#
# With --output, it also copies the files into a folder laid out exactly as the JSON describes,
# ready to upload to the web server:
#
#   <output>/cui_list.json
#   <output>/<location_id>/cui_info.json
#   <output>/<location_id>/figures/<loc>_cui_<YYYY>.png
#   <output>/<location_id>/data/<stn>_<YYYY>_cui.csv   daily stress, season flag, cumulative stress
#   <output>/<location_id>/data/<YYYY>.txt             upwelling index in the NANOOS text format
#                                                      (https://www.nanoos.org/products/cui_oregon/data/2025.txt)
#
# Each <output>/<location_id>/ folder is rebuilt from scratch on every run, so it holds only these files.
#
# Usage (from scripts/), offline:
#   python make_web_index.py                                   # writes ../web/
#   python make_web_index.py --base-url https://data.nanoos.org/wd/cui --output ../web
#   python make_web_index.py --staging-only washington         # list a location in staging only
#
# Only files that exist are listed; run it after processing/plotting new years.

import os
import json
import shutil
import argparse
from datetime import datetime

import pandas as pd

import cui

DEFAULT_BASE_URL = "https://data.nanoos.org/wd/cui"   # placeholder: set to the real web location
DATA_SOURCE = "https://www.ndbc.noaa.gov/"


def _fmt3(x) -> str:
    """3-decimal value as written in the NANOOS text files (e.g. 0.011, -0.0); NaN if missing."""
    return "NaN" if pd.isna(x) else str(round(float(x), 3))


def make_cui_txt(cui_csv: str, year: int, season: dict, preliminary: bool, alongshore: bool) -> str:
    """Upwelling index text file in the NANOOS format.

    The fall transition line gives the LAST day of the season (as in the original NANOOS files),
    i.e. the day before this project's fall_transition (the first day after the season).
    """
    ds = pd.read_csv(cui_csv, index_col=0, parse_dates=True)
    component = "Alongshore" if alongshore else "Northward"
    lines = []
    if preliminary:
        lines.append("# PRELIMINARY DATA")
    if season.get('spring_transition'):
        spring = pd.Timestamp(season['spring_transition'])
        last = pd.Timestamp(season['fall_transition']) - pd.Timedelta(days=1)
        lines.append(f"# Spring Transition Day: {spring:%Y-%m-%d %H:%M:%S} ({spring:%j})")
        lines.append(f"# Fall Transition Day: {last:%Y-%m-%d %H:%M:%S} ({last:%j})")
    else:
        lines.append("# Spring Transition Day: NaN (no upwelling season detected)")
        lines.append("# Fall Transition Day: NaN (no upwelling season detected)")
    lines += ["#",
              f"# Column 1: Yearday {year} (UTC)",
              f"# Column 2: {component} Wind Stress (N/m^2)",
              f"# Column 3: Cumulative-from-spring-transition {component} Windstress",
              "#               [ending at fall transition]      (Newtons/m2*days)"]
    in_season = ds['upwelling'].astype(bool) if 'upwelling' in ds else pd.Series(False, index=ds.index)
    for date, row in ds.iterrows():
        if date.year != year:
            continue
        cum = row.get('cumulative_stress') if in_season.loc[date] else float('nan')
        lines.append(f"{date:%j}\t{_fmt3(row['stress'])}\t{_fmt3(cum)}")
    return "\n".join(lines) + "\n"


def _season_entry(year: int, loc: str, stn: str, data_basedir: str, figdir: str, current_year: int):
    """(cui_info.json entry, files to copy, text files to write) for one year, or None without a figure."""
    fig = os.path.join(figdir, loc, f"{loc}_cui_{year}.png")
    if not os.path.exists(fig):
        return None
    idx_dir = os.path.join(data_basedir, 'upwelling_index')
    csv_path = os.path.join(idx_dir, f"{stn}_{year}_cui.csv")
    json_path = os.path.join(idx_dir, f"{stn}_{year}_season.json")
    season = {}
    if os.path.exists(json_path):
        with open(json_path) as fh:
            season = json.load(fh)
    flags = season.get('flags', [])
    preliminary = year >= current_year or 'PROVISIONAL_END' in flags
    files = [(fig, f"figures/{os.path.basename(fig)}")]
    texts = {}
    if os.path.exists(csv_path):
        files.append((csv_path, f"data/{os.path.basename(csv_path)}"))
        # Label the stress "Alongshore" if the hourly data were rotated to the coast
        yc = os.path.join(data_basedir, 'year_csv', f"{stn}_{year}.csv")
        rotated = os.path.exists(yc) and cui.year_csv_orientation(pd.read_csv(yc, nrows=5)) != 0
        texts[f"data/{year}.txt"] = make_cui_txt(csv_path, year, season, preliminary, rotated)
    entry = {
        "year": year,
        "figure": files[0][1],
        "cui_file": f"data/{os.path.basename(csv_path)}" if os.path.exists(csv_path) else None,
        "txt_file": f"data/{year}.txt" if texts else None,
        "has_season": season.get('spring_transition') is not None,
        # spring = first day of the season; fall = first day AFTER the season (see METHOD.md).
        # The txt file's "Fall Transition Day" is the last day of the season instead.
        "spring_transition": season.get('spring_transition'),
        "fall_transition": season.get('fall_transition'),
        "cui": season.get('cui'),
        "cui_units": "N/m^2 days",
        "manual_start": season.get('manual_start', False),
        "preliminary": preliminary,
        "flags": flags,
    }
    return entry, files, texts


def build_location(loc: str, base_url: str, current_year: int):
    """Return (list entry, cui_info dict, [(source path, relative destination)], {relative path: text})."""
    sources = cui.load_datasources()[loc]
    pathdirs = cui.load_pathdirs()
    spec = cui.load_dataspecs()[loc]
    stn = sources['station_name'].lower()
    data_basedir, figdir = pathdirs[loc + '_data'], pathdirs['figdir']

    files: list[tuple[str, str]] = []
    texts: dict[str, str] = {}
    years = []
    fig_dir = os.path.join(figdir, loc)
    candidate_years = sorted({int(f[-8:-4]) for f in os.listdir(fig_dir)
                              if f.startswith(f"{loc}_cui_") and f[-8:-4].isdigit() and f.endswith('.png')}) \
        if os.path.isdir(fig_dir) else []
    for year in candidate_years:
        result = _season_entry(year, loc, stn, data_basedir, figdir, current_year)
        if result is None:
            continue
        entry, year_files, year_texts = result
        years.append(entry)
        files += year_files
        texts.update(year_texts)

    # Climatology summary (optional; its files are not published)
    climatology = None
    clim_dir = os.path.join(data_basedir, 'climatology')
    meta_path = os.path.join(clim_dir, f"{stn}_climatology_season.json")
    if os.path.exists(meta_path):
        with open(meta_path) as fh:
            meta = json.load(fh)
        cs = meta.get('climatological_season', {})
        used = meta.get('years_used', [])
        climatology = {
            "years": [used[0], used[-1]] if used else None,
            "n_years": len(used),
            "spring_transition": cs.get('spring_transition'),   # MM-DD
            "fall_transition": cs.get('fall_transition'),       # MM-DD
            "length_days": cs.get('length_days'),
            "cui": cs.get('intensity_cui'),
            "cui_std": cs.get('intensity_cui_std'),
        }

    # Orientation the published results were actually computed with (recorded in the hourly files),
    # which can differ from data_specs.json if the settings changed since the last processing run
    orientation = float(spec.get('coastal_orientation', 0))
    csv_dir = os.path.join(data_basedir, 'year_csv')
    if years and os.path.exists(os.path.join(csv_dir, f"{stn}_{years[-1]['year']}.csv")):
        orientation = cui.year_csv_orientation(
            pd.read_csv(os.path.join(csv_dir, f"{stn}_{years[-1]['year']}.csv"), nrows=5))
        if orientation != float(spec.get('coastal_orientation', 0)):
            print(f"   WARNING: {loc} results were computed with coastal_orientation {orientation} deg, "
                  f"but data_specs.json now says {spec.get('coastal_orientation', 0)} deg.")

    location_dir = f"{base_url.rstrip('/')}/{{location_id}}"
    list_entry = {
        "location_id": loc,
        "Title": sources.get('title', loc.capitalize()),
        "platform_type": "cui",
        "station": sources['station_name'],
        "active": True,
        "data_source": DATA_SOURCE,
        "location_directory_template": location_dir,
        "location_info_file": f"{location_dir}/cui_info.json",
    }
    info = {
        "location_id": loc,
        "Title": list_entry["Title"],
        "station": sources['station_name'],
        "station_page": sources.get('station_page'),
        "coastal_orientation_deg": orientation,
        "updated": datetime.now().strftime('%Y-%m-%dT%H:%M:%S'),
        "first_year": years[0]['year'] if years else None,
        "last_year": years[-1]['year'] if years else None,
        "climatology": climatology,
        "years": years,
    }
    return list_entry, info, files, texts


def main(base_url: str, output: str, staging_only: list[str], live_only: list[str]):
    current_year = datetime.now().year
    locations = list(cui.load_datasources().keys())
    live, staging = [], []
    os.makedirs(output, exist_ok=True)
    for loc in locations:
        entry, info, files, texts = build_location(loc, base_url, current_year)
        if loc not in staging_only:
            live.append(entry)
        if loc not in live_only:
            staging.append(entry)
        # Rebuild the location folder from scratch so it holds only the files listed in cui_info.json
        loc_dir = os.path.join(output, loc)
        if os.path.isdir(loc_dir):
            shutil.rmtree(loc_dir)
        os.makedirs(loc_dir)
        for src, rel in files:
            dest = os.path.join(loc_dir, *rel.split('/'))
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            shutil.copy2(src, dest)
        for rel, text in texts.items():
            dest = os.path.join(loc_dir, *rel.split('/'))
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            with open(dest, 'w', newline='\n') as fh:
                fh.write(text)
        with open(os.path.join(loc_dir, 'cui_info.json'), 'w', newline='\n') as fh:
            json.dump(info, fh, indent=2)
        n_season = sum(y['has_season'] for y in info['years'])
        print(f"{loc}: {len(info['years'])} years ({info['first_year']}-{info['last_year']}), "
              f"{n_season} with a season, {len(files) + len(texts)} files -> {loc_dir}")
    with open(os.path.join(output, 'cui_list.json'), 'w', newline='\n') as fh:
        json.dump({"live": live, "staging": staging}, fh, indent=4)
    print(f"Wrote {os.path.join(output, 'cui_list.json')} (base URL {base_url})")


if __name__ == "__main__":
    here = os.path.dirname(os.path.abspath(__file__))
    parser = argparse.ArgumentParser(description="Build the website JSON directory for the CUI plots and data")
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL,
                        help=f"Web location that will hold the output folder (default: {DEFAULT_BASE_URL})")
    parser.add_argument("--output", default=os.path.join(here, '..', 'web'),
                        help="Folder to write the JSON and copied files to (default: ../web)")
    parser.add_argument("--staging-only", nargs='*', default=[], metavar="LOCATION",
                        help="Locations to list under 'staging' but not 'live'")
    parser.add_argument("--live-only", nargs='*', default=[], metavar="LOCATION",
                        help="Locations to list under 'live' but not 'staging'")
    args = parser.parse_args()
    main(args.base_url, os.path.abspath(args.output), args.staging_only, args.live_only)
