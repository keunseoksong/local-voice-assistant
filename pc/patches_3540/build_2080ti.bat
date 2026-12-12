@echo off
cd /d D:\MichelVoiceBuild
if not exist logs mkdir logs
echo ==== [build] start %DATE% %TIME% ==== > logs\build.log
D:\MichelVoiceBuild\venv\Scripts\python.exe -m PyInstaller --noconfirm --clean --onedir --windowed ^
 --name MichelVoice ^
 --icon D:\MichelVoiceBuild\michel_voice.ico ^
 --distpath D:\MichelVoiceBuild\dist ^
 --workpath D:\MichelVoiceBuild\work ^
 --specpath D:\MichelVoiceBuild ^
 --paths D:\MichelVoiceBuild ^
 --collect-submodules soundcard ^
 --collect-submodules pycaw ^
 --collect-all comtypes ^
 --hidden-import numpy ^
 --hidden-import soundfile ^
 --hidden-import sounddevice ^
 D:\MichelVoiceBuild\michel_voice.py >> logs\build.log 2>&1
if errorlevel 1 (echo ==== [build] FAIL rc=%ERRORLEVEL% ==== >> logs\build.log & exit /b 1)
echo ==== [build] DONE ==== >> logs\build.log
