"""Utilidades comunes: ejecutar comandos, PowerShell, formatos, permisos."""

import base64
import json
import os
import platform
import shutil
import subprocess
import sys
import time
from datetime import datetime

SISTEMA = platform.system()          # 'Windows', 'Darwin' o 'Linux'
ES_WINDOWS = SISTEMA == "Windows"
ES_MAC = SISTEMA == "Darwin"
ES_LINUX = SISTEMA == "Linux"

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

_NO_WINDOW = 0x08000000 if ES_WINDOWS else 0  # CREATE_NO_WINDOW


def _decodificar(data):
    """Decodifica la salida de un comando (algunos de Windows escriben UTF-16)."""
    if not data:
        return ""
    if data[:2] in (b"\xff\xfe", b"\xfe\xff") or (len(data) > 4 and data[1:2] == b"\x00" and data[3:4] == b"\x00"):
        try:
            return data.decode("utf-16-le", errors="replace").lstrip("\ufeff")
        except Exception:
            pass
    for cod in ("utf-8", "cp850", "cp1252", "latin-1"):
        try:
            return data.decode(cod)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def ejecutar(cmd, timeout=60, entrada=None):
    """Ejecuta un comando y devuelve (codigo, salida). Nunca lanza excepciones."""
    try:
        p = subprocess.run(
            cmd,
            input=entrada,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
            creationflags=_NO_WINDOW,
        )
        return p.returncode, _decodificar(p.stdout)
    except subprocess.TimeoutExpired:
        return -2, ""
    except Exception:
        return -1, ""


def salida(cmd, timeout=60):
    """Devuelve solo la salida de texto de un comando ('' si falla)."""
    return ejecutar(cmd, timeout)[1]


def powershell(script, timeout=120):
    """Ejecuta un script de PowerShell que deja un objeto en la salida y lo
    devuelve convertido desde JSON. Devuelve None si falla."""
    if not ES_WINDOWS:
        return None
    completo = (
        "$ErrorActionPreference='SilentlyContinue';"
        "$ProgressPreference='SilentlyContinue';"
        "[Console]::OutputEncoding=[Text.Encoding]::UTF8;"
        "$__r = & {\n" + script + "\n};"
        "$__r | ConvertTo-Json -Depth 6 -Compress"
    )
    cod = base64.b64encode(completo.encode("utf-16-le")).decode("ascii")
    exe = shutil.which("powershell") or os.path.join(
        os.environ.get("SystemRoot", r"C:\Windows"), "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
    rc, out = ejecutar([exe, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                        "-EncodedCommand", cod], timeout=timeout)
    out = out.strip()
    if not out:
        return None
    try:
        return json.loads(out)
    except ValueError:
        # A veces aparecen líneas extra antes del JSON
        for i, ch in enumerate(out):
            if ch in "[{":
                try:
                    return json.loads(out[i:])
                except ValueError:
                    break
        return None


def como_lista(x):
    """PowerShell devuelve un objeto suelto cuando hay uno solo: lo normaliza."""
    if x is None:
        return []
    if isinstance(x, list):
        return x
    return [x]


def es_admin():
    try:
        if ES_WINDOWS:
            import ctypes
            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        return os.geteuid() == 0
    except Exception:
        return False


def buscar_programa(nombre, extras=()):
    """Busca un ejecutable en la carpeta herramientas/, en el PATH y en rutas extra."""
    candidatos = []
    herr = os.path.join(RAIZ, "herramientas")
    if ES_WINDOWS:
        candidatos += [os.path.join(herr, nombre + ".exe"), os.path.join(herr, "bin", nombre + ".exe")]
    else:
        candidatos += [os.path.join(herr, nombre), os.path.join(herr, "bin", nombre)]
    for c in candidatos:
        if os.path.isfile(c):
            return c
    p = shutil.which(nombre)
    if p:
        return p
    for c in extras:
        if os.path.isfile(c):
            return c
    return None


def leer(ruta, por_defecto=""):
    try:
        with open(ruta, "r", encoding="utf-8", errors="replace") as f:
            return f.read().strip()
    except Exception:
        return por_defecto


def leer_int(ruta, por_defecto=None):
    try:
        return int(leer(ruta))
    except Exception:
        return por_defecto


# ---------------------------------------------------------------- formatos

def tam_disco(n):
    """Tamaño de disco en unidades decimales (como lo anuncian los fabricantes)."""
    if not n:
        return "?"
    n = float(n)
    for u in ("B", "KB", "MB", "GB", "TB", "PB"):
        if n < 1000 or u == "PB":
            return ("%.0f %s" if u == "B" else "%.1f %s") % (n, u)
        n /= 1000.0
    return "?"


def tam_ram(n):
    """Tamaño de memoria en unidades binarias (32 GB de RAM = 32,0 GB)."""
    if not n:
        return "?"
    n = float(n)
    for u in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or u == "TB":
            return ("%.0f %s" if u == "B" else "%.1f %s") % (n, u)
        n /= 1024.0
    return "?"


def duracion(seg):
    seg = int(round(seg or 0))
    h, r = divmod(seg, 3600)
    m, s = divmod(r, 60)
    if h:
        return "%d h %02d min" % (h, m)
    if m:
        return "%d min %02d s" % (m, s)
    return "%d s" % s


def ahora_txt():
    return datetime.now().strftime("%d/%m/%Y %H:%M")


def fecha_txt(ts):
    try:
        return datetime.fromtimestamp(ts).strftime("%d/%m/%Y %H:%M")
    except Exception:
        return "?"


def hora_txt(ts=None):
    return datetime.fromtimestamp(ts or time.time()).strftime("%H:%M:%S")


def miles(n):
    """1234567 -> '1.234.567'"""
    try:
        return "{:,}".format(int(n)).replace(",", ".")
    except Exception:
        return str(n)


def momento_arranque():
    """Hora (epoch) en que arrancó el sistema operativo, o None."""
    try:
        import psutil  # type: ignore
        return float(psutil.boot_time())
    except Exception:
        pass
    try:
        if ES_LINUX:
            with open("/proc/uptime") as f:
                return time.time() - float(f.read().split()[0])
        if ES_WINDOWS:
            import ctypes
            k = ctypes.windll.kernel32
            k.GetTickCount64.restype = ctypes.c_ulonglong
            return time.time() - k.GetTickCount64() / 1000.0
        if ES_MAC:
            out = salida(["sysctl", "-n", "kern.boottime"])
            # { sec = 1700000000, usec = 0 } ...
            import re
            m = re.search(r"sec\s*=\s*(\d+)", out)
            if m:
                return float(m.group(1))
    except Exception:
        pass
    return None


def ajustar_dueno(ruta):
    """Si corremos con sudo, deja los archivos a nombre del usuario real."""
    if ES_WINDOWS:
        return
    try:
        uid = int(os.environ.get("SUDO_UID", "-1"))
        gid = int(os.environ.get("SUDO_GID", "-1"))
        if uid >= 0 and os.geteuid() == 0:
            os.chown(ruta, uid, gid)
    except Exception:
        pass


def guardar_json(ruta, datos):
    os.makedirs(os.path.dirname(ruta), exist_ok=True)
    tmp = ruta + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(datos, f, ensure_ascii=False, indent=1)
        f.flush()
        try:
            os.fsync(f.fileno())
        except Exception:
            pass
    os.replace(tmp, ruta)
    ajustar_dueno(ruta)


def cargar_json(ruta, por_defecto=None):
    try:
        with open(ruta, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return por_defecto


def bajar_prioridad():
    """Baja la prioridad del proceso actual para que la interfaz siga ágil."""
    try:
        if ES_WINDOWS:
            import ctypes
            BELOW_NORMAL = 0x00004000
            h = ctypes.windll.kernel32.GetCurrentProcess()
            ctypes.windll.kernel32.SetPriorityClass(h, BELOW_NORMAL)
        else:
            os.nice(5)
    except Exception:
        pass


def python_info():
    return "Python %s (%s)" % (platform.python_version(), sys.executable)
