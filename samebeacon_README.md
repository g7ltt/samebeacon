# samebeacon - NWS SAME to AX.25 Bridge

(C) Mark Phillips, NI2O. 12/2026. All Rights Reserved.

Nobody expects the National Weather Service... on packet radio. Our chief weapon is SAME... SAME and 
AX.25... and an occasional Wind Advisory. When there's trouble at t'mill, you'll see it on packet first.

samebeacon polls the National Weather Service CAP alert feed (api.weather.gov), selects the alerts that
matter for your counties or zones, boils each one down to a short beacon, and transmits it as an AX.25
UI frame. Frames can go out over **KISS** (serial port or pseudo-terminal) and/or **AXUDP**, to as many
destinations as you configure. Packet software such as JNOS or BPQ then digipeats or forwards the
frame onto the radio channel.

Alerts are repeated with a **decay schedule**: each repeat waits longer than the last, until the alert
expires, is replaced, or disappears from the feed.

> This is a supplementary information service. It is not an official warning source. RF delivery is
> never guaranteed. Make sure the content you send and the links it travels over comply with the
> rules of your amateur licence.

---

## 1. Requirements

- Python 3.11 or later (uses `tomllib`). Standard library only.
- Optional: `pyserial` (`pip install pyserial`) for real serial KISS devices. Without it, KISS output is
  written to the device as a raw file, which is fine for a pseudo-terminal.
- Internet access to `api.weather.gov`.

## 2. Files

| File | Purpose |
|---|---|
| `samebeacon.py` | The program. |
| `samebeacon.toml` | All settings. |
| `samebeacon_state.json` | Created at run time. Remembers what was sent so restarts do not resend everything. |

## 3. Running

```
python3 samebeacon.py                		      # uses ./samebeacon.toml
python3 samebeacon.py -c /etc/samebeacon.toml
python3 samebeacon.py --dry-run --once    	      # fetch once, log what WOULD be sent, send nothing
```

| Option | Meaning |
|---|---|
| `-c`, `--config FILE` | Config file path (default `samebeacon.toml`). |
| `--dry-run` | Log beacons instead of transmitting. Same effect as `dry_run = true` in the config. |
| `--once` | Run a single poll cycle and exit. |

The program prints a banner to stderr at every start. Stop it with Ctrl-C.

**Suggested first run:** `--dry-run --once`, check the log lines, then run for real.

## 4. How it works

1. Every `poll_seconds`, the program requests active alerts for each state in `states` and for your
   `zones`.
2. An alert is kept if its geocodes match one of your `same_codes` (county SAME/FIPS codes) **or** one of
   your `zones`.
3. The `[filter]` rules (event names, event codes, minimum severity) decide whether it is allowed.
4. A new allowed alert is sent immediately, then repeated on the decay schedule.
5. If an alert has been replaced by an update (the update lists it in its references), the old one
   stops being sent. If an alert disappears from the feed before it expires, one cancel beacon is sent
   (when `send_cancel = true`) and it stops.
6. An alert stops being sent at its expiry time. It is removed from the state file one hour later.

If a feed request fails, the cycle is skipped, a warning is logged, and nothing is cancelled.

### Decay schedule

After an alert has been sent `n` times, the wait before the next send is:

```
interval = min(max_seconds, base * factor ** n)
```

where `base` is `base_seconds`, or the per-severity value if one is configured. With the defaults
(`base_seconds = 600`, `factor = 2.0`, `max_seconds = 7200`) a typical alert goes out at 0, 20, 40,
80, 160 minutes... then every 2 hours until it expires. An "Extreme" alert (base 300) goes out at 0, 10,
20, 40, 80... minutes, capped at 2 hours.

### Rate limiting

After each transmitted frame the program waits `min_gap_seconds`. No more than `max_per_cycle` alerts are
sent in one poll cycle. Anything still due is sent in the next cycle.

## 5. Configuration reference

All settings live in `samebeacon.toml` (TOML syntax: strings in quotes, lists in brackets).

### Top level

| Key | Default | Description |
|---|---|---|
| `state_file` | (required) | Path of the JSON state file. |
| `dry_run` | `false` | `true` = log only, never transmit. |

### `[log]`

| Key | Default | Description |
|---|---|---|
| `level` | `"INFO"` | Python log level: `DEBUG`, `INFO`, `WARNING`, `ERROR`. |

### `[cap]` - where alerts come from

| Key | Default | Description |
|---|---|---|
| `user_agent` | (required) | NWS asks API users to identify themselves. Put your contact details here, e.g. `"samebeacon (you@example.com)"`. |
| `states` | `[]` | Two-letter state or area codes to poll. Any number. Example: `["PA", "NJ", "DE"]`. |
| `same_codes` | `[]` | 6-digit county SAME codes to keep. `0` + 2-digit state FIPS + 3-digit county FIPS. Example: `"034011"`. |
| `zones` | `[]` | Zone IDs to fetch and keep, e.g. `"NJZ001"`, `"ANZ430"`. Catches alerts that have no county SAME code (such as marine ones). |
| `poll_seconds` | (required) | Seconds between polls. 120 is reasonable. Do not poll too aggressively. |
| `timeout` | `20` | HTTP timeout in seconds. |
| `send_cancel` | `true` | Send one cancel beacon if an unexpired alert vanishes from the feed. |
| `url` | `https://api.weather.gov/alerts/active` | Alerts endpoint. Rarely needs changing. |

An alert is kept if it matches `same_codes` **or** `zones`. `states` only controls which alerts are
downloaded; use `same_codes` or `zones` to choose which of them you want. You need `states` for
county matching. A zone-only setup can leave `states = []`.

### `[filter]` - which hazards

All lists are optional. If `include` and `codes_include` are both empty, **every** hazard type passes
(weather and non-weather: tornado, flood, avalanche, tsunami, volcano, earthquake, civil emergency, and
so on).

| Key | Default | Description |
|---|---|---|
| `include` | `[]` | Event-name substrings, case-insensitive. `"Warning"` matches every warning. |
| `codes_include` | `[]` | Three-letter SAME event codes (`TOR`, `EQW`, `AVW`, `CAE`...). |
| `exclude` | `[]` | Event-name substrings to drop. |
| `codes_exclude` | `[]` | SAME event codes to drop (e.g. `RWT`, `RMT` for routine tests). |
| `min_severity` | `"Unknown"` | Drop alerts below this level: `Unknown`, `Minor`, `Moderate`, `Severe`, `Extreme`. |

Rules, in order:
1. If the event name matches `exclude`, or the code is in `codes_exclude`, the alert is dropped.
2. If severity is below `min_severity`, it is dropped.
3. If both include lists are empty, it passes.
4. Otherwise it passes if the name matches `include` **or** the code is in `codes_include`.

If an alert carries no event code, the code filters treat its code as empty and the name filters still
apply.

### `[ax25]` - addressing

| Key | Default | Description |
|---|---|---|
| `source` | (required) | Originating callsign with optional SSID, e.g. `"N0CALL-5"`. |
| `dest` | (required) | Destination field. AX.25 callsigns are at most 6 letters/digits plus a numeric SSID 0-15, so `NWS-SAME` is not valid. Default `"NWSSAM"`. |
| `path` | `[]` | Digipeater path, e.g. `["NI2O-13"]`. Up to 8 entries. |

### `[format]` - beacon text

| Key | Default | Description |
|---|---|---|
| `timezone` | `"UTC"` | IANA zone used to print the expiry time, e.g. `"America/New_York"`. |
| `time_format` | `"%d%H%M%Z"` | `strftime` pattern for `{expires}`. Default gives day, hour, minute and zone, e.g. `081200EST`. |
| `max_area_chars` | `30` | Area description is shortened to this length. A `+` marks truncation. |
| `max_info_len` | `200` | Hard limit on the whole beacon text, in bytes. |
| `template` | (required) | Beacon text for a normal alert. |
| `cancel_template` | (required) | Beacon text for a cancellation. |

Template fields:

| Field | Content |
|---|---|
| `{event}` | Event name, e.g. `Flood Warning`. |
| `{code}` | Three-letter SAME event code, if present. |
| `{area}` | Area description (shortened). |
| `{severity}` | `Minor`, `Moderate`, `Severe`, `Extreme` or `Unknown`. |
| `{sender}` | Issuing NWS office name. |
| `{headline}` | NWS headline text (can be long). |
| `{expires}` | Expiry time in your timezone and `time_format`. |
| `{id}` | Last 8 characters of the alert ID. |

Text is converted to ASCII (unsupported characters become `?`) and cut at `max_info_len`. Keep
templates short; shorter beacons are kinder to the channel and better suited to APRS-style viewers.

### `[rate]`

| Key | Default | Description |
|---|---|---|
| `min_gap_seconds` | (required) | Pause after each transmitted frame. |
| `max_per_cycle` | (required) | Maximum alerts transmitted per poll cycle. |

### `[decay]`

| Key | Default | Description |
|---|---|---|
| `base_seconds` | (required) | Starting interval. |
| `factor` | (required) | Multiplier per repeat. `1.0` = fixed interval. |
| `max_seconds` | (required) | Interval ceiling. |
| `default_life_seconds` | `43200` | Assumed life (12 h) when an alert has no expiry time. |
| `[decay.base_seconds_by_severity]` | none | Override `base_seconds` per severity. Keys must be spelled `Extreme`, `Severe`, `Moderate`, `Minor`, `Unknown`. |

### `[[sink]]` - outputs

Define as many `[[sink]]` blocks as you like. Each can be switched on or off. Frames go to **every**
enabled sink.

Common keys:

| Key | Default | Description |
|---|---|---|
| `type` | (required) | `"kiss"` or `"axudp"`. |
| `name` | type name | Label used in log lines. |
| `enabled` | `true` | `false` disables the sink without deleting it. |
| `source`, `dest`, `path` | from `[ax25]` | Per-sink overrides. `path = []` sends with no digipeaters. |

KISS keys:

| Key | Default | Description |
|---|---|---|
| `device` | (required) | Serial port or pty path, e.g. `"/dev/ttyUSB0"` or `"/tmp/same_b"`. |
| `baud` | `9600` | Baud rate (used when pyserial is installed). |
| `kiss_port` | `0` | KISS port number 0-15 in the command byte. |

AXUDP keys:

| Key | Default | Description |
|---|---|---|
| `host` | (required) | Destination IP address or host name. |
| `port` | (required) | Destination UDP port. |
| `local_port` | none | Bind this local UDP port. Many AXUDP peers expect the source port to equal the port they were told to use. |
| `local_address` | all | Local address to bind when `local_port` is set. |
| `append_crc` | `false` | Append the 2-byte CRC-16/X.25 to each frame. Some implementations require it and some reject it; test with your peer. |

## 6. Example configurations

### 6.1 Minimal: one county, KISS only

```toml
state_file = "samebeacon_state.json"

[log]
level = "INFO"

[cap]
user_agent = "samebeacon (you@example.com)"
states = ["NJ"]
same_codes = ["034011"]
poll_seconds = 120

[filter]
include = []
exclude = ["Test"]

[ax25]
source = "N0CALL-5"
dest = "NWSSAM"
path = ["NI2O-13"]

[format]
timezone = "America/New_York"
template = "NWS {event} {area} until {expires} [{id}]"
cancel_template = "NWS CNCL {event} {area} [{id}]"

[rate]
min_gap_seconds = 5
max_per_cycle = 5

[decay]
base_seconds = 600
factor = 2.0
max_seconds = 7200

[[sink]]
type = "kiss"
device = "/tmp/same_b"
```

### 6.2 Border area: several states and counties

```toml
[cap]
user_agent = "samebeacon (you@example.com)"
states = ["PA", "NJ", "DE"]
same_codes = ["034011", "034033", "042101", "010003"]
poll_seconds = 120
```

List the counties you want from every state in one `same_codes` list.

### 6.3 Everything, no filtering

```toml
[filter]
include = []
codes_include = []
exclude = []
codes_exclude = []
min_severity = "Unknown"
```

### 6.4 Only serious weather

```toml
[filter]
include = ["Tornado", "Severe Thunderstorm", "Flash Flood", "Winter Storm", "Hurricane"]
exclude = ["Test", "Watch"]
min_severity = "Severe"
```

### 6.5 Non-weather emergencies by event code

```toml
[filter]
codes_include = ["EQW", "AVW", "VOW", "TSW", "CAE", "CEM", "LEW", "SPW", "HMW", "NUW"]
exclude = ["Test"]
```

Pick the codes from the official NWR event-code list. Whether a given non-weather alert appears in the
NWS feed depends on how the issuing authority sends it.

### 6.6 Marine and zone-only alerts

```toml
[cap]
states = ["NJ"]
same_codes = ["034011"]
zones = ["ANZ430", "ANZ431"]
```

### 6.7 Routine test codes dropped, and a short template

```toml
[filter]
codes_exclude = ["RWT", "RMT"]
exclude = ["Test"]

[format]
template = "{code} {area} til {expires}"
cancel_template = "CNCL {code} {area}"
max_info_len = 100
```

### 6.8 Decay tuning

```toml
[decay]
base_seconds = 900          # first repeat after 30 min (900 * 2)
factor = 2.0
max_seconds = 10800         # never wait more than 3 h
default_life_seconds = 21600

[decay.base_seconds_by_severity]
Extreme = 300
Severe = 600
Moderate = 1200
```

Fixed interval, no back-off: set `factor = 1.0`.

### 6.9 KISS and AXUDP together, to different places

```toml
[ax25]
source = "N0CALL-5"
dest = "NWSSAM"
path = ["NI2O-13"]

[[sink]]
name = "jnos-kiss"
type = "kiss"
enabled = true
device = "/tmp/same_b"
baud = 9600
kiss_port = 0

[[sink]]
name = "bpq-axudp"
type = "axudp"
enabled = true
host = "192.168.1.50"
port = 10093
local_port = 10093
append_crc = false
path = []                   # the peer node decides where it goes

[[sink]]
name = "second-node"
type = "axudp"
enabled = false             # switched off, kept for later
host = "node2.example.net"
port = 10093
source = "N0CALL-6"         # per-sink callsign override
```

### 6.10 AXUDP only

Set `enabled = false` on the KISS sink (or delete it) and keep one AXUDP sink.

At least one sink must be enabled, or the program exits with an error.

## 7. Connecting to packet software

### 7.1 JNOS over KISS (pseudo-terminal pair)

Create a linked pair of virtual serial ports before JNOS starts:

```
socat -d -d pty,raw,echo=0,link=/tmp/same_a pty,raw,echo=0,link=/tmp/same_b
```

- Attach JNOS to `/tmp/same_a` as a KISS port, the same way you would a TNC.
- Set the sink `device` in samebeacon to `/tmp/same_b`.
- Build the beacon path so the first digipeater is the JNOS callsign for that interface, then enable
  digipeating between the virtual port and your radio port. JNOS normally repeats on the interface a
  frame arrived on, so check the JNOS manual for cross-port digipeating.

### 7.2 JNOS over AXUDP

JNOS's attach command for AXUDP (from the JNOS 2.0 commands manual):

```
attach axudp <iface> <mtu> <ipaddress> [callsign] [UDP src] [UDP dst]
```

Each interface is a point-to-point tunnel to one remote IP. Use `-` for the callsign if you only want
to set the ports. Default ports are 93. Example for a samebeacon machine at 192.168.1.20:

```
attach axudp same 256 192.168.1.20 - 10093 10094
```

Then point samebeacon's sink `host` at the JNOS machine, `port` at the UDP port JNOS listens on, and
`local_port` at the port JNOS sends to. The manual does not spell out which of the two port numbers is
the listening one, so test it. Optional AX.25 routes use `ax25 route add <target> <iface> [digis...]`.

### 7.3 BPQ

BPQ can receive AXUDP on a UDP port and accept frames via a MAP entry. Use the BPQ documentation for
the exact port definition, and point the samebeacon AXUDP sink at it. Test `append_crc` both ways.

## 8. Running as a service (Linux, systemd)

`/etc/systemd/system/samebeacon.service`:

```
[Unit]
Description=samebeacon NWS SAME to AX.25 bridge
After=network-online.target

[Service]
WorkingDirectory=/opt/samebeacon
ExecStart=/usr/bin/python3 /opt/samebeacon/samebeacon.py -c /opt/samebeacon/samebeacon.toml
Restart=on-failure
User=samebeacon

[Install]
WantedBy=multi-user.target
```

If you use a socat pty pair, start it from its own unit that this one waits for.

## 9. Troubleshooting

| Symptom | Likely cause |
|---|---|
| `no enabled [[sink]] entries` | Every sink has `enabled = false`, or none are defined. |
| `bad callsign` | Callsign over 6 characters or SSID outside 0-15. `NWS-SAME` is invalid; use `NWSSAM`. |
| `CAP fetch failed` | No internet, a typo in `states`, or a blocked/rate-limited request. Check `user_agent`. |
| Nothing is ever sent | Your `same_codes` and `zones` match nothing, or the filter excludes it. Run `--dry-run --once` at `level = "DEBUG"` and compare codes with the county list. |
| Alerts repeat after a restart | The state file was deleted or `state_file` points somewhere different. |
| KISS device error | The pty or serial port does not exist yet. Start socat before samebeacon. |
| AXUDP frames ignored by peer | CRC setting, UDP port numbers, or the peer's IP allow-list. Try `append_crc = true` and check `local_port`. |
| Beacon text is cut off | Raise `max_info_len`, or shorten the template. |
| Nothing leaves the radio | JNOS or BPQ is not digipeating between the virtual port and the radio port. This is a node setting, not a samebeacon one. |

## 10. Limitations

- Only alerts that match your `same_codes` or `zones` are kept. Alerts with neither will be missed.
- Whether non-weather alerts (AMBER, earthquake, civil emergency) appear depends on how the issuing
  authority sends them to the NWS. The FEMA IPAWS feed is a separate source that needs registration and
  is not implemented.
- Delivery over RF is unacknowledged. Frames are sent once per schedule slot.
- Event-name matching uses the NWS event names as published; names can change over time. Event codes
  are more stable.
