#!/usr/bin/env python3
"""TreeWeather test server: receives the boards' JSON reports and hands back queued commands.

Python 3.8+ standard library only. Data lives in plain files under --data (default ./data):
  <id>.jsonl          one JSON object per POST (the board's status), as received minus "recs", plus the server's
                      "rx_time", "rx_ip" and "n_recs"
  <id>.samples.jsonl  one JSON object per stored sample (logger firmware), duplicates dropped, with its real time
  <id>.pending.json   commands waiting for the board's next check-in (written by "queue", cleared on delivery)

  python3 test_server.py serve [--port 7070] [--token SECRET] [--data DIR]
  python3 test_server.py queue <board-id> interval_s=600 [key=value ...]
  python3 test_server.py show [<board-id>]
  python3 test_server.py archive <board-id>   move the board's files to data/archive/<id>-<time>/ (the server, even
                      while running, then treats it as a new board; pair with "factory yes" on the board)

HTTP:
  POST /report        board -> server. Header X-Token must match --token if one is set.
                      Body: a status object; logger firmware adds "recs": [[seq, t, mv, mcu_c, s0, s1, s2, flags], ...],
                      "ep" (store epoch), "now" + "now_ms" (the board's clock when it built the POST).
                      Reply: {"ok": true, "server_time": <unix s>, "ack": <last seq saved>, ...queued commands...}
  GET  /              overview page: a card per board (health, latest readings with VPD, 24 h trends)
  GET  /device/<id>   the last 200 reports as a table;  /device/<id>.csv  all of them as CSV
  GET  /device/<id>/samples   the last 200 samples;   /device/<id>/samples.csv  all of them as CSV

Sample times: a board's clock counts seconds from when its cell was connected, never set to real time. The server
converts: real time = receive time - (board clock in the POST - board clock in the sample). The error is the upload
latency (seconds) plus the board's crystal drift (~2 s/day of backlog). A power cut restarts the clock from 0 and
starts a new clock run ("run", firmware rv 3); each record carries the run it was taken in, and is timed with the
offset (receive time - board clock) of the latest upload made in that same (epoch, run), so records left unsent at a
cell swap keep their real times. A record from a run that never got an upload through has no time ("time" empty,
flag "time-unknown"). Records without a run (rv 2) are timed with the current upload, as before.
"""
import argparse
import csv
import html
import io
import json
import math
import os
import re
import sys
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MAX_BODY = 8192
ID_RE = re.compile(r"^[0-9A-Za-z_-]{1,48}$")
# columns shown first on the pages (anything else the board sends follows)
COLUMNS = ["name", "rx_time", "fw", "git", "n_recs", "first", "last", "newest", "acked", "post", "batt", "backoff", "vcell_mv",
           "soc_pct_x100", "csq", "rsrp", "sinr", "band", "plmn", "reg_ms", "sample_s", "batch", "reset", "uptime_s",
           "seq", "interval_s", "rx_ip"]
SAMPLE_COLUMNS = ["seq", "time", "vcell_mv", "mcu_c", "temp_c", "rh_pct", "sht_temp_c", "sht_rh_pct", "vpd_kpa", "lux", "uva_uw_cm2",
                  "uvb_uw_cm2", "uvc_uw_cm2", "flag_names", "sensors", "t_dev", "ep", "run", "unix", "rx_time"]
# Default CSV columns (add ?all=1 to a CSV link for every field): the science for samples, the essentials for uploads.
SAMPLE_CSV = ["time", "temp_c", "rh_pct", "sht_temp_c", "sht_rh_pct", "vpd_kpa", "lux", "uva_uw_cm2", "uvb_uw_cm2", "uvc_uw_cm2",
              "vcell_mv", "flag_names"]
UPLOAD_CSV = ["rx_time", "name", "git", "batt", "vcell_mv", "plmn", "band", "rsrp", "reg_ms", "n_recs", "first", "last",
              "backoff", "sample_s", "batch"]
SAMPLE_FLAGS = {1: "boot", 2: "clock-new", 4: "batt-low", 8: "locked-out", 16: "usb"}
SENSOR_BITS = {1: "aht20", 2: "veml7700", 4: "as7331", 8: "uv-shade-ovf", 16: "uv-sun-ovf", 32: "aht-crc",
               64: "shtc3", 128: "sht-crc"}

# Record layout 2 (fw logger-2, "rv": 2): [seq, t, mv, mcu_c, flags, sensors, aht_t (0.01 C), aht_rh (0.01 %),
#   als_shade, white_shade, als_sun, white_sun, uva_shade, uvb_shade, uvc_shade, uva_sun, uvb_sun, uvc_sun, as_temp]
# Layout 3 ("rv": 3) adds a 20th field: the clock run (low 8 bits of the POST's "run") the sample was taken in.
# Layout 4 ("rv": 4) adds the SHTC3: sht_t (0.01 C) and sht_rh (0.01 %) as fields 21 and 22.
# VEML7700 lux/count = 0.0036 * (800 / IT_ms) * (2 / gain) (Adafruit_VEML7700): shade gain 2, 100 ms; sun 1/8, 25 ms.
# AS7331 uW/cm2 = counts * FSR / (gain * ms * 1024) (SparkFun_AS7331), FSR A/B/C 348160/387072/169984:
#   shade gain 256, 64 ms; sun gain 16, 64 ms. Chip temperature C = raw * 0.05 - 66.9.
VEML_LUX = (0.0036 * 8 * 1, 0.0036 * 32 * 16)
UV_FSR = (348160, 387072, 169984)
UV_SCALE = (1 / (256 * 64 * 1024), 1 / (16 * 64 * 1024))
SAT = 60000                                      # counts: treat as saturated (16-bit full scale 65535)


def names(bits, table):
    return " ".join(n for b, n in table.items() if bits & b)


def decode_record(r):
    """One record array from a board -> a row of real units (raw counts kept too). Layout 1 (logger-1) has 8 fields."""
    row = {"seq": int(r[0]), "vcell_mv": r[2], "mcu_c": r[3]}
    if len(r) == 8:                              # logger-1: [seq, t, mv, mcu_c, s0, s1, s2, flags]
        row.update({"flags": int(r[7]), "flag_names": names(int(r[7]), SAMPLE_FLAGS)})
        return row
    (_, _, _, _, flags, sens, aht_t, aht_rh, als0, wh0, als1, wh1, a0, b0, c0, a1, b1, c1, as_t) = r[:19]
    row.update({"flags": flags, "flag_names": names(flags, SAMPLE_FLAGS), "sensors": names(sens, SENSOR_BITS)})
    if sens & 1:
        row.update({"temp_c": aht_t / 100, "rh_pct": aht_rh / 100})
    if sens & 2:
        shade_ok = als0 < SAT
        row["lux"] = round(als0 * VEML_LUX[0], 3) if shade_ok else round(als1 * VEML_LUX[1], 1)
        row["lux_from"] = "shade" if shade_ok else "sun"
        row.update({"als_shade": als0, "white_shade": wh0, "als_sun": als1, "white_sun": wh1})
    if sens & 4:
        shade = (a0, b0, c0)
        use_shade = not (sens & 8) and max(shade) < SAT
        counts, scale = (shade, UV_SCALE[0]) if use_shade else ((a1, b1, c1), UV_SCALE[1])
        for name, n, fsr in zip(("uva", "uvb", "uvc"), counts, UV_FSR):
            row[f"{name}_uw_cm2"] = round(n * fsr * scale, 4)
        row["uv_from"] = "shade" if use_shade else "sun"
        row.update({"uva_shade": a0, "uvb_shade": b0, "uvc_shade": c0, "uva_sun": a1, "uvb_sun": b1, "uvc_sun": c1,
                    "as7331_c": round(as_t * 0.05 - 66.9, 2)})
    if len(r) >= 22 and sens & 64:
        row.update({"sht_temp_c": r[20] / 100, "sht_rh_pct": r[21] / 100})
    return row


def now_iso():
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


class Store:
    def __init__(self, root):
        self.root = root
        self.lock = threading.Lock()
        self.seen = {}                      # board id -> {(epoch, seq)} already stored
        self.clk = {}                       # board id -> {(epoch, run & 0xFF): real time - board clock}, latest upload
        os.makedirs(root, exist_ok=True)

    def path(self, dev, suffix):
        if not ID_RE.match(dev):
            raise ValueError("bad board id")
        return os.path.join(self.root, dev + suffix)

    def append(self, dev, rec):
        with open(self.path(dev, ".jsonl"), "a") as f:
            f.write(json.dumps(rec, separators=(",", ":")) + "\n")

    def history(self, dev, last=None, suffix=".jsonl"):
        try:
            with open(self.path(dev, suffix)) as f:
                rows = [json.loads(line) for line in f if line.strip()]
        except FileNotFoundError:
            return []
        return rows[-last:] if last else rows

    def clock_offsets(self, dev):
        """(epoch, run & 0xFF) -> offset from the latest upload in that clock run (rebuilt from <id>.jsonl)."""
        clk = self.clk.get(dev)
        if clk is None or not os.path.exists(self.path(dev, ".jsonl")):   # (no file: never seen, or archived)
            clk = {(r.get("ep"), r["run"] & 0xFF): r["clk_off"] for r in self.history(dev)
                   if "clk_off" in r and r.get("run") is not None}
            self.clk[dev] = clk
        return clk

    def note_clock(self, dev, ep, run, offset):
        with self.lock:
            self.clock_offsets(dev)[(ep, run & 0xFF)] = offset

    def add_samples(self, dev, ep, dev_now, rx_unix, rx_iso, recs):
        """Append the new ones (by epoch + seq); returns the highest seq in the batch, or None if it was empty."""
        with self.lock:
            seen = self.seen.get(dev)
            if seen is None or not os.path.exists(self.path(dev, ".samples.jsonl")):   # archived: start afresh
                seen = {(r.get("ep"), r.get("seq")) for r in self.history(dev, suffix=".samples.jsonl")}
                self.seen[dev] = seen
            clk = self.clock_offsets(dev)
            top = None
            with open(self.path(dev, ".samples.jsonl"), "a") as f:
                for r in recs:
                    seq, t = int(r[0]), int(r[1])
                    top = seq if top is None else max(top, seq)
                    if (ep, seq) in seen:
                        continue
                    seen.add((ep, seq))
                    row = decode_record(r)
                    if len(r) >= 20:                     # rv 3: time it from an upload in its own clock run
                        run = int(r[19])
                        off = clk.get((ep, run))
                        unix = None if off is None else off + t
                        row["run"] = run
                    else:
                        unix = rx_unix - (dev_now - t)
                    if unix is None:
                        row["flag_names"] = (row.get("flag_names", "") + " time-unknown").strip()
                    row.update({"time": "" if unix is None else
                                datetime.fromtimestamp(round(unix), timezone.utc).astimezone().isoformat(timespec="seconds"),
                                "t_dev": t, "ep": ep, "unix": None if unix is None else round(unix, 1), "rx_time": rx_iso})
                    f.write(json.dumps(row, separators=(",", ":")) + "\n")
            return top

    def devices(self):
        return sorted(n[:-6] for n in os.listdir(self.root) if n.endswith(".jsonl") and not n.endswith(".samples.jsonl"))

    def archive(self, dev):
        """Move every file of this board into archive/<id>-<local time>/; returns that folder, or None if none."""
        files = [self.path(dev, s) for s in (".jsonl", ".samples.jsonl", ".pending.json")]
        files = [f for f in files if os.path.exists(f)]
        if not files:
            return None
        dest = os.path.join(self.root, "archive", dev + "-" + datetime.now().strftime("%Y%m%d-%H%M%S"))
        os.makedirs(dest)
        for f in files:
            os.rename(f, os.path.join(dest, os.path.basename(f)))
        return dest

    def take_pending(self, dev):
        p = self.path(dev, ".pending.json")
        try:
            with open(p) as f:
                cmds = json.load(f)
        except FileNotFoundError:
            return {}
        os.remove(p)
        return cmds

    def queue(self, dev, cmds):
        p = self.path(dev, ".pending.json")
        cur = {}
        if os.path.exists(p):
            with open(p) as f:
                cur = json.load(f)
        cur.update(cmds)
        with open(p, "w") as f:
            json.dump(cur, f, indent=1)
        return cur


def table(rows, link_ids=False, columns=COLUMNS):
    keys = ["id"] + list(columns) if link_ids else list(columns)
    for r in rows:
        keys += [k for k in r if k not in keys and k != "id"]
    keys = [k for k in keys if any(k in r for r in rows)]
    out = ["<table><tr>" + "".join(f"<th>{html.escape(k)}</th>" for k in keys) + "</tr>"]
    for r in reversed(rows):
        cells = []
        for k in keys:
            v = html.escape(str(r.get(k, "")))
            cells.append(f'<td><a href="/device/{v}">{v}</a></td>' if link_ids and k == "id" else f"<td>{v}</td>")
        out.append("<tr>" + "".join(cells) + "</tr>")
    return "\n".join(out) + "</table>"


def to_csv(rows, first=(), only=None):
    keys = list(only) if only else list(dict.fromkeys(list(first) + [k for r in rows for k in r]))
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=keys, extrasaction="ignore")
    w.writeheader()
    w.writerows(rows)
    return buf.getvalue()


def vpd_kpa(t, rh):
    """Vapour pressure deficit (kPa) from air temperature (C) and relative humidity (%): Tetens equation."""
    return 0.6108 * math.exp(17.27 * t / (t + 237.3)) * (1 - rh / 100)


def th_of(row):
    """The sample's temperature and humidity, preferring the SHTC3 over the AHT20: (t, rh, sensor) or None."""
    for t, rh, name in (("sht_temp_c", "sht_rh_pct", "SHTC3"), ("temp_c", "rh_pct", "AHT20")):
        if isinstance(row.get(t), (int, float)) and isinstance(row.get(rh), (int, float)):
            return row[t], row[rh], name
    return None


def with_vpd(row):
    """A copy of a sample row with vpd_kpa added (from the SHTC3 if it read, else the AHT20)."""
    th = th_of(row)
    return {**row, "vpd_kpa": round(vpd_kpa(th[0], th[1]), 3)} if th else row


def parse_time(s):
    try:
        return datetime.fromisoformat(s).timestamp()
    except (TypeError, ValueError):
        return None


def ago(seconds):
    if seconds is None:
        return "never"
    if seconds < 90:
        return "just now"
    if seconds < 5400:
        return f"{round(seconds / 60)} min ago"
    if seconds < 172800:
        return f"{seconds / 3600:.1f} h ago".replace(".0 h", " h")
    return f"{round(seconds / 86400)} days ago"


SERIES = (("t", "Temperature", "°C", "#e8743b", "{:.1f}"), ("rh", "Humidity", "%RH", "#3b7dd8", "{:.0f}"),
          ("lux", "Light", "lux", "#d4a017", "{:,.0f}"))


def overlay(points, now):
    """One SVG chart of the last 24 h with temperature, humidity and light (log) overlaid, each on its own scale.
    points: [(unix, t, rh, lux)]. The page's script adds the hover readout from data-pts."""
    w, h, pad = 600, 150, 6
    t0 = now - 86400
    x = lambda t: pad + (t - t0) / 86400 * (w - 2 * pad)
    grid = "".join(f'<line x1="{x(t):.1f}" x2="{x(t):.1f}" y1="0" y2="{h}" class="ov-grid"/>'
                   for t in range(int(now) - int(now) % 21600, int(t0), -21600) if t > t0)
    lines, legend = [], []
    for k, (key, label, unit, color, fmt) in enumerate(SERIES):
        vals = [(p[0], p[k + 1]) for p in points]
        vals = [(t, v) for t, v in vals if isinstance(v, (int, float)) and (key != "lux" or v > 0)]
        if len(vals) < 2:
            continue
        f = (lambda v: math.log10(max(v, 0.1))) if key == "lux" else (lambda v: v)
        lo, hi = min(f(v) for _, v in vals), max(f(v) for _, v in vals)
        span = (hi - lo) or 1
        y = lambda v: h - pad - (f(v) - lo) / span * (h - 2 * pad)
        pts = " ".join(f"{x(t):.1f},{y(v):.1f}" for t, v in vals)
        lines.append(f'<polyline points="{pts}" fill="none" stroke="{color}" stroke-width="2" '
                     'vector-effect="non-scaling-stroke" stroke-linejoin="round"/>')
        raw = [v for _, v in vals]
        legend.append(f'<span><i style="background:{color}"></i>{label} '
                      f'<b>{fmt.format(raw[-1])}</b> {unit} <em>({fmt.format(min(raw))}–{fmt.format(max(raw))}'
                      f'{", log scale" if key == "lux" else ""})</em></span>')
    if not lines:
        return '<div class="spark-empty">No samples in the last 24 hours.</div>'
    data = json.dumps([[round(p[0]), *[None if v is None else round(v, 2) for v in p[1:]]] for p in points],
                      separators=(",", ":"))
    return (f'<div class="ov-legend">{"".join(legend)}</div>'
            f'<div class="ov" data-t0="{t0:.0f}" data-pts="{html.escape(data)}">'
            f'<svg viewBox="0 0 {w} {h}" preserveAspectRatio="none" role="img" '
            f'aria-label="Temperature, humidity and light over the last 24 hours">{grid}{"".join(lines)}'
            f'<line class="ov-rule" x1="0" x2="0" y1="0" y2="{h}" style="display:none"/></svg>'
            '<div class="ov-tip" hidden></div></div>'
            '<div class="ov-axis"><span>24 h ago</span><span>12 h ago</span><span>now</span></div>')


OPERATORS = {"310-410": "AT&T", "310-260": "T-Mobile", "311-480": "Verizon"}


def board_card(dev, st, samples, now):
    """One board's card on the overview page: health, latest readings and 24-hour trends."""
    e = html.escape
    name = st.get("name") or dev[-8:]
    rx = parse_time(st.get("rx_time"))
    age = None if rx is None else now - rx
    period = (st.get("sample_s") or 300) * (st.get("batch") or 1)
    if st.get("batt") == "last":
        state, label = "bad", "Parked: battery flat"
    elif age is not None and age < period * 1.5 + 600:
        state, label = "ok", "Online"
    elif age is not None and age < period * 4 + 900:
        state, label = "warn", "Late"
    else:
        state, label = "bad", "Offline"
    timed = [r for r in samples if isinstance(r.get("unix"), (int, float))]
    latest = timed[-1] if timed else None
    tiles = []

    def tile(title, value, unit, sub=""):
        tiles.append(f'<div class="tile"><div class="t-title">{e(title)}</div><div class="t-val">{e(value)}'
                     f'<span class="t-unit">{e(unit)}</span></div><div class="t-sub">{e(sub)}</div></div>')

    th = th_of(latest) if latest else None
    if th:
        tile("Temperature", f"{th[0]:.1f}", "°C", th[2])
        tile("Humidity", f"{th[1]:.0f}", "%RH", th[2])
    if latest and isinstance(latest.get("lux"), (int, float)):
        lux = latest["lux"]
        tile("Light", f"{lux:,.0f}" if lux >= 10 else f"{lux:.1f}", "lux", "VEML7700")
    mv = st.get("vcell_mv")
    if isinstance(mv, (int, float)) and mv > 0:
        pct = max(0, min(100, (mv - 3300) / 9))        # 3.3 V (board parks) .. 4.2 V (full), roughly linear
        tile("Battery", f"{mv / 1000:.2f}", "V", "")
        tiles[-1] = tiles[-1].replace('<div class="t-sub"></div>',
                                      f'<div class="bar"><i style="width:{pct:.0f}%"></i></div>')
    day = [r for r in timed if r["unix"] >= now - 86400]
    trend = [(r["unix"], *((th_of(r) or (None, None))[:2]), r.get("lux")) for r in day]
    sig = st.get("rsrp")
    net = OPERATORS.get(st.get("plmn"), st.get("plmn") or "")
    seen = f'<time datetime="{e(st.get("rx_time", ""))}">{e(ago(age))}</time>'
    sample_ago = ago(now - latest["unix"]) if latest else "none yet"
    return f"""<section class="card">
  <header><div><h2>{e(name)}</h2><div class="id">{e(dev)}</div></div>
  <span class="pill {state}">{label}</span></header>
  <div class="meta">Last upload {seen} · latest sample {e(sample_ago)}{f" · {e(net)} {sig} dBm" if isinstance(sig, (int, float)) else ""}
  · firmware {e(str(st.get("git", "?")))}</div>
  <div class="tiles">{"".join(tiles) or '<div class="t-sub">No samples with a time yet.</div>'}</div>
  <div class="trends"><div class="tr-title">Last 24 hours · each line on its own scale · point at the chart for values</div>
  {overlay(trend, now)}</div>
  <nav><a href="/device/{e(dev)}/samples">Samples</a><a href="/device/{e(dev)}">Uploads</a>
  <a href="/device/{e(dev)}/samples.csv">Samples CSV</a><a href="/device/{e(dev)}.csv">Uploads CSV</a></nav>
</section>"""


STYLE = """
:root{--bg:#f5f6f3;--card:#fff;--fg:#1d2420;--muted:#66706a;--line:#e2e5e0;--ok:#2b8a3e;--warn:#c27c0e;--bad:#c92a2a;
--accent:#2b8a6e}
@media (prefers-color-scheme:dark){:root{--bg:#121513;--card:#1b201d;--fg:#e8ece9;--muted:#9aa59e;--line:#2c332f}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.45 system-ui,-apple-system,"Segoe UI",sans-serif}
.top{background:linear-gradient(135deg,#1f5f4b,#2b8a6e 55%,#6fbf73);color:#fff;padding:22px 20px 26px}
.top h1{margin:0;font-size:24px;font-weight:600;letter-spacing:.2px}.top p{margin:4px 0 0;opacity:.85;font-size:14px}
main{max-width:1100px;margin:-14px auto 40px;padding:0 16px;display:grid;gap:16px}
.card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:18px;box-shadow:0 1px 2px rgba(0,0,0,.05),0 6px 18px rgba(0,0,0,.05)}
.card header{display:flex;justify-content:space-between;align-items:flex-start;gap:12px}
.card h2{margin:0;font-size:20px}.id{color:var(--muted);font:12px ui-monospace,monospace}
.pill{border-radius:999px;padding:3px 10px;font-size:13px;font-weight:600;white-space:nowrap}
.pill.ok{background:color-mix(in srgb,var(--ok) 15%,transparent);color:var(--ok)}
.pill.warn{background:color-mix(in srgb,var(--warn) 18%,transparent);color:var(--warn)}
.pill.bad{background:color-mix(in srgb,var(--bad) 15%,transparent);color:var(--bad)}
.meta{color:var(--muted);font-size:13px;margin:6px 0 14px}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:10px}
.tile{border:1px solid var(--line);border-radius:10px;padding:10px 12px}
.t-title{color:var(--muted);font-size:12px;text-transform:uppercase;letter-spacing:.4px}
.t-val{font-size:28px;font-weight:600;font-variant-numeric:tabular-nums;line-height:1.2}
.t-unit{font-size:14px;font-weight:400;color:var(--muted);margin-left:4px}.t-sub{color:var(--muted);font-size:12px}
.bar{height:6px;border-radius:3px;background:var(--line);margin-top:6px;overflow:hidden}.bar i{display:block;height:100%;background:var(--ok)}
.trends{margin-top:16px}.tr-title{color:var(--muted);font-size:12px;margin-bottom:6px}
.ov-legend{display:flex;flex-wrap:wrap;gap:4px 16px;font-size:13px;margin-bottom:6px}
.ov-legend i{display:inline-block;width:14px;height:3px;border-radius:2px;vertical-align:middle;margin-right:6px}
.ov-legend b{font-variant-numeric:tabular-nums}.ov-legend em{color:var(--muted);font-style:normal;font-size:12px}
.ov{position:relative;border:1px solid var(--line);border-radius:10px;background:color-mix(in srgb,var(--line) 18%,transparent)}
.ov svg{display:block;width:100%;height:150px;cursor:crosshair}.ov-grid{stroke:var(--line);stroke-width:1;vector-effect:non-scaling-stroke}
.ov-rule{stroke:var(--muted);stroke-width:1;vector-effect:non-scaling-stroke}
.ov-tip{position:absolute;top:6px;pointer-events:none;background:var(--card);border:1px solid var(--line);border-radius:8px;
padding:6px 9px;font-size:12px;line-height:1.5;white-space:nowrap;box-shadow:0 4px 14px rgba(0,0,0,.12)}
.ov-tip i{display:inline-block;width:10px;height:3px;border-radius:2px;vertical-align:middle;margin-right:5px}
.ov-axis{display:flex;justify-content:space-between;color:var(--muted);font-size:11px;margin-top:3px}
.spark-empty{color:var(--muted);font-size:12px;padding:12px 0}
nav{display:flex;flex-wrap:wrap;gap:8px;margin-top:14px}nav a{font-size:13px;color:var(--accent);text-decoration:none;
border:1px solid var(--line);border-radius:8px;padding:4px 10px}nav a:hover{border-color:var(--accent)}
details{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:12px 16px}
summary{cursor:pointer;color:var(--muted)}.tablewrap{overflow-x:auto;margin-top:10px}
table{border-collapse:collapse;font-size:13px}td,th{border:1px solid var(--line);padding:3px 7px;text-align:right;white-space:nowrap}
th{background:color-mix(in srgb,var(--line) 50%,transparent)}a{color:var(--accent)}
.plain{max-width:none;margin:0;padding:16px;display:block}
"""

LOCAL_TIMES = """<script>for(const t of document.querySelectorAll('time[datetime]')){const d=new Date(t.dateTime);
if(!isNaN(d))t.title=d.toLocaleString()}
const S=[['Temperature','°C','#e8743b',1],['Humidity','%RH','#3b7dd8',0],['Light','lux','#d4a017',0]];
for(const box of document.querySelectorAll('.ov')){
  const pts=JSON.parse(box.dataset.pts||'[]'),t0=+box.dataset.t0,svg=box.querySelector('svg'),
        rule=box.querySelector('.ov-rule'),tip=box.querySelector('.ov-tip');
  if(!pts.length)continue;
  svg.addEventListener('pointermove',e=>{
    const r=svg.getBoundingClientRect(),f=(e.clientX-r.left)/r.width,t=t0+f*86400;
    let p=pts[0];for(const q of pts)if(Math.abs(q[0]-t)<Math.abs(p[0]-t))p=q;
    const px=6+(p[0]-t0)/86400*588;rule.setAttribute('x1',px);rule.setAttribute('x2',px);rule.style.display='';
    tip.replaceChildren();const head=document.createElement('div');
    head.textContent=new Date(p[0]*1000).toLocaleString([], {weekday:'short',hour:'numeric',minute:'2-digit'});
    head.style.color='var(--muted)';tip.append(head);
    S.forEach(([n,u,c,d],i)=>{const v=p[i+1];if(v==null)return;const row=document.createElement('div'),sw=document.createElement('i');
      sw.style.background=c;row.append(sw,`${n}: ${v.toLocaleString(undefined,{maximumFractionDigits:d})} ${u}`);tip.append(row)});
    tip.hidden=false;const x=px/600*r.width,w=tip.offsetWidth;
    tip.style.left=(x+12+w>r.width?Math.max(0,x-w-12):x+12)+'px'});
  svg.addEventListener('pointerleave',()=>{rule.style.display='none';tip.hidden=true});
}</script>"""

OVERVIEW = """<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="refresh" content="60"><title>TreeWeather boards</title><style>{style}</style>
<div class="top"><h1>TreeWeather boards</h1><p>{summary} · refreshes every minute</p></div>
<main>{cards}</main>"""


PAGE = """<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="refresh" content="60"><title>{title}</title><style>{style}</style>
<div class="top"><h1>{title}</h1></div><main class="plain"><div class="tablewrap">{body}</div></main>"""


def make_handler(store, token):
    class Handler(BaseHTTPRequestHandler):
        server_version = "treeweather-test/1"

        def send(self, code, body, ctype="application/json"):
            data = body.encode() if isinstance(body, str) else body
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(data)

        def do_POST(self):
            if self.path.split("?")[0] != "/report":
                return self.send(404, '{"ok":false,"error":"not found"}')
            if token and self.headers.get("X-Token") != token:
                return self.send(401, '{"ok":false,"error":"bad token"}')
            n = int(self.headers.get("Content-Length") or 0)
            if n <= 0 or n > MAX_BODY:
                return self.send(400, '{"ok":false,"error":"bad length"}')
            try:
                rx_unix = time.time()
                rec = json.loads(self.rfile.read(n))
                dev = str(rec["id"])
                recs = rec.pop("recs", None)
                rec["rx_time"] = now_iso()
                rec["rx_ip"] = self.client_address[0]
                reply = {"ok": True, "server_time": int(rx_unix)}
                timed = "now" in rec and rec.get("run") is not None   # rv 3: this upload times its clock run
                if timed:
                    rec["clk_off"] = round(rx_unix - (float(rec["now"]) + float(rec.get("now_ms", 0)) / 1000), 1)
                if recs is not None:
                    rec["n_recs"] = len(recs)
                    if recs:
                        rec["first"], rec["last"] = recs[0][0], recs[-1][0]
                store.append(dev, rec)                   # first: the caches treat a missing <id>.jsonl as "archived"
                if timed:
                    store.note_clock(dev, rec.get("ep", 0), int(rec["run"]), rec["clk_off"])
                if recs:
                    dev_now = float(rec["now"]) + float(rec.get("now_ms", 0)) / 1000
                    reply["ack"] = store.add_samples(dev, rec.get("ep", 0), dev_now, rx_unix, rec["rx_time"], recs)
                cmds = store.take_pending(dev)
                reply.update(cmds)
            except (ValueError, KeyError) as e:
                return self.send(400, json.dumps({"ok": False, "error": str(e)}))
            what = f"records {rec['first']}-{rec['last']}" if rec.get("n_recs") else f"seq {rec.get('seq')}"
            self.log_message("report from %s, %s%s", dev, what, f", delivered {cmds}" if cmds else "")
            self.send(200, json.dumps(reply, separators=(",", ":")))

        def do_GET(self):
            path, _, query = self.path.partition("?")
            full = "all=1" in query.split("&")
            if path == "/":
                rows, cards, now = [], [], time.time()
                for dev in store.devices():
                    h = store.history(dev, 1)
                    if h:
                        rows.append({**h[-1], "id": dev})
                        cards.append(board_card(dev, h[-1], store.history(dev, 400, suffix=".samples.jsonl"), now))
                if not rows:
                    cards = ['<section class="card">No reports yet.</section>']
                else:
                    cards.append('<details><summary>Latest report from each board, every field</summary>'
                                 f'<div class="tablewrap">{table(rows, link_ids=True)}</div></details>')
                n = len(rows)
                summary = f"{n} board{'s' if n != 1 else ''}" if n else "waiting for the first report"
                return self.send(200, OVERVIEW.format(style=STYLE, summary=summary, cards="".join(cards)) + LOCAL_TIMES,
                                 "text/html; charset=utf-8")
            m = re.match(r"^/device/([0-9A-Za-z_-]+)/samples(\.csv)?$", path)
            if m:
                dev, as_csv = m.group(1), m.group(2)
                rows = [with_vpd(r) for r in store.history(dev, None if as_csv else 200, suffix=".samples.jsonl")]
                if as_csv:
                    return self.send(200, to_csv(rows, SAMPLE_COLUMNS, None if full else SAMPLE_CSV), "text/csv")
                body = (f'<p><a href="/">all boards</a> | <a href="/device/{dev}">uploads</a> | '
                        f'<a href="/device/{dev}/samples.csv">CSV</a> (<a href="/device/{dev}/samples.csv?all=1">all fields</a>)</p>' + (table(rows, columns=SAMPLE_COLUMNS) if rows else "no samples"))
                return self.send(200, PAGE.format(style=STYLE, title=f"Board {html.escape(dev)}: samples", body=body), "text/html; charset=utf-8")
            m = re.match(r"^/device/([0-9A-Za-z_-]+)(\.csv)?$", path)
            if m:
                dev, as_csv = m.group(1), m.group(2)
                rows = store.history(dev, None if as_csv else 200)
                if as_csv:
                    return self.send(200, to_csv(rows, (), None if full else UPLOAD_CSV), "text/csv")
                body = (f'<p><a href="/">all boards</a> | <a href="/device/{dev}.csv">CSV</a> (<a href="/device/{dev}.csv?all=1">all fields</a>) | '
                        f'<a href="/device/{dev}/samples">samples</a></p>' + (table(rows) if rows else "no reports"))
                return self.send(200, PAGE.format(style=STYLE, title=f"Board {html.escape(dev)}", body=body), "text/html; charset=utf-8")
            self.send(404, "not found", "text/plain")

    return Handler


def parse_value(v):
    try:
        return json.loads(v)
    except ValueError:
        return v


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--data", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "data"))
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve")
    s.add_argument("--port", type=int, default=7070)
    s.add_argument("--host", default="0.0.0.0")
    s.add_argument("--token", default=os.environ.get("TW_TOKEN", ""))
    q = sub.add_parser("queue")
    q.add_argument("id")
    q.add_argument("assignments", nargs="+", help="key=value, e.g. interval_s=600")
    ar = sub.add_parser("archive", help="move a board's data to data/archive/ so it starts afresh")
    ar.add_argument("id")
    sh = sub.add_parser("show")
    sh.add_argument("id", nargs="?")
    a = ap.parse_args()
    store = Store(a.data)

    if a.cmd == "serve":
        if not a.token:
            print("warning: no --token: anyone who finds the port can post reports", file=sys.stderr)
        httpd = ThreadingHTTPServer((a.host, a.port), make_handler(store, a.token))
        print(f"listening on {a.host}:{a.port}, data in {a.data}")
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass
    elif a.cmd == "archive":
        dest = store.archive(a.id)
        print(f"archived {a.id} to {dest}" if dest else f"no data for {a.id}")
    elif a.cmd == "queue":
        cmds = {}
        for kv in a.assignments:
            k, _, v = kv.partition("=")
            cmds[k] = parse_value(v)
        print(f"queued for {a.id}: {store.queue(a.id, cmds)}")
    elif a.cmd == "show":
        for dev in [a.id] if a.id else store.devices():
            for r in store.history(dev, 5):
                print(dev, json.dumps(r))


if __name__ == "__main__":
    main()
