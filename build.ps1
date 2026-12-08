$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

Write-Host "[1/4] Compile check" -ForegroundColor Cyan
python -m compileall -q cetapp main.py tools

Write-Host "[2/4] Unit tests" -ForegroundColor Cyan
python -m unittest discover -s tests

Write-Host "[3/4] Clean output" -ForegroundColor Cyan
if (Test-Path "dist") { Remove-Item "dist" -Recurse -Force }
if (Test-Path "build\CET-Glass-Lab") { Remove-Item "build\CET-Glass-Lab" -Recurse -Force }

Write-Host "[4/4] Package Windows executable" -ForegroundColor Cyan
flet pack main.py `
    --name "CET-Glass-Lab" `
    --product-name "CET Glass Lab" `
    --file-description "大学英语四六级全真模考系统" `
    --product-version "1.4.1" `
    --file-version "1.4.1.0" `
    --company-name "CET Glass Lab" `
    --copyright "Copyright (c) 2026 CET Glass Lab" `
    --icon "assets/app.ico" `
    --add-data "assets;assets" `
    --hidden-import "cetapp.question_data" `
    --hidden-import "cetapp.paperlib" `
    --hidden-import "cetapp.pdf_import" `
    --hidden-import "cetapp.rules_engine" `
    --hidden-import "cetapp.skill_bridge" `
    --hidden-import "cetapp.notes" `
    --hidden-import "cetapp.views.notes" `
    --hidden-import "cetapp.views.paper_exam" `
    --hidden-import "cetapp.views.wordbook" `
    --hidden-import "cetapp.views.import_paper" `
    --hidden-import "flet_audio" `
    --hidden-import "pypdf" `
    --hidden-import "PIL" `
    --hidden-import "cetapp.exam_service" `
    --hidden-import "cetapp.views.dashboard" `
    --hidden-import "cetapp.views.exam" `
    --hidden-import "cetapp.views.practice" `
    --hidden-import "cetapp.views.wrongbook" `
    --hidden-import "cetapp.views.history" `
    --hidden-import "cetapp.views.result" `
    --hidden-import "cetapp.views.qcomponents" `
    --hidden-import "ctranslate2" `
    --hidden-import "faster_whisper" `
    --hidden-import "tokenizers" `
    --hidden-import "av" `
    --hidden-import "numpy" `
    --hidden-import "cetapp.listening_split" `
    --hidden-import "cetapp.listening_media" `
    --hidden-import "cetapp.listening_jobs" `
    --hidden-import "reportlab" `
    --hidden-import "cetapp.pdf_export" `
    --hidden-import "cetapp.recycle" `
    --hidden-import "cetapp.vocab" `
    --hidden-import "cetapp.ai_notes" `
    --hidden-import "cetapp.channel" `
    --hidden-import "cetapp.views.dictionary" `
    --hidden-import "cetapp.views.listen_drill" `
    --hidden-import "cetapp.views.study" `
    --hidden-import "cetapp.views.reports" `
    --hidden-import "cetapp.views.settings" `
    --distpath "dist" `
    -y `
    '--' --collect-all ctranslate2 --collect-all faster_whisper --collect-all tokenizers --collect-binaries av `
    --exclude-module matplotlib --exclude-module pandas --exclude-module scipy `
    --exclude-module PyQt6 --exclude-module PySide6

if (-not (Test-Path "dist\CET-Glass-Lab.exe")) {
    throw "Packaging failed: dist\CET-Glass-Lab.exe not found"
}

# 随包内置 ASR 模型：免安装版（直接运行 dist exe）同样开箱即用
Write-Host "[5/5] Bundle ASR model" -ForegroundColor Cyan
$modelSrc = Join-Path $PSScriptRoot "models\faster-whisper-base.en"
if (-not (Test-Path (Join-Path $modelSrc "model.bin"))) {
    throw "Missing bundled model: $modelSrc"
}
$modelDst = Join-Path $PSScriptRoot "dist\models\faster-whisper-base.en"
New-Item -ItemType Directory -Path (Split-Path $modelDst -Parent) -Force | Out-Null
Copy-Item $modelSrc $modelDst -Recurse -Force
Write-Host "Model bundled -> $modelDst"

$size = [math]::Round((Get-Item "dist\CET-Glass-Lab.exe").Length / 1MB, 1)
Write-Host "Done: dist\CET-Glass-Lab.exe ($($size) MB)" -ForegroundColor Green
