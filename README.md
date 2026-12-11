# Diagnóstico de PC

Revisa si tu computadora está funcionando bien: discos, procesador, memoria, tarjeta de video y batería.
Funciona en **Windows, Mac y Linux**. Se usa desde el navegador y, al terminar, te dice si encontró
problemas y te deja un **reporte en PDF**.

No instala nada en tu computadora y no envía nada a internet.

## Cómo usarlo

### En Windows

1. Abre la carpeta del programa.
2. Haz doble clic en **INICIAR.bat**.
3. Cuando Windows pregunte si quieres permitir cambios, elige **Sí** (hace falta para revisar los discos).
4. Se abre el navegador. Elige el tipo de prueba y pulsa **Empezar**.
5. Deja abierta la ventana negra. Ahí también verás una barra con el avance y cuánto falta.

Si Windows muestra «Windows protegió su PC», elige *Más información* y luego *Ejecutar de todas formas*.

La primera vez, si tu computadora no tiene Python (lo que necesita el programa para funcionar), se
descarga solo dentro de la carpeta del programa. Para eso necesita internet solo esa vez.

### En Mac

Haz doble clic en **iniciar.command** y escribe tu contraseña.
Si el Mac no lo deja abrir, haz clic derecho sobre el archivo y elige *Abrir*.

### En Linux

Abre una terminal en la carpeta del programa, escribe `./iniciar.sh` y luego tu contraseña.

## Tipos de prueba

- **Rápido** (unos 15 minutos): una revisión general.
- **Completo** (unos 45 minutos): la revisión más a fondo. Es la que conviene usar.
- **Solo sistema** (1 minuto): solo mira los errores que ha tenido la computadora, sin ponerla a trabajar.

Si quieres, puedes cambiar los minutos de cada prueba antes de empezar.

## Qué revisa

- **Sistema**: si en los últimos 30 días hubo pantallazos azules, reinicios solos o errores de las piezas.
  También mira si queda poco espacio libre.
- **Discos**: su estado de salud y que se puedan leer sin problemas. Solo lee: no borra ni cambia nada.
- **Procesador**: lo pone a trabajar al máximo y revisa que no se equivoque en ninguna cuenta.
- **Memoria RAM**: la llena de datos y revisa que se lean igual a como se guardaron.
- **Tarjeta de video**: la pone a trabajar desde el navegador y revisa que no tenga errores.
- **Batería** (en laptops): cuánto aguanta comparado con cuando era nueva.

## Cómo entender el resultado

Cada prueba termina con una de estas etiquetas:

- **PASA**: todo bien.
- **ADVERTENCIA**: algo para vigilar, pero no es grave.
- **FALLA**: se encontró un problema.
- **NO EVALUADO**: esa prueba no se pudo hacer (por ejemplo, porque faltaron permisos). No es una falla.

Al final verás el resultado general: **SIN FALLAS**, **CON ADVERTENCIAS** o **CON FALLAS**.

## Dónde se guardan los resultados

En la carpeta **reportes**, dentro del programa. Cada diagnóstico tiene su propia carpeta con el
**reporte en PDF**.

Los resultados se van guardando mientras avanza la prueba. Si la computadora se apaga o se traba a la
mitad, no se pierde lo que ya se revisó. Al abrir el programa otra vez, esa prueba aparece marcada como
FALLA, porque una computadora sana no debería apagarse sola.

En la página también está el **Historial**, con todos los diagnósticos anteriores.

## Consejos

- Cierra los demás programas antes de empezar.
- Durante la prueba de la tarjeta de video, deja la página del navegador a la vista.
- Si es una laptop, déjala conectada al cargador.
- Si cerraste la página sin querer, pulsa **Enter** en la ventana negra y se vuelve a abrir.

## Llevarlo en un pendrive (Windows)

1. En una computadora con internet, haz doble clic en **PREPARAR_PENDRIVE.bat** (solo una vez).
2. Copia la carpeta completa del programa al pendrive.

Así funciona en cualquier Windows, aunque no tenga internet.

## Extras opcionales

- **Más detalle de los discos**: instala el programa gratuito *smartmontools*
  ([smartmontools.org](https://www.smartmontools.org/)). En Windows también basta con copiar el archivo
  `smartctl.exe` en la carpeta **herramientas** del programa.
- **Temperaturas en Windows**: Windows no las muestra por sí solo. Abre el programa gratuito
  [LibreHardwareMonitor](https://github.com/LibreHardwareMonitor/LibreHardwareMonitor) mientras corre
  el diagnóstico y las temperaturas aparecerán en la página.
- **Reparar Windows**: en la página hay una sección que usa las herramientas de reparación que ya
  trae Windows.

## Importante

Este programa revisa la computadora durante el tiempo que dura la prueba. Si dice **SIN FALLAS**,
significa que no encontró problemas en ese tiempo. Algunas fallas aparecen solo de vez en cuando: si
sospechas que algo anda mal, repite la prueba en modo **Completo**.

## Licencia

Puedes usarlo, copiarlo y modificarlo libremente ([licencia MIT](LICENSE)).
