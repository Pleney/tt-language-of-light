"""
Language of Light - demo board helper (MicroPython, runs on the RP2350).

Copy to the board (e.g. `mpremote cp lol_board.py :`), then in the REPL:

    from lol_board import *
    start()                 # select the project, 10 MHz clock, demo mode
    mode(LIVE, speed=0)     # speed 0 = slowest, best for phone cameras
    send("Hello, world")    # each character is flashed, then echoed back
    mode(LOOP)
    store("SOS")            # up to 12 characters, repeated forever
    mode(DEMO)              # built-in "HELLO FROM SILICON!"

Pins (from the TT ETR demo board pin map):
    ui_in[3]  = chip UART RX  <- RP2350 GPIO20 (UART1 TX)
    uo_out[4] = chip UART TX  -> RP2350 GPIO37 (UART1 RX)

NOTE: written against the tt-micropython-firmware SDK but not yet tested on
real hardware. If UART1 on GPIO20/37 misbehaves, check the SDK's pin map.
"""

import time
from machine import UART, Pin
from ttboard.demoboard import DemoBoard
from ttboard.mode import RPMode

DEMO, LIVE, LOOP, CAL = 0, 1, 2, 3
PROJECT = "tt_um_pranay_lol"

tt = DemoBoard.get()
_uart = None
_ctrl = 0


def _ui(mode_, wide, speed, invert):
    return (mode_ & 3) | (wide << 2) | (1 << 3) | ((speed & 7) << 4) | (invert << 7)


def start(clock_hz=10_000_000):
    tt.mode = RPMode.ASIC_RP_CONTROL
    getattr(tt.shuttle, PROJECT).enable()
    mode(DEMO)
    tt.clock_project_PWM(clock_hz)
    tt.reset_project(True)
    time.sleep_ms(10)
    tt.reset_project(False)


def mode(mode_, wide=0, speed=0, invert=0):
    """Set ui_in (mode, wide, speed, invert) while keeping RX idle high."""
    global _uart, _ctrl
    if _uart is not None:
        _uart.deinit()
        _uart = None
    _ctrl = _ui(mode_, wide, speed, invert)
    tt.ui_in = _ctrl
    # Hand GPIO20 (ui_in[3]) and GPIO37 (uo_out[4]) to the hardware UART
    _uart = UART(1, baudrate=115200, tx=Pin(20), rx=Pin(37), timeout=0)


def _symbol_s():
    tap = {0: 20, 1: 19, 2: 18, 3: 17, 4: 16, 5: 14, 6: 12, 7: 10}[(_ctrl >> 4) & 7]
    return (1 << tap) / 10_000_000


def send(text, echo=True):
    """LIVE mode: send text, waiting for each character's echo (flow control)."""
    frame_s = _symbol_s() * 16  # a frame is 13 symbols; allow some slack
    _uart.read()  # drop stale echoes
    for ch in text:
        _uart.write(ch)
        t_end = time.ticks_add(time.ticks_ms(), int(frame_s * 1000) + 50)
        got = None
        while time.ticks_diff(t_end, time.ticks_ms()) > 0:
            got = _uart.read(1)
            if got:
                break
        if echo:
            print(got.decode() if got else "?", end="")
    print()


def store(text):
    """LOOP mode: replace the looping message (max 12 characters)."""
    _uart.write("\n" + text[:12])


def listen(seconds=10):
    """Print whatever the chip echoes (e.g. the demo message as it is flashed)."""
    t_end = time.ticks_add(time.ticks_ms(), seconds * 1000)
    while time.ticks_diff(t_end, time.ticks_ms()) > 0:
        b = _uart.read()
        if b:
            print(b.decode(), end="")
    print()
