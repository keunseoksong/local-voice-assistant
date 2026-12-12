@echo off
cd /d "%~dp0"
if not exist build_l mkdir build_l
echo ==== [light] start %DATE% %TIME% ==== > logs\build_l.log
.venv\Scripts\python.exe -m PyInstaller --noconfirm --clean --onedir --windowed ^
 --name MichelVoice ^
 --icon assets\michel_voice.ico ^
 --distpath build_l\dist ^
 --workpath build_l\work ^
 --specpath build_l ^
 --paths "%CD%" ^
 --paths "%CD%\core" ^
 --paths "%CD%\overlay\source" ^
 --paths "%CD%\src" ^
 --exclude-module torch ^
 --exclude-module torchaudio ^
 --exclude-module torchvision ^
 --exclude-module nvidia ^
 --exclude-module triton ^
 --collect-all speech_to_speech ^
 --collect-all transformers ^
 --collect-submodules tokenizers ^
 --collect-submodules pycaw ^
 --collect-all comtypes ^
 --collect-all soundcard ^
 --collect-all sounddevice ^
 --collect-all soundfile ^
 --collect-all nltk ^
 --hidden-import wave ^
 --hidden-import py_compile ^
 --hidden-import msvcrt ^
 --hidden-import winreg ^
 --hidden-import xml ^
 --hidden-import http ^
 --hidden-import urllib ^
 --hidden-import zipfile ^
 --hidden-import psutil ^
 --hidden-import pypdf ^
 --hidden-import docx ^
 --hidden-import yaml ^
 --hidden-import speech_to_speech._torch_shim ^
 michel_voice.py >> logs\build_l.log 2>&1
if errorlevel 1 (echo ==== [light] FAIL rc=%ERRORLEVEL% ==== >> logs\build_l.log & exit /b 1)
echo ==== [light] DONE ==== >> logs\build_l.log
