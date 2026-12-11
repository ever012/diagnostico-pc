"""Prueba de memoria RAM: ocupa toda la memoria libre posible, la llena con
patrones (fijos, aleatorios que cambian de lugar y la propia dirección) y
verifica que cada byte se lea igual a como se escribió.

No reemplaza a un MemTest86 arrancado desde USB (que prueba el 100 % de la
RAM), pero detecta la gran mayoría de módulos defectuosos o inestables.
"""

import multiprocessing as mp
import os
import queue
import re
import time
from array import array

from . import util
from .util import ES_LINUX, ES_MAC, ES_WINDOWS

MB = 1024 * 1024


def memoria():
    """(total, disponible) en bytes."""
    try:
        import psutil  # type: ignore
        vm = psutil.virtual_memory()
        return int(vm.total), int(vm.available)
    except Exception:
        pass
    total = disp = 0
    try:
        if ES_LINUX:
            info = {}
            for l in util.leer("/proc/meminfo").splitlines():
                p = l.split()
                if len(p) >= 2:
                    info[p[0].rstrip(":")] = int(p[1]) * 1024
            total = info.get("MemTotal", 0)
            disp = info.get("MemAvailable", info.get("MemFree", 0) + info.get("Cached", 0))
            # Si el programa corre dentro de un límite de memoria (cgroup), se respeta
            for lim_f, uso_f in (("/sys/fs/cgroup/memory.max", "/sys/fs/cgroup/memory.current"),
                                 ("/sys/fs/cgroup/memory/memory.limit_in_bytes",
                                  "/sys/fs/cgroup/memory/memory.usage_in_bytes")):
                lim, uso = util.leer(lim_f), util.leer_int(uso_f)
                if lim.isdigit() and uso is not None and int(lim) < total:
                    disp = min(disp, int(lim) - uso)
        elif ES_WINDOWS:
            import ctypes

            class MS(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("a", ctypes.c_ulonglong), ("b", ctypes.c_ulonglong), ("c", ctypes.c_ulonglong),
                            ("d", ctypes.c_ulonglong), ("e", ctypes.c_ulonglong)]
            m = MS()
            m.dwLength = ctypes.sizeof(MS)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
            total, disp = int(m.ullTotalPhys), int(m.ullAvailPhys)
        elif ES_MAC:
            total = int(util.salida(["sysctl", "-n", "hw.memsize"]).strip() or 0)
            out = util.salida(["vm_stat"])
            pag = re.search(r"page size of (\d+)", out)
            tam_pag = int(pag.group(1)) if pag else 4096
            v = {}
            for l in out.splitlines():
                m = re.match(r"(.+?):\s+(\d+)\.", l)
                if m:
                    v[m.group(1)] = int(m.group(2))
            disp = tam_pag * (v.get("Pages free", 0) + v.get("Pages inactive", 0) +
                              v.get("Pages speculative", 0) + v.get("Pages purgeable", 0))
    except Exception:
        pass
    return total, disp


def _comparar(mv, ini, esperado, B):
    """Compara un tramo; si no coincide, devuelve (posición, esperado, leído, bytes_mal)."""
    real = mv[ini:ini + B]
    if real == esperado:
        return None
    real = bytes(real)
    malos = 0
    primero = None
    paso = 4096
    for j in range(0, B, paso):
        if real[j:j + paso] != esperado[j:j + paso]:
            for k in range(j, min(B, j + paso)):
                if real[k] != esperado[k]:
                    malos += 1
                    if primero is None:
                        primero = k
    return (ini + (primero or 0), esperado[primero or 0], real[primero or 0], malos)


def _bloque_direccion(idx, j, B):
    base = (idx << 44) | (j * (B // 8))
    return array("Q", range(base, base + B // 8)).tobytes()


def _trabajador(idx, nbytes, fin, parar, cola):
    util.bajar_prioridad()
    B = MB
    n = max(1, nbytes // B)
    buf = None
    while n > 0:
        try:
            buf = bytearray(n * B)
            break
        except MemoryError:
            n = int(n * 0.9)
    if buf is None:
        cola.put(("listo", idx, 0))
        cola.put(("fin", idx, 0, 0, 0))
        return
    cola.put(("listo", idx, n * B))
    mv = memoryview(buf)
    fijos = {0x00: b"\x00" * B, 0xFF: b"\xff" * B, 0x55: b"\x55" * B, 0xAA: b"\xaa" * B}
    secuencia = ["aleatorio", 0x00, 0xFF, "aleatorio", 0x55, 0xAA, "direccion"]
    pasadas = 0
    escritos = 0
    errores = 0
    reportes = 0
    ult = time.time()
    p = 0

    def tiempo_agotado():
        return time.time() >= fin or parar.is_set()

    while not tiempo_agotado():
        tipo = secuencia[p % len(secuencia)]
        p += 1
        aleatorios = [os.urandom(B) for _ in range(17)] if tipo == "aleatorio" else None
        desplaz = p * 5

        def esperado(j):
            if tipo == "aleatorio":
                return aleatorios[(j + desplaz) % 17]
            if tipo == "direccion":
                return _bloque_direccion(idx, j, B)
            return fijos[tipo]

        completa = True
        # escritura
        for j in range(n):
            mv[j * B:(j + 1) * B] = esperado(j)
            if j % 64 == 63 and tiempo_agotado():
                completa = False
                n_escritos = j + 1
                break
        else:
            n_escritos = n
        # verificación
        for j in range(n_escritos):
            r = _comparar(buf, j * B, esperado(j), B)
            if r:
                errores += r[3]
                if reportes < 20:
                    reportes += 1
                    cola.put(("error", idx, "posición %s: esperado %02X, leído %02X (%d bytes distintos en ese MB, patrón %s)"
                              % (util.tam_ram(r[0]), r[1], r[2], r[3], tipo if isinstance(tipo, str) else "%02X" % tipo)))
            escritos += B
            ahora = time.time()
            if ahora - ult >= 1.0:
                cola.put(("latido", idx, pasadas, escritos, errores))
                ult = ahora
        if completa:
            pasadas += 1
    cola.put(("fin", idx, pasadas, escritos, errores))


def probar(inv, minutos, ctx):
    total, disp = memoria()
    instalada = inv["ram"].get("instalada") or total
    reserva = max(1024 * MB, int(total * 0.08))
    objetivo = max(64 * MB, min(int(total * 0.9), int(disp * 0.85), disp - reserva))
    hilos = max(1, min(os.cpu_count() or 1, 8, objetivo // (256 * MB) or 1))
    por_hilo = (objetivo // hilos // MB) * MB
    dur = max(5.0, float(minutos) * 60.0)
    ctx.reg("RAM: preparando %s en %d procesos..." % (util.tam_ram(por_hilo * hilos), hilos))
    mpctx = mp.get_context("spawn")
    parar = mpctx.Event()
    cola = mpctx.Queue()
    t_ini = time.time()
    fin = t_ini + dur
    procs = []
    for i in range(hilos):
        pr = mpctx.Process(target=_trabajador, args=(i, por_hilo, fin, parar, cola), daemon=True)
        pr.start()
        procs.append(pr)
    asignado = [0] * hilos
    pasadas = [0] * hilos
    escritos = [0] * hilos
    errores = [0] * hilos
    terminados = set()
    caidos = {}
    mensajes = []
    ult_estado = 0
    avisado = False
    cancel = False
    while True:
        try:
            m = cola.get(timeout=0.5)
            tipo, idx = m[0], m[1]
            if tipo == "listo":
                asignado[idx] = m[2]
            elif tipo in ("latido", "fin"):
                pasadas[idx], escritos[idx], errores[idx] = m[2], m[3], m[4]
                if tipo == "fin":
                    terminados.add(idx)
            elif tipo == "error":
                if len(mensajes) < 30:
                    mensajes.append("Proceso %d: %s" % (idx, m[2]))
                    ctx.reg("RAM: ERROR %s" % m[2])
        except queue.Empty:
            pass
        ahora = time.time()
        if not avisado and all(asignado):
            avisado = True
            ctx.reg("RAM: probando %s durante %s" % (util.tam_ram(sum(asignado)), util.duracion(dur)))
        if ctx.cancelado() and not cancel:
            cancel = True
            parar.set()
        for i, pr in enumerate(procs):
            if i not in terminados and i not in caidos and not pr.is_alive() and pr.exitcode not in (None, 0):
                caidos[i] = pr.exitcode
                ctx.reg("RAM: el proceso %d terminó inesperadamente (código %s)" % (i, pr.exitcode))
        if all(i in terminados or i in caidos for i in range(hilos)):
            break
        if ahora > fin + 300:
            break
        if ahora - ult_estado > 2:
            ult_estado = ahora
            ctx.progreso(min(1.0, (ahora - t_ini) / dur))
            ctx.estado("RAM: probando %s · %s verificados · %d errores · faltan %s" % (
                util.tam_ram(sum(asignado)), util.tam_ram(sum(escritos)), sum(errores),
                util.duracion(max(0, fin - ahora))))
    parar.set()
    for pr in procs:
        pr.join(timeout=10)
        if pr.is_alive():
            pr.terminate()
    t_total = time.time() - t_ini
    probada = sum(asignado)
    det, graves, avisos = [], [], []
    det.append("RAM instalada: %s · visible para el sistema: %s" % (util.tam_ram(instalada), util.tam_ram(total)))
    pct = 100.0 * probada / instalada if instalada else 0
    det.append("Memoria probada: %s = %d %% de la RAM instalada (el resto lo usan el sistema y los programas abiertos)"
               % (util.tam_ram(probada), round(pct)))
    det.append("Duración: %s · pasadas completas: %d (patrones 00/FF/55/AA, aleatorios que cambian de lugar y "
               "dirección propia)" % (util.duracion(t_total), min(pasadas) if pasadas else 0))
    det.append("Escritos y verificados: %s · %s bytes con error" % (util.tam_ram(sum(escritos)), util.miles(sum(errores))))
    for mod in inv["ram"].get("modulos") or []:
        det.append("Módulo %s: %s %s %s MT/s %s %s" % (mod.get("slot", ""), util.tam_ram(mod["capacidad"]),
                                                     mod.get("tipo", ""), mod.get("velocidad") or "?",
                                                     mod.get("fabricante", ""), mod.get("parte", "")))
    for m in mensajes[:10]:
        det.append("  " + m)
    if sum(errores):
        graves.append("%s bytes leídos distintos a lo escrito: la memoria RAM tiene errores" % util.miles(sum(errores)))
    if caidos:
        killed = any(c in (-9, 9, -15) for c in caidos.values())
        if killed:
            avisos.append("El sistema cerró parte de la prueba por falta de memoria (no es una falla de la RAM)")
        else:
            graves.append("%d proceso(s) de la prueba se cerraron inesperadamente" % len(caidos))
    if probada and pct < 40:
        avisos.append("Solo se pudo probar el %d %% de la RAM: cierra otros programas para probar más" % round(pct))
    if graves:
        estado, resumen = "FALLA", "; ".join(graves[:2])
    elif not probada:
        estado, resumen = "NO EVALUADO", "No se pudo reservar memoria para la prueba"
    elif cancel and sum(escritos) == 0:
        estado, resumen = "NO EVALUADO", "Cancelada"
    elif avisos:
        estado, resumen = "ADVERTENCIA", "; ".join(avisos[:2])
    else:
        estado = "PASA"
        resumen = "Sin errores en %s sobre el %d %% de la RAM instalada" % (util.duracion(t_total), round(pct))
        if cancel:
            resumen += " (cancelada)"
    ctx.reg("RAM: " + resumen)
    return {"estado": estado, "resumen": resumen, "detalles": det, "problemas": graves + avisos}
