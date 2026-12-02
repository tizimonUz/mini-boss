# mini BOSS backendini noutbukda ishga tushirish.
#
#   .\ishga_tushir.ps1          oddiy rejim (telefon/kompyuter ilovalari Wi-Fi orqali ulanadi)
#   .\ishga_tushir.ps1 -Dev     dasturlash rejimi: kod o'zgarsa server o'zi qayta yuklanadi
#
# Birinchi marta telefondan ulanish uchun Windows Firewall'da 8000-portni ochish kerak (bir marta, administrator
# sifatida ochilgan PowerShell'da). Faqat "Private" (uy/ish) tarmog'i uchun ochiladi, kafe/aeroport Wi-Fi'da yopiq qoladi:
#   New-NetFirewallRule -DisplayName "mini BOSS API" -Direction Inbound -Protocol TCP -LocalPort 8000 -Action Allow -Profile Private

param(
    [switch]$Dev,
    [int]$Port = 8000
)

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$python = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"

Write-Host "1) Baza sxemasini yangilash (alembic upgrade head)..." -ForegroundColor Cyan
$joriy = (& $python -m alembic current 2>$null) -join " "
if ($joriy -notmatch "\(head\)") {
    # Yangi migratsiya bor: sxema o'zgarishidan oldin zaxira (xato bo'lsa, qaytarish uchun)
    Write-Host "   Yangi migratsiya bor, avval zaxira olinadi..." -ForegroundColor Yellow
    & $python -m app.zaxira
    if ($LASTEXITCODE -ne 0) { Write-Host "Zaxira olinmadi, migratsiya to'xtatildi." -ForegroundColor Red; exit 1 }
}
& $python -m alembic upgrade head
if ($LASTEXITCODE -ne 0) { Write-Host "Migratsiya xatosi. MySQL ishlayaptimi?" -ForegroundColor Red; exit 1 }

$ip = Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
    Where-Object { $_.IPAddress -notlike "127.*" -and $_.IPAddress -notlike "169.254.*" -and $_.PrefixOrigin -in @("Dhcp", "Manual") } |
    Sort-Object InterfaceMetric | Select-Object -First 1 -ExpandProperty IPAddress

Write-Host ""
Write-Host "2) Server ishga tushyapti" -ForegroundColor Cyan
Write-Host "   Shu noutbukdan:      http://127.0.0.1:$Port"
if ($ip) { Write-Host "   Telefon/kompyuterdan: http://${ip}:$Port   (bir xil Wi-Fi'da bo'lishi kerak)" -ForegroundColor Green }
Write-Host "   Tekshirish:          http://127.0.0.1:$Port/health"
Write-Host "   To'xtatish:          Ctrl+C"
Write-Host ""

$args_ = @("-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "$Port")
if ($Dev) { $args_ += "--reload" }
& $python @args_
