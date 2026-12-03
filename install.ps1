$ErrorActionPreference = 'Stop'
$runtime = Join-Path $env:USERPROFILE '.dsh\video-lecture-runtime'
$python = Join-Path $runtime 'Scripts\python.exe'
$bundled = Join-Path $env:USERPROFILE '.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe'
$dsh = Join-Path $env:LOCALAPPDATA 'Programs\DeepSeek Harness\resources\runtime\cli\bin\dsh.cmd'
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
$archive = Join-Path $PSScriptRoot 'dsh-video-lecture-note-1.0.2.tgz'
if (!(Test-Path $archive)) {
    & npm.cmd pack $PSScriptRoot --pack-destination $PSScriptRoot
    if ($LASTEXITCODE) { throw "打包失败" }
}
& $dsh plugin --profile desktop add $archive
if ($LASTEXITCODE) { throw "Harness 插件安装失败" }
