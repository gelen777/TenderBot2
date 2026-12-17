package kg.tenderbot.app;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.security.MessageDigest;

import org.json.JSONArray;
import org.json.JSONObject;

/**
 * Обновление приложения с GitHub, когда компьютера нет на связи.
 * Открытый репозиторий только с релизами (без кода): gelen777/TenderBot-releases.
 * Файл берётся только с github.com, сверяется с SHA256SUMS.txt из того же релиза;
 * Android дополнительно не поставит APK, подписанный чужим ключом.
 */
final class GitHubUpdate {
    static final String REPO = "gelen777/TenderBot-releases";

    private GitHubUpdate() {}

    static boolean ghHost(String url) {
        try {
            String h = new URL(url).getHost();
            return url.startsWith("https://") && h != null && (h.equals("github.com") || h.equals("api.github.com")
                    || h.endsWith(".github.com") || h.endsWith(".githubusercontent.com") || h.equals("cdn.jsdelivr.net"));
        } catch (Exception e) { return false; }
    }

    static byte[] get(String url, int max) throws Exception {
        for (int hop = 0; hop < 5; hop++) {
            if (!ghHost(url)) throw new Exception("адрес не с GitHub");   // cdn.jsdelivr.net — зеркало того же репозитория
            HttpURLConnection c = (HttpURLConnection) new URL(url).openConnection();
            c.setInstanceFollowRedirects(false);
            c.setConnectTimeout(15000);
            c.setReadTimeout(60000);
            c.setRequestProperty("User-Agent", "TenderBot-Android");
            c.setRequestProperty("Accept", url.contains("api.github.com") ? "application/vnd.github+json" : "application/octet-stream");
            int code = c.getResponseCode();
            if (code >= 300 && code < 400) { url = new URL(new URL(url), c.getHeaderField("Location")).toString(); continue; }
            if (code == 404) throw new Exception("релизов на GitHub пока нет");
            if (code != 200) throw new Exception("GitHub ответил кодом " + code);
            InputStream in = c.getInputStream();
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            byte[] b = new byte[16384]; int n;
            while ((n = in.read(b)) > 0) { out.write(b, 0, n); if (out.size() > max) throw new Exception("файл слишком большой"); }
            in.close();
            return out.toByteArray();
        }
        throw new Exception("слишком много перенаправлений");
    }

    static String ver(String tag) {
        java.util.regex.Matcher m = java.util.regex.Pattern.compile("(\\d+)\\.(\\d+)(?:\\.(\\d+))?").matcher(tag == null ? "" : tag);
        return m.find() ? m.group(1) + "." + m.group(2) + "." + (m.group(3) == null ? "0" : m.group(3)) : "";
    }

    static boolean newer(String a, String b) {
        String[] x = ver(a).split("\\."), y = ver(b).split("\\.");
        for (int i = 0; i < 3; i++) {
            int p = i < x.length && !x[i].isEmpty() ? Integer.parseInt(x[i]) : 0, q = i < y.length && !y[i].isEmpty() ? Integer.parseInt(y[i]) : 0;
            if (p != q) return p > q;
        }
        return false;
    }

    /** Основной способ: latest.json в репозитории (контрольная сумма внутри), файлы — в папке files/. */
    /** Где лежат файлы репозитория: GitHub и зеркало jsDelivr (если GitHub не открывается у оператора).
     *  Подменить файл через зеркало нельзя: APK сверяется с SHA-256, а Android не поставит APK с чужой подписью. */
    static final String[] BASES = {"https://raw.githubusercontent.com/" + REPO + "/main/", "https://cdn.jsdelivr.net/gh/" + REPO + "@main/"};

    /** Файл репозитория: сначала GitHub, при сбое — зеркало. */
    static byte[] repoFile(String path, int max) throws Exception {
        Exception first = null;
        for (String b : BASES) {
            try { return get(b + path, max); } catch (Exception e) { if (first == null) first = e; }
        }
        throw first;
    }

    static JSONObject manifest() throws Exception {
        Exception first = null;
        for (String b : BASES) {
            try { return manifest(b); } catch (Exception e) { if (first == null) first = e; }
        }
        throw first;
    }

    static JSONObject manifest(String raw) throws Exception {
        JSONObject j = new JSONObject(new String(get(raw + "latest.json?t=" + (System.currentTimeMillis() / 300000), 200000), "UTF-8"));
        JSONObject r = new JSONObject().put("version", ver(j.optString("version")));
        JSONObject a = j.optJSONObject("apk");
        if (a != null && a.optString("sha256").matches("[0-9a-fA-F]{64}"))
            r.put("apk", new JSONObject().put("name", a.optString("name")).put("sha256", a.optString("sha256").toLowerCase())
                    .put("url", raw + "files/" + java.net.URLEncoder.encode(a.optString("name"), "UTF-8").replace("+", "%20")));
        return r;
    }

    /** {version, apk:{name,url,sha256?}, sums?} последней версии. */
    static JSONObject latest() throws Exception {
        try { JSONObject m = manifest(); if (m.optString("version").length() > 0) return m; } catch (Exception ignored) { }
        return release();
    }

    static JSONObject release() throws Exception {
        JSONObject j = new JSONObject(new String(get("https://api.github.com/repos/" + REPO + "/releases/latest", 2000000), "UTF-8"));
        JSONObject r = new JSONObject().put("version", ver(j.optString("tag_name", j.optString("name"))));
        JSONArray as = j.optJSONArray("assets");
        for (int i = 0; as != null && i < as.length(); i++) {
            JSONObject a = as.getJSONObject(i);
            String n = a.optString("name");
            if (n.matches("(?i)TenderBot_\\d.*\\.apk")) r.put("apk", new JSONObject().put("name", n).put("url", a.optString("browser_download_url")));
            if (n.matches("(?i)SHA256SUMS(\\.txt)?")) r.put("sums", a.optString("browser_download_url"));
        }
        return r;
    }

    static void download(String current, File to) throws Exception {
        JSONObject r = latest();
        if (!newer(r.optString("version"), current)) throw new Exception("новой версии нет (на GitHub " + r.optString("version") + ")");
        JSONObject apk = r.optJSONObject("apk");
        if (apk == null) throw new Exception("в релизе нет файла приложения");
        String want = apk.optString("sha256", null);
        if (want == null && !r.has("sums")) throw new Exception("в релизе нет SHA256SUMS.txt — без проверки не ставлю");
        if (want == null) for (String line : new String(get(r.getString("sums"), 100000), "UTF-8").split("\\r?\\n")) {
            String[] p = line.trim().split("\\s+\\*?", 2);
            if (p.length == 2 && p[1].trim().equals(apk.getString("name")) && p[0].matches("[0-9a-fA-F]{64}")) want = p[0].toLowerCase();
        }
        if (want == null) throw new Exception("нет контрольной суммы для " + apk.getString("name"));
        byte[] data = get(apk.getString("url"), 150000000);
        MessageDigest md = MessageDigest.getInstance("SHA-256");
        StringBuilder sb = new StringBuilder();
        for (byte x : md.digest(data)) sb.append(String.format("%02x", x));
        if (!sb.toString().equals(want)) throw new Exception("файл не совпал с контрольной суммой — не ставлю");
        FileOutputStream out = new FileOutputStream(to);
        out.write(data);
        out.close();
    }
}
