import json
import os
import re
import shutil
import sys
import uuid
from pathlib import Path
from urllib.parse import quote
from filelock import FileLock

from source import (CACHE, binary, checked_file, configure_network, cues, download,
                    library, local_key, platform_subs, resolve, transcribe, validate_url)


def write(path, content):
    temp = path.with_name("." + uuid.uuid4().hex + ".tmp")
    try:
        temp.write_text(content, encoding="utf8")
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def read_json(path):
    return json.loads(path.read_text(encoding="utf8"))


def prepare(args):
    media = checked_file(args.get("media"), {".mp4",".mkv",".webm",".mov",".flv",".m4a",".mp3",".wav",".avi",".aac",".ogg"})
    subs = checked_file(args.get("subtitle"), {".srt",".vtt",".ass",".ssa"})
    url = args.get("url", "").strip()
    info, key, base = {}, "", ""
    if url:
        validate_url(url)
        if not (media or subs):
            info, key, base = resolve(url)
        else:
            # A supplied export must work even when the platform is inaccessible.
            from urllib.parse import urlsplit, parse_qs
            parts = urlsplit(url)
            vid = re.search(r"/video/(BV[0-9A-Za-z]+|av\d+)", parts.path)
            if vid:
                page = max(1, int(parse_qs(parts.query).get("p", ["1"])[0]))
                key, base = f"bili-{vid[1]}-p{page}", f"https://www.bilibili.com/video/{vid[1]}/?p={page}"
            elif parts.hostname != "b23.tv":
                ident = parse_qs(parts.query).get("v", [parts.path.rstrip("/").split("/")[-1]])[0]
                if not re.fullmatch(r"[\w-]{11}", ident):
                    raise ValueError("YouTube 视频编号无效")
                key, base = "yt-"+ident, "https://www.youtube.com/watch?v="+ident
            else:
                info, key, base = resolve(url)
    elif not (media or subs):
        raise ValueError("请提供视频链接、本地媒体或字幕")
    if not key:
        key = local_key(media or subs)
    folder = CACHE / uuid.uuid4().hex
    folder.mkdir(parents=True)
    try:
        title = info.get("title") or (media or subs).stem
        rows, origin = (cues(subs), "本地字幕") if subs else platform_subs(info, folder)
        if not rows:
            if not args.get("asr"):
                return {"needs_asr":True,"message":"没有可用字幕。首次本地识别需下载约 460 MB 的 small 模型。告知用户后以 asr=true 重试。"}
            audio = media or download(base, folder, audio=True)
            rows, origin = transcribe(audio)
        if not rows:
            raise ValueError("没有识别到可用语音，请导入字幕")
        duration = info.get("duration") or max(r[1] for r in rows)
        if media:
            duration = float(binary("ffprobe","-v","error","-show_entries","format=duration",
                                    "-of","csv=p=0",media).stdout.strip())
        meta = dict(title=title,key=key,url=base,media=str(media) if media else "",source=origin,
                    duration=duration,rows=sorted(rows))
        write(folder/"material.json", json.dumps(meta,ensure_ascii=False))
        return {"job":folder.name,"title":title,"source":origin,"duration":duration,"cues":len(rows)}
    finally:
        if not (folder/"material.json").exists():
            shutil.rmtree(folder)


def link(meta, sec):
    if meta["url"]:
        return meta["url"] + "&t=" + str(sec) + ("s" if meta["key"].startswith("yt-") else "")
    if meta["media"]:
        return Path(meta["media"]).as_uri() + "#t=" + str(sec)
    return "#t-" + str(sec)


def read(meta, args):
    start = max(0,int(args.get("cursor",0)))
    result, size = [], 0
    for begin,end,line in meta["rows"][start:]:
        sec = int(begin)
        result.append({"start":begin,"end":end,"text":line,"link":f"[{sec//60}:{sec%60:02d}]({link(meta,sec)})"})
        size += len(line)
        if size >= 4500 or len(result) >= 65:
            break
    cursor = start+len(result)
    return {"source":meta["source"],"cues":result,"next":cursor if cursor<len(meta["rows"]) else None}


def image_paths(md):
    # An image caption can contain mathematical lists such as [1,2] + [3,-1].
    md = re.sub(r"`{3}.*?`{3}", "", md, flags=re.S)
    return re.findall(r"!\[(?:[^\]\n]|\](?!\())*\]\(([^)\n]+)\)", md)


def check(folder, meta, md):
    errors = []
    if not md.strip().startswith("# ") or not re.search(r"^## ", md, re.M):
        errors.append("需要标题与知识点小节")
    body = re.sub(r"\x60{3}.*?\x60{3}|\x60[^\x60\n]*\x60", "", md, flags=re.S)
    if len(re.findall(r"(?<!\\)\$\$", body)) % 2 or len(re.findall(r"(?<![\\$])\$(?!\$)", body)) % 2:
        errors.append("数学公式定界符未配对")
    if md.count(chr(96)*3) % 2:
        errors.append("代码围栏未闭合")
    for image in image_paths(md):
        if not re.fullmatch(r"images/\d+-[0-9a-f]{12}\.jpg",image) or not (folder/image).is_file():
            errors.append("图片路径无效：" + image)
    links = re.findall(r"(?<!!)\[[^\]]*\]\(([^)]+)\)",md)
    prefix, suffix = link(meta,0).rsplit("0",1)
    valid = []
    for dest in links:
        match = re.fullmatch(re.escape(prefix)+r"(\d+)"+re.escape(suffix), dest)
        if match and int(match[1]) <= meta["duration"]:
            valid.append(int(match[1]))
        elif re.search(r"[?&#]t[=-]",dest):
            errors.append("回看链接的视频、分 P 或时间无效")
    if not valid:
        errors.append("需要至少一个材料中的时间戳链接")
    if not ("自测" in md and "答案" in md):
        errors.append("缺少自测与参考答案")
    return errors


def safe(value):
    value = re.sub(r'[\x00-\x1f<>:"/\\|?*\[\]#]', "_", str(value)).strip(" .")[:65].rstrip(" .")
    if re.match(r"^(CON|NUL|PRN|AUX|COM\d|LPT\d)(\.|$)",value,re.I):
        value = "_" + value
    return value or "待分类"


def archive(folder, meta, args):
    md = args["markdown"].strip()
    errors = check(folder,meta,md)
    if errors:
        return {"saved":False,"errors":errors}
    root = library()
    root.mkdir(parents=True,exist_ok=True)
    with FileLock(str(root/".archive.lock"),timeout=60):
        db = root/".lectures.json"
        records = read_json(db) if db.exists() else {}
        entry = records.get(meta["key"],{})
        topic = entry.get("topic") or safe(args.get("topic") or "待分类")
        relative = entry.get("dir") or str(Path(topic)/(safe(meta["title"])+" ["+safe(meta["key"])+"]"))
        dest = root/relative
        dest.mkdir(parents=True,exist_ok=True)
        for image in set(image_paths(md)):
            if not re.fullmatch(r"images/\d+-[0-9a-f]{12}\.jpg", image):
                continue
            (dest/"images").mkdir(exist_ok=True)
            shutil.copyfile(folder/image,dest/image)
        if not meta["url"] and not meta["media"]:
            md += "\n\n## 字幕定位\n\n" + "\n\n".join(
                f'<a id="t-{int(begin)}"></a>**{int(begin)//60}:{int(begin)%60:02d}** {text}'
                for begin,_,text in meta["rows"])
        note = dest/"讲义.md"
        new = md+"\n\n---\n材料来源："+meta["source"]+"\n"
        import hashlib
        digest = lambda data: hashlib.sha256(data).hexdigest()
        edited = note.exists() and digest(note.read_bytes()) != entry.get("hash")
        if edited:
            note = dest/("讲义-新版-"+uuid.uuid4().hex[:8]+".md")
        write(note,new)
        records[meta["key"]] = dict(dir=relative,topic=topic,title=meta["title"],
                                    hash=entry.get("hash") if edited else digest(note.read_bytes()))
        write(db,json.dumps(records,ensure_ascii=False,indent=2))
        lines = ["# 视频学习资料库"]
        topics = sorted({r["topic"] for r in records.values()})
        for group in topics:
            lines += ["", "## "+group, ""]
            for r in sorted(records.values(),key=lambda x:x["title"]):
                if r["topic"] == group:
                    target = quote((Path(r["dir"])/"讲义.md").as_posix())
                    lines.append(f'- [{safe(r["title"])}]({target})')
        write(root/"索引.md","\n".join(lines)+"\n")
        return {"saved":True,"note":str(note),"index":str(root/"索引.md"),"protected_edits":edited}


def dispatch(action,args):
    configure_network()
    if action=="prepare":
        return prepare(args)
    job = args.get("job","")
    if not re.fullmatch(r"[a-f0-9]{32}", job):
        raise ValueError("材料编号无效")
    folder = CACHE/job
    meta = read_json(folder/"material.json")
    if action=="read":
        return read(meta,args)
    if action=="frames":
        from frames import extract
        with FileLock(str(folder/".frames.lock"),timeout=600):
            return extract(folder,meta,args)
    if action=="check":
        return {"errors":check(folder,meta,args["markdown"])}
    if action=="archive":
        return archive(folder,meta,args)
    raise ValueError("未知工具")


if __name__ == "__main__":
    try:
        output = dispatch(sys.argv[1],json.load(sys.stdin))
    except Exception as exc:
        message = re.sub(r"https?://\S+", "[链接]", str(exc))[:500]
        output = {"error":message,"recovery":"可重试，或提供已取得的本地字幕或媒体文件。"}
    print(json.dumps(output,ensure_ascii=False))
