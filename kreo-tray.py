#!/usr/bin/env python3
"""kreo-tray v0.4 - KDE tray app for the Kreo Hawk Pro (kreolib + PySide6)
   v0.3: hotplug. Starts without the dongle, survives unplug/replug.
   v0.4: Sensor menu (angle snap, motion sync, ripple, lift-off distance, sleep).
   v0.4.1: changes made with the kreo CLI show up in the tray too: the saved
           settings files are checked every second and the menus refresh
           when one changes (KDE's tray menu doesn't reliably say when it opens).
   v0.4.2: CLI sensor and colour changes also pop up a notification. (DPI,
           polling and lighting already do, via the mouse's status report.)"""
import os, sys, threading, time
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
from PySide6.QtCore import QObject, Signal, QTimer
from PySide6.QtGui import QIcon, QAction, QActionGroup, QColor, QPixmap
from PySide6.QtWidgets import QApplication, QSystemTrayIcon, QMenu, QColorDialog
from kreolib import (KreoMouse, KreoError, LIGHT_MODES, NUM_STAGES,
                     POLL_INTERVAL, LOD_MM, SLEEP_MINUTES, CONFIG, COLORS_CONFIG,
                     SENSOR_CONFIG, load_table, load_colors, load_sensor)

SENSOR_LABELS = [("angle_snap", "Angle snap"), ("motion_sync", "Motion sync"),
                 ("ripple", "Ripple control")]

LOW_BATTERY = 20
RETRY_SECONDS = 2


def swatch(hexcolor):
    pix = QPixmap(16, 16)
    pix.fill(QColor("#" + hexcolor))
    return QIcon(pix)


class Bridge(QObject):
    status = Signal(object)          # Status from the worker thread
    connected = Signal(str)          # device path
    disconnected = Signal()


class KreoTray:
    def __init__(self, app):
        self.app = app
        self.m = None
        self.lock = threading.Lock()
        self.running = True
        self.last = None
        self.ever_connected = False

        base = QIcon.fromTheme("input-mouse")
        self.icon_on = base
        self.icon_off = QIcon(base.pixmap(64, 64, QIcon.Mode.Disabled))
        self.tray = QSystemTrayIcon(self.icon_off)
        self.tray.setToolTip("Kreo Hawk Pro\nWaiting for dongle…")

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
            self.notify("Kreo", "Mouse not connected: plug in the dongle",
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

    # ---------- background worker: connect, listen, reconnect ----------
    def worker(self):
        while self.running:
            try:
                m = KreoMouse()
            except KreoError:              # not plugged in / no permission yet
                time.sleep(RETRY_SECONDS)
                continue
            with self.lock:
                self.m = m
            self.bridge.connected.emit(m.path)
            try:
                while self.running:
                    s = m.read_status(timeout=RETRY_SECONDS)
                    if s:
                        self.bridge.status.emit(s)
                    elif not os.path.exists(m.path):
                        raise OSError("device node vanished")
            except OSError:
                pass                       # unplugged
            with self.lock:
                self.m = None
            try:
                m.close()
            except OSError:
                pass
            if self.running:
                self.bridge.disconnected.emit()
                time.sleep(RETRY_SECONDS)

    # ---------- GUI-thread handlers ----------
    def on_connected(self, path):
        self.tray.setIcon(self.icon_on)
        self.tray.setToolTip("Kreo Hawk Pro\nConnected: press the DPI button for status")
        if self.ever_connected:
            self.notify("Kreo reconnected", path)
        self.ever_connected = True
        self.last = None

    def on_disconnected(self):
        self.tray.setIcon(self.icon_off)
        self.tray.setToolTip("Kreo Hawk Pro\nDongle disconnected: waiting…")
        self.notify("Kreo dongle disconnected", "Plug it back in; I'll reconnect automatically",
                    QSystemTrayIcon.Warning)
        self.last = None

    def on_status(self, s):
        if s == self.last:
            return
        dpi = load_table()[s.stage - 1] if 1 <= s.stage <= NUM_STAGES else "?"
        self.tray.setToolTip(f"Kreo Hawk Pro\n{dpi} DPI (stage {s.stage}) · {s.polling_hz} Hz\n"
                             f"Battery {s.battery}% · Light: {s.light_mode}")
        for acts, key in ((self.stage_acts, s.stage), (self.poll_acts, s.polling_hz),
                          (self.light_acts, s.light_mode)):
            if key in acts:
                acts[key].setChecked(True)
        if self.last:
            if s.stage != self.last.stage:
                self.notify(f"{dpi} DPI (stage {s.stage})", f"Battery {s.battery}%")
            elif s.polling_hz != self.last.polling_hz:
                self.notify(f"Polling {s.polling_hz} Hz", f"Battery {s.battery}%")
            elif s.light_mode != self.last.light_mode:
                self.notify(f"Light: {s.light_mode}", f"Battery {s.battery}%")
            if self.last.battery > LOW_BATTERY >= s.battery:
                self.notify("Kreo battery low", f"{s.battery}%: time to charge",
                            QSystemTrayIcon.Warning)
        self.last = s

    def quit(self):
        self.running = False
        with self.lock:
            m, self.m = self.m, None
        if m:
            try:
                m.close()
            except OSError:
                pass
        self.tray.hide()
        self.app.quit()


def main():
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    KreoTray.instance = KreoTray(app)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
