import os, shutil, sys
base = r"D:\MichelVoiceBuild"
src = os.path.join(base, "dist3", "MichelVoice")
out = os.path.join(base, "MichelVoice_v3")
for p in (out + ".zip",):
    try:
        os.remove(p)
    except OSError:
        pass
dst = shutil.make_archive(out, "zip", src)
print("ZIP", dst, os.path.getsize(dst))
