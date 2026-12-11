"""Avance del diagnóstico en la ventana de la consola (la ventana negra).

Mientras corre un diagnóstico muestra los mensajes del registro y, en la última línea, una barra que
se actualiza sola:

    [██████████░░░░░░░░░░░░░░]  42 %  Paso 4 de 6: Procesador · faltan ~7 min

El título de la ventana también muestra el porcentaje (se ve en la barra de tareas). Al pulsar Enter
en la ventana se vuelve a abrir la página del diagnóstico en el navegador.
"""
import atexit
import os
import shutil
import sys
import threading
import time

from . import util
from .version import NOMBRE


def _admite(texto):
    """¿La consola puede mostrar estos caracteres?"""
    try:
        texto.encode(sys.stdout.encoding or "ascii")
        return True
    except (UnicodeEncodeError, LookupError):
        return False


def texto_falta(seg):
    seg = max(0, int(seg))
    if seg < 60:
        return "menos de 1 min"
    if seg < 3600:
        return "~%d min" % max(1, round(seg / 60.0))
    h, r = divmod(seg, 3600)
    return "~%d h %02d min" % (h, round(r / 60.0) % 60)


def preparar_ventana():
    """Prepara la consola y devuelve una función que la deja como estaba:
    - En Windows quita el «modo de edición rápida»: con él, un clic dentro de la ventana la deja en pausa
      (y la barra quieta, como si el programa se hubiera colgado) hasta pulsar una tecla.
    - No muestra lo que se escribe en la ventana, para que no se mezcle con la barra (Enter sigue
      funcionando para volver a abrir la página)."""
    deshacer = []
    try:
        if util.ES_WINDOWS:
            import ctypes
            from ctypes import wintypes
            k32 = ctypes.WinDLL("kernel32")   # copia propia: los tipos declarados aquí no afectan al resto
            k32.GetStdHandle.restype = wintypes.HANDLE
            k32.GetConsoleMode.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
            k32.SetConsoleMode.argtypes = [wintypes.HANDLE, wintypes.DWORD]
            h = k32.GetStdHandle(-10)   # STD_INPUT_HANDLE
            modo = wintypes.DWORD()
            if k32.GetConsoleMode(h, ctypes.byref(modo)):
                original = modo.value
                # ENABLE_EXTENDED_FLAGS, sin ENABLE_QUICK_EDIT_MODE ni ENABLE_ECHO_INPUT
                k32.SetConsoleMode(h, (original | 0x80) & ~0x40 & ~0x04)
                deshacer.append(lambda: k32.SetConsoleMode(h, original))
        elif sys.stdin and sys.stdin.isatty():
            import termios
            fd = sys.stdin.fileno()
            original = termios.tcgetattr(fd)
            nuevo = termios.tcgetattr(fd)
            nuevo[3] &= ~termios.ECHO
            termios.tcsetattr(fd, termios.TCSADRAIN, nuevo)
            deshacer.append(lambda: termios.tcsetattr(fd, termios.TCSADRAIN, original))
    except Exception:
        pass

    def restaurar():
        while deshacer:
            try:
                deshacer.pop()()
            except Exception:
                pass
    atexit.register(restaurar)
    return restaurar


class Consola(threading.Thread):
    def __init__(self, diag):
        super().__init__(daemon=True)
        self.diag = diag
        self.parar = threading.Event()
        self.mutex = threading.Lock()
        self.tty = bool(getattr(sys.stdout, "isatty", lambda: False)())
        self.lleno, self.vacio = ("█", "░") if _admite("█░") else ("#", "-")
        self.barra_visible = False
        self.ultimo_titulo = None
        self.ultima_decena = -1
        self.hilo_teclado = None

    # ------------------------------------------------------------ salida
    def _ancho(self):
        try:
            return max(40, shutil.get_terminal_size((100, 25)).columns - 1)
        except Exception:
            return 99

    def _escribir(self, txt):
        try:
            sys.stdout.write(txt)
            sys.stdout.flush()
        except Exception:
            pass

    def _borrar_barra(self):
        if self.barra_visible:
            self._escribir("\r" + " " * self._ancho() + "\r")
            self.barra_visible = False

    def linea(self, txt=""):
        """Escribe una línea normal (la barra se redibuja después, debajo)."""
        with self.mutex:
            self._borrar_barra()
            self._escribir(txt + "\n")

    def _barra(self, frac, detalle):
        ancho = self._ancho()
        largo = 24 if ancho >= 70 else 12
        llenos = int(round(largo * frac))
        txt = "[%s%s] %3d %%  %s" % (self.lleno * llenos, self.vacio * (largo - llenos), int(frac * 100), detalle)
        if len(txt) > ancho:
            txt = txt[:ancho]
        with self.mutex:
            self._escribir("\r" + txt.ljust(ancho))
            self.barra_visible = True

    def _titulo(self, txt):
        if txt == self.ultimo_titulo:
            return
        self.ultimo_titulo = txt
        try:
            if util.ES_WINDOWS:
                import ctypes
                ctypes.windll.kernel32.SetConsoleTitleW(txt)
            elif self.tty and os.environ.get("TERM", "") not in ("", "dumb", "linux"):
                with self.mutex:
                    self._escribir("\x1b]0;%s\x07" % txt)
        except Exception:
            pass

    # ------------------------------------------------------------ teclado
    def escuchar_enter(self, al_pulsar):
        """Cada Enter en la ventana llama a al_pulsar() (para volver a abrir la página).
        Se revisa el teclado cada 0,2 s sin quedarse bloqueado leyendo, así el programa puede cerrarse
        en cualquier momento."""
        try:
            if not sys.stdin or not sys.stdin.isatty():
                return
        except Exception:
            return
        if util.ES_WINDOWS:
            import msvcrt

            def hay_enter():
                vio = False
                while msvcrt.kbhit():
                    if msvcrt.getwch() in ("\r", "\n"):
                        vio = True
                return vio
        else:
            import select
            fd = sys.stdin.fileno()

            def hay_enter():
                if not select.select([fd], [], [], 0)[0]:
                    return False
                datos = os.read(fd, 1024)
                if not datos:
                    raise EOFError   # sin entrada (terminal cerrada)
                return b"\n" in datos or b"\r" in datos

        def bucle():
            while not self.parar.wait(0.2):
                try:
                    if hay_enter():
                        al_pulsar()
                except Exception:
                    return
        self.hilo_teclado = threading.Thread(target=bucle, daemon=True)
        self.hilo_teclado.start()

    # ------------------------------------------------------------ bucle
    def run(self):
        visto_id, visto_log, mostrando = None, 0, False
        while not self.parar.wait(1.0):
            try:
                p = self.diag.progreso(visto_log)
                if p["id"] != visto_id:
                    # diagnóstico nuevo: su registro empieza de cero
                    visto_id, visto_log, self.ultima_decena = p["id"], 0, -1
                    p = self.diag.progreso(0)
                    if p["corriendo"]:
                        self.linea()
                        self.linea("Diagnóstico en marcha (también se ve en el navegador):")
                for l in p["registro"]:
                    self.linea("  " + l)
                visto_log = p["registro_n"]
                if p["corriendo"]:
                    mostrando = True
                    self._mostrar_avance(p)
                elif mostrando:
                    mostrando = False
                    self._mostrar_final(p)
            except Exception:
                pass   # la consola nunca debe frenar el diagnóstico

    def _mostrar_avance(self, p):
        frac = min(0.99, max(0.0, p["frac"]))
        partes = []
        if p["paso"]:
            partes.append("Paso %d de %d: %s" % (p["i_paso"], p["n_pasos"], p["paso"]))
        falta = self._falta(p)
        if falta is not None:
            partes.append("faltan " + texto_falta(falta))
        detalle = " · ".join(partes) or "preparando..."
        pct = int(frac * 100)
        if self.tty:
            self._barra(frac, detalle)
        elif pct // 10 != self.ultima_decena:   # sin consola interactiva: una línea cada 10 %
            self.ultima_decena = pct // 10
            self.linea("  Avance: %d %% · %s" % (pct, detalle))
        self._titulo("%d %% · %s - %s" % (pct, p["paso"] or "Diagnóstico", NOMBRE))

    def _mostrar_final(self, p):
        veredicto = p["veredicto"] or "TERMINADO"
        if p["cancelado"]:
            veredicto += " (cancelado antes de terminar)"
        if self.tty:
            self._barra(1.0, "Terminado")
            with self.mutex:
                self._escribir("\n")
                self.barra_visible = False
        self.linea()
        self.linea("=" * 60)
        self.linea("  DIAGNÓSTICO TERMINADO: %s" % veredicto)
        if p["inicio"] and p["fin"]:
            self.linea("  Duración: %s" % util.duracion(p["fin"] - p["inicio"]))
        if p["carpeta"]:
            pdf = os.path.join(p["carpeta"], "reporte.pdf")
            self.linea("  Reporte: %s" % (pdf if os.path.exists(pdf) else p["carpeta"]))
        self.linea("  El detalle de cada prueba está en el navegador.")
        self.linea("=" * 60)
        self._titulo("%s - %s" % (p["veredicto"] or "Terminado", NOMBRE))

    def _falta(self, p):
        """Segundos que faltan: lo estimado para cada paso, corregido con lo que de verdad va tardando."""
        if not p["inicio"] or not p["est_total"]:
            return None
        pasado = time.time() - p["inicio"]
        resta = max(0.0, p["est_total"] - p["est_hecho"])
        if p["est_hecho"] > 30 and pasado > 30:
            resta *= min(3.0, max(0.5, pasado / p["est_hecho"]))
        return resta

    def detener(self):
        self.parar.set()
        for hilo in (self, self.hilo_teclado):
            if hilo and hilo.is_alive() and hilo is not threading.current_thread():
                hilo.join(timeout=3)
        with self.mutex:
            self._borrar_barra()
