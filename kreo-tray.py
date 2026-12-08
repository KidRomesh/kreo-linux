#!/usr/bin/env python3
"""kreo-tray v0.2 - KDE tray app for the Kreo Hawk Pro (kreolib + PySide6)"""
import os, sys, threading
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QIcon, QAction, QActionGroup, QColor, QPixmap
from PySide6.QtWidgets import QApplication, QSystemTrayIcon, QMenu, QColorDialog
from kreolib import (KreoMouse, KreoError, LIGHT_MODES, NUM_STAGES,
                     POLL_INTERVAL, load_table, load_colors)

LOW_BATTERY = 20


def swatch(hexcolor):
    pix = QPixmap(16, 16)
    pix.fill(QColor("#" + hexcolor))
    return QIcon(pix)


class Bridge(QObject):
    status = Signal(object)          # carries Status from the reader thread


class KreoTray:
    def __init__(self, app):
        self.app = app
        self.m = KreoMouse()
        self.last = None
        self.tray = QSystemTrayIcon(QIcon.fromTheme("input-mouse"))
        self.tray.setToolTip("Kreo Hawk Pro\nWaiting for status… (press the DPI button)")

        menu = QMenu()
        t = load_table()
        self.stage_acts = self.group(menu, "DPI stage",
            [(i, f"Stage {i}: {t[i - 1]} DPI") for i in range(1, NUM_STAGES + 1)],
            lambda k: self.do(self.m.set_stage, k))
        self.poll_acts = self.group(menu, "Polling rate",
            [(hz, f"{hz} Hz") for hz in sorted(POLL_INTERVAL)],
            lambda k: self.do(self.m.set_polling, k))
        self.light_acts = self.group(menu, "Lighting",
            [(name, name.replace("-", " ").title()) for name in LIGHT_MODES],
            lambda k: self.do(self.m.set_light, k))

        colour_menu = menu.addMenu("Stage colours")
        self.colour_acts = {}
        for i in range(1, NUM_STAGES + 1):
            a = QAction(f"Stage {i}…", colour_menu)
            a.triggered.connect(lambda checked=False, s=i: self.pick_colour(s))
            colour_menu.addAction(a)
            self.colour_acts[i] = a
        self.refresh_colours()

        menu.addSeparator()
        menu.addAction("Quit", self.quit)
        self.menu = menu                   # keep a reference alive
        self.tray.setContextMenu(menu)
        self.tray.show()

        self.bridge = Bridge()
        self.bridge.status.connect(self.on_status)
        threading.Thread(target=self.reader, daemon=True).start()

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
            hexcolor = chosen.name()[1:]   # '#7b83ff' -> '7b83ff'
            if self.do(self.m.set_stage_color, stage, hexcolor):
                self.refresh_colours()
                self.notify(f"Stage {stage} colour", f"#{hexcolor}")

    def do(self, fn, *args):
        try:
            fn(*args)
            return True
        except (KreoError, ValueError) as e:
            self.notify("Kreo", str(e), QSystemTrayIcon.Warning)
            return False

    def notify(self, title, body, icon=QSystemTrayIcon.Information):
        self.tray.showMessage(title, body, icon, 3000)

    def reader(self):                      # background thread
        while True:
            try:
                s = self.m.read_status()
            except OSError:
                return
            if s:
                self.bridge.status.emit(s)

    def on_status(self, s):                # runs on the GUI thread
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
        self.tray.hide()
        self.m.close()
        self.app.quit()


def main():
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    try:
        KreoTray.instance = KreoTray(app)
    except KreoError as e:
        sys.exit(f"⚠️  {e}")
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
