import fcntl, os

DEV = "/dev/hidraw1"   # Kreo settings interface

def get_feature(fd, report_id, size):
    buf = bytearray(size + 1)
    buf[0] = report_id
    # HIDIOCGFEATURE(len) = _IOC(READ|WRITE, 'H', 0x07, len)
    req = (3 << 30) | (len(buf) << 16) | (ord('H') << 8) | 0x07
    n = fcntl.ioctl(fd, req, buf, True)
    return bytes(buf[:n])

fd = os.open(DEV, os.O_RDWR)
for rid, size in [(0x05, 31), (0x06, 31), (0xBC, 7)]:
    try:
        data = get_feature(fd, rid, size)
        print(f"Report 0x{rid:02X}:", data.hex(" "))
    except OSError as e:
        print(f"Report 0x{rid:02X}: error -> {e}")
os.close(fd)
