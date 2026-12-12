@echo off
cd /d D:\MichelVoiceBuild
if not exist logs mkdir logs
echo ==== [build v3] start %DATE% %TIME% ==== > logs\build3.log
D:\MichelVoiceBuild\venv\Scripts\python.exe -m PyInstaller --noconfirm --clean --onedir --windowed ^
 --name MichelVoice ^
 --icon D:\MichelVoiceBuild\michel_voice.ico ^
 --distpath D:\MichelVoiceBuild\dist3 ^
 --workpath D:\MichelVoiceBuild\work3 ^
 --specpath D:\MichelVoiceBuild ^
 --paths D:\MichelVoiceBuild ^
 --collect-submodules soundcard ^
 --collect-submodules pycaw ^
 --collect-all comtypes ^
 --hidden-import numpy ^
 --hidden-import soundfile ^
 --hidden-import sounddevice ^
 --hidden-import psutil ^
 --hidden-import pypdf ^
 --hidden-import docx ^
 --hidden-import wave ^
 --hidden-import py_compile ^
 --hidden-import msvcrt ^
 --hidden-import winreg ^
 --hidden-import xml ^
 --hidden-import http ^
 --hidden-import urllib ^
 --hidden-import zipfile ^
 --hidden-import ctypes ^
 --hidden-import queue ^
 --hidden-import tempfile ^
 --hidden-import shutil ^
 --hidden-import socket ^
 --hidden-import string ^
 --hidden-import base64 ^
 --hidden-import argparse ^
 --hidden-import hashlib ^
 --hidden-import importlib ^
 --hidden-import io ^
 --hidden-import math ^
 --hidden-import datetime ^
 --hidden-import threading ^
 D:\MichelVoiceBuild\michel_voice.py >> logs\build3.log 2>&1
if errorlevel 1 (echo ==== [build v3] FAIL rc=%ERRORLEVEL% ==== >> logs\build3.log & exit /b 1)
echo ==== [build v3] DONE ==== >> logs\build3.log
