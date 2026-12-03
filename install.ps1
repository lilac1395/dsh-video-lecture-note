param([switch]$CheckOnly)
$ErrorActionPreference = 'Stop'
$runtime = Join-Path $env:USERPROFILE '.dsh\video-lecture-runtime'
$python = Join-Path $runtime 'Scripts\python.exe'
$bundled = Join-Path $env:USERPROFILE '.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe'
$dsh = Join-Path $env:LOCALAPPDATA 'Programs\DeepSeek Harness\resources\runtime\cli\bin\dsh.cmd'
$profile = Join-Path $env:USERPROFILE '.dsh\profiles\desktop\package.json'
if (!(Test-Path -LiteralPath $dsh) -or !(Test-Path -LiteralPath $profile) -or !(Test-Path -LiteralPath $bundled)) {
    throw '请先安装 DeepSeek Harness Windows 桌面版并启动一次；当前支持默认的按用户安装位置。'
}
if (!(Get-Command node -ErrorAction SilentlyContinue)) { throw '缺少 Node.js，请安装 22.12 或更新版本并重开终端。' }
$nodeVersion = & node --version
if ($LASTEXITCODE -ne 0 -or $nodeVersion -notmatch '^v(\d+)\.(\d+)\.') { throw '无法读取 Node.js 版本。' }
if ([int]$Matches[1] -lt 22 -or ([int]$Matches[1] -eq 22 -and [int]$Matches[2] -lt 12)) { throw '需要 Node.js 22.12 或更新版本。' }
foreach ($tool in @('ffmpeg','ffprobe')) {
    $found = Get-Command $tool -ErrorAction SilentlyContinue
    if (!$found) {
        $packages = Join-Path $env:LOCALAPPDATA 'Microsoft\WinGet\Packages'
        $found = Get-ChildItem -Path (Join-Path $packages 'Gyan.FFmpeg*') -Filter "$tool.exe" -Recurse -ErrorAction SilentlyContinue | Select-Object -First 1
    }
    if (!$found) { throw "缺少 $tool，请安装 FFmpeg 后重试。" }
}
if ($CheckOnly) { Write-Host '环境预检通过。尚未安装或修改插件。'; exit 0 }
if (!(Test-Path $python)) {
    & $bundled -m venv $runtime
    if ($LASTEXITCODE) { throw "创建 Python 环境失败" }
}
$network = Get-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Internet Settings'
if ($network.ProxyEnable -and $network.ProxyServer -match '^[\w.-]+:\d+$') {
    $env:HTTPS_PROXY = $env:HTTP_PROXY = $env:ALL_PROXY = "http://$($network.ProxyServer)"
}
& $python -m pip install -r (Join-Path $PSScriptRoot 'requirements.txt')
if ($LASTEXITCODE) { throw "安装视频工具失败" }
$package = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'package.json') -Raw | ConvertFrom-Json
$archive = Join-Path $PSScriptRoot "dsh-video-lecture-note-$($package.version).tgz"
& npm.cmd ci --ignore-scripts --no-audit --no-fund --prefix $PSScriptRoot
if ($LASTEXITCODE) { throw '安装公式渲染器失败，请检查网络后重试。' }
& npm.cmd pack $PSScriptRoot --pack-destination $PSScriptRoot
if ($LASTEXITCODE) { throw '打包失败。' }
$persistent = Join-Path $env:USERPROFILE ".dsh\video-lecture-installer\$($package.version)"
New-Item -ItemType Directory -Path $persistent -Force | Out-Null
$stored = Join-Path $persistent (Split-Path $archive -Leaf)
Copy-Item -LiteralPath $archive -Destination $stored -Force
& $dsh plugin --profile desktop add $stored
if ($LASTEXITCODE) { throw "Harness 插件安装失败" }
Write-Host '安装完成。请完全退出 Harness，再打开新聊天使用。'
