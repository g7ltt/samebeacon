#!/usr/bin/env python3
# samebeacon - NWS SAME to AX.25 Bridge
# Copyright (C) 2026 Mark Phillips, NI2O
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>.
"""samebeacon - NWS CAP alerts -> abridged AX.25 UI beacons via KISS and/or AXUDP.
Python 3.11+, standard library only (pyserial optional for real serial ports).
Usage: samebeacon.py [-c samebeacon.toml] [--dry-run] [--once]
       samebeacon.py --test [--sink NAME] [--message TEXT]
"""
import http.client
import argparse, json, logging, os, socket, sys, time, tomllib, urllib.parse, urllib.request
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

_gai = socket.getaddrinfo
socket.getaddrinfo = lambda h, *a, **k: [r for r in _gai(h, *a, **k) if r[0] == socket.AF_INET]

log = logging.getLogger("samebeacon")

BANNER = "NWS SAME to AX.25 Bridge. (C) Mark Phillips, NI2O. 12/2026. Licensed under the GNU GPL v3 or later."
SEVERITY = {"unknown": 0, "minor": 1, "moderate": 2, "severe": 3, "extreme": 4}

def print_banner():
    line = "=" * len(BANNER)
    print(f"{line}\n{BANNER}\n{line}", file=sys.stderr, flush=True)

def _addr(call, last=False, hbit=False):
    call = call.upper().strip()
    base, _, ssid = call.partition("-")
    try:
        ssid = int(ssid) if ssid else 0
    except ValueError:
        raise ValueError(f"bad callsign {call!r}")
    if not base or len(base) > 6 or not 0 <= ssid <= 15:
        raise ValueError(f"bad callsign {call!r}")
    b = bytearray((ord(c) << 1) for c in base.ljust(6))
    b.append(0x60 | (0x80 if hbit else 0) | (ssid << 1) | (1 if last else 0))
    return bytes(b)

def ax25_ui(src, dst, digis, info: bytes) -> bytes:
    path = [dst, src] + list(digis)
    out = b"".join(_addr(c, last=(i == len(path) - 1)) for i, c in enumerate(path))
    return out + b"\x03\xf0" + info

def kiss_frame(frame: bytes, port=0) -> bytes:
    body = frame.replace(b"\xdb", b"\xdb\xdd").replace(b"\xc0", b"\xdb\xdc")
    return b"\xc0" + bytes([(port & 0x0F) << 4]) + body + b"\xc0"

def crc16_x25(data: bytes) -> int:
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ 0x8408 if crc & 1 else crc >> 1
    return crc ^ 0xFFFF

class KissSink:
    def __init__(self, cfg):
        self.cfg, self.name = cfg, cfg.get("name", "kiss")
        self.fd = None; self.ser = None
    def _open(self):
        dev = self.cfg["device"]
        try:
            import serial
            self.ser = serial.Serial(dev, self.cfg.get("baud", 9600), timeout=1)
        except ImportError:
            self.fd = os.open(dev, os.O_WRONLY | os.O_NOCTTY)
    def send(self, frame):
        if self.fd is None and self.ser is None:
            self._open()
        data = kiss_frame(frame, self.cfg.get("kiss_port", 0))
        if self.ser: self.ser.write(data); self.ser.flush()
        else: os.write(self.fd, data)
    def close(self):
        if self.ser: self.ser.close()
        if self.fd is not None: os.close(self.fd)

class AxudpSink:
    def __init__(self, cfg):
        self.cfg, self.name = cfg, cfg.get("name", "axudp")
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        if cfg.get("local_port"):
            self.sock.bind((cfg.get("local_address", ""), cfg["local_port"]))
    def send(self, frame):
        data = frame
        if self.cfg.get("append_crc", False):
            data += crc16_x25(frame).to_bytes(2, "little")
        self.sock.sendto(data, (self.cfg["host"], self.cfg["port"]))
    def close(self): self.sock.close()

SINKS = {"kiss": KissSink, "axudp": AxudpSink}

#def _get(cfg, query):
#    c = cfg["cap"]
#    url = c.get("url", "https://api.weather.gov/alerts/active") + "?" + query
#    req = urllib.request.Request(url, headers={"User-Agent": c["user_agent"],
#                                               "Accept": "application/geo+json"})
#    with urllib.request.urlopen(req, timeout=c.get("timeout", 20)) as r:
#        return json.load(r).get("features", [])
def _get(cfg, query, tries=3):
    c = cfg["cap"]
    url = c.get("url", "https://api.weather.gov/alerts/active") + "?" + query
    req = urllib.request.Request(url, headers={"User-Agent": c["user_agent"],
                                               "Accept": "application/geo+json"})
    for n in range(tries):
        try:
            with urllib.request.urlopen(req, timeout=c.get("timeout", 20)) as r:
                return json.load(r).get("features", [])
        except (OSError, ValueError, http.client.HTTPException) as e:
            if n == tries - 1:
                raise
            log.info("CAP retry %d/%d for %s: %s", n + 1, tries - 1, query[:60], e)
            time.sleep(2 ** n)
##
def alert_in_area(p, same_codes, zones):
    g = p.get("geocode", {})
    return bool(set(g.get("SAME", [])) & same_codes or set(g.get("UGC", [])) & zones)

def fetch_alerts(cfg):
    c = cfg["cap"]
    same_codes = set(c.get("same_codes", [])); zones = {z.upper() for z in c.get("zones", [])}
    found = {}
    queries = [urllib.parse.urlencode({"area": st}) for st in c.get("states", [])]
    for i in range(0, len(zones), 40):
        queries.append(urllib.parse.urlencode({"zone": ",".join(sorted(zones)[i:i + 40])}, safe=","))
    for q in queries:
        for f in _get(cfg, q):
            p = f["properties"]
            if alert_in_area(p, same_codes, zones):
                found[p["id"]] = p
    return found

def parse_t(s):
    return datetime.fromisoformat(s).astimezone(timezone.utc) if s else None

def event_code(p):
    v = (p.get("eventCode") or {}).get("SAME") or []
    return v[0].upper() if v else ""

def alert_allowed(p, f):
    ev = p["event"].lower(); code = event_code(p)
    inc = [x.lower() for x in f.get("include", [])]
    exc = [x.lower() for x in f.get("exclude", [])]
    cinc = {x.upper() for x in f.get("codes_include", [])}
    cexc = {x.upper() for x in f.get("codes_exclude", [])}
    if any(x in ev for x in exc) or code in cexc: return False
    if SEVERITY.get(str(p.get("severity", "Unknown")).lower(), 0) < \
       SEVERITY.get(str(f.get("min_severity", "Unknown")).lower(), 0): return False
    if not inc and not cinc: return True
    return any(x in ev for x in inc) or code in cinc

def render(cfg, p, cancelled=False):
    fmt = cfg["format"]; tz = ZoneInfo(fmt.get("timezone", "UTC"))
    exp = parse_t(p.get("expires") or p.get("ends"))
    area = p.get("areaDesc", "")
    n = fmt.get("max_area_chars", 30)
    if len(area) > n:
        area = area[:n - 1].rstrip(" ;,") + "+"
    vals = dict(event=p["event"], area=area, severity=p.get("severity", ""),
                sender=p.get("senderName", ""), headline=p.get("headline", ""),
                code=p.get("code", ""),
                expires=exp.astimezone(tz).strftime(fmt.get("time_format", "%d%H%M%Z")) if exp else "?",
                id=p["id"][-8:])
    text = fmt["cancel_template" if cancelled else "template"].format(**vals)
    return text.encode("ascii", "replace")[: fmt.get("max_info_len", 200)]

def render_test(cfg, template_key="template", override=None):
    t = cfg.get("test", {})
    fmt = cfg.get("format", {}); tz = ZoneInfo(fmt.get("timezone", "UTC"))
    now = datetime.now(tz)
    template = override or t.get(template_key) or "TEST samebeacon {source} {time}"
    text = template.format(source=cfg["ax25"]["source"], time=now.strftime(t.get("time_format", "%d%H%M%Z")),
                           seq=int(time.time()))
    return text.encode("ascii", "replace")[: fmt.get("max_info_len", 200)]

def next_interval(cfg, severity, count):
    d = cfg["decay"]
    base = d.get("base_seconds_by_severity", {}).get(severity, d["base_seconds"])
    return min(d["max_seconds"], base * d["factor"] ** count)

def load_state(path):
    try:
        with open(path) as f: return json.load(f)
    except (FileNotFoundError, ValueError): return {}

def save_state(path, st):
    tmp = path + ".tmp"
    try:
        with open(tmp, "w") as f: json.dump(st, f)
        os.replace(tmp, path)
    except OSError as e:
        log.error("could not save state to %s: %s", path, e)

def build_sinks(cfg, only=None):
    sinks = [(SINKS[s["type"]](s), s) for s in cfg.get("sink", [])
             if s.get("enabled", True) and (only is None or s.get("name", s["type"]) == only)]
    if not sinks:
        raise SystemExit("no matching enabled [[sink]] entries in config" + (f" (name {only!r})" if only else ""))
    return sinks

def transmit(cfg, sinks, info, dry):
    """Send to every sink. Returns list of (sink_name, ok, error)."""
    ax = cfg["ax25"]; results = []
    for sink, scfg in sinks:
        digis = scfg.get("path", ax.get("path", []))
        frame = ax25_ui(scfg.get("source", ax["source"]), scfg.get("dest", ax["dest"]), digis, info)
        if dry:
            log.info("DRY [%s] %s", sink.name, info.decode()); results.append((sink.name, True, "dry-run")); continue
        try:
            sink.send(frame); log.info("TX [%s] %s", sink.name, info.decode())
            results.append((sink.name, True, ""))
        except Exception as e:
            log.error("sink %s failed: %s", sink.name, e); results.append((sink.name, False, str(e)))
    return results

def run_test(cfg, only, message, dry):
    sinks = build_sinks(cfg, only)
    info = render_test(cfg, override=message)
    ax = cfg["ax25"]
    print(f"Test beacon: {info.decode()}")
    for sink, scfg in sinks:
        print(f"  [{sink.name}] {scfg['type']}: {scfg.get('source', ax['source'])} > {scfg.get('dest', ax['dest'])}"
              f" via {','.join(scfg.get('path', ax.get('path', []))) or '(none)'}")
    results = transmit(cfg, sinks, info, dry)
    for s, _ in sinks: s.close()
    ok = True
    for name, good, err in results:
        print(f"  {name}: {'SENT' if good else 'FAILED - ' + err}" + (" (dry run)" if err == "dry-run" else ""))
        ok &= good
    print("A 'SENT' result only means the frame left this program. Confirm arrival on the JNOS/BPQ side.")
    return 0 if ok else 1

def cycle(cfg, sinks, state, dry):
    now = time.time(); d = cfg["decay"]
    try:
        alerts = fetch_alerts(cfg)
    except Exception as e:
        log.warning("CAP fetch failed: %s", e); alerts = None
    if alerts is not None:
        for aid, p in alerts.items():
            for ref in p.get("references", []) or []:
                rid = ref.get("identifier") if isinstance(ref, dict) else None
                if rid in state: state[rid]["done"] = True
            if aid in state or not alert_allowed(p, cfg["filter"]): continue
            exp = parse_t(p.get("expires") or p.get("ends"))
            state[aid] = dict(p=dict(id=aid, event=p["event"], code=event_code(p),
                areaDesc=p.get("areaDesc", ""), severity=p.get("severity", ""),
                senderName=p.get("senderName", ""), headline=p.get("headline", ""),
                expires=p.get("expires") or p.get("ends")),
                expires=exp.timestamp() if exp else now + d.get("default_life_seconds", 43200),
                count=0, next=now, done=False)
        if cfg["cap"].get("send_cancel", True):
            for aid, s in state.items():
                if aid not in alerts and not s["done"] and s["expires"] > now:
                    s["done"] = True; s["cancel_due"] = True
    gap = cfg["rate"]["min_gap_seconds"]; sent = 0
    for aid, s in sorted(state.items(), key=lambda kv: kv[1]["next"]):
        if sent >= cfg["rate"]["max_per_cycle"]: break
        if s.pop("cancel_due", False):
            transmit(cfg, sinks, render(cfg, s["p"], True), dry); sent += 1; time.sleep(gap); continue
        if s["done"] or s["expires"] <= now or s["next"] > now: continue
        transmit(cfg, sinks, render(cfg, s["p"]), dry)
        s["count"] += 1
        s["next"] = now + next_interval(cfg, s["p"]["severity"], s["count"])
        sent += 1; time.sleep(gap)
    for aid in [a for a, s in state.items() if s["expires"] < now - 3600]:
        del state[aid]

def main():
    print_banner()
    ap = argparse.ArgumentParser()
    ap.add_argument("-c", "--config", default="samebeacon.toml")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--test", action="store_true", help="send one test beacon to the sinks and exit")
    ap.add_argument("--sink", help="with --test: only this sink (by name)")
    ap.add_argument("--message", help="with --test: custom test text")
    a = ap.parse_args()
    with open(a.config, "rb") as f: cfg = tomllib.load(f)
    logging.basicConfig(level=cfg.get("log", {}).get("level", "INFO"),
                        format="%(asctime)s %(levelname)s %(message)s")
    dry = a.dry_run or cfg.get("dry_run", False)
    if a.test:
        sys.exit(run_test(cfg, a.sink, a.message, a.dry_run))
    sinks = build_sinks(cfg); sp = cfg["state_file"]; state = load_state(sp)
    hb = cfg.get("test", {}).get("heartbeat_seconds", 0)
    next_hb = time.time() + hb if hb else None
    try:
        while True:
            cycle(cfg, sinks, state, dry); save_state(sp, state)
            if next_hb and time.time() >= next_hb:
                transmit(cfg, sinks, render_test(cfg, "heartbeat_template"), dry)
                next_hb = time.time() + hb
            if a.once: break
            time.sleep(cfg["cap"]["poll_seconds"])
    except KeyboardInterrupt:
        pass
    finally:
        for s, _ in sinks: s.close()

if __name__ == "__main__":
    main()
