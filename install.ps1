# =============================================================================
#  Private-assist-Jarvis · instalador para Windows (PowerShell)
#
#  Uso (desde la carpeta del proyecto):
#     powershell -ExecutionPolicy Bypass -File install.ps1
#  Opciones:  -NoModel   (no descarga el modelo de Ollama)
#             -Check     (solo comprueba requisitos)
#
#  Instala lo que falte con winget (Python 3.12 y Ollama), crea el entorno
#  virtual, instala dependencias, descarga el modelo y crea accesos directos
#  en el Escritorio y en el menú Inicio.
# =============================================================================
param(
    [switch]$NoModel,
    [switch]$Check
)
$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot
$Model = if ($env:JARVIS_OLLAMA_MODEL) { $env:JARVIS_OLLAMA_MODEL } else { "qwen2.5:3b" }

function Ok($m)   { Write-Host "  [OK] $m" -ForegroundColor Green }
function Warn($m) { Write-Host "  [!]  $m" -ForegroundColor Yellow }
function Fail($m) { Write-Host "  [X]  $m" -ForegroundColor Red; exit 1 }
function Refresh-Path {
    $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" +
                [Environment]::GetEnvironmentVariable("Path", "User")
}
function Find-Python {
    foreach ($v in "3.12", "3.11", "3.10") {
        try {
            $exe = & py "-$v" -c "import sys; print(sys.executable)" 2>$null
            if ($LASTEXITCODE -eq 0 -and $exe) { return $exe.Trim() }
        } catch { }
    }
    try {
        $ok = & python -c "import sys; print(sys.executable if (3,10)<=sys.version_info[:2]<=(3,13) else '')" 2>$null
        if ($LASTEXITCODE -eq 0 -and $ok) { return $ok.Trim() }
    } catch { }
    return $null
}
$HasWinget = [bool](Get-Command winget -ErrorAction SilentlyContinue)

Write-Host ""
Write-Host "  =============================================="
Write-Host "    Private-assist-Jarvis · Instalador (Windows)"
Write-Host "  =============================================="

# 1. Python
$Py = Find-Python
if (-not $Py -and -not $Check -and $HasWinget) {
    Write-Host "  -> Instalando Python 3.12 con winget..."
    winget install -e --id Python.Python.3.12 --accept-source-agreements --accept-package-agreements --silent | Out-Null
    Refresh-Path
    $Py = Find-Python
}
if (-not $Py) { Fail "Necesitas Python 3.10-3.12: https://www.python.org/downloads/windows/ (marca 'Add python.exe to PATH')" }
Ok "Python: $Py"

# 2. Ollama
if (-not (Get-Command ollama -ErrorAction SilentlyContinue) -and -not $Check -and $HasWinget) {
    Write-Host "  -> Instalando Ollama con winget..."
    winget install -e --id Ollama.Ollama --accept-source-agreements --accept-package-agreements --silent | Out-Null
    Refresh-Path
}
if (Get-Command ollama -ErrorAction SilentlyContinue) { Ok "Ollama instalado" }
else { Warn "Ollama no está instalado: https://ollama.com/download" }

if ($Check) { Write-Host "`n  Comprobación terminada (no se ha instalado nada)."; exit 0 }

# 3. Entorno virtual + dependencias
if (-not (Test-Path ".venv\Scripts\python.exe")) {
    Write-Host "  -> Creando entorno virtual .venv"
    & $Py -m venv .venv
    if ($LASTEXITCODE -ne 0) { Fail "No se pudo crear el entorno virtual." }
}
$VPy = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
& $VPy -m pip install --upgrade pip wheel -q
Write-Host "  -> Instalando dependencias (la primera vez tarda varios minutos)..."
& $VPy -m pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) { Fail "Falló la instalación de dependencias. Revisa el mensaje de arriba." }
New-Item -ItemType File -Force ".venv\.deps_installed" | Out-Null
Ok "Dependencias instaladas"

# 4. Modelo de IA local
if (-not $NoModel -and (Get-Command ollama -ErrorAction SilentlyContinue)) {
    Write-Host "  -> Descargando el modelo $Model (~2 GB, solo la primera vez)"
    & ollama pull $Model
    if ($LASTEXITCODE -ne 0) { Warn "No se pudo descargar el modelo; JARVIS lo intentará al arrancar" }
}

# 5. Lanzador + accesos directos (Escritorio y menú Inicio)
$Launcher = Join-Path $PSScriptRoot "Iniciar JARVIS.bat"
Set-Content -Path $Launcher -Encoding ASCII -Value "@echo off`r`ncd /d `"%~dp0`"`r`nstart `"`" `".venv\Scripts\pythonw.exe`" jarvis.py"
$Icon = Join-Path $PSScriptRoot "assets\jarvis.ico"
$Shell = New-Object -ComObject WScript.Shell
foreach ($dir in @([Environment]::GetFolderPath("Desktop"), (Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs"))) {
    $lnk = $Shell.CreateShortcut((Join-Path $dir "JARVIS.lnk"))
    $lnk.TargetPath = $Launcher
    $lnk.WorkingDirectory = $PSScriptRoot
    $lnk.IconLocation = $Icon
    $lnk.WindowStyle = 7
    $lnk.Save()
}
Ok "Accesos directos creados en el Escritorio y en el menú Inicio"

Write-Host ""
Ok "Instalación completa. Abre JARVIS desde el Escritorio o escribe 'JARVIS' en Inicio."
