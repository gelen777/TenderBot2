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
    private final java.util.Map<String, Object[]> reqs = new java.util.HashMap<>();   // что просили — чтобы повторить один раз на свежей странице
    private final java.util.Set<Object> retried = new java.util.HashSet<>();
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
            @JavascriptInterface public void bad(final String id, final String e) { h.post(new Runnable() { @Override public void run() { failed(id, e); } }); }
        }, "TBF");
        w.setWebViewClient(new WebViewClient() {
            @Override public void onPageFinished(WebView v, String url) {
                if (ready && navId != null) {   // страница перезагрузилась после поиска (JSF) — собираем результат
                    final String id = navId, js = navCollect;   // navId не сбрасываем: если сайт перезагрузит страницу ещё раз (выбор «50 на странице»), соберём снова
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
                // единственное исключение: «издатель неизвестен» (код 3) у сайтов с сертификатом Sectigo R36 — проверяем сами
                // вшитым корнем R46 (обычная проверка цепочки + адрес сайта). Любая другая ошибка — отказ.
                try {
                    java.security.cert.X509Certificate x = null;
                    if (android.os.Build.VERSION.SDK_INT >= 29) x = (java.security.cert.X509Certificate) e.getCertificate().getClass().getMethod("getX509Certificate").invoke(e.getCertificate());
                    if (x == null) {
                        byte[] b = android.net.http.SslCertificate.saveState(e.getCertificate()).getByteArray("x509-certificate");
                        if (b != null) x = (java.security.cert.X509Certificate) java.security.cert.CertificateFactory.getInstance("X.509").generateCertificate(new java.io.ByteArrayInputStream(b));
                    }
                    String host = android.net.Uri.parse(e.getUrl()).getHost();
                    if (e.getPrimaryError() == SslError.SSL_UNTRUSTED && Net.verifyLeaf(x, host)) { hd.proceed(); return; }
                } catch (Throwable ignored) { }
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
        // сайт грузится долго (реклама, счётчики) — через 40 с работаем с тем, что уже открылось
        h.postDelayed(new Runnable() { @Override public void run() {
            if (loading && !ready && w != null && fail == null) {
                loading = false; ready = true;
                for (Object[] o : new ArrayList<>(wait)) { if (o.length > 2) runScript((String) o[0], (String) o[2], (Done) o[1]); else Portal.this.run((String) o[0], (Done) o[1]); }
                wait.clear();
            }
        } }, 40000);
    }

    private void stop(String why) {
        fail = why; loading = false; ready = false;
        for (Object[] o : wait) ((Done) o[1]).done(err(why));
        wait.clear();
        for (Done d : cbs.values()) d.done(err(why));
        cbs.clear(); reqs.clear(); retried.clear();
        if (w != null) { w.destroy(); w = null; }
    }

    /** Скрипт или запрос упал (страница устарела: пропал интернет, сайт показал пустую страницу или ошибку) —
     *  один раз открываем сайт заново и повторяем; вторая ошибка уходит пользователю. */
    private void failed(String id, String e) {
        Object[] o = reqs.remove(id);
        if (o == null || retried.contains(o[1])) { give(id, err("портал: " + e)); return; }
        retried.add(o[1]);
        cbs.remove(id);
        if (id.equals(navId)) navId = null;
        wait.add(o);
        if (!loading) { ready = false; start(); }
    }

    private static boolean stale(String url) {
        return url == null || url.startsWith("about:") || url.startsWith("chrome-error:") || url.startsWith("data:");
    }

    private void give(String id, String text) {
        Object[] o = reqs.remove(id);
        if (o != null) retried.remove(o[1]);
        if (id.equals(navId)) navId = null;
        Done d = cbs.remove(id);
        if (d != null) { navId = null; d.done(text); }
    }

    private void run(String url, Done d) {
        final String id = "f" + (++n);
        cbs.put(id, d);
        reqs.put(id, new Object[]{url, d});
        String js = "fetch(" + JSONObject.quote(url) + ",{credentials:'include'})"
                + ".then(function(r){return r.text()}).then(function(t){TBF.ok(" + JSONObject.quote(id) + ",t)})"
                + ".catch(function(e){TBF.bad(" + JSONObject.quote(id) + ",String(e))})";
        w.evaluateJavascript(js, null);
        h.postDelayed(new Runnable() { @Override public void run() { reqs.remove(id); Done x = cbs.remove(id); if (x != null) { retried.remove(x); x.done(err("сайт не ответил за 3 минуты")); } } }, 180000);
    }

    /** Выполнить в странице сайта асинхронный скрипт (тело async-функции, возвращает строку).
     *  collect — скрипт сбора результата, если страница перезагрузится (обычная отправка формы). */
    private void runScript(String body, String collect, Done d) {
        final String id = "s" + (++n);
        cbs.put(id, d);
        reqs.put(id, new Object[]{body, d, collect});
        navId = id; navCollect = collect;
        w.evaluateJavascript("(async()=>{" + body + "})().then(function(t){TBF.ok(" + JSONObject.quote(id) + ",String(t))}).catch(function(e){TBF.bad(" + JSONObject.quote(id) + ",String(e))})", null);
        h.postDelayed(new Runnable() { @Override public void run() { reqs.remove(id); Done x = cbs.remove(id); if (x != null) { retried.remove(x); x.done(err("сайт не ответил за 4 минуты")); } } }, 240000);
    }

    void script(String body, String collect, Done d) {
        if (ready && w != null && stale(w.getUrl())) ready = false;   // на месте сайта пустая страница или ошибка — откроем заново
        if (ready && w != null) { runScript(body, collect, d); return; }
        wait.add(new Object[]{body, d, collect});
        if (!loading) start();
    }

    /** Новый поиск всегда на свежей странице сайта: старая страница через полчаса «протухает» (сайт отвечает пустым листом),
     *  а незаконченный прошлый поиск мешает новому — его останавливаем. */
    void fresh(String body, String collect, Done d) {
        for (Done x : new ArrayList<>(cbs.values())) x.done(err("прерван новым поиском"));
        for (Object[] o : wait) ((Done) o[1]).done(err("прерван новым поиском"));
        cbs.clear(); reqs.clear(); retried.clear(); wait.clear(); navId = null;
        wait.add(new Object[]{body, d, collect});
        ready = false; start();
    }

    /** Зайти на сайт заново (гостевой заход протух — сайт начал просить вход); запросы, пришедшие во время загрузки, подождут. */
    void restart() { if (!loading) start(); }

    /** Убрать сохранённые браузером файлы сайтов (если сайт однажды отдал обрывок скрипта, он больше не подхватится). */
    void clearCache() {
        try { if (w != null) w.clearCache(true); else { WebView t = new WebView(ctx); t.clearCache(true); t.destroy(); } } catch (Exception ignored) { }
    }

    /** Запрос к открытым данным портала через движок браузера. */
    void get(String url, Done d) {
        if (ready && w != null && stale(w.getUrl())) ready = false;
        if (ready && w != null) { run(url, d); return; }
        wait.add(new Object[]{url, d});
        if (!loading) start();
    }
}
