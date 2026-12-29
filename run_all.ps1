cd C:\Users\hp\ai-tutor-k12
.\.venv\Scripts\Activate.ps1

# Ensure PostgreSQL container is running
docker start pla_postgres | Out-Null

# Start FastAPI in the background inside the same tab
$api = Start-Process -FilePath ".\.venv\Scripts\uvicorn.exe" `
    -ArgumentList "app.main:app --reload --host 127.0.0.1 --port 8015" `
    -NoNewWindow -PassThru

Write-Host "Waiting for FastAPI on port 8015..." -NoNewline
while (-not (Test-NetConnection -ComputerName 127.0.0.1 -Port 8015 -WarningAction SilentlyContinue).TcpTestSucceeded) {
    Start-Sleep -Seconds 1
    Write-Host "." -NoNewline
}
Write-Host " Ready!" -ForegroundColor Green

# Run Streamlit in the foreground; Ctrl+C cleans up FastAPI too
try {
    streamlit run ui\streamlit_app.py
} finally {
    Write-Host "`nShutting down FastAPI (PID $($api.Id))..." -ForegroundColor Yellow
    Stop-Process -Id $api.Id -Force -ErrorAction SilentlyContinue
}