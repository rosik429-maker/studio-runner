#!/usr/bin/env python3
"""Собирает 4-часовую программу рождественского эфира EXB VIDEO в один файл.

Фоны — видео каминов (Pixabay), по кругу без шва; сцена меняется примерно
каждые scene_minutes минут на границе песен. Сверху — значок и «EXB VIDEO»,
снизу — «Сейчас звучит: <название>». Результат: WORK/program.mp4
(H.264 1080p30 + AAC), который stream.sh крутит на YouTube без перекодирования.
Готовые куски не пересобираются, если ничего не поменялось.
"""
import hashlib, json, os, subprocess, sys, urllib.request

SRC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # .../live
WORK = os.environ.get("EXB_WORK", "/opt/exb-live")
LIMIT = float(os.environ.get("EXB_LIMIT_SEC", "0"))                 # для проверки: обрезать каждый кусок
ONLY = int(os.environ.get("EXB_ONLY", "0"))                         # для проверки: только первые N
os.makedirs(f"{WORK}/scenes", exist_ok=True); os.makedirs(f"{WORK}/seg", exist_ok=True)
P = json.load(open(f"{SRC}/program.json"))
ENC = ["-c:v", "libx264", "-preset", "veryfast", "-profile:v", "high", "-pix_fmt", "yuv420p", "-r", "30",
       "-b:v", "4500k", "-maxrate", "4500k", "-bufsize", "9000k", "-g", "60", "-keyint_min", "60",
       "-sc_threshold", "0", "-x264-params", "nal-hrd=cbr"]


def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        print(r.stderr[-3000:]); sys.exit(f"ошибка ffmpeg: {cmd[:6]}")


def dur(p):
    return float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", p],
                                capture_output=True, text=True).stdout)


# 1. Фоны: скачать и сделать бесшовную петлю 1920×1080, 30 к/с
loops = []
for sc in P["scenes"]:
    raw, loop = f"{WORK}/scenes/{sc['id']}.mp4", f"{WORK}/scenes/loop_{sc['id']}.mp4"
    if not os.path.exists(raw):
        req = urllib.request.Request(sc["url"], headers={"User-Agent": "Mozilla/5.0"})
        open(raw, "wb").write(urllib.request.urlopen(req, timeout=300).read())
    if not os.path.exists(loop):
        D, T = dur(raw), 2.0
        run(["ffmpeg", "-v", "error", "-y", "-i", raw, "-filter_complex",
             f"[0:v]scale=1920:1080:force_original_aspect_ratio=increase,crop=1920:1080,fps=30,setsar=1,split[a][b];"
             f"[a]trim={T}:{D},setpts=PTS-STARTPTS[m];[b]trim=0:{T},setpts=PTS-STARTPTS[h];"
             f"[m][h]xfade=transition=fade:duration={T}:offset={D - 2 * T:.3f},format=yuv420p[v]",
             "-map", "[v]", "-an", "-c:v", "libx264", "-preset", "medium", "-crf", "16", loop])
    loops.append((loop, dur(loop)))
    print("фон готов:", sc["id"], round(loops[-1][1], 1), "с", flush=True)

# 2. Куски по песням
items = P["items"][:ONLY] if ONLY else P["items"]
scene_i, scene_t, segs = 0, 0.0, []
for k, it in enumerate(items):
    first_in_scene = k == 0
    if scene_t >= P["scene_minutes"] * 60:
        scene_i, scene_t, first_in_scene = (scene_i + 1) % len(loops), 0.0, True
    loop, L = loops[scene_i]
    D = min(it["dur"], LIMIT) if LIMIT else it["dur"]
    off = scene_t % L
    key = hashlib.md5(json.dumps([it, loop, round(off, 2), D, first_in_scene, ENC]).encode()).hexdigest()[:10]
    out = f"{WORK}/seg/{it['n']:02d}_{key}.mp4"
    if not os.path.exists(out):
        vf = (f"[0:v]setpts=PTS-STARTPTS[bg];[bg][2:v]overlay=0:0[t];"
              f"[3:v]format=rgba,fade=in:st=0.4:d=1:alpha=1,fade=out:st={max(D - 1.4, 0.5):.2f}:d=1:alpha=1[s];"
              f"[t][s]overlay=0:0" + (",fade=in:st=0:d=1.5" if first_in_scene else "") + ",format=yuv420p[v]")
        run(["ffmpeg", "-v", "error", "-y", "-stream_loop", "-1", "-ss", f"{off:.3f}", "-i", loop,
             "-i", f"{SRC}/{it['audio']}", "-loop", "1", "-i", f"{SRC}/overlays/top.png",
             "-loop", "1", "-i", f"{SRC}/{it['overlay']}", "-filter_complex", vf,
             "-map", "[v]", "-map", "1:a",
             "-af", f"aresample=44100,afade=in:d=0.5,afade=out:st={max(D - 1.2, 0.5):.2f}:d=1.2",
             "-t", f"{D:.3f}", *ENC, "-c:a", "aac", "-b:a", "160k", "-ar", "44100", "-ac", "2",
             "-video_track_timescale", "15360", out])
    segs.append(out); scene_t += D
    print(f"{it['n']:2d}/{len(items)} готово: {it['title']} (сцена {scene_i + 1})", flush=True)

# 3. Склеить в одну программу
lst = f"{WORK}/seg/list.txt"
open(lst, "w").write("".join(f"file '{s}'\n" for s in segs))
tmp = f"{WORK}/program.new.mp4"
run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", "-movflags", "+faststart", tmp])
os.replace(tmp, f"{WORK}/program.mp4")
for f in os.listdir(f"{WORK}/seg"):                      # убрать устаревшие куски
    p = f"{WORK}/seg/{f}"
    if f.endswith(".mp4") and p not in segs:
        os.remove(p)
print(f"Программа готова: {round(dur(WORK + '/program.mp4') / 60, 1)} мин")
