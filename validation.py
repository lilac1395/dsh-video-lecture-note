"""Check renderability, never claim mathematical or source correctness."""
import json
import os
import re
import shutil
import subprocess
from pathlib import Path


def prose_only(md):
    """Mask fenced/inline code without changing line numbers or offsets."""
    def mask(match):
        return re.sub(r'[^\n]', ' ', match.group())
    md = re.sub(r'(?ms)^ {0,3}(`{3,}|~{3,})[^\n]*\n.*?^ {0,3}\1[ \t]*$', mask, md)
    return re.sub(r'(`+)(?!`).*?(?<!`)\1(?!`)', mask, md, flags=re.S)


def math_expressions(md):
    body = prose_only(md)
    formulas, errors = [], []
    start, token, offset, depth = None, None, 0, 0
    while offset < len(body):
        # A backslash is escaped iff preceded by an odd run of backslashes.
        backslashes, pos = 0, offset - 1
        while pos >= 0 and body[pos] == '\\':
            backslashes += 1
            pos -= 1
        if backslashes % 2:
            offset += 1
            continue
        if token and body[offset] in '{}':
            depth = depth+1 if body[offset]=='{' else max(0, depth-1)
            offset += 1
            continue
        # TeX permits nested math in text/tag arguments, e.g. \text{$x$}.
        if token and depth:
            offset += 1
            continue
        current = next((t for t in ('$$', '\\[', '\\]', '\\(', '\\)', '$')
                        if body.startswith(t, offset)), None)
        if current is None:
            offset += 1
            continue
        if token is None:
            if current in ('\\]', '\\)'):
                errors.append(f'第 {body.count(chr(10), 0, offset)+1} 行公式结束符没有起始符')
            else:
                start, token, depth = offset, current, 0
        elif current == {'\\[':'\\]', '\\(':'\\)'}.get(token, token):
            formulas.append({'tex':body[start+len(token):offset],
                             'display':token in ('$$', '\\['),
                             'line':body.count('\n', 0, start)+1})
            start, token = None, None
        else:
            errors.append(f'第 {body.count(chr(10), 0, offset)+1} 行数学公式定界符交错')
        offset += len(current)
    if token:
        errors.append(f'第 {body.count(chr(10), 0, start)+1} 行数学公式定界符未配对')
    return formulas, errors


def check_math(md):
    formulas, errors = math_expressions(md)
    if not formulas:
        return errors
    node = os.environ.get('DSH_NODE') or shutil.which('node')
    if not node:
        return errors + ['无法运行公式渲染检查：请安装 Node.js 22.12 或更新版本']
    try:
        result = subprocess.run([node, str(Path(__file__).with_name('math_check.mjs'))],
                                input=json.dumps(formulas), encoding='utf8',
                                capture_output=True, timeout=30, check=True)
        errors.extend(json.loads(result.stdout)['errors'])
    except (OSError, subprocess.SubprocessError, ValueError, KeyError):
        errors.append('公式渲染器不可用，请重新安装完整插件包；未跳过此项检查')
    return errors
