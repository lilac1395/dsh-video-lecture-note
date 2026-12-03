import hashlib
import json
import os
import re
import subprocess
import urllib.request
import winreg
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pysubs2
import yt_dlp

RUNTIME = Path.home() / ".dsh" / "video-lecture-runtime"
CACHE = RUNTIME / "materials"


def configure_network():
    settings = urllib.request.getproxies_registry()
    for protocol in ("http", "https"):
        if settings.get(protocol):
            os.environ[protocol.upper() + "_PROXY"] = settings[protocol]


def library():
    key = r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as handle:
        docs = winreg.QueryValueEx(handle, "Personal")[0]
    return Path(os.path.expandvars(docs)) / "视频学习资料库"


def binary(command, *args):
    from shutil import which
    exe = which(command)
    if not exe:
        candidates = Path(os.environ["LOCALAPPDATA"]).glob(
            "Microsoft/WinGet/Packages/Gyan.FFmpeg*/**/" + command + ".exe")
        exe = next(candidates, None)
    if not exe:
        raise ValueError("缺少 " + command)
    return subprocess.run([str(exe), *map(str, args)], stdin=subprocess.DEVNULL,
                          capture_output=True, check=True)


def checked_file(value, extensions):
    if not value:
        return None
    p = Path(value)
    if not p.is_absolute() or not p.is_file() or p.suffix.lower() not in extensions:
        raise ValueError("请提供本机存在的支持格式的绝对路径")
    return p.resolve()


def validate_url(url):
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or parts.username or parts.password or parts.port:
        raise ValueError("链接格式无效")
    host = parts.hostname
    if host in ("b23.tv", "youtu.be"):
        valid = re.fullmatch(r"/[\w-]+/?", parts.path)
    elif host in ("www.bilibili.com", "bilibili.com", "m.bilibili.com"):
        valid = re.fullmatch(r"/video/(BV[0-9A-Za-z]+|av\d+)/?", parts.path)
    elif host in ("www.youtube.com", "youtube.com", "m.youtube.com"):
        valid = ((parts.path == "/watch" and "v" in parse_qs(parts.query))
                 or re.fullmatch(r"/(?:shorts|live)/[\w-]+/?", parts.path))
    else:
        valid = False
    if not valid:
        raise ValueError("请提供 B站或 YouTube 单条视频的播放链接")
    return parts


def ydl(**options):
    return yt_dlp.YoutubeDL(dict(quiet=True, noprogress=True, no_warnings=True, noplaylist=True,
                                 socket_timeout=25, retries=2, cachedir=False,
                                 js_runtimes={"node": {}}, **options))


def resolve(url):
    parts = validate_url(url)
    if parts.hostname == "b23.tv":
        with urllib.request.urlopen(url, timeout=20) as response:
            url = response.geturl()
        parts = validate_url(url)
    page = max(1, int(parse_qs(parts.query).get("p", ["1"])[0]))
    with ydl(playlist_items=str(page)) as client:
        info = client.extract_info(url, download=False)
    if "entries" in info:
        info = next(iter(info["entries"]), None)
    if not info:
        raise ValueError("分 P 不存在或平台未返回视频")
    if "bilibili" in parts.hostname:
        bv = re.search(r"BV[0-9A-Za-z]+", str(info.get("webpage_url")) + " " + str(info["id"]) + " " + url)
        vid = bv[0] if bv else re.search(r"av\d+", url)[0]
        base = f"https://www.bilibili.com/video/{vid}/?p={page}"
        key = f"bili-{vid}-p{page}"
    else:
        key = "yt-" + info["id"]
        base = "https://www.youtube.com/watch?v=" + info["id"]
    return info, key, base


def cues(path):
    try:
        subs = pysubs2.load(str(path), encoding="utf-8-sig")
    except UnicodeDecodeError:
        subs = pysubs2.load(str(path), encoding="gb18030")
    result = []
    for event in sorted(subs):
        line = re.sub(r"<[^>]*>", "", event.plaintext).strip()
        if result and result[-1][2] == line:
            result[-1][1] = max(result[-1][1], event.end / 1000)
        elif line and event.end > event.start:
            result.append([event.start / 1000, event.end / 1000, line])
    return result


def platform_subs(info, folder):
    for field, kind in (("subtitles", "平台人工字幕"), ("automatic_captions", "平台自动字幕")):
        tracks = info.get(field) or {}
        lang = (info.get("language") or "").split("-")[0]
        def rank(key):
            return (not (lang and key.split("-")[0] == lang), not key.endswith("-orig"),
                    not key.startswith(("zh", "en")))
        for key in sorted(tracks, key=rank):
            if key == "live_chat":
                continue
            for track in sorted(tracks[key], key=lambda t: t.get("ext") != "vtt"):
                ext = track.get("ext")
                if ext not in ("vtt", "srt", "srt2", "ass", "json3"):
                    continue
                try:
                    with ydl() as client:
                        data = track.get("data")
                        if data is None:
                            req = yt_dlp.networking.Request(track["url"], headers=info.get("http_headers", {}))
                            with client.urlopen(req) as stream:
                                data = stream.read()
                    if ext == "json3":
                        events = json.loads(data)["events"]
                        rows = [[e["tStartMs"]/1000,(e["tStartMs"]+e.get("dDurationMs",1000))/1000,
                                 "".join(s.get("utf8","") for s in e["segs"]).strip()] for e in events if e.get("segs")]
                    else:
                        path = folder / ("source." + ("srt" if ext=="srt2" else ext))
                        path.write_bytes(data.encode() if isinstance(data,str) else data)
                        rows = cues(path)
                    rows = [r for r in rows if r[2]]
                    if rows:
                        return rows, kind + " · " + key
                except Exception:
                    continue
            # Skip machine translations of the same unavailable source.
            if field == "automatic_captions" and key.endswith("-orig"):
                break
    return [], ""


def download(url, folder, audio=False):
    stem = "audio" if audio else "visual"
    selector = "bestaudio/best" if audio else "bestvideo[height<=1080]/best[height<=1080]/best"
    with ydl(format=selector, outtmpl=str(folder / (stem + ".%(ext)s"))) as client:
        info = client.extract_info(url, download=True)
        return Path(client.prepare_filename(info))


def transcribe(media):
    from faster_whisper import WhisperModel
    modeldir = RUNTIME / "models" / "small"
    model = WhisperModel(str(modeldir) if (modeldir / "model.bin").is_file() else "small",
                         device="cpu", compute_type="int8", download_root=str(RUNTIME / "models"))
    import numpy as np
    pcm = binary("ffmpeg", "-v", "error", "-i", media, "-vn", "-ar", "16000", "-ac", "1", "-f", "f32le", "-").stdout
    segments, info = model.transcribe(np.frombuffer(pcm, dtype=np.float32), beam_size=3, vad_filter=True)
    return [[s.start, s.end, s.text.strip()] for s in segments if s.text.strip()], "本地 faster-whisper · " + info.language


def local_key(path):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return "local-" + digest.hexdigest()[:20]

