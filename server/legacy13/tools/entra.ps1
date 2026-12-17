# Avvia il gioco ed entra nel mondo da solo (schermata iniziale -> Login -> PLAY), poi cattura lo schermo.
# Coordinate per l'area client 1765x993. Il login usa l'account salvato dal client: nessuna password viene digitata.
# Uso: entra.ps1 [-debug "addr ..."] [-late]
#   -debug avvia anche tools\dbg.py (uscita in logs\dbg_out.log); con -late lo aggancia solo dopo l'ingresso nel mondo
param([string]$debug = "", [switch]$late)
$g = Join-Path $PSScriptRoot "gioco.ps1"
& (Join-Path $PSScriptRoot "..\riavvia_gioco.ps1")
for ($i = 0; $i -lt 50; $i++) { if (Get-Process OrderAndChaos -ErrorAction SilentlyContinue) { break }; Start-Sleep -Milliseconds 100 }
function Start-Dbg {
  Start-Sleep -Milliseconds 500
  $dbgArgs = @("-u", ('"' + (Join-Path $PSScriptRoot "dbg.py") + '"')) + ($debug -split " ")
  Start-Process "C:\Users\Utente\AppData\Local\Python\pythoncore-3.14-64\python.exe" -ArgumentList $dbgArgs -WindowStyle Hidden -RedirectStandardOutput (Join-Path $PSScriptRoot "..\logs\dbg_out.log")
}
if ($debug -and -not $late) { Start-Dbg }
Start-Sleep 9
& $g click 880 500        # "Touch the screen to continue"
Start-Sleep 7
& $g click 928 574        # Login
Start-Sleep 6
& $g click 1622 888       # PLAY
Start-Sleep 15
if ($debug -and $late) { Start-Dbg; Start-Sleep 3 }
& $g shot
