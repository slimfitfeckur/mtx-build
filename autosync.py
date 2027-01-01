"""Print: delay_ms stretch confidence.  Usage: autosync.py video video_audio_index audio audio_index
audio_index "s0", "s1", ... means that subtitle stream is synced instead.

Audio is matched in 3 minute sections over the whole file. A result is given only when the
sections agree; if a later or earlier part needs a different delay, the times are listed instead."""
import re, subprocess, sys, threading
from concurrent.futures import ThreadPoolExecutor
import numpy as np

RATE, HOP = 8000, 80
SECTION = 180 * 100     # 3 minutes of feature values
TOLERANCE = 8           # sections agree if within 80 ms
GOOD = 8                # weakest section match that counts
RATIOS = ["", "25025/24000", "24000/25025", "1001/1000", "1000/1001", "25/24", "24/25"]


status = "Reading both audio tracks"
TIME = r"(?:(\d+):)?(\d\d):(\d\d)[,.](\d{3})"


def flatten(x):
    """Remove slow changes (a 30 second average), then normalise."""
    w = 30 * RATE // HOP
    total = np.concatenate(([0.0], np.cumsum(x, dtype=np.float64)))
    i = np.arange(len(x))
    lo, hi = np.maximum(i - w // 2, 0), np.minimum(i + w // 2, len(x))
    x = x - (total[hi] - total[lo]) / (hi - lo)
    return (x - x.mean()) / (x.std() + 1e-9)


def speech(path, index):
    """1 where the voice frequency band is loud, else 0."""
    p = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-vn", "-sn", "-dn", "-i", path, "-map", f"0:a:{index}",
                        "-af", "aresample=async=1:first_pts=0,highpass=f=300,lowpass=f=3000",
                        "-ac", "1", "-ar", str(RATE), "-f", "s16le", "-"], capture_output=True,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if p.returncode:
        sys.exit(p.stderr.decode("utf-8", "replace"))
    x = np.frombuffer(p.stdout, np.int16).astype(np.float32)
    if len(x) < RATE * 30:
        sys.exit("Need at least 30 seconds of audio.")
    level = np.log1p(np.sqrt((x[:len(x) // HOP * HOP].reshape(-1, HOP) ** 2).mean(1)))
    level = np.convolve(level, np.ones(20) / 20, mode="same")
    return flatten((level > np.percentile(level, 60)).astype(np.float64))


def subtitles(path, index):
    """1 while a subtitle line is on screen, else 0."""
    if path.lower().endswith((".srt", ".vtt")):
        with open(path, "rb") as f:
            raw = f.read()
        text = raw.decode("utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8", "replace")
    else:
        p = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-vn", "-an", "-dn", "-i", path,
                            "-map", f"0:s:{index}", "-f", "srt", "-"], capture_output=True,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if p.returncode:
            sys.exit("Could not read this subtitle. Only text subtitles work, not picture ones such as PGS. "
                     + p.stderr.decode("utf-8", "replace")[-300:])
        text = p.stdout.decode("utf-8", "replace")
    mask = np.zeros(12 * 3600 * RATE // HOP)
    count, last = 0, 0
    for m in re.finditer(TIME + r"[ \t]*-->[ \t]*" + TIME, text):
        v = [int(g or 0) for g in m.groups()]
        start, end = (v[k] * 3600 + v[k + 1] * 60 + v[k + 2] + v[k + 3] / 1000 for k in (0, 4))
        if 0 <= start < end < 12 * 3600:
            mask[int(start * RATE / HOP):int(end * RATE / HOP)] = 1
            count, last = count + 1, max(last, end)
    if count < 20:
        sys.exit("Need at least 20 subtitle lines.")
    return flatten(mask[:int((last + 30) * RATE / HOP)])


def compare(ref, other):
    """Return (delay_ms, ratio, confidence) for the best matching speed."""
    global status
    best, spectra = None, {}
    for step, ratio in enumerate(RATIOS):
        status = f"Comparing speed {step + 1} of {len(RATIOS)}"
        a, b = map(int, (ratio or "1/1").split("/"))
        n = int(len(other) * a / b)
        y = np.interp(np.arange(n) * b / a, np.arange(len(other)), other)
        y = (y - y.mean()) / (y.std() + 1e-9)
        size = 1 << (len(ref) + n).bit_length()
        if size not in spectra:
            spectra[size] = np.fft.rfft(ref, size)
        c = np.fft.irfft(spectra[size] * np.conj(np.fft.rfft(y, size)), size)
        i = int(c.argmax())
        score = c[i] / min(len(ref), n)
        if best is None or score > best[0]:
            lag = i if i < len(ref) else i - size
            best = (score, lag * 1000 * HOP // RATE, ratio, c[i] / (c.std() + 1e-9))
    return best[1], best[2], round(float(best[3]), 1)


def features(path, index):
    """How strongly new sounds start, every 10 ms, over the whole track."""
    p = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-vn", "-sn", "-dn", "-i", path, "-map", f"0:a:{index}",
                        "-af", "aresample=async=1:first_pts=0", "-ac", "1", "-ar", str(RATE), "-f", "s16le", "-"],
                       capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if p.returncode:
        sys.exit(p.stderr.decode("utf-8", "replace"))
    x = np.frombuffer(p.stdout, np.int16)
    if len(x) < RATE * 60:
        sys.exit("Need at least 1 minute of audio.")
    frames = np.lib.stride_tricks.sliding_window_view(x, 256)[::HOP]
    window = np.hanning(256).astype(np.float32)
    out, last = [], None
    for i in range(0, len(frames), 20000):  # in blocks, to save memory
        spec = np.log1p(np.abs(np.fft.rfft(frames[i:i + 20000] * window, axis=1)) / 100).astype(np.float32)
        rise = np.diff(spec, axis=0, prepend=spec[:1] if last is None else last)
        out.append(np.maximum(rise, 0).sum(1))
        last = spec[-1:]
    e = np.concatenate(out)
    e = e - np.convolve(e, np.ones(101) / 101, "same")
    return (e - e.mean()) / (e.std() + 1e-9)


def locate(ref, other, ratio, limit=None):
    """Find each section of `other` in `ref`. Returns starts, offsets, strengths (all in 10 ms)."""
    a, b = map(int, (ratio or "1/1").split("/"))
    y = np.interp(np.arange(int(len(other) * a / b)) * b / a, np.arange(len(other)), other)
    length = min(SECTION, len(y), len(ref))
    starts = np.arange(0, len(y) - length + 1, length)
    if limit and len(starts) > limit:
        starts = starts[np.linspace(0, len(starts) - 1, limit).astype(int)]
    size = 1 << (len(ref) + length).bit_length()
    spectrum = np.fft.rfft(ref, size)
    offsets, strengths = [], []
    for start in starts:
        piece = y[start:start + length]
        piece = (piece - piece.mean()) / (piece.std() + 1e-9)
        c = np.fft.irfft(spectrum * np.conj(np.fft.rfft(piece, size)), size)
        i = int(c.argmax())
        offsets.append((i if i < len(ref) else i - size) - start)
        strengths.append(c[i] / (c.std() + 1e-9))
    return starts, np.array(offsets), np.array(strengths)


def consensus(offsets, strengths):
    """The offset that most good sections share: (count, total strength, offset)."""
    best = (0, 0.0, 0.0)
    for o in offsets[strengths >= GOOD]:
        near = (np.abs(offsets - o) <= TOLERANCE) & (strengths >= GOOD)
        key = (int(near.sum()), float(strengths[near].sum()), float(np.median(offsets[near])))
        best = max(best, key)
    return best


def clock(position):
    s = int(position) * HOP // RATE
    return f"{s // 3600}:{s // 60 % 60:02}:{s % 60:02}"


def windows(ref, other, ratio, seconds=30):
    """Like locate(), for short overlapping windows, including the very end."""
    a, b = map(int, (ratio or "1/1").split("/"))
    y = np.interp(np.arange(int(len(other) * a / b)) * b / a, np.arange(len(other)), other)
    length = min(seconds * 100, len(y), len(ref))
    starts = list(range(0, len(y) - length + 1, length // 2))
    if starts[-1] != len(y) - length:
        starts.append(len(y) - length)
    return y, np.array(starts), length


def search(spectrum, size, n, piece, start):
    c = np.fft.irfft(spectrum * np.conj(np.fft.rfft(piece, size)), size)
    i = int(c.argmax())
    return (i if i < n else i - size) - start, c[i] / (c.std() + 1e-9)


def normal(x):
    return (x - x.mean()) / (x.std() + 1e-9)


def any_speed(ref, other):
    """Find a speed that is not in RATIOS: try many, then fit a line through the matches."""
    global status
    best = None
    for step, value in enumerate(range(950, 1056, 2)):
        status = f"Searching for an unusual speed ({step * 100 // 53}%)"
        ratio = f"{value}/1000"
        y, starts, length = windows(ref, other, ratio)
        starts = starts[np.linspace(0, len(starts) - 1, min(12, len(starts))).astype(int)]
        size = 1 << (len(ref) + length).bit_length()
        spectrum = np.fft.rfft(ref, size)
        found = [search(spectrum, size, len(ref), normal(y[t:t + length]), t) for t in starts]
        offsets, strengths = map(np.array, zip(*found))
        score = float(np.sort(strengths)[-6:].sum())
        if best is None or score > best[0]:
            best = (score, value / 1000, starts, offsets, strengths)
    _, value, starts, offsets, strengths = best
    good = strengths >= GOOD
    if good.sum() < 3:
        return None
    x, o = starts[good].astype(float), offsets[good].astype(float)
    # Median of all pairwise slopes, so that wrong matches do not bend the line.
    slope = np.median([(o[j] - o[i]) / (x[j] - x[i]) for i in range(len(x)) for j in range(i + 1, len(x))])
    keep = np.abs(o - slope * x - np.median(o - slope * x)) <= 30
    if keep.sum() < 3:
        return None
    slope = np.polyfit(x[keep], o[keep], 1)[0]
    return f"{round(value * (1 + slope) * 1000000)}/1000000"


def changes(ref, other, ratio, offset):
    """Check every 30 seconds. Return groups [start, end, offset] where the delay is different."""
    global status
    status = "Looking for cuts"
    y, starts, length = windows(ref, other, ratio)
    size = 1 << (len(ref) + length).bit_length()
    spectrum = np.fft.rfft(ref, size)
    found = []
    for start in starts:
        piece = normal(y[start:start + length])
        at = start + int(round(offset))
        fits = False
        for shift in range(-TOLERANCE, TOLERANCE + 1):  # quick test at the expected place
            part = ref[max(at + shift, 0):max(at + shift + length, 0)]
            if len(part) == length and np.dot(normal(part), piece) / length > 0.2:
                fits = True
                break
        if fits:
            found.append((start, offset, True))
            continue
        o, z = search(spectrum, size, len(ref), piece, start)
        if z >= GOOD:
            found.append((start, o, abs(o - offset) <= TOLERANCE))
    groups = []
    for (s1, o1, ok1), (s2, o2, ok2) in zip(found, found[1:]):
        if not ok1 and not ok2 and abs(o1 - o2) <= TOLERANCE:
            if groups and abs(groups[-1][2] - o1) <= TOLERANCE:
                groups[-1][1] = s2 + length
            else:
                groups.append([s1, s2 + length, o1])
    return groups


def verify(ref, other, ratio):
    starts, offsets, strengths = locate(ref, other, ratio)
    count, _, offset = consensus(offsets, strengths)
    total = len(starts)
    ok = count >= max(min(2, total), int(np.ceil(total * 0.3)))
    near = (np.abs(offsets - offset) <= TOLERANCE) & (strengths >= GOOD)
    return ok, count, total, offset, float(np.median(strengths[near])) if near.any() else 0.0


def match_audio(ref, other):
    global status
    scores = []
    for step, ratio in enumerate(RATIOS):
        status = f"Testing speed {step + 1} of {len(RATIOS)}"
        _, offsets, strengths = locate(ref, other, ratio, limit=10)
        scores.append((consensus(offsets, strengths)[:2], ratio))
    ratio = max(scores, key=lambda t: t[0])[1]
    status = "Checking the whole file"
    ok, count, total, offset, confidence = verify(ref, other, ratio)
    if not ok:
        unusual = any_speed(ref, other)
        if unusual:
            result = verify(ref, other, unusual)
            if result[1] > count:
                ratio, (ok, count, total, offset, confidence) = unusual, result

    odd = changes(ref, other, ratio, offset) if count else []
    if odd:
        usual = f"{round(offset * 10)} ms"
        lines = [f"{clock(a)} to {clock(b)}: {int(o) * 10} ms" for a, b, o in odd[:8]]
        sys.exit(f"The two versions are cut differently, so one delay cannot fit (stretch: {ratio or 'none'}). "
                 f"Most of the file: {usual}. Different parts (times are approximate): " + "; ".join(lines) + ".")
    if not ok:
        sys.exit(f"No reliable match: only {count} of {total} sections agree. The audio may be too different.")
    return round(offset * 1000 * HOP / RATE), ratio, round(confidence, 1)


def subtitle_changes(ref, other, ratio, delay):
    """Compare each 10 minutes of subtitles separately, to find cuts."""
    a, b = map(int, (ratio or "1/1").split("/"))
    y = np.interp(np.arange(int(len(other) * a / b)) * b / a, np.arange(len(other)), other)
    length = min(600 * 100, len(y), len(ref))
    size = 1 << (len(ref) + length).bit_length()
    spectrum = np.fft.rfft(ref, size)
    found = []
    for start in range(0, len(y) - length + 1, length // 2):
        o, z = search(spectrum, size, len(ref), normal(y[start:start + length]), start)
        if z >= GOOD:
            found.append((start, o))
    for (s1, o1), (s2, o2) in zip(found, found[1:]):
        if abs(o1 - delay / 10) > 50 and abs(o1 - o2) <= 30:
            sys.exit(f"The subtitle needs a different delay from about {clock(s1)}: {int(o1) * 10} ms there, "
                     f"{delay} ms for the file as a whole. The versions are probably cut differently.")


def find():
    global status
    if sys.argv[4].startswith("s"):
        status = "Reading the audio and subtitles"
        ref = speech(sys.argv[1], sys.argv[2])
        other = subtitles(sys.argv[3], sys.argv[4][1:])
        delay, ratio, confidence = compare(ref, other)
        subtitle_changes(ref, other, ratio, delay)
        return f'{delay} {ratio or "-"} {confidence}'
    with ThreadPoolExecutor(2) as pool:  # read both files at the same time
        jobs = [pool.submit(features, sys.argv[k], sys.argv[k + 1]) for k in (1, 3)]
        ref, other = [job.result() for job in jobs]
    delay, ratio, confidence = match_audio(ref, other)
    return f'{delay} {ratio or "-"} {confidence}'


def run_with_window():
    """Run find() while showing a progress window. Closing the window stops the search."""
    try:
        import tkinter
        from tkinter import ttk
        root = tkinter.Tk()
    except Exception:
        return find()
    done = {}

    def work():
        try:
            done["result"] = find()
        except BaseException as e:
            done["error"] = e

    def check():
        label["text"] = status
        if worker.is_alive():
            root.after(200, check)
        else:
            root.destroy()

    def cancel():
        import os
        sys.stderr.write("Cancelled.")
        sys.stderr.flush()
        os._exit(1)

    root.title("Auto sync")
    root.attributes("-topmost", True)
    root.protocol("WM_DELETE_WINDOW", cancel)
    label = ttk.Label(root, text=status, width=40)
    label.pack(padx=20, pady=(15, 5))
    bar = ttk.Progressbar(root, mode="indeterminate", length=300)
    bar.pack(padx=20)
    bar.start(15)
    ttk.Button(root, text="Cancel", command=cancel).pack(pady=10)
    worker = threading.Thread(target=work, daemon=True)
    worker.start()
    root.after(200, check)
    root.mainloop()
    if "error" in done:
        raise done["error"]
    return done["result"]


print(run_with_window())
