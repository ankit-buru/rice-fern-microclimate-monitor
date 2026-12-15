# Bring-up firmware (STM32L072, TreeWeather LTE board rev 0.9)

A command console on the board's USB-C port (it shows up as a USB serial port) for checking the hardware one block
at a time. C on ST's CMSIS register headers, with TinyUSB for the USB serial port. No HAL, no RTOS. About 23 KB of
flash (of 128) and 3 KB of RAM (of 20).

## Build

Needs the Arm GNU Toolchain (`arm-none-eabi-gcc` on the PATH: `brew install --cask gcc-arm-embedded`), CMake and
`dfu-util` (`brew install dfu-util`).

```bash
./fetch_deps.sh
```
```bash
cmake -B build && cmake --build build
```

`fetch_deps.sh` downloads the pinned libraries into `third_party/` (not committed): ST `cmsis-device-l0` v1.9.4,
Arm `CMSIS_5` 5.9.0, TinyUSB 0.21.0.

## Flash (USB DFU, no probe needed)

1. JP3/JP4 at their default (1-2 = USB to the MCU).
2. Put the board in the ROM bootloader. It then enumerates as `0483:df11` ("STM32 BOOTLOADER"); check with
   `dfu-util -l`.
   - **Most reliable:** with USB unplugged, hold **BOOT0** (SW2), plug in the USB-C cable, and release BOOT0 after
     about a second. With a cell on J9 the board is already powered, so if this doesn't work, unplug the cell
     first.
   - With firmware already running: type `dfu` in the console. (On one board in December 2026 this rebooted into the
     firmware instead of the bootloader; if `dfu-util -l` then finds nothing, use the BOOT0 method.)
   - Holding BOOT0 and tapping **RESET** (SW1) sometimes doesn't enter the bootloader. If `dfu-util -l` shows
     nothing, use the plug-in method.
3. Run:
   ```bash
   cmake --build build --target flash
   ```
   This is `dfu-util -a 0 -s 0x08000000:leave -D build/bringup.bin`; the board starts the new firmware when it's done.

ST's AN2606 notes that the L07x ROM DFU can fail behind some high-speed USB host controllers. If `dfu-util` can't
find or talk to the board, go through a USB hub.

## Connect

The user LED D2 flashes once a second when the firmware runs, even if USB doesn't come up. Then:

```bash
screen /dev/cu.usbmodem* 115200
```

(any terminal works; the baud rate is ignored on USB). Type `help`. The same console is on J4 pins 3/5 (USART1,
115200 8N1) if J4 is fitted.

A board that powers up with no USB host attached starts field mode (logging) by itself after about 15 s. To get the
console on a board that is running on its cell, plug in USB and press RESET.

## Set up a new board

1. Flash the firmware (above), connect, run `selftest`.
2. Insert the SIM, fit the antenna on J6 and the sensors on either Qwiic connector (J3 or J11). Then run `sens`;
   each sensor should read. Then set the modem to LTE Cat-M only, once per board (the modem keeps it): `mdm on`,
   `at +CMNB=1`, `at +CMNB?` (expect `+CMNB: 1`). With both Cat-M and NB-IoT enabled (the factory `3`), a Truphone
   SIM took ~40 s to register; Cat-M only, under 10 s.
3. Point it at the server, then name and schedule it. The settings are saved in EEPROM:
   ```
   cfg url http://<server>:7070
   cfg token <secret>
   cfg name <label>
   cfg sample 900
   cfg batch 4
   ```
   That's a sample every 15 min and an upload every 4 samples (hourly). Test schedules can go down to `cfg sample 60`
   and `cfg batch 1`.
4. Run `report`: it should end with "HTTP 200", and the board appears on the server's front page.
5. Run `log clear` or `factory yes` so the test samples don't go out with the deployment data. `factory yes` also
   erases the settings, so redo step 3 after it.
6. Unplug USB with a charged cell on J9. D2 blinks, and about 15 s later the board uploads once, then follows the
   schedule.

To start a board over completely: `factory yes` on the board, then `python3 test_server.py archive <board id>` on
the server.

## Console commands

Type `help` on the board for this list. `<>` = required, `[]` = optional.

| Command | Syntax | What it does |
|---|---|---|
| `help` | `help` | List the commands |
| `info` | `info` | Firmware version and git commit, MCU unique ID, reset cause |
| `selftest` | `selftest` | All checks that don't power the modem |
| `vdda` | `vdda` | Measure the +3V3 rail against the internal reference |
| `pins` | `pins` | Every status input: modem lines, SIM detect, battery alert, GNSS flag |
| `led` | `led on\|off\|blink` | User LED D2 |
| `lse` | `lse [drive 0-3]` | Start the 32.768 kHz crystal and time it |
| `rtc` | `rtc [seconds]` | The device clock: source and count, timed against the system tick |
| `i2c` | `i2c [1\|2\|3]` | Check the pull-ups and scan a bus (1 = fuel gauge, 2 = Qwiic J3, 3 = Qwiic J11) |
| `i2cx` | `i2cx <bus> <addr> [w <hex..>] [r <n>]` | One raw I2C transfer, e.g. `i2cx 2 38 r 1`: prints OK/NACK/TIMEOUT, the ISR and the data |
| `fg` | `fg` | Read the MAX17048 fuel gauge (cell voltage, state of charge) |
| `gnss` | `gnss on\|off` | GNSS antenna feed (U10) and its over-current flag |
| `mdm` | `mdm on\|off\|kill\|pwrkey [ms]` | Modem power sequence and status. `kill` cuts the rail at once: only for a hung modem |
| | `mdm info` | Model, firmware, IMEI, SIM state, RAT/band settings |
| | `mdm scan` | Operator scan (1-3 min, antenna needed) |
| | `mdm watch [s]` | Live signal: RSSI, serving cell, registration |
| | `mdm data [apn\|off]` | Open (network APN, or the given one) or close the data session |
| | `mdm ping [host [count]]` | Ping (default 8.8.8.8 ×4) |
| | `mdm dns [host]` | DNS lookup |
| `at` | `at <command>` | Send one AT command, e.g. `at +CPIN?`, `at +CSQ` |
| `bridge` | `bridge` | Pass the console straight to the modem UART (Ctrl-] exits) |
| `cfg` | `cfg` | Show the settings |
| | `cfg url <http://host:port>` | Server address (host and port only) |
| | `cfg token <secret\|->` | Upload token (`-` clears it) |
| | `cfg name <label\|->` | Board label shown on the server (A-Z a-z 0-9 - _; `-` clears it) |
| | `cfg sample <s>` | Seconds between samples (60 minimum) |
| | `cfg batch <n>` | Upload once n samples are waiting (1-96) |
| `sens` | `sens [v]` | Read the Qwiic sensors once (AHT20, VEML7700, AS7331, SHTC3; either bus) without storing. `v` prints every I2C transfer |
| `sample` | `sample` | Take and store one sample now |
| `log` | `log [n]` | Store status and the last n stored samples (default 8) |
| | `log clear` | Wipe all stored samples (new epoch, clock run 1) |
| `report` | `report [0]` | Upload now: modem on, send every waiting sample, apply the server's reply. `0` leaves the modem on |
| `field` | `field` | Run the schedule: sample and upload. Starts by itself ~15 s after a boot with no USB host |
| `sleep` | `sleep [s]` | Stop mode for s seconds (default 5), woken by the RTC. USB drops meanwhile |
| `dfu` | `dfu` | Reboot into the ROM USB bootloader for flashing |
| `factory` | `factory yes` | Erase settings, samples and clock (random new epoch), then reboot |
| `reset` | `reset` | Software reset |

The server can also change `sample_s` and `batch` remotely: `python3 test_server.py queue <board id> sample_s=900
batch=4` (see [server/README.md](../../server/README.md)). The command goes out with the reply to the board's next
upload.

## Bring-up order

| Step | Command | Expect | If not, look at |
|---|---|---|---|
| 1 | (power over USB) | D1 (red) on, D2 heartbeat | USB-C J1, D4, Q4, LDO U3 |
| 2 | `selftest` | everything PASS | the failing block |
| 3 | `vdda` | 3.30 V +-3 % | LDO U3, C4/C5 |
| 4 | `i2c` | 0x36 on I2C1; I2C2/I2C3 lines high | R41/R42, R12/R13, R43/R44 |
| 5 | `fg` (with a cell on J9) | VCELL = the cell voltage | U8, Q3/U9/Q5 battery path |
| 6 | `lse`, then `rtc 10` | LSE ready in < 2 s, RTC counts 10 s in ~10 000 ms | Y1, C54/C55 |
| 7 | `pins` with and without a SIM | SIM_DET follows the card | J8 CD switch, R24 |
| 8 | `gnss on`, `gnss off` | 3.3 V on the J7 centre pin, OC flag ok | U10, L2/R38 |
| 9 | `mdm on` | STATUS high in ~2-3 s, then "AT OK" | +3V8 buck U2 (EN = PC13), Q1, U5 |
| 10 | `mdm info` | model, firmware, IMEI, SIM state, RAT/band settings | U5 RXD/TXD |
| 11 | `mdm scan` (antenna on J6) | a list of operators, access tech 7 = Cat-M, 9 = NB-IoT (1-3 min) | antenna, J6, RF path R19/C61/D6 |
| 12 | `mdm watch` | RSSI in dBm, serving cell (band, RSRP/RSRQ), registration | antenna placement, SIM |
| 13 | `mdm data` (once registered) | network APN, "+APP PDP: 0,ACTIVE", an IP address | SIM activation; try `mdm data <apn>` |
| 14 | `mdm ping` (default 8.8.8.8 x4) | `+SNPING4: <n>,<ip>,<ms>` replies | some IoT SIMs block ICMP |
| 15 | `mdm data off`, `mdm off` | data session closed, "NORMAL POWER DOWN", rail off | |
| 16 | `cfg url http://<ip>:7070`, `cfg token <secret>`, `report` | a JSON report on the test server, "HTTP 200" | [server/](../../server/README.md) running, port forwarded |
| 17 | unplug USB with a cell on J9 | D2 keeps blinking; ~15 s after a fresh boot on the battery, field mode reports every interval | Q4/R34 switch-over, battery path |

The modem commands are read-only: they never write the modem's stored settings. The AT commands were checked
against the SIM7070/SIM7080/SIM7090 Series AT Command Manual V1.05. Without a SIM it can't register; whether it
will scan and report a cell without one isn't stated in the manual, so try it.

`bridge` passes the console straight to the modem's UART for interactive AT sessions (Ctrl-] leaves).
`mdm kill` cuts the modem rail at once: only for a hung modem, since SIMCom warns it can corrupt the modem's
file system.

## Not yet verified against documents

These came from memory and are marked in the code; check them on the first board:

- I2C timing `0x30420F13` (100 kHz at 16 MHz): scope SCL.
- MAX17048 register map and scaling (`fg`): check against the datasheet (19-6171 Rev 7).
- ROM bootloader address 0x1FF00000 (`dfu`): if `dfu` doesn't bring up `0483:df11`, hold BOOT0 while plugging in USB.
- Unique-ID word layout (the USB serial number).
