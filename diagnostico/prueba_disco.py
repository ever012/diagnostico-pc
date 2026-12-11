"""Prueba de discos: salud SMART y lectura de superficie (solo lectura, nunca escribe).

* SMART: con smartctl (paquete smartmontools) si está disponible; si no, con lo
  que informe el sistema operativo.
* Superficie: lee zonas repartidas por todo el disco midiendo el tiempo de cada
  bloque. Los bloques ilegibles o muy lentos indican sectores dañados.
  Necesita permisos de administrador porque lee el disco "en crudo".
"""

import json
import os
import time

from . import util
from .util import ES_LINUX, ES_MAC, ES_WINDOWS

MB = 1024 * 1024
BLOQUE = 128 * 1024
TRAMOS = [(5, "<5 ms"), (20, "<20 ms"), (50, "<50 ms"), (200, "<200 ms"), (600, "<600 ms"), (None, ">600 ms")]

MODOS = {
    "rapida": {"zonas": 256, "zona": 16 * MB, "nombre": "lectura rápida (256 zonas de 16 MB repartidas)",
               "corto": "lectura rápida por muestreo"},
    "media": {"zonas": 1024, "zona": 16 * MB, "nombre": "lectura media (1024 zonas de 16 MB repartidas)",
              "corto": "lectura media por muestreo"},
    "completa": {"zonas": 0, "zona": 64 * MB, "nombre": "lectura completa (todo el disco)",
                 "corto": "lectura completa"},
    "no": None,
}


# =================================================================== SMART

def _smartctl():
    return util.buscar_programa("smartctl", [
        r"C:\Program Files\smartmontools\bin\smartctl.exe",
        r"C:\Program Files (x86)\smartmontools\bin\smartctl.exe",
        "/usr/sbin/smartctl", "/usr/local/sbin/smartctl", "/opt/homebrew/bin/smartctl", "/usr/local/bin/smartctl"])


def _atributo(tabla, *ids):
    for a in tabla:
        if a.get("id") in ids:
            return a
    return None


def _raw(a):
    if not a:
        return None
    try:
        return int((a.get("raw") or {}).get("value"))
    except (TypeError, ValueError):
        return None


def leer_smart(disco):
    """Devuelve dict: fuente, lineas, graves, avisos, disponible."""
    r = {"fuente": "", "lineas": [], "graves": [], "avisos": [], "disponible": False}
    exe = _smartctl()
    datos = None
    if exe:
        intentos = [[exe, "-a", "-j", disco["smart_dev"]]]
        if disco.get("usb"):
            intentos.append([exe, "-a", "-j", "-d", "sat", disco["smart_dev"]])
        for cmd in intentos:
            _, out = util.ejecutar(cmd, timeout=60)
            try:
                d = json.loads(out)
            except ValueError:
                continue
            if "smart_status" in d or "nvme_smart_health_information_log" in d or "ata_smart_attributes" in d:
                datos = d
                break
            msgs = [m.get("string", "") for m in (d.get("smartctl") or {}).get("messages", [])]
            if msgs:
                r["lineas"].append("smartctl: " + "; ".join(msgs)[:200])
    if datos:
        _interpretar_smartctl(datos, r)
        r["disponible"] = True
        r["fuente"] = "smartctl"
        return r

    motivo = "falta smartctl (paquete smartmontools)" if not exe else "smartctl no pudo leer este disco"
    if not util.es_admin() and exe:
        motivo = "smartctl necesita permisos de administrador"
    r["lineas"].append("SMART completo: no disponible (%s); se usa lo que informa el sistema" % motivo)
    if ES_WINDOWS:
        _smart_windows(disco, r)
    elif ES_MAC:
        s = disco.get("salud_so") or ""
        if s:
            r["lineas"].append("Estado SMART según macOS: %s" % s)
            r["disponible"] = s in ("Verified", "Failing")
            if s == "Failing":
                r["graves"].append("macOS informa que el disco está fallando (SMART)")
    r["fuente"] = "sistema"
    return r


def _interpretar_smartctl(d, r):
    pasa = (d.get("smart_status") or {}).get("passed")
    temp = (d.get("temperature") or {}).get("current")
    horas = (d.get("power_on_time") or {}).get("hours")
    nv = d.get("nvme_smart_health_information_log")
    desgaste = None
    if pasa is False:
        r["graves"].append("SMART informa que el disco está fallando")
    if nv:
        desgaste = nv.get("percentage_used")
        if nv.get("critical_warning"):
            r["graves"].append("Aviso crítico del NVMe (código %s)" % nv["critical_warning"])
        if nv.get("media_errors"):
            r["graves"].append("%s errores de datos (media errors)" % nv["media_errors"])
        sp, th = nv.get("available_spare"), nv.get("available_spare_threshold")
        if sp is not None and th is not None and sp < th:
            r["graves"].append("Sectores de reserva agotados (%s %% < %s %%)" % (sp, th))
        r["lineas"].append("SMART completo (smartctl): %s · reserva disponible: %s %% · errores de datos: %s · "
                           "apagados inseguros: %s" % ("OK" if pasa else ("FALLA" if pasa is False else "?"),
                                                       nv.get("available_spare", "?"), nv.get("media_errors", 0),
                                                       nv.get("unsafe_shutdowns", "?")))
        if temp and temp >= 75:
            r["avisos"].append("Temperatura alta: %s °C" % temp)
    tabla = (d.get("ata_smart_attributes") or {}).get("table") or []
    if tabla:
        realoc = _raw(_atributo(tabla, 5))
        pend = _raw(_atributo(tabla, 197))
        offl = _raw(_atributo(tabla, 198))
        incorr = _raw(_atributo(tabla, 187))
        crc = _raw(_atributo(tabla, 199))
        vida = _atributo(tabla, 231, 233, 177, 202, 169)
        if vida and vida.get("value") is not None and (vida.get("id") != 202):
            desgaste = max(0, 100 - int(vida["value"]))
        r["lineas"].append("SMART completo (smartctl): %s · reasignados: %s · pendientes: %s · incorregibles: %s · "
                           "errores de cable (CRC): %s" % ("OK" if pasa else ("FALLA" if pasa is False else "?"),
                                                          _n(realoc), _n(pend), _n(offl if offl is not None else incorr),
                                                          _n(crc)))
        if pend:
            r["graves"].append("%d sectores pendientes (ilegibles)" % pend)
        if offl:
            r["graves"].append("%d sectores incorregibles" % offl)
        if realoc:
            (r["graves"] if realoc > 50 else r["avisos"]).append("%d sectores reasignados" % realoc)
        if incorr:
            r["avisos"].append("%d errores incorregibles informados" % incorr)
        if crc:
            r["avisos"].append("%d errores de comunicación (revisar el cable SATA)" % crc)
        for a in tabla:
            if a.get("when_failed") in ("now",):
                r["graves"].append("Atributo SMART por debajo del límite: %s" % a.get("name"))
        rot = d.get("rotation_rate")
        if temp and temp >= (55 if rot else 70):
            r["avisos"].append("Temperatura alta: %s °C" % temp)
    r["lineas"].append("Horas de uso: %s · temperatura: %s · desgaste: %s" % (
        util.miles(horas) if horas is not None else "-", ("%s °C" % temp) if temp else "-",
        ("%s %%" % desgaste) if desgaste is not None else "-"))
    if desgaste is not None and desgaste >= 100:
        r["graves"].append("El SSD superó su vida útil estimada (desgaste %s %%)" % desgaste)
    elif desgaste is not None and desgaste >= 90:
        r["avisos"].append("El SSD está cerca del final de su vida útil (desgaste %s %%)" % desgaste)


def _n(v):
    return "-" if v is None else util.miles(v)


def _smart_windows(disco, r):
    salud = disco.get("salud_so") or "?"
    ps = r"""
$d = Get-PhysicalDisk | Where-Object { [string]$_.DeviceId -eq '%s' } | Select-Object -First 1
$c = $null
try { $c = $d | Get-StorageReliabilityCounter -ErrorAction Stop } catch {}
[ordered]@{ salud=[string]$d.HealthStatus; estado=[string]($d.OperationalStatus -join ','); temp=$c.Temperature;
  desgaste=$c.Wear; horas=$c.PowerOnHours; lect_inc=$c.ReadErrorsUncorrected; escr_inc=$c.WriteErrorsUncorrected;
  lect_corr=$c.ReadErrorsCorrected }
""" % disco["id"]
    d = util.powershell(ps, timeout=60) or {}
    salud = d.get("salud") or salud
    salud = {"0": "Healthy", "1": "Warning", "2": "Unhealthy", "5": "Unknown"}.get(str(salud), str(salud))
    estado = d.get("estado") or "?"
    estado = {"2": "OK", "53264": "Online"}.get(str(estado), str(estado))
    r["lineas"].append("Salud según el sistema: %s · estado: %s" % (salud, estado))
    temp = d.get("temp")
    r["lineas"].append("Horas de uso: %s · temperatura: %s · desgaste: %s" % (
        util.miles(d["horas"]) if d.get("horas") else "-", ("%s °C" % temp) if temp else "-",
        ("%s %%" % d["desgaste"]) if d.get("desgaste") is not None else "-"))
    if d.get("lect_inc") or d.get("escr_inc"):
        r["lineas"].append("Errores incorregibles: lectura %s · escritura %s" % (d.get("lect_inc") or 0, d.get("escr_inc") or 0))
    r["disponible"] = salud in ("Healthy", "Warning", "Unhealthy")
    if salud == "Unhealthy":
        r["graves"].append("Windows informa que el disco no está sano")
    elif salud == "Warning":
        r["avisos"].append("Windows informa una advertencia sobre la salud del disco")
    if (d.get("lect_inc") or 0) > 0 or (d.get("escr_inc") or 0) > 0:
        r["graves"].append("Errores incorregibles de lectura/escritura registrados por el disco")
    if d.get("desgaste") is not None and d["desgaste"] >= 90:
        r["avisos"].append("El SSD está cerca del final de su vida útil (desgaste %s %%)" % d["desgaste"])


# =================================================================== superficie

class _Lector:
    """Abre un disco en crudo para lectura, sin caché cuando se puede."""

    def __init__(self, ruta):
        self.ruta = ruta
        self.fd = None
        self.f = None
        self.buf = None
        self.directo = False
        if ES_WINDOWS:
            self.f = open(ruta, "rb", buffering=0)
            self.buf = bytearray(BLOQUE)
        else:
            import mmap
            self.buf = mmap.mmap(-1, BLOQUE)
            flags = os.O_RDONLY
            if ES_LINUX and hasattr(os, "O_DIRECT"):
                try:
                    self.fd = os.open(ruta, flags | os.O_DIRECT)
                    self.directo = True
                except OSError:
                    self.fd = None
            if self.fd is None:
                self.fd = os.open(ruta, flags)
            if ES_MAC:
                try:
                    import fcntl
                    fcntl.fcntl(self.fd, 48, 1)  # F_NOCACHE
                except Exception:
                    pass

    def descartar_cache(self, off, n):
        if self.fd is not None and not self.directo and hasattr(os, "posix_fadvise"):
            try:
                os.posix_fadvise(self.fd, off, n, os.POSIX_FADV_DONTNEED)
            except Exception:
                pass

    def leer(self, off):
        if self.f is not None:
            self.f.seek(off)
            n = self.f.readinto(self.buf)
        elif hasattr(os, "preadv"):
            n = os.preadv(self.fd, [self.buf], off)
        else:
            os.lseek(self.fd, off, 0)
            n = os.readv(self.fd, [self.buf])
        if not n:
            raise OSError("lectura vacía")
        return n

    def cerrar(self):
        try:
            if self.f is not None:
                self.f.close()
            if self.fd is not None:
                os.close(self.fd)
        except Exception:
            pass


def superficie(disco, modo, reg, progreso, cancelado):
    cfg = MODOS.get(modo)
    r = {"hecha": False, "motivo": "", "modo": modo}
    if not cfg:
        r["motivo"] = "no se pidió"
        return r
    if not util.es_admin():
        r["motivo"] = "requiere ejecutar como administrador"
        return r
    tam = (int(disco.get("tam") or 0) // MB) * MB
    if ES_LINUX:
        n = util.leer_int("/sys/block/%s/size" % disco["id"])
        if n:
            tam = (n * 512 // MB) * MB
    if tam < 4 * MB:
        r["motivo"] = "no se conoce el tamaño del disco"
        return r
    zona = cfg["zona"]
    if cfg["zonas"] == 0 or tam <= cfg["zonas"] * zona:
        offsets = list(range(0, tam - MB, zona))
        zonas_reales = len(offsets)
    else:
        n = cfg["zonas"]
        paso = (tam - zona) / float(n - 1)
        offsets = [min(tam - zona, int(i * paso) // MB * MB) for i in range(n)]
        zonas_reales = n
    try:
        lector = _Lector(disco["raw"])
    except PermissionError:
        r["motivo"] = "el sistema no permitió leer el disco" + (
            " (en macOS, dale «Acceso total al disco» a la Terminal en Privacidad y seguridad)" if ES_MAC else "")
        return r
    except OSError as e:
        r["motivo"] = "no se pudo abrir el disco (%s)" % (e.strerror or e)
        return r

    hist = [0] * len(TRAMOS)
    ilegibles, malos = 0, []
    leidos = 0
    curva = []
    t_ini = time.time()
    consecutivos = 0
    abortado = ""
    ult_aviso = 0
    try:
        for iz, off in enumerate(offsets):
            if cancelado():
                abortado = "cancelado"
                break
            fin_zona = min(off + zona, tam)
            lector.descartar_cache(off, fin_zona - off)
            tz = time.perf_counter()
            bytes_zona = 0
            pos = off
            while pos < fin_zona:
                t0 = time.perf_counter()
                try:
                    n = lector.leer(pos)
                    dt = (time.perf_counter() - t0) * 1000.0
                    bytes_zona += n
                    consecutivos = 0
                    for i, (lim, _) in enumerate(TRAMOS):
                        if lim is None or dt < lim:
                            hist[i] += 1
                            break
                    if dt >= 600 and len(malos) < 50:
                        malos.append("bloque lento en %s (%.0f ms)" % (util.tam_disco(pos), dt))
                except OSError:
                    ilegibles += 1
                    consecutivos += 1
                    if len(malos) < 50:
                        malos.append("bloque ilegible en la posición %s" % util.tam_disco(pos))
                    if consecutivos >= 64:
                        abortado = "el disco dejó de responder"
                        break
                pos += BLOQUE
            dur = time.perf_counter() - tz
            leidos += bytes_zona
            if bytes_zona and dur > 0:
                curva.append(round(bytes_zona / dur / 1e6, 1))
            if abortado:
                break
            progreso((iz + 1) / float(len(offsets)))
            if time.time() - ult_aviso > 15:
                ult_aviso = time.time()
                reg("%s: superficie %d de %d zonas" % (disco["nombre_corto"], iz + 1, len(offsets)))
    finally:
        lector.cerrar()
    total = time.time() - t_ini
    r.update(hecha=True, nombre=cfg["nombre"], corto=cfg["corto"], zonas=zonas_reales, leidos=leidos,
             segundos=total, hist=hist, ilegibles=ilegibles, malos=malos, curva=curva, abortado=abortado,
             vel_prom=round(leidos / total / 1e6) if total > 0 else 0,
             vel_min=round(min(curva)) if curva else 0, vel_max=round(max(curva)) if curva else 0)
    return r


# =================================================================== prueba

def probar(disco, modo, reg, progreso, cancelado):
    disco = dict(disco)
    disco["nombre_corto"] = "Disco %s" % disco["numero"]
    det, graves, avisos = [], [], []
    desc = [disco["modelo"], util.tam_disco(disco["tam"])]
    if disco.get("tipo"):
        desc.append(disco["tipo"])
    if disco.get("bus"):
        desc.append(disco["bus"])
    if disco.get("sistema"):
        desc.append("tiene el sistema")
    if disco.get("es_programa"):
        desc.append("es el pendrive de este programa")
    det.append(" · ".join(desc))

    reg("%s: leyendo la salud (SMART)..." % disco["nombre_corto"])
    smart = leer_smart(disco)
    det.extend(smart["lineas"])
    graves += smart["graves"]
    avisos += smart["avisos"]
    progreso(0.05)

    if modo != "no":
        reg("%s: %s (solo lectura)..." % (disco["nombre_corto"], MODOS[modo]["nombre"] if MODOS.get(modo) else modo))
    sup = superficie(disco, modo, reg, lambda f: progreso(0.05 + 0.95 * f), cancelado)
    if sup.get("hecha"):
        det.append("Superficie: %s · %s en %s" % (sup["nombre"], util.tam_disco(sup["leidos"]),
                                                  util.duracion(sup["segundos"])))
        det.append("Tiempos por bloque: " + " · ".join("%s: %s" % (TRAMOS[i][1], util.miles(v))
                                                         for i, v in enumerate(sup["hist"]))
                   + " · ilegibles: %d" % sup["ilegibles"])
        det.append("Velocidad de lectura: promedio %s MB/s · mínima %s · máxima %s MB/s" % (
            util.miles(sup["vel_prom"]), util.miles(sup["vel_min"]), util.miles(sup["vel_max"])))
        if sup["ilegibles"]:
            graves.append("%d bloques ilegibles en la superficie" % sup["ilegibles"])
        lentos = sup["hist"][-1]
        if lentos > 5:
            graves.append("%d bloques muy lentos (más de 600 ms): posibles sectores débiles" % lentos)
        elif lentos:
            avisos.append("%d bloque(s) muy lento(s) (más de 600 ms)" % lentos)
        if sup["abortado"] and sup["abortado"] != "cancelado":
            graves.append("La lectura se detuvo: " + sup["abortado"])
        for m in sup["malos"][:8]:
            det.append("  " + m)
    elif modo != "no":
        det.append("Superficie: no evaluada (%s)" % sup.get("motivo"))

    if graves:
        estado = "FALLA"
        resumen = "; ".join(graves[:2])
    elif avisos:
        estado = "ADVERTENCIA"
        resumen = "; ".join(avisos[:2])
    elif not smart["disponible"] and not sup.get("hecha"):
        estado = "NO EVALUADO"
        resumen = "No se pudo leer la salud ni la superficie (%s)" % (sup.get("motivo") or "sin datos")
    else:
        partes = []
        if smart["disponible"]:
            partes.append("Salud")
        if sup.get("hecha"):
            partes.append("superficie" if partes else "Superficie")
        resumen = " y ".join(partes) + " sin fallas"
        if sup.get("hecha"):
            resumen += " (%s)" % sup["corto"]
        elif modo != "no" and sup.get("motivo"):
            resumen += " (superficie no evaluada: %s)" % sup["motivo"]
        estado = "PASA"
    reg("%s: %s" % (disco["nombre_corto"], resumen))
    return {"estado": estado, "resumen": resumen, "detalles": det, "problemas": graves + avisos,
            "curva": sup.get("curva") or []}
