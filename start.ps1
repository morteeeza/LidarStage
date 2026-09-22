# LidarStage PowerShell Launcher
Write-Host "===================================================" -ForegroundColor Cyan
Write-Host "           Starting LidarStage System              " -ForegroundColor Cyan
Write-Host "===================================================" -ForegroundColor Cyan

Start-Process "http://localhost:8080"
python -m backend.server
