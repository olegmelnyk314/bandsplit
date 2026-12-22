# Збирає dist\BandSplit.exe (один файл, без консолі).
# Запуск:  powershell -ExecutionPolicy Bypass -File build_exe.ps1 [-Dist інша_папка]
#          (-Dist — якщо dist\BandSplit.exe зараз запущено й файл зайнятий)
param([string]$Dist = "dist")
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if (-not (Test-Path ".venv\Scripts\python.exe")) {
    Write-Host "Створюю .venv ..."
    py -3.13 -m venv .venv
    & .venv\Scripts\python.exe -m pip install --upgrade pip
}
& .venv\Scripts\python.exe -m pip install -r requirements-dev.txt --quiet
if ($LASTEXITCODE -ne 0) { throw "Не вдалося встановити залежності збірки" }

if (-not (Test-Path "assets\bandsplit.ico")) { & .venv\Scripts\python.exe tools\make_icon.py }

& .venv\Scripts\python.exe -m unittest tests.test_host tests.test_features
if ($LASTEXITCODE -ne 0) { throw "Тести не пройшли" }

# код рушія — без __pycache__
$engineSrc = "build\engine_src"
if (Test-Path $engineSrc) { Remove-Item $engineSrc -Recurse -Force }
New-Item -ItemType Directory -Force $engineSrc | Out-Null
Copy-Item "src\bandsplit_engine\*.py" $engineSrc
Copy-Item "src\bandsplit_engine\weights" $engineSrc -Recurse

$version = (& .venv\Scripts\python.exe -c "import sys; sys.path.insert(0, 'src'); import bandsplit; print(bandsplit.__version__)").Trim()
& .venv\Scripts\python.exe tools\version_info.py | Out-Null
# мітка збірки всередині exe: за нею нова копія впізнає «чужі» розпаковані файли (див. tools\entry.py)
[IO.File]::WriteAllText("$PSScriptRoot\build\bandsplit_build.txt", $version)

& .venv\Scripts\python.exe -m PyInstaller --noconfirm --clean --onefile --windowed `
    --name BandSplit `
    --icon "$PSScriptRoot\assets\bandsplit.ico" `
    --version-file "$PSScriptRoot\build\version_info.txt" `
    --noupx `
    --paths "$PSScriptRoot\src" `
    --add-data "$PSScriptRoot\src\bandsplit\ui;bandsplit\ui" `
    --add-data "$PSScriptRoot\src\bandsplit\runtime_requirements.txt;bandsplit" `
    --add-data "$PSScriptRoot\build\engine_src;engine\bandsplit_engine" `
    --add-data "$PSScriptRoot\build\bandsplit_build.txt;." `
    --exclude-module bandsplit_engine `
    --exclude-module tkinter `
    --distpath $Dist --workpath build --specpath build `
    tools\entry.py
if ($LASTEXITCODE -ne 0) { throw "PyInstaller завершився з помилкою" }

$exe = Get-Item "$Dist\BandSplit.exe"
Write-Host ("Готово: {0} ({1:N1} МБ), версія {2}" -f $exe.FullName, ($exe.Length / 1MB), $version)
