---
name: atlas-explainer
description: "Turn one topic into a finished narrated papercraft explainer video (Vox / Kurzgesagt style), end to end, using Atlas Cloud APIs + local ffmpeg. Use this whenever the user wants to MAKE a short explainer / faceless-documentary / narrated educational or marketing video from a topic or prompt — e.g. 'make a 1-minute video explaining X', 'turn this into an explainer', 'faceless YouTube short about Y', 'narrated video with subtitles and music'. Handles the whole flow: storyboard, AI footage (gemini-omni-flash text-to-video), narration (xai-tts), background music (minimax-music), torn-paper titles + subtitles, and final assembly into an mp4. Requires ATLASCLOUD_API_KEY."
---

# Atlas Explainer — topic → finished explainer video

A self-contained pipeline that produces a narrated, subtitled, scored short
explainer video from a single topic. Every model call goes through Atlas Cloud;
compositing is local ffmpeg (bundled via `imageio-ffmpeg`, no system install).

**Prerequisite (check first):** `ATLASCLOUD_API_KEY` must be set in the env.
If missing, tell the user to `export ATLASCLOUD_API_KEY=apikey-...`
(key at https://www.atlascloud.ai/console/api-keys) and stop.
Python deps: `pip install imageio-ffmpeg pillow` (see `scripts/requirements.txt`).

## The two ways to run

### Fast path (turnkey, no hand-authoring)
Let the built-in planner write the storyboard, then render:
```bash
python3 scripts/run.py <project_dir> --topic "how the shipping container reshaped trade"
# options: --scenes 6  --vertical (9:16)  --lang en  --force
```
That's the whole video. Good for "just make me a video about X".

### Editorial path (recommended when you, Claude, are driving)
You write a better storyboard than the planner. Do this:
1. Pick a working dir (e.g. a scratch dir). Author `<project_dir>/scenes.json`
   yourself following the schema below.
2. Render: `python3 scripts/run.py <project_dir>`

Either way the output is `<project_dir>/out/final.mp4`.

## scenes.json schema

```jsonc
{
  "topic": "…",                       // free text, for reference
  "width": 1280, "height": 720,       // 1280x720 landscape, or 720x1280 vertical
  "aspect_ratio": "16:9",             // must match w/h: "16:9" or "9:16"
  "video_model": "google/gemini-omni-flash/text-to-video",
  "voice_id": "leo",                  // xai-tts voice (leo/eve/rex/sal/ara…)
  "tts": { "language": "en" },        // or Chinese: see note below
  "bgm_prompt": "warm documentary underscore, felt piano, 95bpm, instrumental, no vocals",
  "title_lines": ["THE BOX THAT", "ATE THE WORLD"],   // 1-2 ALL-CAPS lines
  "title_sub": "AN ATLAS EXPLAINER",
  "end_main": "MADE ON ATLAS CLOUD",
  "end_rows": ["gemini-omni-flash · xai-tts · minimax-music", "atlascloud.ai"],
  "style_block": "…shared visual style for EVERY scene (see rules)…",
  "scenes": [
    { "id": 0,                                          // unique int per scene; conventionally 0,1,2…
      "headline": "THE BOX",                          // 2-4 words, ALL CAPS
      "narration": "This plain steel box quietly rebuilt the world economy.",  // ONE sentence, ≤20 words
      "visual": "A single paper shipping container on a kraft-paper stage under a warm spotlight, slow push-in." }
    // …usually 6 scenes; scene 0 = hook, last = takeaway
  ]
}
```

## Rules that make it come out right (do NOT skip)

1. **Every scene shares one `style_block`.** That's what makes 6 independently
   generated clips look like one film. Keep a consistent aesthetic + palette.
2. **No readable text inside the AI footage.** Put in `style_block`:
   *"strictly no on-screen text, letters, numbers, captions, logos or watermarks."*
   All words (titles, subtitles) are baked on afterward — AI-rendered text is garbled.
3. **No real, recognizable people.** `gemini-omni-flash` moderation blocks
   real-person likenesses (`prohibited contents`). Papercraft/objects/abstract only.
   (For real-person collage, that's the other pipeline in this repo — not this skill.)
4. **Narration ≤ 20 words per scene**, one sentence — it must fit in ~6-8s of speech.
5. **Native audio = ambience only.** Tell the model in `style_block`: *"audio: subtle
   ambient foley only — no speech, no voice, no music."* Narration + music are added later.
6. **Chinese narration:** set
   `"tts": {"engine":"seed-audio","speaker":"zh_male_taocheng_uranus_bigtts","template":"…{line}…"}`
   (xai-tts also supports many languages via `language`; seed-audio is best for Mandarin).

## After rendering — verify (don't just claim success)

`final.mp4` can't be read directly. Extract frames and inspect:
```bash
FF=$(python3 -c "import imageio_ffmpeg;print(imageio_ffmpeg.get_ffmpeg_exe())")
$FF -y -i <project_dir>/out/final.mp4 -vf "fps=1,scale=480:-1,tile=4x4" -frames:v 1 /tmp/grid.jpg
```
Read `/tmp/grid.jpg`: confirm the papercraft style is consistent, headlines/subtitles
are legible, no garbled text baked into footage, no black/empty frames. Check
`out/scene_*.meta.json` for `duration`/`has_audio`. Then hand the user `out/final.mp4`.

## Cost & timing
~$0.95 for a 6-scene 720p film (6×$0.125 video + 6×$0.015 tts + $0.112 music).
Wall-clock ~3-6 min (scenes generate in parallel). Fewer/shorter scenes cost less.

## Files
`scripts/atlas_api.py` (API client + portable ffmpeg/fonts) · `plan.py` (topic→scenes.json)
· `gen_scene.py` (t2v) · `gen_audio.py` (tts + bgm) · `make_overlays.py` (titles/subtitles)
· `assemble.py` (composite + mix) · `run.py` (orchestrator). See `HOWTO.md` for a full walkthrough.
