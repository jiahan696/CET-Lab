$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$root = (Resolve-Path "..\..").Path
$appExe = Join-Path $root "dist\CET-Glass-Lab.exe"

if (-not (Test-Path $appExe)) {
    throw "缺少主程序：$appExe（先在仓库根目录跑 build.ps1）"
}

# 定位 Inno Setup 6 编译器（Program Files 或当前用户目录）
$pf86 = [Environment]::GetEnvironmentVariable('ProgramFiles(x86)')
$candidates = @((Join-Path $env:ProgramFiles 'Inno Setup 6\ISCC.exe'))
if ($pf86) {
    $candidates += (Join-Path $pf86 'Inno Setup 6\ISCC.exe')
}
$candidates += (Join-Path $env:LOCALAPPDATA 'Programs\Inno Setup 6\ISCC.exe')
$iscc = $candidates | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) {
    throw "未找到 Inno Setup 6 编译器（ISCC.exe）。安装：https://jrsoftware.org/isdl.php"
}

Write-Host "[1/2] 编译安装包（lzma2 最大压缩，约需 1-3 分钟）" -ForegroundColor Cyan
& $iscc "installer.iss"
if ($LASTEXITCODE -ne 0) {
    throw "ISCC 编译失败（退出码 $LASTEXITCODE）"
}

Write-Host "[2/2] 校验产物" -ForegroundColor Cyan
$setup = Join-Path $root "dist\CETForTheTele-Setup-1.4.1.exe"
if (-not (Test-Path $setup)) {
    throw "未生成安装包：$setup"
}
$info = Get-Item $setup
$hash = Get-FileHash $setup -Algorithm SHA256
Write-Host ("Done: {0} ({1:N1} MB)" -f $setup, ($info.Length / 1MB)) -ForegroundColor Green
Write-Host ("SHA-256: {0}" -f $hash.Hash)