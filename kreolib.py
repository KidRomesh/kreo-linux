"""kreolib v0.11 - control library for the Kreo Hawk Pro (2.4GHz dongle, USB cable, Bluetooth)
   protocol: 'yuandaxin' V3, feature report 0x06
   packet:   [06][cmd][seq][flag][checksum][payload...] padded to 32 bytes
   checksum: sum of every byte except the checksum itself, & 0xFF
   flag:     01 single frame; 02 / 12 for the two DPI frames
"""
import errno, fcntl, glob, json, os, select, time
from collections import namedtuple

VID_PID = "000004F3:0000026F"     # the dongle (kept for old scripts)
VENDOR = "000004F3"
# In order of preference. The cable always wins (plugging it in forces wired mode).
# Bluetooth beats the dongle: the BT node (BLE via uhid) only exists while the
# mouse is actually connected over BT, whereas the dongle's node exists whenever
# the dongle is plugged in, even if the mouse is elsewhere (it then reports online=00).
MODES = {"0000026E": "wired", "0000026D": "bluetooth", "0000026F": "2.4GHz"}
CONFIG_DESC_SIZE = 131             # dongle only; wired is 189, Bluetooth 285 (unused now)
REPORT_CMD, REPORT_STATUS, REPORT_INFO = 0x06, 0x04, 0x05
CMD_DPI, CMD_COLORS, CMD_POLLING, CMD_LIGHT = 0x02, 0x03, 0x04, 0x06
CMD_LOD, CMD_SLEEP, CMD_SENSOR = 0x05, 0x07, 0x08

POLL_INTERVAL = {1000: 0x01, 500: 0x02, 250: 0x04, 125: 0x08}
NUM_STAGES = 6
STAGE_MASK = (1 << NUM_STAGES) - 1
DPI_TRAILER = [0x03, 0x01]
DEFAULT_TABLE = [400, 800, 1600, 2400, 3200, 6400, 12000]
LIGHT_MODES = ["off", "rainbow-flow", "breathe", "steady",
               "neon", "marquee", "rainbow-steady", "wave"]
LIGHT_HEAD = 0xFF                  # unknown, constant in every capture
LIGHT_TAIL = [0x40, 0x9E]          # unknown, constant in every capture
CONFIG = os.path.expanduser("~/.config/kreo/dpi.json")
COLORS_CONFIG = os.path.expanduser("~/.config/kreo/colors.json")
DEFAULT_COLORS = ["ff0000", "0000ff", "00ff00", "ff8000",
                  "00ffff", "ff00ff", "ffffff", "ffffff"]
SENSOR_CONFIG = os.path.expanduser("~/.config/kreo/sensor.json")
SENSOR_FLAGS = ["angle_snap", "motion_sync", "ripple"]   # byte order of cmd 0x08
LOD_MM = (1, 2)
SLEEP_TAIL = [0x01, 0x00]          # unknown, constant in every capture
SLEEP_MINUTES = (1, 2, 3, 5, 10, 15, 30)   # Kontrol's dropdown (1, 2, 15 verified)
DEFAULT_SENSOR = {"angle_snap": False, "motion_sync": True, "ripple": False,
                  "lod": 1, "sleep": 1}

# online:   byte 1. The dongle keeps reporting while the mouse is away
#           (on the cable, asleep, off) and then sends 00 with stale values.
# charging: byte 5. 01 seen on the cable while charging, 00 on the dongle.
# Bluetooth: one hidraw node carries mouse input AND config; the interval byte
#           reads 08 (125 Hz) and byte 8 is 31 (01 on the cable, meaning unknown).
#           Firmware quirk: every config write over BT comes back as GATT error
#           0x80 (so the kernel says EIO), yet the command IS applied and GET 06
#           flips from 06 00 to 06 01. Verified Dec 10 2026 with lighting changes.
#           So on BT we ignore that EIO and trust the ACK, like everywhere else.
Status = namedtuple("Status", "stage polling_hz battery light_mode online charging")


class KreoError(Exception): pass
class NotFound(KreoError): pass
class NoAck(KreoError): pass


def _declares_feature(desc, wanted):
    """True if a HID report descriptor declares feature report `wanted`."""
    rid, i = 0, 0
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
        elif kind == 0 and tag == 11 and rid == wanted:   # Feature
            return True
        i += 1 + size
    return False


def find_devices():
    """All Kreo config interfaces as [(path, mode)], cable first.
       The config interface is the one declaring feature report 0x06."""
    found = []
    for ue in sorted(glob.glob("/sys/class/hidraw/hidraw*/device/uevent")):
        with open(ue) as f:
            text = f.read()
        hid = next((l.split("=", 1)[1] for l in text.splitlines()
                    if l.startswith("HID_ID=")), "").upper().split(":")
        if len(hid) != 3 or hid[1] != VENDOR or hid[2] not in MODES:
            continue
        with open(os.path.join(os.path.dirname(ue), "report_descriptor"), "rb") as f:
            if _declares_feature(f.read(), REPORT_CMD):
                found.append(("/dev/" + ue.split("/")[4], MODES[hid[2]]))
    order = list(MODES.values())
    return sorted(found, key=lambda d: order.index(d[1]))


def find_config_hidraw():
    """Path of the preferred config interface: the cable if plugged in, else the dongle."""
    d = find_devices()
    return d[0][0] if d else None


def _load_json(path, length, default):
    try:
        with open(path) as f:
            v = json.load(f)
        if isinstance(v, list) and len(v) == length:
            return v
    except (OSError, ValueError):
        pass
    return list(default)


def _save_json(path, value):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(value, f)


def load_table():  return _load_json(CONFIG, 7, DEFAULT_TABLE)
def save_table(t): _save_json(CONFIG, t)
def load_colors():  return _load_json(COLORS_CONFIG, 8, DEFAULT_COLORS)
def save_colors(c): _save_json(COLORS_CONFIG, c)


def load_sensor():
    """Sensor settings can't be read back from the mouse, so we remember them."""
    s = dict(DEFAULT_SENSOR)
    try:
        with open(SENSOR_CONFIG) as f:
            v = json.load(f)
        if isinstance(v, dict):
            s.update({k: v[k] for k in DEFAULT_SENSOR if k in v})
    except (OSError, ValueError):
        pass
    return s


def save_sensor(s): _save_json(SENSOR_CONFIG, s)


def _ioc(nr, size):
    return (3 << 30) | (size << 16) | (ord('H') << 8) | nr


def _enc_dpi(dpi):
    v = dpi // 100 - 1
    return [v & 0xFF, (v >> 8) & 0xFF]


def _dpi_payload(stage_idx, table):
    p = [stage_idx, STAGE_MASK]
    for d in table:
        p += _enc_dpi(d)
    return p + DPI_TRAILER


class KreoMouse:
    """Usage:
        with KreoMouse() as m:
            m.set_stage(4)
            m.set_light("wave", 2, 1, reverse=True)
            print(m.read_status(timeout=5))
    """

    def __init__(self, path=None, verbose=False):
        devices = find_devices()
        if path is None and devices:
            path = devices[0][0]
        if not path:
            raise NotFound("Kreo mouse not found. Plug in the dongle or the cable, or connect it over Bluetooth.")
        self.path = path
        self.mode = dict(devices).get(path, "unknown")
        try:
            self.fd = os.open(self.path, os.O_RDWR)
        except PermissionError:
            raise KreoError(f"No permission for {self.path} ({self.mode}). "
                            "Is the udev rule installed? (run install.sh, then replug)")
        self.verbose = verbose
        self._seq = int(time.time() * 10) & 0xFF

    def close(self):
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    # ---------- low level ----------
    def _set_feature(self, pkt):
        fcntl.ioctl(self.fd, _ioc(0x06, len(pkt)), bytearray(pkt), True)

    def _get_feature(self, rid, size):
        buf = bytearray(size + 1)
        buf[0] = rid
        n = fcntl.ioctl(self.fd, _ioc(0x07, len(buf)), buf, True)
        return bytes(buf[:n])

    def _build(self, cmd, payload, pad, flag):
        while True:
            self._seq = (self._seq + 1) & 0xFF
            pkt = bytearray([pad] * 32)
            pkt[0:5] = bytes([REPORT_CMD, cmd, self._seq,
                              len(payload) if flag is None else flag, 0])
            pkt[5:5 + len(payload)] = bytes(payload)
            csum = sum(pkt) & 0xFF
            if csum != 0:                  # firmware NACKs checksum 00
                pkt[4] = csum
                return bytes(pkt)

    def _send(self, cmd, payload, pad=0x00, length=None, tries=3):
        for _ in range(tries):
            pkt = self._build(cmd, payload, pad, length)
            try:
                self._set_feature(pkt)
            except OSError as e:
                if not (self.mode == "bluetooth" and e.errno == errno.EIO):
                    raise              # a real error (unplugged, no permission...)
                # BT firmware quirk (see top): the GET 06 ACK below decides
            time.sleep(0.05)
            ack = self._get_feature(REPORT_CMD, 31)
            if self.verbose:
                print("sent:", " ".join(f"{b:02x}" for b in pkt[:12]),
                      "... | ack:", " ".join(f"{b:02x}" for b in ack[:2]))
            if len(ack) > 1 and ack[1] == 0x01:
                return
            time.sleep(0.2)                # give a sleepy mouse a moment
        raise NoAck("No ACK from the mouse (asleep? wiggle it and retry)")

    # ---------- high level ----------
    def info(self):
        """Firmware/ID string, e.g. '1010'."""
        return self._get_feature(REPORT_INFO, 31)[1:5].decode("ascii", "replace")

    def set_polling(self, hz):
        if hz not in POLL_INTERVAL:
            raise ValueError(f"polling must be one of {sorted(POLL_INTERVAL)}")
        self._send(CMD_POLLING, [POLL_INTERVAL[hz]])

    def apply_stage(self, stage, table):
        """Kontrol's two frames: flag 02 then flag 12, same buffer."""
        if not 1 <= stage <= NUM_STAGES:
            raise ValueError(f"stage must be 1-{NUM_STAGES}")
        full = _dpi_payload(stage - 1, table)
        self._send(CMD_DPI, full, pad=0xFF, length=0x02)
        time.sleep(0.05)
        self._send(CMD_DPI, full, pad=0xFF, length=0x12)

    def set_stage(self, stage):
        self.apply_stage(stage, load_table())

    def set_dpi(self, stage, dpi):
        if not (100 <= dpi <= 12000 and dpi % 100 == 0):
            raise ValueError("dpi must be 100-12000 in steps of 100")
        t = load_table()
        t[stage - 1] = dpi
        self.apply_stage(stage, t)
        save_table(t)

    def set_light(self, mode, brightness=4, speed=3, reverse=False):
        """Brightness only affects steady / rainbow-steady,
           speed affects the animated modes, direction only rainbow-flow."""
        if isinstance(mode, str):
            if mode not in LIGHT_MODES:
                raise ValueError(f"mode must be one of {', '.join(LIGHT_MODES)}")
            mode = LIGHT_MODES.index(mode)
        if not (1 <= brightness <= 4 and 1 <= speed <= 3):
            raise ValueError("brightness 1-4, speed 1-3")
        payload = [LIGHT_HEAD, mode, (brightness << 4) | speed,
                   1 if reverse else 0] + LIGHT_TAIL
        self._send(CMD_LIGHT, payload, pad=0xFF, length=0x01)

    def set_stage_color(self, stage, hexcolor):
        """cmd 0x03: 8 x RGB (one per stage) + FF FF FF, single frame."""
        hexcolor = hexcolor.lstrip("#").lower()
        if len(hexcolor) != 6 or any(ch not in "0123456789abcdef" for ch in hexcolor):
            raise ValueError("colour must be hex, like ff8000")
        if not 1 <= stage <= NUM_STAGES:
            raise ValueError(f"stage must be 1-{NUM_STAGES}")
        c = load_colors()
        c[stage - 1] = hexcolor
        payload = []
        for h in c:
            payload += list(bytes.fromhex(h))
        payload += [0xFF] * 3
        self._send(CMD_COLORS, payload, pad=0xFF, length=0x01)
        save_colors(c)

    def set_sensor(self, angle_snap=None, motion_sync=None, ripple=None):
        """cmd 0x08: [angle snap][motion sync][ripple], 00/01 each.
           The mouse always gets all three, so unchanged ones come from sensor.json."""
        s = load_sensor()
        for key, val in (("angle_snap", angle_snap), ("motion_sync", motion_sync),
                         ("ripple", ripple)):
            if val is not None:
                s[key] = bool(val)
        payload = [1 if s[k] else 0 for k in SENSOR_FLAGS]
        self._send(CMD_SENSOR, payload, pad=0xFF, length=0x01)
        save_sensor(s)

    def set_lod(self, mm):
        """cmd 0x05: lift-off distance, 01 = 1mm, 02 = 2mm."""
        if mm not in LOD_MM:
            raise ValueError("lift-off distance must be 1 or 2 (mm)")
        self._send(CMD_LOD, [mm], pad=0xFF, length=0x01)
        s = load_sensor()
        s["lod"] = mm
        save_sensor(s)

    def set_sleep(self, minutes):
        """cmd 0x07: [minutes][01][00]."""
        if minutes not in SLEEP_MINUTES:
            raise ValueError(f"sleep must be one of {', '.join(map(str, SLEEP_MINUTES))} (minutes)")
        self._send(CMD_SLEEP, [minutes] + SLEEP_TAIL, pad=0xFF, length=0x01)
        s = load_sensor()
        s["sleep"] = minutes
        save_sensor(s)

    @staticmethod
    def _parse_status(pkt):
        if len(pkt) < 7 or pkt[0] != REPORT_STATUS:
            return None
        iv, lm = pkt[3], pkt[6]
        return Status(stage=pkt[2] + 1,
                      polling_hz=1000 // iv if iv else 0,
                      battery=pkt[4],
                      light_mode=LIGHT_MODES[lm] if lm < len(LIGHT_MODES) else lm,
                      online=pkt[1] == 0x01,
                      charging=pkt[5] == 0x01)

    def query_status(self):
        """Ask for the status report instead of waiting for one (HIDIOCGINPUT).
           Only tried on Bluetooth, where the mouse otherwise stays silent until a
           button press. Returns a Status, or None if the mouse/kernel won't say."""
        if self.mode != "bluetooth":
            return None
        buf = bytearray(32)
        buf[0] = REPORT_STATUS
        try:
            n = fcntl.ioctl(self.fd, _ioc(0x0A, len(buf)), buf, True)   # HIDIOCGINPUT
        except OSError:
            return None
        s = self._parse_status(bytes(buf[:n] if n else buf))
        # Over BLE the characteristic can read back as zeros (04 00 00 ...) until
        # the mouse has sent a real report; that would look like "offline".
        # A real BT report always says online=01 with a non-zero interval.
        if s is None or not s.online or not s.polling_hz:
            return None
        return s

    def read_status(self, timeout=None):
        """Wait for the next status report from the mouse.
           (On Bluetooth the same node also carries mouse movement; those
           packets are skipped.)
           Returns Status(stage 1-6, polling_hz, battery %, light_mode,
           online, charging), or None on timeout."""
        end = None if timeout is None else time.time() + timeout
        while True:
            left = None if end is None else max(0.0, end - time.time())
            ready, _, _ = select.select([self.fd], [], [], left)
            if not ready:
                return None
            s = self._parse_status(os.read(self.fd, 64))
            if s:
                return s
