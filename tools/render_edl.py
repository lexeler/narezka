#!/usr/bin/env python3
"""
Рендер нарезки: режет исходный стрим по интервалам нарезка_edl.json
([[start,end],...] в секундах) и склеивает в один MP4.

Два метода (выбирается автоматически по числу кусков):
  - мало кусков (<=150): по-сегментно (fast-seek + перекод + concat) — быстро,
    когда куски крупные и редкие.
  - много кусков (>150, напр. «вырезание пауз»): один проход через фильтр
    select/aselect — исходник декодится один раз, без 1000+ запусков ffmpeg.

Куски режутся покадрово-точно (перекод H.264/AAC, границы не на кейфреймах).

Использование:
    python3 render_edl.py <исходник.mp4> <нарезка_edl.json> <выход.mp4> [crf] [preset]
"""
import json, os, sys, subprocess

src    = sys.argv[1]
edl    = sys.argv[2]
out    = sys.argv[3]
crf    = sys.argv[4] if len(sys.argv) > 4 else "20"
preset = sys.argv[5] if len(sys.argv) > 5 else "veryfast"

cuts = json.load(open(edl, encoding="utf-8"))
VENC = ["-c:v", "libx264", "-preset", preset, "-crf", crf, "-pix_fmt", "yuv420p"]
AENC = ["-c:a", "aac", "-b:a", "160k"]


def render_per_segment(cuts):
    tmp = os.path.join(os.path.dirname(os.path.abspath(out)), "_render_tmp")
    os.makedirs(tmp, exist_ok=True)
    segs = []
    for i, (a, b) in enumerate(cuts):
        seg = os.path.join(tmp, f"seg_{i:04d}.mp4")
        cmd = ["ffmpeg", "-y", "-v", "error", "-ss", f"{a:.3f}", "-i", src,
               "-t", f"{b-a:.3f}", *VENC, *AENC,
               "-avoid_negative_ts", "make_zero", seg]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0 or not os.path.exists(seg):
            print(f"СБОЙ сегмент {i} [{a}-{b}]: {r.stderr[-400:]}"); sys.exit(1)
        segs.append(seg)
        if (i+1) % 10 == 0 or i+1 == len(cuts):
            print(f"[{i+1}/{len(cuts)}] нарезано", flush=True)
    listf = os.path.join(tmp, "list.txt")
    with open(listf, "w") as fp:
        for s in segs:
            fp.write("file '%s'\n" % os.path.abspath(s).replace("'", "'\\''"))
    print("склейка...", flush=True)
    r = subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0",
                        "-i", listf, "-c", "copy", out], capture_output=True, text=True)
    if r.returncode != 0:
        print("СБОЙ склейки:", r.stderr[-400:]); sys.exit(1)
    for s in segs: os.remove(s)
    os.remove(listf); os.rmdir(tmp)


def render_select(cuts):
    expr = "+".join(f"between(t,{a:.3f},{b:.3f})" for a, b in cuts)
    script = (f"[0:v]select='{expr}',setpts=N/FRAME_RATE/TB[v];\n"
              f"[0:a]aselect='{expr}',asetpts=N/SR/TB[a]")
    sp = out + ".filter.txt"
    open(sp, "w").write(script)
    print(f"один проход, фильтр select ({len(cuts)} кусков)...", flush=True)
    cmd = ["ffmpeg", "-y", "-v", "error", "-stats", "-i", src,
           "-filter_complex_script", sp, "-map", "[v]", "-map", "[a]",
           *VENC, *AENC, "-movflags", "+faststart", out]
    r = subprocess.run(cmd)
    os.remove(sp)
    if r.returncode != 0:
        print("СБОЙ рендера (select)"); sys.exit(1)


if len(cuts) > 150:
    render_select(cuts)
else:
    render_per_segment(cuts)

d = float(subprocess.run(["ffprobe","-v","error","-show_entries","format=duration",
      "-of","default=nw=1:nk=1", out], capture_output=True, text=True).stdout)
exp = sum(b-a for a, b in cuts)
print(f"ГОТОВО: {out}")
print(f"длительность {d:.1f} c = {d/60:.1f} мин (ожидалось {exp/60:.1f}), "
      f"размер {os.path.getsize(out)/1e9:.2f} ГБ, кусков {len(cuts)}")
