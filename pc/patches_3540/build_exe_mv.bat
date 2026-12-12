@echo off
setlocal
cd /d "%~dp0"
if not exist logs mkdir logs
if not exist build mkdir build
echo ==== [build] start %DATE% %TIME% (onedir windowed) ==== > logs\build_mv.log
echo CWD=%CD% >> logs\build_mv.log
"%~dp0overlay\.venv\Scripts\python.exe" -m PyInstaller --noconfirm --clean --onedir --windowed ^
 --name MichelVoice ^
 --icon "%~dp0assets\michel_voice.ico" ^
 --distpath "%~dp0build\dist_mv" ^
 --workpath "%~dp0build\work_mv" ^
 --specpath "%~dp0build" ^
 --paths "%CD%" ^
 --paths "%CD%\core" ^
 --paths "%CD%\overlay\source" ^
 --collect-submodules soundcard ^
 --collect-submodules pycaw ^
 --collect-all comtypes ^
 --hidden-import numpy ^
 --hidden-import soundfile ^
 --hidden-import sounddevice ^
 "%~dp0michel_voice.py" >> logs\build_mv.log 2>&1
if errorlevel 1 (echo ==== [build] FAIL rc=%ERRORLEVEL% ==== >> logs\build_mv.log & exit /b 1)
echo ---- [deploy] copy to root ---- >> logs\build_mv.log
robocopy "%~dp0build\dist_mv\MichelVoice\_internal" "%~dp0_internal" /E /NFL /NDL /NJH /NJS /NP >> logs\build_mv.log 2>&1
copy /Y "%~dp0build\dist_mv\MichelVoice\MichelVoice.exe" "%~dp0MichelVoice.exe" >> logs\build_mv.log 2>&1
echo ==== [build] DONE rc=%ERRORLEVEL% ==== >> logs\build_mv.log
