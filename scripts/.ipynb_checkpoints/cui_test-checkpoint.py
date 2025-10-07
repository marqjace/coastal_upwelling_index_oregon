# Cumulative Upwelling Index Calculation Script

# Created on 2024-10-07 by Jace Marquardt - Oregon State University
# Last Updated 2025-09-23 by Jace Marquardt

# Wind Stress Functions by Filipe Fernandes (https://github.com/ocefpaf)


# Imports 
import os
import argparse
import numpy as np
import matplotlib.pyplot as plt
from datetime import datetime, timedelta
import pandas as pd
import metpy
import metpy.calc
from metpy.units import units

def main(year: int):

    # Open first dataset up to the 45-day realtime (found at https://www.ndbc.noaa.gov/station_history.php?station=nwpo3)
    ds1 = pd.read_csv(os.path.expanduser(f'~/grg/cui/{year}/nwpo3_{year}.txt'), sep='\s+', header=1)
    print(f'\nOpening historical dataset...')

    ds1.columns = ds1.columns.str.strip() # Strip whitespace from column names
    ds1.rename(columns={'#yr': 'year', 'mo': 'month', 'dy': 'day', 'hr': 'hour', 'mn': 'minute', 'degT': 'wdir'}, inplace=True) # Rename columns for clarity
    ds1['time'] = pd.to_datetime(ds1[['year', 'month', 'day', 'hour', 'minute']]) # Convert to datetime
    ds1.replace(['MM', 99.0], np.nan, inplace=True) # Replace "MM" values with NaNs

    # Open second dataset with 45-day realtime values (found at https://www.ndbc.noaa.gov/station_realtime.php?station=nwpo3)
    realtime_filepath = os.path.expanduser(f'~/grg/cui/{year}/realtime.txt')

    if os.path.exists(realtime_filepath):
        ds2 = pd.read_csv(os.path.expanduser(f'~/grg/cui/{year}/realtime.txt'), sep='\s+', header=1)
        print(f'Opening realtime dataset...')

        ds2.columns = ds2.columns.str.strip() # Strip whitespace from column names
        ds2.rename(columns={'#yr': 'year', 'mo': 'month', 'dy': 'day', 'hr': 'hour', 'mn': 'minute', 'degT': 'wdir'}, inplace=True) # Rename columns for clarity
        ds2['time'] = pd.to_datetime(ds2[['year', 'month', 'day', 'hour', 'minute']]) # Convert to datetime
        ds2.replace(['MM', 99.0], np.nan, inplace=True) # Replace "MM" values with NaNs

        # Modify ds2
        ds2.replace('MM', np.nan, inplace=True) # Replace "MM" values with NaNs
        ds2.sort_values(by=['time'], ascending=True, inplace=True) # Sort by time
        ds2.reset_index(drop=True, inplace=True) # Reset index
        ds2.drop(['hPa.1'], axis=1, inplace=True) # Drop unnecessary columns

        # Combine and modify datasets
        frames = [ds1,ds2]
        ds = pd.concat(frames) # Concatenate datasets
        ds.sort_values(by=['time'], inplace=True) # Sort by time
        ds.reset_index(drop=True, inplace=True) # Reset index
        ds.set_index(['time'], inplace=True) # Set time as index
        if year in [2022, 2023, 2024]:
            ds.drop(['year', 'month', 'day', 'hour', 'minute', 'sec', 'sec.1', 'hPa', 'degC.1', 'degC.2', 'ft', 'degT.1', 'm', 'm/s.1'], axis=1, inplace=True) # Drop unnecessary columns
        else:
            ds.drop(['year', 'month', 'day', 'hour', 'minute', 'sec', 'sec.1', 'hPa', 'degC.1', 'degC.2', 'ft', 'degT.1', 'm', 'm/s.1', 'nmi', 'deg'], axis=1, inplace=True) # Drop unnecessary columns
        print(f"Concatenating datasets...")
    else:
        # Combine and modify datasets
        frames = [ds1]
        ds = pd.concat(frames) # Concatenate datasets
        ds.sort_values(by=['time'], inplace=True) # Sort by time
        ds.reset_index(drop=True, inplace=True) # Reset index
        ds.set_index(['time'], inplace=True) # Set time as index
        if year in [2022, 2023, 2024]:
            ds.drop(['year', 'month', 'day', 'hour', 'minute', 'sec', 'sec.1', 'hPa', 'degC.1', 'degC.2', 'ft', 'degT.1', 'm', 'm/s.1'], axis=1, inplace=True) # Drop unnecessary columns
        else:
            ds.drop(['year', 'month', 'day', 'hour', 'minute', 'sec', 'sec.1', 'hPa', 'degC.1', 'degC.2', 'ft', 'degT.1', 'm', 'm/s.1', 'nmi', 'deg'], axis=1, inplace=True) # Drop unnecessary columns
        print(f"No realtime dataset found.")

    # Export dataset to text file (keep header row and index column)
    path = os.path.expanduser(f'~/grg/cui/{year}/{year}_tmp.txt')

    with open(path, 'w') as f:
        ds_string = ds.to_string()
        f.write(ds_string)
    print(f"\nExporting concatenated dataset as '{year}_tmp.txt'...")

    # Create variables for wind direction, wind speed, and air temperature
    wdir = ds['wdir'].values
    wspeed = ds['m/s'].values
    temp = ds['degC'].values

    # Calculate U,V wind components
    ucomp = []
    vcomp = []

    for dir, speed in zip(wdir, wspeed):
        u, v = metpy.calc.wind_components(float(speed) * units('m/s'), float(dir) * units.deg)
        ucomp.append(u.magnitude)
        vcomp.append(v.magnitude)
    print(f"\nCalculating wind components...")

    # Convert to DataFrame
    ucomp = pd.DataFrame(ucomp, columns=['ucomp'], index=ds.index)
    vcomp = pd.DataFrame(vcomp, columns=['vcomp'], index=ds.index)
    ds['ucomp'] = ucomp # Add ucomp to dataset
    ds['vcomp'] = vcomp # Add vcomp to dataset
    vcomp_new = ds['vcomp'] # Create new variable for vcomp

    def find_upwell(df, min_duration='7D', upwell_threshold=-0.075, max_threshold=-0.1, downwell_threshold=0.025):
        """
        Find upwelling and downwelling events in a dataset based on slope, duration, and stress threshold.

        Parameters:
            df (pd.DataFrame): DataFrame with 'time' as index and 'stress' as a column.
            min_duration (str or pd.Timedelta): Minimum duration for stress to remain negative.
            stress_threshold (float): Minimum stress value (negative) for an event to be considered valid.

        Returns:
            pd.DatetimeIndex: Start dates of upwelling events.
        """
        if not isinstance(df.index, pd.DatetimeIndex):
            df.index = pd.to_datetime(df.index)

        # Find where stress is zero or crosses zero
        zero_crossings = df['stress'] == 0
        zero_crossings |= (df['stress'].shift(1) > 0) & (df['stress'] < 0)  # Detect zero crossings

        # Create a column to store the last zero crossing
        df['last_zero'] = pd.Series(df.index.where(zero_crossings), index=df.index).ffill()

        # Find where stress is negative
        negative_stress = df['stress'] < 0

        # Group consecutive negative periods
        df['negative_group'] = (negative_stress != negative_stress.shift()).cumsum()  # Group consecutive True values
        negative_groups = df.loc[negative_stress].groupby('negative_group')

        # Filter groups by minimum duration and stress threshold
        min_duration = pd.to_timedelta(min_duration)
        valid_groups = []
        for group_id, group in negative_groups:
            duration = group.index[-1] - group.index[0]
            min_stress = group['stress'].min()
            if duration >= min_duration and min_stress <= upwell_threshold or min_stress <= max_threshold:
                valid_groups.append(group)

        # Extract start dates of valid groups
        start_dates = pd.DatetimeIndex([group['last_zero'].iloc[0] for group in valid_groups])

        if not start_dates.empty:  # Ensure there is at least one start date
            first_start_date = start_dates[0]  # Get the first start date

        # Create a mask to filter the dataset
        mask = df.index >= first_start_date

        # Apply the mask to the dataset
        upwelling_period = df[mask].copy()  # Ensure it's a copy to avoid SettingWithCopyWarning

        # Find where stress is positive
        positive_stress = upwelling_period['stress'] > 0

        # Group consecutive positive periods
        upwelling_period.loc[:, 'positive_group'] = (positive_stress != positive_stress.shift()).cumsum()  # Group consecutive True values
        positive_groups = upwelling_period.loc[positive_stress].groupby('positive_group')

        valid_groups2 = []
        for group_id, group in positive_groups:
            duration = group.index[-1] - group.index[0]
            max_stress = group['stress'].max()
            if duration >= min_duration and max_stress >= downwell_threshold:
                valid_groups2.append(group)

        # Extract end dates of valid groups
        end_dates = pd.DatetimeIndex([group['last_zero'].iloc[0] for group in valid_groups2])

        if not end_dates.empty:
            first_end_date = end_dates[0]
            mask = upwelling_period.index <= first_end_date
            upwelling_period = upwelling_period[mask]
            print(f"The upwelling period starts on {first_start_date} and ends on {first_end_date}")
        else:
            first_end_date = df.index[-1]  # fallback: most recent timestamp
            mask = upwelling_period.index <= first_end_date
            upwelling_period = upwelling_period[mask]
            print(f"The upwelling period starts on {first_start_date}, "
                  f"but no valid end date was found → using {first_end_date} instead.")

        return upwelling_period

    # Wind Stress Functions adapted from: https://github.com/pyoceans/python-airsea/blob/master/airsea/windstress.py
    kappa = 0.4  # von Karman's constant
    Charnock_alpha = 0.011  # Charnock constant for open-ocean
    R_roughness = 0.11  # Limiting roughness Reynolds for aerodynamically smooth flow
    g = 9.8  # Acceleration due to gravity [m/s^2]

    def cdn(sp, z, drag='largepond', Ta=temp):
        """Computes neutral drag coefficient and wind speed at 10 m."""
        sp, z, Ta = np.asarray(sp), np.asarray(z), np.asarray(Ta)
        tol = 0.00001

        if drag == 'largepond':
            a = np.log(z / 10.) / kappa
            u10o = np.zeros(sp.shape)
            cd = 1.15e-3 * np.ones(sp.shape)
            u10 = sp / (1 + a * np.sqrt(cd))
            ii = np.abs(u10 - u10o) > tol

            while np.any(ii):
                u10o = u10
                cd = (4.9e-4 + 6.5e-5 * u10o)
                cd[u10o < 10.15385] = 1.15e-3
                u10 = sp / (1 + a * np.sqrt(cd))
                ii = np.abs(u10 - u10o) > tol

        else:
            raise ValueError('Unknown method')

        return cd, u10

    def stress(sp, z=10., drag='largepond', rho_air=1.22, Ta=temp):
        """Computes the neutral wind stress."""
        z, sp = np.asarray(z), np.asarray(sp)
        Ta, rho_air = np.asarray(Ta), np.asarray(rho_air)

        if drag == 'largepond':
            cd, sp = cdn(sp, z, 'largepond')
        else:
            raise ValueError('Unknown method')

        tau = rho_air * (cd * sp * np.abs(sp))

        return tau


    # Apply the windstress function to convert m/s to N/m^2
    vcomp_Nm2 = stress(vcomp_new, drag='largepond', z=10)
    print(f"\nCalculating wind stress...")

    ds['stress'] = vcomp_Nm2 # Add wind stress to dataset
    ds = ds.resample('D').mean(numeric_only=True) # Resample to daily mean values
    ds['stress'] = np.round(ds['stress'], 3) # Round to 3 decimal places
    stress = ds['stress'] # Create new variable for stress

    # Create new columns for positive and negative wind stress
    ds['positive_stress'] = ds['stress'].apply(lambda x: x if x > 0 else 0)
    ds['negative_stress'] = ds['stress'].apply(lambda x: x if x < 0 else 0)

    # Specify path for export. Creates new file with combined dataset.
    path = os.path.expanduser(f'~/grg/cui/{year}/{year}_with_stress.txt')
    with open(path, 'w') as f:
        ds_string = ds.to_string()
        f.write(ds_string)
    print(f"\nExporting new dataset as '{year}_with_stress.txt'...")

    # Adjust threshold if necessary
    upwelling_period = find_upwell(ds)  # Lowered threshold for better detection

    start = upwelling_period.index[0]  # Start date of upwelling period
    end = upwelling_period.index[-1]  # End date of upwelling period

    upwell_stress = upwelling_period['stress'].values

    # Calculate the cumulative wind stress for the upwelling season
    cumulative_sum = np.cumsum(upwell_stress)
    print(f"\nCalculating cumulative wind stress...")

    # Initialize a dictionary to store cumulative sum for each date
    cumsum_by_date = {}

    # Iterate over each date in the upwelling period
    for i, current_date in enumerate(upwelling_period.index):
        # Calculate the cumulative sum up to the current date
        cumsum_value = np.cumsum(upwell_stress[:i + 1])[-1]  # Cumulative sum up to the current date
        cumsum_value = round(cumsum_value, 3)  # Round to 3 decimal places
        cumsum_by_date[current_date] = cumsum_value

    # Save the cumulative sum values for each date to a text file
    output_path = os.path.expanduser(f'~/grg/cui/{year}/{year}.txt')

    with open(output_path, 'w') as file:
        file.write(f"# Spring Transition Day: {start}\n# Fall Transition Day: {end}\n# Column 1: Yearday\n# Column 2: Northward Wind Stress (N/m^2 Days)\n")
        for date in ds.index:
            # Convert date to yearday format
            yearday = date.strftime('%j')  # '%j' gives the day of the year as a zero-padded decimal number (001-366)

            # Check if the date is within the start and end range
            if start <= date <= end:
                cumsum_value = cumsum_by_date.get(date, "NaN")  # Get cumulative sum or default to NaN
            else:
                cumsum_value = "NaN"  # Assign NaN for dates outside the range

            # Write the yearday and cumulative sum to the file
            file.write(f"{yearday}\t{cumsum_value}\n")

    print(f"\nWind stress values saved to '{year}.txt'")

    # Create timestamp for the figure
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f'cui_{year}_{timestamp}.png'

    # Create plot
    fig, ax = plt.subplot_mosaic([['upper', 'upper', 'upper'],
                                   ['lower', 'lower', 'lower'],
                                         ['lower', 'lower', 'lower']],
                                  figsize=(10, 12), layout="constrained", dpi=300)

    point_colors = c=np.where(stress<0, 'b', 'r')
    ax['upper'].scatter(ds.index, stress, c=point_colors, s=1)

    # Fill the area under the curve
    ax['upper'].fill_between(ds.index, stress, where=(stress >= 0), interpolate=True, color='r', alpha=1)
    ax['upper'].fill_between(ds.index, stress, where=(stress < 0), interpolate=True, color='b', alpha=1)

    ax['upper'].set_xticklabels([])
    ax['upper'].set_xticks((datetime(year,1,1), datetime(year,2,1), datetime(year,3,1), datetime(year,4,1), datetime(year,5,1), datetime(year,6,1), datetime(year,7,1), 
                datetime(year,8,1), datetime(year,9,1), datetime(year,10,1), datetime(year,11,1), datetime(year,12,1)))
    ax['upper'].set_xticklabels(('J', 'F', 'M', 'A', 'M', 'J', 'J', 'A', 'S', 'O', 'N', 'D'))
    ax['upper'].set_xlim(datetime(year,1,1), datetime(year+1,1,1))
    ax['upper'].xaxis.set_label_position('top') 
    ax['upper'].xaxis.tick_top()
    ax['upper'].tick_params(width=1, top=True, right=True, bottom=False, direction='in', which='both')

    sec = ax['upper'].secondary_xaxis(location=0)
    sec.set_xticks([datetime(year,1,1), datetime(year,3,1), datetime(year,4,30),
                    datetime(year,6,29), datetime(year,8,28), datetime(year,10,27),
                    datetime(year,12,26)])
    sec.set_xticklabels(['0', '60', '120', '180', '240', '300', '360'])
    sec.tick_params(width=1, top=False, right=False, bottom=True, direction='in', which='both')

    ax['upper'].set_yticks((-0.3, 0.0, 0.3, 0.6, 0.9))
    ax['upper'].set_yticklabels((-0.3, 0.0, 0.3, 0.6, 0.9))
    ax['upper'].set_ylim(-0.3, 0.9)

    ax['upper'].set_ylabel(r'Wind Stress (N/m$^2$)')
    ax['upper'].set_title(f'{year}')

    ax['lower'].plot(upwelling_period.index, cumulative_sum, c='b', alpha=0.75)
    ax['lower'].set_xticklabels([])
    ax['lower'].set_xticks((datetime(year,1,1), datetime(year,2,1), datetime(year,3,1), datetime(year,4,1), datetime(year,5,1), datetime(year,6,1), datetime(year,7,1), 
                datetime(year,8,1), datetime(year,9,1), datetime(year,10,1), datetime(year,11,1), datetime(year,12,1)))
    ax['lower'].set_xticklabels(('J', 'F', 'M', 'A', 'M', 'J', 'J', 'A', 'S', 'O', 'N', 'D'))
    ax['lower'].set_xlim(datetime(year,1,1), datetime(year+1,1,1))
    ax['lower'].xaxis.set_label_position('top') 
    ax['lower'].xaxis.tick_top()
    ax['lower'].tick_params(width=1, top=True, right=True, bottom=False, direction='in', which='both')
    ax['lower'].set_yticks((0, -1, -2, -3, -4))
    ax['lower'].set_yticklabels((0, -1, -2, -3, -4))

    sec2 = ax['lower'].secondary_xaxis(location=0)
    sec2.set_xticks([datetime(year,1,1), datetime(year,3,1), datetime(year,4,30),
                     datetime(year,6,29), datetime(year,8,28), datetime(year,10,27),
                     datetime(year,12,26)])
    sec2.set_xticklabels(['0', '60', '120', '180', '240', '300', '360'])
    sec2.tick_params(width=1, top=False, right=False, bottom=True, direction='in', which='both')

    base_dir = os.path.expanduser("~/grg/cui/")
    figures_dir = os.path.join(base_dir, f"figures")

    # Create folder if it doesn't exist
    os.makedirs(figures_dir, exist_ok=True)
    print(f"\nFigure directory: {figures_dir}")

    ax['upper'].axvspan(start, end, color='k', alpha=0.05)
    ax['lower'].axvspan(start, end, color='k', alpha=0.05)

    ax['lower'].set_ylabel(r'Cumulative Wind Stress (N/m$^2$Days)')
    sec2.set_xlabel(f'Yearday {year}')

    ax['lower'].text((upwelling_period.index.max() + timedelta(days=5)), cumulative_sum.min(), str(round(cumulative_sum.min(),3)) + ' ' + r'N/m$^2$Days')
    
    # Add footer text
    if year == 2025:
        plt.figtext(0.5, 0.4, f"               !! PRELIMINARY !!\nupwelling season not concluded yet", fontsize=15, color='r')
    plt.figtext(0.07, 0.05, f"created: {timestamp}", fontsize=12, color='k')

    plt.show()
    filepath = os.path.join(figures_dir, filename)
    fig.savefig(filepath, dpi=300, bbox_inches="tight")
    plt.close()
    print(f"Figure saved as '{filename}'")
    print(f"\nDone!")
    
if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Cumulative Upwelling Index Calculation")
    parser.add_argument("year", type=int, help="Year to process (e.g., 2025)")
    args = parser.parse_args()

    main(args.year)
