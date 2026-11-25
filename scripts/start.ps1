# Start the demo on Windows. Extra arguments go to run.py (--dev, --check).
Set-Location (Join-Path $PSScriptRoot "..")
python run.py @args; exit $LASTEXITCODE
