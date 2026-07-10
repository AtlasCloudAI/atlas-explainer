"""Assemble the final explainer: title card + scenes (ambient + narration + overlays)
+ end card, then a ducked BGM bed under everything.

CLI:  python3 assemble.py <project_dir>
API:  from assemble import assemble; assemble(project_dir) -> path to final.mp4
Output: <project_dir>/out/final.mp4  (H.264 + AAC, size from scenes.json)
"""
import json
import os
import re
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from atlas_api import FFMPEG

SCENE_DUR = 8.0
FPS = 24
VOICE_DELAY = 0.35
ENC_V = ["-c:v", "libx264", "-preset", "medium", "-crf", "19", "-pix_fmt", "yuv420p", "-r", str(FPS)]
ENC_A = ["-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2"]


def _run(args):
    p = subprocess.run(args, capture_output=True, text=True)
    if p.returncode != 0:
        print(p.stderr[-3000:])
        sys.exit(f"ffmpeg failed: {' '.join(str(a) for a in args[:8])} ...")


def _dur(path):
    err = subprocess.run([FFMPEG, "-i", path], capture_output=True, text=True).stderr
    m = re.search(r"Duration: (\d+):(\d+):(\d+\.\d+)", err)
    if not m:
        raise RuntimeError(f"could not read duration of {path} (empty/corrupt file?)")
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))


def _build_scene(i, out, ov, seg_dir, W, H, sub_margin):
    mp4 = os.path.join(out, f"scene_{i}.mp4")
    tts = os.path.join(out, f"tts_{i}.mp3")
    seg = os.path.join(seg_dir, f"seg_{i+1:02d}.mp4")
    chunks = json.load(open(os.path.join(ov, f"sub_{i}.json")))
    tdur = _dur(tts)
    scene_has_audio = "Audio:" in subprocess.run([FFMPEG, "-i", mp4], capture_output=True, text=True).stderr

    sub_start, sub_end = 0.25, min(SCENE_DUR - 0.1, VOICE_DELAY + tdur + 0.45)
    inputs = [FFMPEG, "-y", "-loglevel", "error", "-i", mp4, "-i", tts]
    if scene_has_audio:
        amb_src, aux = "[0:a]", 0
    else:
        inputs += ["-f", "lavfi", "-t", str(SCENE_DUR), "-i", "anullsrc=r=44100:cl=stereo"]
        amb_src, aux = "[2:a]", 1
    inputs += ["-i", os.path.join(ov, f"headline_{i}.png")]
    for k in range(len(chunks)):
        inputs += ["-i", os.path.join(ov, f"sub_{i}_{k}.png")]

    hl = 2 + aux
    vf = [f"[0:v]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},setsar=1[v0]",
          f"[v0][{hl}:v]overlay=36:36[v1]"]
    total = sum(len(c) for c in chunks) or 1
    t0, cur = sub_start, "[v1]"
    for k, c in enumerate(chunks):
        t1 = sub_end if k == len(chunks) - 1 else t0 + (sub_end - sub_start) * len(c) / total
        nxt = f"[v{2+k}]"
        vf.append(f"{cur}[{hl+1+k}:v]overlay=0:H-h-{sub_margin}:enable='between(t,{t0:.2f},{t1:.2f})'{nxt}")
        cur, t0 = nxt, t1
    vf.append(f"{cur}fps={FPS},format=yuv420p[vout]")

    d = int(VOICE_DELAY * 1000)
    af = (f"{amb_src}volume=0.22,aresample=44100,apad,atrim=0:{SCENE_DUR}[amb];"
          f"[1:a]silenceremove=start_periods=1:start_threshold=-50dB,"
          f"loudnorm=I=-15:TP=-1.5:LRA=11,adelay={d}|{d},aresample=44100[voice];"
          f"[amb][voice]amix=inputs=2:duration=first:normalize=0[aout]")
    _run(inputs + ["-filter_complex", ";".join(vf) + ";" + af,
                   "-map", "[vout]", "-map", "[aout]", "-t", str(SCENE_DUR)] + ENC_V + ENC_A + [seg])
    print(f"seg {i+1:02d} ok (tts {tdur:.2f}s)", flush=True)


def _build_card(img, dur, seg, W, H, fade_in=0.3, fade_out=0.35):
    _run([FFMPEG, "-y", "-loglevel", "error", "-loop", "1", "-t", str(dur), "-i", img,
          "-f", "lavfi", "-t", str(dur), "-i", "anullsrc=r=44100:cl=stereo",
          "-vf", f"scale={W}:{H},setsar=1,fade=t=in:st=0:d={fade_in},"
                 f"fade=t=out:st={dur-fade_out}:d={fade_out},fps={FPS},format=yuv420p",
          "-map", "0:v", "-map", "1:a"] + ENC_V + ENC_A + [seg])


def assemble(project_dir):
    cfg = json.load(open(os.path.join(project_dir, "scenes.json")))
    W, H = cfg.get("width", 1280), cfg.get("height", 720)
    out = os.path.join(project_dir, "out")
    ov = os.path.join(out, "overlays")
    seg_dir = os.path.join(out, "segments")
    shutil.rmtree(seg_dir, ignore_errors=True)  # never concat stale segments from a previous (longer) cut
    os.makedirs(seg_dir, exist_ok=True)
    sub_margin = 30 if H <= 720 else 110

    _build_card(os.path.join(ov, "title.jpg"), 3.0, os.path.join(seg_dir, "seg_00.mp4"), W, H)
    order = ["seg_00.mp4"]
    for s in cfg["scenes"]:
        _build_scene(s["id"], out, ov, seg_dir, W, H, sub_margin)
        order.append(f"seg_{s['id']+1:02d}.mp4")
    _build_card(os.path.join(ov, "end.jpg"), 3.2, os.path.join(seg_dir, "seg_99.mp4"), W, H, fade_in=0.4)
    order.append("seg_99.mp4")

    lst = os.path.join(seg_dir, "list.txt")
    with open(lst, "w") as f:  # explicit expected order, not a directory glob
        for s_ in order:
            f.write(f"file '{os.path.join(seg_dir, s_)}'\n")
    joined = os.path.join(out, "joined.mp4")
    _run([FFMPEG, "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", joined])

    final = os.path.join(out, "final.mp4")
    bgm = os.path.join(out, "bgm.mp3")
    total = _dur(joined)
    if os.path.exists(bgm):
        _run([FFMPEG, "-y", "-loglevel", "error", "-i", joined, "-i", bgm, "-filter_complex",
              f"[1:a]volume=0.13,atrim=0:{total},afade=t=in:st=0:d=1.2,"
              f"afade=t=out:st={total-2.2:.2f}:d=2.2,aresample=44100[b];"
              f"[0:a][b]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.95[aout]",
              "-map", "0:v", "-map", "[aout]", "-c:v", "copy"] + ENC_A + [final])
    else:
        os.replace(joined, final)
    print(f"FINAL: {final}  ({_dur(final):.1f}s, {W}x{H})", flush=True)
    return final


if __name__ == "__main__":
    assemble(sys.argv[1])
