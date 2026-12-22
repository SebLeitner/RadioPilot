$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
& (Join-Path $PSScriptRoot 'setup.ps1')
$python = '.\.venv\Scripts\python.exe'
& $python -m pip install 'pyinstaller>=6.15,<7'
if ($LASTEXITCODE -ne 0) { throw 'PyInstaller fehlt.' }
& $python -m unittest discover -s tests -v
if ($LASTEXITCODE -ne 0) { throw 'Tests fehlgeschlagen.' }
& $python -m PyInstaller --clean --noconfirm RadioPilot.spec
if ($LASTEXITCODE -ne 0) { throw 'Build fehlgeschlagen.' }
Write-Host 'Fertig: dist\RadioPilot.exe'
