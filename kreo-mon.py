#!/usr/bin/env python3
"""kreo-mon v0.5 - Kreo Hawk Pro status monitor with KDE notifications (kreolib)"""
import os, subprocess, sys
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
from kreolib import KreoMouse, KreoError, NUM_STAGES, load_table

LOW_BATTERY = 20


def notify(title, body, icon="input-mouse"):
    subprocess.run(["notify-send", "-a", "Kreo", "-i", icon, "-t", "3000",
                    title, body], check=False)


def main():
    try:
        m = KreoMouse()
    except KreoError as e:
        sys.exit(f"⚠️  {e}")
    with m:
        try:
            fw = m.info()
        except OSError:
            fw = "?"
        print(f"Kreo Hawk Pro on {m.path} | firmware/ID: {fw}")
        print("Listening... (Ctrl+C to quit)\n")
        last = None
        try:
            while True:
                s = m.read_status()
                if s is None or s == last:
                    continue
                table = load_table()
                dpi = table[s.stage - 1] if 1 <= s.stage <= NUM_STAGES else "?"
                stage_txt = f"{dpi} DPI (stage {s.stage}/{NUM_STAGES})"
                print(f"{stage_txt} | {s.polling_hz} Hz | "
                      f"Battery {s.battery}% | Light: {s.light_mode}")
                if last is not None:
                    if s.stage != last.stage:
                        notify(stage_txt, f"Battery {s.battery}%")
                    elif s.polling_hz != last.polling_hz:
                        notify(f"Polling {s.polling_hz} Hz", f"Battery {s.battery}%")
                    elif s.light_mode != last.light_mode:
                        notify(f"Light: {s.light_mode}", f"Battery {s.battery}%")
                    if last.battery > LOW_BATTERY >= s.battery:
                        notify("Kreo battery low", f"{s.battery}%: time to charge",
                               icon="battery-low")
                last = s
        except KeyboardInterrupt:
            print("\nBye!")


if __name__ == "__main__":
    main()
