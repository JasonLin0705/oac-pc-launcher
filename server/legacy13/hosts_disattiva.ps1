# Rimuove il reindirizzamento (richiede amministratore).
$hosts = "$env:WINDIR\System32\drivers\etc\hosts"
$content = Get-Content $hosts | Where-Object { $_ -notmatch '# OAC-PRIVATO' }
Set-Content -Path $hosts -Value $content -Encoding ASCII
ipconfig /flushdns | Out-Null
Write-Host "Fatto: reindirizzamento rimosso"
