# Comandi per guidare il client nei test (coordinate relative all'area client della finestra del gioco).
#   gioco.ps1 shot [file.png] [larghezza]   cattura la finestra (default logs\shot.png, 960 px)
#   gioco.ps1 click X Y                     clic sinistro in (X, Y) dell'area client a risoluzione piena
#   gioco.ps1 key TASTI                     invia tasti con SendKeys (es. "{ENTER}", "w")
#   gioco.ps1 hold VK MS                    tiene premuto un tasto virtuale (es. 0x57 = W) per MS millisecondi
#   gioco.ps1 corri MS                      corre avanti per MS millisecondi (i due tasti del mouse)
#   gioco.ps1 size                          stampa la dimensione dell'area client
param([string]$cmd = "shot", [string]$a = "", [string]$b = "")
$code = @'
using System;using System.Runtime.InteropServices;
public class G{
[DllImport("user32.dll")]public static extern bool PrintWindow(IntPtr h,IntPtr dc,uint f);
[DllImport("user32.dll")]public static extern bool GetClientRect(IntPtr h,out RECT r);
[DllImport("user32.dll")]public static extern bool ClientToScreen(IntPtr h,ref POINT p);
[DllImport("user32.dll")]public static extern bool SetForegroundWindow(IntPtr h);
[DllImport("user32.dll")]public static extern bool SetCursorPos(int x,int y);
[DllImport("user32.dll")]public static extern void mouse_event(uint f,uint x,uint y,uint d,UIntPtr e);
[DllImport("user32.dll")]public static extern void keybd_event(byte vk,byte sc,uint f,UIntPtr e);
[DllImport("user32.dll")]public static extern uint MapVirtualKey(uint c,uint t);
public struct RECT{public int L,T,R,B;}
public struct POINT{public int X,Y;}}
'@
if (-not ("G" -as [type])) { Add-Type $code }
Add-Type -AssemblyName System.Drawing, System.Windows.Forms
$p = Get-Process OrderAndChaos -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $p -or $p.MainWindowHandle -eq 0) { "gioco non in esecuzione"; exit 1 }
$h = $p.MainWindowHandle
$r = New-Object G+RECT; [G]::GetClientRect($h, [ref]$r) | Out-Null
switch ($cmd) {
  "size" { "$($r.R)x$($r.B)" }
  "shot" {
    $out = if ($a) { $a } else { Join-Path $PSScriptRoot "..\logs\shot.png" }
    $w = if ($b) { [int]$b } else { 960 }
    $bmp = New-Object System.Drawing.Bitmap ($r.R), ($r.B)
    $g = [System.Drawing.Graphics]::FromImage($bmp); $dc = $g.GetHdc(); [G]::PrintWindow($h, $dc, 3) | Out-Null; $g.ReleaseHdc($dc)
    $s = New-Object System.Drawing.Bitmap $bmp, $w, ([int]($w * $r.B / $r.R))
    $s.Save($out); "$out ($($r.R)x$($r.B) -> $w px)"
  }
  "click" {
    [G]::SetForegroundWindow($h) | Out-Null; Start-Sleep -Milliseconds 150
    $pt = New-Object G+POINT; $pt.X = [int]$a; $pt.Y = [int]$b; [G]::ClientToScreen($h, [ref]$pt) | Out-Null
    [G]::SetCursorPos($pt.X, $pt.Y) | Out-Null; Start-Sleep -Milliseconds 80
    [G]::mouse_event(2, 0, 0, 0, [UIntPtr]::Zero); Start-Sleep -Milliseconds 60; [G]::mouse_event(4, 0, 0, 0, [UIntPtr]::Zero)
    "clic in $a,$b"
  }
  "corri" {
    # gioco.ps1 corri MS: tiene premuti i due tasti del mouse al centro dello schermo (l'eroe corre avanti)
    [G]::SetForegroundWindow($h) | Out-Null; Start-Sleep -Milliseconds 150
    $r = New-Object G+RECT; [G]::GetClientRect($h, [ref]$r) | Out-Null
    $pt = New-Object G+POINT; $pt.X = [int]($r.R / 2); $pt.Y = [int]($r.B / 2); [G]::ClientToScreen($h, [ref]$pt) | Out-Null
    [G]::SetCursorPos($pt.X, $pt.Y) | Out-Null; Start-Sleep -Milliseconds 80
    [G]::mouse_event(0x0A, 0, 0, 0, [UIntPtr]::Zero); Start-Sleep -Milliseconds ([int]$a); [G]::mouse_event(0x14, 0, 0, 0, [UIntPtr]::Zero)
    "corso per $a ms"
  }
  "dclick" {
    # gioco.ps1 dclick X Y: doppio clic sinistro
    [G]::SetForegroundWindow($h) | Out-Null; Start-Sleep -Milliseconds 150
    $pt = New-Object G+POINT; $pt.X = [int]$a; $pt.Y = [int]$b; [G]::ClientToScreen($h, [ref]$pt) | Out-Null
    [G]::SetCursorPos($pt.X, $pt.Y) | Out-Null; Start-Sleep -Milliseconds 80
    for ($i = 0; $i -lt 2; $i++) { [G]::mouse_event(2, 0, 0, 0, [UIntPtr]::Zero); Start-Sleep -Milliseconds 40; [G]::mouse_event(4, 0, 0, 0, [UIntPtr]::Zero); Start-Sleep -Milliseconds 80 }
    "doppio clic in $a,$b"
  }
  "rclick" {
    # gioco.ps1 rclick X Y: clic destro
    [G]::SetForegroundWindow($h) | Out-Null; Start-Sleep -Milliseconds 150
    $pt = New-Object G+POINT; $pt.X = [int]$a; $pt.Y = [int]$b; [G]::ClientToScreen($h, [ref]$pt) | Out-Null
    [G]::SetCursorPos($pt.X, $pt.Y) | Out-Null; Start-Sleep -Milliseconds 80
    [G]::mouse_event(8, 0, 0, 0, [UIntPtr]::Zero); Start-Sleep -Milliseconds 60; [G]::mouse_event(16, 0, 0, 0, [UIntPtr]::Zero)
    "clic destro in $a,$b"
  }
  "press" {
    # gioco.ps1 press X Y [MS]: tiene premuto il tasto sinistro in (X, Y) per MS millisecondi (default 3500)
    [G]::SetForegroundWindow($h) | Out-Null; Start-Sleep -Milliseconds 150
    $pt = New-Object G+POINT; $pt.X = [int]$a; $pt.Y = [int]$b; [G]::ClientToScreen($h, [ref]$pt) | Out-Null
    [G]::SetCursorPos($pt.X, $pt.Y) | Out-Null; Start-Sleep -Milliseconds 80
    $ms = if ($args.Count -gt 0) { [int]$args[0] } else { 3500 }
    [G]::mouse_event(2, 0, 0, 0, [UIntPtr]::Zero); Start-Sleep -Milliseconds $ms; [G]::mouse_event(4, 0, 0, 0, [UIntPtr]::Zero)
    "premuto $a,$b per $ms ms"
  }
  "drag" {
    # gioco.ps1 drag X1 Y1 X2 Y2 [MS]: trascina col tasto sinistro da (X1, Y1) a (X2, Y2), tenendo premuto MS ms
    # prima di muovere (default 400; per prendere oggetti nelle finestre serve di più)
    [G]::SetForegroundWindow($h) | Out-Null; Start-Sleep -Milliseconds 150
    $p1 = New-Object G+POINT; $p1.X = [int]$a; $p1.Y = [int]$b; [G]::ClientToScreen($h, [ref]$p1) | Out-Null
    $p2 = New-Object G+POINT; $p2.X = [int]$args[0]; $p2.Y = [int]$args[1]; [G]::ClientToScreen($h, [ref]$p2) | Out-Null
    [G]::SetCursorPos($p1.X, $p1.Y) | Out-Null; Start-Sleep -Milliseconds 80
    $hold = if ($args.Count -gt 2) { [int]$args[2] } else { 400 }
    [G]::mouse_event(2, 0, 0, 0, [UIntPtr]::Zero); Start-Sleep -Milliseconds $hold
    for ($i = 1; $i -le 20; $i++) {
      [G]::SetCursorPos([int]($p1.X + ($p2.X - $p1.X) * $i / 20), [int]($p1.Y + ($p2.Y - $p1.Y) * $i / 20)) | Out-Null
      Start-Sleep -Milliseconds 30
    }
    Start-Sleep -Milliseconds 200; [G]::mouse_event(4, 0, 0, 0, [UIntPtr]::Zero)
    "trascinato da $a,$b a $($args[0]),$($args[1])"
  }
  "key" {
    [G]::SetForegroundWindow($h) | Out-Null; Start-Sleep -Milliseconds 150
    [System.Windows.Forms.SendKeys]::SendWait($a); "tasti $a"
  }
  "hold" {
    [G]::SetForegroundWindow($h) | Out-Null; Start-Sleep -Milliseconds 150
    $vk = [byte][Convert]::ToInt32($a, 16)
    $sc = [byte][G]::MapVirtualKey($vk, 0)     # codice di scansione: senza, il gioco ignora il tasto
    [G]::keybd_event($vk, $sc, 0, [UIntPtr]::Zero); Start-Sleep -Milliseconds ([int]$b); [G]::keybd_event($vk, $sc, 2, [UIntPtr]::Zero)
    "tenuto $a per $b ms"
  }
}
