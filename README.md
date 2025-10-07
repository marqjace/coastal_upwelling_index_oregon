# README.md

How to run the cui.py script to create {year}.txt file and corresponding figure.

Need:
- Directory labeled by the year containing:
    - nwp03_{year}.txt file and/or
    - realtime.txt file
    
nw30p.txt file is created by https://www.ndbc.noaa.gov/station_history.php?station=nwpo3.
Manually concatenate all of the historical standard meteorological data into one file called nw30p_{year}.txt if whole year data is not available (see /2025 for example).

In order to have the current month's data, you need to create realtime.txt by downloading the 45-day realtime standard meteorological data, concatenating the latest days, and renaming the file to realtime.txt (see /2025 for example).

nwp03.txt is required, but realtime.txt is not required (see /2024 for example). nwpo3_2024.txt is from this link: https://www.ndbc.noaa.gov/download_data.php?filename=nwpo3h2024.txt.gz&dir=data/historical/stdmet/

Once you have these two files, in terminal type "python3 cui.py {year}"; ex: "python3 cui.py 2025". This will create a "/figures" directory and plot the cumulative upwelling index.