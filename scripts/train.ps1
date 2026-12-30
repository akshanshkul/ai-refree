# Trains the table finder on your labels:  powershell -ExecutionPolicy Bypass -File scripts\train.ps1
# The first time it downloads about 5 GB of training software.
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)
if (-not (Test-Path .venv\Scripts\python.exe)) { throw "Run scripts\setup.ps1 first." }
if (-not (Test-Path .venv-train\ready)) {
    if (Test-Path .venv-train) { Remove-Item -Recurse -Force .venv-train }
    & .venv\Scripts\python.exe -m venv .venv-train
    # The normal Windows package cannot use an NVIDIA card, this one can.
    & .venv-train\Scripts\python.exe -m pip install torch==2.16.0 torchvision==0.29.2 --index-url https://download.pytorch.org/whl/cu132
    if ($LASTEXITCODE -ne 0) { throw "Installing PyTorch failed. See the message above." }
    & .venv-train\Scripts\python.exe -m pip install -r training\requirements.txt
    if ($LASTEXITCODE -ne 0) { throw "Installing the packages failed. See the message above." }
    New-Item .venv-train\ready -ItemType File | Out-Null
}
$env:YOLO_CONFIG_DIR = "$PWD\.venv-train"
& .venv-train\Scripts\python.exe training\train_table.py @args
exit $LASTEXITCODE
