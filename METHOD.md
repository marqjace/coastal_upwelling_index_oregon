# How the upwelling season and Cumulative Upwelling Index are determined

This document explains the reasoning behind the method used to find the coastal upwelling season and
compute the Cumulative Upwelling Index (CUI). It describes *what* is done and *why*. For how to run
the scripts, see [README.md](README.md).

## 1. Physical premise

Along the Oregon and Washington coasts, winds blowing toward the equator (from the north) drive
surface water offshore through Ekman transport. Deeper, colder, nutrient-rich water then rises to
replace it: this is **coastal upwelling**. Winds from the south do the opposite and cause
**downwelling**.

What matters for the ocean is not a single windy day but the **accumulated** effect of wind forcing
over weeks to months. The upwelling season is therefore defined as the **sustained period of net
upwelling-favourable (negative) alongshore wind stress**. The CUI is the total wind stress
accumulated over that period.

## 2. From wind observations to daily wind stress

1. **Observations:** hourly (or 10-minute) wind speed and direction from an NDBC coastal station:
   NWPO3 (Newport, OR) or DESW1 (Destruction Island, WA).
2. **Alongshore component:** the wind is split into east–west (*u*) and north–south (*v*)
   components. These are then rotated to the local coastline, because only the wind blowing
   *along* the coast drives coastal upwelling. The rotation angle α (`coastal_orientation` in
   `data_specs.json`) is how far the coast is turned anticlockwise (toward the west) from true north:

   ```
   alongshore  = v·cos α − u·sin α     (positive = poleward along the coast)
   cross-shore = u·cos α + v·sin α     (positive = onshore)
   ```

   - **Oregon (Newport), α = 0°:** the coast runs north–south, so the alongshore wind is simply *v*.
   - **Washington (Destruction Island), α = 30°:** the coast runs NNW–SSE, so the upwelling-favourable
     direction is toward the SSE (150°) rather than due south. Summer northwesterlies blow almost
     straight along this coast. Using *v* alone counted only part of them; this roughly doubles the
     Washington CUI.
3. **Wind stress:** the alongshore wind is converted to wind stress τ (N/m²) using the Large & Pond
   (1981) drag coefficient: τ = ρ_air · C_D · w · |w|, where *w* is the alongshore wind. The sign is
   kept, so **τ < 0 means wind blowing equatorward along the coast, which favours upwelling**, and
   τ > 0 favours downwelling.
4. **Daily means:** the stress values are averaged to one value per day. Days without valid
   observations are left as gaps; they are not filled with zero.

## 3. Why a cumulative sum

Daily wind stress is noisy. Even in mid-summer, upwelling-favourable days are interrupted by calm
days and brief southerly reversals. Looking for the season in the daily values themselves (for example
"the first run of 7 negative days") makes the result depend on arbitrary thresholds, and a single
positive day can push the start date back by weeks.

Instead, the daily stress is **summed from 1 January**:

```
C(t) = sum of daily stress from Jan 1 to day t
```

The slope of this curve is the daily stress, so its shape tells the story of the year:

- **Winter (downwelling):** mostly positive stress, so **C rises**.
- **Upwelling season:** mostly negative stress, so **C falls**.
- **Autumn and winter again:** positive stress returns, so **C rises again**.

```
 C(t)
  ^        spring                      fall
  |       transition                transition
  |           v                         v
  |          /\                         /
  |         /  \/\                     /
  |   /\  _/      \    /\             /
  |  /  \/         \  /  \/\         /
  | /               \/       \/\    /
  |/                            \__/
  +----------------------------------------------> time
   Jan      Apr         Jul          Oct       Dec
              |<-- upwelling season -->|
```

Short reversals show up only as small wiggles. The season is the **one long, sustained decline**.

## 4. Finding the start and end: the largest net drop

The upwelling season is the period over which C(t) **falls the most**. Formally, it is the pair of
dates t_peak < t_trough that maximises

```
C(t_peak) − C(t_trough)
```

This is the "maximum drawdown" of the curve: the biggest fall from any earlier high point to any
later low point.

- **Spring transition** = the day after t_peak (the first day of the season).
- **Fall transition** = the day after t_trough (the first day after the season).
- **CUI** = the sum of daily stress over the season. Without a stress cap (Section 5), it equals
  −(C(t_peak) − C(t_trough)).

### Why not simply the highest and lowest points of the year?

Winter downwelling usually outweighs summer upwelling, so C(t) tends to end the year higher than
it started. Its highest point is then in December, not in spring. At DESW1 its lowest point is
often 1 January. The largest-drop criterion avoids this because it looks for the biggest *decline*,
wherever it occurs.

### A useful property

Within the season found this way, C(t) never climbs back above its starting value and never falls
below its final value. The season therefore contains no stretch of net downwelling large enough to
undo the upwelling that came before it.

## 5. Washington: limiting the influence of storms (stress cap)

At DESW1 the upwelling season looks different from Newport. There are many days of **weak**
northerly (upwelling-favourable) wind, interrupted by a few **strong** southerly storms. Because
stress grows with the square of wind speed, one storm can cancel weeks of weak upwelling winds.

In 2024, for example, 16–24 days per month from April to September had upwelling-favourable stress,
yet with the north–south wind alone C(t) fell by only 0.40 N/m²·days over that whole period. Rotating
to the coastline (Section 2) reduces the problem, because the summer northwesterlies then count in
full, but storms still shape where the largest drop falls.

To find the season dates at Washington, each day's stress is first **limited to ±0.085 N/m²**
(`stress_cap` in `data_specs.json`). This reduces the weight of the most extreme storm days, so the
cumulative curve reflects more of **how persistently** the wind is upwelling-favourable.

- The cap is used **only to find the dates**. The CUI is still the sum of the full, uncapped
  stress over the season.
- **Choosing the cap is a trade-off.** A smaller cap gives longer seasons: with ±0.02, 2024 runs
  from 30 March to 4 October. But then the climatological cumulative curve (Section 9) rises slightly
  above zero (+0.05) in early summer, because June storms in several years add up to a positive bump
  in the average stress. ±0.085 keeps the climatological curve at or below zero. With it, 2024 runs
  from 30 March to 28 July, compared with 12 April–28 July without a cap. This value is
  **provisional** and will be reviewed.
- Even with the cap, the cumulative curve for an individual Washington season can briefly rise
  above zero early on when a storm occurs.
- Oregon does not use a cap. Its upwelling winds are strong enough that storms do not dominate,
  and a cap would distort some Oregon years.

## 6. Checking that a season is real

The largest drop always exists, even in a year with essentially no upwelling. A season is accepted
only if:

- the net drop is at least `min_net_drop` (Oregon 0.5, Washington 0.3 N/m²·days; for Washington it
  is measured on the capped curve); and
- it lasts at least `min_season_days` (30 days).

Otherwise the year is reported as having no upwelling season. If too little data was available,
the message says the result is probably caused by **insufficient data**.

## 7. Optional fine-tuning of the dates

For Oregon the transition dates may be adjusted by up to `refine_days` (14 days) to the start of the
nearest sustained run of negative (spring) or positive (fall) stress. This uses a 7-day running mean
and the run-length and strength tests in `data_specs.json`. The adjustment can never move a date
further than that window, so the cumulative-sum result remains the anchor. Washington does not use
this step (`refine_days: 0`).

### Setting the start date by hand

When expert judgement says the season began on a particular day, the spring transition can be set
manually (`--start-date`). The end is then found with the same logic as in Section 4: it is the
lowest point of the cumulative curve after that date, which gives the largest drop starting from the
chosen day. A manually set start is never adjusted, is never rejected by the checks in Section 6
(only warned about), and is labelled on the figure. Manual starts are recorded for one station and
one year at a time (in `data_specs.json`), so a judgement made for one year never affects any other.
The climatology always uses the automatic starts.

## 8. Flags: telling the reader when to be cautious

Each season is checked for conditions that make the dates less certain:

| Flag | Meaning |
|------|---------|
| `AMBIGUOUS_START` / `AMBIGUOUS_END` | A separate decline before or after the season is at least half as large as the main one. This could be a false start, or a second season. |
| `PROVISIONAL_END` | The lowest point is the last day of data, so the season may not have ended yet (for example the current year, or a station outage). |
| `GAPS_NEAR_START` / `GAPS_NEAR_END` | Missing days within two weeks of a transition. Missing days add nothing to C(t), so the date may be shifted. |
| `LOW_COVERAGE` | Fewer than 85% of March–October days have data. |
| `UNUSUAL_START` | The spring transition falls outside the station's usual range (about the 5th–95th percentile of past years). |
| `MANUAL_START` | The spring transition was set by hand rather than found by the method. |

Flags do not change the result. They are printed as warnings so that the result can be checked by
eye.

## 9. Climatology

The climatology describes a "typical" year at each station, so that an individual year can be
compared with it.

1. **Average stress year:** for each calendar day, the mean and standard deviation of daily stress
   across all complete years (years with at least 80% of days observed).
2. **Climatological season:** the same largest-drop method is applied to the average stress year.
   For Washington, each year's daily stress is capped **before** averaging; capping after averaging
   would have no effect, because averaging already mixes the storms into a small mean.
3. **Climatological cumulative curve:** each year's stress is summed over the climatological season
   window. The mean and standard deviation of those curves across years are shown on the figures
   as a dashed line and a gray band.

The season of the average year is **weaker and shorter than the average of the individual years'
seasons**. This is expected: each year's season starts and ends at different times, and averaging
the daily stress first blurs the transitions. Both are saved in
`climatology/<stn>_climatology_season.json`.

## 10. Summary of the procedure

1. Convert the wind observations to daily alongshore wind stress (negative = upwelling-favourable).
2. Sum it from 1 January. For Washington, cap each day at ±0.085 N/m² first, to find the dates only.
3. Find the largest net decline of that curve. The days after its peak and its low point are the
   spring and fall transitions.
4. Reject the season if the decline is too small or too short.
5. Optionally adjust the dates slightly to nearby sustained wind events (Oregon only).
6. Report the CUI as the sum of the uncapped stress over the season, together with any caution flags.
7. Compare with the climatology built the same way from all complete years.
