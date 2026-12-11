"""Arma el reporte PDF a partir del resultado del diagnóstico (reporte.json)."""

from . import util, sysinfo
from .pdf import PDF, ancho, partir
from .version import NOMBRE, VERSION

M = 42            # margen
TXT = "#191919"
TXT2 = "#666666"
AZUL = "#1757ac"
REGLA = "#d9d9d9"
CPU_COLOR = "#257de0"   # serie 1
GPU_COLOR = "#f47230"   # serie 2

COLOR_ESTADO = {
    "PASA": ("#0a7d1c", "#ffffff"),
    "FALLA": ("#dc3c3d", "#ffffff"),
    "ADVERTENCIA": ("#fbb315", "#191919"),
    "NO EVALUADO": ("#666666", "#ffffff"),
}
COLOR_VEREDICTO = {
    "SIN FALLAS": ("#0aac23", "#ffffff"),
    "CON FALLAS": ("#dc3c3d", "#ffffff"),
    "CON ADVERTENCIAS": ("#fbb315", "#191919"),
    "INTERRUMPIDO": ("#dc3c3d", "#ffffff"),
    "SIN DATOS": ("#666666", "#ffffff"),
}
FRASE_VEREDICTO = {
    "SIN FALLAS": "No se encontraron fallas en lo que se probó",
    "CON FALLAS": "Se encontraron fallas: revisa el detalle de cada prueba",
    "CON ADVERTENCIAS": "No hay fallas graves, pero hay puntos a vigilar",
    "INTERRUMPIDO": "El diagnóstico se cortó antes de terminar",
    "SIN DATOS": "No se pudo evaluar ninguna prueba",
}


class Hoja:
    def __init__(self, titulo):
        self.pdf = PDF()
        self.pdf.titulo = titulo
        self.ancho = self.pdf.W - 2 * M
        self.y = 0
        self.nueva()

    def nueva(self):
        self.pdf.nueva_pagina()
        self.y = M

    def hueco(self, h):
        if self.y + h > self.pdf.H - 52:
            self.nueva()

    def texto(self, s, tam=9, fuente="normal", color=TXT, sangria=0, interlinea=1.32, ancho_max=None):
        lineas = partir(s, tam, (ancho_max or self.ancho) - sangria, fuente)
        for l in lineas:
            self.hueco(tam * interlinea)
            self.y += tam * interlinea
            self.pdf.texto(M + sangria, self.y - tam * 0.25, l, tam, fuente, color)

    def titulo(self, s, tam=13, color=AZUL, antes=12):
        self.hueco(antes + tam * 2.4)
        self.y += antes
        self.texto(s, tam, "negrita", color)
        self.y += 3

    def subtitulo(self, s):
        self.hueco(30)
        self.y += 5
        self.texto(s, 10, "negrita", TXT)

    def vineta(self, s, tam=8.5, color=TXT, fuente="normal"):
        lineas = partir(s, tam, self.ancho - 14, fuente)
        for i, l in enumerate(lineas):
            self.hueco(tam * 1.32)
            self.y += tam * 1.32
            if i == 0:
                self.pdf.texto(M + 4, self.y - tam * 0.25, "·", tam, "negrita", TXT2)
            self.pdf.texto(M + 14, self.y - tam * 0.25, l, tam, fuente, color)

    def etiqueta(self, x, y, estado, tam=7.5):
        fondo, letra = COLOR_ESTADO.get(estado, ("#666666", "#ffffff"))
        txt = estado
        w = ancho(txt, tam, "negrita") + 8
        self.pdf.rect(x, y - tam - 2.5, w, tam + 5, relleno=fondo, radio=2)
        self.pdf.texto(x + 4, y, txt, tam, "negrita", letra)
        return w


def _pasos_con_resultado(rep):
    return [p for p in rep.get("pasos", []) if p.get("resultado")]


def _tabla_resumen(h, rep):
    h.titulo("Resumen")
    c1, c2 = 160, 78
    c3 = h.ancho - c1 - c2
    h.hueco(20)
    h.pdf.rect(M, h.y, h.ancho, 16, relleno="#efefef")
    h.pdf.texto(M + 5, h.y + 11, "Prueba", 8, "negrita", TXT)
    h.pdf.texto(M + c1 + 5, h.y + 11, "Resultado", 8, "negrita", TXT)
    h.pdf.texto(M + c1 + c2 + 5, h.y + 11, "Detalle", 8, "negrita", TXT)
    h.y += 16
    for p in _pasos_con_resultado(rep):
        r = p["resultado"]
        l1 = partir(p["nombre"], 8, c1 - 10)
        l3 = partir(r.get("resumen", ""), 8, c3 - 10)
        alto = max(len(l1), len(l3), 1) * 10.5 + 7
        h.hueco(alto)
        for i, l in enumerate(l1):
            h.pdf.texto(M + 5, h.y + 12 + i * 10.5, l, 8, "normal", TXT)
        h.etiqueta(M + c1 + 5, h.y + 12, r.get("estado", "?"), 7)
        for i, l in enumerate(l3):
            h.pdf.texto(M + c1 + c2 + 5, h.y + 12 + i * 10.5, l, 8, "normal", TXT)
        h.y += alto
        h.pdf.linea(M, h.y, M + h.ancho, h.y, REGLA, 0.5)


def _datos_equipo(h, inv):
    h.titulo("Datos del equipo")
    eq, cpu, ram = inv["equipo"], inv["cpu"], inv["ram"]
    h.subtitulo("Equipo")
    for k, v in (("Fabricante / modelo", sysinfo.nombre_equipo(inv)), ("N.º de serie", eq.get("serie") or "(no informado)"),
                 ("Placa base", eq.get("placa_base")), ("BIOS / firmware", eq.get("bios")),
                 ("Sistema", eq.get("sistema")), ("Nombre del equipo", eq.get("nombre_host"))):
        if v:
            h.texto("%s: %s" % (k, v), 8.5, sangria=8)
    h.subtitulo("Procesador")
    partes = [cpu.get("nombre") or "?"]
    if cpu.get("nucleos"):
        partes.append("%s núcleos" % cpu["nucleos"])
    if cpu.get("hilos"):
        partes.append("%s hilos" % cpu["hilos"])
    if cpu.get("mhz_max"):
        partes.append("hasta %s MHz" % cpu["mhz_max"])
    h.texto(" · ".join(partes), 8.5, sangria=8)
    h.subtitulo("Memoria RAM")
    h.texto("Instalada: %s · visible para el sistema: %s" % (util.tam_ram(ram.get("instalada")),
                                                           util.tam_ram(ram.get("visible"))), 8.5, sangria=8)
    for m in ram.get("modulos") or []:
        h.texto("%s: %s %s %s MT/s %s %s" % (m.get("slot"), util.tam_ram(m.get("capacidad")), m.get("tipo", ""),
                                            m.get("velocidad") or "?", m.get("fabricante", ""), m.get("parte", "")),
                8.5, sangria=8)
    if inv.get("gpus"):
        h.subtitulo("Video")
        for g in inv["gpus"]:
            h.texto("%s%s" % (g["nombre"], ("  · driver " + g["driver"]) if g.get("driver") else ""), 8.5, sangria=8)
    if inv.get("discos"):
        h.subtitulo("Discos")
        for d in inv["discos"]:
            txt = "Disco %s: %s" % (d["numero"], sysinfo.descripcion_disco(d))
            if d.get("serie"):
                txt += " · S/N %s" % d["serie"]
            if d.get("sistema"):
                txt += " · tiene el sistema"
            h.texto(txt, 8.5, sangria=8)
    b = inv.get("bateria")
    if b:
        h.subtitulo("Batería")
        txt = b.get("nombre") or "Batería"
        if b.get("salud") is not None:
            txt += " · %d %% de su capacidad original" % b["salud"]
        if b.get("ciclos") is not None:
            txt += " · %s ciclos" % b["ciclos"]
        h.texto(txt, 8.5, sangria=8)


def _grafico(h, titulo, series, t0, t1, y_max, unidad, marcas, alto=95):
    """Gráfico de líneas simple. series: [(nombre, color, [(t, v)])]"""
    h.hueco(alto + 40)
    h.y += 6
    h.pdf.texto(M, h.y + 9, titulo, 9, "negrita", TXT)
    # leyenda (texto en tinta de texto; la línea de color identifica la serie)
    x = M + ancho(titulo, 9, "negrita") + 16
    for nombre, color, pts in series:
        h.pdf.linea(x, h.y + 6, x + 14, h.y + 6, color, 2)
        h.pdf.texto(x + 18, h.y + 9, nombre, 8, "normal", TXT2)
        x += 18 + ancho(nombre, 8) + 14
    h.y += 16
    x0, x1 = M + 28, M + h.ancho
    y0, y1 = h.y, h.y + alto
    # cuadrícula recesiva
    for i in range(5):
        v = y_max * i / 4.0
        yy = y1 - (y1 - y0) * i / 4.0
        h.pdf.linea(x0, yy, x1, yy, "#e6e6e6" if i else "#b3b3b3", 0.4)
        h.pdf.texto_derecha(x0 - 4, yy + 2.5, "%d" % v, 7, "normal", TXT2)
    dur = max(1.0, t1 - t0)
    libre_desde = -1e9
    for t, nombre in marcas:
        xx = x0 + (x1 - x0) * (t - t0) / dur
        h.pdf.linea(xx, y0, xx, y1, "#c8c8c8", 0.4, guiones=(2, 2))
        if xx + 2 >= libre_desde and xx + 2 + ancho(nombre, 6) <= x1:
            h.pdf.texto(xx + 2, y0 + 7, nombre, 6, "normal", TXT2)
            libre_desde = xx + 2 + ancho(nombre, 6) + 4
    for nombre, color, pts in series:
        puntos = []
        for t, v in pts:
            if v is None:
                if len(puntos) > 1:
                    h.pdf.polilinea(puntos, color, 1.2)
                puntos = []
                continue
            xx = x0 + (x1 - x0) * (t - t0) / dur
            yy = y1 - (y1 - y0) * min(v, y_max) / y_max
            puntos.append((xx, yy))
        if len(puntos) > 1:
            h.pdf.polilinea(puntos, color, 1.2)
    h.pdf.texto(x0, y1 + 10, "0 min", 7, "normal", TXT2)
    h.pdf.texto_derecha(x1, y1 + 10, "%s (%s)" % (util.duracion(dur), unidad), 7, "normal", TXT2)
    h.y = y1 + 16


def _graficos_sensores(h, rep):
    muestras = rep.get("sensores") or []
    if len(muestras) < 3:
        return
    t0 = rep.get("inicio") or muestras[0]["t"]
    t1 = muestras[-1]["t"]
    marcas = []
    for p in rep.get("pasos", []):
        if p.get("t_ini") and p.get("resultado"):
            marcas.append((p["t_ini"], p.get("corto") or p["nombre"]))
    h.hueco(170)
    h.titulo("Temperatura y carga durante el diagnóstico")
    hay_ct = any(m.get("cpu_temp") is not None for m in muestras)
    hay_gt = any(m.get("gpu_temp") is not None for m in muestras)
    if hay_ct or hay_gt:
        series = []
        if hay_ct:
            series.append(("Procesador", CPU_COLOR, [(m["t"], m.get("cpu_temp")) for m in muestras]))
        if hay_gt:
            series.append(("Placa de video", GPU_COLOR, [(m["t"], m.get("gpu_temp")) for m in muestras]))
        tmax = max([m.get("cpu_temp") or 0 for m in muestras] + [m.get("gpu_temp") or 0 for m in muestras])
        _grafico(h, "Temperatura (°C)", series, t0, t1, 100 if tmax <= 100 else 120, "°C", marcas)
    else:
        h.texto("Temperaturas: el sistema no las informa en este equipo.", 8, color=TXT2)
    series = [("Procesador", CPU_COLOR, [(m["t"], m.get("cpu_uso")) for m in muestras])]
    if any(m.get("gpu_uso") is not None for m in muestras):
        series.append(("Placa de video", GPU_COLOR, [(m["t"], m.get("gpu_uso")) for m in muestras]))
    _grafico(h, "Uso (%)", series, t0, t1, 100, "%", marcas)


def _curva_disco(h, curva):
    if len(curva) < 4:
        return
    alto = 60
    h.hueco(alto + 34)
    h.y += 4
    h.pdf.texto(M + 14, h.y + 8, "Velocidad de lectura a lo largo del disco (MB/s)", 7.5, "negrita", TXT2)
    h.y += 12
    x0, x1 = M + 40, M + h.ancho
    y0, y1 = h.y, h.y + alto
    vmax = max(curva) or 1
    paso = 10 ** len(str(int(vmax))) / 10.0
    tope = (int(vmax / paso) + 1) * paso
    for i in range(3):
        yy = y1 - (y1 - y0) * i / 2.0
        h.pdf.linea(x0, yy, x1, yy, "#e6e6e6" if i else "#b3b3b3", 0.4)
        h.pdf.texto_derecha(x0 - 4, yy + 2.5, util.miles(tope * i / 2.0), 6.5, "normal", TXT2)
    n = len(curva)
    pts = [(x0 + (x1 - x0) * i / (n - 1), y1 - (y1 - y0) * v / tope) for i, v in enumerate(curva)]
    h.pdf.polilinea(pts, CPU_COLOR, 1)
    h.pdf.texto(x0, y1 + 9, "Inicio del disco", 6.5, "normal", TXT2)
    h.pdf.texto_derecha(x1, y1 + 9, "Final del disco", 6.5, "normal", TXT2)
    h.y = y1 + 14


def _detalle(h, rep):
    h.titulo("Detalle de cada prueba")
    for p in _pasos_con_resultado(rep):
        r = p["resultado"]
        h.hueco(40)
        h.y += 8
        h.y += 11
        w = ancho(p["nombre"] + ": ", 9.5, "negrita")
        h.pdf.texto(M, h.y - 2, p["nombre"] + ":", 9.5, "negrita", TXT)
        h.etiqueta(M + w + 2, h.y - 2, r.get("estado", "?"), 7)
        h.y += 2
        for d in r.get("detalles") or []:
            if d.startswith("  "):
                h.vineta(d.strip(), 8, TXT2)
            else:
                h.vineta(d, 8.5)
        if r.get("curva"):
            _curva_disco(h, r["curva"])
        h.y += 2
        h.texto("Veredicto: " + (r.get("resumen") or ""), 8.5, "negrita", sangria=4)


def generar(rep, ruta):
    inv = rep.get("inventario") or {}
    h = Hoja("Reporte de diagnóstico - %s" % sysinfo.nombre_equipo(inv) if inv else "Reporte de diagnóstico")
    pdf = h.pdf
    # Encabezado
    pdf.texto(M, h.y + 8, NOMBRE, 9, "negrita", TXT2)
    pdf.texto_derecha(M + h.ancho, h.y + 8, util.fecha_txt(rep.get("inicio")), 9, "normal", TXT2)
    h.y += 14
    pdf.linea(M, h.y, M + h.ancho, h.y, REGLA, 0.8)
    h.y += 8
    h.texto("Reporte de diagnóstico", 20, "negrita", TXT)
    h.y += 4
    for k, v in (("Fecha", util.fecha_txt(rep.get("inicio"))),
                 ("Equipo", sysinfo.nombre_equipo(inv) if inv else "?"),
                 ("Duración", util.duracion((rep.get("fin") or rep.get("latido") or rep.get("inicio", 0)) - rep.get("inicio", 0))),
                 ("Tipo de prueba", rep.get("opciones", {}).get("nombre_preset") or "Personalizada")):
        h.y += 11
        pdf.texto(M, h.y, k, 8.5, "negrita", TXT)
        pdf.texto(M + 90, h.y, v or "", 8.5, "normal", TXT)
    h.y += 12
    # Banda de resultado
    ver = rep.get("veredicto") or "SIN DATOS"
    fondo, letra = COLOR_VEREDICTO.get(ver, ("#666666", "#ffffff"))
    pdf.rect(M, h.y, h.ancho, 44, relleno=fondo)
    pdf.texto(M + 12, h.y + 19, "RESULTADO: " + ver, 14, "negrita", letra)
    sub = FRASE_VEREDICTO.get(ver, "")
    if rep.get("estado_ejecucion") == "cancelado":
        sub += " (diagnóstico cancelado antes de terminar)"
    pdf.texto(M + 12, h.y + 35, sub, 9, "normal", letra)
    h.y += 50

    if rep.get("nota_interrupcion"):
        h.texto(rep["nota_interrupcion"], 8.5, "negrita", "#dc3c3d")

    _tabla_resumen(h, rep)

    problemas = []
    for p in _pasos_con_resultado(rep):
        for pr in p["resultado"].get("problemas") or []:
            problemas.append("%s: %s" % (p["nombre"], pr))
    if problemas:
        h.titulo("Problemas encontrados", color="#c22e2f")
        for pr in problemas:
            h.vineta(pr, 8.5)

    _datos_equipo(h, inv)
    _graficos_sensores(h, rep)
    _detalle(h, rep)

    no_eval = [p["nombre"] for p in _pasos_con_resultado(rep) if p["resultado"].get("estado") == "NO EVALUADO"]
    if no_eval:
        h.y += 10
        h.texto("NO EVALUADO: la prueba no se pudo hacer en este equipo o se canceló; no indica una falla. "
                "(%s)" % ", ".join(no_eval), 7.5, color=TXT2)
    h.y += 8
    h.texto("Este reporte resume pruebas de software. Un resultado «SIN FALLAS» indica que no se encontraron "
            "problemas en lo que se probó, no garantiza que no existan fallas intermitentes.", 7.5, color=TXT2)

    # Pie de página
    total = len(pdf.paginas)
    for i, ops in enumerate(pdf.paginas, 1):
        pdf.paginas[i - 1] = ops
        actual = pdf.paginas
        pdf.paginas = [ops]
        pdf.linea(M, pdf.H - 34, M + h.ancho, pdf.H - 34, REGLA, 0.5)
        pdf.texto(M, pdf.H - 22, "Generado con %s %s" % (NOMBRE, VERSION), 7, "normal", TXT2)
        pdf.texto_derecha(M + h.ancho, pdf.H - 22, "Página %d de %d" % (i, total), 7, "normal", TXT2)
        pdf.paginas = actual
    pdf.guardar(ruta)
    util.ajustar_dueno(ruta)
    return ruta
