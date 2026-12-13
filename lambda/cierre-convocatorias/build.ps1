# Ejecutar después de crear .venv con Python 3.13. No despliega recursos AWS.
[CmdletBinding()]
param(
    [string]$Python = (Join-Path $PSScriptRoot '.venv\Scripts\python.exe')
)

$ErrorActionPreference = 'Stop'
$base = [System.IO.Path]::GetFullPath($PSScriptRoot)
$build = Join-Path $base 'build'
$zip = Join-Path $base 'lambda_cierre_convocatorias.zip'

& $Python -c "import sys, struct; sys.exit(0 if sys.version_info[:2] == (3, 13) and struct.calcsize('P') == 8 else 1)"
if ($LASTEXITCODE -ne 0) { throw 'Se requiere Python 3.13 de 64 bits' }
& $Python -m pip --version
if ($LASTEXITCODE -ne 0) { throw 'El intérprete debe tener pip instalado' }

# Validar los destinos antes de limpiar exclusivamente los artefactos del módulo.
foreach ($target in @($build, $zip)) {
    if ([System.IO.Path]::GetDirectoryName([System.IO.Path]::GetFullPath($target)) -ne $base) {
        throw 'Destino de salida fuera del módulo'
    }
    if (Test-Path -LiteralPath $target) {
        $item = Get-Item -LiteralPath $target -Force
        if ($item.Attributes -band [System.IO.FileAttributes]::ReparsePoint) {
            throw 'No se limpian destinos que sean enlaces'
        }
    }
}
if (Test-Path -LiteralPath $build) { Remove-Item -LiteralPath $build -Recurse -Force }
if (Test-Path -LiteralPath $zip) { Remove-Item -LiteralPath $zip -Force }
New-Item -ItemType Directory -Path $build | Out-Null

# Wheels para Linux x86_64/Python 3.13; pg8000 y sus dependencias son Python puro.
& $Python -m pip install --require-hashes --only-binary=:all: --platform manylinux2014_x86_64 --implementation cp --python-version 3.13 --no-compile --no-cache-dir --disable-pip-version-check -r (Join-Path $base 'requirements.txt') --target $build
if ($LASTEXITCODE -ne 0) { throw 'Falló la instalación verificada de dependencias' }
Copy-Item -LiteralPath (Join-Path $base 'lambda_function.py') -Destination $build

# Bundle público de Amazon RDS. Si AWS cambia el archivo, revisar y actualizar
# esta huella mediante un cambio versionado; nunca omitir la verificación.
$ca = Join-Path $build 'global-bundle.pem'
$expectedCaHash = '90A6F1A7978A1B1B096DCA6C57511CA48D3B8CF052F8E704BAF358F34EA2F21B'
Invoke-WebRequest -UseBasicParsing -Uri 'https://truststore.pki.rds.amazonaws.com/global/global-bundle.pem' -OutFile $ca
if ((Get-FileHash -LiteralPath $ca -Algorithm SHA256).Hash -ne $expectedCaHash) {
    throw 'Cambió el bundle de RDS: verificar su procedencia y actualizar la huella antes de empaquetar'
}

Compress-Archive -Path (Join-Path $build '*') -DestinationPath $zip -Force
Write-Host "ZIP listo (no desplegado): $zip"
