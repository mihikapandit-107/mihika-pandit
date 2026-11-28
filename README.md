Name: Mihika Deepak Pandit
Email: mihikapandit10@gmail.com
Video: <YOUR UNLISTED YOUTUBE/DRIVE LINK>
Run: python check.py <C:\Users\Deepak\Downloads\ridgeline_data_pack (2)>

# Ridgeline network checker

Reads a data pack (`stations.csv`, `data/Sxx.csv`, `gps/Sxx.nmea`) and writes `flags.csv` into the folder you run it from.
Only needs `python >= 3.9`, `pandas`, `numpy` (`pip install -r requirements.txt`). The data pack is not in this repo.

```
python check.py ../ridgeline_data_pack      # writes ./flags.csv
python tools/make_report.py ../ridgeline_data_pack flags.csv report.html   # optional: rebuilds the report
```

Result on the pack I was given: 30 flags (11 exclude, 4 correct, 15 keep). `report.html` / `report.pdf` is the two-page report for the coordinator.

## Principle
Every flag has to be provable from the data. The code never reads `maintenance_log.md`; I read the log afterwards
to check my findings made sense (they all matched a note, except S03, whose problems nobody wrote down).

## What each check does
| Check | How | Typical result |
|---|---|---|
| Logger clock vs GPS | Parse `$GPRMC` (checksum verified, `V` no-fix sentences ignored); logger timestamp minus GPS time; runs of >= 3 fixes off by >= 5 min. Start row is taken from a backward jump in the logger timestamps if one matches. | S06: 6 h behind after a restart, so add 6 h |
| Duplicates / gaps | Repeated timestamps (compares values with the first copy); missing intervals > 30 min; series starting late or ending early | S08 gap, S08 repeated day |
| Metadata | Median GPS fix vs install sheet (> 1 km); GPS altitude vs sheet elevation (> 80 m) | S05 latitude |
| Impossible values / spikes | Sensor error codes (-40, 85), RH below 0, pressure outside what the elevation allows, GHI above 1500; single points far from the 1 h rolling median | S03 four error readings |
| Frozen sensor | Identical value for >= 3 h (temp, pressure, wind direction when windy, non-zero wind) | S03 temperature, 80 h |
| Humidity saturation | RH >= 97% for >= 6 h. If the other stations are dry, exclude; if they are humid too, keep | S05 excluded, fog days kept |
| Pressure step | Station minus the median of the others after removing each station's mean; best single mean-shift (binary segmentation). The side that agrees with the standard atmosphere for the elevation is the right one | S02 +6.7 hPa |
| Wind scale step | log(wind / network wind), 1 h smoothed to find the step, refined on the 10-min data; if the factor is near a unit ratio (3.6, 1.609, ...) say so | S07 m/s, multiply by 3.6 |
| Daytime temperature drift | Daytime residual vs others modelled as a + b·GHI + c·GHI·(days since t0); t0 searched on a half-day grid; reported only if it explains >= 20% of variance and gives >= 1.5 C at full sun by the end | S04 |
| Rain gauge | 10-min amounts >= 6 mm with dry neighbours = bucket dump; walk back to when the gauge stopped agreeing with the network; also dead gauge on >= 2 wet days | S04 |
| Keep rows | Network-wide storms, humidity near 100% that neighbours share, rain tips below freezing, low pressure that matches the elevation | storm 29-30 Mar, S01 |

Each check runs inside its own try/except, so one failure cannot stop the rest. I tested on a modified copy of the pack (a station removed, GPS file missing, truncated file): it still ran.

## Assumptions
- Timestamps are the end of the 10-minute interval, as stated in the pack README; I did not shift them.
- `exclude` removes readings, `correct` means a stated fix (shift, offset or multiply), `keep` records something odd that is real.
- For a duplicate block, the first copy is kept and the repeat is marked exclude.
- Thresholds were chosen by looking at this pack; they are conservative on purpose (prefer missing a small problem to flooding the coordinator).

## What I did not get to
- S04 temperature: I exclude the daytime readings rather than correct them; a growing, sunshine-dependent error is not safely correctable without a reference sensor.
- Only the pressure and wind step detectors look for a *change in level*; a slow drift in pressure or humidity would not be caught.
- No check for a pyranometer that is shaded or dirty (GHI vs clear-sky model).
- No check for wind direction offsets or a stuck rain bucket that never tips at all.
- On a pack with fewer than four stations the network comparisons are skipped.
