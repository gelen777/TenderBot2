package kg.tenderbot.app;

import android.content.Context;
import android.content.SharedPreferences;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.BufferedReader;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;

/**
 * Телефон без компьютера: копия данных (объявления, избранное, находки, пакеты) и очередь указаний.
 * Когда компьютер на связи — указания отправляются на него, а копия данных обновляется.
 */
public class Store {
    private static final Object LOCK = new Object();

    static File file(Context c, String name) { return new File(c.getFilesDir(), name); }

    static String read(Context c, String name, String def) {
        File f = file(c, name);
        if (!f.exists()) return def;
        try {
            FileInputStream in = new FileInputStream(f);
            byte[] b = new byte[(int) f.length()];
            int off = 0, n;
            while (off < b.length && (n = in.read(b, off, b.length - off)) > 0) off += n;
            in.close();
            return new String(b, 0, off, "UTF-8");
        } catch (Exception e) { return def; }
    }

    static void write(Context c, String name, String data) {
        try {
            File tmp = file(c, name + ".tmp");
            FileOutputStream out = new FileOutputStream(tmp);
            out.write(data.getBytes("UTF-8"));
            out.close();
            tmp.renameTo(file(c, name));
        } catch (Exception ignored) { }
    }

    static String snapshot(Context c) { return read(c, "snapshot.json", ""); }

    static String queue(Context c) { synchronized (LOCK) { return read(c, "queue.json", "[]"); } }

    /** Новое указание в очередь. */
    static void add(Context c, String json) {
        synchronized (LOCK) {
            try {
                JSONObject a = new JSONObject(json);
                if (!a.has("id")) a.put("id", Long.toString(System.currentTimeMillis(), 36) + Integer.toString((int) (Math.random() * 1e6), 36));
                if (!a.has("at")) a.put("at", new java.text.SimpleDateFormat("dd.MM.yyyy HH:mm").format(new java.util.Date()));
                JSONArray q = new JSONArray(read(c, "queue.json", "[]"));
                q.put(a);
                write(c, "queue.json", q.toString());
            } catch (Exception ignored) { }
        }
    }

    static void remove(Context c, String id) {
        synchronized (LOCK) {
            try {
                JSONArray q = new JSONArray(read(c, "queue.json", "[]")), out = new JSONArray();
                for (int i = 0; i < q.length(); i++) if (!id.equals(q.getJSONObject(i).optString("id"))) out.put(q.get(i));
                write(c, "queue.json", out.toString());
            } catch (Exception ignored) { }
        }
    }

    private static String http(String url, String token, String body) throws Exception {
        HttpURLConnection con = (HttpURLConnection) new URL(url).openConnection();
        con.setConnectTimeout(8000);
        con.setReadTimeout(30000);
        con.setInstanceFollowRedirects(false);
        con.setRequestProperty("Cookie", "tbk=" + token);
        if (body != null) {
            con.setDoOutput(true);
            con.setRequestMethod("POST");
            con.setRequestProperty("Content-Type", "application/json; charset=utf-8");
            OutputStream os = con.getOutputStream();
            os.write(body.getBytes("UTF-8"));
            os.close();
        }
        if (con.getResponseCode() != 200) throw new Exception("HTTP " + con.getResponseCode());
        StringBuilder sb = new StringBuilder();
        BufferedReader r = new BufferedReader(new InputStreamReader(con.getInputStream(), "UTF-8"));
        char[] buf = new char[8192];
        int n;
        while ((n = r.read(buf)) > 0) sb.append(buf, 0, n);
        r.close();
        return sb.toString();
    }

    /** Отправить накопленные указания и обновить копию данных. Возвращает число отправленных указаний (-1 — нет связи). */
    static int sync(Context c, String base) {
        SharedPreferences p = Link.prefs(c);
        String token = p.getString("token", "");
        if (base == null || token.isEmpty()) return -1;
        int sent = 0;
        try {
            JSONArray q = new JSONArray(queue(c));
            if (q.length() > 0) {
                JSONObject res = new JSONObject(http(base + "/api/phone/sync", token, new JSONObject().put("actions", q).toString()));
                JSONArray done = res.optJSONArray("done");
                if (done != null) {
                    for (int i = 0; i < done.length(); i++) remove(c, done.getString(i));
                    sent = done.length();
                }
                JSONArray results = res.optJSONArray("results");
                if (results != null && results.length() > 0) {
                    JSONArray log = new JSONArray(read(c, "done.json", "[]"));
                    for (int i = 0; i < results.length(); i++) log.put(results.get(i));
                    JSONArray tail = new JSONArray();
                    for (int i = Math.max(0, log.length() - 50); i < log.length(); i++) tail.put(log.get(i));
                    write(c, "done.json", tail.toString());
                }
            }
            String snap = http(base + "/api/phone/snapshot", token, null);
            JSONObject js = new JSONObject(snap);           // проверяем, что пришёл целый ответ
            ctx = c.getApplicationContext();
            snap = takeLogins(js).toString();               // входы на сайты — в браузер приложения, из файла убираем
            write(c, "snapshot.json", snap);
            p.edit().putString("last_base", base).apply();   // откуда брать обновление приложения
            p.edit().putLong("snap_at", System.currentTimeMillis()).apply();
            return sent;
        } catch (Exception e) {
            return -1;
        }
    }

    /** Вход на сайты с компьютера (куки сессии) → в хранилище браузера приложения; в файле копии их не оставляем. */
    static android.content.Context ctx;
    static JSONObject takeLogins(JSONObject js) {
        JSONArray sites = js.optJSONArray("sites");
        if (sites == null) return js;
        android.webkit.CookieManager cm = null;
        try { cm = android.webkit.CookieManager.getInstance(); cm.setAcceptCookie(true); } catch (Throwable ignored) { }
        for (int i = 0; i < sites.length(); i++) {
            JSONObject s = sites.optJSONObject(i);
            if (s == null) continue;
            JSONArray ck = s.optJSONArray("cookies");
            if (ck != null && ck.length() > 0 && cm != null) {
                try {
                    String host = android.net.Uri.parse(s.optString("url")).getHost();
                    for (int k = 0; k < ck.length(); k++) {
                        JSONObject c = ck.getJSONObject(k);
                        String dom = c.optString("domain", host == null ? "" : host);
                        String d = dom.startsWith(".") ? dom.substring(1) : dom;
                        if (d.isEmpty()) continue;
                        cm.setCookie("https://" + d + "/", c.optString("name") + "=" + c.optString("value") + "; Domain=" + dom
                                + "; Path=" + c.optString("path", "/") + (c.optBoolean("secure") ? "; Secure" : ""));
                    }
                    s.put("pc_login", true);
                } catch (Throwable ignored) { }
            }
            JSONArray st = s.optJSONArray("storage");   // вход Портала ЭГЗ (localStorage) — в настройки приложения, в браузере подставится сам
            if (st != null && st.length() > 0 && ctx != null) {
                try {
                    android.content.SharedPreferences pr = ctx.getSharedPreferences("tb_ls", android.content.Context.MODE_PRIVATE);
                    android.content.SharedPreferences.Editor ed = pr.edit();
                    for (int k = 0; k < st.length(); k++) {
                        JSONObject o = st.getJSONObject(k);
                        ed.putString(o.optString("origin"), o.optJSONArray("items").toString());
                    }
                    ed.apply();
                    s.put("pc_login", true);
                } catch (Throwable ignored) { }
            }
            s.remove("storage");
            s.remove("cookies");     // в файле копии входов не храним
        }
        try { if (cm != null) cm.flush(); } catch (Throwable ignored) { }
        return js;
    }
}
