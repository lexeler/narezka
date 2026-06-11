#!/usr/bin/env python3
"""
Превращает нарезку (нарезка_edl.json: [[start_sec,end_sec],...]) в проект,
который Premiere Pro импортирует как готовый таймлайн:

  - <папка стрима>/нарезка_премьер.xml   — Final Cut Pro 7 XML (основной формат,
        File > Import в Premiere → бин с секвенцией; куски встык на V1+A1,
        привязаны к исходному файлу, покадрово точно).
  - <папка стрима>/нарезка.edl           — CMX3600 EDL (запасной формат).

Параметры исходника (fps, разрешение, каналы аудио) берутся из самого видео
через ffprobe — генератор переносится на любой стрим.

Использование:
    python3 edl_to_premiere.py "<папка стрима>" [имя_видео.mp4]
"""
import json, os, sys, subprocess, urllib.parse
from fractions import Fraction
from xml.sax.saxutils import escape

def ffprobe(args):
    return subprocess.run(["ffprobe","-v","error",*args],
                          capture_output=True, text=True).stdout.strip()

def probe_source(path):
    g=lambda s: ffprobe(["-select_streams",s[0],"-show_entries",s[1],
                         "-of","default=noprint_wrappers=1:nokey=1",path])
    rfr   = g(("v:0","stream=r_frame_rate")) or "30/1"
    fps_f = Fraction(rfr)
    w     = int(g(("v:0","stream=width")) or 1920)
    h     = int(g(("v:0","stream=height")) or 1080)
    dur   = float(ffprobe(["-show_entries","format=duration",
                           "-of","default=noprint_wrappers=1:nokey=1",path]) or 0)
    ach   = g(("a:0","stream=channels"))
    asr   = g(("a:0","stream=sample_rate"))
    ach   = int(ach) if ach else 0
    asr   = int(asr) if asr else 48000
    # целочисленный timebase + флаг ntsc (для 29.97/59.94 и т.п.)
    tb = round(float(fps_f))
    ntsc = "FALSE" if float(fps_f) == tb else "TRUE"
    return dict(fps=float(fps_f), timebase=tb, ntsc=ntsc, w=w, h=h,
                dur=dur, ach=ach, asr=asr)

def tc(frames, tb):
    f=int(frames); ff=f%tb; s=f//tb
    return f"{s//3600:02d}:{s//60%60:02d}:{s%60:02d}:{ff:02d}"

def main():
    folder = sys.argv[1] if len(sys.argv)>1 else "."
    edl_json = os.path.join(folder,"нарезка_edl.json")
    cuts = json.load(open(edl_json,encoding="utf-8"))

    # имена кусков — из нарезка_список.txt (первая фраза), если есть
    names=[]
    lst=os.path.join(folder,"нарезка_список.txt")
    if os.path.exists(lst):
        for ln in open(lst,encoding="utf-8"):
            if "|" in ln and "–" in ln.split("|")[0]:
                names.append(ln.split("|")[1].strip())
    # видеофайл
    vid = sys.argv[2] if len(sys.argv)>2 else None
    if not vid:
        # исходник = самый большой видеофайл (рендеры нарезки мельче);
        # отсекаем уже нарезанные файлы по имени.
        vids=[f for f in os.listdir(folder)
              if f.lower().endswith((".mp4",".mov",".mkv",".ts",".flv"))
              and "нарезка" not in f.lower() and "narezka" not in f.lower()]
        if not vids:
            raise SystemExit("Не нашёл исходный видеофайл — укажи его вторым аргументом.")
        vid=max(vids, key=lambda f: os.path.getsize(os.path.join(folder,f)))
    src_path=os.path.join(folder,vid)
    S=probe_source(src_path)
    tb,ntsc,fps=S["timebase"],S["ntsc"],S["fps"]
    file_frames=round(S["dur"]*tb)

    abspath=os.path.abspath(src_path)
    pathurl="file://localhost"+urllib.parse.quote(abspath)
    fname=escape(os.path.basename(src_path))

    rate=f"<rate><timebase>{tb}</timebase><ntsc>{ntsc}</ntsc></rate>"
    tc0=(f"<timecode>{rate}<string>00:00:00:00</string><frame>0</frame>"
         f"<displayformat>NDF</displayformat></timecode>")

    has_audio = S["ach"]>0
    file_media=(f"<media><video><samplecharacteristics>{rate}"
        f"<width>{S['w']}</width><height>{S['h']}</height>"
        f"<anamorphic>FALSE</anamorphic><pixelaspectratio>square</pixelaspectratio>"
        f"<fielddominance>none</fielddominance></samplecharacteristics></video>")
    if has_audio:
        file_media+=(f"<audio><samplecharacteristics><depth>16</depth>"
            f"<samplerate>{S['asr']}</samplerate></samplecharacteristics>"
            f"<channelcount>{S['ach']}</channelcount></audio>")
    file_media+="</media>"
    file_full=(f'<file id="file-1"><name>{fname}</name><pathurl>{pathurl}</pathurl>'
               f"{rate}<duration>{file_frames}</duration>{tc0}{file_media}</file>")

    vclips=[]; aclips=[]; rec=0
    for i,(a,b) in enumerate(cuts):
        n=i+1
        sin=round(a*tb); sout=round(b*tb); dur=sout-sin
        rs=rec; re=rec+dur; rec=re
        nm=escape((names[i] if i<len(names) else f"clip {n}")[:48])
        fref = file_full if i==0 else '<file id="file-1"/>'
        link=(f"<link><linkclipref>clipitem-v{n}</linkclipref><mediatype>video</mediatype>"
              f"<trackindex>1</trackindex><clipindex>{n}</clipindex></link>")
        if has_audio:
            link+=(f"<link><linkclipref>clipitem-a{n}</linkclipref><mediatype>audio</mediatype>"
                   f"<trackindex>1</trackindex><clipindex>{n}</clipindex></link>")
        vclips.append(
            f'<clipitem id="clipitem-v{n}"><name>{n:02d} {nm}</name><enabled>TRUE</enabled>'
            f"<duration>{file_frames}</duration>{rate}<start>{rs}</start><end>{re}</end>"
            f"<in>{sin}</in><out>{sout}</out>{fref}"
            f"<sourcetrack><mediatype>video</mediatype><trackindex>1</trackindex></sourcetrack>"
            f"{link}</clipitem>")
        if has_audio:
            aclips.append(
                f'<clipitem id="clipitem-a{n}"><name>{n:02d} {nm}</name><enabled>TRUE</enabled>'
                f'<duration>{file_frames}</duration>{rate}<start>{rs}</start><end>{re}</end>'
                f'<in>{sin}</in><out>{sout}</out><file id="file-1"/>'
                f"<sourcetrack><mediatype>audio</mediatype><trackindex>1</trackindex></sourcetrack>"
                f"{link}</clipitem>")

    total=rec
    audio_media=""
    if has_audio:
        audio_media=(f"<audio><format><samplecharacteristics><depth>16</depth>"
            f"<samplerate>{S['asr']}</samplerate></samplecharacteristics></format>"
            f'<track>{"".join(aclips)}<enabled>TRUE</enabled><locked>FALSE</locked></track>'
            f"</audio>")

    xml=(f'<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE xmeml>\n<xmeml version="5">\n'
        f'<sequence id="sequence-1"><name>Нарезка — {escape(os.path.basename(folder))}</name>'
        f"<duration>{total}</duration>{rate}{tc0}<media>"
        f"<video><format><samplecharacteristics>{rate}"
        f"<width>{S['w']}</width><height>{S['h']}</height>"
        f"<anamorphic>FALSE</anamorphic><pixelaspectratio>square</pixelaspectratio>"
        f"<fielddominance>none</fielddominance></samplecharacteristics></format>"
        f'<track>{"".join(vclips)}<enabled>TRUE</enabled><locked>FALSE</locked></track></video>'
        f"{audio_media}</media></sequence>\n</xmeml>\n")

    out_xml=os.path.join(folder,"нарезка_премьер.xml")
    open(out_xml,"w",encoding="utf-8").write(xml)

    # --- CMX3600 EDL (запасной) ---
    el=["TITLE: НАРЕЗКА","FCM: NON-DROP FRAME"]
    rec=0
    for i,(a,b) in enumerate(cuts):
        sin=round(a*tb); sout=round(b*tb); dur=sout-sin
        rs=rec; re=rec+dur; rec=re
        ev=f"{i+1:03d}"
        el.append(f"{ev}  TAPE1    V     C        {tc(sin,tb)} {tc(sout,tb)} {tc(rs,tb)} {tc(re,tb)}")
        if has_audio:
            el.append(f"{ev}  TAPE1    A     C        {tc(sin,tb)} {tc(sout,tb)} {tc(rs,tb)} {tc(re,tb)}")
    open(os.path.join(folder,"нарезка.edl"),"w",encoding="utf-8").write("\n".join(el)+"\n")

    # --- валидация XML ---
    import xml.etree.ElementTree as ET
    ET.parse(out_xml)
    print(f"source: {S['w']}x{S['h']} {fps:.3f}fps (timebase {tb}, ntsc {ntsc}), "
          f"audio {S['ach']}ch/{S['asr']}Hz")
    print(f"клипов: {len(cuts)}  длина таймлайна: {total} кадров = {total/tb/60:.1f} мин")
    print(f"XML валиден (well-formed). Записано:\n  {out_xml}\n  {os.path.join(folder,'нарезка.edl')}")

if __name__=="__main__":
    main()
