"""Servidor web local (solo 127.0.0.1) que sirve la interfaz y la API."""

import json
import mimetypes
import os
import secrets
import socket
import subprocess
import sys
import threading
import time
import traceback
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from . import consola, util, sysinfo, prueba_sistema, prueba_disco
from .diagnostico import Diagnostico, CARPETA_REPORTES, resumen_reporte
from .sensores import Sensores
from .version import NOMBRE, VERSION

WEB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")
ESTATICOS = {"/": "index.html", "/index.html": "index.html", "/app.js": "app.js", "/gpu.js": "gpu.js",
             "/estilo.css": "estilo.css", "/icono.svg": "icono.svg"}


# ------------------------------------------------------------------ abrir cosas en el escritorio del usuario

def abrir_en_sistema(destino):
    """Abre una carpeta o URL con el programa predeterminado, como el usuario real
    (aunque el diagnóstico corra con sudo / como administrador)."""
    try:
        if util.ES_WINDOWS:
            if destino.startswith("http"):
                # explorer.exe abre el navegador sin permisos de administrador
                subprocess.Popen(["explorer.exe", destino])
            else:
                os.startfile(destino)  # type: ignore[attr-defined]
            return True
        usuario = os.environ.get("SUDO_USER") if os.geteuid() == 0 else None
        if util.ES_MAC:
            cmd = ["open", destino]
        else:
            cmd = ["xdg-open", destino]
        if usuario:
            uid = os.environ.get("SUDO_UID", "")
            entorno = []
            for var in ("DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS"):
                if os.environ.get(var):
                    entorno.append("%s=%s" % (var, os.environ[var]))
            if util.ES_LINUX and not os.environ.get("XDG_RUNTIME_DIR") and uid:
                entorno.append("XDG_RUNTIME_DIR=/run/user/%s" % uid)
            cmd = ["sudo", "-u", usuario, "env"] + entorno + cmd
        subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except Exception:
        if destino.startswith("http"):
            try:
                return webbrowser.open(destino)
            except Exception:
                pass
        return False


# ------------------------------------------------------------------ reparaciones (solo lectura/verificación del sistema)

def acciones_reparar():
    if util.ES_WINDOWS:
        return [
            {"id": "sfc", "nombre": "Revisar y reparar archivos de Windows (SFC)",
             "detalle": "sfc /scannow · 10-20 min", "cmd": ["sfc", "/scannow"]},
            {"id": "dism", "nombre": "Reparar la imagen de Windows (DISM)",
             "detalle": "DISM /Online /Cleanup-Image /RestoreHealth · necesita internet · 10-30 min",
             "cmd": ["DISM", "/Online", "/Cleanup-Image", "/RestoreHealth"]},
            {"id": "chkdsk", "nombre": "Revisar el sistema de archivos de C: (sin reiniciar)",
             "detalle": "chkdsk C: /scan · solo revisa, no corrige", "cmd": ["chkdsk", "C:", "/scan"]},
        ]
    if util.ES_MAC:
        return [{"id": "verificar", "nombre": "Verificar el disco del sistema",
                 "detalle": "diskutil verifyVolume / · solo revisa", "cmd": ["diskutil", "verifyVolume", "/"]}]
    return []


class Reparador:
    def __init__(self, diag):
        self.diag = diag

    def iniciar(self, accion):
        acc = next((a for a in acciones_reparar() if a["id"] == accion), None)
        if not acc:
            return False, "Acción no disponible en este sistema"
        if self.diag.corriendo or self.diag.reparando:
            return False, "Hay otra tarea en curso"
        if not util.es_admin():
            return False, "Necesita ejecutar el programa como administrador"
        self.diag.reparando = acc["nombre"]
        threading.Thread(target=self._correr, args=(acc,), daemon=True).start()
        return True, "ok"

    def _correr(self, acc):
        d = self.diag
        d.registrar("Reparación: %s (%s)" % (acc["nombre"], " ".join(acc["cmd"])))
        try:
            p = subprocess.Popen(acc["cmd"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                 creationflags=util._NO_WINDOW)
            resto = b""
            utf16 = None
            ultima = ""
            t_ult = 0
            while True:
                trozo = p.stdout.read1(4096) if hasattr(p.stdout, "read1") else p.stdout.read(4096)
                if not trozo:
                    break
                if utf16 is None:
                    utf16 = trozo.count(b"\x00") > len(trozo) // 4
                resto += trozo
                if utf16:
                    corte = len(resto) - (len(resto) % 2)
                    texto, resto = resto[:corte].decode("utf-16-le", "replace"), resto[corte:]
                else:
                    texto, resto = util._decodificar(resto), b""
                for linea in texto.replace("\r", "\n").split("\n"):
                    linea = linea.strip().strip("\x00")
                    if not linea or linea == ultima:
                        continue
                    if "%" in linea and time.time() - t_ult < 5:
                        continue
                    ultima, t_ult = linea, time.time()
                    d.registrar("  " + linea[:200])
            codigo = p.wait()
            d.registrar("Reparación terminada (código %s)" % codigo)
        except Exception as e:
            d.registrar("Reparación: no se pudo ejecutar (%s)" % e)
        finally:
            d.reparando = None


# ------------------------------------------------------------------ HTTP

class App:
    def __init__(self, puerto):
        self.token = secrets.token_urlsafe(24)
        self.puerto = puerto
        self.inv = sysinfo.inventario()
        self.sensores = Sensores(self.inv)
        self.sensores.iniciar()
        self.diag = Diagnostico(self.sensores)
        self.reparador = Reparador(self.diag)
        self.servidor = None

    def info(self):
        inv = self.inv
        cfg = self.diag.config()
        desde, desde_hoy = prueba_sistema.periodo(cfg)
        discos = []
        for d in inv["discos"]:
            discos.append({"id": d["id"], "numero": d["numero"], "descripcion": sysinfo.descripcion_disco(d),
                           "sistema": d["sistema"], "usb": d["usb"], "es_programa": d["es_programa"]})
        return {
            "nombre": NOMBRE, "version": VERSION, "so": util.SISTEMA, "admin": util.es_admin(),
            "equipo": sysinfo.nombre_equipo(inv), "resumen": sysinfo.resumen(inv), "discos": discos,
            "gpus": inv["gpus"], "bateria": bool(inv.get("bateria")),
            "cpu_hilos": inv["cpu"].get("hilos"),
            "contar_desde": util.fecha_txt(desde), "contar_desde_hoy": desde_hoy,
            "smartctl": bool(prueba_disco._smartctl()),
            "superficies": [{"id": k, "nombre": v["nombre"] if v else "No leer la superficie"}
                            for k, v in prueba_disco.MODOS.items()],
            "reparar": [{"id": a["id"], "nombre": a["nombre"], "detalle": a["detalle"]} for a in acciones_reparar()],
            "aviso_interrupcion": self.diag.aviso_interrupcion,
            "corriendo": self.diag.corriendo,
            "carpeta_reportes": CARPETA_REPORTES,
            "sensores_fuentes": self.sensores.fuentes,
        }

    def manejar(self, h, metodo, ruta, consulta, cuerpo):
        """Devuelve (código, tipo, datos) o (código, None, dict-json)."""
        d = self.diag
        if ruta == "/api/info":
            return 200, self.info()
        if ruta == "/api/estado":
            return 200, d.estado(int((consulta.get("log") or ["0"])[0] or 0), float((consulta.get("t") or ["0"])[0] or 0))
        if ruta == "/api/reportes":
            return 200, {"reportes": d.listar_reportes()}
        if ruta == "/api/reporte":
            rep = d.cargar_reporte((consulta.get("id") or [""])[0])
            if not rep:
                return 404, {"error": "No existe ese reporte"}
            return 200, resumen_reporte(rep)
        if metodo != "POST":
            return 405, {"error": "Método no permitido"}
        if ruta == "/api/releer":
            self.inv = sysinfo.inventario(forzar=True)
            return 200, self.info()
        if ruta == "/api/contar_desde":
            cfg = d.config()
            if cuerpo.get("accion") == "hoy":
                cfg["contar_desde"] = time.time()
            else:
                cfg.pop("contar_desde", None)
            d.guardar_config(cfg)
            return 200, self.info()
        if ruta == "/api/iniciar":
            ok, msg = d.iniciar(cuerpo.get("opciones") or {})
            return (200 if ok else 409), {"ok": ok, "mensaje": msg}
        if ruta == "/api/cancelar":
            return 200, {"ok": d.cancelar()}
        if ruta == "/api/gpu/reclamar":
            r = d.gpu_reclamar(cuerpo.get("id"), cuerpo.get("pestana"))
            return 200, {"ok": bool(r), "pedido": r}
        if ruta == "/api/gpu/avance":
            return 200, {"ok": d.gpu_avance(cuerpo.get("id"), cuerpo.get("pestana"), cuerpo.get("texto", ""),
                                            cuerpo.get("frac", 0), cuerpo.get("log"))}
        if ruta == "/api/gpu/resultado":
            return 200, {"ok": d.gpu_resultado(cuerpo.get("id"), cuerpo.get("pestana"), cuerpo.get("resultados"))}
        if ruta == "/api/abrir_carpeta":
            c = d.ruta_reporte(cuerpo.get("id")) if cuerpo.get("id") else CARPETA_REPORTES
            return 200, {"ok": bool(c) and abrir_en_sistema(c), "ruta": c}
        if ruta == "/api/reparar":
            ok, msg = self.reparador.iniciar(cuerpo.get("accion"))
            return (200 if ok else 409), {"ok": ok, "mensaje": msg}
        if ruta == "/api/salir":
            threading.Thread(target=self.apagar, daemon=True).start()
            return 200, {"ok": True}
        return 404, {"error": "No encontrado"}

    def apagar(self):
        time.sleep(0.5)
        self.diag.cancelar()
        self.sensores.detener()
        if self.servidor:
            self.servidor.shutdown()


def crear_manejador(app):
    hosts_validos = {"127.0.0.1:%d" % app.puerto, "localhost:%d" % app.puerto}

    class Manejador(BaseHTTPRequestHandler):
        server_version = "Diagnostico/1"
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):
            pass

        def _enviar(self, codigo, datos, tipo="application/json; charset=utf-8", extra=None):
            if not isinstance(datos, (bytes, bytearray)):
                datos = json.dumps(datos, ensure_ascii=False).encode("utf-8")
            self.send_response(codigo)
            self.send_header("Content-Type", tipo)
            self.send_header("Content-Length", str(len(datos)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(datos)

        def _host_ok(self):
            return self.headers.get("Host", "") in hosts_validos

        def _procesar(self, metodo):
            crudo = b""
            if metodo == "POST":
                try:
                    largo = int(self.headers.get("Content-Length") or 0)
                except ValueError:
                    largo = -1
                if largo < 0 or largo > 2_000_000:
                    self.close_connection = True
                    return self._enviar(413, {"error": "Petición demasiado grande"}, extra={"Connection": "close"})
                # El cuerpo se lee siempre, aunque después se rechace la petición: si quedara sin leer, se
                # mezclaría con la siguiente petición que llegue por la misma conexión (daba «Error 501»).
                crudo = self.rfile.read(largo) if largo else b""
            if not self._host_ok():
                return self._enviar(403, {"error": "Host no permitido"})
            url = urlparse(self.path)
            ruta = url.path
            consulta = parse_qs(url.query)
            if metodo == "GET" and ruta in ESTATICOS:
                archivo = os.path.join(WEB, ESTATICOS[ruta])
                try:
                    with open(archivo, "rb") as f:
                        datos = f.read()
                except OSError:
                    return self._enviar(404, {"error": "No encontrado"})
                tipo = mimetypes.guess_type(archivo)[0] or "application/octet-stream"
                if tipo.startswith("text/") or tipo.endswith("javascript"):
                    tipo += "; charset=utf-8"
                csp = ("default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
                       "script-src 'self'; connect-src 'self'; frame-ancestors 'none'")
                return self._enviar(200, datos, tipo, {"Content-Security-Policy": csp, "X-Frame-Options": "DENY"})
            if ruta == "/reporte.pdf":
                if not secrets.compare_digest((consulta.get("t") or [""])[0], app.token):
                    return self._enviar(403, {"error": "Falta la clave de acceso"})
                ruta_pdf = app.diag.pdf((consulta.get("id") or [""])[0])
                if not ruta_pdf:
                    return self._enviar(404, {"error": "No hay PDF para ese reporte"})
                with open(ruta_pdf, "rb") as f:
                    datos = f.read()
                nombre = "diagnostico_%s.pdf" % os.path.basename(os.path.dirname(ruta_pdf))
                return self._enviar(200, datos, "application/pdf",
                                    {"Content-Disposition": 'inline; filename="%s"' % nombre})
            if not ruta.startswith("/api/"):
                return self._enviar(404, {"error": "No encontrado"})
            if not secrets.compare_digest(self.headers.get("X-Token", ""), app.token):
                # Cada vez que se abre el programa la clave cambia: casi siempre es una pestaña de antes.
                return self._enviar(403, {"error": "Esta página es de una vez anterior en que se abrió el programa. "
                                                   "Ciérrala y usa la que se abrió al iniciarlo.",
                                          "clave_vieja": True})
            cuerpo = {}
            if crudo:
                try:
                    cuerpo = json.loads(crudo.decode("utf-8") or "{}")
                except ValueError:
                    return self._enviar(400, {"error": "JSON inválido"})
                if not isinstance(cuerpo, dict):
                    cuerpo = {}
            try:
                codigo, datos = app.manejar(self, metodo, ruta, consulta, cuerpo)
            except Exception as e:
                traceback.print_exc()
                codigo, datos = 500, {"error": str(e)}
            return self._enviar(codigo, datos)

        def do_GET(self):
            self._procesar("GET")

        def do_HEAD(self):
            self._procesar("GET")

        def do_POST(self):
            self._procesar("POST")

    return Manejador


class Servidor(ThreadingHTTPServer):
    daemon_threads = True
    # En Windows, SO_REUSEADDR permite que otro programa se meta en el mismo puerto y reciba las peticiones;
    # ahí se usa el modo exclusivo.
    allow_reuse_address = not util.ES_WINDOWS

    def server_bind(self):
        if util.ES_WINDOWS and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            try:
                self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            except OSError:
                pass
        super().server_bind()


def _puerto_libre(preferido):
    for p in [preferido] + list(range(preferido + 1, preferido + 40)):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                if Servidor.allow_reuse_address:
                    # igual que el servidor: así un cierre reciente (conexiones en TIME_WAIT) no cambia el puerto
                    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                s.bind(("127.0.0.1", p))
                return p
            except OSError:
                continue
    return 0


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="%s %s" % (NOMBRE, VERSION))
    ap.add_argument("--puerto", type=int, default=8765)
    ap.add_argument("--sin-navegador", action="store_true", help="no abrir el navegador automáticamente")
    ap.add_argument("--archivo-url", help="escribe aquí la dirección de la interfaz (lo usan los lanzadores)")
    args = ap.parse_args(argv)

    print("%s %s" % (NOMBRE, VERSION))
    print("Leyendo el equipo...")
    puerto = _puerto_libre(args.puerto)
    app = App(puerto)
    servidor = Servidor(("127.0.0.1", puerto), crear_manejador(app))
    app.servidor = servidor
    puerto = servidor.server_address[1]
    url = "http://127.0.0.1:%d/#t=%s" % (puerto, app.token)
    print("")
    print("Equipo: %s" % sysinfo.nombre_equipo(app.inv))
    print("Permisos de administrador: %s" % ("sí" if util.es_admin() else "NO (algunas pruebas quedarán limitadas)"))
    print("Página del diagnóstico: %s" % url)
    print("Reportes: %s" % CARPETA_REPORTES)
    print("")
    print("Elige las pruebas en el navegador y pulsa «Empezar». Aquí también verás el avance.")
    print("Si cerraste la página, pulsa Enter en esta ventana para volver a abrirla.")
    print("Deja esta ventana abierta mientras uses el diagnóstico. Para salir: botón «Salir» o Ctrl+C.")
    if args.archivo_url:
        try:
            os.makedirs(os.path.dirname(os.path.abspath(args.archivo_url)), exist_ok=True)
            with open(args.archivo_url, "w") as f:
                f.write(url)
            util.ajustar_dueno(args.archivo_url)
        except OSError:
            pass
    if not args.sin_navegador:
        threading.Timer(0.8, abrir_en_sistema, args=(url,)).start()

    restaurar_ventana = consola.preparar_ventana()
    avance = consola.Consola(app.diag)
    avance.start()

    def reabrir():
        avance.linea("Abriendo la página del diagnóstico en el navegador...")
        abrir_en_sistema(url)
    avance.escuchar_enter(reabrir)
    try:
        servidor.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        pass
    finally:
        avance.detener()
        restaurar_ventana()
        app.sensores.detener()
        app.diag.cancelar()
        servidor.server_close()
        if args.archivo_url:
            try:
                os.remove(args.archivo_url)
            except OSError:
                pass
    print("Listo. Puedes cerrar esta ventana.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
