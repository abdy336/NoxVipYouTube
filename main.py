"""
Nox Player için YouTube indirme API'si (yt-dlp + FastAPI).

Programdaki dlCobalt() fonksiyonuyla uyumlu:
  POST /  {url, videoQuality, downloadMode}
    -> {"status":"tunnel","url":".../dl?t=TOKEN","filename":"..."}
  GET /dl?t=TOKEN  -> dosyayı indirir (token 10 dk geçerli)

Ortam değişkenleri:
  API_KEY   Programdaki "Api-Key" değeri (zorunlu öneri)
  SECRET    Token imzası için gizli anahtar (yoksa API_KEY kullanılır)
  BASE_URL  Genel adres (Render'da otomatik RENDER_EXTERNAL_URL kullanılır)
  MAX_SECONDS  En uzun video süresi (varsayılan 1800 = 30 dk)
"""
import base64
import hashlib
import hmac
import json
import os
import re
import shutil
import tempfile
import threading
import time

import yt_dlp
from fastapi import BackgroundTasks, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse

API_KEY = os.environ.get("API_KEY", "")
SECRET = (os.environ.get("SECRET") or API_KEY or "change-me").encode()
BASE_URL = (os.environ.get("BASE_URL") or os.environ.get("RENDER_EXTERNAL_URL") or "").rstrip("/")
MAX_SECONDS = int(os.environ.get("MAX_SECONDS", "1800"))
COOKIES_SRC = "/etc/secrets/cookies.txt"  # Render "Secret File" (isteğe bağlı)

YT_RE = re.compile(r"^https?://([\w-]+\.)?(youtube\.com|youtu\.be|youtube-nocookie\.com)/", re.I)
QUALITIES = {"144", "240", "360", "480", "720", "1080", "1440", "2160"}

# Ücretsiz planda RAM az: aynı anda tek indirme
slot = threading.Semaphore(1)

app = FastAPI(title="Nox YT API")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)


# ---------- yardımcılar ----------
def err(code: str, http: int = 200):
    return JSONResponse({"status": "error", "error": {"code": code}}, status_code=http)


def sign(payload: dict) -> str:
    raw = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode()).decode()
    sig = hmac.new(SECRET, raw.encode(), hashlib.sha256).hexdigest()[:32]
    return raw + "." + sig


def verify(token: str):
    try:
        raw, sig = token.rsplit(".", 1)
        good = hmac.new(SECRET, raw.encode(), hashlib.sha256).hexdigest()[:32]
        if not hmac.compare_digest(sig, good):
            return None
        data = json.loads(base64.urlsafe_b64decode(raw.encode()))
        return data if data.get("exp", 0) > time.time() else None
    except Exception:
        return None


def authorized(request: Request) -> bool:
    if not API_KEY:
        return True
    h = request.headers.get("authorization", "")
    key = h[8:] if h.lower().startswith("api-key ") else ""
    return hmac.compare_digest(key, API_KEY)


def safe_name(title: str) -> str:
    s = re.sub(r'[\\/:*?"<>|\r\n]+', " ", title or "video").strip()
    return (s[:80] or "video")


def cookie_file():
    if os.path.exists(COOKIES_SRC):
        dst = "/tmp/cookies.txt"
        if not os.path.exists(dst):
            shutil.copy(COOKIES_SRC, dst)
        return dst
    return None


def base_opts():
    o = {"quiet": True, "no_warnings": True, "noplaylist": True}
    c = cookie_file()
    if c:
        o["cookiefile"] = c
    return o


# ---------- yollar ----------
@app.get("/")
def health():
    return {"ok": True, "service": "nox-yt-api"}


@app.get("/status")
def status():
    found = os.path.exists(COOKIES_SRC)
    head = ""
    if found:
        try:
            head = open(COOKIES_SRC, encoding="utf-8", errors="ignore").readline().strip()[:40]
        except Exception:
            pass
    return {"cookies_found": found, "cookies_first_line": head, "yt_dlp": yt_dlp.version.__version__}


@app.post("/")
async def create(request: Request):
    if not authorized(request):
        return err("error.api.auth.key.missing", 401)
    try:
        body = await request.json()
    except Exception:
        return err("error.api.link.invalid")

    url = str(body.get("url", "")).strip()
    if not YT_RE.match(url):
        return err("error.api.link.unsupported")

    q = str(body.get("videoQuality", "720"))
    q = q if q in QUALITIES else "720"
    mode = "audio" if body.get("downloadMode") == "audio" else "video"

    try:
        with yt_dlp.YoutubeDL(base_opts()) as ydl:
            info = ydl.extract_info(url, download=False)
    except Exception as e:
        print("YT ERROR:", e, flush=True)
        msg = str(e).lower()
        if "sign in" in msg or "bot" in msg:
            return err("error.api.youtube.login")
        if "private" in msg:
            return err("error.api.content.video.private")
        if "age" in msg:
            return err("error.api.content.video.age")
        return err("error.api.content.video.unavailable")

    if (info.get("duration") or 0) > MAX_SECONDS:
        return err("error.api.content.too_long")

    token = sign({"u": url, "q": q, "m": mode, "exp": int(time.time()) + 600})
    base = BASE_URL or str(request.base_url).rstrip("/")
    ext = "mp3" if mode == "audio" else "mp4"
    return {
        "status": "tunnel",
        "url": f"{base}/dl?t={token}",
        "filename": f"{safe_name(info.get('title'))}.{ext}",
    }


@app.get("/dl")
def download(t: str, bg: BackgroundTasks):
    d = verify(t)
    if not d:
        return err("error.api.auth.jwt.missing", 403)

    if not slot.acquire(timeout=60):
        return err("error.api.rate_exceeded", 429)

    tmp = tempfile.mkdtemp(prefix="yt_")

    def cleanup():
        shutil.rmtree(tmp, ignore_errors=True)

    try:
        opts = base_opts()
        opts["outtmpl"] = os.path.join(tmp, "out.%(ext)s")
        if d["m"] == "audio":
            opts["format"] = "bestaudio/best"
            opts["postprocessors"] = [
                {"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": "192"}
            ]
            media, ext = "audio/mpeg", "mp3"
        else:
            h = d["q"]
            opts["format"] = f"bestvideo[height<={h}]+bestaudio/best[height<={h}]/best"
            opts["merge_output_format"] = "mp4"
            media, ext = "video/mp4", "mp4"

        with yt_dlp.YoutubeDL(opts) as ydl:
            ydl.download([d["u"]])

        files = os.listdir(tmp)
        if not files:
            raise RuntimeError("empty")
        path = os.path.join(tmp, files[0])
        bg.add_task(cleanup)
        return FileResponse(path, media_type=media, filename=f"video.{ext}")
    except Exception:
        cleanup()
        return err("error.api.fetch.fail", 502)
    finally:
        slot.release()
