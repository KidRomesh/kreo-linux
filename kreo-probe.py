#!/usr/bin/env python3
"""kreo-probe - READ-ONLY discovery for new connection modes (wired 026e, BT 026d)

   sudo python kreo-probe.py

   1. lists every 04f3 hidraw node: product ID, descriptor size, report IDs
   2. reads the info report (GET feature 0x05) where it is declared
   3. listens to all of them for 15 s: press the DPI button a few times

   It never sends a SET_FEATURE or an output report, so it can't change
   anything on the mouse."""
import fcntl, glob, os, select, sys, time

VENDOR = "000004F3"
NAMES = {"0000026F": "2.4GHz dongle", "0000026E": "wired", "0000026D": "Bluetooth"}


def _ioc(nr, size):
    return (3 << 30) | (size << 16) | (ord('H') << 8) | nr


def parse_reports(desc):
    """Return {report_id: set of 'input'/'output'/'feature'} from a HID descriptor."""
    out, rid, i = {}, 0, 0
    while i < len(desc):
        b = desc[i]
        if b == 0xFE:                              # long item
            i += 3 + (desc[i + 1] if i + 1 < len(desc) else 0)
            continue
        size = (0, 1, 2, 4)[b & 3]
        data = int.from_bytes(desc[i + 1:i + 1 + size], "little")
        kind, tag = (b >> 2) & 3, b >> 4
        if kind == 1 and tag == 8:                 # Report ID
            rid = data
        elif kind == 0 and tag in (8, 9, 11):      # Input / Output / Feature
            out.setdefault(rid, set()).add({8: "input", 9: "output", 11: "feature"}[tag])
        i += 1 + size
    return out


nodes = []
for ue in sorted(glob.glob("/sys/class/hidraw/hidraw*/device/uevent")):
    text = open(ue).read()
    hid_id = next((l.split("=")[1] for l in text.splitlines() if l.startswith("HID_ID=")), "")
    parts = hid_id.split(":")
    if len(parts) != 3 or parts[1].upper() != VENDOR:
        continue
    pid = parts[2].upper()
    base = os.path.dirname(ue)
    desc = open(os.path.join(base, "report_descriptor"), "rb").read()
    dev = "/dev/" + ue.split("/")[4]
    reports = parse_reports(desc)
    nodes.append((dev, pid, desc, reports))

if not nodes:
    sys.exit("No 04f3 hidraw devices found. Is the cable / dongle plugged in?")

print("=== hidraw nodes ===")
for dev, pid, desc, reports in nodes:
    print(f"{dev}  PID {pid[-4:].lower()} ({NAMES.get(pid, 'unknown')})  descriptor {len(desc)} bytes")
    for rid in sorted(reports):
        print(f"    report 0x{rid:02x}: {', '.join(sorted(reports[rid]))}")
    if 6 in reports and "feature" in reports[6]:
        print("    ^ has feature report 0x06: this looks like a config interface")

fds = {}
for dev, pid, desc, reports in nodes:
    try:
        fds[os.open(dev, os.O_RDWR)] = (dev, pid, reports)
    except OSError as e:
        print(f"(can't open {dev}: {e})")
if not fds:
    sys.exit("Couldn't open any node: run with sudo")

print("\n=== info report (GET feature 0x05, read-only) ===")
for fd, (dev, pid, reports) in fds.items():
    if 5 in reports and "feature" in reports[5]:
        try:
            buf = bytearray(32); buf[0] = 0x05
            n = fcntl.ioctl(fd, _ioc(0x07, len(buf)), buf, True)
            raw = bytes(buf[:n])
            print(f"{dev}: {raw[:12].hex(' ')}   ascii: {raw[1:5].decode('ascii', 'replace')!r}")
        except OSError as e:
            print(f"{dev}: GET 0x05 failed ({e})")

print("\n=== listening 15 s: press the DPI button a few times ===")
seen = {}
end = time.time() + 15
while time.time() < end:
    ready, _, _ = select.select(list(fds), [], [], max(0.0, end - time.time()))
    for fd in ready:
        try:
            pkt = os.read(fd, 64)
        except OSError:
            continue
        dev = fds[fd][0]
        key = (dev, pkt[0] if pkt else None)
        seen[key] = seen.get(key, 0) + 1
        if pkt and pkt[0] not in (0x01, 0x02):       # skip plain mouse motion
            print(f"{dev}: {pkt[:16].hex(' ')}")

print("\n=== summary: packets per node / report ID ===")
for (dev, rid), n in sorted(seen.items(), key=lambda kv: (kv[0][0], kv[0][1] or 0)):
    print(f"{dev} report 0x{(rid or 0):02x}: {n}")
for fd in fds:
    os.close(fd)
