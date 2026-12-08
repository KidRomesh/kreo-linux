#!/usr/bin/env python3
"""dpi-meter - measure real DPI from raw mouse counts (no acceleration)"""
import os, re, struct, sys, time

def find_event():
    for b in open("/proc/bus/input/devices").read().split("\n\n"):
        if "Vendor=04f3 Product=026f" in b and "mouse" in b:
            m = re.search(r"(event\d+)", b)
            if m:
                return "/dev/input/" + m.group(1)
    sys.exit("Kreo mouse event device not found")

DIST_CM = float(sys.argv[1]) if len(sys.argv) > 1 else 10
dev = find_event()
fd = os.open(dev, os.O_RDONLY | os.O_NONBLOCK)
print(f"Using {dev}. Put the mouse at the 0 mark.")
for i in (3, 2, 1):
    print(i); time.sleep(1)
try:                                    # throw away movement from the countdown
    while os.read(fd, 24 * 64): pass
except BlockingIOError:
    pass
print(f"GO! Slide RIGHT exactly {DIST_CM} cm, then stop (5 s)")
x, end = 0, time.time() + 5
while time.time() < end:
    try:
        data = os.read(fd, 24 * 64)
    except BlockingIOError:
        time.sleep(0.005); continue
    for i in range(0, len(data) - 23, 24):
        _, _, typ, code, val = struct.unpack("llHHi", data[i:i + 24])
        if typ == 2 and code == 0:      # EV_REL, REL_X
            x += val
print(f"counts: {x}  ->  ~{abs(x) / (DIST_CM / 2.54):.0f} DPI")
