#!/usr/bin/env bash
# Diagnóstico de PC para macOS: doble clic en el Finder (se abre en la Terminal).
# Si macOS no lo deja abrir la primera vez: clic derecho > Abrir.
cd "$(dirname "$0")" || exit 1
bash ./iniciar.sh "$@"
echo
read -r -p "Pulsa Enter para cerrar esta ventana. " _
