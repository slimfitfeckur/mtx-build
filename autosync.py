"""Print: delay_ms stretch confidence.  Usage: autosync.py video video_audio_index audio audio_index"""
import subprocess, sys
import numpy as np

RATE, HOP, SECONDS = 8000, 80, 1500
RATIOS = ["", "25025/24000", "24000/25025", "1001/1000", "1000/1001", "25/24", "24/25"]


def envelope(path, index):
    p = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-map", f"0:a:{index}", "-t", str(SECONDS),
                        "-ac", "1", "-ar", str(RATE), "-f", "s16le", "-"], capture_output=True)
    if p.returncode:
        sys.exit(p.stderr.decode("utf-8", "replace"))
    x = np.frombuffer(p.stdout, np.int16).astype(np.float32)
    if len(x) < RATE * 30:
        sys.exit("Need at least 30 seconds of audio.")
    e = np.log1p(np.sqrt((x[:len(x) // HOP * HOP].reshape(-1, HOP) ** 2).mean(1)))
    e = np.maximum(np.diff(e, prepend=e[0]), 0)  # where sounds start
    return (e - e.mean()) / (e.std() + 1e-9)


ref = envelope(sys.argv[1], sys.argv[2])
other = envelope(sys.argv[3], sys.argv[4])
best = None
for ratio in RATIOS:
    a, b = map(int, (ratio or "1/1").split("/"))
    n = int(len(other) * a / b)
    y = np.interp(np.arange(n) * b / a, np.arange(len(other)), other)
    y = (y - y.mean()) / (y.std() + 1e-9)
    size = 1 << (len(ref) + n).bit_length()
    c = np.fft.irfft(np.fft.rfft(ref, size) * np.conj(np.fft.rfft(y, size)), size)
    i = int(c.argmax())
    score = c[i] / min(len(ref), n)
    if best is None or score > best[0]:
        lag = i if i < len(ref) else i - size
        best = (score, lag * 1000 * HOP // RATE, ratio, c[i] / (c.std() + 1e-9))
print(best[1], best[2] or "-", round(float(best[3]), 1))
