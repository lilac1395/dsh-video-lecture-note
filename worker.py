import json
import os
import re
import shutil
import sys
import uuid
import hashlib
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote
from filelock import FileLock
from validation import check_math, prose_only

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
    # File stats invalidate ordinary edits without rehashing an entire video on a hit.
    # Explicit refresh handles remote subtitle updates and metadata-preserving edits.
    identity = {'schema': 1, 'url': args.get('url', '').strip()}
    if identity['url']:
        validate_url(identity['url'])
    for field, extensions in (
        ('media', {'.mp4','.mkv','.webm','.mov','.flv','.m4a','.mp3','.wav','.avi','.aac','.ogg'}),
        ('subtitle', {'.srt','.vtt','.ass','.ssa'}),
    ):
        path = checked_file(args.get(field), extensions)
        if path:
            stat = path.stat()
            identity[field] = [str(path), stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns]
    request = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
    requests = CACHE / '.requests'
    requests.mkdir(parents=True, exist_ok=True)
    pointer = requests / (request + '.json')
    with FileLock(str(pointer.with_suffix('.lock')), timeout=3600):
        if pointer.exists() and not args.get('refresh'):
            try:
                job = read_json(pointer)['job']
                if re.fullmatch(r'[a-f0-9]{32}', job):
                    meta = read_json(CACHE/job/'material.json')
                    if meta.get('rows'):
                        return prepared_result(CACHE/job, meta, cached=True)
            except (OSError, ValueError, KeyError, TypeError):
                pass
        result = prepare_new(args)
        if result.get('job') and not result.get('needs_asr'):
            write(pointer, json.dumps({'job':result['job']}))
        return result


def prepared_result(folder, meta, cached=False):
    return {'job':folder.name, 'title':meta['title'], 'source':meta['source'],
            'duration':meta['duration'], 'cues':len(meta['rows']), 'cached':cached}


def prepare_new(args):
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
        title = info.get("title") or ((media or subs).stem if media or subs else key)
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
        return prepared_result(folder, meta)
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
    limit = min(200, max(1, int(args.get('limit', 65))))
    max_chars = min(16000, max(500, int(args.get('max_chars', 4500))))
    result, size = [], 0
    for begin,end,line in meta["rows"][start:]:
        sec = int(begin)
        result.append({"start":begin,"end":end,"text":line,"link":f"[{sec//60}:{sec%60:02d}]({link(meta,sec)})"})
        size += len(line)
        if size >= max_chars or len(result) >= limit:
            break
    cursor = start+len(result)
    return {"source":meta["source"],"cues":result,"next":cursor if cursor<len(meta["rows"]) else None,
            "total":len(meta['rows']), "read_until":cursor}


def evidence(meta, seconds):
    times = [float(s) for s in seconds.split(',')]
    if not times or len(times) > 8 or any(not 0 <= s < meta['duration'] for s in times):
        raise ValueError('每次最多八个时间点，秒数应在视频范围内')
    result = []
    for sec in times:
        rows = [dict(start=a, end=b, text=t) for a,b,t in meta['rows']
                if b >= sec-10 and a <= sec+10]
        result.append({'seconds':sec, 'link':link(meta,int(sec)), 'cues':rows,
                       'warning': '需核对这些原文是否支持讲义内容；空白表示附近没有字幕'})
    return {'source':meta['source'], 'evidence':result, 'content_verified':False}


def image_paths(md):
    # An image caption can contain mathematical lists such as [1,2] + [3,-1].
    md = re.sub(r"`{3}.*?`{3}", "", md, flags=re.S)
    return re.findall(r"!\[(?:[^\]\n]|\](?!\())*\]\(([^)\n]+)\)", md)


def check(folder, meta, md):
    errors = []
    if not md.strip().startswith("# ") or not re.search(r"^## ", md, re.M):
        errors.append("需要标题与知识点小节")
    errors.extend(check_math(md))
    if md.count(chr(96)*3) % 2:
        errors.append("代码围栏未闭合")
    for image in image_paths(md):
        if not re.fullmatch(r"images/\d+-[0-9a-f]{12}\.jpg",image) or not (folder/image).is_file():
            errors.append("图片路径无效：" + image)
    links = re.findall(r"(?<!!)\[[^\]]*\]\(([^)]+)\)",prose_only(md))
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


def review(folder, meta, md):
    errors = check(folder, meta, md)
    warnings = ['本检查验证公式可渲染、图片和链接格式，不验证数学结论、答案或引用含义。']
    if meta.get('media') and not meta.get('url'):
        warnings.append('回看使用本机媒体绝对路径；移动媒体或分享讲义后需重新关联，跳转取决于阅读器。')
    return {'errors':errors, 'warnings':warnings, 'format_passed':not errors,
            'content_verified':False}


def safe(value):
    value = re.sub(r'[\x00-\x1f<>:"/\\|?*\[\]#]', "_", str(value)).strip(" .")[:65].rstrip(" .")
    if re.match(r"^(CON|NUL|PRN|AUX|COM\d|LPT\d)(\.|$)",value,re.I):
        value = "_" + value
    return value or "待分类"


def natural_title(value):
    return [int(part) if part.isdigit() else part.casefold()
            for part in re.split(r'(\d+)', value)]


def write_indexes(root, records):
    lines = ['# 视频学习资料库']
    for group in sorted({r['topic'] for r in records.values()}):
        lines += ['', '## '+group, '']
        for entry in sorted(records.values(), key=lambda r:natural_title(r['title'])):
            if entry['topic'] != group:
                continue
            directory = Path(entry['dir'])
            latest = entry.get('latest', '讲义.md')
            target = quote((directory/latest).as_posix())
            versions = quote((directory/'版本.md').as_posix())
            text = f'- [{safe(entry["title"])}]({target})'
            if (root/directory/'版本.md').exists():
                text += f' · [历史版本与批注]({versions})'
            lines.append(text)
    write(root/'索引.md', '\n'.join(lines)+'\n')


def archive(folder, meta, args):
    md = args["markdown"].strip()
    report = review(folder,meta,md)
    if report['errors']:
        return {"saved":False, **report}
    root = library()
    root.mkdir(parents=True,exist_ok=True)
    with FileLock(str(root/".archive.lock"),timeout=60):
        db = root/".lectures.json"
        records = read_json(db) if db.exists() else {}
        entry = records.get(meta["key"],{})
        topic = safe(args['topic']) if args.get('topic') else entry.get('topic', '待分类')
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
        digest = lambda data: hashlib.sha256(data).hexdigest()
        edited = note.exists() and digest(note.read_bytes()) != entry.get("hash")
        versions = entry.get('versions', [])
        if note.exists() and not any(v['file']=='讲义.md' for v in versions):
            versions.append({'file':'讲义.md', 'updated':'旧版'})
        if edited:
            note = dest/("讲义-新版-"+uuid.uuid4().hex[:8]+".md")
        write(note,new)
        now = datetime.now(timezone.utc).isoformat(timespec='seconds')
        versions = [v for v in versions if v['file'] != note.name]
        versions.append({'file':note.name, 'updated':now})
        report['checked_at'] = now
        report['note_sha256'] = digest(note.read_bytes())
        write(note.with_suffix('.检查.json'), json.dumps(report,ensure_ascii=False,indent=2))
        records[meta["key"]] = dict(dir=relative,topic=topic,title=meta["title"],
                                    hash=entry.get("hash") if edited else digest(note.read_bytes()),
                                    latest=note.name, versions=versions, updated=now)
        write(db,json.dumps(records,ensure_ascii=False,indent=2))
        history = ['# '+safe(meta['title'])+' · 版本', '',
                   '总索引指向最新生成版本；旧稿和手写批注可从这里打开。', '']
        for version in reversed(versions):
            label = '最新生成' if version['file']==note.name else '保留版本'
            history.append(f'- [{label} · {version["updated"]}]({quote(version["file"])})')
        write(dest/'版本.md', '\n'.join(history)+'\n')
        write_indexes(root, records)
        return {"saved":True,"note":str(note),"index":str(root/"索引.md"),
                "versions":str(dest/'版本.md'),"protected_edits":edited,
                'report':str(note.with_suffix('.检查.json')), **report}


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
    if action=='evidence':
        return evidence(meta,args['seconds'])
    if action=="frames":
        from frames import extract
        with FileLock(str(folder/".frames.lock"),timeout=600):
            return extract(folder,meta,args)
    if action=="check":
        return review(folder,meta,args['markdown'])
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
