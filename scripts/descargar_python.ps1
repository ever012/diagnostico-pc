# Descarga Python "embeddable" (portable, sin instalar nada) en la carpeta python\ del programa.
# Lo usan INICIAR.bat (si el equipo no tiene Python) y PREPARAR_PENDRIVE.bat.
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'   # la barra de progreso hace muy lenta la descarga en PowerShell 5
try { [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12 } catch { }

$raiz = Split-Path -Parent $PSScriptRoot
$destino = Join-Path $raiz 'python'
if (Test-Path (Join-Path $destino 'python.exe')) {
    Write-Host "Ya hay un Python portable en $destino"
    exit 0
}

$arq = $env:PROCESSOR_ARCHITECTURE
if ($env:PROCESSOR_ARCHITEW6432) { $arq = $env:PROCESSOR_ARCHITEW6432 }
switch ($arq) {
    'ARM64' { $arq = 'arm64' }
    'AMD64' { $arq = 'amd64' }
    default { $arq = 'win32' }
}

$versiones = @('3.12.10', '3.12.8', '3.11.9')
$zip = Join-Path ([IO.Path]::GetTempPath()) ('python-embed-' + [Guid]::NewGuid().ToString('N') + '.zip')
$ok = $false
foreach ($v in $versiones) {
    $url = "https://www.python.org/ftp/python/$v/python-$v-embed-$arq.zip"
    Write-Host "Descargando $url ..."
    try {
        Invoke-WebRequest -Uri $url -OutFile $zip -UseBasicParsing
        $ok = $true
        break
    } catch {
        Write-Host "  no se pudo: $($_.Exception.Message)"
    }
}
if (-not $ok) {
    Write-Host 'No se pudo descargar Python. Revisa la conexion a internet.'
    exit 1
}

try {
    New-Item -ItemType Directory -Force -Path $destino | Out-Null
    Expand-Archive -Path $zip -DestinationPath $destino -Force
} finally {
    Remove-Item $zip -ErrorAction SilentlyContinue
}

if (Test-Path (Join-Path $destino 'python.exe')) {
    Write-Host "Python portable listo en $destino"
    exit 0
}
Write-Host 'La descarga no trajo python.exe.'
exit 1
