"""Batería (solo portátiles): capacidad actual frente a la original y ciclos."""

import glob
import json
import os
import re
import tempfile
import xml.etree.ElementTree as ET

from . import util
from .util import ES_LINUX, ES_MAC, ES_WINDOWS


def leer_bateria():
    """Devuelve un dict con los datos de la batería o None si el equipo no tiene."""
    try:
        if ES_LINUX:
            return _linux()
        if ES_WINDOWS:
            return _windows()
        if ES_MAC:
            return _mac()
    except Exception:
        return None
    return None


def _salud(actual, diseno):
    if actual and diseno and diseno > 0:
        return max(0, min(150, int(round(100.0 * actual / diseno))))
    return None


def _linux():
    for base in sorted(glob.glob("/sys/class/power_supply/*")):
        if util.leer(os.path.join(base, "type")) != "Battery":
            continue
        if util.leer(os.path.join(base, "scope")) == "Device":   # mouse, teclado...
            continue
        actual = util.leer_int(os.path.join(base, "energy_full")) or util.leer_int(os.path.join(base, "charge_full"))
        diseno = (util.leer_int(os.path.join(base, "energy_full_design"))
                  or util.leer_int(os.path.join(base, "charge_full_design")))
        unidad = "Wh" if util.leer_int(os.path.join(base, "energy_full")) else "Ah"
        return {
            "nombre": (util.leer(os.path.join(base, "manufacturer")) + " " + util.leer(os.path.join(base, "model_name"))).strip()
                      or os.path.basename(base),
            "capacidad_actual": actual / 1e6 if actual else None,
            "capacidad_diseno": diseno / 1e6 if diseno else None,
            "unidad": unidad,
            "ciclos": util.leer_int(os.path.join(base, "cycle_count")),
            "carga": util.leer_int(os.path.join(base, "capacity")),
            "estado": util.leer(os.path.join(base, "status")),
            "salud": _salud(actual, diseno),
            "condicion": "",
        }
    return None


def _windows():
    tmp = os.path.join(tempfile.gettempdir(), "diagnostico_bateria.xml")
    try:
        os.remove(tmp)
    except OSError:
        pass
    util.ejecutar(["powercfg", "/batteryreport", "/xml", "/output", tmp], timeout=60)
    if not os.path.isfile(tmp):
        return None
    try:
        raiz = ET.parse(tmp).getroot()
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass

    def buscar(nodo, nombre):
        for hijo in nodo.iter():
            if hijo.tag.split("}")[-1] == nombre:
                return hijo
        return None

    bats = [n for n in raiz.iter() if n.tag.split("}")[-1] == "Battery"]
    if not bats:
        return None
    b = bats[0]

    def num(nombre):
        n = buscar(b, nombre)
        try:
            return int(n.text) if n is not None and n.text else None
        except ValueError:
            return None

    diseno, actual = num("DesignCapacity"), num("FullChargeCapacity")
    if not diseno and not actual:
        return None
    nombre = " ".join(x.text for x in (buscar(b, "Manufacturer"), buscar(b, "Id")) if x is not None and x.text)
    return {
        "nombre": nombre or "Batería",
        "capacidad_actual": actual / 1000.0 if actual else None,
        "capacidad_diseno": diseno / 1000.0 if diseno else None,
        "unidad": "Wh",
        "ciclos": num("CycleCount"),
        "carga": None,
        "estado": "",
        "salud": _salud(actual, diseno),
        "condicion": "",
    }


def _mac():
    try:
        sp = json.loads(util.salida(["system_profiler", "-json", "SPPowerDataType"], timeout=40) or "{}")
    except ValueError:
        return None
    for item in sp.get("SPPowerDataType") or []:
        info = item.get("sppower_battery_health_info")
        if not info:
            continue
        maxcap = info.get("sppower_battery_health_maximum_capacity", "")
        m = re.match(r"(\d+)", str(maxcap))
        carga = (item.get("sppower_battery_charge_info") or {}).get("sppower_battery_state_of_charge")
        return {
            "nombre": (item.get("sppower_battery_model_info") or {}).get("sppower_battery_device_name", "Batería"),
            "capacidad_actual": None,
            "capacidad_diseno": None,
            "unidad": "",
            "ciclos": info.get("sppower_battery_cycle_count"),
            "carga": carga,
            "estado": "",
            "salud": int(m.group(1)) if m else None,
            "condicion": info.get("sppower_battery_health", ""),
        }
    return None


def probar(inv, reg):
    """Prueba de batería: no necesita tiempo, solo interpreta los datos."""
    b = leer_bateria()
    if not b:
        return {"estado": "NO EVALUADO", "resumen": "No se encontró batería", "detalles": [], "problemas": []}
    det, prob = [], []
    det.append("Batería: %s" % b["nombre"])
    if b.get("capacidad_actual") and b.get("capacidad_diseno"):
        det.append("Capacidad: %.1f %s de %.1f %s originales" % (b["capacidad_actual"], b["unidad"],
                                                                 b["capacidad_diseno"], b["unidad"]))
    if b.get("salud") is not None:
        det.append("Salud: %d %% de la capacidad original" % b["salud"])
    if b.get("ciclos") is not None:
        det.append("Ciclos de carga: %s" % b["ciclos"])
    if b.get("condicion"):
        det.append("Estado según el sistema: %s" % b["condicion"])
    if b.get("carga") is not None:
        det.append("Carga actual: %s %%" % b["carga"])

    salud = b.get("salud")
    estado = "PASA"
    if salud is None and not b.get("condicion"):
        estado = "NO EVALUADO"
        resumen = "El sistema no informa la capacidad de la batería"
    elif salud is not None and salud < 50:
        estado = "FALLA"
        resumen = "La batería conserva solo el %d %% de su capacidad: conviene cambiarla" % salud
        prob.append(resumen)
    elif (salud is not None and salud < 70) or "service" in (b.get("condicion") or "").lower():
        estado = "ADVERTENCIA"
        resumen = "Batería desgastada (%s)" % ("%d %% de su capacidad" % salud if salud is not None else b["condicion"])
        prob.append(resumen)
    else:
        resumen = "Batería en buen estado (%d %% de su capacidad original)" % salud if salud is not None \
            else "Batería en buen estado según el sistema"
    reg("Batería: " + resumen)
    return {"estado": estado, "resumen": resumen, "detalles": det, "problemas": prob}
