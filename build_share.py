"""Build the Windows sharing bundle without local data or dependencies."""
import hashlib
import json
import tarfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VERSION = json.loads((ROOT / 'package.json').read_text('utf8'))['version']
PACKAGE = f'dsh-video-lecture-note-{VERSION}.tgz'
PREFIX = f'dsh-video-lecture-note-{VERSION}-Windows'

INSTALL = r'''param([switch]$CheckOnly)
$ErrorActionPreference = 'Stop'
try {
    $archive = Join-Path $PSScriptRoot '__PACKAGE__'
    $runtime = Join-Path $env:USERPROFILE '.dsh\video-lecture-runtime'
    $python = Join-Path $runtime 'Scripts\python.exe'
    $bundled = Join-Path $env:USERPROFILE '.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe'
    $dsh = Join-Path $env:LOCALAPPDATA 'Programs\DeepSeek Harness\resources\runtime\cli\bin\dsh.cmd'
    $profile = Join-Path $env:USERPROFILE '.dsh\profiles\desktop\package.json'
    if (!(Test-Path -LiteralPath $dsh) -or !(Test-Path -LiteralPath $profile) -or !(Test-Path -LiteralPath $bundled)) {
        throw '请先安装 DeepSeek Harness Windows 桌面版并启动一次，再运行此安装程序。当前支持默认的按用户安装位置。'
    }
    $node = Get-Command node -ErrorAction SilentlyContinue
    if (!$node) { throw '请先安装 Node.js 22.12 或更新版本，并重新打开此安装程序。YouTube 提取需要 JavaScript 运行时。' }
    $nodeVersion = & node --version
    if ($LASTEXITCODE -ne 0 -or $nodeVersion -notmatch '^v(\d+)\.(\d+)\.') { throw '无法读取 Node.js 版本。' }
    if ([int]$Matches[1] -lt 22 -or ([int]$Matches[1] -eq 22 -and [int]$Matches[2] -lt 12)) { throw '需要 Node.js 22.12 或更新版本。' }
    foreach ($tool in @('ffmpeg', 'ffprobe')) {
        $found = Get-Command $tool -ErrorAction SilentlyContinue
        if (!$found) {
            $packages = Join-Path $env:LOCALAPPDATA 'Microsoft\WinGet\Packages'
            $found = Get-ChildItem -Path (Join-Path $packages 'Gyan.FFmpeg*') -Filter "$tool.exe" -Recurse -ErrorAction SilentlyContinue | Select-Object -First 1
        }
        if (!$found) { throw "缺少 $tool。请按使用说明安装 FFmpeg 后重试。" }
    }
    $stream = [IO.File]::OpenRead($archive)
    $hasher = [Security.Cryptography.SHA256]::Create()
    try { $actualHash = [BitConverter]::ToString($hasher.ComputeHash($stream)).Replace('-','') }
    finally { $stream.Dispose(); $hasher.Dispose() }
    if ($actualHash -ne '__HASH__') { throw '插件包校验失败，请重新取得完整 ZIP。' }
    if ($CheckOnly) { Write-Host '环境与安装包预检通过；尚未安装或修改插件。'; exit 0 }
    $network = Get-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Internet Settings'
    if ($network.ProxyEnable -and $network.ProxyServer -match '^[\w.-]+:\d+$') {
        $env:HTTPS_PROXY = $env:HTTP_PROXY = $env:ALL_PROXY = "http://$($network.ProxyServer)"
    }
    $persistent = Join-Path $env:USERPROFILE '.dsh\video-lecture-installer\__VERSION__'
    New-Item -ItemType Directory -Path $persistent -Force | Out-Null
    $stored = Join-Path $persistent '__PACKAGE__'
    Copy-Item -LiteralPath $archive -Destination $stored -Force
    if (!(Test-Path -LiteralPath $python)) {
        & $bundled -m venv $runtime
        if ($LASTEXITCODE) { throw '创建 Python 环境失败。' }
    }
    & $python -m pip install --disable-pip-version-check -r (Join-Path $PSScriptRoot 'requirements.txt')
    if ($LASTEXITCODE) { throw '依赖安装失败，请检查网络后重试。' }
    & $dsh plugin --profile desktop add $stored
    if ($LASTEXITCODE) { throw 'Harness 插件安装失败。' }
    Write-Host '安装完成。请完全退出 DeepSeek Harness，然后重新打开，在新聊天中使用。' -ForegroundColor Green
    exit 0
} catch {
    Write-Host $_.Exception.Message -ForegroundColor Red
    exit 1
}
'''

README = '''# DeepSeek Harness 视频讲义插件 __VERSION__

适用于 Windows 10/11 x64 和 DeepSeek Harness 桌面版。将整个 ZIP 发给对方即可。

## 安装

1. 先安装 DeepSeek Harness，并启动一次，完成模型登录或配置。
2. 安装 Node.js 22.12 或更新版本，以及含 ffmpeg、ffprobe 的 FFmpeg。已装好可以跳过。
   - Node.js 官方下载 https://nodejs.org/
   - FFmpeg 安装方法 https://ffmpeg.org/download.html
   - 也可在终端执行 `winget install --id OpenJS.NodeJS.LTS -e` 和 `winget install --id Gyan.FFmpeg -e`。
3. 解压 ZIP 到一个普通文件夹，双击 `安装插件.cmd`。安装依赖需要联网。当前脚本支持 Harness 默认的按用户安装位置。
4. 出现安装完成后，完全退出 Harness 再启动，在新聊天中使用。可删除下载的 ZIP 和解压目录，供 Harness 使用的包已保存在用户目录中。

## 直接这样说

- 把 https://www.youtube.com/watch?v=fNk_zzaMoSs 整理成中文讲义，归到线性代数，保留例题和关键画面。
- 把 https://www.bilibili.com/video/BV1ys411472E/?p=2 整理成讲义。
- 用视频讲义插件整理本地视频 `D:\\课程\\第一讲.mp4`，保留板书与推导，归到高等数学。

本地文件使用完整路径，也可提供本地 SRT/VTT/ASS 字幕。无字幕时在本机运行 Whisper，首次识别可能需要下载约 460 MB 模型。B站多 P 只处理链接指定的一集。平台限制导致无法获取时，可改用已有本地文件。

## 文件位置与费用

讲义和配图保存在 Windows 文档目录的“视频学习资料库”，总索引打开最新生成版本，“版本.md”可打开旧稿与批注。相同输入复用已完成的材料，字幕更新时可要求刷新。转写模型、缓存媒体和独立 Python 环境位于用户目录 `.dsh/video-lecture-runtime`。

本包包含 KaTeX 公式渲染器。公式可渲染不代表数学正确，答案仍需独立复算。归档会保存格式检查记录。本地视频回看依赖原文件路径及阅读器支持，分享或移动媒体后需要重新关联。

转写和 OCR 在本机运行。讲义由 Harness 当前模型撰写，材料会按其设置发送给模型，模型用量按对方自己的账号计费。安装包未包含 Whisper 模型、Python 依赖、FFmpeg 或 Node.js。

## 安装失败

窗口会保留错误信息。网络失败可检查系统代理后重试。若 Harness 安装在自定义位置，需要在 install.ps1 中修改对应路径。重试会复用已经安装的依赖。
可在解压目录运行 `powershell -ExecutionPolicy Bypass -File .\\install.ps1 -CheckOnly` 只做环境与安装包预检，不修改现有插件。
'''


def build():
    archive = ROOT / PACKAGE
    expected = {'index.js', 'package.json', 'LECTURE.md', 'README.md', 'install.ps1', 'LICENSE',
                'frames.py', 'source.py', 'worker.py', 'requirements.txt', 'cordis.patch.yml',
                'validation.py', 'math_check.mjs', 'ROADMAP.md'}
    with tarfile.open(archive) as tar:
        names = tar.getnames()
        assert {n for n in names if not n.startswith('package/node_modules/')} == {'package/' + name for name in expected}
        assert 'package/node_modules/katex/dist/katex.mjs' in names
        assert 'package/node_modules/katex/LICENSE' in names
        for name in expected:
            assert tar.extractfile('package/' + name).read() == (ROOT / name).read_bytes()
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    installer = INSTALL.replace('__PACKAGE__', PACKAGE).replace('__HASH__', digest).replace('__VERSION__', VERSION)
    launcher = '@echo off\r\ncd /d "%~dp0"\r\npowershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1"\r\npause\r\n'
    output = ROOT / 'outputs'
    output.mkdir(exist_ok=True)
    target = output / (PREFIX + '.zip')
    files = {PACKAGE: archive.read_bytes(), 'install.ps1': installer.encode('utf-8-sig'),
             '安装插件.cmd': launcher.encode('ascii'),
             '使用说明.md': README.replace('__VERSION__', VERSION).encode('utf-8-sig'),
             'requirements.txt': (ROOT / 'requirements.txt').read_bytes()}
    with zipfile.ZipFile(target, 'w', zipfile.ZIP_DEFLATED) as zipped:
        for name, data in files.items():
            zipped.writestr(PREFIX + '/' + name, data)
    with zipfile.ZipFile(target) as zipped:
        assert zipped.testzip() is None
        assert len(zipped.namelist()) == 5
        assert zipped.read(PREFIX + '/' + PACKAGE) == archive.read_bytes()
        script = zipped.read(PREFIX + '/install.ps1').decode('utf-8-sig')
        assert '__HASH__' not in script and '__VERSION__' not in script
        assert 'C:\\Users\\lilac' not in script
    print(target)
    print(f'{target.stat().st_size:,} bytes; verified 5 files and original plugin contents')


if __name__ == '__main__':
    build()
