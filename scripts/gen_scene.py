"""Generate one explainer scene clip with a text-to-video model.

CLI:  python3 gen_scene.py <project_dir> <scene_id> [--force]
API:  from gen_scene import generate_scene; generate_scene(project_dir, i)

Reads <project_dir>/scenes.json; writes <project_dir>/out/scene_<i>.mp4
(+ _grid.jpg contact sheet + .meta.json). Idempotent: skips if the mp4 already
exists unless force=True (which also rolls a fresh seed).
"""
import json
import os
import random
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from atlas_api import submit, poll, download, FFMPEG

DURATION = 8


def _probe(path):
    err = subprocess.run([FFMPEG, "-i", path], capture_output=True, text=True).stderr
    m = re.search(r"Duration: (\d+):(\d+):(\d+\.\d+)", err)
    dur = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3)) if m else None
    return {"duration": dur, "has_video": "Video:" in err, "has_audio": "Audio:" in err}


def generate_scene(project_dir, i, force=False):
    cfg = json.load(open(os.path.join(project_dir, "scenes.json")))
    out = os.path.join(project_dir, "out")
    os.makedirs(out, exist_ok=True)
    mp4 = os.path.join(out, f"scene_{i}.mp4")
    grid = os.path.join(out, f"scene_{i}_grid.jpg")
    meta_path = os.path.join(out, f"scene_{i}.meta.json")
    scene = next((s for s in cfg["scenes"] if s["id"] == i), None)  # by id, not array index
    if scene is None:
        raise KeyError(f"no scene with id={i} in scenes.json")
    prompt = scene["visual"] + "\n\nStyle: " + cfg["style_block"]

    prev = json.load(open(meta_path)) if os.path.exists(meta_path) else {}
    if not force and not os.path.exists(mp4) and prev.get("prediction_url"):
        # generated before but download failed — re-download (24h bucket), don't re-bill
        try:
            print(f"scene {i}: re-downloading cached prediction ...", flush=True)
            download(prev["prediction_url"], mp4)
        except Exception:
            pass
    if force or not os.path.exists(mp4):
        seed = random.randint(1, 2**31) if force else scene.get("seed", -1)
        payload = {
            "model": scene.get("model") or cfg.get("video_model", "google/gemini-omni-flash/text-to-video"),
            "prompt": prompt,
            "duration": scene.get("duration", DURATION),
            "aspect_ratio": cfg.get("aspect_ratio", "16:9"),
            "resolution": cfg.get("resolution", "720p"),
            "seed": seed,
        }
        if scene.get("images"):
            payload["images"] = scene["images"]
        print(f"scene {i}: submitting {payload['model']} (seed={seed}) ...", flush=True)
        urls = poll(submit("generateVideo", payload))
        json.dump({"prediction_url": urls[0], "seed": seed}, open(meta_path, "w"), indent=1)  # save before download
        download(urls[0], mp4)
    else:
        print(f"scene {i}: mp4 exists, skipping", flush=True)

    info = _probe(mp4)
    # contact-sheet is a debug nicety — never let it fail an already-downloaded (billed) scene
    try:
        subprocess.run([FFMPEG, "-y", "-loglevel", "error", "-i", mp4,
                        "-vf", "fps=4/8,scale=360:-1,tile=2x2", "-frames:v", "1", grid],
                       check=True, capture_output=True)
    except Exception as e:
        print(f"scene {i}: grid preview skipped ({e})", flush=True)
    meta = json.load(open(meta_path)) if os.path.exists(meta_path) else {}
    meta.update(info)
    json.dump(meta, open(meta_path, "w"), indent=1)
    print(f"scene {i}: OK dur={info['duration']} audio={info['has_audio']} -> {mp4}", flush=True)
    return mp4


if __name__ == "__main__":
    generate_scene(sys.argv[1], int(sys.argv[2]), force="--force" in sys.argv)
