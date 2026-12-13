@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title Footage Sorter - Install
echo.
echo  ===  Footage Sorter installer (Windows 10/11)  ===
echo.

where winget >nul 2>nul
if errorlevel 1 (
  echo  winget was not found. Open Microsoft Store, update "App Installer", then run this again.
  pause & exit /b 1
)

echo  [1/5] Python 3.13 ...
set "PYEXE="
py -3.13 -c "import tkinter" >nul 2>nul && set "PYEXE=py -3.13"
if not defined PYEXE (
  winget install -e --id Python.Python.3.13 --scope user --silent --accept-source-agreements --accept-package-agreements
  if exist "%LOCALAPPDATA%\Programs\Python\Python313\python.exe" set PYEXE="%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
  if exist "%ProgramFiles%\Python313\python.exe" set PYEXE="%ProgramFiles%\Python313\python.exe"
)
if not defined PYEXE (
  echo  Could not find Python after installing. Restart the computer and run this again.
  pause & exit /b 1
)

echo  [2/5] FFmpeg and ExifTool ...
winget install -e --id Gyan.FFmpeg --silent --accept-source-agreements --accept-package-agreements >nul
winget install -e --id OliverBetz.ExifTool --silent --accept-source-agreements --accept-package-agreements >nul

echo  [3/5] App libraries ...
if not exist ".venv\Scripts\python.exe" %PYEXE% -m venv .venv
".venv\Scripts\python.exe" -m pip install --upgrade pip --quiet
".venv\Scripts\python.exe" -m pip install -r requirements.txt --quiet
if errorlevel 1 ( echo  Library install failed. Check the internet connection and run again. & pause & exit /b 1 )

where nvidia-smi >nul 2>nul
if not errorlevel 1 (
  echo        NVIDIA graphics card found - installing GPU support ...
  ".venv\Scripts\python.exe" -m pip uninstall -y onnxruntime --quiet
  ".venv\Scripts\python.exe" -m pip install "onnxruntime-gpu[cuda,cudnn]" --quiet
)

echo  [4/5] Face recognition model (one time download) ...
".venv\Scripts\python.exe" -m footage_sorter setup-models
if errorlevel 1 echo        Could not download now - it will be downloaded on the first sort.

echo  [5/5] Desktop shortcut ...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Desktop')+'\Footage Sorter.lnk'); $s.TargetPath='%CD%\.venv\Scripts\pythonw.exe'; $s.Arguments='-m footage_sorter'; $s.WorkingDirectory='%CD%'; $s.Description='Sort event footage by shoot time, scene and people'; $s.Save()"

echo.
".venv\Scripts\python.exe" -m footage_sorter info
echo.
echo  Done. Open "Footage Sorter" from your Desktop.
pause
