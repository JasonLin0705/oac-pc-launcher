# Uso interno: riapre il client e ci aggancia subito tools/dbg.py con gli argomenti dati.
& "$PSScriptRoot\..\riavvia_gioco.ps1"
for ($i = 0; $i -lt 50; $i++) { if (Get-Process OrderAndChaos -ErrorAction SilentlyContinue) { break }; Start-Sleep -Milliseconds 100 }
Start-Sleep -Milliseconds 500
python -u "$PSScriptRoot\dbg.py" @args
