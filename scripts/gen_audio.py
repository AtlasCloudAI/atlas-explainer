"""Generate all audio for an explainer: per-scene narration (TTS) + one BGM bed.

This is the piece the Atlas MCP can't do yet — every call here hits the
`generateAudio` endpoint (xai/tts-v1, minimax/music-2.6, bytedance/seed-audio-1.0),
which the MCP's image/video tools don't cover.

CLI:  python3 gen_audio.py <project_dir> [--tts | --bgm] [--force]
API:  from gen_audio import generate_tts, generate_bgm
"""
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from atlas_api import submit, poll, download, FFMPEG


def _dur(path):
    err = subprocess.run([FFMPEG, "-i", path], capture_output=True, text=True).stderr
    m = re.search(r"Duration: (\d+):(\d+):(\d+\.\d+)", err)
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3)) if m else None


def generate_tts(project_dir, i, force=False):
    cfg = json.load(open(os.path.join(project_dir, "scenes.json")))
    out = os.path.join(project_dir, "out")
    os.makedirs(out, exist_ok=True)
    mp3 = os.path.join(out, f"tts_{i}.mp3")
    scene = next((s for s in cfg["scenes"] if s["id"] == i), None)  # by id, not array index
    if scene is None:
        raise KeyError(f"no scene with id={i} in scenes.json")
    tts = cfg.get("tts", {})
    if force or not os.path.exists(mp3):
        if tts.get("engine") == "seed-audio":  # Chinese / reference-voice route
            payload = {"model": "bytedance/seed-audio-1.0",
                       "text": tts["template"].format(line=scene["narration"]),
                       "format": "mp3", "sample_rate": 44100,
                       "references": [{"speaker": tts["speaker"], "audio_data": "", "image_data": ""}]}
        else:  # default: xai/tts-v1
            payload = {"model": "xai/tts-v1", "text": scene["narration"],
                       "language": tts.get("language", "en"),
                       "voice_id": tts.get("voice_id", cfg.get("voice_id", "leo")),
                       "codec": "mp3", "sample_rate": 44100, "bit_rate": 192000,
                       "speed": tts.get("speed", 1.0), "text_normalization": True}
        print(f"tts {i}: submitting {payload['model']} ...", flush=True)
        urls = poll(submit("generateAudio", payload), interval=3, timeout=300)
        download(urls[0], mp3)
    print(f"tts {i}: OK {_dur(mp3):.2f}s", flush=True)
    return mp3


def generate_bgm(project_dir, force=False):
    cfg = json.load(open(os.path.join(project_dir, "scenes.json")))
    out = os.path.join(project_dir, "out")
    os.makedirs(out, exist_ok=True)
    mp3 = os.path.join(out, "bgm.mp3")
    if force or not os.path.exists(mp3):
        payload = {"model": "minimax/music-2.6",
                   "prompt": cfg.get("bgm_prompt",
                             "warm minimal documentary underscore, soft marimba, felt piano, "
                             "light plucked strings, gentle optimistic mood, steady 95bpm, "
                             "explainer background music, no vocals, instrumental"),
                   "is_instrumental": True, "format": "mp3",
                   "sample_rate": 44100, "bitrate": 256000}
        print("bgm: submitting minimax/music-2.6 ...", flush=True)
        urls = poll(submit("generateAudio", payload), interval=5, timeout=600)
        download(urls[0], mp3)
    print(f"bgm: OK {_dur(mp3):.2f}s", flush=True)
    return mp3


if __name__ == "__main__":
    pdir = sys.argv[1]
    force = "--force" in sys.argv
    cfg = json.load(open(os.path.join(pdir, "scenes.json")))
    if "--bgm" in sys.argv:
        generate_bgm(pdir, force)
    elif "--tts" in sys.argv:
        for s in cfg["scenes"]:
            generate_tts(pdir, s["id"], force)
    else:
        for s in cfg["scenes"]:
            generate_tts(pdir, s["id"], force)
        generate_bgm(pdir, force)
