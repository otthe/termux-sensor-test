#!/usr/bin/env python3
"""
Run in Termux: read the phone's accelerometer and gyroscope with termux-sensor
and send them to the TCP server. Needs the termux-api package and the
Termux:API app.

  python phone_sensor.py 192.168.1.20             send until Ctrl+C
  python phone_sensor.py 192.168.1.20 -n 20       stop after 20 readings
  python phone_sensor.py 192.168.1.20 -p 5678     use another port
"""
import argparse
import codecs
import json
import os
import select
import shutil
import signal
import socket
import struct
import subprocess
import sys
import time

ACC = "LSM6DSOTR Accelerometer"
GYRO = "LSM6DSOTR Gyroscope"
NO_DATA_TIMEOUT = 10    # seconds without sensor data before giving up


def recv_exact(sock, size):
    data = b""
    while len(data) < size:
        chunk = sock.recv(size - len(data))
        if not chunk:
            raise ConnectionError("Server closed the connection")
        data += chunk
    return data


def recv_message(sock):
    (length,) = struct.unpack(">H", recv_exact(sock, 2))
    return recv_exact(sock, length)


def sensor_objects(stdout):
    """Yield each JSON object from termux-sensor as soon as it is complete."""
    decoder = json.JSONDecoder()
    utf8 = codecs.getincrementaldecoder("utf-8")("replace")
    text = ""
    while True:
        ready, _, _ = select.select([stdout], [], [], NO_DATA_TIMEOUT)
        if not ready:
            raise RuntimeError(
                f"No sensor data for {NO_DATA_TIMEOUT} seconds. Is the "
                "Termux:API app installed, and does termux-sensor work by itself?")
        chunk = os.read(stdout.fileno(), 65536)
        if not chunk:
            if text.strip():
                print("termux-sensor said:", text.strip(), file=sys.stderr)
            return
        text += utf8.decode(chunk)
        while True:
            start = text.find("{")
            if start < 0:
                break
            if text[:start].strip():
                print("termux-sensor said:", text[:start].strip(), file=sys.stderr)
            text = text[start:]
            try:
                obj, end = decoder.raw_decode(text)
            except json.JSONDecodeError:
                break               # the rest has not arrived yet
            text = text[end:]
            yield obj


def readings(stdout):
    """Yield (time, acc, gyro) each time both sensors have reported."""
    latest = {}
    for obj in sensor_objects(stdout):
        for name in (ACC, GYRO):
            values = obj.get(name, {}).get("values", [])
            if len(values) >= 3:
                latest[name] = values[:3]
        if len(latest) == 2:
            yield time.time(), latest[ACC], latest[GYRO]
            latest = {}


def stop_sensor(proc):
    """Stop termux-sensor and switch the sensors off."""
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    try:
        proc.wait(timeout=3)
        subprocess.run(["termux-sensor", "-c"], timeout=5,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        print("Could not confirm the sensors are off. Run: termux-sensor -c",
              file=sys.stderr)


def main():
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("host", help="IP address of the computer running the server")
    p.add_argument("-p", "--port", type=int, default=5678)
    p.add_argument("-d", "--delay", type=int, default=50,
                   help="milliseconds between readings (default 50)")
    p.add_argument("-n", "--limit", type=int, help="stop after this many readings")
    args = p.parse_args()
    if args.delay <= 0 or (args.limit is not None and args.limit <= 0):
        p.error("-d and -n must be above 0")
    if not shutil.which("termux-sensor"):
        sys.exit("termux-sensor not found. Run: pkg install termux-api")

    try:
        sock = socket.create_connection((args.host, args.port), timeout=10)
    except OSError as error:
        sys.exit(f"Could not connect to {args.host}:{args.port}: {error}")

    proc = None
    count = 0
    problem = None
    try:
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        print(recv_message(sock).decode("utf-8"))

        # Own process group, so Ctrl+C reaches only this script, which then
        # shuts termux-sensor down properly
        proc = subprocess.Popen(
            ["termux-sensor", "-s", f"{ACC},{GYRO}", "-d", str(args.delay)],
            stdout=subprocess.PIPE, start_new_session=True)

        shown_at, shown_count = time.monotonic(), 0
        for when, acc, gyro in readings(proc.stdout):
            payload = struct.pack(">d6f", when, *acc, *gyro)
            sock.sendall(struct.pack(">H", len(payload)) + payload)
            count += 1
            now = time.monotonic()
            if now - shown_at >= 1:
                rate = (count - shown_count) / (now - shown_at)
                print(f"\rSent {count} readings, {rate:.1f} per second   ",
                      end="", flush=True)
                shown_at, shown_count = now, count
            if count == args.limit:
                break
        else:
            problem = "termux-sensor stopped by itself"
    except KeyboardInterrupt:
        pass
    except (OSError, RuntimeError) as error:
        problem = str(error)
    finally:
        sock.close()
        if proc:
            stop_sensor(proc)
    print(f"\nDone, sent {count} readings.")
    if problem:
        sys.exit(f"Stopped because: {problem}")


if __name__ == "__main__":
    main()