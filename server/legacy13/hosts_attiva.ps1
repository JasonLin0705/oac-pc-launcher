# Reindirizza i domini oac-global.cn al server privato locale (richiede amministratore).
$hosts = "$env:WINDIR\System32\drivers\etc\hosts"
$names = 'oac-global.cn','www.oac-global.cn','gllive.oac-global.cn','confirmation.oac-global.cn',
         'download.oac-global.cn','cdn.oac-global.cn','iap.oac-global.cn','ets.oac-global.cn'
$content = Get-Content $hosts | Where-Object { $_ -notmatch '# OAC-PRIVATO' }
$content += $names | ForEach-Object { "127.0.0.1 $_ # OAC-PRIVATO" }
Set-Content -Path $hosts -Value $content -Encoding ASCII
ipconfig /flushdns | Out-Null
Write-Host "Fatto: domini oac-global.cn -> 127.0.0.1"
