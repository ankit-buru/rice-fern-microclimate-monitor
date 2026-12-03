"""Plot one battery run of a logger board: cell voltage, charge estimate, temperature, humidity, UV.

  curl -s -o samples.csv http://<server>:7070/device/<id>/samples.csv
  curl -s -o uploads.csv http://<server>:7070/device/<id>.csv
  python3 plot_run.py samples.csv uploads.csv out.png [--git <commit>] [--run <n>] [--title "<text>"]

--git / --run keep only uploads from that firmware build / clock run (and samples from that run); without them
everything in the files is plotted. Uploads made on USB power are always dropped. Needs matplotlib.
"""
import argparse, csv, datetime as dt
import matplotlib; matplotlib.use("Agg")
import matplotlib.pyplot as plt, matplotlib.dates as md
ap = argparse.ArgumentParser()
ap.add_argument("samples"); ap.add_argument("uploads"); ap.add_argument("out")
ap.add_argument("--git"); ap.add_argument("--run"); ap.add_argument("--title", default="")
opt = ap.parse_args()
s = [r for r in csv.DictReader(open(opt.samples)) if r.get("temp_c") and r.get("time")]
s = [r for r in s if r["time"] <= r["rx_time"] and (opt.run is None or r.get("run") == opt.run)]  # drop mis-timed records
u = [r for r in csv.DictReader(open(opt.uploads)) if r["usb"] == "False"
     and (opt.git is None or r.get("git") == opt.git) and (opt.run is None or r.get("run") == opt.run)]
tz = dt.datetime.now().astimezone().tzinfo
tu = [dt.datetime.fromisoformat(r["rx_time"]).astimezone(tz) for r in u]
ts = [dt.datetime.fromisoformat(r["time"]).astimezone(tz) for r in s]
f = lambda rows, k: [float(r[k]) if r.get(k) not in (None, "") else None for r in rows]
c1, c2, c3 = "#2a6fdb", "#d9822b", "#7a7a7a"
fig, ax = plt.subplots(5, 1, figsize=(9, 11), sharex=True, gridspec_kw={"height_ratios": [2.2, 1.4, 1.4, 1.2, 1.4]})
ax[0].plot(tu, f(u, "pre_mv"), "o-", color=c1, ms=3, lw=1.5, label="at rest, before upload (pre_mv)")
ax[0].plot(tu, f(u, "reg_mv"), "s", color=c2, ms=3, label="modem on, just registered (reg_mv)")
ax[0].axhline(3400, color=c3, lw=1, ls=":"); ax[0].axhline(3300, color=c3, lw=1, ls="--")
ax[0].set_ylabel("cell (mV)"); ax[0].legend(loc="lower left", frameon=False, fontsize=9)
lo = min(v for v in f(u, "reg_mv") if v); ax[0].set_ylim(min(lo, 3380) - 20 if lo < 3500 else lo - 20, None)
ax[1].plot(tu, [v / 100 for v in f(u, "soc_pct_x100")], "o-", color=c3, ms=3, lw=1.5)
ax[1].set_ylabel("charge estimate (%)")
ax[2].plot(ts, f(s, "temp_c"), "-", color=c1, lw=1.5, label="AHT20")
ax[2].plot(ts, f(s, "as7331_c"), "-", color=c2, lw=1.5, label="AS7331 chip")
ax[2].plot(ts, f(s, "mcu_c"), "-", color=c3, lw=1, label="MCU")
ax[2].set_ylabel("temperature (°C)"); ax[2].legend(loc="lower left", frameon=False, fontsize=9, ncol=3)
ax[3].plot(ts, f(s, "rh_pct"), "-", color=c1, lw=1.5); ax[3].set_ylabel("humidity (%RH)")
for k, c, lab in (("uva_uw_cm2", c1, "UVA"), ("uvb_uw_cm2", c2, "UVB"), ("uvc_uw_cm2", c3, "UVC")):
    ax[4].plot(ts, f(s, k), "-", color=c, lw=1.5, label=lab)
ax[4].set_yscale("log"); ax[4].set_ylim(0.01, 1000)
ax[4].set_ylabel("UV (µW/cm², log)"); ax[4].legend(loc="upper left", frameon=False, fontsize=9, ncol=3)
for a in ax: a.grid(alpha=.25); a.spines[["top", "right"]].set_visible(False)
ax[4].xaxis.set_major_formatter(md.DateFormatter("%H:%M", tz=tz))
h = (tu[-1] - tu[0]).total_seconds() / 3600
fig.suptitle(f"{opt.title + ': ' if opt.title else ''}{len(u)} uploads, {h:.1f} h"
             "\n(dotted 3.4 V = low flag, dashed 3.3 V = last upload)", fontsize=11)
fig.tight_layout(); fig.savefig(opt.out, dpi=130)
