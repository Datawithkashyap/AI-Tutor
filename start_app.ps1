$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
.\.venv\Scripts\Activate.ps1

# Fail fast if backend files have a syntax error
python -m py_compile app\services\tutor_engine.py app\main.py

$api = Start-Process -FilePath ".\.venv\Scripts\uvicorn.exe" `
    -ArgumentList "app.main:app --reload --host 127.0.0.1 --port 8015" `
    -NoNewWindow -PassThru

try {
    Start-Sleep -Seconds 2
    streamlit run ui\streamlit_app.py
}
finally {
    if ($api -and -not $api.HasExited) {
        Stop-Process -Id $api.Id -Force -ErrorAction SilentlyContinue
        Write-Host "`nStopped Uvicorn (PID $($api.Id))." -ForegroundColor Yellow
    }
}
