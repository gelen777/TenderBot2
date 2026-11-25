package kg.tenderbot.app;

import android.app.AlarmManager;
import android.app.Notification;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.os.SystemClock;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.net.HttpURLConnection;
import java.net.URL;

/**
 * Каждые ~15 минут спрашивает программу на компьютере о новых событиях
 * (тендер вскрыт, итоги, победа) и показывает уведомление на телефоне — даже если приложение закрыто.
 */
public class Poller extends BroadcastReceiver {
    static final String ACTION = "kg.tenderbot.app.POLL";

    public static void schedule(Context c) {
        AlarmManager am = (AlarmManager) c.getSystemService(Context.ALARM_SERVICE);
        Intent i = new Intent(c, Poller.class).setAction(ACTION);
        PendingIntent pi = PendingIntent.getBroadcast(c, 1, i, PendingIntent.FLAG_UPDATE_CURRENT);
        am.setInexactRepeating(AlarmManager.ELAPSED_REALTIME_WAKEUP, SystemClock.elapsedRealtime() + 60 * 1000,
                AlarmManager.INTERVAL_FIFTEEN_MINUTES, pi);
    }

    @Override
    public void onReceive(final Context c, Intent intent) {
        if (Intent.ACTION_BOOT_COMPLETED.equals(intent.getAction()) || "android.intent.action.MY_PACKAGE_REPLACED".equals(intent.getAction())) {
            schedule(c);
        }
        final PendingResult pr = goAsync();
        new Thread(new Runnable() {
            @Override public void run() {
                try { poll(c.getApplicationContext()); } catch (Throwable ignored) { }
                finally { pr.finish(); }
            }
        }).start();
    }

    static void poll(Context c) throws Exception {
        SharedPreferences p = Link.prefs(c);
        String token = p.getString("token", "");
        if (!Link.configured(c) || token.isEmpty()) return;
        String base = Link.pick(c); // по Wi-Fi или через интернет
        if (base == null) return;
        long last = p.getLong("last_notice", -1);
        HttpURLConnection con = (HttpURLConnection) new URL(base + "/api/notify?since=" + Math.max(last, 0)).openConnection();
        con.setConnectTimeout(8000);
        con.setReadTimeout(15000);
        con.setInstanceFollowRedirects(false);
        con.setRequestProperty("Cookie", "tbk=" + token);
        if (con.getResponseCode() != 200) return;
        StringBuilder sb = new StringBuilder();
        BufferedReader r = new BufferedReader(new InputStreamReader(con.getInputStream(), "UTF-8"));
        String line;
        while ((line = r.readLine()) != null) sb.append(line);
        r.close();
        JSONObject o = new JSONObject(sb.toString());
        JSONArray items = o.optJSONArray("items");
        long now = System.currentTimeMillis() / 1000;
        if (items != null) {
            for (int i = 0; i < items.length(); i++) {
                JSONObject n = items.getJSONObject(i);
                boolean fresh = last >= 0 || ("win".equals(n.optString("kind")) && !n.optBoolean("read") && now - n.optLong("t") < 2 * 86400);
                if (fresh) show(c, n);
            }
        }
        p.edit().putLong("last_notice", o.optLong("last", Math.max(last, 0))).apply();
        Store.sync(c, base);   // указания с телефона → на компьютер, свежая копия данных → на телефон
    }

    static void show(Context c, JSONObject n) {
        boolean win = "win".equals(n.optString("kind"));
        Intent open = new Intent(c, MainActivity.class).putExtra("tid", n.optString("kind").startsWith("auto") ? "#finds" : n.optString("tid"))
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_SINGLE_TOP);
        PendingIntent pi = PendingIntent.getActivity(c, (int) n.optLong("id"), open, PendingIntent.FLAG_UPDATE_CURRENT);
        Notification.Builder b = new Notification.Builder(c)
                .setSmallIcon(win ? android.R.drawable.star_big_on : android.R.drawable.ic_dialog_info)
                .setContentTitle(n.optString("title"))
                .setContentText(n.optString("text"))
                .setStyle(new Notification.BigTextStyle().bigText(n.optString("text")))
                .setContentIntent(pi)
                .setAutoCancel(true)
                .setDefaults(Notification.DEFAULT_ALL)
                .setPriority(win ? Notification.PRIORITY_MAX : Notification.PRIORITY_DEFAULT)
                .setColor(win ? 0xFFF5B301 : 0xFF0F6E56);
        ((NotificationManager) c.getSystemService(Context.NOTIFICATION_SERVICE)).notify((int) n.optLong("id"), b.build());
    }
}
