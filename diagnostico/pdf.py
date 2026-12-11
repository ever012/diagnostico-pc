"""Generador de PDF mínimo, sin dependencias.

Sirve para texto (Helvetica / Courier), rectángulos y líneas: lo justo para el
reporte. Las coordenadas de la API se miden desde la esquina SUPERIOR izquierda.
"""

import zlib

A4 = (595.28, 841.89)

# Anchos de Helvetica y Helvetica-Bold (métricas AFM estándar, 1/1000 em) para ASCII 32..126
_HELV = [278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333, 278, 278, 556, 556, 556, 556,
         556, 556, 556, 556, 556, 556, 278, 278, 584, 584, 584, 556, 1015, 667, 667, 722, 722, 667, 611, 778,
         722, 278, 500, 667, 556, 833, 722, 778, 667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 278,
         278, 278, 469, 556, 333, 556, 556, 500, 556, 556, 278, 556, 556, 222, 222, 500, 222, 833, 556, 556,
         556, 556, 333, 500, 278, 556, 500, 722, 500, 500, 500, 334, 260, 334, 584]
_HELVB = [278, 333, 474, 556, 556, 889, 722, 238, 333, 333, 389, 584, 278, 333, 278, 278, 556, 556, 556, 556,
          556, 556, 556, 556, 556, 556, 333, 333, 584, 584, 584, 611, 975, 722, 722, 722, 722, 667, 611, 778,
          722, 278, 556, 722, 611, 833, 722, 778, 667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 333,
          278, 333, 584, 556, 333, 556, 611, 556, 611, 556, 333, 611, 611, 278, 278, 556, 278, 889, 611, 611,
          611, 611, 389, 556, 333, 611, 556, 778, 556, 556, 500, 389, 280, 389, 584]
# Caracteres fuera de ASCII: se mide como su letra base
_BASE = {"á": "a", "é": "e", "í": "i", "ó": "o", "ú": "u", "ü": "u", "ñ": "n", "Á": "A", "É": "E", "Í": "I",
         "Ó": "O", "Ú": "U", "Ü": "U", "Ñ": "N", "ç": "c", "Ç": "C", "à": "a", "è": "e", "ò": "o", "â": "a",
         "ê": "e", "ô": "o", "ã": "a", "õ": "o"}
_ESPECIALES = {"°": 400, "·": 278, "—": 1000, "–": 556, "¿": 611, "¡": 333, "«": 556, "»": 556, "×": 584,
               "±": 584, "µ": 556, "²": 333, "³": 333, "º": 365, "ª": 370, "€": 556, "…": 1000, "•": 350,
               "“": 333, "”": 333, "‘": 222, "’": 222}

_REEMPLAZOS = {"≥": ">=", "≤": "<=", "→": "->", "✓": "OK", "✗": "X", " ": " ", " ": " ", " ": " "}

FUENTES = {"normal": "F1", "negrita": "F2", "mono": "F3"}


def limpiar(s):
    s = str(s)
    for a, b in _REEMPLAZOS.items():
        s = s.replace(a, b)
    return s


def ancho(s, tam, fuente="normal"):
    s = limpiar(s)
    if fuente == "mono":
        return len(s) * 0.6 * tam
    tabla = _HELVB if fuente == "negrita" else _HELV
    total = 0
    for ch in s:
        ch = _BASE.get(ch, ch)
        o = ord(ch)
        if 32 <= o <= 126:
            total += tabla[o - 32]
        else:
            total += _ESPECIALES.get(ch, 556)
    return total * tam / 1000.0


def partir(s, tam, max_ancho, fuente="normal"):
    """Corta un texto en líneas que entren en max_ancho."""
    lineas = []
    for parrafo in limpiar(s).split("\n"):
        palabras = parrafo.split(" ")
        actual = ""
        for p in palabras:
            prueba = (actual + " " + p) if actual else p
            if ancho(prueba, tam, fuente) <= max_ancho:
                actual = prueba
                continue
            if actual:
                lineas.append(actual)
            # palabra más larga que la línea: se corta
            while ancho(p, tam, fuente) > max_ancho and len(p) > 1:
                corte = len(p)
                while corte > 1 and ancho(p[:corte], tam, fuente) > max_ancho:
                    corte -= 1
                lineas.append(p[:corte])
                p = p[corte:]
            actual = p
        lineas.append(actual)
    return lineas


def _cadena(s):
    b = limpiar(s).encode("cp1252", errors="replace")
    b = b.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")
    b = b.replace(b"\r", b"").replace(b"\n", b" ")
    return b


def _color(c):
    if isinstance(c, str):
        c = c.lstrip("#")
        c = tuple(int(c[i:i + 2], 16) / 255.0 for i in (0, 2, 4))
    return "%.3f %.3f %.3f" % tuple(c)


class PDF:
    def __init__(self, tam=A4):
        self.W, self.H = tam
        self.paginas = []
        self.titulo = ""

    def nueva_pagina(self):
        self.paginas.append([])

    @property
    def _ops(self):
        return self.paginas[-1]

    def _y(self, y):
        return self.H - y

    def texto(self, x, y, s, tam=10, fuente="normal", color="#191919"):
        """y es la línea base, medida desde arriba."""
        self._ops.append(b"BT /%s %.2f Tf %s rg %.2f %.2f Td (" % (
            FUENTES[fuente].encode(), tam, _color(color).encode(), x, self._y(y)) + _cadena(s) + b") Tj ET")

    def texto_derecha(self, x_der, y, s, tam=10, fuente="normal", color="#191919"):
        self.texto(x_der - ancho(s, tam, fuente), y, s, tam, fuente, color)

    def rect(self, x, y, w, h, relleno=None, borde=None, grosor=0.6, radio=0):
        partes = []
        if relleno:
            partes.append(("%s rg" % _color(relleno)).encode())
        if borde:
            partes.append(("%s RG %.2f w" % (_color(borde), grosor)).encode())
        if radio:
            partes.append(self._rect_redondeado(x, y, w, h, radio))
        else:
            partes.append(b"%.2f %.2f %.2f %.2f re" % (x, self._y(y + h), w, h))
        partes.append(b"B" if relleno and borde else (b"f" if relleno else b"S"))
        self._ops.append(b"q " + b" ".join(partes) + b" Q")

    def _rect_redondeado(self, x, y, w, h, r):
        k = 0.5523 * r
        x0, y0, x1, y1 = x, self._y(y + h), x + w, self._y(y)
        p = [b"%.2f %.2f m" % (x0 + r, y0),
             b"%.2f %.2f l" % (x1 - r, y0),
             b"%.2f %.2f %.2f %.2f %.2f %.2f c" % (x1 - r + k, y0, x1, y0 + r - k, x1, y0 + r),
             b"%.2f %.2f l" % (x1, y1 - r),
             b"%.2f %.2f %.2f %.2f %.2f %.2f c" % (x1, y1 - r + k, x1 - r + k, y1, x1 - r, y1),
             b"%.2f %.2f l" % (x0 + r, y1),
             b"%.2f %.2f %.2f %.2f %.2f %.2f c" % (x0 + r - k, y1, x0, y1 - r + k, x0, y1 - r),
             b"%.2f %.2f l" % (x0, y0 + r),
             b"%.2f %.2f %.2f %.2f %.2f %.2f c h" % (x0, y0 + r - k, x0 + r - k, y0, x0 + r, y0)]
        return b" ".join(p)

    def linea(self, x1, y1, x2, y2, color="#999999", grosor=0.6, guiones=None):
        d = b"[%s] 0 d " % (" ".join(str(g) for g in guiones).encode()) if guiones else b""
        self._ops.append(b"q %s%s RG %.2f w 1 J %.2f %.2f m %.2f %.2f l S Q" % (
            d, _color(color).encode(), grosor, x1, self._y(y1), x2, self._y(y2)))

    def polilinea(self, puntos, color="#257de0", grosor=1.2):
        if len(puntos) < 2:
            return
        cmd = [b"q %s RG %.2f w 1 J 1 j" % (_color(color).encode(), grosor)]
        cmd.append(b"%.2f %.2f m" % (puntos[0][0], self._y(puntos[0][1])))
        for x, y in puntos[1:]:
            cmd.append(b"%.2f %.2f l" % (x, self._y(y)))
        cmd.append(b"S Q")
        self._ops.append(b" ".join(cmd))

    def guardar(self, ruta):
        objetos = []

        def nuevo(contenido):
            objetos.append(contenido)
            return len(objetos)

        catalogo = nuevo(None)
        paginas = nuevo(None)
        f1 = nuevo(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
        f2 = nuevo(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>")
        f3 = nuevo(b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier /Encoding /WinAnsiEncoding >>")
        recursos = b"<< /Font << /F1 %d 0 R /F2 %d 0 R /F3 %d 0 R >> >>" % (f1, f2, f3)
        hijos = []
        for ops in self.paginas:
            datos = zlib.compress(b"\n".join(ops), 6)
            cont = nuevo(b"<< /Length %d /Filter /FlateDecode >>\nstream\n" % len(datos) + datos + b"\nendstream")
            pag = nuevo(b"<< /Type /Page /Parent %d 0 R /MediaBox [0 0 %.2f %.2f] /Resources %s /Contents %d 0 R >>"
                        % (paginas, self.W, self.H, recursos, cont))
            hijos.append(pag)
        objetos[catalogo - 1] = b"<< /Type /Catalog /Pages %d 0 R >>" % paginas
        objetos[paginas - 1] = b"<< /Type /Pages /Kids [%s] /Count %d >>" % (
            b" ".join(b"%d 0 R" % h for h in hijos), len(hijos))
        info = nuevo(b"<< /Title (" + _cadena(self.titulo) + b") /Producer (Diagnostico de PC) >>")

        salida = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
        offsets = []
        for i, o in enumerate(objetos, 1):
            offsets.append(len(salida))
            salida += b"%d 0 obj\n" % i + o + b"\nendobj\n"
        xref = len(salida)
        salida += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objetos) + 1)
        for off in offsets:
            salida += b"%010d 00000 n \n" % off
        salida += b"trailer\n<< /Size %d /Root %d 0 R /Info %d 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
            len(objetos) + 1, catalogo, info, xref)
        with open(ruta, "wb") as f:
            f.write(salida)
