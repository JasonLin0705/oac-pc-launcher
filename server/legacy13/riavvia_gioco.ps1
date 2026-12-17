# Uso interno durante lo sviluppo: chiude e riapre il client salvando il suo output di debug.
Get-Process OrderAndChaos -ErrorAction SilentlyContinue | Stop-Process -Force
Start-Sleep 1
$logDir = "D:\Games\Order & Chaos\myserver\logs"
Start-Process -FilePath "D:\Games\Order & Chaos\OrderAndChaos.exe" -WorkingDirectory "D:\Games\Order & Chaos" `
    -RedirectStandardOutput "$logDir\client_stdout.log" -RedirectStandardError "$logDir\client_stderr.log"
