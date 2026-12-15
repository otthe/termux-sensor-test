#!/usr/bin/env python3
"""
Detect walking and indoor cycling from a phone in a trouser pocket.
Uses only the accelerometer and gyroscope. Needs Python 3.8+, no packages.

  python movement.py demo                      make test data, analyze it, compare
  python movement.py generate test.json        only make test data
  python movement.py analyze movement.json     analyze a file (test or real)

Options:
  --rate 20        readings per second (termux-sensor -d 50 means 20)
  --seconds 180    real length of the recording, for analyze; overrides --rate
  --seed 5         different random test data
"""
import argparse
import json
import math
import random

ACC = "LSM6DSOTR Accelerometer"
GYRO = "LSM6DSOTR Gyroscope"

# ---- Settings to tune with real recordings ----
MIN_SWING = 0.5      # rad/s (RMS): less leg rotation than this counts as still
MIN_REGULAR = 0.45   # 0-1: how regular the leg swing must be
WINDOW = 5           # seconds examined at a time
MIN_FREQ = 0.5       # leg swings per second (0.5 = 30 RPM)
MAX_FREQ = 2.2       # leg swings per second (2.2 = 132 RPM)

# Test session: (activity, seconds, leg swings per second)
# Walking 0.9 = 108 steps/min. Cycling 1.33 = 80 RPM.
TEST_PLAN = [
    ("still", 15, 0),
    ("walking", 60, 0.90),
    ("still", 15, 0),
    ("cycling", 60, 1.33),
    ("cycling", 30, 1.00),
    ("still", 15, 0),
]


# ---------------------------------------------------------------- test data

def random_rotation(rng):
    """Random phone orientation in the pocket, as a 3x3 matrix."""
    w, x, y, z = (rng.gauss(0, 1) for _ in range(4))
    n = math.sqrt(w*w + x*x + y*y + z*z)
    w, x, y, z = w/n, x/n, y/n, z/n
    return [
        [1-2*(y*y+z*z), 2*(x*y-z*w), 2*(x*z+y*w)],
        [2*(x*y+z*w), 1-2*(x*x+z*z), 2*(y*z-x*w)],
        [2*(x*z-y*w), 2*(y*z+x*w), 1-2*(x*x+y*y)],
    ]


def generate(path, rate, seed):
    """Simulate a phone on a swinging thigh. Returns the true counts."""
    rng = random.Random(seed)
    rot = random_rotation(rng)
    sub = max(1, round(200 / rate))      # simulate in finer steps than we save
    dt = 1 / (rate * sub)
    r = 0.20                             # metres from hip to phone
    g = 9.81
    # Leg angle from straight down: 0 = standing, about 1.1 = on a bike
    amp1 = amp2 = 0.0
    mean1 = mean2 = 0.05
    blend = dt / 0.25                    # smooth changes between activities
    phase = wobble = 0.0
    angles, hip = [], []
    truth = {"steps": 0.0, "turns": 0.0, "walking": 0, "cycling": 0}

    for activity, seconds, freq in TEST_PLAN:
        moving = activity != "still"
        target_amp = 0.38 if moving else 0.0
        target_mean = 1.1 if activity == "cycling" else 0.05
        start = phase
        for _ in range(round(seconds / dt)):
            wobble += -wobble * dt / 3 + rng.gauss(0, 0.03) * math.sqrt(dt)
            if moving:
                phase += 2 * math.pi * freq * (1 + wobble) * dt
            amp1 += (target_amp - amp1) * blend
            amp2 += (amp1 - amp2) * blend
            mean1 += (target_mean - mean1) * blend
            mean2 += (mean1 - mean2) * blend
            angles.append(mean2 + amp2 * math.sin(phase))
            up = 0.0
            if activity == "walking":    # body bounce plus foot impacts
                up = 2.0 * math.sin(2 * phase)
                half = phase / math.pi
                strength = 7.0 if int(half) % 2 else 5.0
                up += strength * math.exp(-(half % 1) / 0.12)
            hip.append(up)
        cycles = (phase - start) / (2 * math.pi)
        if activity == "walking":
            truth["steps"] += 2 * cycles
        if activity == "cycling":
            truth["turns"] += cycles
        if moving:
            truth[activity] += seconds

    def to_phone(v, noise):
        return [sum(rot[i][j] * v[j] for j in range(3)) + rng.gauss(0, noise)
                for i in range(3)]

    with open(path, "w", encoding="utf-8") as f:
        for k in range(sub, len(angles) - 1, sub):
            a = angles[k]
            speed = (angles[k+1] - angles[k-1]) / (2 * dt)
            change = (angles[k+1] - 2*a + angles[k-1]) / (dt * dt)
            # Gravity + hip movement + the phone's own swing around the hip
            vertical = g + hip[k]
            along = -vertical * math.cos(a) - r * speed * speed
            across = vertical * math.sin(a) + r * change
            acc = to_phone([along, across, 0], 0.15)
            gyro = to_phone([0, 0, speed], 0.05)
            f.write(json.dumps({ACC: {"values": acc}, GYRO: {"values": gyro}},
                               indent=2) + "\n")
    return truth


# ------------------------------------------------------------- reading files

def load(path):
    """Read termux-sensor output: many JSON objects one after another."""
    with open(path, encoding="utf-8-sig") as f:
        text = f.read()
    decoder = json.JSONDecoder()
    pos, acc, gyro = 0, [], []
    while True:
        pos = text.find("{", pos)
        if pos < 0:
            break
        try:
            obj, pos = decoder.raw_decode(text, pos)
        except json.JSONDecodeError:
            print("Note: stopped at an incomplete reading "
                  "(normal at the end after Ctrl+C).")
            break
        for name, out in ((ACC, acc), (GYRO, gyro)):
            values = obj.get(name, {}).get("values", [])
            if len(values) >= 3:
                out.append([float(v) for v in values[:3]])
    n = min(len(acc), len(gyro))
    return acc[:n], gyro[:n]


# ---------------------------------------------------------------- analysis

def centered(xs):
    m = sum(xs) / len(xs)
    return [x - m for x in xs]


def rms(xs):
    return math.sqrt(sum(x * x for x in xs) / len(xs))


def main_rotation(gyro):
    """Rotation around the axis that swings most, whatever way the phone sits."""
    cols = [centered([g[i] for g in gyro]) for i in range(3)]
    cov = [[sum(a * b for a, b in zip(p, q)) for q in cols] for p in cols]
    strongest = max(range(3), key=lambda i: cov[i][i])
    v = cov[strongest][:]
    for _ in range(30):
        n = math.sqrt(sum(x * x for x in v)) or 1
        v = [x / n for x in v]
        v = [sum(cov[i][j] * v[j] for j in range(3)) for i in range(3)]
    n = math.sqrt(sum(x * x for x in v)) or 1
    v = [x / n for x in v]
    return [sum(v[i] * cols[i][k] for i in range(3)) for k in range(len(gyro))]


def power(xs, freq, rate):
    """How strongly a signal repeats at one frequency."""
    n = len(xs)
    re = im = 0.0
    for k, x in enumerate(xs):
        w = x * (0.5 - 0.5 * math.cos(2 * math.pi * k / n))
        re += w * math.cos(2 * math.pi * freq * k / rate)
        im += w * math.sin(2 * math.pi * freq * k / rate)
    return re * re + im * im


def classify(acc, gyro, rate):
    swing = main_rotation(gyro)
    if rms(swing) < MIN_SWING:
        return "still"
    steps = round((MAX_FREQ - MIN_FREQ) / 0.05)
    freqs = [MIN_FREQ + 0.05 * i for i in range(steps + 1)]
    f0 = max(freqs, key=lambda f: power(swing, f, rate))
    # Compare the swing with itself one leg cycle later: 1 = identical
    lag = max(1, round(rate / f0))
    a, b = swing[:-lag], swing[lag:]
    regular = (sum(x * y for x, y in zip(a, b)) / len(a)) / (rms(a) * rms(b) + 1e-9)
    if regular < MIN_REGULAR:
        return "other"
    # Walking shakes the phone twice per leg swing (both feet land).
    # Cycling moves it mostly once per pedal turn.
    size = centered([math.sqrt(sum(x * x for x in p)) for p in acc])
    once = power(size, f0, rate)
    more = sum(power(size, m * f0, rate) for m in (2, 3, 4) if m * f0 < rate / 2)
    return "walking" if more > once else "cycling"


def count_cycles(swing):
    """Count complete waves, ignoring small wobbles near zero."""
    n = len(swing)
    smooth = [sum(swing[max(0, i-1):i+2]) / len(swing[max(0, i-1):i+2])
              for i in range(n)]
    limit = 0.4 * rms(smooth)
    count, low = 0, False
    for x in smooth:
        if x < -limit:
            low = True
        elif x > limit and low:
            count += 1
            low = False
    return count


def analyze(path, rate, seconds=None):
    acc, gyro = load(path)
    n = len(acc)
    if seconds:
        rate = n / seconds
    if n < WINDOW * rate:
        raise SystemExit(f"Only {n} usable readings found; need at least "
                         f"{math.ceil(WINDOW * rate)}. Check the sensor names.")

    # Label every second using the window around it
    size = round(WINDOW * rate)
    labels = []
    for s in range(int(n / rate)):
        start = min(max(0, round((s + 0.5) * rate) - size // 2), n - size)
        labels.append(classify(acc[start:start+size], gyro[start:start+size], rate))
    # Remove brief misreadings by majority vote over 5 seconds
    clean = []
    for i in range(len(labels)):
        near = labels[max(0, i-2):i+3]
        best = max(near.count(x) for x in near)
        clean.append(labels[i] if near.count(labels[i]) == best
                     else max(near, key=near.count))

    print(f"\n{path}: {n} readings, {n/rate:.0f} s at {rate:.1f} per second\n")
    print("  Time           Activity   Result")
    total = {"steps": 0, "turns": 0, "walking": 0, "cycling": 0}
    i = 0
    while i < len(clean):
        j = i
        while j < len(clean) and clean[j] == clean[i]:
            j += 1
        kind, length, text = clean[i], j - i, ""
        if kind in ("walking", "cycling"):
            end = n if j == len(clean) else round(j * rate)
            cycles = count_cycles(main_rotation(gyro[round(i * rate):end]))
            total[kind] += length
            if kind == "walking":
                total["steps"] += 2 * cycles
                text = f"{2*cycles} steps, {2*cycles*60/length:.0f} steps/min"
            else:
                total["turns"] += cycles
                text = f"{cycles} pedal turns, {cycles*60/length:.0f} RPM"
        clock = f"{i//60}:{i%60:02d} - {j//60}:{j%60:02d}"
        print(f"  {clock:<14} {kind:<10} {text}")
        i = j

    print(f"\n  Walking: {total['walking']} s, {total['steps']} steps")
    print(f"  Cycling: {total['cycling']} s, {total['turns']} pedal turns", end="")
    if total["cycling"]:
        print(f", average {total['turns']*60/total['cycling']:.0f} RPM", end="")
    print()
    return total


def main():
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("command", nargs="?", default="demo",
                   choices=["demo", "generate", "analyze"])
    p.add_argument("file", nargs="?")
    p.add_argument("--rate", type=float, default=20)
    p.add_argument("--seconds", type=float)
    p.add_argument("--seed", type=int, default=1)
    args = p.parse_args()
    if args.rate < 10 or (args.seconds is not None and args.seconds <= 0):
        p.error("--rate must be at least 10 and --seconds must be above 0")
    if args.command == "analyze" and not args.file:
        p.error("analyze needs a file name")
    path = args.file or "movement_test.json"

    if args.command == "analyze":
        analyze(path, args.rate, args.seconds)
        return
    truth = generate(path, args.rate, args.seed)
    print(f"Test data saved to {path}")
    if args.command == "demo":
        found = analyze(path, args.rate)
        print("\n  Check            True   Found")
        for key, name in (("steps", "Steps"), ("turns", "Pedal turns"),
                          ("walking", "Walking (s)"), ("cycling", "Cycling (s)")):
            print(f"  {name:<14} {truth[key]:>6.0f}  {found[key]:>6}")


if __name__ == "__main__":
    main()