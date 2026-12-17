#!/bin/bash
# Giro delle mappe per le prove: per ogni riga "nome mappa x y z" scrive "vai" in data/cmd.txt,
# aspetta il caricamento e cattura lo schermo in logs/giro_<nome>.png.
# Uso: tools/giro.sh FILE_ELENCO
cd "$(dirname "$0")/.."
while read -r nome m x y z; do
  [ -z "$nome" ] && continue
  echo "vai $m $x $y $z" > data/cmd.txt
  sleep 16
  powershell -File tools/gioco.ps1 shot "$(cygpath -w "$PWD")\logs\giro_$nome.png" >/dev/null
  echo "$nome: fatto"
done < "$1"
