# Handoff: where things stand (December 2026)

For someone picking up development. It covers what exists, what was learned on the bench, and what's open.
Hardware design decisions live in `hardware/lte_board/DESIGN.md`; this file doesn't repeat them.

## What exists

| Part | Where | State |
|---|---|---|
| Board (STM32L072 + SIM7080G, rev 0.9) | `hardware/lte_board/` | Built and working. The PCB is hand-edited since rev 0.9, so don't run `pipeline.sh` on it |
| Firmware | `firmware/bringup/` | A logger: samples, stores, uploads over LTE-M, parks on a flat cell. Build and flash: its README |
| Test server | `server/test_server.py` | Receives uploads, serves CSVs, queues commands. See its README |
| Enclosure | `hardware/enclosure/` | CAD and a design report. Not printed yet |

The code is on branch `firmware/bringup`. Each upload reports the firmware's git commit (`git` column), so data can
always be matched to a build.

## Firmware in one paragraph

- **On battery** it enters field mode by itself after about 15 s. It samples every `sample_s` seconds (default 60)
  and uploads once `batch` samples are waiting.
- **Records:** samples are stored in EEPROM and deleted only after the server acknowledges them. The server
  reconstructs real time from the board's seconds-since-power-up clock; clock runs are counted across power cuts.
- **Failed uploads** back off 1, 2, then 4 upload periods, capped at 4 h.
- **Battery** (`report.c`, thresholds in `report.h`):

  | Resting cell voltage | What happens |
  |---|---|
  | below 3400 mV | samples flagged `batt-low` |
  | below 3300 mV | one last upload (`batt:"last"`), then park: sensors off, a 10 ms LED flash once a minute |
  | above 3500 mV after a reset | a parked board resumes |

  The voltage is read from the MAX17048 fuel gauge's measured-voltage register, before each upload and after every
  sample. The voltage while transmitting is reported but never compared to a threshold.
- **Sensors** (`sensors.c`) are found automatically on both Qwiic connectors (J3 = I2C2, J11 = I2C3) at every sample,
  so plugging one in needs no setup: AHT20 0x38, VEML7700 0x10, AS7331 0x74. The console command `i2c` checks the
  buses.
- **Console** (USB-C serial): `cfg url/token/name/sample/batch`, `report`, `sample`, `log`, `field`, `dfu`,
  `factory yes`. See the firmware and server READMEs.

## Battery test (27 Nov – 1 Dec 2026)

One board on a 400 mAh LiPo, with a sample every 60 s and an upload every 4 samples (much faster than a field
schedule). It was mostly indoors, with two sunny windowsill spells, a car trip and three moves between buildings.

- **Runtime:** **92.6 h** from 4087 mV to park. All **5,557 samples arrived with none missing**.
- **Uploads:** 1,362, of which 26 (1.9%) failed once and all recovered on the next attempt.
- **Average draw:** about **4.3 mA** (about 16 mW) on that schedule, assuming the cell delivered its rated 400 mAh.
  That's about **3.9 J per 4-minute cycle**, including sampling and sleep.
- **Discharge:** hours into the run when the resting voltage crossed each level:

  | Voltage | 4.0 V | 3.9 V | 3.8 V | 3.7 V | 3.6 V | 3.5 V | 3.4 V | 3.3 V |
  |---|---|---|---|---|---|---|---|---|
  | Hour | 4.8 | 13.8 | 23.3 | 36.5 | 63.2 | 82.3 | 90.9 | 92.6 |

  The curve was flat from 3.65 to 3.50 V (about hours 40–82); 3.5 to 3.3 V took only about 10 h.
- **Sag under modem load** grew from about 46 mV to about 89 mV near empty.
- **Network:**
  - median registration **3.2 s**: 90th percentile 3.9 s, 99th percentile 24 s, maximum 82 s;
  - 34 uploads needed over 10 s to register, and they came in clusters at particular locations and times, not
    simply where the signal was weak;
  - the modem was on for a median of about 13 s per upload;
  - it saw 41 different cells, with signal from −140 to −62 dBm (median −90), and reattached cleanly while moving.
- **Projection** for a 10 Ah single cell, assuming 80% of it usable, average coverage and about 3.9 J per upload:
  about **8–10 months** with an upload every 15 min, and well over 2 years hourly, where self-discharge and the cell's
  shelf life become the limit.
  - Poor coverage, cold and failed uploads cut this. A long registration costs 10–30 times a normal upload.

### Lessons

1. **The MAX17048 percentage is not usable near empty:**
   - it sped up at about 61%;
   - it read under 5% for the last 40 h;
   - it read 0.07% with hours left.

   Use measured voltage for decisions, as the firmware does. The voltage register itself is fine.
2. **Resting voltage depends on recent modem activity.** After long registrations or a failed upload, the cell
   reads tens of mV low for minutes. Watch voltage trends over quiet periods.
3. **Unshielded boards read up to 66 °C in sun.** That's why the shield exists.
4. **Coverage quality isn't just signal strength.** Registration time varied from 3 s to 6 s at the same −84 dBm on
   different days.
5. **Don't use 2S or RC packs.**
   - The board takes one Li-ion cell, 3.0–4.2 V. The DW01A protection chip and MAX17048 gauge are single-cell parts,
     and the regulators can't take 8.4 V.
   - Use protected 18650 or 21700 cells in parallel, or a 1S pack with a protection board.
   - J9 is JST-PH with **pin 1 = +**.
   - LiFePO4 doesn't fit the 3.3 V park threshold.
6. **Protection margin:** the DW01A cuts off at 2.50 V and the board parks at 3.30 V, so normal use can't trip it.
   - A board left parked keeps draining slowly: a small cell reaches 2.5 V in weeks to months.
   - Retrieve or recharge parked units promptly.

## Open items, roughly in priority order

1. **Park hold-off (bug found in the test):**
   - **What happened:** an upload failed at 19:36. The per-minute check one minute later read 3252 mV, while the
     true resting voltage was about 3335 mV, and that single reading parked the board.
   - **Fix:** in `report.c`, around the `BATT_STOP_MV` checks in `field_mode()` and `field_upload()`, require two
     consecutive low readings, or skip the check for about 2 minutes after the modem was on.
2. **Test the un-park path:** fit a charged cell and press reset; the board should resume only above 3500 mV. The
   park flag lives in an RTC backup register and survives reflashing while a cell is connected.
3. **Second humidity sensor** (fern hood, J11). There's no driver for it yet.
   - **Planned part:** the **Adafruit SHT45 with PTFE membrane** (Adafruit 6174; for example
     [Little Bird](https://littlebirdelectronics.com.au/products/adafruit-sensirion-sht45-precision-temp-humidity-with-ptfe-ada6174)).
     It's a STEMMA QT/Qwiic board at 0x44, so it can share a bus with the AHT20 at 0x38.
   - **Why that part, next to the fern:**
     - **The membrane** keeps liquid water, dew and dirt off the sensing element while passing water vapour
       (IP67). Bare sensors left wet for months drift or stick high: an outdoor HTU21D in Hawaii read 119% after a
       few months
       ([TTN forum](https://www.thethingsnetwork.org/forum/t/someone-using-reliable-outdoor-humidity-sensors/32282/38)).
     - **The built-in heater** can drive off condensation after time near saturation: about 1 s, a few mJ.
     - **Accuracy:** about ±1% RH, against about ±2% for the AHT20.
     - **Trade-off:** the membrane slows the response slightly, which doesn't matter at 1-minute or longer
       sampling.
   - **Placement:** the drip hood (`hardware/enclosure/`) keeps drops and running water off, and the membrane handles
     mist and condensation. The AHT20 stays in the radiation shield, where it's kept dry.
   - **Work needed:**
     - a driver in `sensors.c` (follow Sensirion's or Adafruit's SHT4x driver for the command bytes and CRC);
     - new record fields (a record-layout bump in `store.h`);
     - unit conversion in `test_server.py`, or in its AWS replacement;
     - a heater policy: for example, after N samples above about 95% RH, fire the heater once, skip that sample, and
       log the reading before and after so drift shows in the data.
   - **Alternative:** a second AHT20 can't share an address (both are 0x38), so the firmware would have to read each
     bus separately. Today it reads the first one it finds.
4. **Fixed (December 2026): the VEML7700 never answered** during the test. Cause: newer AHT20s NACK the 0xE1
   calibration command, and the I2C driver left the unsent byte in TXDR, so every later transfer on that bus went out
   with a stale byte in front and failed. `i2c.c` now flushes TXDR before each transfer and after an error, and the
   AHT20 setup skips 0xE1 when the chip already reports itself calibrated. All four Qwiic sensors (AHT20, VEML7700,
   AS7331, SHTC3) read on one J3 chain.
5. **DESIGN.md H09 / T01:**
   - low-cell supply margin: 3.3 V regulator dropout and modem burst sag near 3.3 V, ideally tested cold;
   - start-up with a cell at about 3.1 V (H10b).
6. **Enclosure:** measure the real boards, print, fit, then field-test the shield against a reference.
7. **Battery canister** for a swappable 10 Ah pack: three 18650s in a screw-cap canister with an O-ring and an IP68
   connector, swapped whole in the field. Projects to borrow from: Enviro-node, Flood Dog, ENTS, Cave Pearl,
   and Printables battery canisters.
8. **Upload diagnostics:** a "last upload failure reason" field would make retries easier to diagnose.

## Migrating to AWS IoT Core (planned next step)

The test server stands in for AWS, and its job maps onto AWS IoT Core. The device endpoint is
`<prefix>-ats.iot.<region>.amazonaws.com`: MQTT over TLS on port 8883, with one X.509 certificate per device. The
SIM7080G has an MQTT client (`AT+SM…`) and TLS (`AT+CSSLCFG`, with certificates on the modem's file system) built
in. Points to settle:

1. **A smaller first step: HTTPS publish.**
   - AWS IoT accepts `POST https://<endpoint>:8443/topics/<topic>` with the same device certificate.
   - The firmware already uploads through the modem's HTTP client (`AT+SH…` in `report.c`), so this mostly adds TLS
     and certificates rather than rewriting the upload.
   - MQTT is the better end state, though: it handles acknowledgements and commands more naturally.
2. **What confirms receipt.**
   - Today the board deletes samples only once the server's reply says `ack` = the last record saved
     (`report.c`, `store_ack`).
   - With MQTT the natural equivalent is the broker's PUBACK at QoS 1. That means AWS received the message, not that
     it was stored.
   - That's acceptable if an IoT Rule writes it straight to storage (DynamoDB, S3, Timestream), but it should be a
     deliberate choice.
3. **Converting the board clock to real time.**
   - The board counts seconds since its cell was connected. `test_server.py` converts each sample:
     real time = receive time − (board clock in the upload − board clock in the sample), separately for each epoch
     and clock run.
   - In AWS this sum moves into an IoT Rule or a Lambda; rules can add the arrival time with `timestamp()`.
   - Alternatively the board takes network time from the modem and stamps samples itself.
   - TLS checks certificate dates, so the modem needs a valid clock either way.
4. **Remote commands** (`sample_s`, `batch`, today `test_server.py queue`) become a **device shadow** or a command
   topic. The board must subscribe and wait briefly after publishing, which keeps the modem on longer.
5. **Energy:**
   - TLS adds a handshake (certificate chain, extra round trips) to every upload, since the modem is off in between;
   - plain HTTP measured about 3.9 J per 4-minute cycle (see the battery test above);
   - re-run a battery test after the change, using `server/plot_run.py` or the same columns from AWS, to measure the
     cost.
6. **Message size:** an HTTP POST carries up to 24 samples today. Check the SIM7080's `AT+SMPUB` length limit in the
   AT manual; batches may need splitting across several publishes.
7. **Certificates for dozens of boards:** one certificate and key per board, loaded onto the modem. Use AWS fleet
   provisioning, or a provisioning step in the new-board setup (`firmware/bringup/README.md`).

Keep `test_server.py` for bench work until AWS is running. It's also the reference for what the server side must
do: acknowledgement, time reconstruction, command queue, and adding units to raw sensor counts.

## Working with the data

The server address and upload token come from the project owner. **Never commit them**: this repository is public.
Each board's ID is its MCU unique ID, shown on the server's front page.

```bash
curl -s -o samples.csv http://<server>:7070/device/<board id>/samples.csv
curl -s -o uploads.csv http://<server>:7070/device/<board id>.csv
python3 server/plot_run.py samples.csv uploads.csv run.png --git <commit> --run <n> --title "<board>, <cell>"
```

The useful upload columns:

| Column | Meaning |
|---|---|
| `pre_mv` | resting voltage before the modem powers on |
| `reg_mv` | voltage just after the modem registers |
| `soc_pct_x100` | gauge charge estimate × 100 (unreliable, see Lessons) |
| `reg_ms`, `on_ms`, `prev_cycle_ms` | registration time, modem power-up time, length of the previous modem session |
| `rsrp`, `ceng` | signal strength and serving cell |
| `backoff` | non-zero = the previous attempt failed |
| `batt` | `ok`, `low` or `last` |

In the samples, `flags` bit 0x04 is `batt-low`. `python3 server/test_server.py archive <id>` moves a board's files
aside, so the next test starts clean.

## Tips for working with Claude Code here

- Start with `CLAUDE.md`. It points at `DESIGN.md` and the rules: never reverse a §4 decision without the owner;
  verify ERC/DRC/BOM after board changes.
- Ask it to check the firmware source before stating how the firmware behaves.
