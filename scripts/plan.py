"""Headless planner: one topic -> a complete scenes.json, via an Atlas LLM.

Lets the pipeline run end-to-end without a human (or Claude) hand-authoring the
storyboard. When driven inside Claude Code, Claude usually writes scenes.json
itself (better editorial control); this is the turnkey fallback / SaaS path.

CLI:  python3 plan.py <project_dir> "<topic>" [--scenes N] [--vertical] [--lang en]
API:  from plan import make_plan; make_plan(project_dir, topic)
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from atlas_api import chat

PLANNER_MODEL = "google/gemini-3.5-flash"

STYLE_BLOCK = (
    "Handcrafted paper-cutout stop-motion diorama, layered cardboard and construction "
    "paper with visible cut edges and paper texture, soft studio lighting, gentle "
    "stop-motion animation, muted documentary palette of kraft beige with two accent "
    "colors, premium Vox-style explainer aesthetic. Strictly NO on-screen text, letters, "
    "numbers, captions, logos or watermarks anywhere in the frame. Audio: subtle ambient "
    "foley only — absolutely no speech, no human voice, no narration, no music.")

SYS = """You are a story editor for short papercraft "explainer" videos (Vox / Kurzgesagt style).
Given a TOPIC, output a JSON storyboard. Rules, follow EXACTLY:
- Produce N scenes (you are told N). Scene 0 is the hook, the last scene is the takeaway.
- Each scene has: id (0-based int), headline (2-4 words, ALL CAPS, punchy), narration
  (ONE sentence, MAX 20 words, spoken aloud in ~6-8s), visual (a vivid papercraft scene
  description: what is built from paper, the camera move, the palette accent).
- narration must be plain spoken prose. NO numbers-as-digits that are hard to read; spell
  small numbers. Do NOT put any text/labels in the visual — describe imagery only.
- The whole thing must tell ONE coherent arc across the scenes.
- Also produce: title_lines (1-2 short ALL-CAPS lines for the title card),
  title_sub (one short subtitle line).
Output ONLY a JSON object, no markdown fence, with keys: title_lines (array),
title_sub (string), scenes (array of {id, headline, narration, visual}). Nothing else."""


def make_plan(project_dir, topic, n_scenes=6, vertical=False, lang="en"):
    os.makedirs(project_dir, exist_ok=True)
    user = f"TOPIC: {topic}\nN = {n_scenes} scenes.\nNarration language: {lang}."
    raw = chat(PLANNER_MODEL, [{"role": "system", "content": SYS},
                               {"role": "user", "content": user}],
               temperature=0.8, max_tokens=3000)
    raw = raw.strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```[a-z]*\n?|\n?```$", "", raw).strip()
    m = re.search(r"\{.*\}", raw, re.S)
    data = json.loads(m.group(0) if m else raw)

    scenes = []
    for k, s in enumerate(data["scenes"][:n_scenes]):
        scenes.append({"id": k, "headline": s["headline"].strip(),
                       "narration": s["narration"].strip(), "visual": s["visual"].strip()})
    if len(scenes) < n_scenes:  # LLM under-delivered — make it visible, don't ship a silently-short film
        import sys as _sys
        print(f"⚠️  planner returned {len(scenes)} scenes, asked for {n_scenes} — "
              f"film will be shorter. Re-run to retry, or edit scenes.json.", file=_sys.stderr, flush=True)
    cfg = {
        "topic": topic,
        "width": 720 if vertical else 1280,
        "height": 1280 if vertical else 720,
        "aspect_ratio": "9:16" if vertical else "16:9",
        "video_model": "google/gemini-omni-flash/text-to-video",
        "voice_id": "leo",
        "tts": {"language": lang},
        "bgm_prompt": ("warm cinematic documentary underscore, felt piano and light strings, "
                       "curious and optimistic, steady 95bpm, instrumental, no vocals"),
        "title_lines": [l.strip() for l in data.get("title_lines", [topic.upper()])][:2],
        "title_sub": data.get("title_sub", "AN ATLAS EXPLAINER"),
        "end_main": "MADE ON ATLAS CLOUD",
        "end_rows": ["gemini-omni-flash · xai-tts · minimax-music",
                     "one prompt in — explainer out · atlascloud.ai"],
        "style_block": STYLE_BLOCK,
        "scenes": scenes,
    }
    path = os.path.join(project_dir, "scenes.json")
    json.dump(cfg, open(path, "w"), ensure_ascii=False, indent=2)
    print(f"plan: {len(scenes)} scenes -> {path}", flush=True)
    return cfg


if __name__ == "__main__":
    pdir, topic = sys.argv[1], sys.argv[2]
    n = int(sys.argv[sys.argv.index("--scenes") + 1]) if "--scenes" in sys.argv else 6
    lang = sys.argv[sys.argv.index("--lang") + 1] if "--lang" in sys.argv else "en"
    make_plan(pdir, topic, n_scenes=n, vertical="--vertical" in sys.argv, lang=lang)
