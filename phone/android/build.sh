#!/bin/bash
# 음성 앱 — Gradle 없이 빌드 (aapt2 → javac → d8 → zipalign → apksigner)
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
JAVA_HOME="${JAVA_HOME:-$HOME/tools/jdk-17.0.21.1+2}"
SDK="${ANDROID_SDK_ROOT:-$HOME/android-sdk}"
BT="$SDK/build-tools/34.0.0"
PLATFORM="$SDK/platforms/android-34/android.jar"
OUT="$ROOT/build"
KS="$ROOT/keystore.jks"
KS_PASS="michelvoice"
APP="$ROOT/app/src/main"

export JAVA_HOME
export PATH="$JAVA_HOME/bin:$PATH"

[ -x "$BT/aapt2" ] || { echo "build-tools 없음: $BT"; exit 1; }
[ -f "$PLATFORM" ] || { echo "platform 없음: $PLATFORM"; exit 1; }

rm -rf "$OUT"
mkdir -p "$OUT/gen" "$OUT/classes" "$OUT/dex"

echo "[1/6] 리소스 컴파일"
"$BT/aapt2" compile --dir "$APP/res" -o "$OUT/res.zip"

echo "[2/6] 링크 (manifest + R.java)"
"$BT/aapt2" link \
  -o "$OUT/base.apk" \
  -I "$PLATFORM" \
  --manifest "$APP/AndroidManifest.xml" \
  -R "$OUT/res.zip" \
  --java "$OUT/gen" \
  --min-sdk-version 26 --target-sdk-version 34 \
  --version-code 6 --version-name 1.7 \
  --auto-add-overlay

echo "[2.5] BuildInfo.java (토큰 내장)"
TOKEN_FILE="$HOME/.hermes/scripts/voice_pwa/token.txt"
TOKEN=""   # 보안: APK에 토큰을 넣지 않는다(사용자가 앱에서 직접 입력)
cat > "$APP/java/com/michel/voice/BuildInfo.java" <<EOF
package com.michel.voice;

/** build.sh 자동 생성 파일 (APK 배포 시 토큰 포함 주의) */
public final class BuildInfo {
    public static final String DEFAULT_TOKEN = "$TOKEN";
    private BuildInfo() {}
}
EOF

echo "[3/6] javac"
find "$APP/java" "$OUT/gen" -name '*.java' > "$OUT/sources.txt"
javac -nowarn -source 8 -target 8 -bootclasspath "$PLATFORM" -classpath "$PLATFORM" \
      -d "$OUT/classes" @"$OUT/sources.txt" 2>&1 | grep -v "bootstrap class path" || true

echo "[4/6] d8 (dex)"
find "$OUT/classes" -name '*.class' | sed 's/^/--/' > "$OUT/classes.txt"
# d8 는 인자로 파일 목록을 받는다
find "$OUT/classes" -name '*.class' -print0 | xargs -0 "$BT/d8" --lib "$PLATFORM" --min-api 26 --output "$OUT/dex"

echo "[5/6] 패키징"
cp "$OUT/base.apk" "$OUT/unaligned.apk"
( cd "$OUT" && zip -q -j unaligned.apk dex/classes.dex )
"$BT/zipalign" -f 4 "$OUT/unaligned.apk" "$OUT/aligned.apk"

echo "[6/6] 서명"
if [ ! -f "$KS" ]; then
  keytool -genkeypair -keystore "$KS" -alias michel -keyalg RSA -keysize 2048 \
    -validity 10000 -storepass "$KS_PASS" -keypass "$KS_PASS" \
    -dname "CN=Michel Voice, OU=Home, O=Michel, L=Yancheng, C=CN"
fi
"$BT/apksigner" sign --ks "$KS" --ks-pass "pass:$KS_PASS" --key-pass "pass:$KS_PASS" \
  --out "$ROOT/michel-voice.apk" "$OUT/aligned.apk"
"$BT/apksigner" verify --print-certs "$ROOT/michel-voice.apk" | head -4

# ---- 배포 폴더에 버전 파일명으로 복사(+ 간단 페이지) ----
VER=$(grep -o 'android:versionName="[^"]*"' "$APP/AndroidManifest.xml" | head -1 | sed 's/.*="//; s/"//')
DIST="$HOME/.hermes/scripts/voice_pwa/static/apk"
mkdir -p "$DIST"
cp "$ROOT/michel-voice.apk" "$DIST/michel-voice-$VER.apk"
cp "$ROOT/michel-voice.apk" "$DIST/michel-voice.apk"
cat > "$DIST/index.html" <<EOF
<!doctype html><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>음성 앱</title>
<style>
 body{background:#0f1013;color:#e8e8ee;font-family:system-ui,-apple-system,sans-serif;
      display:flex;flex-direction:column;align-items:center;justify-content:center;
      height:100vh;margin:0;gap:18px}
 a{display:block;background:linear-gradient(135deg,#8f6fe0,#e066a8);color:#fff;
   text-decoration:none;padding:18px 28px;border-radius:16px;font-size:18px;font-weight:700}
 .v{color:#8a8a99;font-size:13px}
</style>
<a href="michel-voice-$VER.apk">음성 앱 내려받기 (v$VER)</a>
<div class="v">설치 후 마이크 권한 허용 → 헤더 ⚙ 에서 서버·토큰 확인</div>
EOF
echo "배포: $DIST/michel-voice-$VER.apk"

ls -lh "$ROOT/michel-voice.apk"
echo "완료: $ROOT/michel-voice.apk"
