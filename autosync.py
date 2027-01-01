"""Print: delay_ms stretch confidence.  Usage: autosync.py video video_audio_index audio audio_index"""
import subprocess, sys, threading
from concurrent.futures import ThreadPoolExecutor
import numpy as np

RATE, HOP = 8000, 80
QUICK, FULL = 600, 1500  # seconds compared: first try, and retry when doubtful
RATIOS = ["", "25025/24000", "24000/25025", "1001/1000", "1000/1001", "25/24", "24/25"]


def envelope(path, index, seconds):
    p = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-vn", "-sn", "-dn", "-i", path, "-map", f"0:a:{index}", "-t", str(seconds),
                        "-af", "aresample=async=1:first_pts=0", "-ac", "1", "-ar", str(RATE), "-f", "s16le", "-"], capture_output=True,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if p.returncode:
        sys.exit(p.stderr.decode("utf-8", "replace"))
    x = np.frombuffer(p.stdout, np.int16).astype(np.float32)
    if len(x) < RATE * 30:
        sys.exit("Need at least 30 seconds of audio.")
    e = np.log1p(np.sqrt((x[:len(x) // HOP * HOP].reshape(-1, HOP) ** 2).mean(1)))
    e = np.maximum(np.diff(e, prepend=e[0]), 0)  # where sounds start
    return (e - e.mean()) / (e.std() + 1e-9)


status = "Reading both audio tracks"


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


def find():
    global status
    for seconds in (QUICK, FULL):
        with ThreadPoolExecutor(2) as pool:  # read both files at the same time
            jobs = [pool.submit(envelope, sys.argv[k], sys.argv[k + 1], seconds) for k in (1, 3)]
            ref, other = [job.result() for job in jobs]
        delay, ratio, confidence = compare(ref, other)
        longer_exists = max(len(ref), len(other)) >= (seconds - 1) * RATE // HOP
        if confidence >= 8 or not longer_exists:
            break
        status = "Doubtful match, reading more audio"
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
