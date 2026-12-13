#!/usr/bin/env python3
import hashlib
import os
import statistics
import sys
import time

duration = float(sys.argv[1]) if len(sys.argv) > 1 else 12.0
interval = float(sys.argv[2]) if len(sys.argv) > 2 else 0.2
fb = sys.argv[3] if len(sys.argv) > 3 else "/dev/fb0"
frame_bytes = 4096 * 600

samples = []
deadline = time.monotonic() + duration
with open(fb, "rb", buffering=0) as handle:
    while time.monotonic() < deadline:
        handle.seek(0)
        data = handle.read(frame_bytes)
        if len(data) != frame_bytes:
            raise RuntimeError(f"short framebuffer read: {len(data)} != {frame_bytes}")
        digest = hashlib.sha256(data).hexdigest()
        # 32-bpp framebuffer: use the first three bytes of each pixel. Channel
        # order does not matter for a coarse fade-to-black luminance proxy.
        rgb_sum = 0
        pixels = len(data) // 4
        view = memoryview(data)
        for i in range(0, len(data), 4):
            rgb_sum += view[i] + view[i + 1] + view[i + 2]
        mean = rgb_sum / (pixels * 3)
        samples.append((time.time(), mean, digest))
        time.sleep(interval)

means = [s[1] for s in samples]
digests = {s[2] for s in samples}
print(f"samples={len(samples)}")
print(f"unique_frame_hashes={len(digests)}")
print(f"brightness_min={min(means):.3f}")
print(f"brightness_max={max(means):.3f}")
print(f"brightness_median={statistics.median(means):.3f}")
if len(digests) < 4:
    raise SystemExit("FAIL: fewer than four distinct framebuffer states observed")
if max(means) <= 5:
    raise SystemExit("FAIL: framebuffer remained effectively black")
if min(means) > max(means) * 0.40:
    raise SystemExit("FAIL: no strong fade toward black observed")
print("PASS: multiple transition frames and a strong fade-to-black were observed.")
