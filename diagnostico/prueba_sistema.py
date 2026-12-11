"""Prueba «Sistema operativo»: revisa los registros del sistema en busca de
pantallazos (BSOD / kernel panic), apagados inesperados, errores de hardware,
errores de disco y cuelgues del driver de video. También revisa el espacio libre.
"""

import glob
import json
import os
import re
import time
from datetime import datetime

from . import util
from .util import ES_MAC, ES_WINDOWS

DIAS = 30

# Categorías comunes a todos los sistemas
CATEGORIAS = [
    ("pantallazos", "Pantallazos azules / cuelgues del sistema"),
    ("apagados", "Apagados sin cerrar el sistema"),
    ("hw_graves", "Errores de hardware informados por el procesador"),
    ("hw_corregidos", "Errores de hardware corregidos (avisos)"),
    ("disco", "Errores de disco y del sistema de archivos"),
    ("video", "Cuelgues del driver de video"),
]


def periodo(config):
    """Fecha desde la que se cuentan los errores (30 días o «desde hoy»)."""
    desde = time.time() - DIAS * 86400
    base = (config or {}).get("contar_desde")
    if base and base > desde:
        return base, True
    return desde, False


# ===================================================================== Windows

_PS_EVENTOS = r"""
$desde = [datetime]::Parse('%(desde)s', [Globalization.CultureInfo]::InvariantCulture)
function Ev($provs, $extra) {
  $todo = @()
  foreach ($p in $provs) {
    $f = @{LogName='System'; ProviderName=$p; StartTime=$desde}
    foreach ($k in $extra.Keys) { $f[$k] = $extra[$k] }
    try { $todo += @(Get-WinEvent -FilterHashtable $f -MaxEvents 300 -ErrorAction Stop) } catch {}
  }
  $todo
}
$r = [ordered]@{}
$r.pantallazos = Ev @('Microsoft-Windows-WER-SystemErrorReporting','BugCheck') @{Id=1001}
$r.apagados = Ev @('Microsoft-Windows-Kernel-Power') @{Id=41}
$r.apagados6008 = Ev @('EventLog') @{Id=6008}
$r.hw_graves = Ev @('Microsoft-Windows-WHEA-Logger') @{Level=1,2}
$r.hw_corregidos = Ev @('Microsoft-Windows-WHEA-Logger') @{Level=3}
$r.disco = @(Ev @('disk') @{Id=7,11,51}) + @(Ev @('Ntfs','Microsoft-Windows-Ntfs','stornvme','storahci','iaStorA','iaStorAC') @{Level=1,2})
$r.disco_avisos = Ev @('disk') @{Id=153}
$r.video = @(Ev @('Display') @{Id=4101}) + @(Ev @('nvlddmkm','amdkmdag','amdwddmg','igfx','igfxn') @{Level=1,2})
$o = [ordered]@{}
foreach ($k in $r.Keys) {
  $o[$k] = @($r[$k] | Sort-Object TimeCreated -Descending | ForEach-Object {
    $m = ("" + $_.Message) -replace '\s+', ' '
    if ($m.Length -gt 220) { $m = $m.Substring(0, 220) + '...' }
    [ordered]@{ t = $_.TimeCreated.ToString('yyyy-MM-dd HH:mm'); id = $_.Id; src = $_.ProviderName; msg = $m }
  })
}
$o
"""


def _windows(desde):
    txt = datetime.fromtimestamp(desde).strftime("%Y-%m-%dT%H:%M:%S")
    d = util.powershell(_PS_EVENTOS % {"desde": txt}, timeout=240)
    if d is None:
        return None, "no se pudo leer el registro de eventos de Windows"
    ev = {k: util.como_lista(d.get(k)) for k in d}
    # Kernel-Power 41 y EventLog 6008 suelen aparecer juntos por el mismo apagado:
    # se cuenta el mayor de los dos para no duplicar.
    if len(ev.get("apagados6008", [])) > len(ev.get("apagados", [])):
        ev["apagados"] = ev["apagados6008"]
    ev.pop("apagados6008", None)
    avisos_disco = ev.pop("disco_avisos", [])
    res = {}
    for k, _ in CATEGORIAS:
        res[k] = [{"t": e.get("t"), "txt": "%s %s: %s" % (e.get("src"), e.get("id"), e.get("msg") or "")}
                  for e in ev.get(k, [])]
    res["disco_reintentos"] = [{"t": e.get("t"), "txt": "disk 153: %s" % (e.get("msg") or "")} for e in avisos_disco]
    return res, "registro de eventos de Windows"


# ===================================================================== Linux

_PATRONES_LINUX = [
    ("pantallazos", re.compile(r"Kernel panic|BUG: |Oops: |general protection fault|watchdog: BUG: soft lockup|"
                               r"hard LOCKUP|rcu_sched self-detected stall|blocked for more than \d+ seconds", re.I)),
    ("hw_graves", re.compile(r"Machine check events logged|\[Hardware Error\].*(uncorrect|fatal)|"
                             r"EDAC .*UE |mce: \[Hardware Error\]|MCE: .*(fatal|uncorrect)", re.I)),
    ("hw_corregidos", re.compile(r"\[Hardware Error\].*corrected|EDAC .*CE |PCIe Bus Error.*Corrected", re.I)),
    ("disco", re.compile(r"I/O error, dev (?!loop|sr|fd)|Buffer I/O error on dev (?!loop|sr)|critical medium error|"
                         r"Medium Error|Unrecovered read error|EXT4-fs error|BTRFS (error|critical)|"
                         r"XFS .*(corruption|metadata I/O error)|nvme\d+.*(I/O \d+ QID \d+ timeout|controller is down|"
                         r"Removing after probe failure)|ata\d+.*(failed command: READ|failed command: WRITE)|"
                         r"F2FS-fs.*(error|fsck)", re.I)),
    ("video", re.compile(r"NVRM: Xid|amdgpu.*(ring \w+ timeout|GPU reset begin|GPU recovery)|i915.*GPU HANG|"
                         r"\[drm\].*GPU HANG|nouveau.*(fifo: fault|timeout)|xe .*GPU hang", re.I)),
]


def _linux(desde):
    jctl = util.buscar_programa("journalctl", ["/usr/bin/journalctl", "/bin/journalctl"])
    res = {k: [] for k, _ in CATEGORIAS}
    fuente = "registro del sistema (journalctl)"
    lineas = []
    since = datetime.fromtimestamp(desde).strftime("%Y-%m-%d %H:%M:%S")
    if jctl:
        _, out = util.ejecutar([jctl, "-k", "--since", since, "-o", "short-iso", "--no-pager", "-q", "-p", "warning"],
                               timeout=180)
        lineas = out.splitlines()
        # Apagados sin cerrar: journald los detecta al arrancar
        _, out2 = util.ejecutar([jctl, "--since", since, "-t", "systemd-journald", "-o", "json", "--no-pager", "-q",
                                 "--output-fields=MESSAGE,_BOOT_ID,__REALTIME_TIMESTAMP"], timeout=120)
        arranques = {}
        for l in out2.splitlines():
            try:
                j = json.loads(l)
            except ValueError:
                continue
            msg = j.get("MESSAGE") or ""
            if isinstance(msg, str) and "uncleanly shut down" in msg:
                b = j.get("_BOOT_ID", "")
                if b not in arranques:
                    t = int(j.get("__REALTIME_TIMESTAMP", "0")) / 1e6
                    arranques[b] = datetime.fromtimestamp(t).strftime("%Y-%m-%d %H:%M")
        res["apagados"] = [{"t": t, "txt": "El arranque anterior no se cerró bien (journald)"}
                           for t in sorted(arranques.values(), reverse=True)]
        if not lineas and not util.es_admin():
            fuente += " — sin permisos de administrador puede verse incompleto"
    else:
        for ruta in ("/var/log/kern.log", "/var/log/messages"):
            if os.path.isfile(ruta):
                lineas = util.leer(ruta).splitlines()[-200000:]
                fuente = ruta
                break
        if not lineas:
            lineas = util.salida(["dmesg"]).splitlines()
            fuente = "dmesg (solo desde el último arranque)"
    for l in lineas:
        for k, patron in _PATRONES_LINUX:
            if patron.search(l):
                t = l[:16].replace("T", " ") if re.match(r"\d{4}-\d\d-\d\dT", l) else ""
                res[k].append({"t": t, "txt": re.sub(r"^\S+\s+\S+\s+", "", l)[:220]})
                break
    # Kernel panics guardados en pstore
    for ruta in glob.glob("/var/lib/systemd/pstore/*") + glob.glob("/sys/fs/pstore/*"):
        try:
            mt = os.path.getmtime(ruta)
            if mt >= desde:
                res["pantallazos"].append({"t": datetime.fromtimestamp(mt).strftime("%Y-%m-%d %H:%M"),
                                           "txt": "Volcado de cuelgue guardado: " + os.path.basename(ruta)})
        except OSError:
            pass
    for k in res:
        res[k].sort(key=lambda e: e["t"], reverse=True)
    return res, fuente


# ===================================================================== macOS

def _mac(desde):
    res = {k: [] for k, _ in CATEGORIAS}
    carpetas = ["/Library/Logs/DiagnosticReports", "/Library/Logs/DiagnosticReports/Retired",
                os.path.expanduser("~/Library/Logs/DiagnosticReports")]
    for c in carpetas:
        for ruta in glob.glob(os.path.join(c, "*")):
            nombre = os.path.basename(ruta)
            try:
                mt = os.path.getmtime(ruta)
            except OSError:
                continue
            if mt < desde:
                continue
            t = datetime.fromtimestamp(mt).strftime("%Y-%m-%d %H:%M")
            bajo = nombre.lower()
            if bajo.endswith(".panic") or bajo.startswith("kernel") or "panic" in bajo:
                res["pantallazos"].append({"t": t, "txt": "Kernel panic: " + nombre})
            elif "sleep wake failure" in bajo or "sleepwake" in bajo:
                res["hw_corregidos"].append({"t": t, "txt": "Falla al despertar del reposo: " + nombre})
            elif bajo.startswith(("gpurestart", "gpu restart")) or "gpuevent" in bajo:
                res["video"].append({"t": t, "txt": "Reinicio de la GPU: " + nombre})
    # Causa del apagado anterior (registro unificado; puede tardar)
    dias = max(1, int((time.time() - desde) / 86400) + 1)
    _, out = util.ejecutar(["log", "show", "--style", "compact", "--last", "%dd" % dias, "--predicate",
                            'eventMessage CONTAINS "Previous shutdown cause"'], timeout=150)
    causas_normales = {"5", "3", "7"}   # 5 normal, 3 botón de encendido, 7 reinicio por software
    for l in out.splitlines():
        m = re.search(r"Previous shutdown cause:\s*(-?\d+)", l)
        if m and m.group(1) not in causas_normales:
            res["apagados"].append({"t": l[:16], "txt": "Causa de apagado %s" % m.group(1)})
    for k in res:
        res[k].sort(key=lambda e: e["t"], reverse=True)
    fuente = "informes de diagnóstico y registro unificado de macOS"
    if not out:
        fuente = "informes de diagnóstico de macOS"
    return res, fuente


# ===================================================================== prueba

def probar(inv, config, reg, progreso, cancelado):
    desde, desde_hoy = periodo(config)
    reg("Sistema: leyendo los registros de errores...")
    progreso(0.1)
    try:
        if ES_WINDOWS:
            res, fuente = _windows(desde)
        elif ES_MAC:
            res, fuente = _mac(desde)
        else:
            res, fuente = _linux(desde)
    except Exception as e:
        res, fuente = None, "error: %s" % e
    progreso(0.9)

    det, prob = [], []
    dias = max(1, int(round((time.time() - desde) / 86400.0)))
    det.append("Período revisado: desde el %s (%s) · fuente: %s" % (
        util.fecha_txt(desde), "contando desde que se pidió" if desde_hoy else "%d días" % dias, fuente))

    estado = "PASA"
    eventos = {}
    if res is None:
        estado = "NO EVALUADO"
        det.append("No se pudieron leer los registros: " + fuente)
    else:
        for k, nombre in CATEGORIAS:
            n = len(res.get(k, []))
            eventos[k] = res.get(k, [])[:15]
            linea = "%s: %d" % (nombre, n)
            if n:
                linea += " (último: %s)" % (res[k][0].get("t") or "?")
            det.append(linea)
        if res.get("disco_reintentos"):
            det.append("Reintentos de lectura/escritura del disco (avisos): %d" % len(res["disco_reintentos"]))
            eventos["disco_reintentos"] = res["disco_reintentos"][:15]

        n = {k: len(res.get(k, [])) for k, _ in CATEGORIAS}
        graves, avisos = [], []
        if n["pantallazos"] >= 2:
            graves.append("%d pantallazos/cuelgues del sistema" % n["pantallazos"])
        elif n["pantallazos"] == 1:
            avisos.append("1 pantallazo/cuelgue del sistema")
        if n["apagados"] >= 3:
            graves.append("%d apagados sin cerrar el sistema" % n["apagados"])
        elif n["apagados"]:
            avisos.append("%d apagado(s) sin cerrar el sistema (puede ser un corte de luz o apagado forzado)" % n["apagados"])
        if n["hw_graves"]:
            graves.append("%d errores de hardware graves" % n["hw_graves"])
        if n["hw_corregidos"] >= 10:
            avisos.append("%d errores de hardware corregidos" % n["hw_corregidos"])
        if n["disco"]:
            graves.append("%d errores de disco o del sistema de archivos" % n["disco"])
        if len(res.get("disco_reintentos", [])) >= 5:
            avisos.append("%d reintentos de acceso al disco" % len(res["disco_reintentos"]))
        if n["video"] >= 5:
            graves.append("%d cuelgues del driver de video" % n["video"])
        elif n["video"]:
            avisos.append("%d cuelgue(s) del driver de video" % n["video"])
        if graves:
            estado = "FALLA"
        elif avisos:
            estado = "ADVERTENCIA"
        prob.extend(graves + avisos)

    # Espacio libre
    from . import sysinfo
    for v in sysinfo.volumenes():
        if not v["total"]:
            continue
        pct = 100.0 * v["libre"] / v["total"]
        det.append("Espacio libre en %s: %s de %s (%d %%)" % (v["montaje"], util.tam_disco(v["libre"]),
                                                             util.tam_disco(v["total"]), round(pct)))
        es_sistema = v["montaje"] in ("/", "C:\\") or v["montaje"].upper().startswith(
            (os.environ.get("SystemDrive", "C:") + "\\").upper())
        if es_sistema and (pct < 10 or v["libre"] < 10e9):
            prob.append("Poco espacio libre en %s (%s)" % (v["montaje"], util.tam_disco(v["libre"])))
            if estado == "PASA":
                estado = "ADVERTENCIA"

    if estado == "PASA":
        resumen = "Sin pantallazos, apagados repetidos ni errores graves en %s" % (
            "el período revisado" if desde_hoy else "%d días" % dias)
    elif estado == "NO EVALUADO":
        resumen = "No se pudieron leer los registros del sistema"
    else:
        resumen = "; ".join(prob[:3])
    reg("Sistema: " + resumen)
    progreso(1.0)
    return {"estado": estado, "resumen": resumen, "detalles": det, "problemas": prob, "eventos": eventos}
