package kg.tenderbot.app;

import android.content.Context;
import android.content.SharedPreferences;

import java.math.BigInteger;
import java.security.KeyFactory;
import java.security.MessageDigest;
import java.security.PublicKey;
import java.security.Signature;
import java.security.spec.RSAPublicKeySpec;
import java.util.ArrayList;
import java.util.Collections;
import java.util.Iterator;
import java.util.List;
import java.util.Locale;

import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;

import org.json.JSONArray;
import org.json.JSONObject;

/**
 * Вход по аккаунту — так же, как в программе на ПК (app/accounts.py):
 * подписанный список accounts.json в gelen777/TenderBot-releases (только хэши логинов и паролей),
 * проверка при входе и раз в час, без интернета — 7 дней с последней удачной проверки.
 */
final class Account {
    private static final String URL = "https://raw.githubusercontent.com/" + GitHubUpdate.REPO + "/main/accounts.json";
    private static final long REFRESH_MS = 3600_000L, OFFLINE_MS = 7L * 86400_000L;
    private static final BigInteger N = new BigInteger("b95950485b11eead03a83a8b33d3e315ef97616a00f8201a6b6374ed852d52c0d1ff0e0ead45440ff89bdd09e4ac5afd790bd92dbfcefd2145bbaf39b66948e7586d489140f9bfcee5a8640f6f09f7c5d6bbad162384fe94000e11550c154bcdf401da4264fcac41f6696d44aead4edae33adfb1005761756cea989b319e506232299c4dfdd688e105f65ebbe256a26c9433d99eb2d66e5f894d6bce337b5310682b27f535649294059a352d64d83779ae81bf6a4ed16452eb857a8da272417bea740cdae73c95ae820506d0248a68c74464f76a52576d7006c1b5376b022f326b8c8694dd9e337fe06b0035f12aeafd6b01356b159c1d8d3b6d25b0caa58bab", 16);
    private static final BigInteger E = BigInteger.valueOf(65537);
    private static volatile long lastTry = 0;
    static volatile String lastError = "";

    private Account() {}

    private static SharedPreferences p(Context c) { return c.getSharedPreferences("account", Context.MODE_PRIVATE); }

    static String norm(String s) { return s == null ? "" : s.trim().toLowerCase(Locale.ROOT); }

    static String hex(byte[] b) {
        StringBuilder sb = new StringBuilder();
        for (byte x : b) sb.append(String.format("%02x", x & 0xff));
        return sb.toString();
    }

    static String hmac(String key, String msg) throws Exception {
        Mac mac = Mac.getInstance("HmacSHA256");
        mac.init(new SecretKeySpec(key.getBytes("UTF-8"), "HmacSHA256"));
        return hex(mac.doFinal(msg.getBytes("UTF-8")));
    }

    /** Общий секрет телефона и компьютера одного аккаунта (из пароля; в открытом списке его нет). */
    static String linkKey(String password, String login) throws Exception { return hmac(password, "tenderbot-link:" + norm(login)); }
    static String lk(Context c) { return p(c).getString("lk", ""); }
    static String phoneToken(Context c) throws Exception { String k = lk(c); return k.isEmpty() ? "" : hmac(k, "phone-token"); }
    static String topic(Context c) throws Exception {
        String k = lk(c);
        return k.isEmpty() ? "" : "tb-acc-" + hex(MessageDigest.getInstance("SHA-256").digest(("topic:" + k).getBytes("UTF-8"))).substring(0, 28);
    }

    static String loginId(String login) throws Exception {
        return hex(MessageDigest.getInstance("SHA-256").digest(("tenderbot:" + norm(login)).getBytes("UTF-8"))).substring(0, 32);
    }

    /** PBKDF2-HMAC-SHA256, 32 байта (как hashlib.pbkdf2_hmac). Вручную — встроенный есть только с Android 8. */
    static String pbkdf2(String password, String saltHex, int iter) throws Exception {
        Mac mac = Mac.getInstance("HmacSHA256");
        mac.init(new SecretKeySpec(password.getBytes("UTF-8"), "HmacSHA256"));
        byte[] salt = new BigInteger("10" + saltHex, 16).toByteArray();
        salt = java.util.Arrays.copyOfRange(salt, salt.length - saltHex.length() / 2, salt.length);
        mac.update(salt);
        byte[] u = mac.doFinal(new byte[]{0, 0, 0, 1});
        byte[] t = u.clone();
        for (int i = 1; i < iter; i++) {
            u = mac.doFinal(u);
            for (int k = 0; k < t.length; k++) t[k] ^= u[k];
        }
        return hex(t);
    }

    // ---- то, что подписано: JSON без "sig", ключи по алфавиту, без пробелов (как json.dumps(sort_keys, separators))
    private static void canon(Object v, StringBuilder sb) throws Exception {
        if (v instanceof JSONObject) {
            JSONObject o = (JSONObject) v;
            List<String> keys = new ArrayList<>();
            for (Iterator<String> it = o.keys(); it.hasNext(); ) keys.add(it.next());
            Collections.sort(keys);
            sb.append('{');
            boolean first = true;
            for (String k : keys) {
                if (!first) sb.append(',');
                first = false;
                str(k, sb);
                sb.append(':');
                canon(o.get(k), sb);
            }
            sb.append('}');
        } else if (v instanceof JSONArray) {
            JSONArray a = (JSONArray) v;
            sb.append('[');
            for (int i = 0; i < a.length(); i++) { if (i > 0) sb.append(','); canon(a.get(i), sb); }
            sb.append(']');
        } else if (v instanceof String) str((String) v, sb);
        else if (v instanceof Boolean) sb.append(((Boolean) v) ? "true" : "false");
        else if (v instanceof Integer || v instanceof Long) sb.append(v.toString());
        else if (v == JSONObject.NULL) sb.append("null");
        else throw new Exception("неожиданное значение в списке аккаунтов");
    }

    private static void str(String s, StringBuilder sb) {
        sb.append('"');
        for (int i = 0; i < s.length(); i++) {
            char ch = s.charAt(i);
            switch (ch) {
                case '"': sb.append("\\\""); break;
                case '\\': sb.append("\\\\"); break;
                case '\n': sb.append("\\n"); break;
                case '\r': sb.append("\\r"); break;
                case '\t': sb.append("\\t"); break;
                case '\b': sb.append("\\b"); break;
                case '\f': sb.append("\\f"); break;
                default:
                    if (ch < 0x20) sb.append(String.format("\\u%04x", (int) ch)); else sb.append(ch);
            }
        }
        sb.append('"');
    }

    static JSONObject valid(String text) {
        try {
            JSONObject doc = new JSONObject(text);
            if (doc.optJSONArray("accounts") == null) return null;
            byte[] sig = android.util.Base64.decode(doc.optString("sig"), android.util.Base64.DEFAULT);
            JSONObject body = new JSONObject(text);
            body.remove("sig");
            StringBuilder sb = new StringBuilder();
            canon(body, sb);
            PublicKey key = KeyFactory.getInstance("RSA").generatePublic(new RSAPublicKeySpec(N, E));
            Signature s = Signature.getInstance("SHA256withRSA");
            s.initVerify(key);
            s.update(sb.toString().getBytes("UTF-8"));
            return s.verify(sig) ? doc : null;
        } catch (Exception e) { return null; }
    }

    /** Скачать свежий список (в фоне). true — скачан и подпись верна. */
    static boolean refresh(Context c, boolean force) {
        long now = System.currentTimeMillis();
        if (!force && now - lastTry < 60_000) return false;
        lastTry = now;
        try {
            String text = new String(GitHubUpdate.repoFile("accounts.json?t=" + now, 2_000_000), "UTF-8");   // подпись проверяется ниже — зеркало подделать не может
            JSONObject doc = valid(text);
            if (doc == null) { lastError = "подпись списка аккаунтов не сходится"; return false; }
            JSONObject old = valid(p(c).getString("doc", ""));
            if (old != null && doc.optLong("issued") < old.optLong("issued")) text = p(c).getString("doc", "");   // старый список не подсунуть
            p(c).edit().putString("doc", text).putLong("checked", now).apply();
            lastError = "";
            return true;
        } catch (Exception e) {
            lastError = String.valueOf(e.getMessage());
            return false;
        }
    }

    private static JSONObject find(JSONObject doc, String login) throws Exception {
        if (doc == null) return null;
        String id = loginId(login);
        JSONArray a = doc.getJSONArray("accounts");
        for (int i = 0; i < a.length(); i++) if (id.equals(a.getJSONObject(i).optString("id"))) return a.getJSONObject(i);
        return null;
    }

    /** Вход. Возвращает "" при успехе или текст ошибки. Долго (~1–3 с) — вызывать не в главном потоке. */
    static String login(Context c, String login, String password) {
        try {
            refresh(c, true);
            JSONObject doc = valid(p(c).getString("doc", ""));
            if (doc == null) return "Не удалось получить список аккаунтов. Проверьте интернет и попробуйте ещё раз." + (lastError.isEmpty() ? "" : " (" + lastError + ")");
            JSONObject a = find(doc, login);
            if (a == null || !pbkdf2(password, a.getString("salt"), a.optInt("iter", 200000)).equals(a.getString("hash"))) {
                Thread.sleep(1000);
                return "Неверный логин или пароль.";
            }
            if (a.optBoolean("disabled")) return "Этот аккаунт отключён. Свяжитесь с тем, кто его выдал.";
            p(c).edit().putString("login", norm(login)).putString("pw", a.getString("hash").substring(0, 16))
                    .putString("lk", linkKey(password, login)).apply();
            return "";
        } catch (Exception e) { return "Ошибка входа: " + e.getMessage(); }
    }

    static void logout(Context c) { p(c).edit().remove("login").remove("pw").remove("lk").apply(); }

    static boolean ok(Context c) { return status(c).optBoolean("ok"); }

    /** Можно ли работать сейчас: {"ok":true,"login":…,"checked":…,"days_left":…} или {"ok":false,"msg":…}. */
    static JSONObject status(final Context c) {
        JSONObject r = new JSONObject();
        try {
            final SharedPreferences sp = p(c);
            String login = sp.getString("login", "");
            if (login.isEmpty()) return r.put("ok", false).put("reason", "login");
            long checked = sp.getLong("checked", 0), age = System.currentTimeMillis() - checked;
            if (age > REFRESH_MS) new Thread(new Runnable() { @Override public void run() { refresh(c, false); } }).start();
            JSONObject a = find(valid(sp.getString("doc", "")), login);
            if (a == null) { logout(c); return r.put("ok", false).put("reason", "gone").put("msg", "Аккаунт больше не действует. Войдите заново."); }
            if (a.optBoolean("disabled")) return r.put("ok", false).put("reason", "disabled").put("login", login).put("msg", "Аккаунт отключён. Свяжитесь с тем, кто его выдал.");
            if (!a.getString("hash").startsWith(sp.getString("pw", "-"))) { logout(c); return r.put("ok", false).put("reason", "login").put("msg", "Пароль аккаунта сменили. Войдите с новым паролем."); }
            if (age > OFFLINE_MS) return r.put("ok", false).put("reason", "offline").put("login", login).put("msg", "Приложение 7 дней не могло проверить аккаунт. Подключите интернет.");
            return r.put("ok", true).put("login", login)
                    .put("checked", new java.text.SimpleDateFormat("dd.MM.yyyy HH:mm", Locale.ROOT).format(new java.util.Date(checked)))
                    .put("days_left", Math.max(0, Math.round((OFFLINE_MS - age) / 8640000.0) / 10.0));
        } catch (Exception e) {
            try { return r.put("ok", false).put("reason", "login").put("msg", String.valueOf(e.getMessage())); } catch (Exception x) { return r; }
        }
    }
}
