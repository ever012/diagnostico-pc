#!/usr/bin/env bash
# Diagnóstico de PC: lanzador para Linux y macOS.
#   ./iniciar.sh              pide la contraseña (sudo) para leer discos y registros del sistema
#   ./iniciar.sh --sin-admin  sin permisos de administrador (algunas pruebas quedan sin evaluar)
# El navegador se abre con tu usuario normal, aunque el diagnóstico corra con sudo.
cd "$(dirname "$0")" || exit 1

PY=""
for c in python3 python; do
  if command -v "$c" >/dev/null 2>&1 &&
     "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)' >/dev/null 2>&1; then
    PY="$(command -v "$c")"
    break
  fi
done
if [ -z "$PY" ]; then
  echo "No se encontró Python 3.8 o más nuevo."
  if [ "$(uname)" = "Darwin" ]; then
    echo "Instálalo con:  xcode-select --install   (o desde https://www.python.org/downloads/)"
  else
    echo "Instálalo con el gestor de paquetes, por ejemplo:  sudo apt install python3"
  fi
  exit 1
fi

abrir() {
  if [ "$(uname)" = "Darwin" ]; then
    open "$1"
  elif command -v xdg-open >/dev/null 2>&1; then
    xdg-open "$1" >/dev/null 2>&1
  else
    echo "Abre esta dirección en el navegador: $1"
  fi
}

SIN_ADMIN=0
if [ "$1" = "--sin-admin" ]; then
  SIN_ADMIN=1
  shift
fi

# Ya somos administrador, o se pidió sin permisos: se corre tal cual (el programa abre el navegador).
if [ "$SIN_ADMIN" = 1 ] || [ "$(id -u)" = "0" ]; then
  exec "$PY" iniciar.py "$@"
fi

echo "Algunas pruebas (lectura de discos, SMART, registros del sistema) necesitan permisos de administrador."
echo "Escribe tu contraseña. Para seguir sin ellos: Ctrl+C y luego  ./iniciar.sh --sin-admin"
if ! sudo -v; then
  echo "Sin permisos de administrador: se sigue con pruebas limitadas."
  exec "$PY" iniciar.py "$@"
fi

# El programa (con sudo) escribe su dirección en una carpeta temporal nuestra (solo legible por
# nosotros); el navegador se abre desde aquí, con el usuario normal.
URLD="$(mktemp -d "${TMPDIR:-/tmp}/diagnostico.XXXXXX")" || exit 1
URLF="$URLD/url"
(
  for _ in $(seq 1 240); do
    if [ -s "$URLF" ]; then
      abrir "$(cat "$URLF")"
      exit 0
    fi
    sleep 0.5
  done
) &
ESPERA=$!
trap 'kill "$ESPERA" 2>/dev/null; rm -rf "$URLD"; [ -t 0 ] && stty echo 2>/dev/null' EXIT

# Variables del escritorio, para que el programa pueda abrir la carpeta de reportes como tu usuario.
ENTORNO=()
for v in DISPLAY WAYLAND_DISPLAY XAUTHORITY XDG_RUNTIME_DIR DBUS_SESSION_BUS_ADDRESS; do
  if [ -n "${!v}" ]; then ENTORNO+=("$v=${!v}"); fi
done

sudo env "${ENTORNO[@]}" "$PY" iniciar.py --sin-navegador --archivo-url "$URLF" "$@"
exit $?
