# SPDX-FileCopyrightText: © 2026 Language of Light authors
# SPDX-License-Identifier: Apache-2.0
#
# Tests only touch top-level pins (via tb.v), so they also pass at gate level.

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge, Timer, with_timeout

CLK_NS = 100                 # 10 MHz
UART_BIT_NS = 87 * CLK_NS    # 115200 baud at 10 MHz
FAST = 7                     # speed setting 7 -> 1024 clocks per symbol
FAST_SYM_NS = 1024 * CLK_NS

MODE_DEMO, MODE_LIVE, MODE_LOOP, MODE_CAL = 0, 1, 2, 3


def ctrl(mode=MODE_DEMO, wide=0, speed=FAST, invert=0, rx=1):
    return (mode & 3) | (wide << 2) | (rx << 3) | ((speed & 7) << 4) | (invert << 7)


async def start(dut, **kw):
    cocotb.start_soon(Clock(dut.clk, CLK_NS, unit="ns").start())
    dut.ena.value = 1
    dut.uio_in.value = 0
    dut.ui_in.value = ctrl(**kw)
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 10)
    dut.rst_n.value = 1


async def read_light_frame(dut, sym_ns=FAST_SYM_NS):
    """Decode the next complete serial light frame from uo_out[0].

    Synchronises on uo_out[2] (busy) rising, which coincides with the start
    symbol, so a frame already in progress is skipped rather than misread.
    """
    await with_timeout(RisingEdge(dut.busy), 40 * sym_ns, "ns")
    await Timer(sym_ns // 2, unit="ns")
    bits = []
    for i in range(12):
        bits.append(int(dut.light.value))
        if i < 11:
            await Timer(sym_ns, unit="ns")
    assert bits[0] == 1, "start symbol must be on"
    value = sum(b << i for i, b in enumerate(bits[1:9]))
    assert bits[9] == bin(value).count("1") % 2, "even parity mismatch"
    assert bits[10] == 0 and bits[11] == 0, "stop symbols must be off"
    return value


async def uart_send(dut, byte, base):
    """Drive one 8N1 byte into ui_in[3], keeping the other control bits."""
    frame = [0] + [(byte >> i) & 1 for i in range(8)] + [1]
    for b in frame:
        dut.ui_in.value = (base & ~0x08) | (b << 3)
        await Timer(UART_BIT_NS, unit="ns")


async def uart_recv(dut, timeout_ns):
    """Receive one 8N1 byte from uo_out[4]."""
    await with_timeout(FallingEdge(dut.uart_tx), timeout_ns, "ns")
    await Timer(UART_BIT_NS + UART_BIT_NS // 2, unit="ns")
    value = 0
    for i in range(8):
        value |= int(dut.uart_tx.value) << i
        await Timer(UART_BIT_NS, unit="ns")
    assert int(dut.uart_tx.value) == 1, "UART stop bit must be high"
    return value


@cocotb.test()
async def test_demo_message(dut):
    """Built-in message comes out as light, starting with the 'first' marker."""
    await start(dut, mode=MODE_DEMO)
    text = ""
    for _ in range(17):
        text += chr(await read_light_frame(dut))
    dut._log.info(f"decoded light: {text!r}")
    assert text == "Hey, it's Pranay "


@cocotb.test()
async def test_demo_echo_and_marker(dut):
    """Each finished byte is echoed over UART; the first byte is marked."""
    await start(dut, mode=MODE_DEMO)
    await with_timeout(RisingEdge(dut.light), 40 * FAST_SYM_NS, "ns")
    assert int(dut.first.value) == 1, "first character should be marked"
    echoed = await uart_recv(dut, 20 * FAST_SYM_NS)
    assert chr(echoed) == "H"
    echoed = await uart_recv(dut, 20 * FAST_SYM_NS)
    assert chr(echoed) == "e"


@cocotb.test()
async def test_live_stream(dut):
    """Live mode: bytes typed on the PC are sent as light and echoed when done."""
    base = ctrl(mode=MODE_LIVE)
    await start(dut, mode=MODE_LIVE)
    await ClockCycles(dut.clk, 100)
    for ch in "Hi!":
        await uart_send(dut, ord(ch), base)
        echo_task = cocotb.start_soon(uart_recv(dut, 30 * FAST_SYM_NS))
        got = await read_light_frame(dut)
        assert chr(got) == ch
        echo = await echo_task
        assert chr(echo) == ch, "echo (flow control) should match"


@cocotb.test()
async def test_loop_buffer(dut):
    """Loop mode: typed text is stored and repeated; newline starts over."""
    base = ctrl(mode=MODE_LOOP)
    await start(dut, mode=MODE_LOOP)
    await ClockCycles(dut.clk, 100)
    for ch in "\nABC":
        await uart_send(dut, ord(ch), base)
    seen = ""
    for _ in range(5):
        seen += chr(await read_light_frame(dut))
    dut._log.info(f"loop light: {seen!r}")
    assert seen in ("ABCAB", "BCABC", "CABCA")

    # Newline clears, new message replaces the old one
    await with_timeout(FallingEdge(dut.busy), 20 * FAST_SYM_NS, "ns")
    for ch in "\nOK":
        await uart_send(dut, ord(ch), base)
    seen = ""
    for _ in range(4):
        seen += chr(await read_light_frame(dut))
    dut._log.info(f"loop light after newline: {seen!r}")
    assert "OKO" in seen or "KOK" in seen


@cocotb.test()
async def test_loop_buffer_full(dut):
    """Loop mode keeps at most 12 characters."""
    base = ctrl(mode=MODE_LOOP)
    await start(dut, mode=MODE_LOOP)
    await ClockCycles(dut.clk, 100)
    for ch in "0123456789ABCDEF":
        await uart_send(dut, ord(ch), base)
    seen = ""
    for _ in range(14):
        seen += chr(await read_light_frame(dut))
    dut._log.info(f"full loop light: {seen!r}")
    assert "D" not in seen and "E" not in seen and "F" not in seen
    assert "B0" in seen, "should wrap after the 12th character"


@cocotb.test()
async def test_wide_mode(dut):
    """Wide mode: the whole byte appears on uio[7:0] for one symbol."""
    await start(dut, mode=MODE_DEMO, wide=1)
    assert int(dut.uio_oe.value) == 0xFF
    text = ""
    for _ in range(5):
        await with_timeout(RisingEdge(dut.light), 10 * FAST_SYM_NS, "ns")
        await Timer(FAST_SYM_NS // 2, unit="ns")
        text += chr(int(dut.uio_out.value))
        await Timer(FAST_SYM_NS, unit="ns")
        assert int(dut.uio_out.value) == 0, "gap symbol should be dark"
    assert text == "Hey, "


@cocotb.test()
async def test_calibration_and_invert(dut):
    """Calibration mode sends 0x55; invert flips the light polarity."""
    await start(dut, mode=MODE_CAL)
    for _ in range(2):
        assert await read_light_frame(dut) == 0x55
    # Inverted: idle output is high
    dut.ui_in.value = ctrl(mode=MODE_CAL, invert=1)
    await with_timeout(FallingEdge(dut.busy), 20 * FAST_SYM_NS, "ns")
    await Timer(FAST_SYM_NS // 2, unit="ns")
    assert int(dut.light.value) == 1


@cocotb.test()
async def test_ir_carrier(dut):
    """IR output carries the light on a ~38 kHz carrier."""
    await start(dut, mode=MODE_CAL)
    await with_timeout(RisingEdge(dut.light), 10 * FAST_SYM_NS, "ns")
    await RisingEdge(dut.ir)
    t0 = cocotb.utils.get_sim_time("ns")
    await RisingEdge(dut.ir)
    t1 = cocotb.utils.get_sim_time("ns")
    freq_khz = 1e6 / (t1 - t0)
    dut._log.info(f"IR carrier {freq_khz:.2f} kHz")
    assert 36 < freq_khz < 40
    # No carrier while the light is off
    await with_timeout(FallingEdge(dut.busy), 20 * FAST_SYM_NS, "ns")
    await ClockCycles(dut.clk, 600)
    assert int(dut.ir.value) == 0


@cocotb.test()
async def test_speed_setting(dut):
    """Speed 6 gives 4x longer symbols than speed 7."""
    await start(dut, mode=MODE_CAL, speed=6)
    await with_timeout(RisingEdge(dut.symclk), 20 * 4096 * CLK_NS, "ns")
    t0 = cocotb.utils.get_sim_time("ns")
    await with_timeout(FallingEdge(dut.symclk), 20 * 4096 * CLK_NS, "ns")
    t1 = cocotb.utils.get_sim_time("ns")
    assert int(t1 - t0) == 4096 * CLK_NS
