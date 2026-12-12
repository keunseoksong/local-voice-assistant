package com.michel.voice;

import android.Manifest;
import android.annotation.SuppressLint;
import android.app.AlertDialog;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.os.Build;
import android.os.Bundle;
import android.text.InputType;
import android.view.View;
import android.view.WindowManager;
import android.webkit.PermissionRequest;
import android.webkit.WebChromeClient;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.TextView;
import android.widget.Toast;

import java.util.ArrayList;
import java.util.List;

public class MainActivity extends android.app.Activity {

    private static final String PREFS = "michel";
    private static final String KEY_URL = "url";
    private static final String KEY_TOKEN = "token";
    private static final String DEFAULT_URL = "https://<FUNNEL_HOST>/voice/";
    private static final String DEFAULT_TOKEN = BuildInfo.DEFAULT_TOKEN;
    private static final int REQ_AUDIO = 1001;

    private WebView web;

    @SuppressLint("SetJavaScriptEnabled")
    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);

        // 화면이 꺼지지 않게(녹음·대화 중)
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);

        FrameLayout root = new FrameLayout(this);
        web = new WebView(this);
        root.addView(web, new FrameLayout.LayoutParams(-1, -1));
        setContentView(root);

        // ---- WebView 설정 ----
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setDatabaseEnabled(true);
        s.setMediaPlaybackRequiresUserGesture(false);
        s.setAllowFileAccess(false);
        s.setJavaScriptCanOpenWindowsAutomatically(false);
        if (Build.VERSION.SDK_INT >= 21) {
            s.setMixedContentMode(WebSettings.MIXED_CONTENT_ALWAYS_ALLOW);
        }
        s.setUserAgentString(s.getUserAgentString() + " MichelVoiceApp/1.0");
        // 항상 네트워크에서 최신 파일을 받는다(SW·HTTP 캐시로 옛 페이지가 물리는 문제 방지)
        s.setCacheMode(WebSettings.LOAD_NO_CACHE);
        web.setWebViewClient(new WebViewClient());
        web.setWebChromeClient(new WebChromeClient() {
            @Override
            public void onPermissionRequest(final PermissionRequest request) {
                runOnUiThread(new Runnable() {
                    @Override
                    public void run() {
                        request.grant(request.getResources());  // 마이크 허용
                    }
                });
            }
        });

        // ---- 웹 UI의 ⚙ 버튼 → 앱 설정 (JS 브리지) ----
        web.addJavascriptInterface(new Object() {
            @android.webkit.JavascriptInterface
            public void openSettings() {
                runOnUiThread(new Runnable() {
                    @Override public void run() { showSettings(); }
                });
            }

            @android.webkit.JavascriptInterface
            public void reload() {
                runOnUiThread(new Runnable() {
                    @Override public void run() { load(); }
                });
            }
        }, "MichelApp");

        askAudioPermissionThenLoad();

        // 토큰이 없으면 첫 실행에서 설정창을 바로 띄운다(APK에 토큰을 넣지 않는 정책)
        if (serverToken() == null || serverToken().trim().length() == 0) {
            web.postDelayed(new Runnable() {
                @Override public void run() { showSettings(); }
            }, 1200);
        }
    }

    private String serverUrl() {
        SharedPreferences p = getSharedPreferences(PREFS, MODE_PRIVATE);
        return p.getString(KEY_URL, DEFAULT_URL);
    }

    private String serverToken() {
        SharedPreferences p = getSharedPreferences(PREFS, MODE_PRIVATE);
        return p.getString(KEY_TOKEN, DEFAULT_TOKEN);
    }

    private void load() {
        String u = serverUrl();
        String tk = serverToken();
        // 토큰은 해시(#k=)로 붙인다 — 서버 로그·리퍼러에 남지 않게
        if (tk != null && tk.length() > 0 && u.indexOf("#k=") < 0) {
            u = u + "#k=" + tk;
        }
        web.loadUrl(u);
    }

    private void askAudioPermissionThenLoad() {
        if (Build.VERSION.SDK_INT >= 23 &&
                checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{Manifest.permission.RECORD_AUDIO}, REQ_AUDIO);
        } else {
            load();
        }
    }

    @Override
    public void onRequestPermissionsResult(int req, String[] perms, int[] res) {
        super.onRequestPermissionsResult(req, perms, res);
        if (req == REQ_AUDIO) {
            boolean ok = res.length > 0 && res[0] == PackageManager.PERMISSION_GRANTED;
            if (!ok) Toast.makeText(this, "마이크 권한이 없으면 대화를 할 수 없어", Toast.LENGTH_LONG).show();
            load();
        }
    }

    private void showSettings() {
        android.widget.LinearLayout box = new android.widget.LinearLayout(this);
        box.setOrientation(android.widget.LinearLayout.VERTICAL);
        int pad = (int) (16 * getResources().getDisplayMetrics().density);
        box.setPadding(pad, pad, pad, 0);

        final EditText input = new EditText(this);
        input.setInputType(InputType.TYPE_TEXT_VARIATION_URI);
        input.setHint("서버 주소");
        input.setText(serverUrl());
        box.addView(input);

        final EditText tkIn = new EditText(this);
        tkIn.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
        tkIn.setHint("토큰 (k=)");
        tkIn.setText(serverToken());
        box.addView(tkIn);

        new AlertDialog.Builder(this)
                .setTitle("서버 설정")
                .setMessage("집(LAN)  http://<LAN_BC250>:8790/voice/\n" +
                            "테일넷     http://<BC250>:8790/voice/\n" +
                            "외부        https://<FUNNEL_HOST>/voice/\n\n" +
                            "토큰은 서버의 token.txt 값(대개 그대로 두면 됨)")
                .setView(box)
                .setPositiveButton("저장", new android.content.DialogInterface.OnClickListener() {
                    @Override public void onClick(android.content.DialogInterface d, int w) {
                        String u = input.getText().toString().trim();
                        if (!u.startsWith("http")) u = "https://" + u;
                        int cut = u.indexOf('#');
                        if (cut >= 0) u = u.substring(0, cut);   // 붙여넣은 해시는 제거(우리가 붙인다)
                        if (!u.endsWith("/")) u = u + "/";
                        String tk = tkIn.getText().toString().trim();
                        getSharedPreferences(PREFS, MODE_PRIVATE).edit()
                                .putString(KEY_URL, u).putString(KEY_TOKEN, tk).apply();
                        load();
                    }
                })
                .setNeutralButton("새로고침", new android.content.DialogInterface.OnClickListener() {
                    @Override public void onClick(android.content.DialogInterface d, int w) {
                        load();
                    }
                })
                .setNegativeButton("취소", null)
                .show();
    }

    @Override
    public void onBackPressed() {
        if (web != null && web.canGoBack()) {
            web.goBack();
            return;
        }
        new AlertDialog.Builder(this)
                .setMessage("앱을 종료할까?")
                .setPositiveButton("종료", new android.content.DialogInterface.OnClickListener() {
                    @Override public void onClick(android.content.DialogInterface d, int w) { finish(); }
                })
                .setNegativeButton("취소", null)
                .show();
    }

    @Override
    protected void onDestroy() {
        if (web != null) {
            web.stopLoading();
            web.destroy();
        }
        super.onDestroy();
    }
}
