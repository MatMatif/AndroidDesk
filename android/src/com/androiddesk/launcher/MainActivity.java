package com.androiddesk.launcher;

import android.app.Activity;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.content.pm.ResolveInfo;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.provider.Settings;
import android.view.View;
import android.view.WindowManager;
import android.webkit.JavascriptInterface;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;

import org.json.JSONArray;
import org.json.JSONObject;

import java.net.HttpURLConnection;
import java.net.URL;
import java.util.Collections;
import java.util.List;

/**
 * Écran d'accueil plein écran : affiche l'interface servie par le programme PC
 * à travers le tunnel USB (adb reverse), ou un écran d'attente si le PC est absent.
 */
public class MainActivity extends Activity {
    private static final String HOME = "http://localhost:8765/";
    private static final String OFFLINE = "file:///android_asset/offline.html";
    private static final int RETRY_MS = 2000;

    private final Handler handler = new Handler(Looper.getMainLooper());
    private WebView web;
    private boolean offline;
    private boolean resumed;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);

        web = new WebView(this);
        web.setBackgroundColor(0xFF121214);
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        web.addJavascriptInterface(new Bridge(), "AndroidDesk");
        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest r) {
                // Le pont JavaScript ne doit jamais être exposé à une autre page.
                String url = r.getUrl().toString();
                return !(url.startsWith(HOME) || url.equals(OFFLINE));
            }

            @Override
            public void onReceivedError(WebView v, WebResourceRequest r, WebResourceError e) {
                if (r.isForMainFrame() && !offline) showOffline();
            }
        });
        setContentView(web);
        web.loadUrl(HOME);
    }

    private void showOffline() {
        offline = true;
        web.loadUrl(OFFLINE);
        scheduleProbe();
    }

    private void scheduleProbe() {
        handler.removeCallbacks(probe);
        if (offline && resumed) handler.postDelayed(probe, RETRY_MS);
    }

    private final Runnable probe = new Runnable() {
        @Override
        public void run() {
            new Thread(new Runnable() {
                @Override
                public void run() {
                    final boolean up = serverUp();
                    handler.post(new Runnable() {
                        @Override
                        public void run() {
                            if (!offline) return;
                            if (up) {
                                offline = false;
                                web.loadUrl(HOME);
                            } else {
                                scheduleProbe();
                            }
                        }
                    });
                }
            }).start();
        }
    };

    private static boolean serverUp() {
        try {
            HttpURLConnection c = (HttpURLConnection) new URL(HOME + "api/state").openConnection();
            c.setConnectTimeout(1000);
            c.setReadTimeout(1500);
            try {
                return c.getResponseCode() == 200;
            } finally {
                c.disconnect();
            }
        } catch (Exception e) {
            return false;
        }
    }

    @Override
    protected void onResume() {
        super.onResume();
        resumed = true;
        scheduleProbe();
    }

    @Override
    protected void onPause() {
        resumed = false;
        handler.removeCallbacks(probe);
        super.onPause();
    }

    @Override
    public void onWindowFocusChanged(boolean hasFocus) {
        super.onWindowFocusChanged(hasFocus);
        if (hasFocus) {
            getWindow().getDecorView().setSystemUiVisibility(
                    View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY
                            | View.SYSTEM_UI_FLAG_FULLSCREEN
                            | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                            | View.SYSTEM_UI_FLAG_LAYOUT_STABLE
                            | View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN
                            | View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION);
        }
    }

    @Override
    public void onBackPressed() {
        // C'est l'écran d'accueil : Retour ne fait rien.
    }

    /** Fonctions Android appelables depuis l'interface web. */
    private class Bridge {
        @JavascriptInterface
        public void openSettings() {
            startActivity(new Intent(Settings.ACTION_SETTINGS));
        }

        @JavascriptInterface
        public String listApps() {
            PackageManager pm = getPackageManager();
            Intent main = new Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER);
            List<ResolveInfo> found = pm.queryIntentActivities(main, 0);
            Collections.sort(found, new ResolveInfo.DisplayNameComparator(pm));
            JSONArray out = new JSONArray();
            try {
                for (ResolveInfo r : found) {
                    String pkg = r.activityInfo.packageName;
                    if (pkg.equals(getPackageName())) continue;
                    out.put(new JSONObject().put("pkg", pkg).put("label", r.loadLabel(pm).toString()));
                }
            } catch (org.json.JSONException e) {
                // put() ne lève que pour des clés nulles ou des nombres invalides : impossible ici.
            }
            return out.toString();
        }

        @JavascriptInterface
        public void launchApp(String pkg) {
            Intent i = getPackageManager().getLaunchIntentForPackage(pkg);
            if (i != null) startActivity(i);
        }
    }
}
