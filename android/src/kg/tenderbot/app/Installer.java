package kg.tenderbot.app;

import android.app.Activity;
import android.app.PendingIntent;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.pm.PackageInstaller;
import android.content.pm.PackageManager;
import android.content.pm.ResolveInfo;
import android.net.Uri;
import android.os.Build;

import java.io.File;
import java.io.FileInputStream;
import java.io.InputStream;
import java.io.OutputStream;
import java.util.List;

/** Установка обновления системным установщиком Android — без сторонних программ
 *  (раньше файл открывался «чем угодно», и его перехватывали WPS Office, файловые менеджеры и т. п.). */
final class Installer {
    interface Done { void done(String error); }   // null — установщик открыт

    private static final String ACTION = "kg.tenderbot.app.INSTALL_STATUS";

    private static volatile boolean shown;

    static void install(final Activity a, final File apk, final Done cb) {
        try {
            shown = false;
            session(a, apk, cb);
            // на некоторых телефонах (MIUI и др.) окно установки из «сессии» не появляется — через 8 с открываем стандартный установщик
            new android.os.Handler(android.os.Looper.getMainLooper()).postDelayed(new Runnable() { @Override public void run() {
                if (!shown) { String e = viaPackageInstaller(a, apk); if (e != null) cb.done("Не получилось открыть установщик: " + e); }
            } }, 8000);
        } catch (Exception e) {
            // запасной путь: открыть файл именно системным установщиком
            String err = viaPackageInstaller(a, apk);
            cb.done(err == null ? null : "Не получилось открыть установщик: " + e.getMessage() + "; " + err);
        }
    }

    private static final File[] apk_ = new File[1];

    private static void session(final Activity a, File apk, final Done cb) throws Exception {
        apk_[0] = apk;
        PackageInstaller pi = a.getPackageManager().getPackageInstaller();
        PackageInstaller.SessionParams params = new PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL);
        params.setAppPackageName(a.getPackageName());
        int id = pi.createSession(params);
        PackageInstaller.Session s = pi.openSession(id);
        try {
            InputStream in = new FileInputStream(apk);
            OutputStream out = s.openWrite("TenderBot.apk", 0, apk.length());
            byte[] b = new byte[65536];
            int n;
            while ((n = in.read(b)) > 0) out.write(b, 0, n);
            s.fsync(out);
            out.close();
            in.close();
            final Context app = a.getApplicationContext();
            BroadcastReceiver r = new BroadcastReceiver() {
                @Override public void onReceive(Context c, Intent i) {
                    int st = i.getIntExtra(PackageInstaller.EXTRA_STATUS, PackageInstaller.STATUS_FAILURE);
                    shown = true;
                    if (st == PackageInstaller.STATUS_PENDING_USER_ACTION) {
                        Intent confirm = (Intent) i.getParcelableExtra(Intent.EXTRA_INTENT);
                        if (confirm != null) {
                            confirm.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                            try { a.startActivity(confirm); } catch (Exception e) { shown = false; viaPackageInstaller(a, apk_[0]); }
                        }
                        return;   // ждём, что ответит пользователь
                    }
                    try { app.unregisterReceiver(this); } catch (Exception ignored) { }
                    if (st != PackageInstaller.STATUS_SUCCESS && st != PackageInstaller.STATUS_FAILURE_ABORTED) {
                        String m = i.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE);
                        cb.done("Установка не прошла" + (m != null ? ": " + m : "") + " (код " + st + ")");
                    }
                }
            };
            if (Build.VERSION.SDK_INT >= 33) {   // RECEIVER_NOT_EXPORTED (метода нет в SDK 23, вызываем по имени)
                Context.class.getMethod("registerReceiver", BroadcastReceiver.class, IntentFilter.class, int.class)
                        .invoke(app, r, new IntentFilter(ACTION), 4);
            } else app.registerReceiver(r, new IntentFilter(ACTION));
            Intent ret = new Intent(ACTION).setPackage(a.getPackageName());
            int flags = PendingIntent.FLAG_UPDATE_CURRENT | (Build.VERSION.SDK_INT >= 31 ? 0x02000000 /* FLAG_MUTABLE */ : 0);
            PendingIntent p = PendingIntent.getBroadcast(app, id, ret, flags);
            s.commit(p.getIntentSender());
            cb.done(null);
        } catch (Exception e) {
            try { s.abandon(); } catch (Exception ignored) { }
            throw e;
        } finally {
            try { s.close(); } catch (Exception ignored) { }
        }
    }

    /** Открыть APK именно системным установщиком (а не WPS Office и т. п.). null — получилось. */
    static String viaPackageInstaller(Activity a, File apk) {
        try {
            shown = true;
            apk.setReadable(true, false);
            Intent i = new Intent(Build.VERSION.SDK_INT >= 24 ? "android.intent.action.INSTALL_PACKAGE" : Intent.ACTION_VIEW);
            // с Android 7 файл передаём через свой ContentProvider (content://), а не file:// — иначе его перехватывают другие программы
            i.setDataAndType(Build.VERSION.SDK_INT >= 24 ? ApkProvider.URI : Uri.fromFile(apk), "application/vnd.android.package-archive");
            i.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_GRANT_READ_URI_PERMISSION);
            List<ResolveInfo> all = a.getPackageManager().queryIntentActivities(i, PackageManager.MATCH_DEFAULT_ONLY);
            for (ResolveInfo ri : all) {
                String pkg = ri.activityInfo.packageName;
                if (pkg.contains("packageinstaller")) {
                    i.setClassName(pkg, ri.activityInfo.name);
                    break;
                }
            }
            a.startActivity(i);
            return null;
        } catch (Exception e) {
            return e.getMessage();
        }
    }

    private Installer() { }
}
