#!/usr/bin/env python3
"""PCA9685 bring-up: prove the board works before running the swarm.

    sudo python3 tools/pca_test.py --scan            # find the board on the bus
    sudo python3 tools/pca_test.py --set 1500        # hold all channels
    sudo python3 tools/pca_test.py --sweep --ch 0    # sweep one channel
"""
import argparse
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from swarm.pca9685 import Pca9685Output, freq_to_prescale


def scan(bus):
    print(f"Scanning /dev/i2c-{bus} ...")
    if not os.path.exists(f"/dev/i2c-{bus}"):
        print(f"  /dev/i2c-{bus} does not exist.")
        print("  Try another bus. On Orin Nano, header pins 3/5 are usually")
        print("  i2c-7; pins 27/28 are i2c-1.  ls /dev/i2c-*")
        return
    found = []
    try:
        from smbus2 import SMBus
        with SMBus(bus) as b:
            for addr in range(0x03, 0x78):
                try:
                    b.read_byte(addr)
                    found.append(addr)
                except Exception:
                    pass
    except ImportError:
        print("  smbus2 not installed - run:  i2cdetect -y -r %d" % bus)
        return
    if not found:
        print("  nothing responded. Check wiring, pull-ups and power.")
    else:
        print("  responded: " + ", ".join(hex(a) for a in found))
        for a in found:
            if 0x40 <= a <= 0x7F:
                print(f"  -> 0x{a:02x} is in the PCA9685 range; "
                      f"put it in config as servo.pca9685.address")


def mk(args, dry=False):
    cfg = {"frequency_hz": args.freq, "pwm_min_us": 800, "pwm_max_us": 2200,
           "neutral_us": 1500, "throttle_idle_us": 1000, "dry_run": dry,
           "pca9685": {"i2c_bus": args.bus, "address": args.addr,
                       "aileron_ch": 0, "elevator_ch": 1, "throttle_ch": 2}}
    return Pca9685Output(cfg)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bus", type=int, default=7)
    ap.add_argument("--addr", type=lambda x: int(x, 0), default=0x40)
    ap.add_argument("--freq", type=float, default=50.0)
    ap.add_argument("--ch", type=int, default=0)
    ap.add_argument("--scan", action="store_true")
    ap.add_argument("--set", type=int, metavar="US")
    ap.add_argument("--sweep", action="store_true")
    ap.add_argument("--esc", action="store_true",
                    help="SAFE ESC test: arm at minimum, then ramp gently")
    ap.add_argument("--max", type=int, default=1200,
                    help="highest pulse the ESC test will reach (default 1200)")
    ap.add_argument("--arm-sec", type=int, default=6,
                    help="seconds held at minimum for the ESC to arm")
    ap.add_argument("--force", action="store_true",
                    help="allow --max above 1300")
    ap.add_argument("--cycle", type=int, metavar="SEC",
                    help="continuously cycle all channels for SEC seconds - "
                         "watch for dropouts (use to qualify 3.3V VCC)")
    ap.add_argument("--seconds", type=int, default=6)
    args = ap.parse_args()

    if args.scan:
        scan(args.bus)
        return

    print(f"prescale for {args.freq:.0f} Hz = {freq_to_prescale(args.freq)}")
    out = mk(args)
    if not out.ready:
        print("board not ready - fix the errors above first")
        return

    try:
        if args.esc:
            name = {0:"aileron",1:"elevator",2:"throttle"}.get(args.ch,"throttle")
            top = args.max
            if top > 1300 and not args.force:
                print(f"--max {top} refused without --force (1300 is already a "
                      f"meaningful spin). Re-run with --force if you mean it.")
                return
            print("=" * 62)
            print("  ESC TEST \u2014 PROPS MUST BE OFF, AIRFRAME RESTRAINED")
            print("=" * 62)
            print(f"  channel {args.ch} ({name})   idle 1000us -> max {top}us")
            print("  An ESC is NOT a servo: it will SPIN THE MOTOR.")
            print("  Ctrl-C at any point to stop and return to idle.\n")
            for i in (5, 4, 3, 2, 1):
                print(f"    starting in {i}...", flush=True)
                time.sleep(1)

            print(f"\n  [1/3] holding IDLE 1000us for {args.arm_sec}s")
            print("        listen for the ESC arming beeps - motor must NOT spin")
            out._set_us(name, 1000)
            time.sleep(args.arm_sec)

            print(f"\n  [2/3] ramping 1000 -> {top}us in 25us steps")
            us = 1000
            while us <= top:
                out._set_us(name, us)
                pct = (us - 1000) / 10.0
                print(f"        {us} us   ~{pct:.0f}% throttle", flush=True)
                us += 25
                time.sleep(1.5)

            print("\n  [3/3] returning to IDLE")
            out._set_us(name, 1000)
            time.sleep(1.5)
            print("\n  Done. Expected behaviour:")
            print("    - beeps during the idle hold, no rotation")
            print("    - smooth spin-up starting somewhere around 1050-1150us")
            print("    - immediate stop when it returns to 1000us")
            print("  No spin at all? The ESC did not arm - check its calibration")
            print("  and that its throttle range starts at 1000us.")
        elif args.set is not None:
            print(f"holding all channels at {args.set} us for {args.seconds}s")
            for name in ("aileron", "elevator", "throttle"):
                out._set_us(name, args.set)
            time.sleep(args.seconds)
        elif args.sweep:
            name = {0: "aileron", 1: "elevator", 2: "throttle"}.get(args.ch, "aileron")
            print(f"sweeping channel {args.ch} ({name}) - watch that servo")
            for us in (1500, 1200, 1500, 1800, 1500):
                print(f"  {us} us")
                out._set_us(name, us)
                time.sleep(1.2)
        elif args.cycle:
            print(f"cycling all 3 channels for {args.cycle}s.")
            print("WATCH THE SERVOS. Any stall, buzz, glitch or missed step is a")
            print("signal-level problem -> you need 5V VCC and a level shifter.\n")
            t0 = time.time(); n = 0
            seq = (1500, 1300, 1500, 1700)
            while time.time() - t0 < args.cycle:
                us = seq[n % len(seq)]
                for name in ("aileron", "elevator", "throttle"):
                    out._set_us(name, us)
                if n % 8 == 0:
                    print(f"  t+{time.time()-t0:6.1f}s  cycle {n:4d}  {us} us",
                          flush=True)
                n += 1
                time.sleep(0.7)
            print(f"\ndone: {n} steps over {args.cycle}s with no software errors.")
            print("If the servos tracked every step cleanly, 3.3V VCC is fine")
            print("for your units and you do not need a level shifter.")
        else:
            print("nothing to do; use --scan, --set US, --sweep or --cycle SEC")
    finally:
        out.close()
        print("closed, outputs off")


if __name__ == "__main__":
    main()
