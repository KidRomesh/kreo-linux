#!/usr/bin/env python3
"""sensor-test - check angle snap and ripple control from raw mouse counts
   (no acceleration, no desktop involved)

   python sensor-test.py snap     slide RIGHT along a slightly tilted ruler for 5 s
   python sensor-test.py ripple   slide RIGHT very, very slowly for 5 s

   Run each mode once with the setting off and once with it on, then compare."""
import os, re, struct, sys, time


def find_event():
    """The mouse's event device, preferring the cable (026e) over the dongle."""
    found = {}
    for b in open("/proc/bus/input/devices").read().split("\n\n"):
        if "Vendor=04f3" in b and "mouse" in b:
            m = re.search(r"(event\d+)", b)
            p = re.search(r"Product=(\w+)", b)
            if m and p:
                found.setdefault(p.group(1).lower(), "/dev/input/" + m.group(1))
    for pid in ("026e", "026f"):
        if pid in found:
            return found[pid]
    sys.exit("Kreo mouse event device not found")


mode = sys.argv[1] if len(sys.argv) > 1 else ""
if mode not in ("snap", "ripple"):
    sys.exit(__doc__)

dev = find_event()
try:
    fd = os.open(dev, os.O_RDONLY | os.O_NONBLOCK)
except PermissionError:
    sys.exit(f"No permission for {dev}: run it with sudo")

print(f"Using {dev}.")
for i in (3, 2, 1):
    print(i); time.sleep(1)
try:                                    # throw away movement from the countdown
    while os.read(fd, 24 * 64): pass
except BlockingIOError:
    pass

if mode == "snap":
    print("GO! Slide RIGHT along the tilted ruler, at normal speed (5 s)")
else:
    print("GO! Slide RIGHT as slowly as you can, like a snail (5 s)")

xs, ys = [], []
end = time.time() + 5
while time.time() < end:
    try:
        data = os.read(fd, 24 * 64)
    except BlockingIOError:
        time.sleep(0.002); continue
    for i in range(0, len(data) - 23, 24):
        _, _, typ, code, val = struct.unpack("llHHi", data[i:i + 24])
        if typ == 2 and code == 0:
            xs.append(val)
        elif typ == 2 and code == 1:
            ys.append(val)

x, y, net = sum(xs), sum(abs(v) for v in ys), sum(ys)
if x == 0:
    sys.exit("No movement recorded. Try again.")

if mode == "snap":
    # angle snap turns a near-horizontal slant into a flat line, so the
    # net Y drift (and the angle it makes) should collapse towards zero
    import math
    print(f"X counts: {x}   Y wobble: {y}   net Y drift: {net}   events with Y: {len(ys)}")
    print(f"wobble ratio: {100 * y / abs(x):.1f} %   "
          f"angle: {math.degrees(math.atan2(abs(net), abs(x))):.1f}°   (snap on → near 0°)")
else:
    # ripple control smooths sensor jitter, so a slow slide has fewer
    # backwards steps and fewer tiny jittery reports
    back = sum(1 for v in xs if (v < 0) != (x < 0) and v != 0)
    print(f"X counts: {x}   X reports: {len(xs)}   backwards steps: {back}")
    print(f"jitter: {100 * back / max(len(xs), 1):.1f} % of reports went backwards"
          "   (lower = smoother)")
