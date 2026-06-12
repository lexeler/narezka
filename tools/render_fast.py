#!/usr/bin/env python3
"""Быстрый параллельный рендер нарезки: N кусков режутся одновременно
(fast-seek + x264 ultrafast), затем lossless-склейка. Для большого числа кусков."""
import json, os, sys, subprocess, concurrent.futures as cf

src = sys.argv[1]; edl = sys.argv[2]; out = sys.argv[3]
workers = int(sys.argv[4]) if len(sys.argv) > 4 else 12
cuts = json.load(open(edl, encoding="utf-8"))
tmp = os.path.join(os.path.dirname(os.path.abspath(out)), "_render_tmp")
os.makedirs(tmp, exist_ok=True)
done = [0]

def enc(job):
    i, (a, b) = job
    seg = os.path.join(tmp, f"seg_{i:05d}.mp4")
    r = subprocess.run(["ffmpeg", "-y", "-v", "error",
        "-ss", f"{a:.3f}", "-i", src, "-t", f"{b-a:.3f}",
        "-c:v", "libx264", "-preset", "ultrafast", "-crf", "23", "-threads", "2",
        "-c:a", "aac", "-b:a", "160k", "-avoid_negative_ts", "make_zero", seg],
        capture_output=True, text=True)
    if r.returncode != 0 or not os.path.exists(seg):
        raise RuntimeError(f"seg {i} [{a}-{b}]: {r.stderr[-300:]}")
    done[0] += 1
    if done[0] % 100 == 0:
        print(f"{done[0]}/{len(cuts)} нарезано", flush=True)
    return i, seg

with cf.ThreadPoolExecutor(max_workers=workers) as ex:
    res = sorted(ex.map(enc, enumerate(cuts)))
segs = [s for _, s in res]

listf = os.path.join(tmp, "list.txt")
with open(listf, "w") as fp:
    for s in segs:
        fp.write("file '%s'\n" % os.path.abspath(s).replace("'", "'\\''"))
print("склейка...", flush=True)
subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0",
                "-i", listf, "-c", "copy", out], check=True)
for s in segs: os.remove(s)
os.remove(listf); os.rmdir(tmp)

d = float(subprocess.run(["ffprobe","-v","error","-show_entries","format=duration",
      "-of","default=nw=1:nk=1", out], capture_output=True, text=True).stdout)
print(f"ГОТОВО: {out}  {d/60:.1f} мин, {os.path.getsize(out)/1e9:.2f} ГБ, {len(cuts)} кусков")
