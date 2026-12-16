#!/usr/bin/env python3
"""
Pretend to be termux-sensor: print fake accelerometer and gyroscope readings
in real time, in the same raw format. Needs Python 3.8+, no packages.

  python fake_sensor.py                     still, walking, cycling, repeating
  python fake_sensor.py -a walking          one activity only
  python fake_sensor.py -n 20               stop after 20 readings
  python fake_sensor.py -o movement.json    also save to a file

Press Ctrl+C to stop.
"""
import argparse
import json
import math
import os
import random
import sys
import time
import socket
import struct

HOST = "127.0.0.1"
PORT = 5678

ACC = "LSM6DSOTR Accelerometer"
GYRO = "LSM6DSOTR Gyroscope"

# Leg swings per second, and leg angle (0 = standing, 1.1 = on a bike)
ACTIVITIES = {
    "still":   {"freq": 0.0,  "angle": 0.05},
    "walking": {"freq": 0.90, "angle": 0.05},   # 108 steps/min
    "cycling": {"freq": 1.33, "angle": 1.10},   # 80 RPM
}
SWITCH_EVERY = 20    # seconds per activity in "mix" mode

#to receive binary messages over tcp
def recv_exact(sock, size):
    data = b""
    while len(data) < size:
        chunk = sock.recv(size - len(data))
        if not chunk:
            raise ConnectionError("Server closed the connection")
        data += chunk
    return data

#to use:
#print(recv_message(sock).decode("utf-8"))
def recv_message(sock):
    (length,) = struct.unpack(">H", recv_exact(sock, 2))
    return recv_exact(sock, length)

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


def readings(activity, step, rng):
    """Yield one simulated reading for every `step` seconds, forever."""
    rot = random_rotation(rng)
    sub = max(1, math.ceil(step / 0.005))   # finer steps than we output
    dt = step / sub
    blend = min(1, dt / 0.25)               # smooth changes between activities
    first = ACTIVITIES["still" if activity == "mix" else activity]
    amp1 = amp2 = phase = wobble = 0.0
    mean1 = mean2 = first["angle"]
    a0 = a1 = a2 = mean2                    # last three leg angles
    names = list(ACTIVITIES)
    count = 0

    def to_phone(v, noise):
        return [sum(rot[i][j] * v[j] for j in range(3)) + rng.gauss(0, noise)
                for i in range(3)]

    while True:
        now = activity
        if activity == "mix":
            now = names[int(count * step / SWITCH_EVERY) % len(names)]
        act = ACTIVITIES[now]
        for _ in range(sub):
            wobble += -wobble * dt / 3 + rng.gauss(0, 0.03) * math.sqrt(dt)
            phase += 2 * math.pi * act["freq"] * (1 + wobble) * dt
            amp1 += ((0.38 if act["freq"] else 0) - amp1) * blend
            amp2 += (amp1 - amp2) * blend
            mean1 += (act["angle"] - mean1) * blend
            mean2 += (mean1 - mean2) * blend
            a0, a1, a2 = a1, a2, mean2 + amp2 * math.sin(phase)
        speed = (a2 - a0) / (2 * dt)
        change = (a2 - 2*a1 + a0) / (dt * dt)
        vertical = 9.81
        if now == "walking":                # body bounce plus foot impacts
            half = phase / math.pi
            strength = 7.0 if int(half) % 2 else 5.0
            vertical += 2.0 * math.sin(2 * phase)
            vertical += strength * math.exp(-(half % 1) / 0.12)
        along = -vertical * math.cos(a1) - 0.2 * speed * speed
        across = vertical * math.sin(a1) + 0.2 * change
        yield {
            ACC: {"values": to_phone([along, across, 0], 0.15)},
            GYRO: {"values": to_phone([0, 0, speed], 0.05)},
        }
        count += 1


def main():
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("-a", "--activity", default="mix",
                   choices=["mix", *ACTIVITIES])
    p.add_argument("-d", "--delay", type=float, default=50,
                   help="milliseconds between readings (default 50)")
    p.add_argument("-n", "--limit", type=int, help="stop after this many readings")
    p.add_argument("-o", "--output", help="also save the readings to this file")
    args = p.parse_args()
    if args.delay <= 0 or (args.limit is not None and args.limit <= 0):
        p.error("-d and -n must be above 0")

    step = args.delay / 1000
    file = open(args.output, "w", encoding="utf-8") if args.output else None
    sock = socket.create_connection((HOST, PORT))
    # should return the unique id for this client
    print(recv_message(sock).decode("utf-8"))
    start = time.monotonic()
    try:
        for i, reading in enumerate(readings(args.activity, step, random.Random()), 1):
            # Wait until this reading is due, so small delays don't add up
            time.sleep(max(0, start + i * step - time.monotonic()))
            text = json.dumps(reading, indent=2)
            if file:
                file.write(text + "\n")
                file.flush()
            # print(text, flush=True)
            #todo:
            #sock.sendall((json.dumps(reading) + "\n").encode("utf-8"))
            payload = struct.pack(">d6f", time.time(),
                      *reading[ACC]["values"], *reading[GYRO]["values"])
            sock.sendall(struct.pack(">H", len(payload)) + payload)
            
            if i == args.limit:
                break
    except KeyboardInterrupt:
        pass
    except BrokenPipeError:     # the program reading our output has closed
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
    finally:
        if file:
            file.close()


if __name__ == "__main__":
    main()