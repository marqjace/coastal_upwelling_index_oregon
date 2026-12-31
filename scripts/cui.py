# Cumulative Upwelling Index Calculation Script

# Created on 2024-10-07 by Jace Marquardt - Oregon State University
# Last Updated 2025-12-11

# Wind Stress Functions by Filipe Fernandes (https://github.com/ocefpaf)


# Imports 
import os
import re
import calendar
import argparse
import numpy as np
import matplotlib
import matplotlib.pyplot as plt
from datetime import datetime, timedelta
import pandas as pd
import metpy
import metpy.calc
from metpy.units import units
import wind_stress
import json
from find_upwell import find_upwell
import data_download

def load_pathdirs(pathdirs_file: str = os.path.join(os.path.dirname(__file__), '..', 'pathdirs.json')) -> dict:
    """Load directory paths from pathdirs.json (machine-specific, not tracked in git).

    Create it by copying pathdirs.template.json and filling in absolute paths.
    """
    pathdirs_file = os.path.abspath(os.path.expanduser(pathdirs_file))
    template = os.path.join(os.path.dirname(pathdirs_file), 'pathdirs.template.json')
    if not os.path.exists(pathdirs_file):
        raise RuntimeError(f"'{pathdirs_file}' not found. Copy '{template}' to pathdirs.json and fill in "
                           f"the absolute paths for this machine (see README, Setup).")
    try:
        with open(pathdirs_file, 'r') as fh:
            pathdirs = json.load(fh)
    except Exception as exc:
        raise RuntimeError(f"Failed to read pathdirs file '{pathdirs_file}': {exc}")
    empty = [k for k, v in pathdirs.items() if not str(v).strip()]
    if empty:
        raise RuntimeError(f"'{pathdirs_file}' has empty paths for: {', '.join(empty)}. Fill in the absolute "
                           f"paths for this machine (see README, Setup).")
    return pathdirs

def load_datasources(sources_file: str = os.path.join(os.path.abspath(os.path.join(os.path.dirname(__file__),'..')), 'data_sources.json')) -> dict:
    """Load data sources from a JSON file."""
    sources_file = os.path.expanduser(sources_file)
    try:
        with open(sources_file, 'r') as fh:
            sources = json.load(fh)
    except Exception as exc:
        raise RuntimeError(f"Failed to read data sources file '{sources_file}': {exc}")
    return sources

DATASPECS_FILE = os.path.join(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')), 'data_specs.json')

def load_dataspecs(specs_file: str = DATASPECS_FILE) -> dict:
    """Load the per-location detection settings (data_specs.json)."""
    specs_file = os.path.expanduser(specs_file)
    try:
        with open(specs_file, 'r') as fh:
            specs = json.load(fh)
    except Exception as exc:
        raise RuntimeError(f"Failed to read data sources file '{specs_file}': {exc}")
    return specs

def parse_start_date(value: str | None, year: int) -> pd.Timestamp | None:
    """Parse a manual start date given as 'YYYY-MM-DD' or 'MM-DD' (the latter in `year`)."""
    if value is None:
        return None
    value = value.strip()
    try:
        if re.fullmatch(r'\d{2}-\d{2}', value):
            ts = pd.Timestamp(f"{year}-{value}")
        elif re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
            ts = pd.Timestamp(value)
        else:
            raise ValueError
    except Exception:
        raise ValueError(f"Could not read start date '{value}'; use YYYY-MM-DD or MM-DD.")
    if ts.year != year:
        raise ValueError(f"Start date {ts.date()} is not in the year being processed ({year}).")
    return ts.normalize()

def save_dataspecs(specs: dict, specs_file: str = DATASPECS_FILE) -> None:
    """Write data_specs.json, keeping short lists (e.g. typical_start_doy) on one line."""
    text = json.dumps(specs, indent=2)
    text = re.sub(r'\[\s+([^\[\]{}]*?)\s+\]',
                  lambda m: '[' + ', '.join(x.strip() for x in m.group(1).split(',')) + ']', text)
    with open(specs_file, 'w', newline='\n') as fh:  # keep LF line endings on Windows
        fh.write(text + '\n')

def get_manual_start(location: str, year: int, specs: dict | None = None) -> pd.Timestamp | None:
    """Stored manual spring transition for this location AND year, from data_specs.json
    ("manual_start_dates": {"<year>": "YYYY-MM-DD"}). Other years' entries never apply."""
    specs = specs if specs is not None else load_dataspecs()
    stored = specs[location.lower()].get('manual_start_dates', {}).get(str(year))
    if stored is None:
        return None
    try:
        return parse_start_date(stored, year)
    except ValueError as exc:
        raise ValueError(f"Invalid entry manual_start_dates['{year}'] = '{stored}' for {location} "
                         f"in data_specs.json: {exc}")

def set_manual_start(location: str, year: int, start_date: str | None) -> pd.Timestamp | None:
    """Store (or, with start_date=None, remove) the manual start for this location and year only."""
    specs = load_dataspecs()
    loc_spec = specs[location.lower()]
    dates = loc_spec.setdefault('manual_start_dates', {})
    if start_date is None:
        removed = dates.pop(str(year), None)
        if not dates:
            loc_spec.pop('manual_start_dates')
        save_dataspecs(specs)
        print(f"Removed manual start date for {location} {year}" if removed
              else f"No manual start date was stored for {location} {year}")
        return None
    ts = parse_start_date(start_date, year)
    previous = dates.get(str(year))
    dates[str(year)] = str(ts.date())
    loc_spec['manual_start_dates'] = dict(sorted(dates.items()))
    save_dataspecs(specs)
    print(f"Stored manual start date {ts.date()} for {location} {year} in data_specs.json"
          + (f" (replacing {previous})" if previous and previous != str(ts.date()) else ""))
    return ts

def run_find_upwell(df: pd.DataFrame, spec: dict, verbose: bool = False, start_date=None):
    """Call find_upwell with the per-location settings from data_specs.json.

    Optional season-detection keys are passed only if present (find_upwell defaults otherwise).
    `start_date` optionally sets the spring transition manually.
    """
    optional_keys = ['min_net_drop', 'min_season_days', 'refine_days', 'ambiguity_ratio',
                     'typical_start_doy', 'min_coverage', 'stress_cap']
    extra = {k: spec[k] for k in optional_keys if k in spec}
    return find_upwell(df, str(spec['min_duration'])+'D', spec['upwell_threshold'],
                       spec['max_threshold'], spec['downwell_threshold'], verbose=verbose,
                       start_date=start_date, **extra)

def load_climatology(location: str, year: int) -> dict | None:
    """Load the climatology files written by climatology.py, with dates mapped onto `year`.

    Returns None if no climatology exists for `location`. Otherwise a dict with:
      'stress': DataFrame indexed by date (stress_mean_smooth, stress_std_smooth, ...),
      'cui':    DataFrame indexed by date (cumulative_mean, cumulative_std) or None,
      'meta':   contents of the season JSON.
    """
    pathdirs = load_pathdirs()
    data_basedir = pathdirs[location.lower() + '_data']
    stn = load_datasources()[location.lower()]['station_name'].lower()
    climdir = os.path.join(data_basedir, 'climatology')
    stress_file = os.path.join(climdir, f'{stn}_climatology_stress.csv')
    cui_file = os.path.join(climdir, f'{stn}_climatology_cui.csv')
    meta_file = os.path.join(climdir, f'{stn}_climatology_season.json')
    if not (os.path.exists(stress_file) and os.path.exists(meta_file)):
        return None

    def _on_year(df):
        if not calendar.isleap(year):
            df = df[~((df['month'] == 2) & (df['day'] == 29))]
        df = df.copy()
        df.index = pd.to_datetime(dict(year=year, month=df['month'], day=df['day']))
        return df

    clim = {'stress': _on_year(pd.read_csv(stress_file)), 'cui': None}
    if os.path.exists(cui_file):
        clim['cui'] = _on_year(pd.read_csv(cui_file))
    with open(meta_file, 'r') as fh:
        clim['meta'] = json.load(fh)
    return clim

def download_data(location: str, year: int | None = None, overwrite: bool = False) -> list:
    """Download/update the raw NDBC data for `location` (see data_download.py).

    `year` is accepted for call compatibility but not used: all available historical years and
    the recent monthly files are always checked. Returns the paths downloaded in this call.
    """
    location = location.lower()
    sources = load_datasources()
    if location not in sources:
        raise ValueError(f"Location '{location}' not found in data sources.")
    station_name = sources[location]['station_name']
    data_basedir = load_pathdirs()[location + '_data']
    return data_download.download_station_data(station_name, data_basedir, overwrite=overwrite)


def convert_data_to_csv(location: str, year: int) -> pd.DataFrame:
    """Load and concatenate historical and realtime datasets for `year`.

    Returns the combined DataFrame with `time` set as the index (not resampled).
    Also writes a `{year}_tmp.txt` file with the concatenated dataset.
    """

    # Get the data sources location
    if location not in ['oregon', 'washington']:
        raise ValueError(f"Location '{location}' not recognized.")
    pathdirs = load_pathdirs()
    data_basedir = pathdirs[location.lower() + '_data']
    data_sources = load_datasources()
    source = data_sources[location.lower()]

    print(f"\n{datetime.now().strftime('%Y-%b-%d %H:%M:%S')} - Loading and concatenating datasets for {year} at {location} (station name: {source['station_name']})...")

    # Current date
    curdate = datetime.now()
    curyear = curdate.timetuple().tm_year
    curmonth = curdate.timetuple().tm_mon

    # Data columns
    var_columns = ['#YY', 'MM', 'DD', 'hh', 'mm', 'WDIR', 'WSPD', 'GST', 'WVHT', 'DPD', 'APD', 'MWD', 'PRES', 'ATMP', 'WTMP', 'DEWP', 'VIS', 'TIDE']
    unit_columns = ['#yr', 'mo', 'dy', 'hr', 'mn', 'degT', 'm/s', 'm/s.1', 'm', 'sec', 'sec.1', 'degT.1', 'hPa', 'degC', 'degC.1', 'degC.2', 'mi', 'ft']
    var_mapping = dict(zip(var_columns, unit_columns))


    # Helper to normalize column names and ensure required columns exist
    def _normalize_and_check(df: pd.DataFrame, var_mapping: dict, filepath: str | None = None) -> pd.DataFrame:
        df.columns = df.columns.str.strip()
        # Map human var names (WDIR,WSPD,ATMP, etc) to unit column names using var_mapping
        rename_map = {k: v for k, v in var_mapping.items() if k in df.columns}
        if rename_map:
            df = df.rename(columns=rename_map)

        # Now map unit columns to friendly names used downstream
        friendly = {'#yr': 'year', 'YY': 'year', 'YYYY': 'year', 
                    'mo': 'month', 'dy': 'day', 'hr': 'hour', 
                    'mn': 'minute', 'degT': 'wdir', 'degC': 'temp',
                    'WD': 'wdir', 'BAR': 'pres', 'hPa': 'pres',
                    'm/s': 'wspd'}
        df = df.rename(columns={k: v for k, v in friendly.items() if k in df.columns})

        # Required final columns for timestamp and calculations
        required = ['year', 'month', 'day', 'hour', 'minute', 'wdir', 'wspd', 'temp', 'pres']
        missing = [c for c in required if c not in df.columns]
        if missing:
            msg_path = f" in '{filepath}'" if filepath else ''
            print(f"      Warning: missing columns{msg_path}: {missing} -- filling with NaN")
            for c in missing:
                if c == 'minute':
                    df[c] = 0
                else:
                    df[c] = np.nan

        # Adjust years to be in the 20th or 21st century
        if all(df['year'] < 1900):
            df['year'] = df['year'] + 1900

        # Null out NDBC missing-value markers. Realtime files use the string 'MM';
        # numeric sentinels are column-specific (e.g. 99 is a valid wind direction).
        df = df.replace('MM', np.nan)
        for c in ['wdir', 'wspd', 'temp', 'pres']:
            df[c] = pd.to_numeric(df[c], errors='coerce')
        df.loc[(df['wdir'] < 0) | (df['wdir'] > 360), 'wdir'] = np.nan  # 999 = missing
        df.loc[df['wspd'] >= 99, 'wspd'] = np.nan
        df.loc[df['temp'] >= 999, 'temp'] = np.nan
        df.loc[df['pres'] >= 9999, 'pres'] = np.nan
        df.loc[np.logical_and(df['wdir']==0, df['wspd']==0), ['wdir','wspd']] = np.nan

        return df

    # Open first dataset
    if year < 2007:
        hdrcount = 0
    else:
        hdrcount = 1
    # Use the yearly historical file when NDBC has published one; otherwise
    # (current year, or a just-finished year not yet archived) use monthly files.
    hist_path = os.path.join(data_basedir, 'historical', f'{source["station_name"].lower()}_{year}.txt')
    if year < curyear and os.path.exists(hist_path):
        print(f'   Opening historical dataset...')
        ds1 = pd.read_csv(hist_path, sep=r'\s+', header=hdrcount)
        ds1 = _normalize_and_check(ds1, var_mapping, hist_path)
    else:
        print(f'   Opening realtime datasets...')
        recent_dir = os.path.join(data_basedir, 'recent')
        filenames = os.listdir(recent_dir) if os.path.exists(recent_dir) else []
        prefix = f'{source["station_name"].lower()}_{year}'
        # Monthly data files only: <stn>_<YYYYMM>.txt (skip .provisional markers / .part files)
        filenames = sorted(f for f in filenames
                           if f.startswith(prefix) and f.endswith('.txt') and len(f) == len(prefix) + 6)
        if len(filenames) == 0:
            raise FileNotFoundError(f"No historical or recent data files found for {year} "
                                    f"(looked for '{hist_path}' and '{prefix}*' in '{recent_dir}').")
        filepaths = [os.path.join(recent_dir, f) for f in filenames]
        ds1 = None
        for file in filepaths:
            dstemp = pd.read_csv(file, sep=r'\s+', header=hdrcount)
            dstemp = _normalize_and_check(dstemp, var_mapping, file)
            if ds1 is None:
                ds1 = dstemp
            else:
                ds1 = pd.concat([ds1, dstemp], ignore_index=True)

    # Now standardize timestamp fields and sort
    # (No inplace=True anywhere: it is deprecated from pandas 3.1, PDEP-8)
    ds1['time'] = pd.to_datetime(ds1[['year', 'month', 'day', 'hour', 'minute']])
    ds = ds1.sort_values(by=['time']).reset_index(drop=True).set_index('time')

    # Drop columns depending on year (preserve behavior)
    common_drop = ['year', 'month', 'day', 'hour', 'minute', 'sec', 'sec.1', 'BAR', 'hPa', 'degC.1', 'degC.2', 'ft', 'degT.1', 'm', 'm/s.1']
    extra_drop = ['mi', 'nmi', 'deg']
    to_drop = common_drop + extra_drop
    cols_to_drop = [c for c in to_drop if c in ds.columns]
    if cols_to_drop:
        ds = ds.drop(columns=cols_to_drop)

    # Calculate wind components and convert to stress
    print(f"   Calculating wind components and converting to stress...")
    orientation = float(load_dataspecs()[location.lower()].get('coastal_orientation', 0.0))
    ds = calculate_wind_stress(ds, year, coastal_orientation=orientation)


    # Export concatenated dataset
    savedir = os.path.join(data_basedir,'year_csv')
    if not(os.path.exists(savedir)):
        os.makedirs(savedir, exist_ok=True)
    savepath = os.path.join(savedir, f'{source["station_name"].lower()}_{year}.csv')
    print(f"{datetime.now().strftime('%Y-%b-%d %H:%M:%S')} - Exporting concatenated dataset as '{savepath}'...\n")
    ds.to_csv(savepath, index=True)

    return


def rotate_to_coast(u, v, coastal_orientation: float = 0.0):
    """Rotate east/north wind components into cross-shore/alongshore components.

    coastal_orientation (degrees): angle of the coastline rotated ANTICLOCKWISE (toward the west)
    from true north. 0 = coast runs N-S; 30 = coast runs NNW-SSE, so poleward alongshore points
    toward 330 deg and equatorward toward 150 deg.

    Returns (cross_shore, alongshore):
        alongshore  = v*cos(a) - u*sin(a)   positive = poleward along the coast
        cross_shore = u*cos(a) + v*sin(a)   positive = onshore (for these west-facing coasts)
    """
    a = np.deg2rad(coastal_orientation)
    alongshore = np.asarray(v) * np.cos(a) - np.asarray(u) * np.sin(a)
    cross_shore = np.asarray(u) * np.cos(a) + np.asarray(v) * np.sin(a)
    return cross_shore, alongshore

def year_csv_orientation(ds: pd.DataFrame) -> float:
    """Coastal orientation a year_csv DataFrame was computed with (0 for files made before the
    coastal_orientation column existed, which used north-south as alongshore)."""
    if 'coastal_orientation' in ds.columns and ds['coastal_orientation'].notna().any():
        return float(ds['coastal_orientation'].dropna().iloc[0])
    return 0.0

def calculate_wind_stress(ds: pd.DataFrame, year: int, coastal_orientation: float = 0.0):
    """Calculate wind components, rotate them to the coast, and convert the alongshore
    component to wind stress.

    coastal_orientation: see rotate_to_coast (0 = alongshore is north-south).
    Returns the DataFrame with wdir, ucomp/vcomp (east/north), cross_shore/alongshore,
    stress (alongshore wind stress, N/m^2) and coastal_orientation columns.
    """
    # Create variables for wind direction, wind speed, and air temperature
    wdir = ds['wdir'].values
    wspeed = ds['wspd'].values
    temp = ds['temp'].values

    # Calculate U,V wind components
    ucomp = []
    vcomp = []
    for d, s in zip(wdir, wspeed):
        u, v = metpy.calc.wind_components(float(s) * units('m/s'), float(d) * units.deg)
        ucomp.append(u.magnitude)
        vcomp.append(v.magnitude)
    print(f"      ...Calculating wind components...")

    ucomp = pd.DataFrame(ucomp, columns=['ucomp'], index=ds.index)
    vcomp = pd.DataFrame(vcomp, columns=['vcomp'], index=ds.index)
    ds['ucomp'] = np.round(ucomp, 4)
    ds['vcomp'] = np.round(vcomp, 4)

    # Rotate to coast-relative components (no change when coastal_orientation = 0)
    cross_shore, alongshore = rotate_to_coast(ucomp['ucomp'].to_numpy(), vcomp['vcomp'].to_numpy(),
                                              coastal_orientation)
    ds['cross_shore'] = np.round(cross_shore, 4)
    ds['alongshore'] = np.round(alongshore, 4)

    # Apply the windstress function to the ALONGSHORE wind to convert m/s to N/m^2
    along_Nm2 = wind_stress.stress(ds['alongshore'], drag='largepond', z=10, Ta=temp)
    print(f"      ...Calculating alongshore wind stress (coastal orientation {coastal_orientation} deg)...")

    ds['stress'] = np.round(along_Nm2, 6)
    # Recorded so stale files (computed with a different orientation) can be detected
    ds['coastal_orientation'] = coastal_orientation

    # Select original measured+calculated columns for export if present
    export_cols = []
    for col in ['wdir', 'm/s', 'degC', 'ucomp', 'vcomp', 'cross_shore', 'alongshore', 'stress',
                'coastal_orientation']:
        if col in ds.columns:
            export_cols.append(col)
    ds = ds.loc[:, export_cols]

    return ds


def calculate_upwelling_index(location: str, year: int, verbose: bool = False, start_date: str | None = None):
    """Calculate the cumulative upwelling index and save the results to a file.

    `start_date` ('YYYY-MM-DD' or 'MM-DD') manually sets the spring transition for this call only.
    Without it, a start date stored for this location and year in data_specs.json
    ("manual_start_dates") is used, if there is one.
    Writes <stn>_<year>_cui.csv and a <stn>_<year>_season.json summary to upwelling_index/.
    """
    if start_date is not None:
        manual_start = parse_start_date(start_date, year)
    else:
        manual_start = get_manual_start(location, year)
        if manual_start is not None:
            print(f"   Using manual start date {manual_start.date()} stored for {year} in data_specs.json "
                  f"(remove it with --clear-start-date).")

    
    # Get the data sources location
    if location not in ['oregon', 'washington']:
        raise ValueError(f"Location '{location}' not recognized.")
    pathdirs = load_pathdirs()
    data_basedir = pathdirs[location.lower() + '_data']
    data_sources = load_datasources()
    source = data_sources[location.lower()]
    data_specs = load_dataspecs()
    spec = data_specs[location.lower()]

    print(f"\n{datetime.now().strftime('%Y-%b-%d %H:%M:%S')} - Calculating the upwelling index for {year} at {location} (station name: {source['station_name']})...")

    # Load in the data from the csv files
    datadir = os.path.join(data_basedir, 'year_csv')
    datafile = os.path.join(datadir, f'{source["station_name"].lower()}_{year}.csv')
    if not os.path.exists(datafile):
        raise FileNotFoundError(f"Data file '{datafile}' not found.")

    ds = pd.read_csv(datafile, header=0, index_col=0)

    # Convert the time column into datetime format
    ds.index = pd.to_datetime(ds.index)

    # The hourly file must have been computed with the current coastal orientation
    file_orientation = year_csv_orientation(ds)
    spec_orientation = float(spec.get('coastal_orientation', 0.0))
    if not np.isclose(file_orientation, spec_orientation):
        print(f"   WARNING: {os.path.basename(datafile)} was computed with coastal_orientation "
              f"{file_orientation} deg, but data_specs.json now has {spec_orientation} deg. "
              f"Run with --process process to recompute the wind stress.")

    # Resample to daily means and round
    ds_daily = ds.resample('D').mean(numeric_only=True)
    ds_daily['stress'] = np.round(ds_daily['stress'], 6)
    stress = ds_daily['stress']

    # positive/negative
    ds_daily['positive_stress'] = ds_daily['stress'].apply(lambda x: x if x > 0 else 0)
    ds_daily['negative_stress'] = ds_daily['stress'].apply(lambda x: x if x < 0 else 0)


    # Find upwelling period
    ds_daily_upwelling = ds_daily.copy().dropna(subset=['stress'])
    if ds_daily_upwelling.empty:
        print(f"   Warning: no valid daily stress values for {year}; no upwelling period computed.")
        upwelling_period = None
    else:
        upwelling_period = run_find_upwell(ds_daily_upwelling.copy(), spec, verbose=verbose,
                                           start_date=manual_start)
        if upwelling_period is not None and upwelling_period.attrs.get('flags'):
            print(f"   WARNING: upwelling season for {year} flagged for review: "
                  f"{', '.join(upwelling_period.attrs['flags'])}")
    if upwelling_period is not None and not upwelling_period.empty:
        start = upwelling_period.index[0]
        start_yearday = start.strftime('%j')
        end = upwelling_period.index[-1]
        end_yearday = end.strftime('%j')

        ds_daily['upwelling'] = [False for ii in range(len(ds_daily))]
        ds_daily.loc[upwelling_period.index, 'upwelling'] = True

        upwell_stress = upwelling_period['stress'].values
        cumulative_sum = np.cumsum(upwell_stress)
        print(f"   ...Calculating cumulative wind stress...")

        # Map cumulative sums back to dates
        cumsum_by_date = {}
        for i, current_date in enumerate(upwelling_period.index):
            cumsum_value = np.cumsum(upwell_stress[: i + 1])[-1]
            cumsum_by_date[current_date] = np.round(cumsum_value, 6)
        ds_daily['cumulative_stress'] = [cumsum_by_date.get(date, np.nan) for date in ds_daily.index]
        ds_daily['cumulative_stress'] = np.round(ds_daily['cumulative_stress'], 6)
    else:
        ds_daily['upwelling'] = [False for ii in range(len(ds_daily))]
        ds_daily['cumulative_stress'] = [np.nan for ii in range(len(ds_daily))]

        # Export dataset with stress
    indexdir = os.path.join(data_basedir, 'upwelling_index')
    if not os.path.exists(indexdir):
        os.makedirs(indexdir, exist_ok=True)
    indexfile = os.path.join(indexdir, f'{source["station_name"].lower()}_{year}_cui.csv')
    ds_daily.to_csv(indexfile, index=True)

    # Season summary (read by create_plots, e.g. to label a manually set start)
    has_season = upwelling_period is not None and not upwelling_period.empty
    attrs = upwelling_period.attrs if has_season else {}
    season = {
        'location': location, 'station': source['station_name'], 'year': year,
        'created': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        'spring_transition': str(attrs['spring_transition'].date()) if has_season else None,
        'fall_transition': str(attrs['fall_transition'].date()) if has_season else None,
        'cui': round(float(upwelling_period['stress'].sum()), 6) if has_season else None,
        'manual_start': manual_start is not None,
        'flags': list(attrs.get('flags', [])),
    }
    seasonfile = os.path.join(indexdir, f'{source["station_name"].lower()}_{year}_season.json')
    with open(seasonfile, 'w') as fh:
        json.dump(season, fh, indent=2)
    print(f"{datetime.now().strftime('%Y-%b-%d %H:%M:%S')} - Exporting new dataset as '{year}_cui.csv'...\n")

    return

def create_plots(location: str, year: int, show_climatology: bool = False):
    """Create and save the figure for the year using daily-stress and cumulative sum.

    show_climatology: overlay the climatology written by climatology.py (default off).
    """

    # Get the data sources location
    if location not in ['oregon', 'washington']:
        raise ValueError(f"Location '{location}' not recognized.")
    pathdirs = load_pathdirs()
    data_basedir = pathdirs[location.lower() + '_data']
    data_sources = load_datasources()
    source = data_sources[location.lower()]

    cuidir = os.path.join(data_basedir, 'upwelling_index')
    cuifile = os.path.join(cuidir, f'{source["station_name"].lower()}_{year}_cui.csv')
    if not os.path.exists(cuifile):
        raise FileNotFoundError(f"Data file '{cuifile}' not found.")
    # Season summary written by calculate_upwelling_index (absent for older outputs)
    seasonfile = os.path.join(cuidir, f'{source["station_name"].lower()}_{year}_season.json')
    season_info = {}
    if os.path.exists(seasonfile):
        with open(seasonfile, 'r') as fh:
            season_info = json.load(fh)

    curdate = datetime.now()
    curyear = curdate.timetuple().tm_year
    curmonth = curdate.timetuple().tm_mon 
    
    print(f"\n{curdate.strftime('%Y-%b-%d %H:%M:%S')} - Creating plots of the upwelling index for {year} at {location} (station name: {source['station_name']})...")

    # Load in the data from the csv files,
    # and calculate basic statistics
    ds_daily = pd.read_csv(cuifile, header=0, index_col=0)
    ds_daily.index = pd.to_datetime(ds_daily.index)
    has_upwelling = bool((ds_daily['upwelling'] == True).any())
    if has_upwelling:
        upwelling_period = ds_daily[ds_daily['upwelling'] == True].dropna(subset=['stress'])
        cumulative_sum = np.cumsum(upwelling_period['stress'].values)
        start = upwelling_period.index[0]
        end = upwelling_period.index[-1]
        npts = len(upwelling_period)

        # Break the cumulative-stress line across data gaps longer than max_gap_days
        # (missing days contribute nothing to the sum; shorter gaps are bridged).
        max_gap_days = 7
        cum_plot = pd.Series(cumulative_sum, index=upwelling_period.index)
        missing_days = (cum_plot.index.to_series().diff().dt.days - 1).fillna(0)
        gap_ends = cum_plot.index[missing_days > max_gap_days]
        if len(gap_ends) > 0:
            # A NaN placed one day before each post-gap point makes matplotlib lift the pen
            breaks = pd.Series(np.nan, index=gap_ends - pd.Timedelta(days=1))
            cum_plot = pd.concat([cum_plot, breaks]).sort_index()
            for g, n in zip(gap_ends, missing_days[missing_days > max_gap_days]):
                print(f"   Gap of {int(n)} missing days before {g.date()}; "
                      f"cumulative line broken there.")
    else:
        print(f"   Warning: no upwelling period found for {year}; plotting daily stress only.")

    timestamp = curdate.strftime("%Y-%b-%d %H:%M:%S")
    filename = f'{location}_cui_{year}.png'

    fig, ax = plt.subplots(nrows=2, ncols=1, figsize=(10,12), dpi=300)

    xmin = 0.075
    ymin = 0.0875
    xwidth = 0.8
    yheight1 = 0.325
    yheight2 = 0.5
    yoffset = 0.05

    figlabel_size = 18
    axlabel_size = 14
    ticklab_size = 12
    
    ax0 = ax[0]
    ax1 = ax[1]

    ax0.set_position([xmin, ymin + yheight2 + yoffset, xwidth, yheight1])
    ax1.set_position([xmin, ymin, xwidth, yheight2])

    stress = ds_daily['stress']
    point_colors = np.where(stress < 0, 'b', 'r')

    # Plot the wind stress for any given day, and shade by whether it
    # is a positive or negative wind stress
    ax0.scatter(ds_daily.index, stress, c=point_colors, s=1)
    ax0.fill_between(ds_daily.index, stress, where=(stress >= 0), interpolate=True, color='r', alpha=1)
    ax0.fill_between(ds_daily.index, stress, where=(stress < 0), interpolate=True, color='b', alpha=1)

    ax0.set_xticklabels([])
    ax0.set_xticks(tuple(datetime(year, m, 1) for m in range(1, 13)))
    ax0.set_xticklabels(('J', 'F', 'M', 'A', 'M', 'J', 'J', 'A', 'S', 'O', 'N', 'D'),fontsize=axlabel_size)
    ax0.set_xlim(datetime(year, 1, 1), datetime(year + 1, 1, 1))
    ax0.xaxis.set_label_position('top')
    ax0.xaxis.tick_top()
    ax0.tick_params(width=1, top=True, right=True, bottom=False, direction='in', which='both')

    sec = ax0.secondary_xaxis(location=0)
    sec.set_xticks([datetime(year, 1, 1)+timedelta(days=ii) for ii in range(0,360+60,60)])
    sec.set_xticklabels(['0', '60', '120', '180', '240', '300', '360'], fontsize=ticklab_size)
    sec.set_xticks([datetime(year, 1, 1)+timedelta(days=ii) for ii in range(30,360+30,60)],minor=True)
    sec.tick_params(width=1, top=False, right=False, bottom=True, direction='in', which='both')

    ax0.set_yticks((-0.3, 0.0, 0.3, 0.6, 0.9))
    ax0.set_yticklabels((-0.3, 0.0, 0.3, 0.6, 0.9), fontsize=ticklab_size)
    ax0.set_ylim(-0.3, 0.9)
    ax0.set_ylabel(r'Wind Stress (N/m$^2$)', fontsize=axlabel_size)
    ax0.set_title(f'Cumulative Wind Stress: {location.capitalize()} - {year}', 
                  fontsize=figlabel_size, fontweight='bold')

    if has_upwelling:
        ax0.axvspan(start, end, color='k', alpha=0.05) # Hatch the upwelling period

    # Climatology overlays (written by climatology.py), only if requested:
    # thin dashed mean, gray +/- 1 std band
    clim = load_climatology(location, year) if show_climatology else None
    clim_style = dict(color='k', linestyle='--', linewidth=0.8, zorder=4)
    clim_band = dict(color='gray', alpha=0.3, linewidth=0, zorder=0)
    if clim is not None:
        cs = clim['stress']
        ax0.fill_between(cs.index, cs['stress_mean_smooth'] - cs['stress_std_smooth'],
                         cs['stress_mean_smooth'] + cs['stress_std_smooth'], **clim_band)
        ax0.plot(cs.index, cs['stress_mean_smooth'], **clim_style)
    elif show_climatology:
        print(f"   No climatology found for {location}; run climatology.py to create it. Plotting without it.")

    # Plot the cumulative wind stress for the upwelling period
    if has_upwelling:
        ax1.plot(cum_plot.index, cum_plot.values, c='b', alpha=0.75)
    if clim is not None and clim['cui'] is not None:
        cc = clim['cui']
        ax1.fill_between(cc.index, cc['cumulative_mean'] - cc['cumulative_std'],
                         cc['cumulative_mean'] + cc['cumulative_std'], **clim_band)
        ax1.plot(cc.index, cc['cumulative_mean'], **clim_style)
    if clim is not None:
        yrs = clim['meta']['years_used']
        handles = [matplotlib.lines.Line2D([], [], **{k: v for k, v in clim_style.items() if k != 'zorder'}),
                   matplotlib.patches.Patch(color='gray', alpha=0.3, linewidth=0)]
        ax1.legend(handles, [f'Climatology {yrs[0]}-{yrs[-1]} ({len(yrs)} yr)', r'$\pm$1 std. dev.'],
                   loc='lower left', fontsize=ticklab_size - 2, frameon=False)
    ax1.set_xticklabels([])
    ax1.set_xticks(tuple(datetime(year, m, 1) for m in range(1, 13)))
    ax1.set_xticklabels(('J', 'F', 'M', 'A', 'M', 'J', 'J', 'A', 'S', 'O', 'N', 'D'), fontsize=axlabel_size)
    ax1.set_xlim(datetime(year, 1, 1), datetime(year + 1, 1, 1))
    ax1.xaxis.set_label_position('top')
    ax1.xaxis.tick_top()
    ax1.tick_params(width=1, top=True, right=True, bottom=False, direction='in', which='both')

    # Fixed y-limits (-5 to 0 for every figure) so figures can be compared from year to year and
    # between locations
    y_lo, y_hi = -5, 0
    yticks = list(range(0, y_lo - 1, -1))
    ax1.set_yticks(yticks)
    ax1.set_yticklabels(yticks, fontsize=ticklab_size)
    ax1.set_ylim(y_lo, y_hi)
    label_offset = 0.325  # annotation offset above the final CUI value
    ax1.set_ylabel(r'Cumulative Wind Stress (N/m$^2$Days)', fontsize=axlabel_size)
    sec2 = ax1.secondary_xaxis(location=0)
    sec2.set_xticks([datetime(year, 1, 1)+timedelta(days=ii) for ii in range(0,360+60,60)])
    sec2.set_xticklabels(['0', '60', '120', '180', '240', '300', '360'], fontsize=ticklab_size)
    sec2.set_xticks([datetime(year, 1, 1)+timedelta(days=ii) for ii in range(30,360+30,60)],minor=True)
    sec2.set_xlabel(f'Yearday ({year})', fontsize=axlabel_size)
    sec2.tick_params(width=1, top=False, right=False, bottom=True, direction='in', which='both')

    if has_upwelling:
        ax1.axvspan(start, end, color='k', alpha=0.05) # Hatch the upwelling period

        # Label the final CUI value. Normally the text sits above and to the right of the last point,
        # with the arrow pointing down-left to it. If the season ends so late that the text would run
        # past the right edge of the axes, it goes to the LEFT instead: below-left (arrow pointing
        # up-right), or above-left if below would fall off the bottom of the axis.
        x_end, y_end = upwelling_period.index.max(), cumulative_sum[npts-1]
        label = str(round(y_end, 3)) + ' ' + r'N/m$^2$Days'
        text_kw = dict(fontsize=ticklab_size-1, fontweight='bold', verticalalignment='center', color='k')
        txt = ax1.text(x_end + timedelta(days=7.5), y_end + label_offset, label,
                       horizontalalignment='left', **text_kw)
        renderer = fig.canvas.get_renderer()
        if txt.get_window_extent(renderer).x1 > ax1.get_window_extent(renderer).x1:
            txt.remove()
            dy = -1 if y_end - label_offset - 0.15 > y_lo else 1   # below-left unless off the bottom
            x_txt, y_txt = x_end - timedelta(days=7.5), y_end + dy * label_offset
            ax1.text(x_txt, y_txt, label, horizontalalignment='right', **text_kw)
            arrow_tail = (x_txt, y_end + dy * 0.30)
        else:
            arrow_tail = (x_end + timedelta(days=7.5), y_end + 0.30)
        arrow = matplotlib.patches.FancyArrowPatch(arrow_tail, (x_end, y_end),
                                                   mutation_scale=10, color='black')
        ax1.add_patch(arrow)

        if season_info.get('manual_start'):
            # Upper panel, near the top: clear of the cumulative curve and the climatology legend
            ax0.text(start + timedelta(days=2), 0.87,
                     f"Start set manually ({start:%d %b})", fontsize=ticklab_size - 2,
                     fontstyle='italic', color='k', horizontalalignment='left', verticalalignment='top')
    else:
        ax1.text(datetime(year, 7, 2), -2.5, 'No upwelling period detected',
                 fontsize=axlabel_size, fontweight='bold', color='k',
                 horizontalalignment='center', verticalalignment='center')

    if year == curyear:
        plt.figtext(0.7, ymin+0.75*yheight2, f" !! PRELIMINARY !!\nFinal upwelling date\nneeds to verified", 
                    fontsize=15, fontweight='bold', color='r',horizontalalignment='center')
    plt.figtext(0.6, 0.5*ymin, f"Figure created on: {timestamp}", fontsize=ticklab_size-2, color='k')

    # Save the figure
    fig_basedir = pathdirs['figdir']
    figures_dir = os.path.join(fig_basedir, f"{location}")
    if not os.path.exists(figures_dir):
        os.makedirs(figures_dir, exist_ok=True)
    print(f"   Figure directory: {figures_dir}")

    
    

    
    

    #plt.show()
    filepath = os.path.join(figures_dir, filename)
    fig.savefig(filepath, dpi=300, bbox_inches="tight")
    plt.close()
    print(f"   Figure saved as '{filename}'")


def process_data(location: str, year: int, verbose: bool = False):
    """Recompute everything downstream of the raw NDBC files, without downloading.

    Reads the already-downloaded historical/recent files, recomputes the hourly wind stress
    (year_csv/) and the upwelling season and index (upwelling_index/).
    """
    try:
        convert_data_to_csv(location, year)
    except FileNotFoundError as exc:
        raise FileNotFoundError(f"{exc}\nNo downloaded data for {location} {year}; run with "
                                f"--process download (or all) first.") from None
    calculate_upwelling_index(location, year, verbose=verbose)


def main(location: str, year: int, process: str = "all", verbose: bool = False,
         start_date: str | None = None, show_climatology: bool = False, clear_start_date: bool = False):
    """Run the pipeline.

    process:
        'download' - download the raw NDBC files only
        'process'  - recompute wind stress and the upwelling season/index from the downloaded files
                     (no download) and update the stored CSVs
        'plot'     - plot from the stored CSVs (recomputing the season first if a manual start applies)
        'all'      - download, process and plot
    start_date: manual spring transition for this location and year. It is STORED in
        data_specs.json ("manual_start_dates", keyed by year) and reused by later runs of this year.
    clear_start_date: remove the stored manual start for this location and year.
    """
    location = location.lower()
    process = process.lower()
    if start_date is not None and clear_start_date:
        raise ValueError("Use either --start-date or --clear-start-date, not both.")

    # Store/remove the per-year manual start first (this also validates the date before any downloading)
    if start_date is not None:
        set_manual_start(location, year, start_date)
    elif clear_start_date:
        set_manual_start(location, year, None)
    stored_start = get_manual_start(location, year)

    if process == "download":
        download_data(location=location, year=year)
    elif process == "process":
        process_data(location, year, verbose=verbose)
    elif process == "plot":
        if start_date is not None or clear_start_date or stored_start is not None:
            # The season depends on the manual start, so recompute the index from the existing hourly
            # data to keep the figure consistent with data_specs.json
            calculate_upwelling_index(location, year, verbose=verbose)
        create_plots(location, year, show_climatology=show_climatology)
    elif process == "all":
        download_data(location=location, year=year)
        process_data(location, year, verbose=verbose)
        create_plots(location, year, show_climatology=show_climatology)
    else:
        raise ValueError(f"Process '{process}' not recognized.")

    print("\nDone!")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Cumulative Upwelling Index Calculation")
    parser.add_argument("location", type=str, choices=["oregon", "washington"], help="Location to process")
    parser.add_argument("year", type=int, help="Year to process (e.g., 2025)")
    parser.add_argument("--process", type=str, default="all", choices=["download", "process", "plot", "all"],
                        help="download: fetch raw NDBC data only. process: recompute wind stress and the "
                             "upwelling season/index from already-downloaded data (no download). "
                             "plot: plot from stored results. all: download + process + plot (default)")
    parser.add_argument("--verbose", action="store_true",
                        help="Print diagnostics explaining how the upwelling start/end dates were chosen")
    parser.add_argument("--climatology", action="store_true",
                        help="Overlay the climatology (from climatology.py) on the plots (default: off)")
    parser.add_argument("--start-date", type=str, default=None,
                        help="Manually set the upwelling-season start (spring transition) for THIS year, "
                             "as YYYY-MM-DD or MM-DD. It is stored in data_specs.json and reused by later "
                             "runs of this year only. The end is still found automatically.")
    parser.add_argument("--clear-start-date", action="store_true",
                        help="Remove the stored manual start date for this year (back to automatic)")
    args = parser.parse_args()

    main(args.location, args.year, args.process, args.verbose, args.start_date, args.climatology,
         args.clear_start_date)
