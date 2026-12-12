@echo off
cd /d D:\TTS_STT_Server
set PY="H:\AI_Models\TTS_STT_Server_backup\BUILD TOOL\python\Scripts\python.exe"
%PY% -m PyInstaller --noconfirm --onedir --windowed --name VoiceServer ^
 --icon "D:\TTS_STT_Server\tray_icon.ico" ^
 --distpath "D:\TTS_STT_Server\build\dist" ^
 --workpath "D:\TTS_STT_Server\build\work" ^
 --specpath "D:\TTS_STT_Server\build" ^
 --paths "D:\TTS_STT_Server\source" ^
 --collect-all faster_qwen3_tts ^
 --collect-all faster_whisper ^
 --collect-submodules ctranslate2 ^
 --collect-submodules pystray ^
 --hidden-import transformers --hidden-import tokenizers ^
 --hidden-import safetensors --hidden-import huggingface_hub ^
 --hidden-import soundfile --hidden-import soundcard ^
 "D:\TTS_STT_Server\source\voice_server.py" > "D:\TTS_STT_Server\logs\build_now.log" 2>&1
echo BUILD_RC=%ERRORLEVEL% >> "D:\TTS_STT_Server\logs\build_now.log"
