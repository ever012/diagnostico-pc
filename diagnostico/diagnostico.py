"""Orquestador: corre las pruebas en orden, va guardando el avance en disco
(para que un cuelgue o reinicio quede registrado) y arma el resultado final.
"""

import os
import threading
import time
import traceback
import uuid
from datetime import datetime

from . import util, sysinfo, prueba_sistema, prueba_disco, prueba_cpu, prueba_ram, bateria, reporte_pdf
from .version import NOMBRE, VERSION

CARPETA_REPORTES = os.path.join(util.RAIZ, "reportes")
CARPETA_DATOS = os.path.join(util.RAIZ, "datos")
ESTADOS = ("PASA", "FALLA", "ADVERTENCIA", "NO EVALUADO")

# Velocidad aproximada de lectura (MB/s) para estimar la duración
_VEL = {"NVMe": 1500, "SSD": 400, "HDD": 120, "USB": 60, "MMC": 40}


def veredicto(pasos):
    estados = [p["resultado"]["estado"] for p in pasos if p.get("resultado")]
    if "FALLA" in estados:
        return "CON FALLAS"
    if "ADVERTENCIA" in estados:
        return "CON ADVERTENCIAS"
    if any(e == "PASA" for e in estados):
        return "SIN FALLAS"
    return "SIN DATOS"


class _Ctx:
    def __init__(self, diag, paso):
        self.diag = diag
        self.paso = paso
        self.sensores = diag.sensores

    def reg(self, msg):
        self.diag.registrar(msg)

    def progreso(self, f):
        self.diag.progreso_paso = max(0.0, min(1.0, float(f)))

    def cancelado(self):
        return self.diag.cancelar_evt.is_set()

    def estado(self, txt):
        self.diag.texto = txt


class Diagnostico:
    def __init__(self, sensores):
        self.sensores = sensores
        self.lock = threading.RLock()
        self.corriendo = False
        self.rep = None
        self.carpeta = None
        self.registro = []
        self.texto = ""
        self.paso_actual = -1
        self.progreso_paso = 0.0
        self.cancelar_evt = threading.Event()
        self.gpu = None
        self.gpu_evt = threading.Event()
        self.reparando = None
        os.makedirs(CARPETA_REPORTES, exist_ok=True)
        os.makedirs(CARPETA_DATOS, exist_ok=True)
        util.ajustar_dueno(CARPETA_REPORTES)
        util.ajustar_dueno(CARPETA_DATOS)
        self.aviso_interrupcion = self._revisar_interrumpidos()

    # ------------------------------------------------------------ config
    def config(self):
        return util.cargar_json(os.path.join(CARPETA_DATOS, "config.json"), {}) or {}

    def guardar_config(self, cfg):
        util.guardar_json(os.path.join(CARPETA_DATOS, "config.json"), cfg)

    # ------------------------------------------------------------ registro
    def registrar(self, msg):
        linea = "[%s] %s" % (util.hora_txt(), msg)
        with self.lock:
            self.registro.append(linea)
            if len(self.registro) > 5000:
                del self.registro[:1000]
        if self.carpeta:
            try:
                ruta = os.path.join(self.carpeta, "registro.txt")
                with open(ruta, "a", encoding="utf-8") as f:
                    f.write(linea + "\n")
            except Exception:
                pass

    # ------------------------------------------------------------ pasos
    def _armar_pasos(self, op, inv):
        pasos = []
        if op.get("sistema"):
            pasos.append({"id": "sistema", "nombre": "Sistema operativo", "corto": "Sistema", "est": 25})
        discos = {d["id"]: d for d in inv["discos"]}
        modo = op.get("superficie", "rapida")
        for did in op.get("discos") or []:
            d = discos.get(str(did))
            if not d:
                continue
            vel = _VEL.get(d.get("bus")) or _VEL.get(d.get("tipo")) or 100
            cfg = prueba_disco.MODOS.get(modo)
            if not cfg or not util.es_admin():
                est = 5
            elif cfg["zonas"]:
                est = 5 + min(d["tam"], cfg["zonas"] * cfg["zona"]) / 1e6 / vel + cfg["zonas"] * 0.012
            else:
                est = 5 + d["tam"] / 1e6 / vel
            pasos.append({"id": "disco:" + d["id"], "nombre": "Disco %s: %s" % (d["numero"], d["modelo"]),
                          "corto": "Disco %s" % d["numero"], "est": est})
        if op.get("bateria") and inv.get("bateria"):
            pasos.append({"id": "bateria", "nombre": "Batería", "corto": "Batería", "est": 3})
        for clave, nombre in (("cpu", "Procesador"), ("ram", "Memoria RAM"), ("gpu", "Placa de video")):
            mins = float(op.get(clave) or 0)
            if mins > 0:
                pasos.append({"id": clave, "nombre": nombre, "corto": nombre.split(" ")[0] if clave != "ram" else "RAM",
                              "minutos": mins, "est": mins * 60 + 10})
        for p in pasos:
            p.update(estado="pendiente", resultado=None, t_ini=None, t_fin=None)
        return pasos

    def iniciar(self, op):
        with self.lock:
            if self.corriendo:
                return False, "Ya hay un diagnóstico en curso"
            if self.reparando:
                return False, "Espera a que termine la reparación en curso"
            inv = sysinfo.inventario()
            op = self._limpiar_opciones(op)
            pasos = self._armar_pasos(op, inv)
            if not pasos:
                return False, "No elegiste ninguna prueba"
            ident = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
            self.carpeta = os.path.join(CARPETA_REPORTES, ident)
            os.makedirs(self.carpeta, exist_ok=True)
            util.ajustar_dueno(self.carpeta)
            self.rep = {
                "programa": "%s %s" % (NOMBRE, VERSION),
                "id": ident,
                "inicio": time.time(),
                "fin": None,
                "latido": time.time(),
                "estado_ejecucion": "en_curso",
                "veredicto": None,
                "opciones": op,
                "admin": util.es_admin(),
                "inventario": inv,
                "pasos": pasos,
                "sensores": [],
            }
            self.registro = []
            self.cancelar_evt.clear()
            self.paso_actual = -1
            self.progreso_paso = 0.0
            self.texto = "Empezando..."
            self.corriendo = True
            self.gpu = None
        self.guardar()
        threading.Thread(target=self._correr, daemon=True, name="diagnostico").start()
        threading.Thread(target=self._latido, daemon=True, name="latido").start()
        return True, ident

    def _limpiar_opciones(self, op):
        def mins(v):
            try:
                return max(0.0, min(240.0, float(v or 0)))
            except (TypeError, ValueError):
                return 0.0
        sup = op.get("superficie") if op.get("superficie") in prueba_disco.MODOS else "rapida"
        return {
            "sistema": bool(op.get("sistema")),
            "discos": [str(x) for x in (op.get("discos") or [])][:16],
            "superficie": sup,
            "bateria": bool(op.get("bateria")),
            "cpu": mins(op.get("cpu")),
            "ram": mins(op.get("ram")),
            "gpu": mins(op.get("gpu")),
            "nombre_preset": str(op.get("nombre_preset") or "Personalizada")[:40],
        }

    def cancelar(self):
        if self.corriendo:
            self.cancelar_evt.set()
            self.gpu_evt.set()
            self.registrar("Cancelando a pedido del usuario...")
            return True
        return False

    def _latido(self):
        while self.corriendo:
            time.sleep(5)
            if self.corriendo:
                self.guardar()

    def guardar(self):
        with self.lock:
            if not self.rep or not self.carpeta:
                return
            self.rep["latido"] = time.time()
            self.rep["sensores"] = self.sensores.entre(self.rep["inicio"] - 2, time.time())
            try:
                util.guardar_json(os.path.join(self.carpeta, "reporte.json"), self.rep)
            except Exception:
                pass

    def _correr(self):
        rep = self.rep
        self.registrar("%s %s · %s · %s" % (NOMBRE, VERSION, sysinfo.nombre_equipo(rep["inventario"]),
                                           "con permisos de administrador" if rep["admin"] else
                                           "SIN permisos de administrador"))
        i = 0
        while i < len(rep["pasos"]):
            paso = rep["pasos"][i]
            self.paso_actual = i
            self.progreso_paso = 0.0
            if self.cancelar_evt.is_set():
                paso["resultado"] = {"estado": "NO EVALUADO", "resumen": "Cancelado antes de empezar",
                                     "detalles": [], "problemas": []}
                paso["estado"] = "hecho"
                i += 1
                continue
            paso["estado"] = "en_curso"
            paso["t_ini"] = time.time()
            self.texto = paso["nombre"] + "..."
            self.guardar()
            try:
                res = self._ejecutar(paso)
            except Exception as e:
                self.registrar("Error interno en «%s»: %s" % (paso["nombre"], e))
                traceback.print_exc()
                res = {"estado": "NO EVALUADO", "resumen": "Error interno del programa: %s" % e,
                       "detalles": [], "problemas": []}
            paso["t_fin"] = time.time()
            paso["estado"] = "hecho"
            if isinstance(res, list):   # la placa de video devuelve un resultado por API/adaptador
                nuevos = []
                for j, r in enumerate(res):
                    q = dict(paso)
                    q["id"] = "%s:%d" % (paso["id"], j)
                    q["nombre"] = r.pop("nombre", paso["nombre"])
                    q["resultado"] = r
                    nuevos.append(q)
                rep["pasos"][i:i + 1] = nuevos or [dict(paso, resultado={
                    "estado": "NO EVALUADO", "resumen": "Sin resultados", "detalles": [], "problemas": []})]
                i += len(nuevos) or 1
            else:
                paso["resultado"] = res
                i += 1
            self.guardar()
        self._terminar()

    def _ejecutar(self, paso):
        ctx = _Ctx(self, paso)
        inv = self.rep["inventario"]
        pid = paso["id"]
        if pid == "sistema":
            return prueba_sistema.probar(inv, self.config(), ctx.reg, ctx.progreso, ctx.cancelado)
        if pid.startswith("disco:"):
            d = next((x for x in inv["discos"] if x["id"] == pid[6:]), None)
            if not d:
                return {"estado": "NO EVALUADO", "resumen": "Disco no encontrado", "detalles": [], "problemas": []}
            return prueba_disco.probar(d, self.rep["opciones"]["superficie"], ctx.reg, ctx.progreso, ctx.cancelado)
        if pid == "bateria":
            return bateria.probar(inv, ctx.reg)
        if pid == "cpu":
            return prueba_cpu.probar(inv, paso["minutos"], ctx)
        if pid == "ram":
            return prueba_ram.probar(inv, paso["minutos"], ctx)
        if pid == "gpu":
            return self._probar_gpu(paso, ctx)
        return {"estado": "NO EVALUADO", "resumen": "Prueba desconocida", "detalles": [], "problemas": []}

    # ------------------------------------------------------------ placa de video (en el navegador)
    def _probar_gpu(self, paso, ctx):
        dur = paso["minutos"] * 60.0
        pedido = {"id": uuid.uuid4().hex, "segundos": dur, "creado": time.time(), "pestana": None,
                  "resultado": None, "texto": "", "frac": 0.0, "ultimo_avance": time.time()}
        self.gpu_evt.clear()
        self.gpu = pedido
        ctx.reg("Placa de video: la prueba se hace en la ventana del navegador (no la minimices)")
        t0 = time.time()
        limite = t0 + dur * 2 + 600   # tope absoluto
        while time.time() < limite:
            if self.gpu_evt.wait(1.0):
                break
            if ctx.cancelado():
                break
            if pedido["pestana"] is None and time.time() - t0 > 45:
                break
            # el navegador avisa su avance; si se calla mucho tiempo, se colgó
            if pedido["pestana"] and time.time() - pedido["ultimo_avance"] > 150:
                break
            if pedido["pestana"]:
                ctx.progreso(pedido["frac"])
                if pedido["texto"]:
                    ctx.estado("Placa de video: " + pedido["texto"])
        self.gpu = None
        res = pedido["resultado"]
        if not res:
            if pedido["pestana"] is None:
                motivo = "no había una ventana del navegador abierta con el diagnóstico"
            elif ctx.cancelado():
                motivo = "cancelada"
            else:
                motivo = "el navegador dejó de responder durante la prueba"
            if "dejó de responder" in motivo:
                # no se puede saber si se colgó la placa/driver o si se cerró la ventana
                ctx.reg("Placa de video: ADVERTENCIA (%s)" % motivo)
                return [{"nombre": "Placa de video", "estado": "ADVERTENCIA",
                         "resumen": "El navegador dejó de responder durante la prueba",
                         "detalles": ["Si no cerraste la ventana del navegador, puede ser un cuelgue del driver "
                                      "o de la placa de video: actualiza el driver y repite la prueba"],
                         "problemas": ["El navegador dejó de responder durante la prueba de la placa de video"]}]
            ctx.reg("Placa de video: no evaluada (%s)" % motivo)
            return [{"nombre": "Placa de video", "estado": "NO EVALUADO",
                     "resumen": motivo[0].upper() + motivo[1:], "detalles": [], "problemas": []}]
        muestras = self.sensores.entre(t0, time.time())
        temps = [m["gpu_temp"] for m in muestras if m.get("gpu_temp") is not None]
        usos = [m["gpu_uso"] for m in muestras if m.get("gpu_uso") is not None]
        salida = []
        for r in res:
            r = dict(r)
            if temps:
                r["detalles"].append("Temperatura de la GPU: promedio %d °C · máxima %d °C" % (
                    round(sum(temps) / len(temps)), round(max(temps))))
                if max(temps) >= 95 and r["estado"] == "PASA":
                    r["estado"] = "ADVERTENCIA"
                    r["problemas"].append("Temperatura de la GPU muy alta (%d °C)" % round(max(temps)))
                    r["resumen"] += "; temperatura muy alta"
            if usos:
                r["detalles"].append("Uso de la GPU: promedio %d %%" % round(sum(usos) / len(usos)))
            salida.append(r)
            ctx.reg("%s: %s" % (r["nombre"], r["resumen"]))
        return salida

    def gpu_reclamar(self, pid, pestana):
        g = self.gpu
        if not g or g["id"] != pid:
            return None
        if g["pestana"] in (None, pestana):
            g["pestana"] = pestana
            g["ultimo_avance"] = time.time()
            return {"segundos": max(10.0, g["segundos"] - (time.time() - g["creado"]))}
        return None

    def gpu_avance(self, pid, pestana, texto, frac, log=None):
        g = self.gpu
        if g and g["id"] == pid and g["pestana"] == pestana:
            g["ultimo_avance"] = time.time()
            g["texto"] = str(texto)[:200]
            try:
                g["frac"] = max(0.0, min(1.0, float(frac)))
            except (TypeError, ValueError):
                pass
            if log:
                self.registrar("Placa de video: " + str(log)[:300])
            return True
        return False

    def gpu_resultado(self, pid, pestana, resultados):
        g = self.gpu
        if not g or g["id"] != pid or g["pestana"] != pestana:
            return False
        limpios = []
        for r in (resultados or [])[:8]:
            if not isinstance(r, dict):
                continue
            estado = r.get("estado") if r.get("estado") in ESTADOS else "NO EVALUADO"
            limpios.append({
                "nombre": ("Placa de video (%s)" % str(r.get("titulo") or "GPU"))[:120],
                "estado": estado,
                "resumen": str(r.get("resumen") or "")[:300],
                "detalles": [str(x)[:300] for x in (r.get("detalles") or [])][:40],
                "problemas": [str(x)[:300] for x in (r.get("problemas") or [])][:20],
            })
        g["resultado"] = limpios or None
        self.gpu_evt.set()
        return True

    # ------------------------------------------------------------ final
    def _terminar(self):
        rep = self.rep
        rep["fin"] = time.time()
        rep["estado_ejecucion"] = "cancelado" if self.cancelar_evt.is_set() else "terminado"
        rep["veredicto"] = veredicto(rep["pasos"])
        self.paso_actual = len(rep["pasos"])
        self.progreso_paso = 1.0
        self.texto = "Terminado: " + rep["veredicto"]
        self.registrar("Diagnóstico terminado en %s: %s" % (util.duracion(rep["fin"] - rep["inicio"]), rep["veredicto"]))
        self.guardar()
        try:
            reporte_pdf.generar(rep, os.path.join(self.carpeta, "reporte.pdf"))
            self.registrar("Reporte guardado en " + self.carpeta)
        except Exception as e:
            traceback.print_exc()
            self.registrar("No se pudo generar el PDF: %s" % e)
        with self.lock:
            self.corriendo = False

    # ------------------------------------------------------------ estado para la interfaz
    def progreso(self, desde_log=0):
        """Lo justo para la barra de progreso de la consola (sin sensores)."""
        with self.lock:
            rep = self.rep
            total = hecho = 0.0
            actual, i_actual, n_pasos = None, 0, 0
            if rep:
                n_pasos = len(rep["pasos"])
                for i, p in enumerate(rep["pasos"]):
                    est = p.get("est", 10)
                    total += est
                    if p["estado"] == "hecho":
                        hecho += est
                    elif i == self.paso_actual:
                        hecho += est * min(1.0, max(0.0, self.progreso_paso))
                        actual, i_actual = p["nombre"], i + 1
            n = len(self.registro)
            desde_log = max(0, min(int(desde_log), n))
            return {
                "corriendo": self.corriendo,
                "id": rep["id"] if rep else None,
                "inicio": rep.get("inicio") if rep else None,
                "fin": rep.get("fin") if rep else None,
                "veredicto": rep.get("veredicto") if rep else None,
                "cancelado": bool(rep and rep.get("estado_ejecucion") == "cancelado"),
                "carpeta": self.carpeta,
                "frac": (hecho / total) if total else 0.0,
                "est_total": total,
                "est_hecho": hecho,
                "paso": actual,
                "i_paso": i_actual,
                "n_pasos": n_pasos,
                "registro": self.registro[desde_log:],
                "registro_n": n,
            }

    def estado(self, desde_log=0, desde_t=0.0):
        with self.lock:
            rep = self.rep
            pasos = []
            total_est = hecho_est = 0.0
            if rep:
                for i, p in enumerate(rep["pasos"]):
                    est = p.get("est", 10)
                    total_est += est
                    if p["estado"] == "hecho":
                        hecho_est += est
                    elif i == self.paso_actual:
                        hecho_est += est * self.progreso_paso
                    pasos.append({"nombre": p["nombre"] + (" (%s min)" % _fmt_min(p["minutos"]) if p.get("minutos") and
                                                           p["estado"] != "hecho" else ""),
                                  "estado": p["estado"],
                                  "resultado": (p["resultado"] or {}).get("estado")})
            n = len(self.registro)
            desde_log = max(0, min(int(desde_log), n))
            d = {
                "corriendo": self.corriendo,
                "id": rep["id"] if rep else None,
                "pasos": pasos,
                "progreso_paso": self.progreso_paso,
                "progreso_total": (hecho_est / total_est) if total_est else 0,
                "texto": self.texto,
                "registro": self.registro[desde_log:],
                "registro_n": n,
                "gpu": {"id": self.gpu["id"], "segundos": self.gpu["segundos"]} if self.gpu else None,
                "reparando": self.reparando,
            }
        d["sensores"] = self.sensores.desde(desde_t) if desde_t else self.sensores.entre(time.time() - 600, time.time())
        d["ahora"] = self.sensores.ultimo()
        if rep and not self.corriendo and rep.get("fin"):
            d["resultado"] = resumen_reporte(rep)
        return d

    # ------------------------------------------------------------ reportes guardados
    def _revisar_interrumpidos(self):
        aviso = None
        arranque = util.momento_arranque()
        for nombre in sorted(os.listdir(CARPETA_REPORTES)) if os.path.isdir(CARPETA_REPORTES) else []:
            ruta = os.path.join(CARPETA_REPORTES, nombre, "reporte.json")
            rep = util.cargar_json(ruta)
            if not rep or rep.get("estado_ejecucion") != "en_curso":
                continue
            latido = rep.get("latido") or rep.get("inicio") or 0
            reinicio = bool(arranque and arranque > latido)
            actual = None
            for p in rep.get("pasos", []):
                if p.get("estado") == "en_curso":
                    actual = p
                    if reinicio:
                        p["resultado"] = {
                            "estado": "FALLA",
                            "resumen": "El equipo se reinició o se apagó durante esta prueba",
                            "detalles": ["Último registro del programa: %s" % util.fecha_txt(latido),
                                         "El sistema volvió a arrancar después de esa hora. Si no lo apagaste tú, "
                                         "es una señal fuerte de falla en este componente, en la fuente de poder o "
                                         "por exceso de temperatura."],
                            "problemas": ["El equipo se reinició/apagó solo durante la prueba"]}
                    else:
                        p["resultado"] = {"estado": "NO EVALUADO",
                                          "resumen": "El programa se cerró durante esta prueba (el equipo no se reinició)",
                                          "detalles": ["Último registro del programa: %s" % util.fecha_txt(latido)],
                                          "problemas": []}
                    p["estado"] = "hecho"
                elif p.get("estado") == "pendiente":
                    p["resultado"] = {"estado": "NO EVALUADO", "resumen": "No se llegó a hacer",
                                      "detalles": [], "problemas": []}
                    p["estado"] = "hecho"
            rep["estado_ejecucion"] = "interrumpido"
            rep["fin"] = latido
            rep["veredicto"] = "INTERRUMPIDO" if reinicio else veredicto(rep.get("pasos", []))
            if actual:
                rep["nota_interrupcion"] = (
                    "El diagnóstico se cortó durante «%s» y el equipo se reinició: posible falla en esa prueba."
                    % actual["nombre"] if reinicio else
                    "El diagnóstico se cortó durante «%s» porque el programa se cerró." % actual["nombre"])
            else:
                rep["nota_interrupcion"] = "El diagnóstico no llegó a terminar."
            util.guardar_json(ruta, rep)
            try:
                reporte_pdf.generar(rep, os.path.join(CARPETA_REPORTES, nombre, "reporte.pdf"))
            except Exception:
                traceback.print_exc()
            aviso = {"id": rep.get("id", nombre), "texto": rep["nota_interrupcion"], "reinicio": reinicio}
        return aviso

    def listar_reportes(self):
        lista = []
        for nombre in sorted(os.listdir(CARPETA_REPORTES), reverse=True) if os.path.isdir(CARPETA_REPORTES) else []:
            rep = util.cargar_json(os.path.join(CARPETA_REPORTES, nombre, "reporte.json"))
            if not rep:
                continue
            lista.append({"id": nombre, "fecha": util.fecha_txt(rep.get("inicio")),
                          "veredicto": rep.get("veredicto") or ("EN CURSO" if rep.get("estado_ejecucion") == "en_curso"
                                                                else "?"),
                          "tipo": (rep.get("opciones") or {}).get("nombre_preset", ""),
                          "duracion": util.duracion((rep.get("fin") or rep.get("latido") or 0) - (rep.get("inicio") or 0)),
                          "equipo": sysinfo.nombre_equipo(rep["inventario"]) if rep.get("inventario") else "",
                          "pdf": os.path.isfile(os.path.join(CARPETA_REPORTES, nombre, "reporte.pdf"))})
        return lista[:100]

    def ruta_reporte(self, ident):
        ident = os.path.basename(str(ident or ""))
        carpeta = os.path.join(CARPETA_REPORTES, ident)
        if not ident or not os.path.isdir(carpeta):
            return None
        return carpeta

    def cargar_reporte(self, ident):
        c = self.ruta_reporte(ident)
        return util.cargar_json(os.path.join(c, "reporte.json")) if c else None

    def pdf(self, ident):
        c = self.ruta_reporte(ident)
        if not c:
            return None
        ruta = os.path.join(c, "reporte.pdf")
        if not os.path.isfile(ruta):
            rep = util.cargar_json(os.path.join(c, "reporte.json"))
            if not rep or rep.get("estado_ejecucion") == "en_curso":
                return None
            reporte_pdf.generar(rep, ruta)
        return ruta


def _fmt_min(m):
    return ("%d" % m) if float(m).is_integer() else ("%.1f" % m)


def resumen_reporte(rep):
    """Lo que la interfaz necesita para mostrar el resultado de un diagnóstico."""
    return {
        "id": rep.get("id"),
        "veredicto": rep.get("veredicto"),
        "estado_ejecucion": rep.get("estado_ejecucion"),
        "nota": rep.get("nota_interrupcion"),
        "fecha": util.fecha_txt(rep.get("inicio")),
        "duracion": util.duracion((rep.get("fin") or 0) - (rep.get("inicio") or 0)),
        "equipo": sysinfo.nombre_equipo(rep["inventario"]) if rep.get("inventario") else "",
        "pasos": [{"nombre": p["nombre"], "estado": p["resultado"]["estado"], "resumen": p["resultado"].get("resumen", ""),
                   "detalles": p["resultado"].get("detalles", []), "problemas": p["resultado"].get("problemas", [])}
                  for p in rep.get("pasos", []) if p.get("resultado")],
    }
