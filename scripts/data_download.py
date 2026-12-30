# data_download.py
# Downloads NDBC standard meteorological (stdmet) data for one station.
#
# Called by cui.py (--process download / all); can also be run on its own:
#   python data_download.py oregon [--overwrite]
#
# Layout written under <data_basedir> (from pathdirs.json, e.g. data/oregon_data/):
#   historical/<stn>_<YYYY>.txt     one file per complete year (NDBC yearly archive)
#   recent/<stn>_<YYYYMM>.txt       monthly files for years without a yearly file yet
#   recent/<stn>_<YYYYMM>.txt.provisional
#                                   marker: that month came from NDBC's provisional source and is
#                                   re-downloaded on every run until the final version appears
#
# This module deliberately has no dependency on cui.py (cui.py imports it); callers pass the
# station name and data directory.

import os
import re
import argparse
from datetime import datetime
from urllib.parse import urljoin

import bs4
import requests

NDBC_DATA_URL = 'https://www.ndbc.noaa.gov/data/'
NDBC_VIEW_URL = 'https://www.ndbc.noaa.gov/view_text_file.php'
MONTH_KEYS = {1: 'Jan', 2: 'Feb', 3: 'Mar', 4: 'Apr', 5: 'May', 6: 'Jun',
              7: 'Jul', 8: 'Aug', 9: 'Sep', 10: 'Oct', 11: 'Nov', 12: 'Dec'}


def _list_files(dir_url: str) -> set[str]:
    """File names linked from an NDBC directory listing."""
    resp = requests.get(dir_url, timeout=20)
    resp.raise_for_status()
    soup = bs4.BeautifulSoup(resp.text, "html.parser")
    return {a['href'].rsplit('/', 1)[-1] for a in soup.find_all('a', href=True)}


def _get_file_fromurl(url: str, dest_path: str) -> bool:
    """Download `url` to `dest_path`; return True on success."""
    try:
        resp = requests.get(url, stream=True, timeout=30)
        resp.raise_for_status()
        with open(dest_path, 'wb') as out:
            for chunk in resp.iter_content(chunk_size=8192):
                if chunk:
                    out.write(chunk)
    except Exception as exc:
        print(f"Failed to download {url}: {exc}")
        return False
    return True


def _first_data_yearmonth(path: str):
    """Return (year, month) of the first data row in an NDBC stdmet text file, or None."""
    try:
        with open(path, 'r') as fh:
            for line in fh:
                if line.strip() and not line.startswith('#'):
                    fields = line.split()
                    return int(fields[0]), int(fields[1])
    except Exception:
        pass
    return None


def download_historical(station_name: str, historic_dir: str, overwrite: bool = False) -> tuple[list[int], list[str]]:
    """Download every yearly archive file NDBC has for the station.

    Returns (years available at NDBC, paths downloaded in this call). Existing files are skipped
    unless `overwrite`.
    """
    stn = station_name.lower()
    os.makedirs(historic_dir, exist_ok=True)
    pattern = re.compile(rf'^{re.escape(stn)}h(\d{{4}})\.txt\.gz$')
    names = _list_files(urljoin(NDBC_DATA_URL, 'historical/stdmet/'))
    years = sorted(int(m.group(1)) for n in names if (m := pattern.match(n)))

    saved = []
    for year in years:
        dest_path = os.path.join(historic_dir, f"{stn}_{year}.txt")
        if os.path.exists(dest_path) and not overwrite:
            print(f"Skipping existing file: {dest_path}")
            continue
        url = f"{NDBC_VIEW_URL}?filename={stn}h{year}.txt.gz&dir=data/historical/stdmet/"
        print(f"Downloading {url} -> {dest_path}")
        if _get_file_fromurl(url, dest_path):
            saved.append(dest_path)
    return years, saved


def remove_superseded_recent(station_name: str, recent_dir: str, historical_years: list[int]) -> None:
    """Delete recent/ monthly files (and markers) for years that now have a yearly archive file."""
    if not os.path.exists(recent_dir):
        return
    stn = station_name.lower()
    for fname in os.listdir(recent_dir):
        if any(fname.startswith(f"{stn}_{y}") for y in historical_years):
            fpath = os.path.join(recent_dir, fname)
            try:
                os.remove(fpath)
                print(f"Removed recent file replaced by historical data: {fpath}")
            except Exception as exc:
                print(f"Failed to remove recent file '{fpath}': {exc}")


def download_recent(station_name: str, recent_dir: str, historical_years: list[int],
                    overwrite: bool = False, now: datetime | None = None) -> list[str]:
    """Download monthly files for the last 12 completed months not covered by a yearly archive.

    NDBC keeps one file per calendar month in data/stdmet/<Mon>/, covering the most recent
    occurrence of that month, in one of two forms:
      - final:       <stn><m><YYYY>.txt.gz   (m = 1-9, a, b, c)
      - provisional: <stn>.txt               (newest month(s), not yet finalized; undated name)
    Which month is newest depends on NDBC's processing lag (e.g. on Dec 1 the newest month may be
    October, with Nov/ and Dec/ empty), so every month is checked for both forms rather than
    assuming the previous month is the newest. Walking back 12 months means December is still
    fetched when run in January. The current, in-progress month is not downloaded.

    Returns the paths downloaded in this call.
    """
    stn = station_name.lower()
    os.makedirs(recent_dir, exist_ok=True)
    now = now or datetime.now()

    recent_months = []
    for offset in range(1, 13):
        total = now.year * 12 + (now.month - 1) - offset
        recent_months.append((total // 12, total % 12 + 1))
    recent_months.reverse()

    saved = []
    for data_year, month in recent_months:
        if data_year in historical_years:
            continue

        month_dir_url = urljoin(NDBC_DATA_URL, f'stdmet/{MONTH_KEYS[month]}/')
        names = _list_files(month_dir_url)
        monthcode = f"{month}" if month < 10 else chr(ord('a') + (month - 10))
        final_name = f"{stn}{monthcode}{data_year}.txt.gz"
        provisional_name = f"{stn}.txt"

        dest_path = os.path.join(recent_dir, f"{stn}_{data_year}{month:02d}.txt")
        # Marks a local file that came from the provisional source, so it is refreshed
        # until the final version is published.
        marker_path = dest_path + '.provisional'

        if final_name in names:
            src_url = f"{NDBC_VIEW_URL}?filename={final_name}&dir=data/stdmet/{MONTH_KEYS[month]}/"
            provisional = False
            if os.path.exists(dest_path) and not os.path.exists(marker_path) and not overwrite:
                print(f"Skipping existing file: {dest_path}")
                continue
        elif provisional_name in names:
            src_url = f"{month_dir_url}{provisional_name}"
            provisional = True   # always re-downloaded: NDBC may still update it
        else:
            print(f'No data available for {data_year}-{month:02d}, skipping...')
            continue

        print(f"Downloading {'provisional' if provisional else 'final'} {data_year}-{month:02d}: "
              f"{src_url} -> {dest_path}")
        tmp_path = dest_path + '.part'
        if not _get_file_fromurl(src_url, tmp_path):
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
            continue

        # The provisional file's name carries no date, so confirm it is the expected month
        found = _first_data_yearmonth(tmp_path)
        if found != (data_year, month):
            print(f"   Warning: {src_url} contains data for {found}, expected "
                  f"{(data_year, month)}; not saved.")
            os.remove(tmp_path)
            continue

        os.replace(tmp_path, dest_path)
        saved.append(dest_path)
        if provisional:
            open(marker_path, 'w').close()
        elif os.path.exists(marker_path):
            os.remove(marker_path)
            print("   Replaced provisional data with the final version.")
    return saved


def download_station_data(station_name: str, data_basedir: str, overwrite: bool = False) -> list[str]:
    """Download/update all historical and recent stdmet files for one station.

    Returns the paths downloaded in this call.
    """
    historic_dir = os.path.join(data_basedir, 'historical')
    recent_dir = os.path.join(data_basedir, 'recent')
    years, saved = download_historical(station_name, historic_dir, overwrite)
    remove_superseded_recent(station_name, recent_dir, years)
    saved += download_recent(station_name, recent_dir, years, overwrite)
    print(f"Download complete for {station_name.upper()}: {len(saved)} file(s) downloaded.")
    return saved


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Download NDBC stdmet data for a CUI location")
    parser.add_argument("location", type=str, choices=["oregon", "washington"], help="Location to download")
    parser.add_argument("--overwrite", action="store_true", help="Re-download files that already exist")
    args = parser.parse_args()

    import cui  # only for the config loaders; imported here to keep the module free of cui at import time
    station = cui.load_datasources()[args.location]['station_name']
    basedir = cui.load_pathdirs()[args.location + '_data']
    download_station_data(station, basedir, args.overwrite)
