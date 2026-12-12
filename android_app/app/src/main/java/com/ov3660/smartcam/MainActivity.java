package com.ov3660.smartcam;

import android.Manifest;
import android.annotation.SuppressLint;
import android.app.Activity;
import android.content.ClipData;
import android.content.ContentValues;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.graphics.Insets;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.provider.MediaStore;
import android.view.View;
import android.view.WindowInsets;
import android.webkit.CookieManager;
import android.webkit.JavascriptInterface;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import android.window.OnBackInvokedDispatcher;

import org.json.JSONObject;

import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public class MainActivity extends Activity {
    private static final String PREFS = "ov3660_smartcam_prefs";
    private static final String KEY_TOKEN = "token";
    private static final String KEY_LAN_URL = "lan_url";
    private static final String KEY_REMOTE_URL = "remote_url";
    private static final String KEY_ACTIVE_URL = "active_url";
    private static final String DEMO_URL = "file:///android_asset/demo/index.html";
    private static final int REQ_FILE_CHOOSER = 1001;
    private static final int REQ_NOTIF_PERM = 1002;

    private final ExecutorService bg = Executors.newSingleThreadExecutor();
    private final Handler main = new Handler(Looper.getMainLooper());

    private SharedPreferences prefs;
    private WebView webView;
    private ScrollView setupScroll;
    private LinearLayout errorPanel;
    private EditText inputToken, inputLanUrl, inputRemoteUrl;
    private TextView setupStatus, errorDetail;
    private Button btnDiscover, btnConnectLan, btnConnectRemote, btnDemo;

    private volatile String activeBaseUrl = "";
    private volatile boolean inDemoMode = false;
    private ValueCallback<Uri[]> fileCallback;
    private Uri pendingCameraUri;

    @SuppressLint("SetJavaScriptEnabled")
    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        setContentView(R.layout.activity_main);
        applyEdgeToEdgeInsets();
        prefs = getSharedPreferences(PREFS, MODE_PRIVATE);

        webView = findViewById(R.id.web_view);
        setupScroll = findViewById(R.id.setup_scroll);
        errorPanel = findViewById(R.id.error_panel);
        inputToken = findViewById(R.id.input_token);
        inputLanUrl = findViewById(R.id.input_lan_url);
        inputRemoteUrl = findViewById(R.id.input_remote_url);
        setupStatus = findViewById(R.id.setup_status);
        errorDetail = findViewById(R.id.error_detail);
        btnDiscover = findViewById(R.id.btn_discover);
        btnConnectLan = findViewById(R.id.btn_connect_lan);
        btnConnectRemote = findViewById(R.id.btn_connect_remote);
        btnDemo = findViewById(R.id.btn_demo);

        inputToken.setText(prefs.getString(KEY_TOKEN, ""));
        inputLanUrl.setText(prefs.getString(KEY_LAN_URL, ""));
        inputRemoteUrl.setText(prefs.getString(KEY_REMOTE_URL, ""));

        setupWebView();
        registerModernBackHandler();

        btnDiscover.setOnClickListener(v -> runDiscovery(false));
        btnConnectLan.setOnClickListener(v -> connectWithUrl(inputLanUrl.getText().toString(), true));
        btnConnectRemote.setOnClickListener(v -> connectWithUrl(inputRemoteUrl.getText().toString(), false));
        btnDemo.setOnClickListener(v -> openDemoMode());

        findViewById(R.id.btn_error_discover).setOnClickListener(v -> runDiscovery(true));
        findViewById(R.id.btn_error_retry).setOnClickListener(v -> {
            if (!activeBaseUrl.isEmpty()) loadMobileWeb(activeBaseUrl);
            else showSetup("");
        });
        findViewById(R.id.btn_error_setup).setOnClickListener(v -> showSetup(""));

        String savedActive = prefs.getString(KEY_ACTIVE_URL, "");
        String savedToken = prefs.getString(KEY_TOKEN, "");
        if (!savedActive.isEmpty() && savedToken.length() >= 16) {
            loadMobileWeb(savedActive);
        } else {
            showSetup("");
        }
    }

    private void applyEdgeToEdgeInsets() {
        View root = findViewById(R.id.root_container);
        if (root == null) return;
        root.setOnApplyWindowInsetsListener((v, insets) -> {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                Insets bars = insets.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.ime());
                v.setPadding(bars.left, bars.top, bars.right, bars.bottom);
            } else {
                v.setPadding(
                        insets.getSystemWindowInsetLeft(),
                        insets.getSystemWindowInsetTop(),
                        insets.getSystemWindowInsetRight(),
                        insets.getSystemWindowInsetBottom()
                );
            }
            return insets;
        });
    }

    private void registerModernBackHandler() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            getOnBackInvokedDispatcher().registerOnBackInvokedCallback(
                    OnBackInvokedDispatcher.PRIORITY_DEFAULT,
                    this::handleBackAction
            );
        }
    }

    private void handleBackAction() {
        if (webView.getVisibility() == View.VISIBLE) {
            webView.evaluateJavascript("(window.__ovBack && window.__ovBack()) ? 'handled' : 'exit'", value -> {
                if (!"\"handled\"".equals(value)) {
                    if (inDemoMode) {
                        showSetup("");
                    } else {
                        finish();
                    }
                }
            });
            return;
        }
        finish();
    }

    @SuppressLint("SetJavaScriptEnabled")
    private void setupWebView() {
        WebSettings ws = webView.getSettings();
        ws.setJavaScriptEnabled(true);
        ws.setDomStorageEnabled(true);
        ws.setAllowFileAccess(false);
        ws.setAllowContentAccess(true);
        ws.setLoadWithOverviewMode(true);
        ws.setUseWideViewPort(true);
        ws.setMediaPlaybackRequiresUserGesture(false);
        ws.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);

        CookieManager cm = CookieManager.getInstance();
        cm.setAcceptCookie(true);
        cm.setAcceptThirdPartyCookies(webView, false);

        webView.addJavascriptInterface(new Bridge(), "AndroidBridge");
        webView.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                Uri uri = request.getUrl();
                if (uri == null) return true;
                String urlStr = uri.toString();
                if (inDemoMode && urlStr.equals(DEMO_URL)) return false;
                if (activeBaseUrl.isEmpty()) return true;
                return !originOf(urlStr).equalsIgnoreCase(originOf(activeBaseUrl));
            }

            @Override
            public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
                if (request != null && request.isForMainFrame() && !inDemoMode) {
                    CharSequence desc = error != null ? error.getDescription() : "";
                    showError("Không thể kết nối tới " + activeBaseUrl +
                            (desc != null && desc.length() > 0 ? " (" + desc + ")" : "") +
                            ". Kiểm tra CHAY_P1_P5.cmd hoặc bấm Tự tìm lại trên Wi-Fi.");
                }
            }
        });

        webView.setWebChromeClient(new WebChromeClient() {
            @Override
            public boolean onShowFileChooser(WebView view, ValueCallback<Uri[]> callback, FileChooserParams params) {
                if (fileCallback != null) {
                    fileCallback.onReceiveValue(null);
                }
                fileCallback = callback;
                pendingCameraUri = null;

                Intent gallery = new Intent(Intent.ACTION_GET_CONTENT);
                gallery.addCategory(Intent.CATEGORY_OPENABLE);
                gallery.setType("image/*");
                gallery.putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true);

                List<Intent> extras = new ArrayList<>();
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                    try {
                        ContentValues cv = new ContentValues();
                        cv.put(MediaStore.Images.Media.DISPLAY_NAME, "ov3660_face_" + System.currentTimeMillis() + ".jpg");
                        cv.put(MediaStore.Images.Media.MIME_TYPE, "image/jpeg");
                        Uri photoUri = getContentResolver().insert(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, cv);
                        if (photoUri != null) {
                            pendingCameraUri = photoUri;
                            Intent camIntent = new Intent(MediaStore.ACTION_IMAGE_CAPTURE);
                            camIntent.putExtra(MediaStore.EXTRA_OUTPUT, photoUri);
                            extras.add(camIntent);
                        }
                    } catch (Exception ignored) {
                    }
                }

                Intent chooser = Intent.createChooser(gallery, "Chọn ảnh hoặc chụp khuôn mặt");
                if (!extras.isEmpty()) {
                    chooser.putExtra(Intent.EXTRA_INITIAL_INTENTS, extras.toArray(new Intent[0]));
                }
                try {
                    startActivityForResult(chooser, REQ_FILE_CHOOSER);
                } catch (Exception e) {
                    fileCallback.onReceiveValue(null);
                    fileCallback = null;
                    return false;
                }
                return true;
            }
        });
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode != REQ_FILE_CHOOSER || fileCallback == null) return;
        Uri[] results = null;
        if (resultCode == RESULT_OK) {
            if (data != null && data.getClipData() != null) {
                ClipData clip = data.getClipData();
                results = new Uri[clip.getItemCount()];
                for (int i = 0; i < clip.getItemCount(); i++) {
                    results[i] = clip.getItemAt(i).getUri();
                }
            } else if (data != null && data.getData() != null) {
                results = new Uri[]{ data.getData() };
            } else if (pendingCameraUri != null) {
                results = new Uri[]{ pendingCameraUri };
            }
        }
        if (results == null && pendingCameraUri != null) {
            try { getContentResolver().delete(pendingCameraUri, null, null); } catch (Exception ignored) {}
        }
        pendingCameraUri = null;
        fileCallback.onReceiveValue(results);
        fileCallback = null;
    }

    private void openDemoMode() {
        inDemoMode = true;
        activeBaseUrl = "";
        setupScroll.setVisibility(View.GONE);
        errorPanel.setVisibility(View.GONE);
        webView.setVisibility(View.VISIBLE);
        webView.loadUrl(DEMO_URL);
    }

    private void runDiscovery(boolean autoConnect) {
        String token = inputToken.getText().toString().trim();
        if (token.length() < 16) {
            showSetup("Nhập CAMERA_TOKEN (tối thiểu 16 ký tự) trước khi tìm máy chủ trên Wi-Fi.");
            return;
        }
        setSetupStatus("Đang quét tìm laptop trên Wi-Fi nội bộ (UDP 37020)…", false);
        setBusy(true);
        bg.execute(() -> {
            String found = LanDiscovery.discoverServerUrl(this, token, "cam01");
            main.post(() -> {
                setBusy(false);
                if (found != null) {
                    inputLanUrl.setText(found);
                    prefs.edit().putString(KEY_TOKEN, token).putString(KEY_LAN_URL, found).apply();
                    setSetupStatus("Đã tìm thấy máy chủ PC: " + found, false);
                    if (autoConnect) {
                        connectWithUrl(found, true);
                    }
                } else {
                    showSetup("Chưa thấy máy chủ trên Wi-Fi. Kiểm tra: laptop đang mở CHAY_P1_P5.cmd, cùng Wi-Fi với điện thoại, đúng CAMERA_TOKEN và Windows Firewall không chặn UDP 37020.");
                }
            });
        });
    }

    private void connectWithUrl(String rawUrl, boolean isLan) {
        String token = inputToken.getText().toString().trim();
        if (token.length() < 16) {
            setSetupStatus("Mã CAMERA_TOKEN cần từ 16 ký tự trở lên.", true);
            return;
        }
        String base = normalizeUrl(rawUrl, !isLan);
        if (base == null) {
            setSetupStatus(isLan
                    ? "Địa chỉ LAN chưa hợp lệ (ví dụ: http://192.168.1.10:8000)."
                    : "Link 4G / tên miền công khai bắt buộc dùng HTTPS (ví dụ: https://xxxx.trycloudflare.com).", true);
            return;
        }
        setSetupStatus("Đang kiểm tra kết nối tới " + base + "…", false);
        setBusy(true);
        bg.execute(() -> {
            String err = verifyLogin(base, token);
            main.post(() -> {
                setBusy(false);
                if (err != null) {
                    setSetupStatus(err, true);
                    return;
                }
                SharedPreferences.Editor ed = prefs.edit()
                        .putString(KEY_TOKEN, token)
                        .putString(KEY_ACTIVE_URL, base);
                if (isLan) ed.putString(KEY_LAN_URL, base);
                else ed.putString(KEY_REMOTE_URL, base);
                ed.apply();
                loadMobileWeb(base);
            });
        });
    }

    private String verifyLogin(String base, String token) {
        HttpURLConnection conn = null;
        try {
            URL url = new URL(base + "/mobile/login");
            conn = (HttpURLConnection) url.openConnection();
            conn.setRequestMethod("POST");
            conn.setConnectTimeout(4500);
            conn.setReadTimeout(4500);
            conn.setDoOutput(true);
            conn.setRequestProperty("Content-Type", "application/json");
            byte[] body = new JSONObject().put("token", token).toString().getBytes(StandardCharsets.UTF_8);
            try (OutputStream os = conn.getOutputStream()) {
                os.write(body);
            }
            int code = conn.getResponseCode();
            if (code == 200) return null;
            if (code == 401) return "CAMERA_TOKEN chưa đúng. Kiểm tra lại token trên máy chủ PC.";
            if (code == 404) return "Máy chủ PC chưa cập nhật bản hỗ trợ /mobile. Hãy khởi động lại CHAY_P1_P5.cmd.";
            return "Máy chủ trả về mã lỗi HTTP " + code + ".";
        } catch (Exception e) {
            return "Không kết nối được tới " + base + " (" + e.getClass().getSimpleName() + "). Kiểm tra Wi-Fi hoặc link 4G.";
        } finally {
            if (conn != null) conn.disconnect();
        }
    }

    private void loadMobileWeb(String base) {
        inDemoMode = false;
        activeBaseUrl = base;
        setupScroll.setVisibility(View.GONE);
        errorPanel.setVisibility(View.GONE);
        webView.setVisibility(View.VISIBLE);
        webView.loadUrl(base + "/mobile");
        ensureNotificationsAndStart();
    }

    private boolean hasNotifPermission() {
        if (Build.VERSION.SDK_INT < 33) return true;
        return checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED;
    }

    private void ensureNotificationsAndStart() {
        AlertMonitorService.ensureChannels(this);
        boolean enabled = prefs.getBoolean(AlertMonitorService.KEY_ALERTS_ENABLED, true);
        if (!enabled || inDemoMode || activeBaseUrl.isEmpty()) {
            AlertMonitorService.stopMonitor(this);
            return;
        }
        if (!hasNotifPermission()) {
            if (Build.VERSION.SDK_INT >= 33) {
                requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS}, REQ_NOTIF_PERM);
            }
            return;
        }
        AlertMonitorService.startMonitor(this);
    }

    @Override
    public void onRequestPermissionsResult(int requestCode, String[] permissions, int[] grantResults) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);
        if (requestCode == REQ_NOTIF_PERM && grantResults.length > 0 && grantResults[0] == PackageManager.PERMISSION_GRANTED) {
            if (prefs.getBoolean(AlertMonitorService.KEY_ALERTS_ENABLED, true) && !inDemoMode && !activeBaseUrl.isEmpty()) {
                AlertMonitorService.startMonitor(this);
            }
        }
    }

    private void showSetup(String msg) {
        inDemoMode = false;
        webView.stopLoading();
        webView.setVisibility(View.GONE);
        errorPanel.setVisibility(View.GONE);
        setupScroll.setVisibility(View.VISIBLE);
        if (msg != null && !msg.isEmpty()) setSetupStatus(msg, true);
        else setupStatus.setVisibility(View.GONE);
    }

    private void showError(String detail) {
        webView.setVisibility(View.GONE);
        setupScroll.setVisibility(View.GONE);
        errorPanel.setVisibility(View.VISIBLE);
        errorDetail.setText(detail);
    }

    private void setSetupStatus(String text, boolean isError) {
        setupStatus.setText(text);
        setupStatus.setTextColor(isError ? 0xFFFECACA : 0xFFA7F3D0);
        setupStatus.setVisibility(View.VISIBLE);
    }

    private void setBusy(boolean busy) {
        btnDiscover.setEnabled(!busy);
        btnConnectLan.setEnabled(!busy);
        btnConnectRemote.setEnabled(!busy);
        btnDemo.setEnabled(!busy);
    }

    static boolean isPrivateLanHost(String host) {
        if (host == null) return false;
        String h = host.toLowerCase(Locale.ROOT);
        if ("localhost".equals(h) || h.endsWith(".local")) return true;
        String[] parts = h.split("\\.");
        if (parts.length != 4) return false;
        try {
            int a = Integer.parseInt(parts[0]);
            int b = Integer.parseInt(parts[1]);
            int c = Integer.parseInt(parts[2]);
            int d = Integer.parseInt(parts[3]);
            if (a < 0 || a > 255 || b < 0 || b > 255 || c < 0 || c > 255 || d < 0 || d > 255) return false;
            return a == 10 || a == 127 || (a == 192 && b == 168) || (a == 172 && b >= 16 && b <= 31);
        } catch (NumberFormatException e) {
            return false;
        }
    }

    static String normalizeUrl(String raw, boolean forceHttps) {
        if (raw == null) return null;
        String s = raw.trim();
        if (s.isEmpty()) return null;
        if (!s.startsWith("http://") && !s.startsWith("https://")) {
            s = (forceHttps ? "https://" : "http://") + s;
        }
        while (s.endsWith("/")) s = s.substring(0, s.length() - 1);
        if (s.endsWith("/mobile")) s = s.substring(0, s.length() - 7);
        try {
            URL u = new URL(s);
            String host = u.getHost();
            if (host == null || host.isEmpty()) return null;
            boolean isHttps = "https".equalsIgnoreCase(u.getProtocol());
            // Enforce HTTPS for any non-private public host (4G/Cloudflare/domain).
            if (!isHttps && (forceHttps || !isPrivateLanHost(host))) {
                return null;
            }
            return s;
        } catch (Exception e) {
            return null;
        }
    }

    private static String originOf(String urlStr) {
        try {
            URL u = new URL(urlStr);
            int port = u.getPort();
            return u.getProtocol() + "://" + u.getHost() + (port > 0 ? ":" + port : "");
        } catch (Exception e) {
            return "";
        }
    }

    @SuppressWarnings("deprecation")
    @Override
    public void onBackPressed() {
        handleBackAction();
    }

    @Override
    protected void onDestroy() {
        bg.shutdownNow();
        super.onDestroy();
    }

    private class Bridge {
        @JavascriptInterface
        public String getToken() {
            if (inDemoMode || activeBaseUrl.isEmpty()) return "";
            final String[] current = {""};
            final Object latch = new Object();
            main.post(() -> {
                synchronized (latch) {
                    current[0] = webView.getUrl() != null ? webView.getUrl() : "";
                    latch.notifyAll();
                }
            });
            synchronized (latch) {
                try { latch.wait(500); } catch (InterruptedException ignored) {}
            }
            if (originOf(current[0]).equalsIgnoreCase(originOf(activeBaseUrl))) {
                return prefs.getString(KEY_TOKEN, "");
            }
            return "";
        }

        @JavascriptInterface
        public void openSetup() {
            main.post(() -> showSetup(""));
        }

        @JavascriptInterface
        public boolean isAlertsEnabled() {
            return prefs.getBoolean(AlertMonitorService.KEY_ALERTS_ENABLED, true);
        }

        @JavascriptInterface
        public boolean setAlertsEnabled(boolean enabled) {
            prefs.edit().putBoolean(AlertMonitorService.KEY_ALERTS_ENABLED, enabled).apply();
            main.post(() -> {
                if (enabled) ensureNotificationsAndStart();
                else AlertMonitorService.stopMonitor(MainActivity.this);
            });
            return enabled;
        }

        @JavascriptInterface
        public void testNotification() {
            main.post(() -> {
                if (!hasNotifPermission()) {
                    if (Build.VERSION.SDK_INT >= 33) {
                        requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS}, REQ_NOTIF_PERM);
                    }
                    return;
                }
                AlertMonitorService.postTestNotification(MainActivity.this);
            });
        }
    }
}
