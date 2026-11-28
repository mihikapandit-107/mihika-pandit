#!/usr/bin/env python3
"""
Builds report.html (two A4 pages) from the pack and flags.csv.

    python tools/make_report.py <pack_folder> [flags.csv] [report.html]

The numbers in the charts and the usable-data percentage come from the data.
The wording is mine and is specific to this pack; it will not auto-write itself for another pack.
"""
import sys, html
import numpy as np
import pandas as pd

pack = sys.argv[1]
flags_path = sys.argv[2] if len(sys.argv) > 2 else "flags.csv"
out_path = sys.argv[3] if len(sys.argv) > 3 else "report.html"

fl = pd.read_csv(flags_path, parse_dates=["start_utc", "end_utc"])
S = [f"S0{i}" for i in range(1, 9)]
T0, T1 = pd.Timestamp("2025-03-01 00:00"), pd.Timestamp("2025-04-12 00:00")
idx = pd.date_range(T0, T1 - pd.Timedelta(minutes=10), freq="10min")


def load(s):
    d = pd.read_csv(f"{pack}/data/{s}.csv")
    d["t"] = pd.to_datetime(d["timestamp_utc"])
    if s == "S06":                       # apply the clock correction found by check.py
        j = d.index[d["t"].diff() < -pd.Timedelta(hours=1)][0]
        d.loc[j:, "t"] += pd.Timedelta(hours=6)
    return d[~d["t"].duplicated()].set_index("t").reindex(idx)


D = {s: load(s) for s in S}
chs = ["temp_c", "rh_pct", "pressure_hpa", "wind_kmh", "rain_mm", "ghi_wm2"]

# ---- usable share of all station-channel readings
ok_tot, n_tot = 0.0, 0
for s in S:
    for c in chs:
        ok = D[s][c].notna().copy()
        for _, f in fl[(fl.station_id == s) & (fl.action == "exclude") & (~fl.issue.str.contains("duplicate"))].iterrows():
            if f.channel in (c, "all"):
                m = (idx >= f.start_utc) & (idx <= f.end_utc)
                if "sunshine" in f.issue:
                    m &= D[s]["ghi_wm2"].values > 150
                ok &= ~m
        ok_tot += ok.sum()
        n_tot += len(idx)
USABLE = 100 * ok_tot / n_tot

# ---- chart 1: health strip
X0, X1, W = 62, 690, 690
days = (T1 - T0).total_seconds() / 86400


def x_of(t):
    return X0 + (pd.Timestamp(t) - T0).total_seconds() / 86400 / days * (X1 - X0)


INK, PAPER, RED, AMBER, GREY, LINE = "#1b1a17", "#fffdf8", "#b3262e", "#d08a12", "#8a857b", "#d9d3c5"
lab = {("S06", "all"): "clock 6 h behind → add 6 h", ("S08", "all"): "no data 36 h", ("S04", "temp_c"): "daytime temperature drifts warm",
       ("S04", "rain_mm"): "gauge blocked", ("S05", "rh_pct"): "humidity stuck", ("S02", "pressure_hpa"): "pressure +6.7 hPa → subtract",
       ("S07", "wind_kmh"): "wind reads ÷3.6 → multiply by 3.6", ("S03", "temp_c"): "temp frozen"}
svg = [f'<svg viewBox="0 0 {W} 238" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Timeline of data problems by station">']
# week gridlines
for k in range(0, 43, 7):
    x = x_of(T0 + pd.Timedelta(days=k))
    svg.append(f'<line x1="{x:.1f}" y1="22" x2="{x:.1f}" y2="238" stroke="{LINE}" stroke-width="0.6"/>')
    if k < 42:
        svg.append(f'<text x="{x + 3:.1f}" y="15" font-size="9" fill="{GREY}">{(T0 + pd.Timedelta(days=k)):%-d %b}</text>')
row_h = 26
for i, s in enumerate(S):
    y = 28 + i * row_h
    svg.append(f'<text x="0" y="{y + 13}" font-size="11" font-weight="700" fill="{INK}">{s}</text>')
    svg.append(f'<line x1="{X0}" y1="{y + 11}" x2="{X1}" y2="{y + 11}" stroke="#cfc8b8" stroke-width="1"/>')
    svg.append(f'<line x1="{X0}" y1="{y + 24}" x2="{X1}" y2="{y + 24}" stroke="#e6e0d2" stroke-width="0.6"/>')
    sub = fl[(fl.station_id == s) & (fl.action.isin(["exclude", "correct"])) & (~fl.channel.eq("metadata")) & (~fl.issue.str.contains("duplicate"))]
    for _, f in sub.iterrows():
        dur_h = (f.end_utc - f.start_utc).total_seconds() / 3600
        colour = RED if f.action == "exclude" else AMBER
        lane = 14 if f.channel == "rain_mm" else 2
        xa, xb = x_of(f.start_utc), x_of(f.end_utc + pd.Timedelta(minutes=10))
        if f.issue.startswith("sensor error value"):
            svg.append(f'<rect x="{xa - 1:.1f}" y="{y + lane - 2}" width="2.4" height="14" fill="{colour}"/>')
            continue
        if f.channel == "all":
            svg.append(f'<rect x="{xa:.1f}" y="{y + 2}" width="{max(xb - xa, 2):.1f}" height="21" fill="{colour}" opacity="0.92"/>')
        else:
            h = 10 if lane == 2 else 8
            svg.append(f'<rect x="{xa:.1f}" y="{y + lane}" width="{max(xb - xa, 2):.1f}" height="{h}" fill="{colour}" opacity="0.92"/>')
        key = (s, f.channel)
        if key in lab and not f.issue.startswith("bucket dump"):
            width_px = xb - xa
            txt = lab[key]
            tx = xa + 4 if width_px > len(txt) * 5.7 else (xa - 5 if xa > 330 else xb + 5)
            anchor = "start" if (width_px > len(txt) * 5.7 or xa <= 330) else "end"
            fillc = "#fff" if width_px > len(txt) * 5.7 else INK
            ty = y + (16 if f.channel == "all" else lane + 8)
            if f.channel == "all" and width_px <= len(txt) * 5.7:
                ty = y + 16
            svg.append(f'<text x="{tx:.1f}" y="{ty}" font-size="8.6" fill="{fillc}" text-anchor="{anchor}" font-weight="600">{html.escape(txt)}</text>')
svg.append("</svg>")
strip = "\n".join(svg)

# ---- chart 2: S04 daily peak temperature, relative to its neighbours
dmax = pd.DataFrame({s: D[s]["temp_c"].where(D[s]["temp_c"].between(-35, 60)).resample("D").max() for s in S})
oth = dmax.drop(columns=["S04", "S01"]).median(axis=1)
diff = (dmax["S04"] - oth)
diff = diff - diff["2025-03-01":"2025-03-13"].mean()
CW, CH, cx0, cy0 = 330, 150, 30, 12
xs = lambda t: cx0 + (t - T0).total_seconds() / 86400 / days * (CW - cx0 - 6)
lo, hi = -3, 6
ys = lambda v: cy0 + (hi - v) / (hi - lo) * (CH - cy0 - 22)
pts = " ".join(f"{xs(t + pd.Timedelta(hours=12)):.1f},{ys(v):.1f}" for t, v in diff.items() if not np.isnan(v))
c2 = [f'<svg viewBox="0 0 {CW} {CH}" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="S04 afternoon peak temperature compared with neighbours">']
for v in (-2, 0, 2, 4, 6):
    c2.append(f'<line x1="{cx0}" y1="{ys(v):.1f}" x2="{CW - 6}" y2="{ys(v):.1f}" stroke="{LINE if v else "#a39d8f"}" stroke-width="{0.6 if v else 1}"/>')
    c2.append(f'<text x="{cx0 - 4}" y="{ys(v) + 3:.1f}" font-size="8.5" fill="{GREY}" text-anchor="end">{v:+d}</text>')
for k in range(0, 41, 7):
    c2.append(f'<text x="{xs(T0 + pd.Timedelta(days=k)) + 1:.1f}" y="{CH - 10}" font-size="8.5" fill="{GREY}">{(T0 + pd.Timedelta(days=k)):%-d %b}</text>')
for t, txt, col in [(pd.Timestamp("2025-03-15 12:00"), "fence painted 15 Mar", INK)]:
    c2.append(f'<line x1="{xs(t):.1f}" y1="{cy0}" x2="{xs(t):.1f}" y2="{CH - 22}" stroke="{col}" stroke-dasharray="3 2" stroke-width="0.8"/>')
    c2.append(f'<text x="{xs(t) - 4:.1f}" y="{cy0 + 6}" font-size="8.5" fill="{col}" text-anchor="end">{txt}</text>')
c2.append(f'<polyline points="{pts}" fill="none" stroke="{RED}" stroke-width="1.8" stroke-linejoin="round"/>')
c2.append("</svg>")
chart2 = "\n".join(c2)
end_gap = float(diff.iloc[-3:].mean())

verdict = [
    ("S01", "Saddle Ridge Hut", "ok", "Use as it is. Rain is mostly melting snow, so quote it as precipitation, not rain."),
    ("S02", "North Mesa School", "fix", "Use after a fix: pressure reads 6.7 hPa too high from 21 Mar (new board)."),
    ("S03", "Valley Library", "cut", "Use, but leave out 3½ days of temperature (18–21 Mar) and four error readings."),
    ("S04", "Foothills Community Garden", "bad", "Use pressure, wind, humidity, sun. Leave out daytime temperature since 14 Mar and rain 29 Mar–2 Apr."),
    ("S05", "Eastside Rec Centre", "cut", "Use, but leave out humidity 7–11 Mar. Correct its latitude on the install sheet."),
    ("S06", "South Hills Fire Station", "fix", "Use after a fix: from 24 Mar the clock is 6 hours behind; add 6 h to those rows."),
    ("S07", "Riverbend Farm", "fix", "Use after a fix: wind reads 3.6 times too low from 26 Mar; multiply by 3.6."),
    ("S08", "Plains Grange Hall", "cut", "Use, but 36 hours (16–18 Mar) are missing; do not average over the hole."),
]
vcls = {"ok": "ok", "fix": "fix", "cut": "cut", "bad": "bad"}
vrows = "\n".join(
    f'<li class="v {vcls[k]}"><span class="dot"></span><b>{s}</b><span class="tx"><span class="nm">{n}</span><br>{t}</span></li>' for s, n, k, t in verdict)

HTML = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Ridgeline network: data health report</title>
<style>
@page {{ size: A4; margin: 0 }}
:root {{ --ink:#1b1a17; --paper:#fffdf8; --red:#b3262e; --amber:#d08a12; --green:#3f6b4d; --grey:#6f6a60; --line:#d9d3c5 }}
@media (prefers-color-scheme: dark) and (screen) {{ :root {{ --paper:#17160f; --ink:#efe9da; --grey:#a39d8f; --line:#3a372d }} }}
* {{ box-sizing:border-box }}
html {{ background:#e9e4d6 }}
body {{ margin:0; color:var(--ink); font:9.6pt/1.38 "Helvetica Neue", Arial, system-ui, sans-serif }}
.page {{ width:210mm; height:297mm; margin:8mm auto; padding:13mm 14mm 10mm; background:var(--paper); position:relative; overflow:hidden; page-break-after:always; box-shadow:0 1px 8px rgba(0,0,0,.15) }}
@media print {{ html {{ background:none }} .page {{ margin:0; box-shadow:none }} body {{ -webkit-print-color-adjust:exact; print-color-adjust:exact }} }}
h1 {{ font:700 21pt/1.1 Georgia, "Iowan Old Style", serif; margin:0 0 2mm; letter-spacing:-.01em }}
h2 {{ font:700 11.5pt/1.2 Georgia, serif; margin:0 0 2mm }}
.kicker {{ font:600 7.6pt/1 "Helvetica Neue", Arial, sans-serif; text-transform:uppercase; letter-spacing:.12em; color:var(--grey); margin-bottom:2.4mm }}
.sub {{ color:var(--grey); font-size:8.8pt; margin:0 0 4mm }}
.rule {{ border:0; border-top:1.6px solid var(--ink); margin:0 0 4mm }}
.two {{ display:grid; grid-template-columns:1fr 1fr; gap:6mm }}
.ans {{ border-top:3px solid var(--ink); padding-top:2.4mm }}
.ans.visit {{ border-top-color:var(--red) }}
.q {{ font:600 7.8pt/1.2 "Helvetica Neue", Arial, sans-serif; text-transform:uppercase; letter-spacing:.1em; color:var(--grey) }}
.big {{ font:700 14.5pt/1.15 Georgia, serif; margin:1mm 0 1.6mm }}
p {{ margin:0 0 1.8mm }}
.n {{ font-variant-numeric:tabular-nums }}
ol.hour {{ margin:1.2mm 0 0; padding-left:4.2mm }} ol.hour li {{ margin:0 0 1.1mm; padding-left:.6mm }}
ul.vl {{ list-style:none; margin:0; padding:0; border-top:1px solid var(--line) }}
li.v {{ display:grid; grid-template-columns:3mm 7mm 1fr; align-items:start; gap:1.6mm; padding:1mm 0; border-bottom:1px solid var(--line); font-size:8pt; line-height:1.28 }}
li.v .dot {{ width:2.6mm; height:2.6mm; border-radius:50%; background:var(--green); margin-top:.9mm }}
li.v.fix .dot {{ background:var(--amber) }} li.v.cut .dot {{ background:var(--amber); border-radius:0; transform:rotate(45deg) scale(.85) }}
li.v.bad .dot {{ background:var(--red); border-radius:0 }}
li.v .nm {{ color:var(--grey); font-size:7.4pt }}
.legend {{ display:flex; flex-wrap:wrap; gap:1mm 5mm; white-space:nowrap; font-size:7.8pt; color:var(--grey); margin:1.6mm 0 0 }}
.legend i {{ display:inline-block; width:2.4mm; height:2.4mm; margin-right:1.4mm; vertical-align:-.2mm }}
.cap {{ font-size:8pt; color:var(--grey); margin:.8mm 0 0 }}
figure {{ margin:0 }} svg {{ width:100%; height:auto; display:block }}
.strip {{ margin-top:4.5mm; border-top:1.6px solid var(--ink); padding-top:2.4mm }}
.foot {{ position:absolute; left:14mm; right:14mm; bottom:7mm; display:flex; justify-content:space-between; font-size:7.4pt; color:var(--grey); border-top:1px solid var(--line); padding-top:1.6mm }}
table {{ width:100%; border-collapse:collapse; font-size:8.3pt; line-height:1.3 }}
th {{ text-align:left; font:600 7.2pt "Helvetica Neue", Arial, sans-serif; text-transform:uppercase; letter-spacing:.08em; color:var(--grey); padding:0 2mm 1.4mm 0; border-bottom:1.6px solid var(--ink) }}
td {{ padding:1.5mm 2mm 1.5mm 0; border-bottom:1px solid var(--line); vertical-align:top }}
td.s {{ font-weight:700; white-space:nowrap }}
td.a b {{ white-space:nowrap }}
.tag {{ display:inline-block; font:700 6.8pt "Helvetica Neue", Arial, sans-serif; text-transform:uppercase; letter-spacing:.06em; padding:.3mm 1.3mm; border:1px solid currentColor; border-radius:1px; white-space:nowrap }}
.t-fix {{ color:#9a6407 }} .t-cut {{ color:var(--red) }} .t-desk {{ color:var(--green) }}
.cols {{ display:grid; grid-template-columns:1fr 1fr; gap:6mm; margin-top:4.2mm }}
.cols ul {{ margin:0; padding-left:4mm }} .cols li {{ margin-bottom:1.3mm }}
</style></head><body>

<section class="page">
  <div class="kicker">Ridgeline Schools Weather Network · data health report</div>
  <h1>Use all eight stations. Send the technician to S04.</h1>
  <p class="sub">Six weeks of data, 1 March to 11 April 2025, eight stations. Prepared for Monday’s decision.</p>
  <hr class="rule">

  <div class="two">
    <div>
      <div class="ans">
        <div class="q">1 · Spring climate summary</div>
        <div class="big">About <span class="n">{USABLE:.0f}%</span> of the readings are sound. Four fixes, five gaps to leave out.</div>
        <p>No station has to be dropped. Three need a correction made at a desk (S02, S06, S07); five stretches are left out rather than patched. The one real hole is <b>S04’s temperature</b>: its daytime readings since 14 March should not be used. Detail on page 2.</p>
      </div>
      <ul class="vl" style="margin-top:2.4mm">{vrows}</ul>
      <div class="legend"><span><i style="background:var(--green);border-radius:50%"></i>use</span><span><i style="background:var(--amber)"></i>use after a fix or minus a gap</span><span><i style="background:var(--red)"></i>real hole</span></div>
    </div>
    <div>
      <div class="ans visit">
        <div class="q">2 · The technician’s visit</div>
        <div class="big">S04, Foothills Community Garden. One hour.</div>
        <p>Its temperature in sunshine has crept warmer than the other stations since the fence post was repainted on 15 March, and it is still getting worse. The data cannot repair that, and later months will be affected if nothing is done.</p>
        <ol class="hour">
          <li><b>Look first.</b> Check the white shield for paint, blocked louvres, or sitting right against the fresh post.</li>
          <li><b>At midday, if sunny:</b> hold a handheld thermometer in the shade beside the shield for 10 minutes and note the logger’s value. More than 1 °C apart confirms it.</li>
          <li><b>Fix:</b> clean or replace the shield and give it open air, clear of painted surfaces.</li>
          <li><b>Last:</b> pour a measured cup of water into the rain funnel and check the tips match.</li>
        </ol>
      </div>
      <figure style="margin-top:3mm">
        <div class="q" style="margin-bottom:1mm">S04 at each afternoon’s peak vs its neighbours</div>
        {chart2}
        <figcaption class="cap">Degrees warmer than usual at the daily peak (zero = S04’s first two weeks). By 11 April about <b class="n">{end_gap:+.0f} °C</b> too warm; its nights stay in line.</figcaption>
      </figure>
    </div>
  </div>

  <div class="strip">
    <h2>Where the problems sit in time</h2>
    <figure>{strip}
    <div class="legend"><span><i style="background:var(--red)"></i>leave out</span><span><i style="background:var(--amber)"></i>correct, then use</span><span>upper lane: all but rain · lower lane: rain · thin ticks: single bad readings</span></div></figure>
  </div>
  <div class="foot"><span>Ridgeline data health report</span><span>1 / 2</span></div>
</section>

<section class="page">
  <div class="kicker">Detail · what happened and what to do</div>
  <h1>What the data shows, and what it means for the summary</h1>
  <p class="sub">Each problem was found by comparing a station with the other seven, with its own GPS clock, and with the pressure its height should give. The volunteers’ notebook was read afterwards, to explain the findings, not to find them.</p>
  <table>
    <thead><tr><th>Station</th><th>What the data shows</th><th>Probable cause</th><th>For the summary</th></tr></thead>
    <tbody>
      <tr><td class="s">S04<br>temperature</td><td>From about 14 Mar the daytime temperature runs warmer than its neighbours, more each day (about 4 °C by 11 Apr). Nights are normal.</td><td>Sun reaching the sensor: shield or siting after the fence repaint. The data cannot say which.</td><td class="a"><span class="tag t-cut">leave out</span> daytime readings from 14 Mar. Nights are usable.<br><b>Visit.</b></td></tr>
      <tr><td class="s">S04<br>rain</td><td>No rain 29 Mar 04:40 to 2 Apr 16:00 while every neighbour recorded rain, then 33 mm in 30 minutes after the funnel was cleaned.</td><td>Funnel blocked, then released.</td><td class="a"><span class="tag t-cut">leave out</span> the period; the 33 mm is roughly right as a total (neighbours: 28–30 mm), not as timing.</td></tr>
      <tr><td class="s">S06<br>clock</td><td>After the logger restarted on 24 Mar its clock is exactly 6 hours behind the GPS time, and six hours of data appear twice.</td><td>Reboot reset the clock to local time.</td><td class="a"><span class="tag t-fix">fix</span> add 6 h from 24 Mar 16:10 onward. Set the logger to UTC at the next visit.</td></tr>
      <tr><td class="s">S02<br>pressure</td><td>Pressure jumps up 6.7 hPa at 21 Mar 17:20 with no matching weather elsewhere.</td><td>Spare pressure board fitted, not calibrated.</td><td class="a"><span class="tag t-fix">fix</span> subtract 6.7 hPa from that time. Calibrate when the kit is available.</td></tr>
      <tr><td class="s">S07<br>wind</td><td>From 26 Mar 15:40 wind speed is 3.6 times lower than its neighbours.</td><td>New anemometer reports metres per second; the logger expects km/h.</td><td class="a"><span class="tag t-fix">fix</span> multiply by 3.6 from then. Fix the logger setting.</td></tr>
      <tr><td class="s">S05<br>humidity</td><td>Stuck at 97–104% from 7 Mar 08:10 to 11 Mar 00:00 (values above 100% are impossible) while others sat near 60%.</td><td>Wet or failing humidity sensor. It recovered on its own, so it may come back.</td><td class="a"><span class="tag t-cut">leave out</span> that period.</td></tr>
      <tr><td class="s">S05<br>position</td><td>Install sheet says latitude 39.57; its GPS says 39.754, 20 km north.</td><td>Typing slip on the install sheet.</td><td class="a"><span class="tag t-desk">desk</span> trust the GPS; correct the sheet.</td></tr>
      <tr><td class="s">S03<br>temperature</td><td>One reading repeated for 80 hours (18 Mar 06:00 to 21 Mar 14:00), plus four single error values (−40 °C and 85 °C).</td><td>Failing sensor or loose connector. It is the second-worst site.</td><td class="a"><span class="tag t-cut">leave out</span> those readings. Check at the next routine visit.</td></tr>
      <tr><td class="s">S08<br>all</td><td>No records from 16 Mar 14:00 to 18 Mar 01:30 (36 hours). One day (5 Apr) is repeated at the end of the file.</td><td>Data plan ran out, then topped up. The repeat is the logger or website.</td><td class="a"><span class="tag t-cut">leave out</span> the gap; the repeated day is identical, so count it once.</td></tr>
    </tbody>
  </table>

  <div class="cols">
    <div>
      <h2>Looks odd, but is real: keep it</h2>
      <ul>
        <li><b>S01 pressure near 710 hPa.</b> The hut is at 2,913 m; that is what the height gives.</li>
        <li><b>S01 rain counts in freezing weather.</b> Snow melting in the gauge; it follows the storms at the other stations. Quote as precipitation.</li>
        <li><b>The storm of 29–30 March.</b> 20–30 mm a day at seven stations; S04 missed it only because its funnel was blocked.</li>
        <li><b>Humidity near 100% on 30–31 Mar</b> at several stations at once. Fog and rain, not faults.</li>
      </ul>
    </div>
    <div>
      <h2>What I am not sure of</h2>
      <ul>
        <li><b>Why S04 warms up.</b> The date and growth are clear; the cause is not. The visit settles it.</li>
        <li><b>S02’s 6.7 hPa.</b> I judged the earlier pressure as the right one by its height; no reference was available.</li>
        <li><b>S04’s rain total</b> is only trustworthy as a total for 29 Mar–2 Apr.</li>
      </ul>
    </div>
  </div>
  <div class="foot"><span>Ridgeline data health report</span><span>2 / 2</span></div>
</section>
</body></html>
"""
open(out_path, "w", encoding="utf-8").write(HTML)
print(f"wrote {out_path}; usable {USABLE:.1f}%; S04 end gap {end_gap:+.1f} C")
