# Diagnóstico de PC

Prueba completa del hardware de una computadora con **Windows, macOS o Linux**, manejada desde una
página en el navegador. Revisa el sistema operativo, los discos, el procesador, la memoria RAM, la placa
de video y la batería; va guardando cada resultado mientras avanza y al final muestra un veredicto
(**SIN FALLAS / CON ADVERTENCIAS / CON FALLAS**) con el detalle de cada prueba y un **reporte en PDF**.

Todo corre en tu equipo: no se instala nada, no hay cuentas y no se envía nada a internet. La página
solo se abre en `127.0.0.1` y está protegida con una clave aleatoria que cambia cada vez.

## Qué prueba

| Prueba | Qué hace | Cuándo falla |
|---|---|---|
| **Sistema operativo** | Lee los registros del sistema de los últimos 30 días (o desde el día que elijas con «Contar errores desde hoy»): pantallazos azules o *kernel panic*, apagados sin cerrar, errores de hardware que informa el procesador (WHEA/MCE), errores de disco y del sistema de archivos, cuelgues del driver de video. También mira el espacio libre. | 2 o más pantallazos, 3 o más apagados bruscos, cualquier error grave de hardware o de disco. Advertencia con 1 pantallazo, apagados sueltos, poco espacio libre o errores corregidos frecuentes. |
| **Discos** (cada uno) | Salud **SMART** (sectores reasignados o pendientes, desgaste del SSD, errores de medio, temperatura) y **lectura de superficie**: lee el disco en bloques y mide cuánto tarda cada uno. Solo lee, nunca escribe. | SMART en mal estado, sectores pendientes o ilegibles, lecturas muy lentas repetidas. |
| **Procesador** | Todos los hilos al 100 % haciendo cálculos cuyo resultado se conoce de antemano (SHA-256, compresión, enteros grandes, coma flotante) y se verifica cada vuelta. | Cualquier cálculo mal hecho, un hilo que se cae o se cuelga. Advertencia si llega a 95 °C o baja mucho la frecuencia. |
| **Memoria RAM** | Reserva casi toda la RAM libre y escribe/verifica patrones (00, FF, 55, AA, aleatorios que cambian de lugar y la dirección propia de cada dato). | Cualquier byte que no se lee igual a como se escribió. |
| **Placa de video** | Desde la misma página, con **WebGPU** y **WebGL2**: llena la memoria de video con patrones y la verifica, hace millones de cálculos dos veces y los compara entre sí y con el procesador, y dibuja una animación para cargarla. | Errores de memoria o de cálculo, o que el driver se reinicie durante la prueba. |
| **Batería** (portátiles) | Capacidad actual frente a la original y ciclos de carga. | Menos del 50 % de su capacidad original (advertencia entre 50 y 70 %). |

Cada prueba termina en **PASA**, **ADVERTENCIA**, **FALLA** o **NO EVALUADO** (cuando no se pudo hacer, por
ejemplo por falta de permisos; eso no es una falla).

Hay tres tipos de diagnóstico, y en todos puedes cambiar los minutos de cada prueba:

- **Rápido** (~15 min): procesador 3 min, RAM 5 min, video 3 min, lectura de 256 zonas de cada disco.
- **Completo** (~45 min): procesador 10 min, RAM 15 min, video 10 min, lectura de 1024 zonas de cada disco
  (o el disco entero, si lo eliges).
- **Solo sistema** (~1 min): registros del sistema, SMART y batería.

## Cómo usarlo

Necesita **Python 3.8 o más nuevo** (en Windows lo descarga solo si no está) y un navegador actual
(Chrome, Edge, Firefox o Safari). Descarga el proyecto (botón verde **Code → Download ZIP** en GitHub, o
`git clone`) y descomprímelo.

### Windows

Doble clic en **`INICIAR.bat`**. Pide permisos de administrador (hacen falta para leer los discos y algunos
registros) y abre la página en el navegador. Deja abierta la ventana negra mientras lo usas.

- Si Windows muestra «Windows protegió su PC», elige *Más información → Ejecutar de todas formas*. Si lo
  bajaste como ZIP, puedes evitarlo antes de descomprimir: clic derecho en el ZIP → *Propiedades* →
  marca *Desbloquear*.
- Si el equipo no tiene Python, se descarga una copia portable (~10 MB) en la carpeta `python` del
  programa. No se instala nada en Windows.
- **Para llevarlo en un pendrive** y usarlo en equipos sin internet: ejecuta una vez
  **`PREPARAR_PENDRIVE.bat`** (descarga el Python portable) y copia la carpeta completa al pendrive.
- Sin permisos de administrador: `INICIAR.bat --sin-admin`.

### Linux

```bash
./iniciar.sh
```

Pide tu contraseña (`sudo`) para leer los discos y los registros del sistema; el navegador se abre con tu
usuario normal. Sin permisos de administrador: `./iniciar.sh --sin-admin`.

### macOS

Doble clic en **`iniciar.command`** (se abre en la Terminal y pide tu contraseña). Si macOS no deja
abrirlo la primera vez: clic derecho → *Abrir*. También puedes usar `./iniciar.sh` en la Terminal.

Para la lectura de superficie del disco interno, macOS exige darle a la Terminal **Acceso total al disco**
(*Configuración del Sistema → Privacidad y seguridad → Acceso total al disco*). Sin eso, esa parte queda
como NO EVALUADO y el resto funciona igual.

### Sin lanzador

En cualquier sistema: `python3 iniciar.py` (con `sudo` o como administrador para tener todas las pruebas).
Opciones: `--puerto 8765`, `--sin-navegador`.

## Mientras corre

- Deja la pestaña del diagnóstico **visible** durante la prueba de la placa de video (se hace dentro de
  la página). Las demás pruebas siguen aunque la minimices.
- En «Sensores en vivo» se ven el uso y, si el equipo las informa, las temperaturas del procesador y la
  placa de video.
- Puedes cancelar en cualquier momento; lo ya probado queda guardado.

## Dónde quedan los resultados

Cada diagnóstico se guarda en `reportes/<fecha_hora>/`:

- `reporte.json`: todos los datos. **Se guarda después de cada prueba y cada pocos segundos**, así que si el
  equipo se cuelga o se reinicia a mitad del diagnóstico, lo hecho hasta ese momento no se pierde. Al volver
  a abrir el programa, ese diagnóstico aparece como interrumpido y, si el equipo se reinició durante una
  prueba, esa prueba queda marcada como FALLA (un reinicio bajo carga es una señal de falla).
- `registro.txt`: el registro de todo lo que pasó, línea por línea.
- `reporte.pdf`: el reporte para imprimir o guardar (resultado, resumen, datos del equipo, gráfico de
  temperatura y carga y el detalle de cada prueba).

El **Historial** de la página muestra los diagnósticos anteriores con su PDF.

## Herramientas opcionales (dan más información)

- **smartmontools** (`smartctl`), para el SMART completo de los discos:
  - Linux: `sudo apt install smartmontools` (o `dnf`/`pacman`).
  - macOS: `brew install smartmontools`.
  - Windows: instala smartmontools desde [smartmontools.org](https://www.smartmontools.org/) o copia
    `smartctl.exe` en la carpeta `herramientas` del programa (útil en el pendrive).

  Sin él se usa lo que informa el propio sistema (en Windows, los contadores de fiabilidad del disco).
- **Temperaturas en Windows**: Windows no las informa por sí solo. Abre
  [LibreHardwareMonitor](https://github.com/LibreHardwareMonitor/LibreHardwareMonitor) (como administrador)
  mientras corre el diagnóstico y el programa las leerá. Con placas NVIDIA, la temperatura del video se lee
  con `nvidia-smi`, que viene con el driver.
- **psutil** (`pip install psutil`): opcional, mejora algunas lecturas. Sin él todo funciona igual.

## Reparar Windows

En Windows, la sección «Reparar Windows» de la página ejecuta (y muestra en vivo) las herramientas de
reparación del propio sistema: `sfc /scannow`, `DISM /Online /Cleanup-Image /RestoreHealth` y
`chkdsk C: /scan` (solo revisa, sin reiniciar). En macOS ofrece `diskutil verifyVolume /`.

## Límites

Es una prueba por software: si dice SIN FALLAS significa que no apareció ningún problema en lo que se
probó durante ese tiempo, no que sea imposible una falla intermitente. Las fallas que solo aparecen tras
horas de uso se detectan mejor con pruebas más largas (sube los minutos) o repitiendo el diagnóstico.
La prueba de RAM no puede tocar la memoria que usan el sistema y los programas abiertos (cierra lo que
puedas antes); para revisar el 100 % de la RAM hace falta una herramienta que arranque sin sistema
operativo, como MemTest86+.

## Estructura

```
INICIAR.bat, PREPARAR_PENDRIVE.bat   lanzadores de Windows
iniciar.sh, iniciar.command          lanzadores de Linux y macOS
iniciar.py                           punto de entrada (Python)
diagnostico/                         el programa: servidor local, pruebas, reporte PDF
diagnostico/web/                     la página (HTML, CSS, JavaScript; prueba de video en gpu.js)
scripts/descargar_python.ps1         descarga de Python portable para Windows
herramientas/                        aquí puedes dejar smartctl.exe
```

Solo usa la biblioteca estándar de Python; el PDF se genera sin dependencias.

## Licencia

[MIT](LICENSE)
