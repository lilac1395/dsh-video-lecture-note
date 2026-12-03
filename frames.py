import hashlib
import json
import re
from pathlib import Path

import numpy as np
from PIL import Image
from source import binary, download

HINT = re.compile(r"看这|这里|代入|黑板|第二行|图中|这个式子|代码|as you can see|this (?:line|equation|diagram|matrix)", re.I)


def sample_times(media, rows, duration):
    raw = binary("ffmpeg", "-v", "error", "-i", media, "-an", "-vf",
                 "fps=1/5,scale=72:40,format=gray", "-f", "rawvideo", "-").stdout
    samples = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 40, 72).astype(np.int16)
    if len(samples) == 0:
        return [max(0, int(duration / 2))]
    diffs = np.r_[0, np.abs(np.diff(samples, axis=0)).mean(axis=(1, 2))]
    proposed = {int(min(duration - 0.1, end + 2)) for _, end, line in rows if HINT.search(line)}
    proposed.update(range(2, max(int(duration), 3), 120))
    for idx in np.flatnonzero(diffs > 12):
        # Wait for the new slide/build to settle before taking its frame.
        end = min(int(idx) + 3, len(diffs))
        settled = int(idx) + 1
        while settled < end and diffs[settled] > 6:
            settled += 1
        proposed.add(min(int(duration - 0.1), settled * 5))
    kept = []
    last = None
    for sec in sorted(proposed):
        sec = max(0, min(sec, max(0, int(duration - 0.1))))
        current = samples[min(sec // 5, len(samples) - 1)]
        if last is None or (sec - kept[-1] >= 4 and np.abs(current - last).mean() > 3):
            kept.append(sec)
            last = current
    return kept


def extract(folder, meta, args):
    media = meta.get("media")
    if not media and meta["url"]:
        existing = [p for p in folder.glob("visual.*") if p.suffix in (".mp4",".webm",".mkv",".flv",".mov")]
        media = existing[0] if existing else download(meta["url"], folder)
    if not media:
        return {"frames": [], "warning":"只有字幕，可使用带时间戳的回看链接"}
    duration = meta["duration"]
    cursor = max(0, int(args.get("cursor", 0)))
    if args.get("seconds"):
        times = [int(float(s)) for s in args["seconds"].split(",")]
        if len(times) > 8 or any(s < 0 or s >= duration for s in times):
            raise ValueError("每次最多八帧，秒数应在视频范围内")
    else:
        cache = folder / "times.json"
        if not cache.exists():
            times = sample_times(media, meta["rows"], duration)
            cache.write_text(json.dumps(times))
        else:
            times = json.loads(cache.read_text())
    ocr = None
    result = []
    images = folder / "images"
    images.mkdir(exist_ok=True)
    for sec in times[cursor:cursor+8]:
        file = next(images.glob(f'{sec:06}-*.jpg'), None)
        reused = file is not None
        if file is None:
            data = binary("ffmpeg", "-v", "error", "-ss", sec, "-i", media, "-frames:v", "1",
                          "-vf", "scale='min(1440,iw)':-2", "-f", "image2pipe", "-c:v", "mjpeg", "-q:v", "3", "-").stdout
            if not data:
                continue
            file = images / f"{sec:06}-{hashlib.sha256(data).hexdigest()[:12]}.jpg"
            file.write_bytes(data)
        side = file.with_suffix(".json")
        if not side.exists():
            from rapidocr_onnxruntime import RapidOCR
            ocr = ocr or RapidOCR(intra_op_num_threads=2, inter_op_num_threads=1)
            lines, _ = ocr(np.asarray(Image.open(file).convert("RGB"))[:, :, ::-1].copy())
            side.write_text(json.dumps([line[1] for line in lines or []], ensure_ascii=False), encoding="utf8")
        result.append({"seconds":sec,"image":file.as_posix(),"markdown":f"![{sec} 秒画面](images/{file.name})",
                       "ocr":json.loads(side.read_text(encoding="utf8")), 'cached':reused,
                       'warning':'OCR 是候选文字，不保证公式正确；请查看原图核对。'})
    return {"frames":result,"next":cursor+8 if cursor+8 < len(times) else None}
