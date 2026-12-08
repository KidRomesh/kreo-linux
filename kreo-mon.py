#!/usr/bin/env python3
"""kreo-mon v0.4 - Kreo Hawk Pro status monitor with KDE notifications"""
import fcntl, glob, os, subprocess, sys

VID_PID = "000004F3:0000026F"
DPI_VALUES = [400, 800, 1600, 2400, 3200, 6400]   # from Kontrol -> DPI Settings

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

def get_feature(fd, rid, size):
    buf = bytearray(size + 1)
    buf[0] = rid
    req = (3 << 30) | (len(buf) << 16) | (ord('H') << 8) | 0x07  # HIDIOCGFEATURE
    n = fcntl.ioctl(fd, req, buf, True)
    return bytes(buf[:n])

def notify(title, body):
    subprocess.run(["notify-send", "-a", "Kreo", "-i", "input-mouse",
                    "-t", "1500", title, body], check=False)

def dpi_label(stage):
    if 0 <= stage < len(DPI_VALUES):
        return f"{DPI_VALUES[stage]} DPI (stage {stage + 1}/{len(DPI_VALUES)})"
    return f"stage {stage + 1}"

def main():
    dev = find_config_hidraw()
    if not dev:
        sys.exit("Kreo dongle not found. Is it plugged in?")
    try:
        fd = os.open(dev, os.O_RDWR)
    except PermissionError:
        sys.exit(f"No permission for {dev}. Is the udev rule installed? (replug the dongle)")

    try:
        info = get_feature(fd, 0x05, 31)
        print(f"Kreo Hawk Pro on {dev} | firmware/ID: {info[1:5].decode('ascii', 'replace')}")
    except OSError as e:
        print(f"Kreo Hawk Pro on {dev} | (info unavailable: {e})")
    print("Listening... (Ctrl+C to quit)\n")

    last = None
    try:
        while True:
            pkt = os.read(fd, 64)
            if not pkt or pkt[0] != 0x04:
                continue
            stage, interval, batt = pkt[2], pkt[3], pkt[4]
            state = (stage, interval, batt)
            if state == last:
                continue
            hz = 1000 // interval if interval else "?"
            print(f"{dpi_label(stage)} | Polling: {hz} Hz | Battery: {batt}%")
            if last is not None and stage != last[0]:
                notify(dpi_label(stage), f"Battery {batt}%")
            elif last is not None and interval != last[1]:
                notify(f"Polling {hz} Hz", f"Battery {batt}%")
            last = state
    except KeyboardInterrupt:
        print("\nBye!")
    finally:
        os.close(fd)

if __name__ == "__main__":
    main()
