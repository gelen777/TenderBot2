package kg.tenderbot.app;

import android.content.Context;
import android.content.SharedPreferences;
import android.net.Uri;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.net.HttpURLConnection;
import java.net.URL;

/**
 * Как дотянуться до компьютера: сначала по Wi-Fi (быстрее), если не вышло — через интернет.
 * Адрес «через интернет» может меняться (перезапуск компьютера) — тогда новый адрес
 * берётся по Wi-Fi при первой встрече или у сервера поддержки (если он настроен).
 */
final class Link {
    private Link() { }

    static SharedPreferences prefs(Context c) {
        SharedPreferences p = c.getSharedPreferences("tenderbot", Context.MODE_PRIVATE);
        // переход со старой версии: был только адрес Wi-Fi без http:// и cookie строкой
        String old = p.getString("addr", "");
        if (!old.isEmpty() && p.getString("lan", "").isEmpty()) {
            SharedPreferences.Editor e = p.edit().putString("lan", old.startsWith("http") ? old : "http://" + old).remove("addr");
            String ck = p.getString("cookie", "");
            int i = ck.indexOf("tbk=");
            if (i >= 0) {
                String t = ck.substring(i + 4);
                int j = t.indexOf(';');
                e.putString("token", (j >= 0 ? t.substring(0, j) : t).trim());
            }
            e.apply();
        }
        return p;
    }

    static boolean configured(Context c) {
        SharedPreferences p = prefs(c);
        return !p.getString("lan", "").isEmpty() || !p.getString("inet", "").isEmpty();
    }

    static String get(String url, String token, int timeoutMs) {
        HttpURLConnection con = null;
        try {
            con = (HttpURLConnection) new URL(url).openConnection();
            con.setConnectTimeout(timeoutMs);
            con.setReadTimeout(timeoutMs + 4000);
            con.setInstanceFollowRedirects(false);
            if (token != null && !token.isEmpty()) con.setRequestProperty("Cookie", "tbk=" + token);
            if (con.getResponseCode() != 200) return null;
            StringBuilder sb = new StringBuilder();
            BufferedReader r = new BufferedReader(new InputStreamReader(con.getInputStream(), "UTF-8"));
            String line;
            while ((line = r.readLine()) != null) sb.append(line);
            r.close();
            return sb.toString();
        } catch (Exception e) {
            return null;
        } finally {
            if (con != null) con.disconnect();
        }
    }

    static boolean alive(String base, int timeoutMs) {
        if (base == null || base.isEmpty()) return false;
        String s = get(base + "/m/ping", null, timeoutMs);
        return s != null && s.contains("tenderbot");
    }

    /** Сохранить адреса, полученные от компьютера. */
    static void store(Context c, JSONObject o, String reachedLan) {
        SharedPreferences.Editor e = prefs(c).edit();
        if (o.has("token")) e.putString("token", o.optString("token"));
        String inet = o.optString("inet", "");
        if (!inet.isEmpty()) e.putString("inet", inet);
        if (!o.optString("link_id").isEmpty()) e.putString("link_id", o.optString("link_id"));
        e.putString("relay", o.optString("relay", ""));
        JSONArray lan = o.optJSONArray("lan");
        if (reachedLan != null) e.putString("lan", reachedLan);
        else if (lan != null && lan.length() > 0) e.putString("lan", lan.optString(0));
        e.apply();
    }

    /** Телефон дома по Wi-Fi — заодно узнаём свежий адрес «через интернет». */
    static void refresh(Context c, String base) {
        SharedPreferences p = prefs(c);
        String s = get(base + "/m/link", p.getString("token", ""), 5000);
        if (s == null) return;
        try {
            store(c, new JSONObject(s), base.startsWith("http://") ? base : null);
        } catch (Exception ignored) { }
    }

    /** Спрашиваем текущий адрес у сервера поддержки. */
    static String relay(Context c) {
        SharedPreferences p = prefs(c);
        String relay = p.getString("relay", ""), id = p.getString("link_id", "");
        if (relay.isEmpty() || id.isEmpty()) return null;
        String s = get(relay + "/api/relay/" + Uri.encode(id), null, 8000);
        if (s == null) return null;
        try {
            String url = new JSONObject(s).optString("url", "");
            if (url.startsWith("https://")) {
                p.edit().putString("inet", url).apply();
                return url;
            }
        } catch (Exception ignored) { }
        return null;
    }

    /** Найти рабочий адрес. null — компьютер недоступен ни одним путём. */
    static String pick(Context c) {
        SharedPreferences p = prefs(c);
        String lan = p.getString("lan", ""), inet = p.getString("inet", "");
        if (alive(lan, 1500)) {
            refresh(c, lan);
            p.edit().putString("via", "wifi").apply();
            return lan;
        }
        if (alive(inet, 8000)) {
            p.edit().putString("via", "inet").apply();
            return inet;
        }
        String fresh = relay(c);
        if (fresh != null && !fresh.equals(inet) && alive(fresh, 8000)) {
            p.edit().putString("via", "inet").apply();
            return fresh;
        }
        if (alive(lan, 4000)) { // Wi-Fi бывает медленным после пробуждения
            refresh(c, lan);
            p.edit().putString("via", "wifi").apply();
            return lan;
        }
        return null;
    }

    /** Ссылка-приглашение вида https://…/m/connect?pair=… (из QR-кода). Возвращает ошибку или null. */
    static String pair(Context c, Uri link) {
        String pairKey = link.getQueryParameter("pair");
        if (pairKey == null || pairKey.isEmpty()) return "В ссылке нет ключа подключения";
        String base = link.getScheme() + "://" + link.getAuthority();
        String s = get(base + "/m/connect.json?pair=" + Uri.encode(pairKey), null, 10000);
        if (s == null) {
            return "Не удалось подключиться по ссылке. Возможно, она устарела (на компьютере сменили код) или компьютер выключен.";
        }
        try {
            JSONObject o = new JSONObject(s);
            if (o.optString("token").isEmpty()) return "Компьютер не выдал ключ доступа";
            store(c, o, base.startsWith("http://") ? base : null);
            if (base.startsWith("https://")) prefs(c).edit().putString("inet", base).apply();
            return null;
        } catch (Exception e) {
            return "Непонятный ответ компьютера";
        }
    }
}
