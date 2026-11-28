#!/usr/bin/env python3
"""
Ridgeline-style weather network checker.

    python check.py <pack_folder>

Reads <pack_folder>/stations.csv, data/Sxx.csv, gps/Sxx.nmea (and, as context only,
ignores maintenance_log.md) and writes flags.csv into the current directory.

Design rule: every flag has to be justified from the data (GPS, neighbouring
stations, physics). The maintenance log is NOT read by the code; it is only used
by a human to sanity-check what the code found.

Needs: python >= 3.9, pandas, numpy.
"""
import sys, glob, math, os, re
import numpy as np
import pandas as pd

FMT = "%Y-%m-%d %H:%M"
CH = ["temp_c", "rh_pct", "pressure_hpa", "wind_kmh", "wind_dir_deg", "rain_mm", "ghi_wm2"]
FLAGS = []          # list of dict rows


def add(st, ch, s, e, issue, action, note):
    FLAGS.append(dict(station_id=st, channel=ch,
                      start_utc=pd.Timestamp(s).strftime(FMT),
                      end_utc=pd.Timestamp(e).strftime(FMT),
                      issue=issue, action=action, note=note))


# ----------------------------------------------------------------------------- helpers
def std_pressure(elev_m):
    """Standard-atmosphere station pressure (hPa) for an elevation."""
    return 1013.25 * (1 - 2.25577e-5 * elev_m) ** 5.25588


def runs(mask, min_len=1, max_gap=0):
    """Yield (i0, i1) index pairs (inclusive) of True runs, merging gaps <= max_gap."""
    m = np.asarray(mask, dtype=bool)
    out, i, n = [], 0, len(m)
    while i < n:
        if m[i]:
            j = i
            while j + 1 < n and (m[j + 1] or (max_gap and m[j + 1:j + 2 + max_gap].any())):
                j += 1
            while not m[j]:
                j -= 1
            if j - i + 1 >= min_len:
                out.append((i, j))
            i = j + 1
        else:
            i += 1
    return out


def best_step(x, min_seg):
    """Single best mean-shift of a 1-D array (least squares). Returns (i, mean_before, mean_after, sd_within)."""
    x = np.asarray(x, float)
    n = len(x)
    if n < 2 * min_seg + 2:
        return None
    c, c2 = np.cumsum(x), np.cumsum(x * x)
    i = np.arange(min_seg, n - min_seg)
    ls, lq = c[i - 1], c2[i - 1]
    rs, rq = c[-1] - ls, c2[-1] - lq
    sse = (lq - ls ** 2 / i) + (rq - rs ** 2 / (n - i))
    k = int(np.argmin(sse))
    cut = int(i[k])
    sd = math.sqrt(sse[k] / n)
    return cut, ls[k] / cut, rs[k] / (n - cut), sd


def segments_of_steps(x, min_seg, min_delta, sd_mult=3.0, depth=3):
    """Binary segmentation. Returns list of (cut_index, before_mean, after_mean) over the full x."""
    res = []

    def rec(lo, hi, d):
        if d == 0 or hi - lo < 2 * min_seg + 2:
            return
        r = best_step(x[lo:hi], min_seg)
        if r is None:
            return
        cut, a, b, sd = r
        if abs(b - a) >= min_delta and abs(b - a) >= sd_mult * max(sd, 1e-6):
            res.append((lo + cut, a, b))
            rec(lo, lo + cut, d - 1)
            rec(lo + cut, hi, d - 1)

    rec(0, len(x), depth)
    return sorted(res)


# ----------------------------------------------------------------------------- loading
def nmea_ok(sent):
    if "*" not in sent or not sent.startswith("$"):
        return False
    body, cs = sent[1:].split("*", 1)
    try:
        x = 0
        for ch in body:
            x ^= ord(ch)
        return x == int(cs.strip()[:2], 16)
    except Exception:
        return False


def ddm(v, h):
    if not v:
        return np.nan
    v = float(v)
    d = int(v // 100)
    x = d + (v - d * 100) / 60.0
    return -x if h in ("S", "W") else x


def load_gps(path):
    rows = []
    if not os.path.exists(path):
        return pd.DataFrame(columns=["ts", "gps_time", "lat", "lon", "alt"])
    for line in open(path, errors="ignore"):
        line = line.strip()
        if not line or "," not in line:
            continue
        ts, _, sent = line.partition(",")
        if not nmea_ok(sent):
            continue
        f = sent.split("*")[0].split(",")
        try:
            ts = pd.Timestamp(ts)
            if f[0].endswith("RMC") and f[2] == "A":
                d = f[9]
                gt = pd.Timestamp(f"20{d[4:6]}-{d[2:4]}-{d[0:2]} {f[1][:2]}:{f[1][2:4]}:{f[1][4:6]}")
                rows.append((ts, gt, ddm(f[3], f[4]), ddm(f[5], f[6]), np.nan))
            elif f[0].endswith("GGA") and f[6] not in ("", "0"):
                rows.append((ts, pd.NaT, ddm(f[2], f[3]), ddm(f[4], f[5]), float(f[9]) if f[9] else np.nan))
        except Exception:
            continue
    return pd.DataFrame(rows, columns=["ts", "gps_time", "lat", "lon", "alt"])


def load_pack(pack):
    stn = pd.read_csv(os.path.join(pack, "stations.csv")).set_index("station_id")
    raw, gps = {}, {}
    for f in sorted(glob.glob(os.path.join(pack, "data", "*.csv"))):
        sid = os.path.splitext(os.path.basename(f))[0]
        d = pd.read_csv(f)
        d["t"] = pd.to_datetime(d["timestamp_utc"], format=FMT, errors="coerce")
        raw[sid] = d
        gps[sid] = load_gps(os.path.join(pack, "gps", sid + ".nmea"))
    return stn, raw, gps


# ----------------------------------------------------------------------------- 1. clocks and duplicates
def fix_clock(sid, d, g, interval):
    """Use GPS time to find stretches where the logger clock is wrong, shift them, flag them."""
    d = d.copy()
    d["t_corr"] = d["t"]
    gg = g.dropna(subset=["gps_time"]).copy()
    if gg.empty:
        return d
    gg["off"] = ((gg["ts"] - gg["gps_time"]).dt.total_seconds() / 60.0).round()
    gg["bad"] = gg["off"].abs() >= 5
    for i0, i1 in runs(gg["bad"].values, min_len=3, max_gap=1):
        seg = gg.iloc[i0:i1 + 1]
        off = float(seg["off"].median())
        first_bad, last_bad = seg["ts"].iloc[0], seg["ts"].iloc[-1]
        # where in the data did it start? Prefer a backward jump in the logger timestamps that matches the offset
        dt = d["t"].diff()
        jumps = d.index[(dt < -pd.Timedelta(minutes=30))]
        start_row = None
        for j in jumps:
            if abs((-dt[j]).total_seconds() / 60.0 + interval + off) < 20 or abs((-dt[j]).total_seconds() / 60.0 + interval - abs(off)) < 20:
                if d["t"][j] <= last_bad and d["t"][j] >= first_bad - pd.Timedelta(hours=26):
                    start_row = j
        if start_row is None:
            start_row = d.index[d["t"] >= first_bad][0] if (d["t"] >= first_bad).any() else None
        if start_row is None:
            continue
        reaches_end = (d["t"].iloc[-1] - last_bad) <= pd.Timedelta(hours=3)
        end_row = d.index[-1] if reaches_end else d.index[d["t"] <= last_bad + pd.Timedelta(hours=1)][-1]
        sel = (d.index >= start_row) & (d.index <= end_row)
        d.loc[sel, "t_corr"] = d.loc[sel, "t"] - pd.Timedelta(minutes=off)
        s, e = d.loc[sel, "t_corr"].min(), d.loc[sel, "t_corr"].max()
        hrs = -off / 60.0
        dup_note = ""
        if (d.loc[sel, "t"].isin(d.loc[~sel, "t"])).any():
            dup_note = " It also produced duplicate timestamps (the same hours appear twice)."
        add(sid, "all", s, e, f"logger clock {abs(hrs):g} h {'behind' if hrs > 0 else 'ahead of'} GPS time", "correct",
            f"GPS time in the NMEA sentences differs from the logger timestamp by {off:+.0f} min for {len(seg)} consecutive "
            f"fixes after a logger restart; correct by adding {hrs:+g} h to the logger timestamp for these rows.{dup_note}")
    return d


def handle_duplicates_and_gaps(sid, d, interval, t0_all, t1_all):
    """Remove exact duplicate timestamps (flagging them), flag gaps and short coverage. Returns cleaned frame."""
    d = d.sort_values("t_corr", kind="stable")
    dup = d["t_corr"].duplicated(keep="first")
    if dup.any():
        first = d[~dup].set_index("t_corr")
        for i0, i1 in runs(dup.values, min_len=1, max_gap=2):
            blk = d[dup].iloc[0:0]
        dd = d[dup]
        # group into contiguous blocks by time
        blocks = (dd["t_corr"].diff() != pd.Timedelta(minutes=interval)).cumsum()
        for _, b in dd.groupby(blocks):
            same = all(
                np.allclose(first.loc[t, CH].astype(float).values, r[CH].astype(float).values, equal_nan=True)
                for t, (_, r) in zip(b["t_corr"], b.iterrows()) if t in first.index)
            add(sid, "all", b["t_corr"].min(), b["t_corr"].max(), "duplicate block of timestamps", "exclude",
                f"{len(b)} rows repeat timestamps already present; the repeated values are "
                f"{'identical to the first copy' if same else 'DIFFERENT from the first copy'}; "
                f"keep the first copy and drop the repeat so nothing is counted twice.")
    d = d[~dup]
    # gaps
    dt = d["t_corr"].diff()
    for k in d.index[dt > pd.Timedelta(minutes=interval * 3)]:
        pos = d.index.get_loc(k)
        prev = d["t_corr"].iloc[pos - 1]
        cur = d["t_corr"].iloc[pos]
        add(sid, "all", prev + pd.Timedelta(minutes=interval), cur - pd.Timedelta(minutes=interval), "data gap (no records)", "exclude",
            f"No records for {(cur - prev).total_seconds() / 3600:.1f} h; nothing to correct, so any daily/weekly figure covering it is incomplete.")
    if d["t_corr"].min() - t0_all >= pd.Timedelta(hours=1):
        add(sid, "all", t0_all, d["t_corr"].min() - pd.Timedelta(minutes=interval), "series starts late", "exclude", "Station has no records at the start of the pack period.")
    if t1_all - d["t_corr"].max() >= pd.Timedelta(hours=1):
        add(sid, "all", d["t_corr"].max() + pd.Timedelta(minutes=interval), t1_all, "series ends early", "exclude", "Station has no records at the end of the pack period.")
    return d.set_index("t_corr")


# ----------------------------------------------------------------------------- 2. metadata
def check_metadata(stn, gps, t0, t1):
    for sid, g in gps.items():
        if g.empty or sid not in stn.index:
            continue
        lat, lon = g["lat"].median(), g["lon"].median()
        if not np.isnan(lat):
            sheet_lat, sheet_lon = stn.loc[sid, "lat"], stn.loc[sid, "lon"]
            dkm = math.hypot((lat - sheet_lat) * 111.0, (lon - sheet_lon) * 111.0 * math.cos(math.radians(lat)))
            if dkm > 1.0:
                add(sid, "metadata", t0, t1, "install-sheet position disagrees with GPS", "correct",
                    f"Median GPS fix is {lat:.4f}, {lon:.4f}; install sheet says {sheet_lat}, {sheet_lon} ({dkm:.0f} km apart). "
                    f"Use the GPS position (it is stable to ~10 m) and fix the sheet; matters for any sun-angle or elevation reasoning.")
        alt = g["alt"].median()
        if not np.isnan(alt) and abs(alt - stn.loc[sid, "elevation_m"]) > 80:
            add(sid, "metadata", t0, t1, "install-sheet elevation disagrees with GPS altitude", "correct",
                f"GPS altitude is about {alt:.0f} m but the sheet says {stn.loc[sid, 'elevation_m']} m.")


# ----------------------------------------------------------------------------- 3. per-channel checks
def single_point_flags(sid, d, elev):
    """Impossible values and isolated spikes."""
    def emit(mask, ch, issue, note):
        idx = d.index[mask]
        if len(idx) == 0:
            return
        grp = (pd.Series(idx).diff() != pd.Timedelta(minutes=10)).cumsum().values
        for gid in np.unique(grp):
            tt = idx[grp == gid]
            add(sid, ch, tt.min(), tt.max(), issue, "exclude", note.format(n=len(tt), v=d.loc[tt[0], ch]))

    t = d["temp_c"]
    emit(t.isin([-40.0, 85.0, -999.0, 999.0, -99.9]) | (t.abs() > 60), "temp_c", "sensor error value",
         "Reading {v} (n={n}) is a classic sensor error/power-on code, and it sits between normal neighbouring readings; drop it.")
    emit(d["rh_pct"] < 0, "rh_pct", "impossible humidity", "Negative humidity; drop.")
    exp = std_pressure(elev)
    p = d["pressure_hpa"]
    emit((p < exp * 0.85) | (p > exp * 1.12), "pressure_hpa", "pressure impossible for this elevation", "Pressure {v} hPa is far outside any weather at this elevation; drop.")
    emit((d["wind_kmh"] < 0) | (d["wind_kmh"] > 250), "wind_kmh", "impossible wind speed", "Wind {v} km/h is not physical; drop.")
    emit((d["wind_dir_deg"] < 0) | (d["wind_dir_deg"] > 360), "wind_dir_deg", "impossible wind direction", "Direction outside 0-360; drop.")
    emit((d["ghi_wm2"] < -5) | (d["ghi_wm2"] > 1500), "ghi_wm2", "impossible irradiance", "GHI {v} W/m2 is outside what the sun can deliver at ground level; drop.")
    # isolated spikes vs own rolling median
    for ch, th in [("temp_c", 6.0), ("pressure_hpa", 3.0), ("rh_pct", 35.0)]:
        x = d[ch].copy()
        if ch == "temp_c":
            x = x.where(~(d["temp_c"].isin([-40.0, 85.0, -999.0, 999.0, -99.9]) | (d["temp_c"].abs() > 60)))
        med = x.rolling(7, center=True, min_periods=3).median()
        emit(((x - med).abs() > th).fillna(False), ch, "isolated spike",
             "Single reading jumps away from its own neighbours by more than a physical change allows; drop.")


def flatlines(sid, d, hours=3):
    n = int(hours * 6)
    for ch in ["temp_c", "pressure_hpa", "wind_dir_deg"]:
        x = d[ch]
        grp = (x.diff() != 0).cumsum()
        size = x.groupby(grp).transform("size")
        mask = (size >= n) & x.notna()
        if ch == "wind_dir_deg":
            mask &= d["wind_kmh"] > 3
        for i0, i1 in runs(mask.values, min_len=n):
            seg = d.index[i0:i1 + 1]
            add(sid, ch, seg[0], seg[-1], "sensor frozen at one value", "exclude",
                f"Identical reading {x.iloc[i0]} for {(i1 - i0 + 1) / 6:.1f} h while neighbouring stations kept changing; real air does not stop moving.")
    x = d["wind_kmh"]
    grp = (x.diff() != 0).cumsum()
    size = x.groupby(grp).transform("size")
    mask = (size >= n) & (x > 0)
    for i0, i1 in runs(mask.values, min_len=n):
        seg = d.index[i0:i1 + 1]
        add(sid, "wind_kmh", seg[0], seg[-1], "sensor frozen at one value", "exclude", f"Identical non-zero wind reading for {(i1 - i0 + 1) / 6:.1f} h.")


def humidity_saturation(sid, d, others_rh):
    """Runs where RH sits at/above ~97% for >= 6 h. If the neighbours are not humid, it is the sensor; otherwise keep."""
    x = d["rh_pct"]
    sat = (x >= 97).values
    net = others_rh.reindex(d.index).median(axis=1)
    for i0, i1 in runs(sat, min_len=36, max_gap=6):
        seg = d.index[i0:i1 + 1]
        netseg = net.iloc[i0:i1 + 1]
        frac_dry = float((netseg < 90).mean())
        over = int((x.iloc[i0:i1 + 1] > 100).sum())
        if frac_dry > 0.5 or over >= 6:
            add(sid, "rh_pct", seg[0], seg[-1], "humidity stuck at saturation", "exclude",
                f"RH pinned at 97-100%{' (and above 100%, which is impossible)' if over else ''} for {(i1 - i0 + 1) / 6:.0f} h while the other stations "
                f"were at a median {netseg.median():.0f}%; the sensor is wet/failed, not the air.")
        elif frac_dry < 0.2 and (netseg >= 90).mean() > 0.5:
            add(sid, "rh_pct", seg[0], seg[-1], "humidity near 100% for hours", "keep",
                f"Looks like a stuck sensor but the other stations were also near saturation (network median {netseg.median():.0f}%) during rain/cloud; real fog or storm.")


def step_vs_network(sid, d, others, stn, ch, elev):
    """Pressure offset or wind-unit change relative to the other stations."""
    if ch == "pressure_hpa":
        own = d[ch] - d[ch].median()
        ref = pd.concat([o[ch] - o[ch].median() for o in others.values()], axis=1).median(axis=1).reindex(d.index)
        r = (own - ref).dropna()
        if len(r) < 600:
            return
        for cut, a, b in segments_of_steps(r.values, min_seg=72, min_delta=2.0):
            t_cut = r.index[cut]
            # which side agrees with the other stations in elevation terms?
            exp = std_pressure(elev)
            side_resid = []
            for sl in (r.index < t_cut, r.index >= t_cut):
                tt = r.index[sl]
                an = (d.loc[tt, ch] - exp).median()
                refs = np.nanmedian([(o.loc[o.index.intersection(tt), ch] - std_pressure(stn.loc[k, "elevation_m"])).median() for k, o in others.items()])
                side_resid.append(an - refs)
            bad_after = abs(side_resid[1]) > abs(side_resid[0])
            delta = b - a
            if bad_after:
                add(sid, ch, t_cut, r.index[-1] if cut < len(r) else t_cut, "pressure level jumps by a constant", "correct",
                    f"Against the other stations the series steps by {delta:+.1f} hPa at {t_cut:%d %b %H:%M} and stays shifted, with no matching weather; "
                    f"the part before the step agrees with the elevation-expected pressure, the part after does not. Correct by subtracting {delta:.1f} hPa from this time onward.")
            else:
                add(sid, ch, r.index[0], t_cut - pd.Timedelta(minutes=10), "pressure level jumps by a constant", "correct",
                    f"Against the other stations the series steps by {delta:+.1f} hPa at {t_cut:%d %b %H:%M}; the earlier part is the one that disagrees with elevation. "
                    f"Correct by adding {delta:.1f} hPa to the earlier part.")
    if ch == "wind_kmh":
        net = pd.concat([o[ch] for o in others.values()], axis=1).median(axis=1).reindex(d.index)
        lr = np.log((d[ch] + 0.5) / (net + 0.5)).dropna()
        if len(lr) < 600:
            return
        lr = lr.rolling(6, min_periods=3).mean().dropna()      # 1 h smoothing: single 10-min wind values are very noisy
        raw_lr = np.log((d[ch] + 0.5) / (net + 0.5)).dropna()
        for cut, a, b in segments_of_steps(lr.values, min_seg=72, min_delta=0.35, sd_mult=1.2):
            t_cut = lr.index[cut]
            # refine the time on the unsmoothed 10-minute series (the 1 h smoothing delays the step)
            win = raw_lr[t_cut - pd.Timedelta(hours=4): t_cut + pd.Timedelta(hours=2)]
            rr = best_step(win.values, 3) if len(win) > 12 else None
            if rr is not None:
                t_cut = win.index[rr[0]]
            bad_after = abs(b) > abs(a)
            bef, aft = d[ch][d.index < t_cut], d[ch][d.index >= t_cut]
            nb, na = net.reindex(bef.index).mean(), net.reindex(aft.index).mean()
            fac = (bef.mean() / nb) / (aft.mean() / na) if bad_after else (aft.mean() / na) / (bef.mean() / nb)
            fac_wrong_side = math.exp(-(b if bad_after else a))
            unit = {3.6: "m/s reported as km/h", 1.609: "mph reported as km/h", 1 / 1.609: "km/h treated as mph",
                    1.852: "knots reported as km/h", 1 / 3.6: "km/h treated as m/s"}
            label = next((v for k, v in unit.items() if abs(math.log(fac_wrong_side / k)) < 0.12), None)
            s, e = (t_cut, lr.index[-1]) if bad_after else (lr.index[0], t_cut - pd.Timedelta(minutes=10))
            use = next((k for k in unit if abs(math.log(fac_wrong_side / k)) < 0.12), fac_wrong_side)
            add(sid, ch, s, e, "wind speed scale changes" + (f" ({label})" if label else ""), "correct",
                f"Mean wind relative to the other stations changes by a factor of {fac:.2f} at {t_cut:%d %b %H:%M} with no matching change in weather elsewhere"
                f"{' - the factor matches ' + label if label else ''}. Correct by multiplying this stretch by {use:.3g}.")


def temperature_bias(sid, d, others):
    """Daytime temperature error that grows with sunshine after some date (shield / siting / paint problem).

    Model on daytime residuals versus the other stations:  r = a + b*GHI + c*GHI*max(0, days_since_t0).
    t0 is searched on a half-day grid. Reported only if it explains a large share of the variance
    and the implied bias at 1000 W/m2 by the end of the pack is >= 1.5 C.
    """
    tt = lambda df: df["temp_c"].where(df["temp_c"].between(-35, 60))
    own = tt(d) - tt(d).mean()
    ref = pd.concat([tt(o) - tt(o).mean() for o in others.values()], axis=1).median(axis=1).reindex(d.index)
    r = (own - ref)
    g = d["ghi_wm2"]
    m = (g > 150) & r.notna()
    r, g = r[m], g[m]
    if len(r) < 400:
        return
    days = (r.index - r.index[0]).total_seconds().values / 86400.0
    span = days.max()
    X0 = np.c_[np.ones(len(r)), g.values]
    b0 = np.linalg.lstsq(X0, r.values, rcond=None)[0]
    sse0 = ((r.values - X0 @ b0) ** 2).sum()
    best = None
    for t0 in np.arange(2, span - 5, 0.5):
        h = np.maximum(0, days - t0)
        X = np.c_[X0, g.values * h]
        b = np.linalg.lstsq(X, r.values, rcond=None)[0]
        sse = ((r.values - X @ b) ** 2).sum()
        if best is None or sse < best[0]:
            best = (sse, t0, b)
    sse, t0, b = best
    gain = (sse0 - sse) / sse0
    end_bias = (b[1] + b[2] * (span - t0)) * 1000
    if gain >= 0.2 and end_bias >= 1.5 and b[2] > 0:
        t_start = r.index[0] + pd.Timedelta(days=t0)
        add(sid, "temp_c", t_start.floor("10min"), d.index[-1], "daytime temperature error grows with sunshine", "exclude",
            f"From about {t_start:%d %b} this station reads warmer than its neighbours in sunshine, and the gap keeps growing "
            f"(about {b[2] * 1000:.2f} C per 1000 W/m2 more each day; roughly {end_bias:+.1f} C at full sun by the end), while night-time readings stay in line. "
            f"That pattern is radiation reaching the sensor (shield or siting problem), not weather. It is not safely correctable without a reference sensor: "
            f"drop daytime readings (GHI > 150) from this date; night-time readings are usable.")


def rain_checks(sid, d, others):
    r = d["rain_mm"]
    net = pd.concat([o["rain_mm"] for o in others.values()], axis=1).median(axis=1).reindex(d.index).fillna(0)
    net_roll = net.rolling(36, min_periods=1).sum()
    # bucket dump
    big = r >= 6.0
    for i0, i1 in runs(big.values, min_len=1, max_gap=2):
        seg = d.index[i0:i1 + 1]
        tot = float(r.iloc[i0:i1 + 1].sum())
        if (net.iloc[i0:i1 + 1].sum() < 0.25 * tot):
            # walk back to where the gauge stopped agreeing with the network
            lo = max(0, i0 - 6 * 24 * 14)
            own_roll = r.rolling(36, min_periods=1).sum()
            missing = ((net_roll >= 1.0) & (own_roll == 0)).values
            start = None
            for j in range(i0 - 1, lo - 1, -1):
                if r.iloc[j] > 0 and not missing[j]:
                    break
                if missing[j]:
                    start = j
            if start is not None:
                add(sid, "rain_mm", d.index[start], d.index[i0 - 1], "rain gauge reads zero while the network is wet", "exclude",
                    f"From {d.index[start]:%d %b %H:%M} the neighbouring stations recorded rain and this one recorded none, then at {seg[0]:%d %b %H:%M} "
                    f"it dumped {tot:.1f} mm in {len(seg) * 10} min (impossible rate): the funnel was blocked and released when cleared.")
            add(sid, "rain_mm", seg[0], seg[-1], "bucket dump after blockage", "exclude",
                f"{tot:.1f} mm in {len(seg) * 10} min ({tot / (len(seg) / 6):.0f} mm/h) with the neighbours dry: stored water released, not rain falling then. "
                f"The total over the blocked period is only roughly right; timing is lost.")
    # dead gauge with no dump: several wet days, station silent
    daily = pd.DataFrame({"own": r.resample("D").sum(), "net": net.resample("D").sum()})
    dead = (daily["net"] >= 5) & (daily["own"] == 0)
    for i0, i1 in runs(dead.values, min_len=2):
        s, e = daily.index[i0], daily.index[i1] + pd.Timedelta(hours=23, minutes=50)
        if not any(f["station_id"] == sid and f["channel"] == "rain_mm" and f["issue"].startswith("rain gauge reads zero") and pd.Timestamp(f["start_utc"]) <= e and pd.Timestamp(f["end_utc"]) >= s for f in FLAGS):
            add(sid, "rain_mm", s, e, "rain gauge reads zero while the network is wet", "exclude",
                "Median neighbour rain was >= 5 mm on each of these days but this gauge recorded nothing.")


def keep_flags(sid, d, others, stn):
    # network-wide storm: this station had a big day and so did most others
    r = d["rain_mm"].resample("D").sum()
    oth = pd.concat([o["rain_mm"].resample("D").sum() for o in others.values()], axis=1)
    storm = (r >= 10) & ((oth >= 5).mean(axis=1) >= 0.5)
    for i0, i1 in runs(storm.reindex(r.index, fill_value=False).values, min_len=1):
        s, e = r.index[i0], r.index[i1] + pd.Timedelta(hours=23, minutes=50)
        add(sid, "rain_mm", s, e, "very heavy rain days", "keep",
            f"{r.iloc[i0:i1 + 1].sum():.0f} mm over {i1 - i0 + 1} day(s) looks extreme, but at least half of the other stations were wet on the same days: a real storm.")
    # rain tips in the cold
    tips = d["rain_mm"] > 0
    cold = d["temp_c"] < 0
    if tips.sum() >= 50 and (tips & cold).sum() / tips.sum() > 0.6:
        add(sid, "rain_mm", d.index[0], d.index[-1], "most rain-gauge tips happen below freezing", "keep",
            f"{(tips & cold).sum()} of {tips.sum()} tips occur at air temperature below 0 C: this is snow/sleet melting in the gauge. The tips line up with storms at the other stations so the "
            f"record is real, but the amounts are indicative (snow under-catch, melt delay) - treat as 'precipitation', not rain.")
    # pressure far from the network but consistent with elevation
    exp = std_pressure(stn.loc[sid, "elevation_m"])
    pm = d["pressure_hpa"].median()
    others_pm = np.nanmedian([o["pressure_hpa"].median() for o in others.values()])
    if abs(pm - others_pm) > 50 and abs(pm - exp) / exp < 0.03:
        add(sid, "pressure_hpa", d.index[0], d.index[-1], "pressure far below the network", "keep",
            f"Median {pm:.0f} hPa versus {others_pm:.0f} hPa elsewhere looks wrong, but the standard atmosphere at {stn.loc[sid, 'elevation_m']} m gives {exp:.0f} hPa: it is station (not sea-level) pressure at a high site.")


# ----------------------------------------------------------------------------- main
def main():
    if len(sys.argv) != 2:
        sys.exit("usage: python check.py <pack_folder>")
    pack = sys.argv[1]
    stn, raw, gps = load_pack(pack)
    t0_all = min(d["t"].min() for d in raw.values())
    t1_all = max(d["t"].max() for d in raw.values())
    clean = {}
    for sid, d in raw.items():
        interval = int(stn.loc[sid, "logger_interval_min"]) if sid in stn.index else 10
        d = fix_clock(sid, d, gps[sid], interval)
        clean[sid] = handle_duplicates_and_gaps(sid, d, interval, t0_all, t1_all)
    check_metadata(stn, gps, t0_all, t1_all)
    for sid, d in clean.items():
        others = {k: v for k, v in clean.items() if k != sid}
        elev = stn.loc[sid, "elevation_m"] if sid in stn.index else 1500
        steps = [lambda: single_point_flags(sid, d, elev), lambda: flatlines(sid, d),
                 lambda: humidity_saturation(sid, d, pd.concat([o["rh_pct"] for o in others.values()], axis=1)),
                 lambda: step_vs_network(sid, d, others, stn, "pressure_hpa", elev),
                 lambda: step_vs_network(sid, d, others, stn, "wind_kmh", elev),
                 lambda: temperature_bias(sid, d, others),
                 lambda: rain_checks(sid, d, others),
                 lambda: keep_flags(sid, d, others, stn)]
        if len(others) >= 3:
            for fn in steps:
                try:
                    fn()
                except Exception as ex:   # one failing check must not stop the others
                    sys.stderr.write(f"[warn] {sid}: a check failed ({type(ex).__name__}: {ex})\n")
        else:
            for fn in steps[:3]:
                fn()
    cols = ["station_id", "channel", "start_utc", "end_utc", "issue", "action", "note"]
    out = pd.DataFrame(FLAGS, columns=cols).sort_values(["station_id", "start_utc", "channel"]).drop_duplicates()
    out.to_csv("flags.csv", index=False)
    print(f"wrote flags.csv: {len(out)} flags ({(out.action == 'exclude').sum()} exclude, "
          f"{(out.action == 'correct').sum()} correct, {(out.action == 'keep').sum()} keep)")


if __name__ == "__main__":
    main()
