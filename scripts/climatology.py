# Climatological wind stress and upwelling season
#
# Builds, for one location, from all complete (Jan-Dec) historical years:
#   1) a climatological daily wind-stress year (mean and standard deviation across years for each
#      calendar day, plus a circularly smoothed version for plotting);
#   2) the climatological upwelling season, found by running find_upwell on the mean stress year;
#   3) the climatological cumulative stress over that season (mean and standard deviation across
#      years of each year's cumulative stress over the climatological season window);
#   4) each individual year's season (for comparison with the climatological one).
#
# Outputs (in <location>_data/climatology/, <stn> = lowercase station ID):
#   <stn>_climatology_stress.csv  month, day, n_years, stress_mean, stress_std,
#                                 stress_mean_smooth, stress_std_smooth            (366 rows)
#   <stn>_climatology_cui.csv     month, day, n_years, cumulative_mean, cumulative_std
#                                 (one row per day of the climatological season)
#   <stn>_climatology_season.json years used/excluded, settings, climatological season
#                                 (transitions, length, intensity) and per-year summary stats
#   <stn>_seasons_by_year.csv     year, coverage, spring/fall transition, length, CUI, flags
#
# Usage (from scripts/):
#   python climatology.py oregon
#   python climatology.py washington --start-year 1991 --end-year 2020 --smooth-days 15

import os
import io
import re
import calendar
import json
import argparse
import contextlib
from datetime import datetime

import numpy as np
import pandas as pd

import cui

REF_YEAR = 2000  # leap year used to give the climatological year a date index (includes Feb 29)


def _circular_smooth(values: np.ndarray, window: int) -> np.ndarray:
    """Centered running mean that wraps around the year end (Dec 31 <-> Jan 1)."""
    if window <= 1:
        return values.copy()
    k = window // 2
    padded = np.concatenate([values[-k:], values, values[:k]])
    smoothed = pd.Series(padded).rolling(window, center=True, min_periods=1).mean().to_numpy()
    return smoothed[k:k + len(values)]


def _load_daily_stress(location: str, data_basedir: str, stn: str, year: int, rebuild: bool) -> pd.Series | None:
    """Daily-mean stress for `year` on a full Jan 1 - Dec 31 calendar (NaN where missing).

    (Re)creates the hourly year_csv file from the historical file if it is missing, older than
    the historical file, computed with a different coastal_orientation, or `rebuild` is set.
    """
    csv_path = os.path.join(data_basedir, 'year_csv', f'{stn}_{year}.csv')
    hist_path = os.path.join(data_basedir, 'historical', f'{stn}_{year}.txt')
    spec_orientation = float(cui.load_dataspecs()[location].get('coastal_orientation', 0.0))
    ds = None
    stale = rebuild or not os.path.exists(csv_path) or os.path.getmtime(csv_path) < os.path.getmtime(hist_path)
    if not stale:
        ds = pd.read_csv(csv_path, index_col=0)
        stale = not np.isclose(cui.year_csv_orientation(ds), spec_orientation)
    if stale:
        try:
            cui.convert_data_to_csv(location, year)
        except Exception as exc:
            print(f"   Warning: could not process {year}: {exc}")
            return None
        ds = pd.read_csv(csv_path, index_col=0)
    ds.index = pd.to_datetime(ds.index)
    daily = ds['stress'].resample('D').mean()
    return daily.reindex(pd.date_range(f'{year}-01-01', f'{year}-12-31', freq='D'))


def _season_summary(up: pd.DataFrame | None) -> dict:
    """Season dates, length and intensity from a find_upwell result (None -> no season)."""
    if up is None or up.empty:
        return {'spring_transition': None, 'fall_transition': None, 'length_days': None,
                'cui': None, 'flags': []}
    spring, fall = up.attrs['spring_transition'], up.attrs['fall_transition']
    return {'spring_transition': spring, 'fall_transition': fall,
            'length_days': int((fall - spring).days), 'cui': float(up['stress'].sum()),
            'flags': list(up.attrs.get('flags', []))}


def build_climatology(location: str, start_year: int | None = None, end_year: int | None = None,
                      min_coverage: float = 0.8, smooth_days: int = 15, rebuild: bool = False) -> dict:
    location = location.lower()
    pathdirs = cui.load_pathdirs()
    data_basedir = pathdirs[location + '_data']
    stn = cui.load_datasources()[location]['station_name'].lower()
    spec = cui.load_dataspecs()[location]
    climdir = os.path.join(data_basedir, 'climatology')
    os.makedirs(climdir, exist_ok=True)

    print(f"\n{datetime.now():%Y-%b-%d %H:%M:%S} - Building climatology for {location} ({stn.upper()})...")

    # ---- Candidate years: complete calendar years with a historical (Jan-Dec) file
    hist_dir = os.path.join(data_basedir, 'historical')
    pattern = re.compile(rf'^{re.escape(stn)}_(\d{{4}})\.txt$')
    years = sorted(int(m.group(1)) for f in os.listdir(hist_dir) if (m := pattern.match(f)))
    current_year = datetime.now().year
    years = [y for y in years if y < current_year
             and (start_year is None or y >= start_year) and (end_year is None or y <= end_year)]

    daily, used, excluded = {}, [], []
    for y in years:
        s = _load_daily_stress(location, data_basedir, stn, y, rebuild)
        if s is None:
            excluded.append({'year': y, 'coverage': 0.0, 'reason': 'processing failed'})
            continue
        coverage = float(s.notna().mean())
        if coverage < min_coverage:
            excluded.append({'year': y, 'coverage': round(coverage, 3),
                             'reason': f'coverage below {min_coverage:.0%}'})
            continue
        daily[y] = s
        used.append(y)
    print(f"   Using {len(used)} years ({used[0] if used else '-'}-{used[-1] if used else '-'}); "
          f"excluded {len(excluded)}: " + ", ".join(f"{e['year']} ({e['coverage']:.0%})" for e in excluded))
    if len(used) < 3:
        raise RuntimeError(f"Only {len(used)} usable years for {location}; need at least 3.")

    # ---- 1) Daily stress climatology by calendar day (Feb 29 uses leap years only)
    long = pd.concat([pd.DataFrame({'month': s.index.month, 'day': s.index.day, 'stress': s.values})
                      for s in daily.values()], ignore_index=True)
    grouped = long.groupby(['month', 'day'])['stress']
    clim = pd.DataFrame({'n_years': grouped.count(), 'stress_mean': grouped.mean(),
                         'stress_std': grouped.std(ddof=1)}).reset_index()
    clim['stress_mean_smooth'] = _circular_smooth(clim['stress_mean'].to_numpy(), smooth_days)
    clim['stress_std_smooth'] = _circular_smooth(clim['stress_std'].to_numpy(), smooth_days)
    # With a per-location stress_cap, find_upwell finds seasons from clipped daily stress. Clipping
    # must happen per year BEFORE averaging (averaging first already mixes storms into a small
    # mean that the cap no longer catches), so also store the mean of the clipped daily values.
    stress_cap = spec.get('stress_cap')
    if stress_cap:
        clim['stress_mean_capped'] = long.assign(stress=long['stress'].clip(-stress_cap, stress_cap)) \
            .groupby(['month', 'day'])['stress'].mean().to_numpy()
    clim = clim.round(6)
    stress_file = os.path.join(climdir, f'{stn}_climatology_stress.csv')
    clim.to_csv(stress_file, index=False)
    print(f"   Saved daily stress climatology -> {stress_file}")

    # ---- 2) Climatological upwelling season from the (unsmoothed) mean stress year.
    #         Dates come from the capped mean if stress_cap is set; intensity from the raw mean.
    ref_index = pd.to_datetime(dict(year=REF_YEAR, month=clim['month'], day=clim['day']))
    detect_col = 'stress_mean_capped' if stress_cap else 'stress_mean'
    ref_df = pd.DataFrame({'stress': clim[detect_col].to_numpy()}, index=ref_index)
    print("   Climatological season:", end=' ')
    clim_up = cui.run_find_upwell(ref_df, spec)
    clim_season = _season_summary(clim_up)
    if clim_season['spring_transition'] is not None:
        raw_mean = pd.Series(clim['stress_mean'].to_numpy(), index=ref_index)
        clim_season['cui'] = float(raw_mean[(raw_mean.index >= clim_season['spring_transition']) &
                                            (raw_mean.index < clim_season['fall_transition'])].sum())

    # ---- 3) Cumulative stress over the climatological season, across years
    cui_file = os.path.join(climdir, f'{stn}_climatology_cui.csv')
    if clim_season['spring_transition'] is not None:
        season_days = pd.date_range(clim_season['spring_transition'],
                                    clim_season['fall_transition'] - pd.Timedelta(days=1), freq='D')
        keys = [(d.month, d.day) for d in season_days]
        clim_mean = clim.set_index(['month', 'day'])['stress_mean']
        cums = {}
        for y, s in daily.items():
            vals = []
            for m, d in keys:
                if m == 2 and d == 29 and not calendar.isleap(y):
                    vals.append(0.0)  # no Feb 29 this year: contributes nothing
                    continue
                v = s.get(pd.Timestamp(y, m, d))
                # Missing days are filled with the climatological mean for that day
                vals.append(clim_mean[(m, d)] if pd.isna(v) else v)
            cums[y] = np.cumsum(vals)
        mat = np.vstack(list(cums.values()))
        clim_cui = pd.DataFrame({'month': [k[0] for k in keys], 'day': [k[1] for k in keys],
                                 'n_years': mat.shape[0],
                                 'cumulative_mean': mat.mean(axis=0),
                                 'cumulative_std': mat.std(axis=0, ddof=1)}).round(6)
        clim_cui.to_csv(cui_file, index=False)
        print(f"   Saved climatological cumulative stress -> {cui_file}")
    else:
        clim_cui = None
        if os.path.exists(cui_file):
            os.remove(cui_file)
        print("   No climatological upwelling season found; no cumulative climatology written.")

    # ---- 4) Individual-year seasons (same method), for comparison and spread
    rows = []
    for y, s in daily.items():
        with contextlib.redirect_stdout(io.StringIO()):
            up = cui.run_find_upwell(pd.DataFrame({'stress': s.dropna()}), spec)
        ss = _season_summary(up)
        rows.append({'year': y, 'coverage': round(float(s.notna().mean()), 3),
                     'spring_transition': ss['spring_transition'].date() if ss['spring_transition'] is not None else None,
                     'fall_transition': ss['fall_transition'].date() if ss['fall_transition'] is not None else None,
                     'spring_yearday': ss['spring_transition'].day_of_year if ss['spring_transition'] is not None else None,
                     'fall_yearday': ss['fall_transition'].day_of_year if ss['fall_transition'] is not None else None,
                     'length_days': ss['length_days'],
                     'cui': round(ss['cui'], 4) if ss['cui'] is not None else None,
                     'flags': ';'.join(ss['flags'])})
    by_year = pd.DataFrame(rows)
    by_year_file = os.path.join(climdir, f'{stn}_seasons_by_year.csv')
    by_year.to_csv(by_year_file, index=False)
    print(f"   Saved individual-year seasons -> {by_year_file}")

    def _stats(col):
        v = pd.to_numeric(by_year[col], errors='coerce').dropna()
        return {'mean': round(float(v.mean()), 3), 'std': round(float(v.std(ddof=1)), 3), 'n': int(len(v))} \
            if len(v) > 1 else None

    # ---- Metadata / season summary
    def _mmdd(ts):
        return ts.strftime('%m-%d') if ts is not None else None

    meta = {
        'location': location, 'station': stn.upper(),
        'created': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        'years_used': used, 'years_excluded': excluded,
        'settings': {'min_coverage': min_coverage, 'smooth_days': smooth_days,
                     'start_year': start_year, 'end_year': end_year, 'data_specs': spec},
        'climatological_season': {
            'description': 'find_upwell applied to the mean daily stress year; transitions are '
                           'the day after the cumulative extremum (fall = first day after the season)',
            'spring_transition': _mmdd(clim_season['spring_transition']),
            'fall_transition': _mmdd(clim_season['fall_transition']),
            'length_days': clim_season['length_days'],
            'intensity_cui': round(clim_season['cui'], 4) if clim_season['cui'] is not None else None,
            'intensity_cui_std': round(float(clim_cui['cumulative_std'].iloc[-1]), 4) if clim_cui is not None else None,
            'mean_daily_stress': round(clim_season['cui'] / clim_season['length_days'], 5)
                                 if clim_season['cui'] is not None else None,
            'flags': clim_season['flags'],
        },
        'individual_years_summary': {
            'description': 'mean/std across years of each year\'s own season (see seasons_by_year.csv)',
            'n_years_with_season': int(by_year['spring_transition'].notna().sum()),
            'spring_yearday': _stats('spring_yearday'), 'fall_yearday': _stats('fall_yearday'),
            'length_days': _stats('length_days'), 'cui': _stats('cui'),
        },
    }
    meta_file = os.path.join(climdir, f'{stn}_climatology_season.json')
    with open(meta_file, 'w') as fh:
        json.dump(meta, fh, indent=2)
    print(f"   Saved season summary -> {meta_file}")

    cs = meta['climatological_season']
    if cs['spring_transition']:
        print(f"{datetime.now():%Y-%b-%d %H:%M:%S} - Climatological season ({used[0]}-{used[-1]}): "
              f"{cs['spring_transition']} to {cs['fall_transition']} ({cs['length_days']} d), "
              f"CUI {cs['intensity_cui']:.3f} +/- {cs['intensity_cui_std']:.3f} N/m^2 days\n")
    return meta


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Build the wind-stress and upwelling climatology for a location")
    parser.add_argument("location", type=str, choices=["oregon", "washington"], help="Location to process")
    parser.add_argument("--start-year", type=int, default=None, help="First year to include (default: all)")
    parser.add_argument("--end-year", type=int, default=None, help="Last year to include (default: last complete year)")
    parser.add_argument("--min-coverage", type=float, default=0.8,
                        help="Minimum fraction of days with valid stress for a year to be used (default: 0.8)")
    parser.add_argument("--smooth-days", type=int, default=15,
                        help="Window (days) of the circular running mean used for the plotted stress climatology (default: 15)")
    parser.add_argument("--rebuild", action="store_true",
                        help="Re-create every year's hourly CSV from the historical files first")
    args = parser.parse_args()

    build_climatology(args.location, args.start_year, args.end_year, args.min_coverage,
                      args.smooth_days, args.rebuild)
