# find_upwell.py
# Identifies the upwelling season from the cumulative (Jan 1) sum of daily
# alongshore wind stress.
# Original version created on 2025-09-23 by Jace Marquardt - Oregon State University
# Development edits by Seth Travis - University of Washington
#
# Method
# ------
# 1) Anchor: sum the raw daily stress (positive and negative) from Jan 1. The
#    upwelling season is the interval with the largest net DROP in that sum
#    (the "maximum drawdown"): the peak date t_peak and the later trough date
#    t_trough that maximize cum[t_peak] - cum[t_trough]. Global max/min are not
#    used directly, because winter downwelling usually puts the global max in
#    December (and, at DESW1, the global min on Jan 1).
#    Within the season the cumulative sum stays between cum[t_trough] and
#    cum[t_peak], i.e. the season never contains a net reversal back above its
#    starting level.
#
# 2) Convention: transition days are the day AFTER the cumulative extremum.
#       spring transition = t_peak + 1 day   (first day of the season)
#       fall transition   = t_trough + 1 day (first day after the season)
#    The season therefore spans [t_peak + 1, t_trough] and its cumulative sum
#    equals -(net drop) exactly.
#
# 3) Season validity: the season is rejected (returns None) if the net drop is
#    below `min_net_drop` (N/m^2 days) or it is shorter than `min_season_days`.
#
# 4) Bounded refinement: the event-based tests from find_upwell.py (sustained
#    negative/positive runs of the 7-day running mean) may move a transition
#    only to the nearest qualifying run start within +/- `refine_days` of the
#    anchor. They cannot move it further. Set refine_days=0 to disable.
#
# 5) Flags (returned in upwelling_period.attrs['flags'], also printed):
#    AMBIGUOUS_START  - a separate drop before the season is >= ambiguity_ratio
#                       of the main drop (possible false/early spring start).
#    AMBIGUOUS_END    - same, for a separate drop after the season.
#    PROVISIONAL_END  - the trough is the last day of data; the season may not
#                       have ended yet.
#    GAPS_NEAR_START / GAPS_NEAR_END - missing days within +/- refine_days
#                       (min 14) of a transition (missing days add zero to the sum).
#    LOW_COVERAGE     - fewer than `min_coverage` of Mar 1-Oct 31 days present.
#    UNUSUAL_START    - spring transition outside `typical_start_doy` (inclusive).
#    MANUAL_START     - the spring transition was set by the user (`start_date`).
#
# 6) Optional `stress_cap`: daily stress is clipped to +/-stress_cap before the cumulative
#    sum used in steps 1, 3 and 5, so a few strong storms cannot outweigh many weak
#    upwelling-favorable days (needed at DESW1). The returned rows and CUI use raw stress, so
#    the "bounded" property of step 1 then holds only for the clipped sum.
#
# 7) Optional `start_date`: a manually chosen spring transition replaces the anchor's. The fall
#    transition is the day after the lowest cumulative value after that date (the largest drop
#    starting there). The start is not refined; validity failures only warn.

import pandas as pd


def _max_drop(cum):
    """Return (t_peak, t_trough, drop) maximizing cum[t_peak] - cum[t_trough] with t_peak <= t_trough."""
    if cum.empty:
        return None, None, 0.0
    drop = cum.cummax() - cum
    t_trough = drop.idxmax()
    dmax = float(drop.loc[t_trough])
    if dmax <= 0:
        return None, None, 0.0
    t_peak = cum.loc[:t_trough].idxmax()
    return t_peak, t_trough, dmax


def _runs(mask):
    """Return [(first_ts, last_ts), ...] for consecutive True stretches of a boolean Series."""
    if not mask.any():
        return []
    grp = (mask != mask.shift()).cumsum()
    return [(g.index[0], g.index[-1]) for _, g in mask[mask].groupby(grp[mask])]


def find_upwell(df, min_duration='7D', upwell_threshold=-0.075, max_threshold=-0.1, downwell_threshold=0.025,
                verbose=False, min_net_drop=0.0, min_season_days=30, refine_days=14,
                ambiguity_ratio=0.5, typical_start_doy=None, min_coverage=0.85, stress_cap=None,
                start_date=None):
    """
    Find the upwelling season from the cumulative daily wind stress.

    Parameters:
        df (pd.DataFrame): daily data with a DatetimeIndex and a 'stress' column (N/m^2).
            NaN stress days are ignored (they contribute zero to the cumulative sum).
        min_duration (str or pd.Timedelta): minimum length of a sustained run used in refinement.
        upwell_threshold, max_threshold (float): negative-run strength tests used in refinement.
        downwell_threshold (float): positive-run strength test used in refinement.
        verbose (bool): print diagnostics.
        min_net_drop (float): minimum net cumulative drop (N/m^2 days) for a valid season.
        min_season_days (int): minimum season length in days.
        refine_days (int): maximum shift (days) the run tests may apply to each transition.
        ambiguity_ratio (float): secondary-drop fraction that triggers AMBIGUOUS_* flags.
        typical_start_doy (tuple(int, int) or None): expected spring-transition yearday range.
        min_coverage (float): minimum fraction of Mar 1-Oct 31 days with data.
        stress_cap (float or None): if set, daily stress is clipped to [-stress_cap, +stress_cap]
            before the cumulative sum used to FIND the season (anchor, validity, ambiguity), so a few
            strong storms cannot outweigh many weak upwelling-favorable days. The returned rows keep
            the raw stress, so the CUI is still the raw sum. `min_net_drop` then applies to the
            capped sum.
        start_date (date-like or None): manually set spring transition (first day of the season).
            The fall transition is then the day after the lowest point of the cumulative sum after
            that date, i.e. the largest drop starting from it. The start is not refined, the
            validity checks warn instead of rejecting, and the MANUAL_START flag is set.

    Returns:
        pd.DataFrame or None: rows of `df` within the season (spring transition through the
        day before the fall transition), with .attrs holding 'spring_transition',
        'fall_transition', 'net_drop' and 'flags'. None if no valid season is found.
    """
    def vprint(msg):
        if verbose:
            print(f"   [find_upwell] {msg}")

    df = df.copy()
    if not isinstance(df.index, pd.DatetimeIndex):
        df.index = pd.to_datetime(df.index)
    stress = df['stress'].dropna().sort_index()
    if stress.empty:
        print("No valid stress data; no upwelling period found.")
        return None
    one_day = pd.Timedelta(days=1)
    min_duration = pd.to_timedelta(min_duration)
    year = stress.index[0].year

    # Data coverage over the core season months (Mar 1 - Oct 31, up to the last data day)
    last_day = min(stress.index[-1], pd.Timestamp(year, 12, 31))
    calendar = pd.date_range(pd.Timestamp(year, 1, 1), last_day, freq='D')
    core = calendar[(calendar >= pd.Timestamp(year, 3, 1)) & (calendar <= pd.Timestamp(year, 10, 31))]
    coverage = stress.index.isin(core).sum() / len(core) if len(core) > 0 else 0.0
    vprint(f"Coverage: {stress.index.isin(core).sum()} of {len(core)} Mar-Oct days have data ({coverage:.0%})")

    # 1) Cumulative sum from Jan 1, with a zero on the day before the first data day
    #    so a season can start on the first day of data.
    #    With stress_cap, the sum uses clipped stress (detection only; see docstring).
    detect = stress.clip(-stress_cap, stress_cap) if stress_cap else stress
    cap_note = f" (stress capped at +/-{stress_cap} for detection)" if stress_cap else ""
    cum = pd.concat([pd.Series([0.0], index=[stress.index[0] - one_day]), detect.cumsum()])
    manual = start_date is not None
    if manual:
        # Manual spring transition: fix the peak on the day before it, and take the trough as the
        # lowest point of the cumulative sum after it (the largest drop starting from that date).
        spring = pd.Timestamp(start_date).normalize()
        if not (stress.index[0] <= spring <= stress.index[-1]):
            raise ValueError(f"Manual start date {spring.date()} is outside the data "
                             f"({stress.index[0].date()} to {stress.index[-1].date()}).")
        t_peak = spring - one_day
        # cum is the sum through each data day; its value on t_peak is the last value before spring
        peak_value = cum.loc[:t_peak].iloc[-1]
        after = cum.loc[spring:]
        t_trough = after.idxmin()
        net_drop = float(peak_value - after.min())
        print(f"Using MANUAL spring transition {spring.date()}.")
    else:
        t_peak, t_trough, net_drop = _max_drop(cum)
        if t_peak is None:
            print("Cumulative stress never decreases; no upwelling period found.")
            return None
        spring = t_peak + one_day

    fall = t_trough + one_day
    vprint(f"Anchor: cumulative peak {t_peak.date()} -> spring transition {spring.date()}"
           f"{' (manual)' if manual else ''}; trough {t_trough.date()} -> fall transition "
           f"{fall.date()}; net drop {net_drop:.3f} N/m^2 days{cap_note}")

    # 3) Season validity (a manual start is never rejected, only warned about)
    season_days = (fall - spring).days
    if manual and (net_drop < min_net_drop or season_days < min_season_days or net_drop <= 0):
        print(f"   WARNING: with the manual start, the cumulative drop is {net_drop:.3f} N/m^2 days over "
              f"{season_days} d{cap_note}; an automatic season would need >= {min_net_drop} N/m^2 days "
              f"and >= {min_season_days} d.")
    elif net_drop < min_net_drop or season_days < min_season_days:
        if coverage < min_coverage:
            print(f"No valid upwelling period, but this is likely due to INSUFFICIENT DATA: only "
                  f"{coverage:.0%} of Mar-Oct days have valid stress (minimum {min_coverage:.0%}).")
        print(f"No valid upwelling period: largest cumulative drop is {net_drop:.3f} N/m^2 days over "
              f"{season_days} d ({spring.date()} to {t_trough.date()}){cap_note}; requires >= {min_net_drop} "
              f"N/m^2 days and >= {min_season_days} d.")
        return None

    # 4) Bounded refinement with the event-based run tests on the 7-day running mean
    if refine_days > 0:
        window = pd.Timedelta(days=refine_days)
        rm7 = stress.rolling('7D', center=True, min_periods=1).mean()

        start_candidates = []
        for s, e in _runs(rm7 < 0):
            run = stress.loc[s:e]
            dur = e - s + one_day
            ok = (dur >= min_duration and (run.min() <= upwell_threshold or run.mean() <= 0.5 * upwell_threshold)) \
                or run.min() <= max_threshold
            if ok and abs(s - spring) <= window:
                start_candidates.append(s)
        if manual:
            vprint(f"Manual spring transition {spring.date()} is not refined")
        elif start_candidates:
            new_spring = min(start_candidates, key=lambda s: abs(s - spring))
            if new_spring != spring:
                vprint(f"Refined spring transition {spring.date()} -> {new_spring.date()} "
                       f"(qualifying negative run within {refine_days} d)")
            spring = new_spring
        else:
            vprint(f"No qualifying negative run within {refine_days} d of the anchor; keeping {spring.date()}")

        end_candidates = []
        for s, e in _runs(rm7 > 0):
            run = stress.loc[s:e]
            dur = e - s + one_day
            ok = dur >= min_duration and run.max() >= downwell_threshold
            if ok and abs(s - fall) <= window and s > spring:
                end_candidates.append(s)
        if end_candidates:
            new_fall = min(end_candidates, key=lambda s: abs(s - fall))
            if new_fall != fall:
                vprint(f"Refined fall transition {fall.date()} -> {new_fall.date()} "
                       f"(qualifying positive run within {refine_days} d)")
            fall = new_fall
        else:
            vprint(f"No qualifying positive run within {refine_days} d of the anchor; keeping {fall.date()}")

    # 5) Flags
    flags = ['MANUAL_START'] if manual else []
    pre_peak, _, pre_drop = _max_drop(cum.loc[:t_peak])
    if pre_peak is not None and pre_drop >= ambiguity_ratio * net_drop:
        flags.append('AMBIGUOUS_START')
        vprint(f"AMBIGUOUS_START: earlier drop of {pre_drop:.3f} from {(pre_peak + one_day).date()}")
    post_peak, _, post_drop = _max_drop(cum.loc[t_trough:])
    if post_peak is not None and post_drop >= ambiguity_ratio * net_drop:
        flags.append('AMBIGUOUS_END')
        vprint(f"AMBIGUOUS_END: later drop of {post_drop:.3f} from {(post_peak + one_day).date()}")
    if t_trough == stress.index[-1]:
        flags.append('PROVISIONAL_END')

    missing = calendar.difference(stress.index)
    gap_window = pd.Timedelta(days=max(refine_days, 14))
    if any(abs(m - spring) <= gap_window for m in missing):
        flags.append('GAPS_NEAR_START')
    if 'PROVISIONAL_END' not in flags and any(abs(m - fall) <= gap_window for m in missing):
        flags.append('GAPS_NEAR_END')
    if coverage < min_coverage:
        flags.append('LOW_COVERAGE')
    if typical_start_doy is not None and not (typical_start_doy[0] <= spring.day_of_year <= typical_start_doy[1]):
        flags.append('UNUSUAL_START')

    # Season rows: spring transition through the day before the fall transition
    upwelling_period = df.loc[(df.index >= spring) & (df.index < fall)].copy()
    season_cui = float(upwelling_period['stress'].sum())
    upwelling_period.attrs = {'spring_transition': spring, 'fall_transition': fall,
                              'net_drop': net_drop, 'season_cui': season_cui, 'stress_cap': stress_cap,
                              'coverage': coverage, 'flags': flags}

    end_note = " (provisional: data end before the season end was observed)" if 'PROVISIONAL_END' in flags else ""
    print(f"The upwelling period starts on {spring.date()} (spring transition) and the fall transition "
          f"is {fall.date()}{end_note}; CUI {season_cui:.3f} N/m^2 days"
          + (f" (detection drop {net_drop:.3f}{cap_note})" if stress_cap else "") + "."
          + (f" Flags: {', '.join(flags)}" if flags else ""))
    return upwelling_period
