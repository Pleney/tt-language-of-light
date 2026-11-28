#!/usr/bin/env python3
"""
Language of Light - webcam / phone-camera receiver.

Point a camera at the LED on uo_out[0], run:

    pip install opencv-python numpy
    python decode_camera.py               # camera 0, speed setting 0 (105 ms symbols)
    python decode_camera.py --speed 1     # 52 ms symbols (needs a steady 30+ fps camera)
    python decode_camera.py --video clip.mp4   # decode a recorded phone video instead

Drag a box around the LED when the window opens, then press Enter.

Frame format (one symbol per bit, LSB first):
    START(on) D0..D7 PARITY(even) STOP(off) STOP(off)   + at least one idle symbol
"""

import argparse
import time

CLK_HZ = 10_000_000
SPEED_TAP = {0: 20, 1: 19, 2: 18, 3: 17, 4: 16, 5: 14, 6: 12, 7: 10}


def symbol_seconds(speed):
    return (1 << SPEED_TAP[speed]) / CLK_HZ


class LightDecoder:
    """Turns timestamped on/off samples into bytes. Works with any frame rate
    that gives at least ~2 samples per symbol."""

    def __init__(self, sym_s):
        self.T = sym_s
        self.prev = 0
        self.prev_t = None
        self.start_t = None
        self.samples = []  # (t, level) within the current frame

    def feed(self, t, level):
        """Feed one sample; returns a decoded byte (int), an error string, or None."""
        out = None
        if self.start_t is None:
            if level and not self.prev:
                # The edge happened somewhere between the last dark sample and
                # this one; the midpoint halves the timing error.
                self.start_t = (t + self.prev_t) / 2 if self.prev_t is not None else t
                self.samples = [(t, 1)]
        else:
            self.samples.append((t, level))
            if t - self.start_t >= 11.0 * self.T:
                out = self._decode()
                self.start_t = None
        self.prev = level
        self.prev_t = t
        return out

    def _decode(self):
        def level_at(k):
            # majority of samples inside the middle half of symbol k
            lo = self.start_t + (k + 0.25) * self.T
            hi = self.start_t + (k + 0.75) * self.T
            vals = [lv for (t, lv) in self.samples if lo <= t <= hi]
            if not vals:  # very low frame rate: take nearest sample
                mid = self.start_t + (k + 0.5) * self.T
                vals = [min(self.samples, key=lambda s: abs(s[0] - mid))[1]]
            return 1 if sum(vals) * 2 >= len(vals) else 0

        bits = [level_at(k) for k in range(11)]
        value = sum(b << i for i, b in enumerate(bits[1:9]))
        if bits[9] != bin(value).count("1") % 2:
            return "parity error"
        if bits[10] != 0:
            return "framing error"
        return value


def run_camera(args):
    import cv2
    import numpy as np

    cap = cv2.VideoCapture(args.video if args.video else args.camera)
    ok, frame = cap.read()
    if not ok:
        raise SystemExit("Could not read from camera/video")
    x, y, w, h = cv2.selectROI("Select the LED, then press Enter", frame, False)
    cv2.destroyAllWindows()

    dec = LightDecoder(symbol_seconds(args.speed))
    fps = cap.get(cv2.CAP_PROP_FPS) or 30
    lo, hi = 255.0, 0.0  # auto-adapting brightness range
    n, text, t0 = 0, "", time.time()
    print(f"Symbol time {dec.T * 1000:.1f} ms, camera {fps:.0f} fps")

    while True:
        ok, frame = cap.read()
        if not ok:
            break
        n += 1
        t = n / fps if args.video else time.time() - t0
        roi = cv2.cvtColor(frame[y:y + h, x:x + w], cv2.COLOR_BGR2GRAY)
        b = float(np.percentile(roi, 95))
        lo, hi = min(lo * 0.999 + b * 0.001, b), max(hi * 0.999 + b * 0.001, b)
        level = 1 if hi - lo > 20 and b > (lo + hi) / 2 else 0
        r = dec.feed(t, level)
        if isinstance(r, int):
            ch = chr(r) if 32 <= r < 127 else f"<{r:02x}>"
            text += ch
            print(ch, end="", flush=True)
        elif r:
            print(f"[{r}]", end="", flush=True)

        cv2.rectangle(frame, (x, y), (x + w, y + h), (0, 255, 0) if level else (0, 0, 255), 2)
        cv2.putText(frame, text[-40:], (10, frame.shape[0] - 15),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2)
        cv2.imshow("Language of Light (q to quit)", frame)
        if cv2.waitKey(1) & 0xFF == ord("q"):
            break
    print()


def self_test():
    """Simulate a 30 fps camera with timing jitter watching the chip."""
    import random

    T = symbol_seconds(0)

    def frame_bits(byte):
        d = [(byte >> i) & 1 for i in range(8)]
        return [1] + d + [sum(d) % 2, 0, 0, 0]  # + 1 idle symbol, like the chip

    stream = [0] * 5
    for ch in "HELLO FROM SILICON!":
        stream += frame_bits(ord(ch))

    dec, out, t = LightDecoder(T), "", 0.0
    while t < len(stream) * T:
        r = dec.feed(t, stream[int(t / T)])
        if isinstance(r, int):
            out += chr(r)
        t += 1 / 30 + random.uniform(-0.004, 0.004)
    print("self-test decoded:", repr(out))
    assert out == "HELLO FROM SILICON!"


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--camera", type=int, default=0)
    ap.add_argument("--video", help="decode a recorded video file instead of a live camera")
    ap.add_argument("--speed", type=int, default=0, choices=range(8), help="chip speed setting (ui_in[6:4])")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    self_test() if a.self_test else run_camera(a)
