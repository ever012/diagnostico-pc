"""Sensores en vivo: uso y frecuencia del procesador, temperaturas y uso de la GPU.

Se toma una muestra cada 2 segundos en un hilo aparte. Cada fuente es
opcional: si el equipo no informa un dato, queda en None.
"""

import glob
import os
import re
import subprocess
import threading
import time

from . import util
from .util import ES_LINUX, ES_MAC, ES_WINDOWS

INTERVALO = 2.0
MAX_MUESTRAS = 30000

try:
    import psutil  # type: ignore  # opcional
except Exception:
    psutil = None


# ------------------------------------------------------------ uso de CPU

class _UsoCPU:
    def __init__(self):
        self.prev = None
        if psutil:
            psutil.cpu_percent(None)

    def leer(self):
        if psutil:
            return float(psutil.cpu_percent(None))
        if ES_LINUX:
            return self._linux()
        if ES_WINDOWS:
            return self._windows()
        if ES_MAC:
            return self._mac()
        return None

    def _delta(self, ocupado, total):
        prev, self.prev = self.prev, (ocupado, total)
        if not prev or total - prev[1] <= 0:
            return None
        return max(0.0, min(100.0, 100.0 * (ocupado - prev[0]) / (total - prev[1])))

    def _linux(self):
        try:
            with open("/proc/stat") as f:
                v = [int(x) for x in f.readline().split()[1:]]
            inactivo = v[3] + (v[4] if len(v) > 4 else 0)
            total = sum(v[:8])
            return self._delta(total - inactivo, total)
        except Exception:
            return None

    def _windows(self):
        try:
            import ctypes

            class FT(ctypes.Structure):
                _fields_ = [("lo", ctypes.c_ulong), ("hi", ctypes.c_ulong)]
            i, k, u = FT(), FT(), FT()
            ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(i), ctypes.byref(k), ctypes.byref(u))

            def n(x):
                return (x.hi << 32) | x.lo
            inactivo, total = n(i), n(k) + n(u)  # kernel incluye el tiempo inactivo
            return self._delta(total - inactivo, total)
        except Exception:
            return None

    def _mac(self):
        out = util.salida(["top", "-l", "2", "-n", "0", "-s", "1"], timeout=10)
        lineas = [l for l in out.splitlines() if l.startswith("CPU usage")]
        if not lineas:
            return None
        m = re.search(r"([\d.]+)% idle", lineas[-1])
        return 100.0 - float(m.group(1)) if m else None


# ------------------------------------------------------------ frecuencia

class _FrecuenciaCPU:
    def __init__(self, mhz_base=None):
        self.pdh = None
        self.mhz_base = mhz_base
        if ES_WINDOWS:
            self._iniciar_pdh()

    def _iniciar_pdh(self):
        try:
            import ctypes
            pdh = ctypes.WinDLL("pdh")
            q = ctypes.c_void_p()
            if pdh.PdhOpenQueryW(None, None, ctypes.byref(q)) != 0:
                return
            c_perf, c_base = ctypes.c_void_p(), ctypes.c_void_p()
            r1 = pdh.PdhAddEnglishCounterW(q, ctypes.c_wchar_p(r"\Processor Information(_Total)\% Processor Performance"),
                                           None, ctypes.byref(c_perf))
            r2 = pdh.PdhAddEnglishCounterW(q, ctypes.c_wchar_p(r"\Processor Information(_Total)\Processor Frequency"),
                                           None, ctypes.byref(c_base))
            if r1 != 0:
                return
            pdh.PdhCollectQueryData(q)
            self.pdh = (pdh, q, c_perf, c_base if r2 == 0 else None)
        except Exception:
            self.pdh = None

    def _pdh_valor(self, contador):
        import ctypes

        class VAL(ctypes.Structure):
            _fields_ = [("CStatus", ctypes.c_ulong), ("doubleValue", ctypes.c_double)]
        v = VAL()
        pdh = self.pdh[0]
        if pdh.PdhGetFormattedCounterValue(contador, 0x00000200, None, ctypes.byref(v)) == 0:
            return v.doubleValue
        return None

    def leer(self):
        try:
            if self.pdh:
                pdh, q, c_perf, c_base = self.pdh
                pdh.PdhCollectQueryData(q)
                perf = self._pdh_valor(c_perf)
                base = (self._pdh_valor(c_base) if c_base else None) or self.mhz_base
                if perf and base:
                    return int(base * perf / 100.0)
            if ES_LINUX:
                vals = []
                for p in glob.glob("/sys/devices/system/cpu/cpu[0-9]*/cpufreq/scaling_cur_freq"):
                    v = util.leer_int(p)
                    if v:
                        vals.append(v)
                if vals:
                    return int(sum(vals) / len(vals) / 1000)
            if psutil and not ES_WINDOWS:
                f = psutil.cpu_freq()
                if f and f.current:
                    return int(f.current)
        except Exception:
            pass
        return None


# ------------------------------------------------------------ temperaturas

def _hwmon_linux():
    """Devuelve (temp_cpu, temp_gpu) leyendo /sys/class/hwmon."""
    cpu = gpu = None
    try:
        for d in glob.glob("/sys/class/hwmon/hwmon*"):
            nombre = util.leer(os.path.join(d, "name"))
            temps = {}
            for f in glob.glob(os.path.join(d, "temp*_input")):
                v = util.leer_int(f)
                if v is None:
                    continue
                etiqueta = util.leer(f.replace("_input", "_label")) or os.path.basename(f)
                temps[etiqueta] = v / 1000.0
            if not temps:
                continue
            if nombre in ("k10temp", "zenpower"):
                cpu = temps.get("Tdie") or temps.get("Tctl") or max(temps.values())
            elif nombre == "coretemp":
                paquetes = [v for k, v in temps.items() if k.startswith("Package")]
                cpu = max(paquetes) if paquetes else max(temps.values())
            elif nombre in ("cpu_thermal", "soc_thermal", "cpu-thermal") and cpu is None:
                cpu = max(temps.values())
            elif nombre in ("amdgpu", "nouveau", "i915", "xe", "radeon"):
                g = temps.get("edge") or temps.get("junction") or max(temps.values())
                gpu = max(gpu or 0, g)
        if cpu is None:
            for z in glob.glob("/sys/class/thermal/thermal_zone*"):
                if util.leer(os.path.join(z, "type")) in ("x86_pkg_temp", "cpu-thermal", "cpu_thermal"):
                    v = util.leer_int(os.path.join(z, "temp"))
                    if v:
                        cpu = v / 1000.0
    except Exception:
        pass
    return cpu, gpu


class _ProcesoLineas:
    """Lanza un programa que imprime una línea por muestra y guarda la última."""

    def __init__(self, cmd, al_leer):
        self.al_leer = al_leer
        self.proc = None
        try:
            self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                         stdin=subprocess.DEVNULL, creationflags=util._NO_WINDOW,
                                         universal_newlines=True, bufsize=1)
            threading.Thread(target=self._bucle, daemon=True).start()
        except Exception:
            self.proc = None

    def _bucle(self):
        try:
            for linea in self.proc.stdout:
                try:
                    self.al_leer(linea.strip())
                except Exception:
                    pass
        except Exception:
            pass

    def cerrar(self):
        try:
            if self.proc and self.proc.poll() is None:
                self.proc.terminate()
        except Exception:
            pass


def _numero(s):
    try:
        return float(s.strip().replace(",", "."))
    except Exception:
        return None


_PS_LHM = r"""
$ns = $null
foreach ($n in 'root/LibreHardwareMonitor','root/OpenHardwareMonitor') {
  try { if (Get-CimInstance -Namespace $n -ClassName Sensor -ErrorAction Stop | Select-Object -First 1) { $ns = $n; break } } catch {}
}
if (-not $ns) { 'NO'; exit }
$inv = [Globalization.CultureInfo]::InvariantCulture
while ($true) {
  try {
    $s = Get-CimInstance -Namespace $ns -ClassName Sensor -Filter "SensorType='Temperature'"
    $c = ($s | Where-Object { $_.Identifier -match 'cpu' } | Measure-Object -Property Value -Maximum).Maximum
    $g = ($s | Where-Object { $_.Identifier -match 'gpu' } | Measure-Object -Property Value -Maximum).Maximum
    [Console]::Out.WriteLine([string]::Format($inv, '{0};{1}', $c, $g))
  } catch {}
  Start-Sleep -Seconds 2
}
"""


class Sensores:
    def __init__(self, inv=None):
        self.lock = threading.Lock()
        self.serie = []
        self.ahora = {}
        self.uso = _UsoCPU()
        self.frec = _FrecuenciaCPU((inv or {}).get("cpu", {}).get("mhz_max"))
        self._nv = {}
        self._lhm = (None, None)
        self._procesos = []
        self._parar = threading.Event()
        self.fuentes = []
        self.t0 = time.time()

    # -- fuentes externas
    def _iniciar_nvidia(self):
        exe = util.buscar_programa("nvidia-smi", [
            os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "nvidia-smi.exe"),
            r"C:\Program Files\NVIDIA Corporation\NVSMI\nvidia-smi.exe"])
        if not exe:
            return

        def al_leer(linea):
            p = linea.split(",")
            if len(p) >= 3:
                self._nv[p[0].strip()] = (_numero(p[1]), _numero(p[2]), time.time())
        self._procesos.append(_ProcesoLineas(
            [exe, "--query-gpu=index,temperature.gpu,utilization.gpu", "--format=csv,noheader,nounits", "-l", "2"],
            al_leer))
        self.fuentes.append("nvidia-smi")

    def _iniciar_lhm(self):
        import base64
        cod = base64.b64encode(_PS_LHM.encode("utf-16-le")).decode("ascii")

        def al_leer(linea):
            if linea == "NO":
                return
            p = linea.split(";")
            if len(p) == 2:
                self._lhm = (_numero(p[0]) if p[0] else None, _numero(p[1]) if p[1] else None)
        self._procesos.append(_ProcesoLineas(
            ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-EncodedCommand", cod],
            al_leer))

    def iniciar(self):
        self._iniciar_nvidia()
        if ES_WINDOWS:
            self._iniciar_lhm()
        threading.Thread(target=self._bucle, daemon=True, name="sensores").start()

    def detener(self):
        self._parar.set()
        for p in self._procesos:
            p.cerrar()

    # -- muestreo
    def _muestra(self):
        m = {"t": round(time.time(), 1), "cpu_uso": None, "cpu_mhz": None,
             "cpu_temp": None, "gpu_temp": None, "gpu_uso": None}
        m["cpu_uso"] = self.uso.leer()
        m["cpu_mhz"] = self.frec.leer()
        cpu_t = gpu_t = None
        if ES_LINUX:
            cpu_t, gpu_t = _hwmon_linux()
            if gpu_t is not None:
                for p in glob.glob("/sys/class/drm/card*/device/gpu_busy_percent"):
                    v = util.leer_int(p)
                    if v is not None:
                        m["gpu_uso"] = max(m["gpu_uso"] or 0, v)
        if psutil and cpu_t is None and hasattr(psutil, "sensors_temperatures"):
            try:
                for nombre, lista in (psutil.sensors_temperatures() or {}).items():
                    if nombre in ("k10temp", "coretemp", "zenpower", "cpu_thermal") and lista:
                        cpu_t = max(x.current for x in lista)
            except Exception:
                pass
        if self._lhm[0] is not None:
            cpu_t = self._lhm[0]
        if self._lhm[1] is not None:
            gpu_t = self._lhm[1]
        ahora = time.time()
        nv = [v for v in self._nv.values() if ahora - v[2] < 10]
        if nv:
            temps = [v[0] for v in nv if v[0] is not None]
            usos = [v[1] for v in nv if v[1] is not None]
            if temps:
                gpu_t = max(temps)
            if usos:
                m["gpu_uso"] = max(usos)
        if cpu_t is not None and 0 < cpu_t < 150:
            m["cpu_temp"] = round(cpu_t, 1)
        if gpu_t is not None and 0 < gpu_t < 150:
            m["gpu_temp"] = round(gpu_t, 1)
        if m["cpu_uso"] is not None:
            m["cpu_uso"] = round(m["cpu_uso"], 1)
        return m

    def _bucle(self):
        while not self._parar.is_set():
            inicio = time.time()
            try:
                m = self._muestra()
                with self.lock:
                    self.serie.append(m)
                    if len(self.serie) > MAX_MUESTRAS:
                        del self.serie[: len(self.serie) - MAX_MUESTRAS]
                    self.ahora = m
            except Exception:
                pass
            self._parar.wait(max(0.2, INTERVALO - (time.time() - inicio)))

    def desde(self, t):
        with self.lock:
            return [m for m in self.serie if m["t"] > t]

    def ultimo(self):
        with self.lock:
            return dict(self.ahora)

    def entre(self, t0, t1):
        with self.lock:
            return [m for m in self.serie if t0 <= m["t"] <= t1]
