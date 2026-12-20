package kg.tenderbot.app;

import android.app.Activity;
import android.app.AlertDialog;
import android.app.DownloadManager;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Environment;
import android.text.InputType;
import android.util.TypedValue;
import android.view.Gravity;
import android.view.KeyEvent;
import android.view.View;
import android.view.ViewGroup;
import android.view.Window;
import android.view.inputmethod.EditorInfo;
import android.webkit.CookieManager;
import android.webkit.DownloadListener;
import android.webkit.JavascriptInterface;
import android.webkit.URLUtil;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;

/**
 * TenderBot для Android. Подключается к программе TenderBot на компьютере
 * по Wi-Fi или через интернет (QR-код в программе: Настройки → Телефон).
 */
public class MainActivity extends Activity {
    private static final int DARK = 0xFF17231F, ACC = 0xFF0F6E56, LIGHT = 0xFFF3F5F2, MUTED = 0xFF8FA39B;
    private static final int FILE_REQ = 7;

    private SharedPreferences prefs;
    private FrameLayout root;
    private WebView web;
    private ProgressBar progress;
    private ValueCallback<Uri[]> fileCallback;
    private boolean showingError = false;
    private String base = "";
    private boolean retried = false;
    private boolean local = false;          // экран «без компьютера»
    private Portal portal, tkPortal;
    private final java.util.Map<String, Portal> poppPortals = new java.util.HashMap<>();               // портал ЭГЗ через движок браузера
    private boolean inSetup = false;        // экран подключения
    private boolean canGoLocal() { return Link.configured(this) || !Store.snapshot(this).isEmpty() || prefs.getString("lan", "").length() > 0; }

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        Net.init(this);
        prefs = Link.prefs(this);
        Window w = getWindow();
        if (Build.VERSION.SDK_INT >= 21) {
            w.setStatusBarColor(DARK);
            w.setNavigationBarColor(DARK);
        }
        root = new FrameLayout(this);
        root.setBackgroundColor(LIGHT);
        setContentView(root);
        Poller.schedule(this);
        pendingTid = getIntent() != null ? getIntent().getStringExtra("tid") : null;
        Uri data = getIntent() != null ? getIntent().getData() : null;
        if (!Account.ok(this)) { showLocal(); return; }   // сначала вход в аккаунт (экран входа — в телефонном виде)
        if (data != null && data.getPath() != null && data.getPath().startsWith("/m/connect")) pairWith(data);
        else if (Link.configured(this)) connect();
        else showLocal();
    }

    /** Подключение по ссылке из QR-кода. */
    private void pairWith(final Uri link) {
        showWait("Подключаюсь к компьютеру…");
        new Thread(new Runnable() { @Override public void run() {
            final String err = Link.pair(getApplicationContext(), link);
            final String b = err == null ? Link.pick(getApplicationContext()) : null;
            runOnUiThread(new Runnable() { @Override public void run() {
                if (err != null) showSetup(err);
                else if (b == null) showOffline();
                else { Toast.makeText(MainActivity.this, "Телефон подключён ✓", Toast.LENGTH_SHORT).show(); goOnline(b); }
            } });
        } }).start();
    }

    /** Выбираем путь: Wi-Fi или интернет. */
    private void connect() {
        if (!Account.ok(this)) { showLocal(); return; }
        if (true) {   // с 1.33 всегда один телефонный вид: компьютер работает в фоне
            // телефонный вид: экран открывается сразу, компьютер ищем в фоне — без заставки «Подключаюсь…»
            if (web == null || !local) showLocal();
            new Thread(new Runnable() { @Override public void run() {
                final String b = Link.pick(getApplicationContext());
                if (b != null) runOnUiThread(new Runnable() { @Override public void run() { if (local && !isFinishing()) goOnline(b); } });
            } }).start();
            return;
        }
        showWait("Подключаюсь к компьютеру…");
        new Thread(new Runnable() { @Override public void run() {
            final String b = Link.pick(getApplicationContext());
            runOnUiThread(new Runnable() { @Override public void run() {
                if (b == null) showOffline(); else goOnline(b);
            } });
        } }).start();
    }

    private void showWait(String msg) {
        showingError = false;
        root.removeAllViews();
        if (web != null) { web.destroy(); web = null; }
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setGravity(Gravity.CENTER);
        box.setBackgroundColor(DARK);
        ProgressBar pb = new ProgressBar(this);
        box.addView(pb);
        TextView t = text(msg, 17, Color.WHITE, false);
        t.setGravity(Gravity.CENTER);
        box.addView(t, lp(16));
        root.addView(box, new FrameLayout.LayoutParams(-1, -1));
    }

    private String pendingTid;

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        Uri data = intent.getData();
        if (data != null && data.getPath() != null && data.getPath().startsWith("/m/connect")) { pairWith(data); return; }
        String tid = intent.getStringExtra("tid");
        if (tid != null && web != null) showTender(tid); else pendingTid = tid;
    }

    /** Нажали на уведомление — открываем итоги этого тендера. */
    private void showTender(String tid) {
        if ("#finds".equals(tid)) { // новые находки автопоиска
            web.evaluateJavascript("(function(){if(window.go)go('finds')})()", null);
            return;
        }
        String safe = tid.replace("\\", "").replace("'", "");
        web.evaluateJavascript("(function(){if(window.openOpening){go('res');openOpening('" + safe + "',true)}})()", null);
    }

    @Override
    protected void onResume() {
        super.onResume();
        final String cur = base;
        final boolean open = web != null && !showingError;
        new Thread(new Runnable() { @Override public void run() {
            // вернулись в приложение, а сеть сменилась (ушли из дома / пришли домой) — переподключаемся
            if (open && !cur.isEmpty()) {
                String lan = prefs.getString("lan", "");
                boolean better = cur.startsWith("https://") && Link.alive(lan, 1200);
                if (better || !Link.alive(cur, 6000)) {
                    runOnUiThread(new Runnable() { @Override public void run() { retried = false; connect(); } });
                }
            }
            try { Poller.poll(getApplicationContext()); } catch (Throwable ignored) { }
        } }).start();
    }

    private int dp(float v) {
        return (int) TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, v, getResources().getDisplayMetrics());
    }

    private GradientDrawable rounded(int color, float r) {
        GradientDrawable g = new GradientDrawable();
        g.setColor(color);
        g.setCornerRadius(dp(r));
        return g;
    }

    private TextView text(String s, float sp, int color, boolean bold) {
        TextView t = new TextView(this);
        t.setText(s);
        t.setTextSize(TypedValue.COMPLEX_UNIT_SP, sp);
        t.setTextColor(color);
        if (bold) t.setTypeface(Typeface.DEFAULT_BOLD);
        return t;
    }

    private EditText field(String hint, String value, int type) {
        EditText e = new EditText(this);
        e.setHint(hint);
        e.setText(value);
        e.setInputType(type);
        e.setSingleLine(true);
        e.setTextSize(TypedValue.COMPLEX_UNIT_SP, 20);
        e.setTextColor(DARK);
        e.setHintTextColor(0xFF9AA8A2);
        e.setBackground(rounded(Color.WHITE, 12));
        e.setPadding(dp(16), dp(14), dp(16), dp(14));
        return e;
    }

    private LinearLayout.LayoutParams lp(int top) {
        LinearLayout.LayoutParams p = new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        p.topMargin = dp(top);
        return p;
    }

    /** Экран подключения к компьютеру. */
    private void showSetup(String error) {
        showingError = false;
        inLogin = false;
        root.removeAllViews();
        if (web != null) { web.destroy(); web = null; }
        ScrollView sv = new ScrollView(this);
        sv.setBackgroundColor(DARK);
        sv.setFillViewport(true);
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setGravity(Gravity.CENTER_VERTICAL);
        box.setPadding(dp(24), dp(40), dp(24), dp(40));
        sv.addView(box, new ScrollView.LayoutParams(-1, -1));

        inSetup = true;
        if (canGoLocal()) {   // есть куда вернуться — экран «без компьютера»
            Button back = new Button(this);
            back.setText("←  Назад");
            back.setAllCaps(false);
            back.setTextSize(TypedValue.COMPLEX_UNIT_SP, 16);
            back.setTextColor(Color.WHITE);
            back.setBackground(rounded(0xFF24332E, 12));
            back.setOnClickListener(new View.OnClickListener() { @Override public void onClick(View v) { inSetup = false; showLocal(); } });
            LinearLayout.LayoutParams bp = new LinearLayout.LayoutParams(-2, dp(46));
            bp.bottomMargin = dp(18);
            box.addView(back, bp);
        }

        TextView title = text("TenderBot", 32, Color.WHITE, true);
        box.addView(title);
        box.addView(text("Поиск тендеров zakupki.gov.kg и подготовка документов", 15, 0xFFB9C6C1, false), lp(4));

        TextView how = text("Как подключиться:\n1. На компьютере: TenderBot → Настройки → «📱 Телефон» → «Включить».\n"
                + "2. Проще всего — наведите камеру телефона на QR-код и выберите «TenderBot».\n"
                + "   QR «по Wi-Fi» — если телефон в той же сети, QR «через интернет» — откуда угодно.\n"
                + "3. Или впишите ниже адрес и код (только по Wi-Fi), либо вставьте ссылку «через интернет».", 14, 0xFFCFD9D5, false);
        how.setLineSpacing(0, 1.25f);
        how.setBackground(rounded(0xFF24332E, 12));
        how.setPadding(dp(14), dp(12), dp(14), dp(12));
        box.addView(how, lp(22));

        if (error != null) {
            TextView err = text(error, 14, Color.WHITE, false);
            err.setBackground(rounded(0xFF7A2620, 12));
            err.setPadding(dp(14), dp(10), dp(14), dp(10));
            box.addView(err, lp(14));
        }

        box.addView(text("Адрес компьютера или ссылка", 14, MUTED, true), lp(20));
        String lanNow = prefs.getString("lan", "").replace("http://", "");
        final EditText addr = field("например 192.168.1.5:8766", lanNow, InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        box.addView(addr, lp(6));
        box.addView(text("Код доступа (6 цифр)", 14, MUTED, true), lp(16));
        final EditText code = field("••••••", "", InputType.TYPE_CLASS_NUMBER);
        code.setGravity(Gravity.CENTER);
        code.setLetterSpacing(0.4f);
        code.setImeOptions(EditorInfo.IME_ACTION_GO);
        box.addView(code, lp(6));

        Button go = new Button(this);
        go.setText("Подключиться");
        go.setAllCaps(false);
        go.setTextSize(TypedValue.COMPLEX_UNIT_SP, 18);
        go.setTextColor(Color.WHITE);
        go.setTypeface(Typeface.DEFAULT_BOLD);
        go.setBackground(rounded(0xFF2E9B78, 12));
        LinearLayout.LayoutParams gp = lp(22);
        gp.height = dp(56);
        box.addView(go, gp);

        final View.OnClickListener connect = new View.OnClickListener() {
            @Override public void onClick(View v) {
                String raw = addr.getText().toString().trim();
                if (raw.contains("/m/connect")) {
                    pairWith(Uri.parse(raw.startsWith("http") ? raw : "https://" + raw));
                    return;
                }
                if (raw.startsWith("https://")) {
                    showSetup("Через интернет вход по коду закрыт для защиты. Вставьте полную ссылку («Скопировать ссылку» на компьютере) или наведите камеру на QR-код «через интернет».");
                    return;
                }
                String a = raw.replace("http://", "");
                while (a.endsWith("/")) a = a.substring(0, a.length() - 1);
                if (a.isEmpty()) { Toast.makeText(MainActivity.this, "Впишите адрес компьютера", Toast.LENGTH_SHORT).show(); return; }
                if (!a.contains(":")) a = a + ":8766";
                prefs.edit().putString("lan", "http://" + a).apply();
                openWeb("http://" + a, code.getText().toString().trim());
            }
        };
        go.setOnClickListener(connect);
        code.setOnEditorActionListener(new TextView.OnEditorActionListener() {
            @Override public boolean onEditorAction(TextView v, int actionId, KeyEvent e) { connect.onClick(v); return true; }
        });
        root.addView(sv);
    }

    /** Основной экран — интерфейс программы с компьютера. */
    private void openWeb(final String addr, String code) {
        showingError = false;
        inSetup = false;
        root.removeAllViews();
        if (web != null) { web.destroy(); web = null; }
        web = new WebView(this);
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setLoadWithOverviewMode(true);
        s.setUseWideViewPort(true);
        s.setSupportZoom(false);
        s.setTextZoom(100);
        s.setMediaPlaybackRequiresUserGesture(true);
        CookieManager.getInstance().setAcceptCookie(true);
        if (Build.VERSION.SDK_INT >= 21) CookieManager.getInstance().setAcceptThirdPartyCookies(web, false);

        base = addr;
        String token = prefs.getString("token", "");
        if (!token.isEmpty()) CookieManager.getInstance().setCookie(base, "tbk=" + token + "; path=/");
        web.setWebViewClient(new WebViewClient() {
            @Override public boolean shouldOverrideUrlLoading(WebView v, String url) {
                if (url.startsWith(base) || ours(url)) return false;
                try { startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(url))); } catch (Exception ignored) { }
                return true; // сайты закупок и внешние ссылки — в обычном браузере
            }
            @Override public void onPageFinished(WebView v, String url) {
                progress.setVisibility(View.GONE);
                CookieManager.getInstance().flush();
                String ck = CookieManager.getInstance().getCookie(base);
                if (ck != null && ck.contains("tbk=")) {
                    String t = ck.substring(ck.indexOf("tbk=") + 4);
                    if (t.contains(";")) t = t.substring(0, t.indexOf(';'));
                    if (!t.trim().isEmpty() && !t.trim().equals(prefs.getString("token", ""))) prefs.edit().putString("token", t.trim()).apply();
                }
                if (url.startsWith(base) && !url.contains("/m/")) retried = false;
                if (pendingTid != null && url.startsWith(base) && !url.contains("/m/login")) {
                    final String t = pendingTid; pendingTid = null;
                    v.postDelayed(new Runnable() { @Override public void run() { showTender(t); } }, 1500);
                }
            }
            @Override public void onReceivedError(WebView v, WebResourceRequest req, WebResourceError err) {
                if (Build.VERSION.SDK_INT >= 23 && req.isForMainFrame()) lost();
            }
            @Override public void onReceivedError(WebView v, int errorCode, String description, String failingUrl) {
                if (Build.VERSION.SDK_INT < 23 && failingUrl != null && failingUrl.startsWith(base)) lost();
            }
        });
        web.setWebChromeClient(new WebChromeClient() {
            @Override public boolean onShowFileChooser(WebView v, ValueCallback<Uri[]> cb, FileChooserParams params) {
                if (fileCallback != null) fileCallback.onReceiveValue(null);
                fileCallback = cb;
                Intent i = new Intent(Intent.ACTION_GET_CONTENT);
                i.addCategory(Intent.CATEGORY_OPENABLE);
                i.setType("*/*");
                i.putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true);
                try { startActivityForResult(Intent.createChooser(i, "Выберите файл"), FILE_REQ); }
                catch (Exception e) { fileCallback = null; return false; }
                return true;
            }
            @Override public void onProgressChanged(WebView v, int p) {
                progress.setVisibility(p < 100 ? View.VISIBLE : View.GONE);
                progress.setProgress(p);
            }
        });
        web.setDownloadListener(new DownloadListener() {
            @Override public void onDownloadStart(String url, String ua, String cd, String mime, long len) {
                try {
                    DownloadManager.Request r = new DownloadManager.Request(Uri.parse(url));
                    r.addRequestHeader("Cookie", CookieManager.getInstance().getCookie(url));
                    r.addRequestHeader("User-Agent", ua);
                    String name = URLUtil.guessFileName(url, cd, mime);
                    if (url.contains("/api/download/")) {
                        name = Uri.decode(url.substring(url.lastIndexOf('/') + 1));
                    }
                    r.setTitle(name);
                    r.setDescription("TenderBot — пакет документов");
                    r.setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED);
                    r.setDestinationInExternalPublicDir(Environment.DIRECTORY_DOWNLOADS, "TenderBot/" + name);
                    ((DownloadManager) getSystemService(Context.DOWNLOAD_SERVICE)).enqueue(r);
                    Toast.makeText(MainActivity.this, "Скачивается в «Загрузки/TenderBot»: " + name, Toast.LENGTH_LONG).show();
                } catch (Exception e) {
                    Toast.makeText(MainActivity.this, "Не удалось скачать: " + e.getMessage(), Toast.LENGTH_LONG).show();
                }
            }
        });

        progress = new ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal);
        progress.setMax(100);
        progress.setProgressTintList(android.content.res.ColorStateList.valueOf(0xFF2E9B78));
        root.addView(web, new FrameLayout.LayoutParams(-1, -1));
        root.addView(progress, new FrameLayout.LayoutParams(-1, dp(4), Gravity.TOP));

        if (code != null && !code.isEmpty()) web.loadUrl(base + "/m/login?code=" + Uri.encode(code));
        else web.loadUrl(base + "/");
        local = false;
        syncLater(addr, 4000);
        if ("inet".equals(prefs.getString("via", "")) && base.startsWith("https://"))
            Toast.makeText(this, "🌐 Подключено через интернет", Toast.LENGTH_SHORT).show();
    }

    private boolean ours(String url) {
        String lan = prefs.getString("lan", ""), inet = prefs.getString("inet", "");
        return (!lan.isEmpty() && url.startsWith(lan)) || (!inet.isEmpty() && url.startsWith(inet));
    }

    /** Связь пропала (сменилась сеть: ушли из дома, Wi-Fi → мобильный интернет) — пробуем другой путь. */
    private void lost() {
        if (showingError) return;
        if (!retried) { retried = true; connect(); return; }
        showOffline();
    }

    /** Отправить указания с телефона и обновить копию данных (в фоне). */
    private void syncLater(final String addr, final long delay) {
        new Thread(new Runnable() { @Override public void run() {
            try { Thread.sleep(delay); } catch (InterruptedException ignored) { }
            final int sent = Store.sync(getApplicationContext(), addr);
            runOnUiThread(new Runnable() { @Override public void run() { offerUpdate(); } });
            if (sent > 0) runOnUiThread(new Runnable() { @Override public void run() {
                Toast.makeText(MainActivity.this, "📤 Указания с телефона переданы на компьютер: " + sent, Toast.LENGTH_LONG).show();
            } });
        } }).start();
    }

    /** Мост для экрана «без компьютера». */
    /* Сайт закупок показываем как есть, светлым. Тёмная тема телефона «перекрашивала» его сама
       и часть строк (серые) становилась белым текстом на белом — не прочитать (ГОКЗ, дата публикации). */
    static final String LIGHT_JS = "(function(){try{var m=document.querySelector('meta[name=color-scheme]');if(!m){m=document.createElement('meta');m.name='color-scheme';(document.head||document.documentElement).appendChild(m)}m.content='only light';"
            + "if(!document.getElementById('tbLight')){var s=document.createElement('style');s.id='tbLight';s.textContent=':root{color-scheme:only light!important}';(document.head||document.documentElement).appendChild(s)}}catch(e){}})()";

    static void noDark(WebView w) {
        try { View.class.getMethod("setForceDarkAllowed", boolean.class).invoke(w, false); } catch (Throwable ignored) { }       // Android 10+
        try { WebSettings.class.getMethod("setForceDark", int.class).invoke(w.getSettings(), 0); } catch (Throwable ignored) { }  // FORCE_DARK_OFF
        try { WebSettings.class.getMethod("setAlgorithmicDarkening", boolean.class).invoke(w.getSettings(), false); } catch (Throwable ignored) { } // Android 13+
    }

    public class Bridge {
        @JavascriptInterface public String snapshot() { return Store.snapshot(getApplicationContext()); }
        @JavascriptInterface public String queue() { return Store.queue(getApplicationContext()); }
        @JavascriptInterface public String done() { return Store.read(getApplicationContext(), "done.json", "[]"); }
        @JavascriptInterface public void add(String json) {
            Store.add(getApplicationContext(), json);
            if (onlineBase != null) runOnUiThread(new Runnable() { @Override public void run() { syncNow(); } });
        }
        @JavascriptInterface public boolean online() { return onlineBase != null; }
        @JavascriptInterface public String pcBase() { return onlineBase == null ? "" : onlineBase; }
        /** «⏹ Остановить поиск на компьютере» (только этот адрес). Ответ — в window.__cb(id, json). */
        /** Документы пакетов на компьютере: GET/POST только к /api/docs/… Ответ — в window.__cb(id, текст). */
        @JavascriptInterface public void pc(final String method, final String path, final String body, final String id) {
            new Thread(new Runnable() { @Override public void run() {
                String res;
                try {
                    String b = onlineBase, token = Link.prefs(getApplicationContext()).getString("token", "");
                    if (b == null) throw new Exception("компьютер не на связи");
                    if (path == null || !(path.startsWith("/api/docs/") || path.startsWith("/api/analysis/") || path.equals("/api/profile") || path.equals("/api/phone/detail") || path.equals("/api/phone/popp") || path.equals("/api/participants") || path.equals("/api/errors") || path.startsWith("/api/market?") || path.startsWith("/api/market/products") || path.startsWith("/api/market/product?") || path.equals("/api/market/status") || path.startsWith("/api/market/company?") || path.startsWith("/api/market/customer?") || path.startsWith("/api/mygoods") || path.startsWith("/api/contacts?") || path.equals("/api/market")
                            || path.startsWith("/api/update")) || path.contains("..")) throw new Exception("адрес не разрешён");
                    java.net.HttpURLConnection con = Net.open(b + path);
                    con.setConnectTimeout(10000); con.setReadTimeout(120000);
                    con.setRequestProperty("Cookie", "tbk=" + token);
                    if ("POST".equals(method)) {
                        con.setRequestMethod("POST"); con.setDoOutput(true);
                        con.setRequestProperty("Content-Type", "application/json; charset=utf-8");
                        java.io.OutputStream os = con.getOutputStream(); os.write((body == null ? "{}" : body).getBytes("UTF-8")); os.close();
                    }
                    int code = con.getResponseCode();
                    java.io.InputStream in = code < 400 ? con.getInputStream() : con.getErrorStream();
                    java.io.ByteArrayOutputStream bo = new java.io.ByteArrayOutputStream();
                    byte[] buf = new byte[16384]; int n;
                    while (in != null && (n = in.read(buf)) > 0) bo.write(buf, 0, n);
                    res = bo.toString("UTF-8");
                    if (code >= 400 && !res.trim().startsWith("{")) res = new org.json.JSONObject().put("error", "компьютер ответил кодом " + code).toString();
                } catch (Exception e) {
                    try { res = new org.json.JSONObject().put("error", String.valueOf(e.getMessage())).toString(); } catch (Exception x) { res = "{\"error\":\"ошибка\"}"; }
                }
                final String js = "window.__cb(" + org.json.JSONObject.quote(id) + "," + org.json.JSONObject.quote(res) + ")";
                runOnUiThread(new Runnable() { @Override public void run() { if (web != null && local) web.evaluateJavascript(js, null); } });
            } }).start();
        }
        @JavascriptInterface public void pcStop(final String id) {
            new Thread(new Runnable() { @Override public void run() {
                String res = "{\"error\":\"нет связи с компьютером\"}";
                try {
                    String b = onlineBase, token = Link.prefs(getApplicationContext()).getString("token", "");
                    if (b != null) {
                        java.net.HttpURLConnection con = (java.net.HttpURLConnection) new java.net.URL(b + "/api/search/stop").openConnection();
                        con.setConnectTimeout(8000); con.setReadTimeout(15000);
                        con.setRequestMethod("POST"); con.setDoOutput(true);
                        con.setRequestProperty("Cookie", "tbk=" + token);
                        con.setRequestProperty("Content-Type", "application/json");
                        con.getOutputStream().write("{}".getBytes("UTF-8"));
                        res = con.getResponseCode() == 200 ? "{\"ok\":true}" : "{\"error\":\"код " + con.getResponseCode() + "\"}";
                    }
                } catch (Exception e) { res = "{\"error\":\"" + String.valueOf(e.getMessage()).replace("\"", "'") + "\"}"; }
                final String js = "window.__cb(" + org.json.JSONObject.quote(id) + "," + org.json.JSONObject.quote(res) + ")";
                runOnUiThread(new Runnable() { @Override public void run() { if (web != null && local) web.evaluateJavascript(js, null); } });
                syncNow();
            } }).start();
        }
        /** «🖥 Полная программа» — экран программы с компьютера (как раньше); «Назад» возвращает телефонный вид. */
        @JavascriptInterface public void full() {
            // с 1.33 страницы программы компьютера на телефоне не открываются — всё есть в телефонном виде
            runOnUiThread(new Runnable() { @Override public void run() { if (onlineBase != null) syncNow(); } });
        }
        @JavascriptInterface public void remove(String id) { Store.remove(getApplicationContext(), id); }
        /** Открыть сайт закупок внутри приложения — со входом, перенесённым с компьютера (куки + localStorage). */
        @JavascriptInterface public void view(final String url) {
            runOnUiThread(new Runnable() { @Override public void run() { showSite(url, false); } });
        }
        @JavascriptInterface public void open(String url) {
            try { startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(url))); } catch (Exception ignored) { }
        }
        @JavascriptInterface public void setup() {
            runOnUiThread(new Runnable() { @Override public void run() { local = false; showingError = false; showSetup(null); } });
        }
        /** Запрос к открытому порталу закупок прямо с телефона (без компьютера). Ответ — в window.__cb(id, текст). */
        @JavascriptInterface public void fetch(final String url, final String id) {
            new Thread(new Runnable() { @Override public void run() {
                String out;
                String host = Uri.parse(url).getHost();
                boolean bico = host != null && (host.equals("www.bicotender.ru") || host.equals("bicotender.ru"));
                // карточка объявления Госзакупок КР / Муниципальных — открыта всем, читаем обычным запросом без входа (ГОКЗ/ГОПП)
                boolean poppCard = host != null && (host.equals("zakupki.gov.kg") || host.equals("zakupki.okmot.kg")) && url.contains("/popp/view/order/view.xhtml?id=");
                if (host == null || !(bico || poppCard || host.equals("goszakupki.okmot.kg") || host.equals("www.tenders.kg") || host.equals("tenders.kg"))) return;   // только сайты закупок, которые телефон читает сам
                if (poppCard) try {   // старая сессия этого сайта мешает («что-то пошло не так») — каждый раз начисто
                    java.net.CookieHandler h = java.net.CookieHandler.getDefault();
                    if (h instanceof java.net.CookieManager) {
                        java.net.CookieStore cs = ((java.net.CookieManager) h).getCookieStore();
                        java.net.URI u = new java.net.URI("https://" + host + "/");
                        for (java.net.HttpCookie c : new java.util.ArrayList<>(cs.get(u))) cs.remove(u, c);
                        for (java.net.HttpCookie c : new java.util.ArrayList<>(cs.getCookies()))
                            if (c.getDomain() != null && host.endsWith(c.getDomain().replaceFirst("^\\.", ""))) cs.remove(null, c);
                    }
                } catch (Exception ignored) { }
                if (!bico && !poppCard && !host.equals("goszakupki.okmot.kg")) {   // tenders.kg — через невидимый браузер: он сам входит гостем и хранит куки
                    runOnUiThread(new Runnable() { @Override public void run() {
                        if (tkPortal == null) tkPortal = new Portal(MainActivity.this, "https://www.tenders.kg/", "https://www.tenders.kg/menu.php");
                        tkPortal.get(url.replace("://tenders.kg/", "://www.tenders.kg/"), new Portal.Done() { @Override public void done(String text) {
                            if (web != null && local) web.evaluateJavascript("window.__cb(" + org.json.JSONObject.quote(id) + "," + org.json.JSONObject.quote(text) + ")", null);
                        } });
                    } });
                    return;
                }
                try {
                    java.net.HttpURLConnection con = Net.open(url);   // с докачкой промежуточного сертификата
                    con.setConnectTimeout(10000);
                    con.setReadTimeout(25000);
                    con.setRequestProperty("Accept", host.equals("goszakupki.okmot.kg") ? "application/json" : "text/html,application/xhtml+xml,*/*;q=0.8");   // tenders.kg — обычная страница
                    con.setRequestProperty("User-Agent", "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36");   // как программа на ПК: сайты отдают полную (не мобильную) страницу
                    con.setRequestProperty("Accept-Language", "ru-RU,ru;q=0.9");
                    con.setInstanceFollowRedirects(true);
                    java.io.InputStream in = con.getResponseCode() < 400 ? con.getInputStream() : con.getErrorStream();
                    java.io.ByteArrayOutputStream bo = new java.io.ByteArrayOutputStream();
                    byte[] b = new byte[8192];
                    int n;
                    while ((n = in.read(b)) > 0) bo.write(b, 0, n);
                    in.close();
                    String ct = String.valueOf(con.getContentType()).toLowerCase();
                    String cs = ct.contains("1251") ? "windows-1251" : "UTF-8";
                    out = bo.toString(cs);
                } catch (final Exception e) {
                    // обычный запрос не прошёл проверку сертификата — пробуем через движок браузера (он сам докачивает сертификаты)
                    final String first = String.valueOf(e.getMessage()) + (Net.note().isEmpty() ? "" : " [" + Net.note() + "]");
                    runOnUiThread(new Runnable() { @Override public void run() {
                        if (portal == null) portal = new Portal(MainActivity.this);
                        portal.get(url, new Portal.Done() { @Override public void done(String text) {
                            String o = text;
                            if (o != null && o.startsWith("{\"error\"")) {
                                try { o = new org.json.JSONObject().put("error", new org.json.JSONObject(o).optString("error") + " | обычный запрос: " + first).toString(); } catch (Exception ignored) { }
                            }
                            if (web != null && local) web.evaluateJavascript("window.__cb(" + org.json.JSONObject.quote(id) + "," + org.json.JSONObject.quote(o) + ")", null);
                        } });
                    } });
                    return;
                }
                final String js = "window.__cb(" + org.json.JSONObject.quote(id) + "," + org.json.JSONObject.quote(out) + ")";
                runOnUiThread(new Runnable() { @Override public void run() { if (web != null && local) web.evaluateJavascript(js, null); } });
            } }).start();
        }
        /** «🔑 Войти на сайт»: сайт открывается в приложении, вы входите сами (логин/пароль вводите на сайте); вход запоминается для поиска с телефона. */
        @JavascriptInterface public void login(final String url) {
            runOnUiThread(new Runnable() { @Override public void run() { showLogin(url); } });
        }
        @JavascriptInterface public boolean hasLogin(String url) {
            try { String c = android.webkit.CookieManager.getInstance().getCookie(url); return c != null && c.length() > 0; } catch (Exception e) { return false; }
        }
        /** Tenders.kg попросил вход посреди работы — гостевой заход протух: заходим на сайт заново (ваш вход и пароли не трогаем). */
        @JavascriptInterface public void tkReset() {
            runOnUiThread(new Runnable() { @Override public void run() { if (tkPortal != null) tkPortal.restart(); } });
        }
        /** Поиск на старых порталах (zakupki.gov.kg, zakupki.okmot.kg) — они на JSF, поэтому ищем в невидимом браузере, как вы на сайте. */
        @JavascriptInterface public void popp(final String host, final String script, final String collect, final String id) {
            if (!("zakupki.gov.kg".equals(host) || "zakupki.okmot.kg".equals(host))) return;
            runOnUiThread(new Runnable() { @Override public void run() {
                Portal p = poppPortals.get(host);
                if (p == null) { p = new Portal(MainActivity.this, "https://" + host + "/popp/view/order/list.xhtml"); poppPortals.put(host, p); }
                p.fresh(script, collect, new Portal.Done() { @Override public void done(String text) {
                    if (web != null && local) web.evaluateJavascript("window.__cb(" + org.json.JSONObject.quote(id) + "," + org.json.JSONObject.quote(text) + ")", null);
                } });
            } });
        }
        /** Сайт отдал обрывок страницы — убираем сохранённые файлы (кэш) и куки этого сайта, чтобы следующий поиск открыл его начисто. Пароли тут не хранятся. */
        @JavascriptInterface public void poppClean(final String host) {
            if (!("zakupki.gov.kg".equals(host) || "zakupki.okmot.kg".equals(host))) return;
            runOnUiThread(new Runnable() { @Override public void run() {
                try {
                    android.webkit.CookieManager cm = android.webkit.CookieManager.getInstance();
                    for (String u : new String[]{"https://" + host + "/popp", "https://" + host}) {
                        String c = cm.getCookie(u);
                        if (c == null) continue;
                        for (String part : c.split(";")) {
                            String name = part.split("=", 2)[0].trim();
                            if (name.isEmpty()) continue;
                            for (String dom : new String[]{"", "; Domain=" + host, "; Domain=." + host})   // и перенесённые с компьютера (с привязкой к домену)
                                for (String path : new String[]{"/popp", "/", "/popp/"})
                                    cm.setCookie(u, name + "=; Max-Age=0; path=" + path + dom);
                        }
                    }
                    cm.flush();
                } catch (Exception ignored) { }
                Portal p = poppPortals.get(host);
                if (p != null) p.clearCache();
            } });
        }
        /** Файл объявления (инструкция, проект договора) — скачиваем сами (сертификаты портала знает только приложение)
         *  в «Загрузки/TenderBot» и сразу открываем. Ответ — в window.__cb(id, {ok, name} | {error}). */
        /** Сохранить текст (журнал ошибок) файлом в «Загрузки/TenderBot». Ответ — в window.__cb(id, {ok, name, where} | {error}). */
        @JavascriptInterface public void saveText(final String name, final String text, final String id) {
            new Thread(new Runnable() { @Override public void run() {
                String res;
                try {
                    String fn = (name == null || name.trim().isEmpty() ? "TenderBot.txt" : name.trim()).replaceAll("[\\\\/:*?\"<>|]", "_");
                    if (!fn.toLowerCase().endsWith(".txt")) fn += ".txt";
                    byte[] data = ("\uFEFF" + (text == null ? "" : text)).getBytes("UTF-8");   // BOM — чтобы Блокнот на ПК открыл кириллицу
                    String where;
                    if (Build.VERSION.SDK_INT >= 29) {
                        android.content.ContentValues v = new android.content.ContentValues();
                        v.put("_display_name", fn);
                        v.put("mime_type", "text/plain");
                        v.put("relative_path", "Download/TenderBot");
                        Uri u = getContentResolver().insert(Uri.parse("content://media/external/downloads"), v);
                        if (u == null) throw new Exception("не удалось создать файл в «Загрузках»");
                        java.io.OutputStream out = getContentResolver().openOutputStream(u);
                        out.write(data); out.close();
                        where = "Загрузки/TenderBot";
                    } else {
                        java.io.File dir = Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS);
                        if (checkSelfPermission(android.Manifest.permission.WRITE_EXTERNAL_STORAGE) != android.content.pm.PackageManager.PERMISSION_GRANTED)
                            dir = getExternalFilesDir(Environment.DIRECTORY_DOWNLOADS);
                        dir = new java.io.File(dir, "TenderBot");
                        dir.mkdirs();
                        java.io.File f = new java.io.File(dir, fn);
                        java.io.FileOutputStream out = new java.io.FileOutputStream(f);
                        out.write(data); out.close();
                        where = f.getParent();
                    }
                    res = new org.json.JSONObject().put("ok", true).put("name", fn).put("where", where).toString();
                } catch (Exception e) {
                    try { res = new org.json.JSONObject().put("error", String.valueOf(e.getMessage())).toString(); } catch (Exception x) { res = "{\"error\":\"ошибка\"}"; }
                }
                final String js = "window.__cb(" + org.json.JSONObject.quote(id) + "," + org.json.JSONObject.quote(res) + ")";
                runOnUiThread(new Runnable() { @Override public void run() { if (web != null && local) web.evaluateJavascript(js, null); } });
            } }).start();
        }
        @JavascriptInterface public void download(final String url, final String name, final String id) {
            new Thread(new Runnable() { @Override public void run() {
                String res;
                try {
                    String host = Uri.parse(url).getHost();
                    String pcBase = onlineBase;
                    boolean fromPc = pcBase != null && url.startsWith(pcBase + "/api/docs/") && !url.contains("..");   // документ пакета с вашего компьютера
                    if (!fromPc && (host == null || !(host.equals("goszakupki.okmot.kg") || host.endsWith("tenders.kg") || host.endsWith("zakupki.gov.kg") || host.endsWith("zakupki.okmot.kg"))))
                        throw new Exception("адрес не разрешён");
                    java.net.HttpURLConnection con = Net.open(url);
                    if (fromPc) con.setRequestProperty("Cookie", "tbk=" + Link.prefs(getApplicationContext()).getString("token", ""));
                    con.setConnectTimeout(15000);
                    con.setReadTimeout(60000);
                    con.setRequestProperty("User-Agent", "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36");
                    String ck = null;
                    boolean tk = !fromPc && host.endsWith("tenders.kg");
                    if (tk) {          // tenders.kg отдаёт файл только после гостевого захода, иначе отправляет на главную (вход)
                        ck = tkGuest(url);
                        con.setInstanceFollowRedirects(false);
                    } else if (!fromPc) try { ck = CookieManager.getInstance().getCookie(url); } catch (Throwable ignored) { }
                    if (ck != null && !ck.isEmpty()) con.setRequestProperty("Cookie", ck);
                    if (tk && con.getResponseCode() >= 300 && con.getResponseCode() < 400)
                        throw new Exception("сайт не отдал файл (просит вход) — попробуйте ещё раз или откройте «На сайте»");
                    if (!fromPc && ck != null && (con.getResponseCode() == 401 || con.getResponseCode() == 403)) {   // старый вход мешает — файлы объявления открыты всем
                        con.disconnect();
                        con = Net.open(url);
                        con.setConnectTimeout(15000);
                        con.setReadTimeout(60000);
                        con.setRequestProperty("User-Agent", "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36");
                    }
                    if (con.getResponseCode() >= 400) throw new Exception("сайт ответил кодом " + con.getResponseCode());
                    String mime = con.getContentType();
                    if (mime != null && mime.contains(";")) mime = mime.substring(0, mime.indexOf(';')).trim();
                    String fn = (name == null || name.trim().isEmpty()) ? URLUtil.guessFileName(url, con.getHeaderField("Content-Disposition"), mime) : name.trim();
                    fn = fn.replaceAll("[\\\\/:*?\"<>|]", "_");
                    if (mime == null || mime.isEmpty() || mime.equals("application/octet-stream")) {
                        String ext = android.webkit.MimeTypeMap.getFileExtensionFromUrl(fn.replace(" ", "_"));
                        String g = ext == null ? null : android.webkit.MimeTypeMap.getSingleton().getMimeTypeFromExtension(ext.toLowerCase());
                        if (g != null) mime = g;
                    }
                    if (mime == null || mime.isEmpty()) mime = "application/octet-stream";
                    java.io.InputStream in = con.getInputStream();
                    Uri open;
                    java.io.OutputStream out;
                    if (Build.VERSION.SDK_INT >= 29) {       // «Загрузки/TenderBot» без разрешений
                        android.content.ContentValues v = new android.content.ContentValues();
                        v.put("_display_name", fn);
                        v.put("mime_type", mime);
                        v.put("relative_path", "Download/TenderBot");
                        open = getContentResolver().insert(Uri.parse("content://media/external/downloads"), v);
                        if (open == null) throw new Exception("не удалось создать файл в «Загрузках»");
                        out = getContentResolver().openOutputStream(open);
                    } else {
                        java.io.File dir = Environment.getExternalStoragePublicDirectory(Environment.DIRECTORY_DOWNLOADS);
                        if (checkSelfPermission(android.Manifest.permission.WRITE_EXTERNAL_STORAGE) != android.content.pm.PackageManager.PERMISSION_GRANTED)
                            dir = getExternalFilesDir(Environment.DIRECTORY_DOWNLOADS);
                        dir = new java.io.File(dir, "TenderBot");
                        dir.mkdirs();
                        java.io.File f = new java.io.File(dir, fn);
                        out = new java.io.FileOutputStream(f);
                        open = Uri.fromFile(f);
                    }
                    byte[] b = new byte[16384]; int n;
                    while ((n = in.read(b)) > 0) out.write(b, 0, n);
                    out.close(); in.close();
                    final Uri u = open; final String mt = mime;
                    runOnUiThread(new Runnable() { @Override public void run() {
                        try {
                            Intent i = new Intent(Intent.ACTION_VIEW);
                            i.setDataAndType(u, mt);
                            i.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_ACTIVITY_NEW_TASK);
                            startActivity(Intent.createChooser(i, "Открыть файл"));
                        } catch (Exception e) { Toast.makeText(MainActivity.this, "Файл сохранён в «Загрузки/TenderBot»", Toast.LENGTH_LONG).show(); }
                    } });
                    res = new org.json.JSONObject().put("ok", true).put("name", fn).toString();
                } catch (Exception e) {
                    try { res = new org.json.JSONObject().put("error", String.valueOf(e.getMessage())).toString(); } catch (Exception x) { res = "{\"error\":\"ошибка\"}"; }
                }
                final String js = "window.__cb(" + org.json.JSONObject.quote(id) + "," + org.json.JSONObject.quote(res) + ")";
                runOnUiThread(new Runnable() { @Override public void run() { if (web != null && local) web.evaluateJavascript(js, null); } });
            } }).start();
        }
        /** Гостевой заход на tenders.kg (главная → menu.php): возвращает куки для скачивания файла. */
        private String tkGuest(String url) throws Exception {
            Uri u = Uri.parse(url);
            String base = u.getScheme() + "://" + u.getHost() + "/";
            java.util.LinkedHashMap<String, String> jar = new java.util.LinkedHashMap<>();
            for (String path : new String[]{"", "menu.php"}) {
                java.net.HttpURLConnection c = Net.open(base + path);
                c.setInstanceFollowRedirects(false);
                c.setConnectTimeout(15000);
                c.setReadTimeout(30000);
                c.setRequestProperty("User-Agent", "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36");
                if (!jar.isEmpty()) c.setRequestProperty("Cookie", tkJoin(jar));
                c.getResponseCode();
                for (java.util.Map.Entry<String, java.util.List<String>> h : c.getHeaderFields().entrySet()) {
                    if (h.getKey() == null || !h.getKey().equalsIgnoreCase("Set-Cookie")) continue;
                    for (String sc : h.getValue()) {
                        String kv = sc.split(";", 2)[0];
                        int e = kv.indexOf('=');
                        if (e > 0) jar.put(kv.substring(0, e).trim(), kv.substring(e + 1).trim());
                    }
                }
                try { c.getInputStream().close(); } catch (Exception ignored) { }
                c.disconnect();
            }
            return tkJoin(jar);
        }
        private String tkJoin(java.util.Map<String, String> jar) {
            StringBuilder b = new StringBuilder();
            for (java.util.Map.Entry<String, String> e : jar.entrySet()) { if (b.length() > 0) b.append("; "); b.append(e.getKey()).append('=').append(e.getValue()); }
            return b.toString();
        }
        @JavascriptInterface public String appVersion() {
            try { return getPackageManager().getPackageInfo(getPackageName(), 0).versionName; } catch (Exception e) { return ""; }
        }
        /** «⬆ Обновить»: скачать новую версию приложения с вашего компьютера и открыть установку Android (вы подтверждаете «Установить»). */
        private int apkCode(java.io.File f) {
            try {
                android.content.pm.PackageInfo pi = getPackageManager().getPackageArchiveInfo(f.getAbsolutePath(), 0);
                return pi == null || !getPackageName().equals(pi.packageName) ? -1 : pi.versionCode;
            } catch (Exception e) { return -1; }
        }
        private int myCode() {
            try { return getPackageManager().getPackageInfo(getPackageName(), 0).versionCode; } catch (Exception e) { return 0; }
        }
        @JavascriptInterface public void update(final String id) {
            new Thread(new Runnable() { @Override public void run() {
                String res;
                try {
                    android.content.SharedPreferences p = Link.prefs(getApplicationContext());
                    String base = p.getString("last_base", ""), token = p.getString("token", "");
                    java.io.File dir = getExternalCacheDir() != null ? getExternalCacheDir() : getCacheDir();
                    java.io.File f = new java.io.File(dir, "TenderBot_update.apk");
                    String pcErr = null;
                    if (!base.isEmpty() && !token.isEmpty()) {
                        try {
                            java.net.HttpURLConnection con = (java.net.HttpURLConnection) new java.net.URL(base + "/TenderBot.apk").openConnection();
                            con.setConnectTimeout(10000);
                            con.setReadTimeout(60000);
                            con.setRequestProperty("Cookie", "tbk=" + token);
                            if (con.getResponseCode() != 200) throw new Exception("компьютер не отдал файл (код " + con.getResponseCode() + ")");
                            java.io.InputStream in = con.getInputStream();
                            java.io.FileOutputStream out = new java.io.FileOutputStream(f);
                            byte[] b = new byte[16384]; int n;
                            while ((n = in.read(b)) > 0) out.write(b, 0, n);
                            out.close(); in.close();
                            // на компьютере может лежать старая версия приложения — тогда берём новую с GitHub
                            if (apkCode(f) <= myCode()) throw new Exception("на компьютере та же или старая версия приложения");
                        } catch (Exception e) { pcErr = e.getMessage(); }
                    } else pcErr = "нет связи с компьютером";
                    if (pcErr != null) {   // компьютера нет — берём с GitHub (с проверкой SHA-256)
                        try { GitHubUpdate.download(appVersion(), f); }
                        catch (Exception e) { throw new Exception(pcErr + "; GitHub: " + e.getMessage()); }
                    }
                    if (apkCode(f) <= 0) throw new Exception("скачанный файл не похож на приложение — попробуйте ещё раз");
                    final String cbId = id;
                    final java.io.File apk = f;
                    final String from = pcErr == null ? "pc" : "github";
                    runOnUiThread(new Runnable() { @Override public void run() {   // установщик — из окна приложения, иначе телефон его не покажет
                        Installer.install(MainActivity.this, apk, new Installer.Done() { @Override public void done(String err) {
                            String r;
                            try { r = err == null ? new org.json.JSONObject().put("ok", true).put("from", from).toString() : new org.json.JSONObject().put("error", err).toString(); } catch (Exception x) { r = "{\"error\":\"ошибка\"}"; }
                            final String js = "window.__cb(" + org.json.JSONObject.quote(cbId) + "," + org.json.JSONObject.quote(r) + ")";
                            runOnUiThread(new Runnable() { @Override public void run() { if (web != null && local) web.evaluateJavascript(js, null); } });
                        } });
                    } });
                    return;
                } catch (Exception e) {
                    try { res = new org.json.JSONObject().put("error", String.valueOf(e.getMessage())).toString(); } catch (Exception x) { res = "{\"error\":\"ошибка\"}"; }
                }
                final String js = "window.__cb(" + org.json.JSONObject.quote(id) + "," + org.json.JSONObject.quote(res) + ")";
                runOnUiThread(new Runnable() { @Override public void run() { if (web != null && local) web.evaluateJavascript(js, null); } });
            } }).start();
        }
        /** Есть ли на GitHub версия новее установленной: {"version":"1.27.9","newer":true} или {"error":...}. */
        @JavascriptInterface public void ghCheck(final String id) {
            new Thread(new Runnable() { @Override public void run() {
                String res;
                try {
                    org.json.JSONObject r = GitHubUpdate.latest();
                    res = new org.json.JSONObject().put("version", r.optString("version")).put("newer", GitHubUpdate.newer(r.optString("version"), appVersion())).toString();
                } catch (Exception e) {
                    try { res = new org.json.JSONObject().put("error", String.valueOf(e.getMessage())).toString(); } catch (Exception x) { res = "{}"; }
                }
                final String js = "window.__cb(" + org.json.JSONObject.quote(id) + "," + org.json.JSONObject.quote(res) + ")";
                runOnUiThread(new Runnable() { @Override public void run() { if (web != null && local) web.evaluateJavascript(js, null); } });
            } }).start();
        }
        /** Аккаунт: состояние (сразу), вход (ответ — в window.__cb), выход. */
        @JavascriptInterface public String accStatus() { return Account.status(getApplicationContext()).toString(); }
        @JavascriptInterface public void accLogin(final String login, final String password, final String id) {
            new Thread(new Runnable() { @Override public void run() {
                String err = Account.login(getApplicationContext(), login, password), res;
                try { res = err.isEmpty() ? Account.status(getApplicationContext()).toString() : new org.json.JSONObject().put("ok", false).put("error", err).toString(); }
                catch (Exception e) { res = "{\"ok\":false}"; }
                final String js = "window.__cb(" + org.json.JSONObject.quote(id) + "," + org.json.JSONObject.quote(res) + ")";
                runOnUiThread(new Runnable() { @Override public void run() { if (web != null && local) web.evaluateJavascript(js, null); } });
            } }).start();
        }
        @JavascriptInterface public void accLogout() {
            Account.logout(getApplicationContext());
            runOnUiThread(new Runnable() { @Override public void run() { onlineBase = null; showLocal(); } });
        }
        @JavascriptInterface public void retry() {
            runOnUiThread(new Runnable() { @Override public void run() { retried = false; showingError = false; connect(); } });
        }
    }

    /** Компьютер на связи и у него есть новая версия приложения — один раз спрашиваем, обновить ли. */
    private void offerUpdate() {
        try {
            org.json.JSONObject snap = new org.json.JSONObject(Store.snapshot(this));
            org.json.JSONObject a = snap.optJSONObject("apk");
            if (a == null) return;
            final String v = a.optString("version");
            String me = getPackageManager().getPackageInfo(getPackageName(), 0).versionName;
            if (!newer(v, me) || v.equals(prefs.getString("upd_asked", ""))) return;
            prefs.edit().putString("upd_asked", v).apply();
            new AlertDialog.Builder(this).setTitle("Новая версия " + v)
                .setMessage("На компьютере есть новая версия приложения (у вас " + me + "). Обновить сейчас? Android попросит подтвердить установку, ваши данные сохранятся.")
                .setPositiveButton("Обновить", new android.content.DialogInterface.OnClickListener() {
                    @Override public void onClick(android.content.DialogInterface d, int i) {
                        Toast.makeText(MainActivity.this, "Скачиваю обновление…", Toast.LENGTH_SHORT).show();
                        new Bridge().update("upd");
                    } })
                .setNegativeButton("Позже", null).show();
        } catch (Exception ignored) { }
    }

    static boolean newer(String a, String b) {
        String[] x = a.split("\\D+"), y = b.split("\\D+");
        for (int i = 0; i < 3; i++) {
            int p = i < x.length && !x[i].isEmpty() ? Integer.parseInt(x[i]) : 0, q = i < y.length && !y[i].isEmpty() ? Integer.parseInt(y[i]) : 0;
            if (p != q) return p > q;
        }
        return false;
    }

    private boolean inLogin = false;

    /** Окно входа на сайт внутри приложения (куки общие с невидимым поиском). */
    private void showLogin(String url) { showSite(url, true); }

    private String siteUrl = "";

    /** Подставляет вход Портала ЭГЗ (localStorage с компьютера) для этого адреса; true — что-то подставили, нужна перезагрузка. */
    private boolean injectLs(WebView w, String url) {
        try {
            Uri u = Uri.parse(url);
            String origin = u.getScheme() + "://" + u.getHost();
            android.content.SharedPreferences pr = getSharedPreferences("tb_ls", MODE_PRIVATE);
            String items = pr.getString(origin, null);
            if (items == null) return false;
            String done = "tb_ls_done_" + origin;
            if (w.getTag() != null && w.getTag().equals(done)) return false;
            w.setTag(done);
            w.evaluateJavascript("(function(a){try{for(var i=0;i<a.length;i++){if(localStorage.getItem(a[i][0])!==a[i][1])localStorage.setItem(a[i][0],a[i][1])}}catch(e){}})(" + items + ")", null);
            return true;
        } catch (Throwable t) { return false; }
    }

    private boolean siteLogin = true;

    private void showSite(String url, final boolean login) {
        siteUrl = url;
        siteLogin = login;
        inLogin = true;
        local = false;
        root.removeAllViews();
        if (web != null) { web.destroy(); web = null; }
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        LinearLayout bar = new LinearLayout(this);
        bar.setBackgroundColor(DARK);
        bar.setPadding(dp(10), dp(8), dp(10), dp(8));
        bar.setGravity(Gravity.CENTER_VERTICAL);
        Button done = new Button(this);
        done.setText("✓ Готово");
        done.setAllCaps(false);
        done.setTextColor(Color.WHITE);
        done.setBackground(rounded(0xFF2E9B78, 10));
        if (!login) done.setText("← Назад");
        TextView hint = text(login ? "Войдите на сайт своим логином и паролем, затем нажмите «Готово». Вход запомнится для поиска с телефона."
                : "Сайт открыт в приложении — с вашим входом с компьютера.", 13, 0xFFCFD9D5, false);
        LinearLayout.LayoutParams hp = new LinearLayout.LayoutParams(0, -2, 1);
        hp.rightMargin = dp(10);
        if (!login) {
            bar.addView(done, new LinearLayout.LayoutParams(-2, dp(42)));
            LinearLayout.LayoutParams hp2 = new LinearLayout.LayoutParams(0, -2, 1);
            hp2.leftMargin = dp(10); hp2.rightMargin = dp(10);
            bar.addView(hint, hp2);
            Button ext = new Button(this);
            ext.setText("🌐");
            ext.setTextColor(Color.WHITE);
            ext.setBackground(rounded(0x33FFFFFF, 10));
            ext.setOnClickListener(new View.OnClickListener() { @Override public void onClick(View v) {
                try { startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(web != null && web.getUrl() != null ? web.getUrl() : siteUrl))); } catch (Exception ignored) { }
            } });
            bar.addView(ext, new LinearLayout.LayoutParams(dp(48), dp(42)));
        } else {
            bar.addView(hint, hp);
            bar.addView(done, new LinearLayout.LayoutParams(-2, dp(42)));
        }
        box.addView(bar, new LinearLayout.LayoutParams(-1, -2));
        final WebView w = new WebView(this);
        w.getSettings().setJavaScriptEnabled(true);
        w.getSettings().setDomStorageEnabled(true);
        w.getSettings().setUserAgentString("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36");
        android.webkit.CookieManager.getInstance().setAcceptCookie(true);
        w.getSettings().setLoadWithOverviewMode(true);
        w.getSettings().setUseWideViewPort(true);
        w.getSettings().setBuiltInZoomControls(true);
        w.getSettings().setDisplayZoomControls(false);
        noDark(w);
        w.setWebViewClient(new WebViewClient() {
            @Override public void onPageFinished(WebView v, String u) {
                v.evaluateJavascript(LIGHT_JS, null);
                if (injectLs(v, u)) v.reload();   // вход с компьютера подставлен — открываем страницу уже «в кабинете»
            }
            @Override public void onReceivedSslError(WebView v, android.webkit.SslErrorHandler hd, android.net.http.SslError e) {
                if (Net.webSslOk(e)) hd.proceed(); else hd.cancel();
            }
        });
        w.setDownloadListener(new android.webkit.DownloadListener() {
            @Override public void onDownloadStart(String u, String ua, String cd, String mime, long len) {
                String fn = URLUtil.guessFileName(u, cd, mime);
                new Bridge().download(u, fn, "");
                Toast.makeText(MainActivity.this, "Скачиваю: " + fn, Toast.LENGTH_SHORT).show();
            }
        });
        box.addView(w, new LinearLayout.LayoutParams(-1, 0, 1));
        root.addView(box, new FrameLayout.LayoutParams(-1, -1));
        web = w;
        done.setOnClickListener(new View.OnClickListener() { @Override public void onClick(View v) { finishLogin(); } });
        w.loadUrl(url);
    }

    private void finishLogin() {
        inLogin = false;
        android.webkit.CookieManager.getInstance().flush();
        if (tkPortal != null) tkPortal = null;   // новый вход — поиск откроет сайт заново
        if (siteLogin) Toast.makeText(this, "Вход сохранён", Toast.LENGTH_SHORT).show();
        showLocal();
    }

    /** Компьютер выключен — показываем копию данных; указания копятся и уйдут на компьютер, когда он включится. */
    private void showLocal() {
        showingError = true;
        inSetup = false;
        local = true;
        root.removeAllViews();
        if (web != null) { web.destroy(); web = null; }
        web = new WebView(this);
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setTextZoom(100);
        web.addJavascriptInterface(new Bridge(), "TB");
        web.setWebViewClient(new WebViewClient() {
            @Override public boolean shouldOverrideUrlLoading(WebView v, String url) {
                try { startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(url))); } catch (Exception ignored) { }
                return true;
            }
        });
        web.setWebChromeClient(new WebChromeClient() {   // «Добавить / заменить документ» — выбор файла на телефоне
            @Override public boolean onShowFileChooser(WebView v, ValueCallback<Uri[]> cb, FileChooserParams params) {
                if (fileCallback != null) fileCallback.onReceiveValue(null);
                fileCallback = cb;
                Intent i = new Intent(Intent.ACTION_GET_CONTENT);
                i.addCategory(Intent.CATEGORY_OPENABLE);
                i.setType("*/*");
                if (params != null && params.getMode() == FileChooserParams.MODE_OPEN_MULTIPLE) i.putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true);
                try { startActivityForResult(Intent.createChooser(i, "Выберите файл"), FILE_REQ); }
                catch (Exception e) { fileCallback = null; return false; }
                return true;
            }
        });
        String html;
        try {
            java.io.InputStream in = getResources().openRawResource(R.raw.offline);
            java.io.ByteArrayOutputStream bo = new java.io.ByteArrayOutputStream();
            byte[] b = new byte[8192];
            int n;
            while ((n = in.read(b)) > 0) bo.write(b, 0, n);
            in.close();
            html = bo.toString("UTF-8");
        } catch (Exception e) { html = "<p>Ошибка: " + e + "</p>"; }
        web.loadDataWithBaseURL("https://tenderbot.offline/", html, "text/html", "utf-8", null);
        root.addView(web, new FrameLayout.LayoutParams(-1, -1));
        watchForPc();
    }

    /** Телефонный вид и при связи с компьютером: тот же экран, данные и указания синхронизируются сразу. */
    private String onlineBase = null;
    private boolean fromLocal = false;

    private void goOnline(final String b) {
        onlineBase = b;
        if (web == null || !local) showLocal();   // экран не закрываем: данные с компьютера подтянутся в фоне
        new Thread(new Runnable() { @Override public void run() {
            Store.sync(getApplicationContext(), b);
            runOnUiThread(new Runnable() { @Override public void run() {
                if (web != null && local) web.evaluateJavascript("window.refreshData&&refreshData()", null);
                offerUpdate();
            } });
        } }).start();
    }

    /** Указание с телефона при связи — отправляем сразу и обновляем экран. */
    private void syncNow() {
        final String b = onlineBase;
        if (b == null) return;
        new Thread(new Runnable() { @Override public void run() {
            int r = Store.sync(getApplicationContext(), b);
            if (r < 0) onlineBase = null;
            runOnUiThread(new Runnable() { @Override public void run() { if (web != null && local) web.evaluateJavascript("window.refreshData&&refreshData()", null); } });
        } }).start();
    }

    /** Пока открыт экран «без компьютера» — раз в минуту проверяем, не включился ли компьютер. */
    private void watchForPc() {
        root.postDelayed(new Runnable() { @Override public void run() {
            if (!local || isFinishing()) return;
            if (!Account.ok(getApplicationContext())) { watchForPc(); return; }   // без входа в аккаунт компьютер не ищем
            if (onlineBase != null) {   // на связи: раз в минуту свежие данные и отправка указаний
                syncNow();
                watchForPc();
                return;
            }
            new Thread(new Runnable() { @Override public void run() {
                final String b = Link.pick(getApplicationContext());
                runOnUiThread(new Runnable() { @Override public void run() {
                    if (!local) return;
                    if (b != null) {
                        goOnline(b);
                    } else watchForPc();
                } });
            } }).start();
        } }, 60000);
    }

    /** Компьютер недоступен. */
    private void showOffline() {
        if (showingError) return;
        if (Link.configured(this) || !Store.snapshot(this).isEmpty()) { showLocal(); return; }
        showingError = true;
        root.removeAllViews();
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setGravity(Gravity.CENTER);
        box.setBackgroundColor(DARK);
        box.setPadding(dp(28), dp(28), dp(28), dp(28));
        box.addView(text("Нет связи с компьютером", 22, Color.WHITE, true));
        boolean hasInet = !prefs.getString("inet", "").isEmpty();
        TextView t = text("Пробовал: " + (prefs.getString("lan", "").isEmpty() ? "" : "по Wi-Fi " + prefs.getString("lan", "").replace("http://", ""))
                + (hasInet ? "\nи через интернет" : "") + "\n\nПроверьте:\n• компьютер включён, TenderBot запущен, есть интернет;\n"
                + "• в TenderBot → Настройки → «📱 Телефон» доступ включён;\n"
                + (hasInet ? "• если компьютер перезапускался — адрес через интернет мог смениться: наведите камеру на новый QR-код\n  (или он обновится сам, когда телефон будет в одной сети Wi-Fi с компьютером);\n"
                           : "• без Wi-Fi: на компьютере включите «Через интернет» и наведите камеру на тот QR-код;\n")
                + "• по Wi-Fi: телефон в той же сети, Windows разрешила доступ (брандмауэр → «Частные сети»).", 15, 0xFFCFD9D5, false);
        t.setLineSpacing(0, 1.2f);
        box.addView(t, lp(14));
        Button retry = new Button(this);
        retry.setText("Повторить");
        retry.setAllCaps(false);
        retry.setTextColor(Color.WHITE);
        retry.setTextSize(TypedValue.COMPLEX_UNIT_SP, 17);
        retry.setBackground(rounded(0xFF2E9B78, 12));
        LinearLayout.LayoutParams p1 = lp(24); p1.height = dp(54);
        box.addView(retry, p1);
        Button change = new Button(this);
        change.setText("Подключить заново (адрес, код, ссылка)");
        change.setAllCaps(false);
        change.setTextColor(0xFFCFD9D5);
        change.setBackground(rounded(0xFF24332E, 12));
        LinearLayout.LayoutParams p2 = lp(10); p2.height = dp(50);
        box.addView(change, p2);
        retry.setOnClickListener(new View.OnClickListener() { @Override public void onClick(View v) { retried = false; connect(); } });
        change.setOnClickListener(new View.OnClickListener() { @Override public void onClick(View v) { showSetup(null); } });
        root.addView(box, new FrameLayout.LayoutParams(-1, -1));
    }

    @Override
    protected void onActivityResult(int req, int res, Intent data) {
        if (req == FILE_REQ && fileCallback != null) {
            Uri[] result = null;
            if (res == RESULT_OK && data != null) {
                if (data.getClipData() != null) {
                    int n = data.getClipData().getItemCount();
                    result = new Uri[n];
                    for (int i = 0; i < n; i++) result[i] = data.getClipData().getItemAt(i).getUri();
                } else if (data.getData() != null) {
                    result = new Uri[]{data.getData()};
                }
            }
            fileCallback.onReceiveValue(result);
            fileCallback = null;
        }
        super.onActivityResult(req, res, data);
    }

    @Override
    public boolean onKeyDown(int keyCode, KeyEvent event) {
        if (keyCode == KeyEvent.KEYCODE_BACK && inLogin) {
            if (web != null && web.canGoBack()) web.goBack(); else finishLogin();
            return true;
        }
        if (keyCode == KeyEvent.KEYCODE_BACK && inSetup && web == null) {
            if (canGoLocal()) { inSetup = false; showLocal(); } else confirmExit();
            return true;
        }
        if (keyCode == KeyEvent.KEYCODE_BACK && local && web != null) {
            web.evaluateJavascript("(function(){if(window.__back)return window.__back();var s=document.getElementById('sh');if(s&&s.classList.contains('on')){s.classList.remove('on');return 'closed'}return 'none'})()",
                    new ValueCallback<String>() { @Override public void onReceiveValue(String v) { if (v == null || !v.contains("closed")) confirmExit(); } });
            return true;
        }
        if (keyCode == KeyEvent.KEYCODE_BACK && web != null && !showingError) {
            // сначала закрываем открытое окно внутри страницы, потом идём назад
            web.evaluateJavascript("(function(){var m=[].slice.call(document.querySelectorAll('.mbg')).filter(function(x){return getComputedStyle(x).display!=='none'});"
                    + "if(m.length){m.forEach(function(x){x.style.display='none'});return 'closed'}"
                    + "var on=document.querySelector('.page.on');if(on&&on.id!=='p-search'&&window.go){go('search');return 'home'}return 'none'})()",
                    new ValueCallback<String>() {
                        @Override public void onReceiveValue(String value) {
                            if (value != null && value.contains("none")) {
                                if (web.canGoBack()) web.goBack(); else if (fromLocal) { fromLocal = false; showLocal(); } else confirmExit();
                            }
                        }
                    });
            return true;
        }
        return super.onKeyDown(keyCode, event);
    }

    private void confirmExit() {
        new AlertDialog.Builder(this).setMessage("Выйти из TenderBot?")
                .setPositiveButton("Выйти", new android.content.DialogInterface.OnClickListener() {
                    @Override public void onClick(android.content.DialogInterface d, int i) { finish(); } })
                .setNegativeButton("Остаться", null)
                .setNeutralButton("Сменить компьютер", new android.content.DialogInterface.OnClickListener() {
                    @Override public void onClick(android.content.DialogInterface d, int i) { showSetup(null); } }).show();
    }
}
