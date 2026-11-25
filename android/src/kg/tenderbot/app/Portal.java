package kg.tenderbot.app;

import android.annotation.SuppressLint;
import android.content.Context;
import android.net.http.SslError;
import android.os.Handler;
import android.os.Looper;
import android.webkit.JavascriptInterface;
import android.webkit.SslErrorHandler;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;

import org.json.JSONObject;

import java.util.ArrayList;
import java.util.List;

/**
 * Запасной путь к порталу ЭГЗ: невидимая страница браузера (WebView, движок Chrome).
 * Chrome сам докачивает недостающие сертификаты сайта, поэтому открывает портал там, где обычный запрос Android падает.
 * Проверка сертификата НЕ отключается: при ошибке сертификата запрос отменяется.
 * Все методы вызывать в главном потоке.
 */
public class Portal {
    public interface Done { void done(String text); }

    private final String[] steps;   // какие страницы открыть по порядку, чтобы сайт «пустил» (портал: главная; tenders.kg: главная → menu.php — вход гостем)
    private int step;
    private final Context ctx;
    private WebView w;
    private boolean ready, loading;
    private String fail;
    private final List<Object[]> wait = new ArrayList<>();
    private final java.util.Map<String, Done> cbs = new java.util.HashMap<>();
    private final Handler h = new Handler(Looper.getMainLooper());
    private int n;
    private String navId, navCollect;   // если скрипт поиска перезагрузил страницу — после загрузки собираем результат этим скриптом

    Portal(Context c) { this(c, "https://goszakupki.okmot.kg/public/home"); }
    Portal(Context c, String... steps) { ctx = c.getApplicationContext(); this.steps = steps; }

    private static String err(String msg) {
        try { return new JSONObject().put("error", msg).toString(); } catch (Exception e) { return "{\"error\":\"ошибка\"}"; }
    }

    @SuppressLint({"SetJavaScriptEnabled", "AddJavascriptInterface"})
    private void start() {
        loading = true; ready = false; fail = null;
        if (w != null) w.destroy();
        w = new WebView(ctx);
        WebSettings s = w.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        if (android.os.Build.VERSION.SDK_INT >= 21) s.setMixedContentMode(WebSettings.MIXED_CONTENT_COMPATIBILITY_MODE);
        w.addJavascriptInterface(new Object() {
            @JavascriptInterface public void ok(final String id, final String text) { h.post(new Runnable() { @Override public void run() { give(id, text); } }); }
            @JavascriptInterface public void bad(final String id, final String e) { h.post(new Runnable() { @Override public void run() { give(id, err("портал: " + e)); } }); }
        }, "TBF");
        w.setWebViewClient(new WebViewClient() {
            @Override public void onPageFinished(WebView v, String url) {
                if (ready && navId != null) {   // страница перезагрузилась после поиска (JSF) — собираем результат
                    final String id = navId, js = navCollect; navId = null;
                    v.evaluateJavascript("(async()=>{" + js + "})().then(function(t){TBF.ok(" + JSONObject.quote(id) + ",String(t))}).catch(function(e){TBF.bad(" + JSONObject.quote(id) + ",String(e))})", null);
                    return;
                }
                if (fail != null || ready) return;
                if (step + 1 < steps.length) { step++; v.loadUrl(steps[step]); return; }
                loading = false; ready = true;
                for (Object[] o : new ArrayList<>(wait)) { if (o.length > 2) runScript((String) o[0], (String) o[2], (Done) o[1]); else run((String) o[0], (Done) o[1]); }
                wait.clear();
            }
            @Override public void onReceivedSslError(WebView v, SslErrorHandler hd, SslError e) {
                hd.cancel();   // не доверяем сайту с неверным сертификатом
                String by = "";
                try { by = e.getCertificate().getIssuedBy().getDName(); } catch (Exception ignored) { }
                stop("сертификат сайта не прошёл проверку и в движке браузера (код " + e.getPrimaryError() + ", выдан: " + by + ")");
            }
            @Override public void onReceivedError(WebView v, WebResourceRequest r, WebResourceError e) {
                if (r != null && r.isForMainFrame()) stop("сайт не открылся: " + e.getDescription());
            }
            @SuppressWarnings("deprecation")
            @Override public void onReceivedError(WebView v, int code, String d, String url) {
                if (url != null && url.startsWith(steps[step])) stop("сайт не открылся: " + d);
            }
        });
        s.setUserAgentString("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36");
        step = 0;
        w.loadUrl(steps[0]);
        h.postDelayed(new Runnable() { @Override public void run() { if (loading && !ready) stop("портал не ответил за 30 секунд"); } }, 30000);
    }

    private void stop(String why) {
        fail = why; loading = false; ready = false;
        for (Object[] o : wait) ((Done) o[1]).done(err(why));
        wait.clear();
        for (Done d : cbs.values()) d.done(err(why));
        cbs.clear();
        if (w != null) { w.destroy(); w = null; }
    }

    private void give(String id, String text) {
        if (id.equals(navId)) navId = null;
        Done d = cbs.remove(id);
        if (d != null) d.done(text);
    }

    private void run(String url, Done d) {
        final String id = "f" + (++n);
        cbs.put(id, d);
        String js = "fetch(" + JSONObject.quote(url) + ",{credentials:'include'})"
                + ".then(function(r){return r.text()}).then(function(t){TBF.ok(" + JSONObject.quote(id) + ",t)})"
                + ".catch(function(e){TBF.bad(" + JSONObject.quote(id) + ",String(e))})";
        w.evaluateJavascript(js, null);
        h.postDelayed(new Runnable() { @Override public void run() { Done x = cbs.remove(id); if (x != null) x.done(err("портал не ответил за 30 секунд")); } }, 30000);
    }

    /** Выполнить в странице сайта асинхронный скрипт (тело async-функции, возвращает строку).
     *  collect — скрипт сбора результата, если страница перезагрузится (обычная отправка формы). */
    private void runScript(String body, String collect, Done d) {
        final String id = "s" + (++n);
        cbs.put(id, d);
        navId = id; navCollect = collect;
        w.evaluateJavascript("(async()=>{" + body + "})().then(function(t){TBF.ok(" + JSONObject.quote(id) + ",String(t))}).catch(function(e){TBF.bad(" + JSONObject.quote(id) + ",String(e))})", null);
        h.postDelayed(new Runnable() { @Override public void run() { Done x = cbs.remove(id); if (x != null) x.done(err("сайт не ответил за 45 секунд")); } }, 45000);
    }

    void script(String body, String collect, Done d) {
        if (ready && w != null) { runScript(body, collect, d); return; }
        wait.add(new Object[]{body, d, collect});
        if (!loading) start();
    }

    /** Запрос к открытым данным портала через движок браузера. */
    void get(String url, Done d) {
        if (ready && w != null) { run(url, d); return; }
        wait.add(new Object[]{url, d});
        if (!loading) start();
    }
}
