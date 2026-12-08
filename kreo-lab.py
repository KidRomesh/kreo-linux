#!/usr/bin/env python3
"""kreo-lab - print every raw report from the Kreo settings interface when it changes"""
import glob, os, sys

VID_PID = "000004F3:0000026F"

def find_config_hidraw():
    for ue in sorted(glob.glob("/sys/class/hidraw/hidraw*/device/uevent")):
        with open(ue) as f:
            if VID_PID not in f.read():
                continue
        base = os.path.dirname(ue)
        with open(os.path.join(base, "report_descriptor"), "rb") as f:
            if len(f.read()) == 131:
                return "/dev/" + ue.split("/")[4]
    return None

dev = find_config_hidraw() or sys.exit("Kreo dongle not found")
fd = os.open(dev, os.O_RDONLY)
print(f"Watching {dev} - change settings in Kontrol and watch (Ctrl+C to quit)\n")
last = {}
try:
    while True:
        pkt = os.read(fd, 64)
        rid = pkt[0]
        if last.get(rid) != pkt:
            # show only the first 12 bytes; the rest are usually zeros
            print(f"R{rid:02X}: " + " ".join(f"{b:02x}" for b in pkt[:12]))
            last[rid] = pkt
except KeyboardInterrupt:
    print("\nBye!")
