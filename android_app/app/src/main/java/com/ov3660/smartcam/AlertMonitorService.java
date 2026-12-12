package com.ov3660.smartcam;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.ServiceInfo;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.media.AudioAttributes;
import android.media.RingtoneManager;
import android.net.Uri;
import android.os.Build;
import android.os.IBinder;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.HashSet;
import java.util.Locale;
import java.util.Set;
import java.util.concurrent.Executors;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.TimeUnit;

/**
 * Lightweight native Android foreground service that watches Server P5 (/mobile/state)
 * and posts high-priority lock-screen notifications with stranger snapshots + "Tắt còi" action.
 */
public class AlertMonitorService extends Service {
    public static final String PREFS = "ov3660_smartcam_prefs";
    public static final String KEY_TOKEN = "token";
    public static final String KEY_ACTIVE_URL = "active_url";
    public static final String KEY_ALERTS_ENABLED = "alerts_enabled";

    public static final String CHANNEL_MONITOR = "ov3660_monitor";
    public static final String CHANNEL_ALERTS = "ov3660_alerts_v2";
    public static final String ACTION_START = "com.ov3660.smartcam.ACTION_START_MONITOR";
    public static final String ACTION_STOP = "com.ov3660.smartcam.ACTION_STOP_MONITOR";
    public static final String ACTION_SILENCE = "com.ov3660.smartcam.ACTION_SILENCE_SIREN";
    public static final String ACTION_TEST = "com.ov3660.smartcam.ACTION_TEST_ALERT";

    private static final int NOTIF_MONITOR_ID = 1001;
    private static final int NOTIF_ALERT_BASE = 2000;
    private static final long POLL_INTERVAL_MS = 3500L;

    private ScheduledExecutorService scheduler;
    private final Set<String> notifiedKeys = new HashSet<>();
    private String lastSceneIssue = "";
    private boolean lastOffline = false;
    private double startedEpochSec = 0.0;
    private int alertSeq = 0;

    public static void ensureChannels(Context ctx) {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) return;
        NotificationManager nm = (NotificationManager) ctx.getSystemService(Context.NOTIFICATION_SERVICE);
        if (nm == null) return;

        NotificationChannel monitor = new NotificationChannel(
                CHANNEL_MONITOR,
                "Giám sát nền Smart Cam",
                NotificationManager.IMPORTANCE_LOW
        );
        monitor.setDescription("Giữ kết nối nhận cảnh báo từ camera OV3660 khi tắt màn hình.");
        monitor.setShowBadge(false);
        monitor.setSound(null, null);
        monitor.enableVibration(false);
        nm.createNotificationChannel(monitor);

        NotificationChannel alerts = new NotificationChannel(
                CHANNEL_ALERTS,
                "Cảnh báo người lạ & báo động",
                NotificationManager.IMPORTANCE_HIGH
        );
        alerts.setDescription("Thông báo khẩn khi phát hiện người lạ, xâm nhập vùng cấm hoặc còi báo động.");
        alerts.enableVibration(true);
        alerts.setVibrationPattern(new long[]{0, 350, 180, 350, 180, 500});
        alerts.setLockscreenVisibility(Notification.VISIBILITY_PUBLIC);
        Uri soundUri = RingtoneManager.getDefaultUri(RingtoneManager.TYPE_NOTIFICATION);
        AudioAttributes audio = new AudioAttributes.Builder()
                .setUsage(AudioAttributes.USAGE_NOTIFICATION_EVENT)
                .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION)
                .build();
        alerts.setSound(soundUri, audio);
        nm.createNotificationChannel(alerts);
    }

    public static void startMonitor(Context ctx) {
        ensureChannels(ctx);
        Intent i = new Intent(ctx, AlertMonitorService.class);
        i.setAction(ACTION_START);
        try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
                ctx.startForegroundService(i);
            } else {
                ctx.startService(i);
            }
        } catch (Exception ignored) {
        }
    }

    public static void stopMonitor(Context ctx) {
        Intent i = new Intent(ctx, AlertMonitorService.class);
        i.setAction(ACTION_STOP);
        try {
            ctx.stopService(i);
        } catch (Exception ignored) {
        }
    }

    public static void postTestNotification(Context ctx) {
        ensureChannels(ctx);
        NotificationManager nm = (NotificationManager) ctx.getSystemService(Context.NOTIFICATION_SERVICE);
        if (nm == null) return;
        String now = new SimpleDateFormat("HH:mm:ss", Locale.getDefault()).format(new Date());
        Notification n = buildAlertNotification(
                ctx,
                "Thử thông báo Smart Cam OV3660",
                "Thông báo đẩy đã sẵn sàng (" + now + "). Khi có người lạ hoặc còi báo động, điện thoại sẽ rung và báo ngay cả khi khóa màn hình.",
                null,
                false
        );
        nm.notify(NOTIF_ALERT_BASE, n);
    }

    @Override
    public void onCreate() {
        super.onCreate();
        ensureChannels(this);
        startedEpochSec = System.currentTimeMillis() / 1000.0;
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        String action = intent != null ? intent.getAction() : ACTION_START;
        if (ACTION_STOP.equals(action)) {
            stopSelf();
            return START_NOT_STICKY;
        }
        if (ACTION_TEST.equals(action)) {
            postTestNotification(this);
            if (scheduler == null) stopSelf();
            return START_NOT_STICKY;
        }
        if (ACTION_SILENCE.equals(action)) {
            sendSilenceAsync();
            NotificationManager nm = (NotificationManager) getSystemService(Context.NOTIFICATION_SERVICE);
            if (nm != null) {
                for (int k = 0; k < 8; k++) nm.cancel(NOTIF_ALERT_BASE + k);
            }
            return START_STICKY;
        }

        SharedPreferences prefs = getSharedPreferences(PREFS, MODE_PRIVATE);
        boolean enabled = prefs.getBoolean(KEY_ALERTS_ENABLED, true);
        String base = prefs.getString(KEY_ACTIVE_URL, "");
        String token = prefs.getString(KEY_TOKEN, "");
        if (!enabled || base.isEmpty() || token.length() < 16) {
            stopSelf();
            return START_NOT_STICKY;
        }

        startForegroundCompat(buildMonitorNotification("Đang canh gác nền · chờ cảnh báo từ camera OV3660"));
        if (scheduler == null || scheduler.isShutdown()) {
            scheduler = Executors.newSingleThreadScheduledExecutor();
            scheduler.scheduleWithFixedDelay(this::pollOnce, 1000L, POLL_INTERVAL_MS, TimeUnit.MILLISECONDS);
        }
        return START_STICKY;
    }

    private void startForegroundCompat(Notification notif) {
        if (Build.VERSION.SDK_INT >= 34) {
            startForeground(NOTIF_MONITOR_ID, notif, ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC);
        } else {
            startForeground(NOTIF_MONITOR_ID, notif);
        }
    }

    // Android 15+ dataSync FGS timeout callback: stop cleanly to prevent RemoteServiceException.
    public void onTimeout(int startId, int fgsType) {
        stopSelf();
    }

    private void pollOnce() {
        SharedPreferences prefs = getSharedPreferences(PREFS, MODE_PRIVATE);
        if (!prefs.getBoolean(KEY_ALERTS_ENABLED, true)) {
            stopSelf();
            return;
        }
        String base = prefs.getString(KEY_ACTIVE_URL, "");
        String token = prefs.getString(KEY_TOKEN, "");
        if (base.isEmpty() || token.length() < 16) return;

        HttpURLConnection conn = null;
        try {
            URL url = new URL(base + "/mobile/state?camera=cam01");
            conn = (HttpURLConnection) url.openConnection();
            conn.setRequestMethod("GET");
            conn.setConnectTimeout(3500);
            conn.setReadTimeout(3500);
            conn.setRequestProperty("X-Camera-Token", token);
            if (conn.getResponseCode() != 200) return;

            String jsonText = readUtf8(conn.getInputStream());
            JSONObject state = new JSONObject(jsonText);
            processState(base, token, state);
        } catch (Exception ignored) {
        } finally {
            if (conn != null) conn.disconnect();
        }
    }

    private void processState(String base, String token, JSONObject state) {
        NotificationManager nm = (NotificationManager) getSystemService(Context.NOTIFICATION_SERVICE);
        if (nm == null) return;

        String mode = state.optString("mode", "away");
        boolean online = state.optBoolean("online", true);
        if (!online && !lastOffline) {
            lastOffline = true;
            nm.notify(
                    NOTIF_ALERT_BASE + 90,
                    buildAlertNotification(
                            this,
                            "Camera ESP32 mất kết nối",
                            "Camera OV3660 ngoại tuyến trên 30 giây. Kiểm tra nguồn điện hoặc Wi-Fi.",
                            null,
                            false
                    )
            );
        } else if (online) {
            lastOffline = false;
        }

        JSONObject scene = state.optJSONObject("scene");
        String issue = scene != null ? scene.optString("issue", "") : "";
        if (!issue.isEmpty() && !issue.equals(lastSceneIssue)) {
            lastSceneIssue = issue;
            String body = "scene_obscured".equals(issue)
                    ? "Hình tối hoặc bị che ống kính kéo dài. Kiểm tra camera ngay."
                    : "Khung cảnh camera bị xoay/xê dịch bất thường.";
            nm.notify(
                    NOTIF_ALERT_BASE + 91,
                    buildAlertNotification(this, "Cảnh báo ống kính camera", body, null, false)
            );
        } else if (issue.isEmpty()) {
            lastSceneIssue = "";
        }

        if ("disarmed".equals(mode)) return;

        JSONArray events = state.optJSONArray("events");
        if (events == null || events.length() == 0) return;

        for (int i = 0; i < Math.min(events.length(), 5); i++) {
            JSONObject ev = events.optJSONObject(i);
            if (ev == null) continue;
            String id = ev.optString("id", "");
            double at = ev.optDouble("at", 0.0);
            if (id.isEmpty() || at < startedEpochSec - 15.0) continue;

            String stage = ev.optString("stage", "");
            String reason = ev.optString("reason", "");
            String identity = ev.optString("identity", "");
            boolean isAlarmStage = "pre".equals(stage) || "ring".equals(stage);
            boolean isStranger = "stranger".equals(identity) || "unknown_person".equals(reason);
            boolean isZone = "restricted_zone".equals(reason);
            if (!isAlarmStage && !isStranger && !isZone) continue;

            String dedupKey = id + ":" + (isAlarmStage ? stage : (isZone ? "zone" : "stranger"));
            if (notifiedKeys.contains(dedupKey)) continue;
            if (notifiedKeys.size() > 120) notifiedKeys.clear();
            notifiedKeys.add(dedupKey);
            // Also suppress duplicate lower-priority key for same event once ringing
            if ("ring".equals(stage)) notifiedKeys.add(id + ":pre");

            String title;
            String detail;
            String timeStr = new SimpleDateFormat("HH:mm:ss", Locale.getDefault()).format(new Date((long) (at * 1000.0)));
            if (isZone) {
                title = "CẢNH BÁO: Xâm nhập VÙNG CẤM!";
                detail = "Phát hiện người trong vùng cấm lúc " + timeStr
                        + ("ring".equals(stage) ? " · Đang hú còi báo động." : " · Chạm để xem trực tiếp.");
            } else if (isStranger) {
                title = "CẢNH BÁO: Phát hiện NGƯỜI LẠ!";
                detail = "Xác nhận người lạ lúc " + timeStr
                        + ("ring".equals(stage) ? " · Đang hú còi báo động." : " · Đã tự chụp ảnh bằng chứng.");
            } else {
                title = "Cảnh báo: Có người chưa xác minh";
                detail = "Phát hiện người chưa rõ mặt lúc " + timeStr
                        + ("ring".equals(stage) ? " · Đang hú còi báo động." : " · Chạm để kiểm tra ngay.");
            }

            Bitmap pic = null;
            String photo = ev.optString("photo", "");
            if (!photo.isEmpty()) {
                pic = fetchEventPhoto(base, token, "cam01", id);
            }
            alertSeq = (alertSeq + 1) % 8;
            nm.notify(
                    NOTIF_ALERT_BASE + alertSeq,
                    buildAlertNotification(this, title, detail, pic, isAlarmStage)
            );
            break;
        }
    }

    private Bitmap fetchEventPhoto(String base, String token, String cam, String eventId) {
        HttpURLConnection conn = null;
        try {
            String u = base + "/mobile/photo?camera=" + URLEncoder.encode(cam, "UTF-8")
                    + "&event=" + URLEncoder.encode(eventId, "UTF-8") + "&annotated=1";
            conn = (HttpURLConnection) new URL(u).openConnection();
            conn.setRequestMethod("GET");
            conn.setConnectTimeout(2500);
            conn.setReadTimeout(2500);
            conn.setRequestProperty("X-Camera-Token", token);
            if (conn.getResponseCode() != 200) return null;
            byte[] bytes = readBytes(conn.getInputStream(), 1024 * 1024);
            if (bytes.length == 0) return null;
            return BitmapFactory.decodeByteArray(bytes, 0, bytes.length);
        } catch (Exception ignored) {
            return null;
        } finally {
            if (conn != null) conn.disconnect();
        }
    }

    private void sendSilenceAsync() {
        SharedPreferences prefs = getSharedPreferences(PREFS, MODE_PRIVATE);
        String base = prefs.getString(KEY_ACTIVE_URL, "");
        String token = prefs.getString(KEY_TOKEN, "");
        if (base.isEmpty() || token.length() < 16) return;
        new Thread(() -> {
            HttpURLConnection conn = null;
            try {
                conn = (HttpURLConnection) new URL(base + "/mobile/silence").openConnection();
                conn.setRequestMethod("POST");
                conn.setConnectTimeout(3000);
                conn.setReadTimeout(3000);
                conn.setDoOutput(true);
                conn.setRequestProperty("X-Camera-Token", token);
                conn.setRequestProperty("Content-Type", "application/json");
                byte[] body = "{\"camera\":\"cam01\"}".getBytes(StandardCharsets.UTF_8);
                try (OutputStream os = conn.getOutputStream()) {
                    os.write(body);
                }
                conn.getResponseCode();
            } catch (Exception ignored) {
            } finally {
                if (conn != null) conn.disconnect();
            }
        }).start();
    }

    private Notification buildMonitorNotification(String text) {
        Intent open = new Intent(this, MainActivity.class);
        open.addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP | Intent.FLAG_ACTIVITY_CLEAR_TOP);
        PendingIntent pi = PendingIntent.getActivity(this, 10, open, PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);

        Notification.Builder b = Build.VERSION.SDK_INT >= Build.VERSION_CODES.O
                ? new Notification.Builder(this, CHANNEL_MONITOR)
                : new Notification.Builder(this);
        b.setSmallIcon(R.drawable.ic_notif_shield)
                .setContentTitle("Smart Cam OV3660")
                .setContentText(text)
                .setOngoing(true)
                .setContentIntent(pi);
        return b.build();
    }

    private static Notification buildAlertNotification(Context ctx, String title, String text, Bitmap photo, boolean showSilenceAction) {
        Intent open = new Intent(ctx, MainActivity.class);
        open.addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP | Intent.FLAG_ACTIVITY_CLEAR_TOP);
        PendingIntent openPi = PendingIntent.getActivity(ctx, 20, open, PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);

        Notification.Builder b = Build.VERSION.SDK_INT >= Build.VERSION_CODES.O
                ? new Notification.Builder(ctx, CHANNEL_ALERTS)
                : new Notification.Builder(ctx);
        b.setSmallIcon(R.drawable.ic_notif_shield)
                .setContentTitle(title)
                .setContentText(text)
                .setAutoCancel(true)
                .setCategory(Notification.CATEGORY_ALARM)
                .setVisibility(Notification.VISIBILITY_PUBLIC)
                .setContentIntent(openPi);

        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O) {
            b.setPriority(Notification.PRIORITY_HIGH);
            b.setDefaults(Notification.DEFAULT_ALL);
        }

        if (photo != null) {
            b.setLargeIcon(photo);
            b.setStyle(new Notification.BigPictureStyle()
                    .bigPicture(photo)
                    .setSummaryText(text));
        } else {
            b.setStyle(new Notification.BigTextStyle().bigText(text));
        }

        if (showSilenceAction) {
            Intent silence = new Intent(ctx, AlertMonitorService.class);
            silence.setAction(ACTION_SILENCE);
            PendingIntent silPi = PendingIntent.getService(ctx, 21, silence, PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
            b.addAction(new Notification.Action.Builder(null, "Tắt còi ngay", silPi).build());
        }
        return b.build();
    }

    private static String readUtf8(InputStream is) throws Exception {
        byte[] data = readBytes(is, 512 * 1024);
        return new String(data, StandardCharsets.UTF_8);
    }

    private static byte[] readBytes(InputStream is, int maxBytes) throws Exception {
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        byte[] buf = new byte[4096];
        int n;
        int total = 0;
        while ((n = is.read(buf)) > 0) {
            total += n;
            if (total > maxBytes) break;
            out.write(buf, 0, n);
        }
        return out.toByteArray();
    }

    @Override
    public void onDestroy() {
        if (scheduler != null) {
            scheduler.shutdownNow();
            scheduler = null;
        }
        super.onDestroy();
    }

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }
}
