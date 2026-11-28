package kg.tenderbot.app;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.security.KeyStore;
import java.security.cert.CertificateException;
import java.security.cert.CertificateFactory;
import java.security.cert.X509Certificate;
import java.util.ArrayList;
import java.util.Collection;
import java.util.List;

import javax.net.ssl.HttpsURLConnection;
import javax.net.ssl.SSLContext;
import javax.net.ssl.TrustManager;
import javax.net.ssl.TrustManagerFactory;
import javax.net.ssl.X509TrustManager;

/**
 * HTTPS к порталу закупок с телефона.
 * Некоторые сайты не отдают «промежуточный» сертификат — браузер на компьютере докачивает его сам
 * (по ссылке внутри сертификата), а Android — нет и пишет «Trust anchor … not found».
 * Здесь делаем как браузер: докачиваем недостающий сертификат и проверяем цепочку обычной проверкой Android.
 */
public class Net {
    private static SSLContext ctx;
    private static volatile String note = "";

    static String note() { return note; }

    private static X509TrustManager systemTm() throws Exception {
        TrustManagerFactory f = TrustManagerFactory.getInstance(TrustManagerFactory.getDefaultAlgorithm());
        f.init((KeyStore) null);
        for (TrustManager t : f.getTrustManagers()) if (t instanceof X509TrustManager) return (X509TrustManager) t;
        throw new Exception("нет проверки сертификатов");
    }

    /** Адрес «где взять издателя» из сертификата (Authority Information Access → caIssuers). */
    static String issuerUrl(X509Certificate c) {
        byte[] ext = c.getExtensionValue("1.3.6.1.5.5.7.1.1");
        if (ext == null) return null;
        String s;
        try { s = new String(ext, "ISO-8859-1"); } catch (Exception e) { return null; }
        // в расширении два адреса: OCSP (oid ...48.1) и caIssuers (oid ...48.2) — берём тот, что после 48.2
        int ca = s.indexOf("+\u0006\u0001\u0005\u0005\u00070\u0002");
        int from = ca >= 0 ? ca : 0;
        int h = s.indexOf("http", from);
        if (h < 0) return null;
        int len = h >= 1 ? (s.charAt(h - 1) & 0xff) : -1;
        if (len > 0 && h + len <= s.length()) return s.substring(h, h + len);
        int e = h;
        while (e < s.length() && s.charAt(e) > 32 && s.charAt(e) < 127) e++;
        return s.substring(h, e);
    }

    private static List<X509Certificate> download(String url) throws Exception {
        HttpURLConnection con = (HttpURLConnection) new URL(url).openConnection();
        con.setConnectTimeout(8000);
        con.setReadTimeout(10000);
        InputStream in = con.getInputStream();
        ByteArrayOutputStream bo = new ByteArrayOutputStream();
        byte[] b = new byte[4096];
        int n;
        while ((n = in.read(b)) > 0) bo.write(b, 0, n);
        in.close();
        CertificateFactory cf = CertificateFactory.getInstance("X.509");
        List<X509Certificate> out = new ArrayList<>();
        try {
            Collection<? extends java.security.cert.Certificate> cs = cf.generateCertificates(new java.io.ByteArrayInputStream(bo.toByteArray()));
            for (java.security.cert.Certificate c : cs) out.add((X509Certificate) c);
        } catch (Exception e) {
            out.add((X509Certificate) cf.generateCertificate(new java.io.ByteArrayInputStream(bo.toByteArray())));
        }
        return out;
    }

    private static android.content.Context app;
    static void init(android.content.Context c) {
        app = c.getApplicationContext();
        // куки для сайтов, где нужен вход гостем (tenders.kg)
        if (java.net.CookieHandler.getDefault() == null) java.net.CookieHandler.setDefault(new java.net.CookieManager(null, java.net.CookiePolicy.ACCEPT_ALL));
    }

    /** Вшитые сертификаты издателя портала (res/raw/portal_ca.pem): промежуточный R36 + корень R46 (из списка Mozilla). */
    private static List<X509Certificate> bundled() {
        List<X509Certificate> out = new ArrayList<>();
        if (app == null) return out;
        try {
            InputStream in = app.getResources().openRawResource(R.raw.portal_ca);
            CertificateFactory cf = CertificateFactory.getInstance("X.509");
            for (java.security.cert.Certificate c : cf.generateCertificates(in)) out.add((X509Certificate) c);
            in.close();
        } catch (Exception ignored) { }
        return out;
    }

    /** Проверка цепочки с вшитым корнем R46 (обычная проверка PKIX, только доверенный корень добавлен). */
    private static boolean checkBundled(X509Certificate[] chain, String auth) {
        try {
            List<X509Certificate> b = bundled();
            if (b.isEmpty()) return false;
            KeyStore ks = KeyStore.getInstance(KeyStore.getDefaultType());
            ks.load(null, null);
            List<X509Certificate> full = new ArrayList<>();
            for (X509Certificate c : chain) full.add(c);
            for (X509Certificate c : b) {
                if (c.getSubjectX500Principal().equals(c.getIssuerX500Principal())) ks.setCertificateEntry("root" + ks.size(), c);   // корень
                else full.add(c);                                                                                        // промежуточный
            }
            TrustManagerFactory f = TrustManagerFactory.getInstance(TrustManagerFactory.getDefaultAlgorithm());
            f.init(ks);
            for (TrustManager t : f.getTrustManagers())
                if (t instanceof X509TrustManager) { ((X509TrustManager) t).checkServerTrusted(full.toArray(new X509Certificate[0]), auth); return true; }
        } catch (Exception e) { note = "вшитые сертификаты не подошли: " + e.getMessage(); }
        return false;
    }

    /** Для невидимого браузера: сертификат сайта выдан Sectigo R36, а корня R46 нет в телефоне.
     *  Проверяем цепочку обычной проверкой с вшитым корнем + что сертификат выдан именно на этот адрес. */
    static boolean verifyLeaf(X509Certificate leaf, String host) {
        if (leaf == null || host == null) return false;
        try { leaf.checkValidity(); } catch (Exception e) { return false; }
        if (!hostMatches(leaf, host)) return false;
        String auth = "EC".equalsIgnoreCase(leaf.getPublicKey().getAlgorithm()) ? "ECDHE_ECDSA" : "ECDHE_RSA";
        return checkBundled(new X509Certificate[]{leaf}, auth);
    }

    private static boolean hostMatches(X509Certificate c, String host) {
        host = host.toLowerCase(java.util.Locale.ROOT);
        try {
            java.util.Collection<java.util.List<?>> sans = c.getSubjectAlternativeNames();
            if (sans == null) return false;
            for (java.util.List<?> e : sans) {
                if (e.size() < 2 || !Integer.valueOf(2).equals(e.get(0))) continue;   // 2 = DNS-имя
                String n = String.valueOf(e.get(1)).toLowerCase(java.util.Locale.ROOT);
                if (n.equals(host)) return true;
                if (n.startsWith("*.") && host.endsWith(n.substring(1)) && host.indexOf('.') == host.length() - n.length() + 1) return true;
            }
        } catch (Exception ignored) { }
        return false;
    }

    private static synchronized SSLContext context() throws Exception {
        if (ctx != null) return ctx;
        final X509TrustManager sys = systemTm();
        X509TrustManager tm = new X509TrustManager() {
            @Override public void checkClientTrusted(X509Certificate[] chain, String auth) throws CertificateException { sys.checkClientTrusted(chain, auth); }
            @Override public X509Certificate[] getAcceptedIssuers() { return sys.getAcceptedIssuers(); }
            @Override public void checkServerTrusted(X509Certificate[] chain, String auth) throws CertificateException {
                try { sys.checkServerTrusted(chain, auth); return; } catch (CertificateException first) {
                    if (checkBundled(chain, auth)) { note = ""; return; }
                    // докачиваем недостающих издателей (до 3 уровней) и проверяем цепочку снова
                    List<X509Certificate> full = new ArrayList<>();
                    for (X509Certificate c : chain) full.add(c);
                    X509Certificate last = full.get(full.size() - 1);
                    for (int i = 0; i < 3; i++) {
                        if (last.getIssuerX500Principal().equals(last.getSubjectX500Principal())) break;
                        String u = issuerUrl(last);
                        if (u == null) break;
                        try {
                            List<X509Certificate> got = download(u);
                            if (got.isEmpty()) break;
                            full.addAll(got);
                            last = got.get(got.size() - 1);
                            try {
                                sys.checkServerTrusted(full.toArray(new X509Certificate[0]), auth);
                                note = "";
                                return;
                            } catch (CertificateException ignored) { }
                        } catch (Exception e) { break; }
                    }
                    X509Certificate top = full.get(full.size() - 1);
                    note = "цепочка " + full.size() + " серт., издатель: " + top.getIssuerX500Principal().getName()
                            + (issuerUrl(top) == null ? " (адреса издателя нет)" : "");
                    throw first;
                }
            }
        };
        SSLContext c = SSLContext.getInstance("TLS");
        c.init(null, new TrustManager[]{tm}, null);
        ctx = c;
        return ctx;
    }

    /** Открыть HTTPS-адрес с «докачкой» промежуточного сертификата. */
    static HttpURLConnection open(String url) throws Exception {
        HttpURLConnection con = (HttpURLConnection) new URL(url).openConnection();
        if (con instanceof HttpsURLConnection) ((HttpsURLConnection) con).setSSLSocketFactory(context().getSocketFactory());
        return con;
    }

    /** Ошибка сертификата в WebView: пропускаем только «издатель неизвестен» (код 3), если сертификат сайта
     *  проходит обычную проверку со вшитыми корнями (Sectigo R46, HARICA) и выдан на этот адрес. Иначе — отказ. */
    static boolean webSslOk(android.net.http.SslError e) {
        try {
            java.security.cert.X509Certificate x = null;
            if (android.os.Build.VERSION.SDK_INT >= 29) x = (java.security.cert.X509Certificate) e.getCertificate().getClass().getMethod("getX509Certificate").invoke(e.getCertificate());
            if (x == null) {
                byte[] b = android.net.http.SslCertificate.saveState(e.getCertificate()).getByteArray("x509-certificate");
                if (b != null) x = (java.security.cert.X509Certificate) java.security.cert.CertificateFactory.getInstance("X.509").generateCertificate(new java.io.ByteArrayInputStream(b));
            }
            String host = android.net.Uri.parse(e.getUrl()).getHost();
            return e.getPrimaryError() == android.net.http.SslError.SSL_UNTRUSTED && verifyLeaf(x, host);
        } catch (Throwable t) { return false; }
    }
}
