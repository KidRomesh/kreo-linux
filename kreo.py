#!/usr/bin/env python3
"""kreo v0.6 - CLI for Kreo Hawk Pro (2.4GHz dongle)
   protocol: 'yuandaxin' V3, feature report 0x06
   packet:   [06][cmd][seq][len][checksum][payload...] padded to 32 bytes
   checksum: sum of every byte except the checksum itself, & 0xFF
   DPI:      (dpi // 100) - 1, 2 bytes LE, 7 slots
   stage change = short packet (len=2, buffer still carries the full
   table, because the firmware reads the whole buffer) + full packet
   lighting: cmd 06, len 01, buffer [ff][mode][bri<<4|speed][dir][40][9e]
"""
import fcntl, glob, json, os, sys, time

VID_PID = "000004F3:0000026F"
REPORT_CMD = 0x06
CMD_DPI, CMD_POLLING, CMD_LIGHT = 0x02, 0x04, 0x06
POLL_INTERVAL = {1000: 0x01, 500: 0x02, 250: 0x04, 125: 0x08}
DPI_TRAILER = [0x03, 0x01]
CONFIG = os.path.expanduser("~/.config/kreo/dpi.json")
DEFAULT_TABLE = [400, 800, 1600, 2400, 3200, 6400, 12000]
NUM_STAGES = 6
STAGE_MASK = (1 << NUM_STAGES) - 1
LIGHT_MODES = ["off", "rainbow-flow", "breathe", "steady",
               "neon", "marquee", "rainbow-steady", "wave"]
LIGHT_HEAD = 0xFF                 # unknown, constant in every capture
LIGHT_TAIL = [0x40, 0x9E]         # unknown, constant in every capture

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

def ioc(nr, size): return (3 << 30) | (size << 16) | (ord('H') << 8) | nr

def set_feature(fd, pkt): fcntl.ioctl(fd, ioc(0x06, len(pkt)), bytearray(pkt), True)

def get_feature(fd, rid, size):
    buf = bytearray(size + 1); buf[0] = rid
    n = fcntl.ioctl(fd, ioc(0x07, len(buf)), buf, True)
    return bytes(buf[:n])

_seq = int(time.time() * 10) & 0xFF

def build_packet(cmd, payload, pad=0x00, length=None):
    global _seq
    while True:
        _seq = (_seq + 1) & 0xFF
        pkt = bytearray([pad] * 32)
        pkt[0:5] = bytes([REPORT_CMD, cmd, _seq,
                          len(payload) if length is None else length, 0])
        pkt[5:5 + len(payload)] = bytes(payload)
        csum = sum(pkt) & 0xFF
        if csum != 0:                      # firmware NACKs checksum 00
            pkt[4] = csum
            return bytes(pkt)

def send_cmd(fd, cmd, payload, pad=0x00, tries=3, length=None):
    for _ in range(tries):
        pkt = build_packet(cmd, payload, pad, length)
        set_feature(fd, pkt)
        time.sleep(0.05)
        ack = get_feature(fd, REPORT_CMD, 31)
        ok = len(ack) > 1 and ack[1] == 0x01
        print("sent:", " ".join(f"{b:02x}" for b in pkt[:12]),
              "... | ack:", " ".join(f"{b:02x}" for b in ack[:2]))
        if ok:
            return True
        time.sleep(0.2)                    # give a sleepy mouse a moment
    return False

def load_table():
    try:
        with open(CONFIG) as f:
            t = json.load(f)
        if isinstance(t, list) and len(t) == 7:
            return t
    except (OSError, ValueError):
        pass
    return list(DEFAULT_TABLE)

def save_table(t):
    os.makedirs(os.path.dirname(CONFIG), exist_ok=True)
    with open(CONFIG, "w") as f:
        json.dump(t, f)

def enc(dpi):
    v = dpi // 100 - 1
    return [v & 0xFF, (v >> 8) & 0xFF]

def dpi_payload(stage, table):
    p = [stage, STAGE_MASK]
    for d in table:
        p += enc(d)
    return p + DPI_TRAILER

def apply_stage(fd, stage, table):
    """Kontrol's two-step: short (len=2, full table still in buffer) + full"""
    full = dpi_payload(stage, table)
    ok1 = send_cmd(fd, CMD_DPI, full, pad=0xFF, length=2)
    time.sleep(0.05)
    ok2 = send_cmd(fd, CMD_DPI, full, pad=0xFF)
    return ok1 and ok2

def light_payload(mode, bri, spd, rev):
    return [LIGHT_HEAD, mode, (bri << 4) | spd, 1 if rev else 0] + LIGHT_TAIL

def usage():
    sys.exit("usage: kreo polling {1000|500|250|125}\n"
             "       kreo stage {1-6}\n"
             "       kreo dpi {1-6} {100-12000, step 100}\n"
             "       kreo table\n"
             "       kreo light MODE [brightness 1-4] [speed 1-3] [fwd|rev]\n"
             "         MODE: " + ", ".join(LIGHT_MODES))

def main():
    a = sys.argv[1:]
    if not a:
        usage()
    if a[0] == "table":
        for i, d in enumerate(load_table()[:NUM_STAGES], 1):
            print(f"stage {i}: {d} DPI")
        return
    dev = find_config_hidraw()
    if not dev:
        sys.exit("Kreo dongle not found. Is it plugged in?")
    fd = os.open(dev, os.O_RDWR)
    try:
        if a[0] == "polling" and len(a) == 2 and a[1].isdigit() and int(a[1]) in POLL_INTERVAL:
            hz = int(a[1])
            ok = send_cmd(fd, CMD_POLLING, [POLL_INTERVAL[hz]])
            print(f"✅ Polling set to {hz} Hz" if ok else "⚠️  No ACK (wiggle the mouse and retry)")
        elif a[0] == "stage" and len(a) == 2 and a[1].isdigit() and 1 <= int(a[1]) <= NUM_STAGES:
            s, t = int(a[1]), load_table()
            ok = apply_stage(fd, s - 1, t)
            print(f"✅ Switched to stage {s} ({t[s - 1]} DPI)" if ok else "⚠️  No ACK (wiggle the mouse and retry)")
        elif a[0] == "dpi" and len(a) == 3 and a[1].isdigit() and a[2].isdigit():
            s, d = int(a[1]), int(a[2])
            if not (1 <= s <= NUM_STAGES and 100 <= d <= 12000 and d % 100 == 0):
                usage()
            t = load_table(); t[s - 1] = d
            ok = apply_stage(fd, s - 1, t)
            if ok:
                save_table(t)
            print(f"✅ Stage {s} set to {d} DPI (now active)" if ok else "⚠️  No ACK (wiggle the mouse and retry)")
        elif a[0] == "light" and 2 <= len(a) <= 5 and a[1] in LIGHT_MODES:
            mode = LIGHT_MODES.index(a[1])
            bri = a[2] if len(a) > 2 else "4"
            spd = a[3] if len(a) > 3 else "3"
            dirn = a[4] if len(a) > 4 else "fwd"
            if not (bri.isdigit() and 1 <= int(bri) <= 4 and
                    spd.isdigit() and 1 <= int(spd) <= 3 and dirn in ("fwd", "rev")):
                usage()
            ok = send_cmd(fd, CMD_LIGHT,
                          light_payload(mode, int(bri), int(spd), dirn == "rev"),
                          pad=0xFF, length=1)
            print(f"✅ Light: {a[1]}, brightness {bri}, speed {spd}, {dirn}" if ok
                  else "⚠️  No ACK (wiggle the mouse and retry)")
        else:
            usage()
    finally:
        os.close(fd)

if __name__ == "__main__":
    main()
