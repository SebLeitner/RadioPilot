$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (!(Test-Path $python)) {
    $ready = $false
    foreach ($candidate in @('py -3.12','py -3.13','py -3.11','py -3','python','python3')) {
        $parts = $candidate.Split(' ')
        if (!(Get-Command $parts[0] -ErrorAction SilentlyContinue)) { continue }
        $argList = @($parts | Select-Object -Skip 1)
        & $parts[0] @argList -c "import sys,tkinter;sys.exit(not (sys.maxsize>2**32 and sys.version_info>=(3,11)))" 2>$null
        if ($LASTEXITCODE -eq 0) {
            & $parts[0] @argList -m venv .venv
            if ($LASTEXITCODE -eq 0) { $ready=$true; break }
        }
    }
    if (!$ready) { throw 'Python 3.12 x64 mit Tcl/Tk installieren, dann Setup wiederholen.' }
}
& $python -m pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) { throw 'Installation fehlgeschlagen.' }
& $python -c "import aiohttp, tkinter, pystray, PIL, importlib.util; assert importlib.util.find_spec('SimConnect')"
if ($LASTEXITCODE -ne 0) { throw 'Python-Umgebung pruefen.' }
Write-Host 'RadioPilot ist bereit. start.bat oder demo.bat verwenden.'
