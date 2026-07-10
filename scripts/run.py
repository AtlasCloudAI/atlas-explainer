"""One-command orchestrator for the explainer pipeline.

  python3 run.py <project_dir>                        # scenes.json already exists
  python3 run.py <project_dir> --topic "why the sky is blue"   # plan it first
  python3 run.py <project_dir> --topic "..." --scenes 6 --vertical --lang en
  python3 run.py <project_dir> --force                # regenerate everything

Flow:  [plan?] -> (scenes t2v ∥ narration tts ∥ bgm, in parallel) -> overlays -> assemble
Output: <project_dir>/out/final.mp4

Idempotent: existing assets are reused; delete out/ or pass --force to redo.
Concurrency capped by ATLAS_MAX_WORKERS (default 8) to respect API limits.
"""
import concurrent.futures as cf
import json
import os
import sys
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gen_scene import generate_scene
from gen_audio import generate_tts, generate_bgm
from make_overlays import build_overlays
from assemble import assemble

MAX_WORKERS = int(os.environ.get("ATLAS_MAX_WORKERS", "8"))


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    project_dir = os.path.abspath(sys.argv[1])
    force = "--force" in sys.argv

    def opt(flag, default=None, cast=str):
        return cast(sys.argv[sys.argv.index(flag) + 1]) if flag in sys.argv else default

    topic = opt("--topic")
    scenes_json = os.path.join(project_dir, "scenes.json")
    if topic and (force or not os.path.exists(scenes_json)):
        from plan import make_plan
        make_plan(project_dir, topic, n_scenes=opt("--scenes", 6, int),
                  vertical="--vertical" in sys.argv, lang=opt("--lang", "en"))
    if not os.path.exists(scenes_json):
        sys.exit(f"No scenes.json in {project_dir} and no --topic given. "
                 f"Either write scenes.json or pass --topic \"...\".")

    cfg = json.load(open(scenes_json))
    ids = [s["id"] for s in cfg["scenes"]]
    print(f"== explainer: {len(ids)} scenes, {cfg.get('width',1280)}x{cfg.get('height',720)} ==", flush=True)

    # 1) all network generation in parallel: scenes (slow) + tts (fast) + bgm (medium)
    jobs = []
    with cf.ThreadPoolExecutor(max_workers=MAX_WORKERS) as ex:
        for i in ids:
            jobs.append(ex.submit(generate_scene, project_dir, i, force))
            jobs.append(ex.submit(generate_tts, project_dir, i, force))
        jobs.append(ex.submit(generate_bgm, project_dir, force))
        errors = []
        for j in cf.as_completed(jobs):
            try:
                j.result()
            except Exception as e:
                errors.append(e)
                traceback.print_exception(type(e), e, e.__traceback__)
    if errors:
        sys.exit(f"\n{len(errors)} generation job(s) failed — see tracebacks above. "
                 f"Fix (often a content-moderation block on a scene prompt) and re-run; "
                 f"completed assets are cached so only the failures re-run.")

    # 2) overlays (local) then 3) assemble (local)
    build_overlays(project_dir)
    final = assemble(project_dir)
    print(f"\n✅ DONE -> {final}", flush=True)


if __name__ == "__main__":
    main()
