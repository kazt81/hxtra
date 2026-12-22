#!/usr/bin/env python3
"""midi_listen.py PORT - the MIDI input PORT in its own process, for soak_run.

Prints "open" once the port is open, then "NS HEX" for each message, NS from time.monotonic_ns() as the message came.
Ends when its standard input closes, without closing the port: python-rtmidi's close_port holds the GIL while CoreMIDI
waits for a delivery in progress, and that delivery's Python callback waits for the GIL, so a close can hang the process
(a dsp_sweep run hung so on 12-20). The port goes with the process.
"""
import os
import sys
import time

import mido


def heard(msg):
    os.write(1, f'{time.monotonic_ns()} {msg.hex()}\n'.encode())


def main(argv=None):
    name = (sys.argv[1:] if argv is None else argv)[0]
    port = mido.open_input(name)
    os.write(1, b'open\n')
    port.callback = heard
    sys.stdin.read()
    return port


if __name__ == '__main__':
    main()
    os._exit(0)
