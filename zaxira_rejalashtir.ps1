# Har kuni avtomatik zaxira (Windows Task Scheduler).
#
#   .\zaxira_rejalashtir.ps1                 vazifani yaratish/yangilash (har kuni 21:00)
#   .\zaxira_rejalashtir.ps1 -Soat "13:00"   boshqa vaqtga
#   .\zaxira_rejalashtir.ps1 -Ochir          vazifani o'chirish
#   .\zaxira_rejalashtir.ps1 -Ishga          zaxirani hozir olish (vazifa shuni chaqiradi), natija zaxira\zaxira.log ga
#
# Noutbuk 21:00 da o'chiq bo'lsa, yoqilganda zaxira olinadi (StartWhenAvailable).
# Linux serverda bu o'rniga cron/systemd timer ishlatiladi.
param(
    [string]$Soat = "21:00",
    [switch]$Ochir,
    [switch]$Ishga
)
$ErrorActionPreference = "Stop"
$Loyiha = $PSScriptRoot
$Nom = "mini BOSS zaxira"

if ($Ishga) {
    Set-Location $Loyiha
    $Papka = Join-Path $Loyiha "zaxira"
    New-Item -ItemType Directory -Force $Papka | Out-Null
    $Log = Join-Path $Papka "zaxira.log"
    if ((Test-Path $Log) -and (Get-Item $Log).Length -gt 1MB) { Move-Item -Force $Log "$Log.eski" }
    $Python = Join-Path $Loyiha ".venv\Scripts\python.exe"
    "==== $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') ====" | Out-File -Append -Encoding utf8 $Log
    $ErrorActionPreference = "Continue"
    $env:PYTHONIOENCODING = "utf-8"
    & $Python -m app.zaxira 2>&1 | ForEach-Object { "$_" } | Out-File -Append -Encoding utf8 $Log
    $Kod = $LASTEXITCODE
    "kod: $Kod" | Out-File -Append -Encoding utf8 $Log
    exit $Kod
}

if ($Ochir) {
    Unregister-ScheduledTask -TaskName $Nom -Confirm:$false -ErrorAction SilentlyContinue
    Write-Host "Vazifa o'chirildi: $Nom"
    exit 0
}

$Amal = New-ScheduledTaskAction -Execute "powershell.exe" `
    -Argument "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$PSCommandPath`" -Ishga" `
    -WorkingDirectory $Loyiha
$Vaqt = New-ScheduledTaskTrigger -Daily -At $Soat
$Sozlama = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit (New-TimeSpan -Hours 1) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName $Nom -Action $Amal -Trigger $Vaqt -Settings $Sozlama `
    -Description "mini BOSS: baza va rasmlar zaxirasi (app.zaxira)" -Force | Out-Null
Write-Host "Tayyor: '$Nom' har kuni $Soat da ishlaydi. Natija: zaxira\zaxira.log"
Write-Host "Hozir sinab ko'rish:  Start-ScheduledTask -TaskName '$Nom'"
