# Testing the link (samebeacon --test)

samebeacon (C) 2026 Mark Phillips, NI2O. GNU GPL v3 or later.

## One-shot test

```
python3 samebeacon.py --test                       # every enabled sink
python3 samebeacon.py --test --sink bpq-axudp      # one sink, by its name
python3 samebeacon.py --test --message "HELLO FROM NI2O"
python3 samebeacon.py --test --dry-run             # show what would be sent, send nothing
```

The program prints the beacon text, the source, destination and path used for each sink, and a result
for each sink (`SENT` or `FAILED - reason`). It then exits. The exit code is 0 if every selected sink
sent and 1 if any failed, so it can be used in scripts.

`SENT` means the frame left samebeacon (the UDP datagram was sent, or the bytes were written to the
KISS device). It does not prove the far end accepted it. Confirm that on the JNOS or BPQ side, for
example with the node's monitor or trace facility on the receiving interface.

The test text comes from `[test] template`. Fields: `{source}`, `{time}` (using `[test] time_format`
and the `[format] timezone`) and `{seq}` (a number that changes each run). `--message` replaces the
template for that run.

## Suggested order

1. `--test --dry-run` to check callsigns, path and sinks parse without sending.
2. `--test --sink <axudp sink>` with the node monitor running. You should see a UI frame from your
   source callsign to NWSSAM.
3. If nothing arrives, try `append_crc = true` (or false), check the UDP ports and that the node lists
   your IP as a peer, then repeat.
4. Test the KISS sink the same way.
5. Check that the node repeats the frame out of the radio port (cross-port digipeating).

## Heartbeat

```toml
[test]
heartbeat_seconds = 21600          # every 6 hours; 0 turns it off
heartbeat_template = "samebeacon {source} alive {time}"
```

When running normally, samebeacon sends this short beacon to all sinks on that schedule. It shows
that the program and links are alive between alerts. It is off by default. Keep it infrequent; every
transmission is on a shared channel. The heartbeat is checked once per poll cycle, so it can be late
by up to `poll_seconds`.
