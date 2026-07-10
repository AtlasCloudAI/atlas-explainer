"""Atlas Cloud API client + portable ffmpeg / font resolvers.

Everything the explainer pipeline needs that must work on any machine:
- media generation (generateVideo / generateAudio / generateImage) + polling
- LLM chat (OpenAI-compatible) for the headless planner
- ffmpeg path via imageio-ffmpeg's bundled binary (NEVER hardcode a path)
- cross-platform font resolution (macOS + Linux + graceful fallback)

Auth: reads ATLASCLOUD_API_KEY from the environment. Get one at
https://www.atlascloud.ai/console/api-keys
"""
import glob
import json
import os
import time
import urllib.error
import urllib.request

_TRANSIENT = (urllib.error.URLError, TimeoutError, ConnectionError, OSError)

# Two openers: one honoring env proxies (HTTP(S)_PROXY), one bypassing them.
# Some networks route api.atlascloud.ai fine through a proxy but drop TLS to the
# OSS/CDN output bucket (or vice-versa). We try one, fall back to the other, so
# downloads work on a plain machine, a proxied machine, or a flaky-proxy machine.
_OP_ENV = urllib.request.build_opener()
_OP_DIRECT = urllib.request.build_opener(urllib.request.ProxyHandler({}))
_OPENERS = [_OP_ENV, _OP_DIRECT]

API_KEY = os.environ.get("ATLASCLOUD_API_KEY", "")
MEDIA_BASE = "https://api.atlascloud.ai/api/v1/model"
LLM_BASE = "https://api.atlascloud.ai/v1"
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")  # Cloudflare blocks default urllib UA


def _require_key():
    if not API_KEY:
        raise RuntimeError(
            "Set your AtlasCloud key first:  export ATLASCLOUD_API_KEY=apikey-xxxx\n"
            "Get one at https://www.atlascloud.ai/console/api-keys")


def _req(url, payload=None, timeout=120, retries=0):
    """One HTTP call. GETs (payload is None) try env-proxy then direct, with
    numeric retries. POSTs (submit) use a SINGLE opener and no retry so a
    delivered-but-slow request can never be re-sent as a second billed job.
    HTTP 4xx is raised immediately with the response body (bad key / model /
    moderation / credit); only transport errors and 5xx fall back / retry."""
    _require_key()
    headers = {"User-Agent": UA, "Authorization": f"Bearer {API_KEY}"}
    data = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(payload).encode()
    # GETs may try both openers + numeric retries. A POST (submit) uses ONE opener
    # and no retry so a delivered-but-slow request can't create a second billed job.
    openers = _OPENERS if data is None else _OPENERS[:1]
    last = None
    for attempt in range(retries + 1):
        for op in openers:
            try:
                r = urllib.request.Request(url, data=data, headers=headers)
                with op.open(r, timeout=timeout) as resp:
                    return json.loads(resp.read().decode())
            except urllib.error.HTTPError as e:  # server responded with an error status
                body = ""
                try:
                    body = e.read().decode()[:500]
                except Exception:
                    pass
                if 400 <= e.code < 500:  # bad key / bad model / moderation / no credit — don't retry, show why
                    raise RuntimeError(f"Atlas API {e.code} {e.reason}: {body or url}")
                last = e  # 5xx: transient server error, allow retry/fallback
            except _TRANSIENT as e:
                last = e
        if attempt < retries:
            time.sleep(1.5 * (attempt + 1))
    raise last


# ---------------- media generation ----------------

def submit(endpoint, payload):
    """endpoint: generateVideo | generateAudio | generateImage  -> prediction id"""
    out = _req(f"{MEDIA_BASE}/{endpoint}", payload)
    data = out.get("data") or out
    pid = data.get("id") or data.get("prediction_id") or data.get("request_id")
    if not pid:
        raise RuntimeError(f"no prediction id in response: {out}")
    return pid


def poll(pid, interval=8, timeout=900, quiet=False):
    t0 = time.time()
    last = None
    while time.time() - t0 < timeout:
        data = (_req(f"{MEDIA_BASE}/prediction/{pid}", retries=3).get("data")) or {}
        status = (data.get("status") or "").lower()
        if status != last and not quiet:
            print(f"  [{pid[:8]}] {status} @{int(time.time()-t0)}s", flush=True)
            last = status
        if status in ("completed", "succeeded"):
            urls = data.get("outputs") or data.get("output") or []
            if isinstance(urls, str):
                urls = [urls]
            if not urls:
                raise RuntimeError(f"completed but no outputs: {data}")
            return urls
        if status in ("failed", "canceled", "cancelled", "error"):
            raise RuntimeError(f"generation failed ({pid}): {json.dumps(data)[:500]}")
        time.sleep(interval)
    raise TimeoutError(f"prediction {pid} not done in {timeout}s")


def generate(endpoint, payload, interval=8, timeout=900, quiet=False):
    """submit + poll in one call -> list of output URLs."""
    return poll(submit(endpoint, payload), interval=interval, timeout=timeout, quiet=quiet)


def download(url, dest, retries=4):
    """Download to dest, retrying transient TLS/network drops (common under
    parallel downloads from the OSS/CDN bucket). Writes atomically via .part."""
    if isinstance(url, (list, tuple)):  # tolerate poll()'s list return
        url = url[0]
    _require_key()
    last = None
    for attempt in range(retries + 1):
        for op in _OPENERS:
            try:
                r = urllib.request.Request(url, headers={"User-Agent": UA})
                tmp = dest + ".part"
                with op.open(r, timeout=300) as resp, open(tmp, "wb") as f:
                    while True:
                        chunk = resp.read(1 << 20)
                        if not chunk:
                            break
                        f.write(chunk)
                os.replace(tmp, dest)
                return dest
            except urllib.error.HTTPError as e:
                if 400 <= e.code < 500:  # 403/404 = expired 24h bucket etc. — retrying won't help
                    raise RuntimeError(f"download {e.code} {e.reason} for {url} "
                                       f"(output URLs expire ~24h after generation)")
                last = e
            except _TRANSIENT as e:
                last = e
        if attempt < retries:
            time.sleep(1.5 * (attempt + 1))
    raise last


# ---------------- LLM chat (for the headless planner) ----------------

def chat(model, messages, temperature=0.7, max_tokens=4000, timeout=180):
    out = _req(f"{LLM_BASE}/chat/completions",
               {"model": model, "messages": messages,
                "temperature": temperature, "max_tokens": max_tokens},
               timeout=timeout)
    return out["choices"][0]["message"]["content"]


# ---------------- portable ffmpeg ----------------

def ffmpeg_bin():
    """Return a runnable ffmpeg path. Prefers imageio-ffmpeg's bundled binary
    (zero system install), falls back to a system ffmpeg on PATH."""
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        from shutil import which
        p = which("ffmpeg")
        if p:
            return p
        raise RuntimeError("No ffmpeg found. Install with:  pip install imageio-ffmpeg")


FFMPEG = ffmpeg_bin()


# ---------------- cross-platform fonts ----------------

_FONT_CANDIDATES = {
    "display": [  # heavy bold for headlines / titles
        "/System/Library/Fonts/Supplemental/Arial Black.ttf",
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf",
        "C:/Windows/Fonts/ariblk.ttf",
        "C:/Windows/Fonts/arialbd.ttf",
    ],
    "body": [  # regular weight for subtitles / captions
        "/System/Library/Fonts/Helvetica.ttc",
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        "C:/Windows/Fonts/arial.ttf",
    ],
    "cjk": [  # Chinese/Japanese/Korean
        "/System/Library/Fonts/STHeiti Medium.ttc",
        "/System/Library/Fonts/PingFang.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
        "C:/Windows/Fonts/msyh.ttc",
        "C:/Windows/Fonts/simhei.ttf",
    ],
}
# extra Linux Noto globs (versioned filenames vary by distro)
_FONT_GLOBS = {
    "cjk": ["/usr/share/fonts/**/NotoSansCJK*.*", "/usr/share/fonts/**/NotoSansSC*.*"],
    "display": ["/usr/share/fonts/**/*Bold*.ttf"],
    "body": ["/usr/share/fonts/**/DejaVuSans.ttf"],
}


_WARNED_FONTS = set()
_FONT_HINT = {
    "cjk": "install a CJK font (e.g. `apt install fonts-noto-cjk`) — Chinese/Japanese text will be blank tofu without one",
    "display": "install a bold font (e.g. `apt install fonts-liberation`) — titles will use a tiny fallback",
    "body": "install a text font (e.g. `apt install fonts-dejavu`) — subtitles will use a tiny fallback",
}


def font_path(role):
    """role: 'display' | 'body' | 'cjk'  -> a usable .ttf/.ttc path, or None (PIL default)."""
    import sys as _sys
    for p in _FONT_CANDIDATES.get(role, []):
        if os.path.exists(p):
            return p
    for pat in _FONT_GLOBS.get(role, []):
        hits = glob.glob(pat, recursive=True)
        if hits:
            return sorted(hits)[0]
    if role not in _WARNED_FONTS:  # warn once per role instead of silently degrading
        _WARNED_FONTS.add(role)
        print(f"⚠️  no '{role}' font found — {_FONT_HINT.get(role, 'text may render poorly')}",
              file=_sys.stderr, flush=True)
    return None  # caller falls back to ImageFont.load_default()
