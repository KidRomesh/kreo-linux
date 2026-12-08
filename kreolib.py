"""kreolib - control library for the Kreo Hawk Pro (2.4GHz dongle)
   protocol: 'yuandaxin' V3, feature report 0x06
   packet:   [06][cmd][seq][len][checksum][payload...] padded to 32 bytes
   checksum: sum of every byte except the checksum itself, & 0xFF
   rule:     the firmware parses the WHOLE buffer, ignoring len. Never pad with zeros.
"""
import fcntl, glob, json, os, select, time
from collections import namedtuple

VID_PID = "000004F3:0000026F"
CONFIG_DESC_SIZE = 131
REPORT_CMD, REPORT_STATUS, REPORT_INFO = 0x06, 0x04, 0x05
CMD_DPI, CMD_POLLING, CMD_LIGHT = 0x02, 0x04, 0x06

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

Status = namedtuple("Status", "stage polling_hz battery light_mode")


class KreoError(Exception): pass
class NotFound(KreoError): pass
class NoAck(KreoError): pass


def find_config_hidraw():
    """Find the dongle's config interface (the one with the 131-byte descriptor)."""
    for ue in sorted(glob.glob("/sys/class/hidraw/hidraw*/device/uevent")):
        with open(ue) as f:
            if VID_PID not in f.read():
                continue
        base = os.path.dirname(ue)
        with open(os.path.join(base, "report_descriptor"), "rb") as f:
            if len(f.read()) == CONFIG_DESC_SIZE:
                return "/dev/" + ue.split("/")[4]
    return None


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
        self.path = path or find_config_hidraw()
        if not self.path:
            raise NotFound("Kreo dongle not found. Is it plugged in?")
        try:
            self.fd = os.open(self.path, os.O_RDWR)
        except PermissionError:
            raise KreoError(f"No permission for {self.path}. "
                            "Is the udev rule installed? (replug the dongle)")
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

    def _build(self, cmd, payload, pad, length):
        while True:
            self._seq = (self._seq + 1) & 0xFF
            pkt = bytearray([pad] * 32)
            pkt[0:5] = bytes([REPORT_CMD, cmd, self._seq,
                              len(payload) if length is None else length, 0])
            pkt[5:5 + len(payload)] = bytes(payload)
            csum = sum(pkt) & 0xFF
            if csum != 0:                  # firmware NACKs checksum 00
                pkt[4] = csum
                return bytes(pkt)

    def _send(self, cmd, payload, pad=0x00, length=None, tries=3):
        for _ in range(tries):
            pkt = self._build(cmd, payload, pad, length)
            self._set_feature(pkt)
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
        """Kontrol's two-step: short (len=2, full table in buffer) + full."""
        if not 1 <= stage <= NUM_STAGES:
            raise ValueError(f"stage must be 1-{NUM_STAGES}")
        full = _dpi_payload(stage - 1, table)
        self._send(CMD_DPI, full, pad=0xFF, length=2)
        time.sleep(0.05)
        self._send(CMD_DPI, full, pad=0xFF)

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
        if isinstance(mode, str):
            if mode not in LIGHT_MODES:
                raise ValueError(f"mode must be one of {', '.join(LIGHT_MODES)}")
            mode = LIGHT_MODES.index(mode)
        if not (1 <= brightness <= 4 and 1 <= speed <= 3):
            raise ValueError("brightness 1-4, speed 1-3")
        payload = [LIGHT_HEAD, mode, (brightness << 4) | speed,
                   1 if reverse else 0] + LIGHT_TAIL
        self._send(CMD_LIGHT, payload, pad=0xFF, length=1)

    def read_status(self, timeout=None):
        """Wait for the next status report from the mouse.
           Returns Status(stage 1-6, polling_hz, battery %, light_mode),
           or None on timeout."""
        end = None if timeout is None else time.time() + timeout
        while True:
            left = None if end is None else max(0.0, end - time.time())
            ready, _, _ = select.select([self.fd], [], [], left)
            if not ready:
                return None
            pkt = os.read(self.fd, 64)
            if len(pkt) >= 7 and pkt[0] == REPORT_STATUS:
                iv, lm = pkt[3], pkt[6]
                return Status(stage=pkt[2] + 1,
                              polling_hz=1000 // iv if iv else 0,
                              battery=pkt[4],
                              light_mode=LIGHT_MODES[lm] if lm < len(LIGHT_MODES) else lm)
