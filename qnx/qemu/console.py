#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Boot a QNX image in QEMU, run commands on its serial console and save the log.

Usage: console.py LOG -- QEMU-COMMAND... ; commands to run are read from stdin, one per line.
Exit code 0 only if the shell came up and every command printed its end marker with status 0.
"""
import os
import re
import select
import subprocess
import sys
import time

BOOT_TIMEOUT = 120
COMMAND_TIMEOUT = 90


def main() -> int:
    if sys.argv[1:2] in (["-h"], ["--help"]):     # asked for the usage: print it, status 0
        print(__doc__.strip())
        return 0
    if len(sys.argv) < 4 or sys.argv[2] != "--":
        print(__doc__, file=sys.stderr)
        return 2
    log_path, qemu = sys.argv[1], sys.argv[3:]
    commands = [line.rstrip("\n") for line in sys.stdin if line.strip()]
    log = open(log_path, "wb")
    proc = subprocess.Popen(qemu, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    seen = b""

    def read_until(marker: bytes, timeout: float) -> bool:
        nonlocal seen
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if marker in seen:
                return True
            ready, _, _ = select.select([proc.stdout], [], [], 0.5)
            if ready:
                chunk = os.read(proc.stdout.fileno(), 4096)
                if not chunk:
                    return marker in seen
                log.write(chunk)
                log.flush()
                seen += chunk
        return marker in seen

    def send(line: str) -> None:
        proc.stdin.write(line.encode() + b"\n")
        proc.stdin.flush()

    ok = True
    try:
        # The image prints this banner, then starts a shell on the serial console.
        if not read_until(b"Welcome to QNX", BOOT_TIMEOUT):
            print("no QNX banner within %ss" % BOOT_TIMEOUT, file=sys.stderr)
            return 1
        time.sleep(15)  # let startup.sh finish before typing
        send("echo SHELL-READY")
        if not read_until(b"\nSHELL-READY", 30):
            print("no shell on the serial console", file=sys.stderr)
            return 1
        for i, command in enumerate(commands):
            seen = b""
            marker = "END-%d" % i
            send("%s; echo %s status=$?" % (command, marker))
            pattern = re.compile(("\n%s status=([0-9]+)\r?\n" % marker).encode())
            end = time.monotonic() + COMMAND_TIMEOUT
            match = None
            while match is None and time.monotonic() < end:
                read_until(b"\x00never", 0.5)
                match = pattern.search(seen)
            if match is None:
                print("command did not finish: %s" % command, file=sys.stderr)
                ok = False
                break
            if match.group(1) != b"0":
                print("command failed: %s" % command, file=sys.stderr)
                ok = False
        send("shutdown")
        read_until(b"\x00never", 10)
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.wait()
        log.close()
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
