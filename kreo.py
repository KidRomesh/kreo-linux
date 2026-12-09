#!/usr/bin/env python3
"""kreo v0.11 - CLI for Kreo Hawk Pro (2.4GHz dongle, USB cable or Bluetooth), built on kreolib"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
from kreolib import (KreoMouse, KreoError, LIGHT_MODES, NUM_STAGES, SLEEP_MINUTES,
                     load_table, load_colors, load_sensor)

SENSOR_NAMES = {"angle-snap": "angle_snap", "motion-sync": "motion_sync",
                "ripple": "ripple"}

USAGE = """usage: kreo polling {1000|500|250|125}
       kreo stage {1-6}
       kreo dpi {1-6} {100-12000, step 100}
       kreo color {1-6} HEX           (e.g. kreo color 4 7b83ff)
       kreo table
       kreo sensor                    (show sensor settings)
       kreo sensor {angle-snap|motion-sync|ripple} {on|off}
       kreo lod {1|2}                 (lift-off distance in mm)
       kreo sleep {""" + "|".join(map(str, SLEEP_MINUTES)) + """}  (minutes)
       kreo status
       kreo light MODE [brightness 1-4] [speed 1-3] [fwd|rev]
         MODE: """ + ", ".join(LIGHT_MODES)


def num(s):
    if not s.isdigit():
        raise ValueError(f"not a number: {s}")
    return int(s)


def main():
    a = sys.argv[1:]
    if not a or a[0] in ("-h", "--help"):
        sys.exit(USAGE)
    cmd, args = a[0], a[1:]

    if cmd == "table":
        t, c = load_table(), load_colors()
        for i in range(NUM_STAGES):
            print(f"stage {i + 1}: {t[i]} DPI  #{c[i]}")
        return

    if cmd == "sensor" and not args:
        s = load_sensor()
        onoff = lambda v: "on" if v else "off"
        print(f"angle snap: {onoff(s['angle_snap'])} | motion sync: {onoff(s['motion_sync'])} | "
              f"ripple: {onoff(s['ripple'])} | LOD: {s['lod']}mm | sleep: {s['sleep']} min")
        print("(saved by kreo; the mouse can't report these back)")
        return

    try:
        with KreoMouse(verbose=True) as m:
            if cmd == "polling" and len(args) == 1:
                hz = num(args[0])
                m.set_polling(hz)
                print(f"✅ Polling set to {hz} Hz")
            elif cmd == "stage" and len(args) == 1:
                s = num(args[0])
                m.set_stage(s)
                print(f"✅ Switched to stage {s} ({load_table()[s - 1]} DPI)")
            elif cmd == "dpi" and len(args) == 2:
                s, d = num(args[0]), num(args[1])
                m.set_dpi(s, d)
                print(f"✅ Stage {s} set to {d} DPI (now active)")
            elif cmd == "color" and len(args) == 2:
                s = num(args[0])
                m.set_stage_color(s, args[1])
                print(f"✅ Stage {s} colour set to #{args[1].lstrip('#').lower()}")
            elif cmd == "light" and 1 <= len(args) <= 4:
                mode = args[0]
                bri = num(args[1]) if len(args) > 1 else 4
                spd = num(args[2]) if len(args) > 2 else 3
                dirn = args[3] if len(args) > 3 else "fwd"
                if dirn not in ("fwd", "rev"):
                    raise ValueError("direction must be fwd or rev")
                m.set_light(mode, bri, spd, dirn == "rev")
                print(f"✅ Light: {mode}, brightness {bri}, speed {spd}, {dirn}")
            elif cmd == "sensor" and len(args) == 2:
                if args[0] not in SENSOR_NAMES or args[1] not in ("on", "off"):
                    raise ValueError("usage: kreo sensor {angle-snap|motion-sync|ripple} {on|off}")
                m.set_sensor(**{SENSOR_NAMES[args[0]]: args[1] == "on"})
                print(f"✅ {args[0]} {args[1]}")
            elif cmd == "lod" and len(args) == 1:
                mm = num(args[0])
                m.set_lod(mm)
                print(f"✅ Lift-off distance {mm}mm")
            elif cmd == "sleep" and len(args) == 1:
                mins = num(args[0])
                m.set_sleep(mins)
                print(f"✅ Sleep after {mins} min")
            elif cmd == "status" and not args:
                print(f"Kreo Hawk Pro on {m.path} ({m.mode}) | firmware/ID: {m.info()}")
                print("Waiting for a status report... (press the DPI button)")
                s = m.read_status(timeout=15)
                if s and not s.online:
                    print("The dongle can't reach the mouse (on the cable or Bluetooth? asleep? off?)"
                          if m.mode == "2.4GHz" else "The mouse says it's offline (asleep?)")
                elif s:
                    print(f"Stage {s.stage} | {s.polling_hz} Hz | Battery {s.battery}%"
                          f"{' (charging)' if s.charging else ''} | Light: {s.light_mode}")
                else:
                    print("No report within 15 s.")
            else:
                sys.exit(USAGE)
    except ValueError as e:
        sys.exit(f"❌ {e}")
    except KreoError as e:
        sys.exit(f"⚠️  {e}")
    except OSError as e:
        sys.exit(f"⚠️  Couldn't talk to the mouse: {e} (unplugged? asleep? try again)")


if __name__ == "__main__":
    main()
