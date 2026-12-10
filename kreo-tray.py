#!/usr/bin/env python3
"""kreo-tray v0.6.2 - KDE tray app for the Kreo Hawk Pro (kreolib + PySide6)
   v0.3: hotplug. Starts without the dongle, survives unplug/replug.
   v0.4: Sensor menu (angle snap, motion sync, ripple, lift-off distance, sleep).
   v0.4.1: changes made with the kreo CLI show up in the tray too: the saved
           settings files are checked every second and the menus refresh
           when one changes (KDE's tray menu doesn't reliably say when it opens).
   v0.4.2: CLI sensor and colour changes also pop up a notification. (DPI,
           polling and lighting already do, via the mouse's status report.)
   v0.5:   USB cable support. The cable always wins over the dongle: plug it in
           and the tray switches to it (and back when you unplug it). Charging
           shows an animated battery badge and a notification. When the dongle
           can't reach the mouse, the icon greys out.
   v0.6:   Bluetooth support. Preference: cable > Bluetooth > dongle (the BT
           device only exists while the mouse is really connected over BT).
   v0.6.1: On Bluetooth the mouse only talks when a button is pressed, so the
           tray asks for its status right after connecting (menus filled at
           once), and the first report after connecting now notifies too.
   v0.6.2: Single instance. Launching it again (app menu, autostart, terminal)
           no longer starts a hidden second copy: the new launch rings the
           running tray, which says "already running", and exits."""
import os, sys, threading, time
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
from PySide6.QtCore import QObject, Signal, QTimer, QPointF, Qt
from PySide6.QtGui import (QIcon, QAction, QActionGroup, QColor, QPixmap, QPainter,
                           QPen, QPolygonF)
from PySide6.QtWidgets import QApplication, QSystemTrayIcon, QMenu, QColorDialog
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from kreolib import (KreoMouse, KreoError, LIGHT_MODES, NUM_STAGES, find_devices,
                     POLL_INTERVAL, LOD_MM, SLEEP_MINUTES, CONFIG, COLORS_CONFIG,
                     SENSOR_CONFIG, load_table, load_colors, load_sensor)

SENSOR_LABELS = [("angle_snap", "Angle snap"), ("motion_sync", "Motion sync"),
                 ("ripple", "Ripple control")]

LOW_BATTERY = 20
RETRY_SECONDS = 2
ACCENT = "#7b83ff"                   # moonlight periwinkle
MODE_LABELS = {"wired": "Wired (USB cable)", "2.4GHz": "2.4GHz dongle",
               "bluetooth": "Bluetooth"}
SWITCH_TEXT = {"wired": "Switched to the cable; the dongle is ignored while it's plugged in",
               "bluetooth": "Connected over Bluetooth",
               "2.4GHz": "Back on the dongle"}


class SwitchDevice(Exception):
    """A better connection appeared (the cable was plugged in)."""


def best_path():
    """Cable, then Bluetooth, then dongle: the first config interface we may open."""
    for path, mode in find_devices():
        if os.access(path, os.R_OK | os.W_OK):
            return path
    return None


def charging_frames(base):
    """Mouse icon + a battery badge filling up, in five frames."""
    frames = []
    for level in (0.2, 0.4, 0.6, 0.8, 1.0):
        pix = base.pixmap(64, 64)
        if pix.isNull():
            pix = QPixmap(64, 64)
            pix.fill(Qt.transparent)
        pix = pix.copy()
        p = QPainter(pix)
        p.setRenderHint(QPainter.Antialiasing)
        x, y, w, h = 26, 38, 32, 20
        p.setPen(QPen(QColor("white"), 2))
        p.setBrush(QColor(0, 0, 0, 190))
        p.drawRoundedRect(x, y, w, h, 4, 4)
        p.fillRect(x + w + 1, y + 6, 3, h - 12, QColor("white"))
        p.fillRect(x + 3, y + 3, int((w - 6) * level), h - 6, QColor(ACCENT))
        bolt = QPolygonF([QPointF(x + w * 0.58, y + 1), QPointF(x + w * 0.32, y + h * 0.56),
                          QPointF(x + w * 0.49, y + h * 0.56), QPointF(x + w * 0.40, y + h - 1),
                          QPointF(x + w * 0.70, y + h * 0.42), QPointF(x + w * 0.53, y + h * 0.42)])
        p.setPen(QPen(QColor(0, 0, 0, 200), 1))
        p.setBrush(QColor("#ffd54a"))
        p.drawPolygon(bolt)
        p.end()
        frames.append(QIcon(pix))
    return frames


def swatch(hexcolor):
    pix = QPixmap(16, 16)
    pix.fill(QColor("#" + hexcolor))
    return QIcon(pix)


class Bridge(QObject):
    status = Signal(object)          # Status from the worker thread
    connected = Signal(str, str)     # device path, mode
    disconnected = Signal()


class KreoTray:
    def __init__(self, app):
        self.app = app
        self.m = None
        self.lock = threading.Lock()
        self.running = True
        self.last = None
        self.ever_connected = False
        self.mode = None                   # "wired" / "bluetooth" / "2.4GHz" while connected
        self.last_mode = None
        self.charging = None
        self.away = False                  # dongle says the mouse isn't there
        self.fresh = False                 # no report shown yet since connecting

        base = QIcon.fromTheme("input-mouse")
        self.icon_on = base
        self.icon_off = QIcon(base.pixmap(64, 64, QIcon.Mode.Disabled))
        self.frames = charging_frames(base)
        self.frame = 0
        self.anim = QTimer()
        self.anim.timeout.connect(self.next_frame)
        self.tray = QSystemTrayIcon(self.icon_off)
        self.tray.setToolTip("Kreo Hawk Pro\nWaiting for the mouse (dongle, cable or Bluetooth)…")

        menu = QMenu()
        t = load_table()
        self.stage_acts = self.group(menu, "DPI stage",
            [(i, f"Stage {i}: {t[i - 1]} DPI") for i in range(1, NUM_STAGES + 1)],
            lambda k: self.do("set_stage", k))
        self.poll_acts = self.group(menu, "Polling rate",
            [(hz, f"{hz} Hz") for hz in sorted(POLL_INTERVAL)],
            lambda k: self.do("set_polling", k))
        self.light_acts = self.group(menu, "Lighting",
            [(name, name.replace("-", " ").title()) for name in LIGHT_MODES],
            lambda k: self.do("set_light", k))

        colour_menu = menu.addMenu("Stage colours")
        self.colour_acts = {}
        for i in range(1, NUM_STAGES + 1):
            a = QAction(f"Stage {i}…", colour_menu)
            a.triggered.connect(lambda checked=False, s=i: self.pick_colour(s))
            colour_menu.addAction(a)
            self.colour_acts[i] = a
        self.refresh_colours()

        sensor_menu = menu.addMenu("Sensor")
        self.sensor_acts = {}
        for key, label in SENSOR_LABELS:
            a = QAction(label, sensor_menu, checkable=True)
            a.triggered.connect(lambda checked, k=key: self.toggle_sensor(k, checked))
            sensor_menu.addAction(a)
            self.sensor_acts[key] = a
        sensor_menu.addSeparator()
        self.lod_acts = self.group(sensor_menu, "Lift-off distance",
            [(mm, f"{mm} mm") for mm in LOD_MM],
            lambda k: self.sensor_do("set_lod", k))
        self.sleep_acts = self.group(sensor_menu, "Sleep timer",
            [(mins, f"{mins} min") for mins in SLEEP_MINUTES],
            lambda k: self.sensor_do("set_sleep", k))
        self.refresh_sensor()

        menu.addSeparator()
        menu.addAction("Quit", self.quit)
        menu.aboutToShow.connect(self.refresh_all)
        self.menu = menu                   # keep a reference alive
        self.stamps = self.config_stamps()
        self.watch = QTimer()
        self.watch.timeout.connect(self.check_configs)
        self.watch.start(1000)
        self.tray.setContextMenu(menu)
        self.tray.show()

        self.bridge = Bridge()
        self.bridge.status.connect(self.on_status)
        self.bridge.connected.connect(self.on_connected)
        self.bridge.disconnected.connect(self.on_disconnected)
        threading.Thread(target=self.worker, daemon=True).start()

    # ---------- menus ----------
    def group(self, menu, title, items, handler):
        sub = menu.addMenu(title)
        grp = QActionGroup(sub)
        grp.setExclusive(True)
        acts = {}
        for key, label in items:
            a = QAction(label, sub, checkable=True)
            a.triggered.connect(lambda checked=False, k=key: handler(k))
            grp.addAction(a)
            sub.addAction(a)
            acts[key] = a
        return acts

    def refresh_colours(self):
        c = load_colors()
        for i in range(1, NUM_STAGES + 1):
            icon = swatch(c[i - 1])
            self.colour_acts[i].setIcon(icon)
            self.colour_acts[i].setText(f"Stage {i}: #{c[i - 1]}")
            self.stage_acts[i].setIcon(icon)

    def pick_colour(self, stage):
        current = QColor("#" + load_colors()[stage - 1])
        chosen = QColorDialog.getColor(current, None, f"Kreo: stage {stage} colour")
        if chosen.isValid():
            hexcolor = chosen.name()[1:]
            if self.do("set_stage_color", stage, hexcolor):
                self.stamps = self.config_stamps()   # our own change: no echo
                self.refresh_colours()
                self.notify(f"Stage {stage} colour", f"#{hexcolor}")

    @staticmethod
    def config_stamps():
        stamps = []
        for path in (CONFIG, COLORS_CONFIG, SENSOR_CONFIG):
            try:
                stamps.append(os.stat(path).st_mtime_ns)
            except OSError:
                stamps.append(None)
        return stamps

    def check_configs(self):
        """Someone else (the kreo CLI) saved new settings: refresh and tell."""
        stamps = self.config_stamps()
        if stamps == self.stamps:
            return
        old, self.stamps = self.stamps, stamps
        self.refresh_all()
        if stamps[1] != old[1]:
            self.notify("Kreo stage colours", "Updated from the command line")
        if stamps[2] != old[2]:
            self.notify_sensor()

    def refresh_all(self):
        """The CLI can change dpi.json / colors.json / sensor.json behind our back."""
        t = load_table()
        for i in range(1, NUM_STAGES + 1):
            self.stage_acts[i].setText(f"Stage {i}: {t[i - 1]} DPI")
        self.refresh_colours()
        self.refresh_sensor()

    def refresh_sensor(self):
        """Menu checks always mirror sensor.json, which only changes on an ACK."""
        s = load_sensor()
        for key, a in self.sensor_acts.items():
            a.setChecked(bool(s[key]))
        for acts, key in ((self.lod_acts, s["lod"]), (self.sleep_acts, s["sleep"])):
            if key in acts:
                acts[key].setChecked(True)

    def toggle_sensor(self, key, checked):
        self.sensor_do("set_sensor", **{key: checked})

    def sensor_do(self, method, *args, **kwargs):
        if self.do(method, *args, **kwargs):
            self.stamps = self.config_stamps()       # our own change: no echo
            self.notify_sensor()
        self.refresh_sensor()              # undo the tick if the mouse said no

    def notify_sensor(self):
        s = load_sensor()
        onoff = lambda v: "on" if v else "off"
        self.notify("Kreo sensor",
                    f"Snap {onoff(s['angle_snap'])} · Sync {onoff(s['motion_sync'])} · "
                    f"Ripple {onoff(s['ripple'])}\nLOD {s['lod']} mm · Sleep {s['sleep']} min")

    def do(self, method, *args, **kwargs):
        with self.lock:
            m = self.m
        if m is None:
            self.notify("Kreo", "Mouse not connected: plug in the dongle or the cable, or use Bluetooth",
                        QSystemTrayIcon.Warning)
            return False
        try:
            getattr(m, method)(*args, **kwargs)
            return True
        except (KreoError, ValueError, OSError) as e:
            self.notify("Kreo", str(e), QSystemTrayIcon.Warning)
            return False

    def notify(self, title, body, icon=QSystemTrayIcon.Information):
        self.tray.showMessage(title, body, icon, 3000)

    # ---------- background worker: connect, listen, switch, reconnect ----------
    def worker(self):
        while self.running:
            path = best_path()
            try:
                m = KreoMouse(path) if path else None
            except KreoError:
                m = None
            if m is None:                  # nothing plugged in / no permission yet
                time.sleep(RETRY_SECONDS)
                continue
            with self.lock:
                self.m = m
            self.bridge.connected.emit(m.path, m.mode)
            first = m.query_status()       # BT only: don't wait for a button press
            if first:
                self.bridge.status.emit((first, True))
            try:
                next_check = time.time() + RETRY_SECONDS
                while self.running:
                    s = m.read_status(timeout=RETRY_SECONDS)
                    if s:
                        self.bridge.status.emit((s, False))
                    elif not os.path.exists(m.path):
                        raise OSError("device node vanished")
                    if time.time() >= next_check:
                        next_check = time.time() + RETRY_SECONDS
                        best = best_path()
                        if best and best != m.path:
                            raise SwitchDevice()
            except (OSError, SwitchDevice):
                pass                       # unplugged, or a better connection showed up
            with self.lock:
                self.m = None
            try:
                m.close()
            except OSError:
                pass
            if not self.running:
                break
            if best_path():                # another connection is ready: switch quietly
                time.sleep(0.3)
            else:
                self.bridge.disconnected.emit()
                time.sleep(RETRY_SECONDS)

    # ---------- charging animation ----------
    def next_frame(self):
        self.frame = (self.frame + 1) % len(self.frames)
        self.tray.setIcon(self.frames[self.frame])

    def set_charging(self, on):
        if on and not self.anim.isActive():
            self.frame = 0
            self.tray.setIcon(self.frames[0])
            self.anim.start(450)
        elif not on and self.anim.isActive():
            self.anim.stop()
            self.tray.setIcon(self.icon_off if self.away else self.icon_on)

    # ---------- GUI-thread handlers ----------
    def on_connected(self, path, mode):
        self.mode = mode
        self.away = False
        self.charging = None
        self.set_charging(False)
        self.tray.setIcon(self.icon_on)
        self.tray.setToolTip(f"Kreo Hawk Pro · {MODE_LABELS.get(mode, mode)}\n"
                             "Connected: press the DPI button for status")
        if self.ever_connected and mode != self.last_mode:
            self.notify(f"Kreo: {MODE_LABELS.get(mode, mode)}", SWITCH_TEXT.get(mode, ""))
        elif self.ever_connected:
            self.notify("Kreo reconnected", MODE_LABELS.get(mode, mode))
        self.ever_connected = True
        self.last_mode = mode
        self.last = None
        self.fresh = True

    def on_disconnected(self):
        self.mode = None
        self.charging = None
        self.set_charging(False)
        self.tray.setIcon(self.icon_off)
        self.tray.setToolTip("Kreo Hawk Pro\nDisconnected: plug in the dongle or the cable, or use Bluetooth")
        self.notify("Kreo disconnected", "Dongle, cable or Bluetooth: I'll reconnect automatically",
                    QSystemTrayIcon.Warning)
        self.last = None

    def on_status(self, item):
        s, queried = item                  # queried: we asked, nobody pressed anything
        if s == self.last:
            return
        label = MODE_LABELS.get(self.mode, self.mode or "?")
        if not s.online:                   # the dongle is talking, the mouse isn't
            if not self.away:
                self.away = True
                self.set_charging(False)
                self.tray.setIcon(self.icon_off)
                self.tray.setToolTip(f"Kreo Hawk Pro · {label}\n"
                                     "Mouse not reachable (asleep, switched off or out of range)")
            self.last = None               # don't compare against stale values
            return
        if self.away:
            self.away = False
            if not self.anim.isActive():
                self.tray.setIcon(self.icon_on)

        dpi = load_table()[s.stage - 1] if 1 <= s.stage <= NUM_STAGES else "?"
        self.tray.setToolTip(f"Kreo Hawk Pro · {label}\n{dpi} DPI (stage {s.stage}) · {s.polling_hz} Hz\n"
                             f"Battery {s.battery}%{' · charging ⚡' if s.charging else ''}"
                             f" · Light: {s.light_mode}")
        for acts, key in ((self.stage_acts, s.stage), (self.poll_acts, s.polling_hz),
                          (self.light_acts, s.light_mode)):
            if key in acts:
                acts[key].setChecked(True)

        if s.charging != self.charging:
            self.set_charging(s.charging)
            if s.charging:
                self.notify("Kreo charging ⚡",
                            f"{label} · Battery {s.battery}% · {dpi} DPI · {s.polling_hz} Hz")
            elif self.charging:            # was charging, now isn't
                self.notify("Kreo fully charged" if s.battery >= 100 else "Kreo charging stopped",
                            f"{label} · Battery {s.battery}%")
            self.charging = s.charging

        if not self.last and self.fresh and not queried and self.mode == "bluetooth":
            # BT only reports on a button press, so this first one was the user
            self.notify(f"{dpi} DPI (stage {s.stage})", f"Battery {s.battery}%")
        self.fresh = False
        if self.last:
            if s.stage != self.last.stage:
                self.notify(f"{dpi} DPI (stage {s.stage})", f"Battery {s.battery}%")
            elif s.polling_hz != self.last.polling_hz:
                self.notify(f"Polling {s.polling_hz} Hz", f"Battery {s.battery}%")
            elif s.light_mode != self.last.light_mode:
                self.notify(f"Light: {s.light_mode}", f"Battery {s.battery}%")
            if not s.charging and self.last.battery > LOW_BATTERY >= s.battery:
                self.notify("Kreo battery low", f"{s.battery}%: time to charge",
                            QSystemTrayIcon.Warning)
        self.last = s

    def quit(self):
        self.running = False
        self.anim.stop()
        with self.lock:
            m, self.m = self.m, None
        if m:
            try:
                m.close()
            except OSError:
                pass
        self.tray.hide()
        self.app.quit()


INSTANCE_NAME = f"kreo-tray-{os.getuid()}"   # one tray per user


def already_running():
    """Ring the running tray's doorbell. True if somebody answered."""
    sock = QLocalSocket()
    sock.connectToServer(INSTANCE_NAME)
    if not sock.waitForConnected(500):
        return False
    sock.write(b"show")
    sock.flush()
    sock.waitForBytesWritten(500)
    sock.disconnectFromServer()
    return True


def main():
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    if already_running():
        print("kreo-tray is already running (look for the mouse icon in the system tray)")
        return
    QLocalServer.removeServer(INSTANCE_NAME)   # clear a leftover from a crash
    server = QLocalServer()
    server.listen(INSTANCE_NAME)
    tray = KreoTray(app)

    def on_doorbell():
        conn = server.nextPendingConnection()
        if conn:
            conn.disconnectFromServer()
            conn.deleteLater()
        tray.notify("Kreo is already running",
                    "Right-click the mouse icon in the system tray")

    server.newConnection.connect(on_doorbell)
    KreoTray.instance, KreoTray.server = tray, server   # keep both alive
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
