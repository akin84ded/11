#!/usr/bin/env python3
from pathlib import Path
import sys

root = Path(sys.argv[1])
gradle = root / "build.gradle"
main = root / "src/main"
java = main / "java/ru/mos2/app/MainActivity.java"
manifest = main / "AndroidManifest.xml"
strings = main / "res/values/strings.xml"

java.parent.mkdir(parents=True, exist_ok=True)
java.write_text(r'''package ru.mos2.app;

import android.app.Activity;
import android.app.AlertDialog;
import android.os.Bundle;
import android.content.SharedPreferences;
import android.content.Intent;
import android.graphics.Typeface;
import android.view.Gravity;
import android.view.View;
import android.widget.*;
import android.text.TextWatcher;
import android.text.Editable;
import android.Manifest;
import android.content.pm.PackageManager;
import androidx.core.app.ActivityCompat;
import androidx.core.content.ContextCompat;
import androidx.work.Constraints;
import androidx.work.NetworkType;
import androidx.work.PeriodicWorkRequest;
import androidx.work.ExistingPeriodicWorkPolicy;
import androidx.work.WorkManager;
import org.json.JSONArray;
import org.json.JSONObject;
import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.util.*;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public class MainActivity extends Activity {
    private SharedPreferences prefs;
    private boolean plansReadFailed=false;
    private LinearLayout list, root, analytics, watchList, portfolioList, scanResults;
    private final ExecutorService calendarIo = Executors.newSingleThreadExecutor();
    private final ExecutorService scanIo = Executors.newSingleThreadExecutor();
    private final ArrayList<Candidate> candidates = new ArrayList<>();
    private final ArrayList<Holding> holdings = new ArrayList<>();
    private AutoCompleteTextView search;
    private ArrayAdapter<String> searchAdapter;
    private TextView status, backfillStatus, candleQualityStatus;
    private final ExecutorService io = Executors.newSingleThreadExecutor();
    private final ArrayList<Stock> stocks = new ArrayList<>();
    private static final String CACHE = "quotes_cache";
    private static final int REQUEST_EXPORT_BACKUP = 8101;
    private static final int REQUEST_IMPORT_BACKUP = 8102;
    private static class Stock {
        String ticker, name, price, change; String source="LAST", isin="";
        double changePct;
        Stock(String t, String n, String p, String c, double pct) { ticker=t; name=n; price=p; change=c; changePct=pct; }
    }
    private static class Candidate {
        String ticker, period, recommendation; double entry, stop, target; int score;
        Candidate(String t,double e,double s,double g){this(t,e,s,g,"Среднесрочный");}
        Candidate(String t,double e,double s,double g,String p){ticker=t;entry=e;stop=s;target=g;period=p;recommendation="Не оценено";score=0;}
    }
    private static class Holding {
        String ticker; double quantity,buy,stop,target;
        Holding(String t,double q,double b,double s,double g){ticker=t;quantity=q;buy=b;stop=s;target=g;}
    }

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        prefs = getSharedPreferences("prosperity", MODE_PRIVATE);
        // 3.14.0: create a transactional SQLite snapshot of legacy preferences.
        // SharedPreferences remain intact and authoritative during the transition.
        try { new ProsperityDatabase(this).syncLegacyPreferences(prefs); }
        catch (Exception storageError) { android.util.Log.e("Analitika", "SQLite snapshot failed", storageError); }
        loadPlans();
        buildScreen();
        requestNotificationPermission();
        schedulePriceMonitor();
        scheduleCandleBackfill();
        showCached();
        renderPlans();
        refreshQuotes();
    }

    private void requestNotificationPermission() {
        if (android.os.Build.VERSION.SDK_INT >= 33 && ContextCompat.checkSelfPermission(this, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
            ActivityCompat.requestPermissions(this, new String[]{Manifest.permission.POST_NOTIFICATIONS}, 701);
        }
    }
    private void schedulePriceMonitor() {
        Constraints constraints = new Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build();
        PeriodicWorkRequest request = new PeriodicWorkRequest.Builder(PriceMonitorWorker.class, 15, java.util.concurrent.TimeUnit.MINUTES).setConstraints(constraints).build();
        WorkManager.getInstance(this).enqueueUniquePeriodicWork("prosperity-price-monitor", ExistingPeriodicWorkPolicy.KEEP, request);
    }
    // Incremental daily-history backfill; periodic work resumes from its saved ticker offset.
    private void scheduleCandleBackfill() {
        Constraints constraints = new Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build();
        PeriodicWorkRequest request = new PeriodicWorkRequest.Builder(CandleBackfillWorker.class, 15, java.util.concurrent.TimeUnit.MINUTES)
            .setConstraints(constraints).build();
        WorkManager.getInstance(this).enqueueUniquePeriodicWork("analitika-candle-backfill", ExistingPeriodicWorkPolicy.KEEP, request);
    }

    private int dp(float n) { return (int)(n * getResources().getDisplayMetrics().density + .5f); }
    private TextView text(String s, int size, boolean bold) {
        TextView v = new TextView(this); v.setText(s); v.setTextSize(size);
        v.setTextColor(0xff20252b); v.setPadding(dp(2),dp(5),dp(2),dp(5));
        if (bold) v.setTypeface(null, Typeface.BOLD);
        return v;
    }
    private void buildScreen() {
        LinearLayout shell = new LinearLayout(this);
        shell.setOrientation(LinearLayout.VERTICAL);
        shell.setBackgroundColor(0xfff5f7fa);
        setContentView(shell);
        String installedVersion;
        try { installedVersion = getPackageManager().getPackageInfo(getPackageName(), 0).versionName; }
        catch (android.content.pm.PackageManager.NameNotFoundException e) { installedVersion = null; }
        shell.addView(text("Аналитика"+(installedVersion==null?"":" "+installedVersion), 24, true));
        android.widget.FrameLayout content = new android.widget.FrameLayout(this);
        shell.addView(content, new LinearLayout.LayoutParams(-1, 0, 1));
        ScrollView[] pages = new ScrollView[3];
        LinearLayout[] panels = new LinearLayout[3];
        Button[] tabs = new Button[3];
        String[] names = {"Мой портфель", "Перспективные", "Рынок"};
        LinearLayout navigation = new LinearLayout(this);
        navigation.setOrientation(LinearLayout.HORIZONTAL);
        for (int i=0; i<3; i++) {
            pages[i] = new ScrollView(this);
            pages[i].setFillViewport(true);
            panels[i] = new LinearLayout(this);
            panels[i].setOrientation(LinearLayout.VERTICAL);
            panels[i].setPadding(dp(16),dp(10),dp(16),dp(20));
            pages[i].addView(panels[i]);
            content.addView(pages[i], new android.widget.FrameLayout.LayoutParams(-1,-1));
            tabs[i] = new Button(this);
            tabs[i].setText(names[i]);
            tabs[i].setAllCaps(false);
            tabs[i].setTextSize(12);
            tabs[i].setMinWidth(0);
            tabs[i].setMinimumWidth(0);
            tabs[i].setPadding(dp(2),dp(8),dp(2),dp(8));
            navigation.addView(tabs[i], new LinearLayout.LayoutParams(0,-2,1));
            final int selected = i;
            tabs[i].setOnClickListener(v -> selectTab(selected, pages, tabs));
        }
        shell.addView(navigation);
        root = panels[2];
        Button qualityForecast=new Button(this);qualityForecast.setText("Проверить результаты прогнозов");root.addView(qualityForecast);
        TextView forecastQuality=text("Оценка накопленных прогнозов",14,false);root.addView(forecastQuality);
        qualityForecast.setOnClickListener(v->{qualityForecast.setEnabled(false);io.execute(()->{String report;try{report=evaluateForecasts();}catch(Exception e){report="Ошибка проверки: "+e.getClass().getSimpleName();}final String result=report;runOnUiThread(()->{forecastQuality.setText(result);qualityForecast.setEnabled(true);});});});
        root.addView(text("Акции • котировки MOEX • заметки без сервера", 14, false));
        LinearLayout bar = new LinearLayout(this); bar.setOrientation(LinearLayout.HORIZONTAL);
        search = new AutoCompleteTextView(this); search.setSingleLine(true); search.setThreshold(1); search.setCompletionHint("Выберите инструмент по тикеру или названию"); search.setHint("Начните вводить тикер или название, например Сбербанк");
        search.setOnItemClickListener((parent,view,position,id) -> { String choice=(String)parent.getItemAtPosition(position); int sep=choice.indexOf(" — "); String ticker=sep>0?choice.substring(0,sep):choice; search.setText(ticker); search.setSelection(ticker.length()); render(ticker); });
        bar.addView(search, new LinearLayout.LayoutParams(0,dp(52),1));
        Button find = new Button(this); find.setText("Найти"); bar.addView(find);
        root.addView(bar);
        Button update = new Button(this); update.setText("Обновить котировки из интернета");
        root.addView(update);
        status = text("Котировки загружаются…", 13, false); root.addView(status);
        root.addView(text("Загрузка исторических данных", 19, true));
        root.addView(text("Фоновая загрузка дневных свечей MOEX: до 24 инструментов за цикл (ограничение по времени), история до 5 лет; для накопленной базы — обновление с перекрытием 30 дней. Работает при подключении к сети.", 12, false));
        backfillStatus = text("Состояние загрузки будет показано после обновления.", 13, false);
        root.addView(backfillStatus);
        Button refreshBackfill = new Button(this); refreshBackfill.setText("Обновить состояние загрузки");
        root.addView(refreshBackfill);
        refreshBackfill.setOnClickListener(v -> updateBackfillStatus());
        updateBackfillStatus();
        root.addView(text("Контроль качества дневной истории", 19, true));
        root.addView(text("Сводная проверка локальных свечей по каталогу. Устаревшей считается последняя свеча старше 7 календарных дней — это консервативный порог, не проверка каждого торгового дня.", 12, false));
        candleQualityStatus = text("Проверка качества ещё не выполнена.", 13, false);
        root.addView(candleQualityStatus);
        Button refreshQuality = new Button(this); refreshQuality.setText("Проверить качество истории");
        root.addView(refreshQuality);
        refreshQuality.setOnClickListener(v -> updateCandleQualityStatus());
        updateCandleQualityStatus();
        root.addView(text("Аналитика рынка", 21, true));
        analytics = new LinearLayout(this); analytics.setOrientation(LinearLayout.VERTICAL);
        root.addView(analytics);
        root.addView(text("Котировки и заметки", 20, true));
        list = new LinearLayout(this); list.setOrientation(LinearLayout.VERTICAL); root.addView(list);
        find.setOnClickListener(v -> render(search.getText().toString()));
        search.setOnEditorActionListener((v,a,e) -> { render(search.getText().toString()); return true; });
        update.setOnClickListener(v -> refreshQuotes());
        LinearLayout backupBar = new LinearLayout(this); backupBar.setOrientation(LinearLayout.HORIZONTAL);
        Button exportBackup = new Button(this); exportBackup.setText("Экспорт данных");
        Button importBackup = new Button(this); importBackup.setText("Импорт данных");
        backupBar.addView(exportBackup, new LinearLayout.LayoutParams(0, -2, 1));
        backupBar.addView(importBackup, new LinearLayout.LayoutParams(0, -2, 1));
        root.addView(backupBar);
        root.addView(text("Резервная копия включает портфель, кандидатов, заметки и локальный кэш котировок. Храните файл в безопасном месте.", 12, false));
        exportBackup.setOnClickListener(v -> chooseBackupExport());
        importBackup.setOnClickListener(v -> chooseBackupImport());
        root = panels[1];
        Button scan=new Button(this);scan.setText("Найти перспективные акции");root.addView(scan);
        scanResults=new LinearLayout(this);scanResults.setOrientation(LinearLayout.VERTICAL);root.addView(scanResults);
        scan.setOnClickListener(v->scanProspects(scan));
        root.addView(text("Кандидаты — план входа", 20, true));
        root.addView(text("Добавляйте интересующие тикеры вручную и задавайте цену входа, стоп и цель.",12,false));
        Button addCandidate = new Button(this); addCandidate.setText("Добавить кандидата");
        root.addView(addCandidate); watchList = new LinearLayout(this); watchList.setOrientation(LinearLayout.VERTICAL); root.addView(watchList);
        addCandidate.setOnClickListener(v -> candidateDialog(null));
        root = panels[0];
        Button refreshPortfolio=new Button(this);refreshPortfolio.setText("Обновить котировки");root.addView(refreshPortfolio);refreshPortfolio.setOnClickListener(v->refreshQuotes());
        root.addView(text("Мои акции — портфель", 20, true));
        root.addView(text("Здесь учитываются только ваши реальные позиции: количество и цена покупки.",12,false));
        Button addHolding = new Button(this); addHolding.setText("Добавить акцию в портфель");
        root.addView(addHolding); portfolioList = new LinearLayout(this); portfolioList.setOrientation(LinearLayout.VERTICAL); root.addView(portfolioList);
        addHolding.setOnClickListener(v -> holdingDialog(null));
        selectTab(Math.max(0, Math.min(2, prefs.getInt("ui_selected_tab", 0))), pages, tabs);
    }

    private void selectTab(int selected, ScrollView[] pages, Button[] tabs) {
        for (int i=0; i<pages.length; i++) {
            pages[i].setVisibility(i==selected ? View.VISIBLE : View.GONE);
            tabs[i].setSelected(i==selected);
            tabs[i].setTextColor(i==selected ? 0xff174ea6 : 0xff52606d);
            tabs[i].setTypeface(null, i==selected ? Typeface.BOLD : Typeface.NORMAL);
        }
        prefs.edit().putInt("ui_selected_tab", selected).apply();
    }

    private void updateBackfillStatus() {
        if (backfillStatus == null || prefs == null) return;
        int total = prefs.getInt("candle_backfill_catalog_size", 0);
        int offset = prefs.getInt("candle_backfill_offset", 0);
        String lastTicker = prefs.getString("candle_backfill_last_ticker", "");
        long lastSuccess = prefs.getLong("candle_backfill_last_success", 0);
        long lastAttempt = prefs.getLong("candle_backfill_last_attempt", 0);
        int completedPasses = prefs.getInt("candle_backfill_completed_passes", 0);
        String lastError = prefs.getString("candle_backfill_last_error", "");
        String lastErrorTicker = prefs.getString("candle_backfill_last_error_ticker", "");
        java.text.SimpleDateFormat statusDateFormat = new java.text.SimpleDateFormat("dd.MM.yyyy HH:mm", java.util.Locale.getDefault());
        String updated = lastSuccess > 0 ? statusDateFormat.format(new java.util.Date(lastSuccess)) : "успешных обновлений пока не было";
        String attempted = lastAttempt > 0 ? statusDateFormat.format(new java.util.Date(lastAttempt)) : "запусков пока не было";
        int percent = total > 0 ? Math.min(100, Math.max(0, (int)(100L * offset / total))) : 0;
        String progressText = total > 0
            ? "Завершено обходов (включая ошибки): " + completedPasses + ". Текущий проход: " + offset + " из " + total + " (" + percent + "%)."
            : "Каталог пока не загружен или ещё не сохранён в базе.";
        String message = progressText + "\nПоследний запуск: " + attempted +
            "\nПоследний тикер: " + (lastTicker.isEmpty() ? "—" : lastTicker) +
            "\nПоследнее успешное обновление: " + updated;
        if (!lastError.isEmpty()) message += "\nОшибка в " + (lastErrorTicker.isEmpty() ? "инструменте" : lastErrorTicker) + ": " + lastError;
        backfillStatus.setText(message);
    }

    // Fetch the official MOEX stock-market calendar for the same rolling period as candle history.
    private JSONObject fetchCalendarPage(String from,String till,int start) throws Exception {
        Exception last=null;
        for(String base:new String[]{"https://iss.moex.com/iss/calendars/stock","https://apim.moex.com/iss/calendars/stock.json"}){
            HttpURLConnection connection=null;
            try{
                connection=(HttpURLConnection)new URL(base+"?iss.meta=off&show_all_days=1&iss.only=off_days&from="+from+"&till="+till+"&start="+start).openConnection();
                connection.setInstanceFollowRedirects(false);
                connection.setConnectTimeout(12000);connection.setReadTimeout(20000);
                connection.setRequestProperty("Accept","application/json");
                connection.setRequestProperty("User-Agent","Analitika-Android/1.0");
                int code=connection.getResponseCode();
                if(code!=200)throw new IOException("HTTP "+code);
                ByteArrayOutputStream out=new ByteArrayOutputStream();
                try(InputStream in=connection.getInputStream()){
                    byte[] buf=new byte[8192];int n;
                    while((n=in.read(buf))!=-1){if(out.size()+n>2000000)throw new IOException("Слишком большой ответ календаря");out.write(buf,0,n);}
                }
                JSONObject result=new JSONObject(new String(out.toByteArray(),StandardCharsets.UTF_8));
                if(result.optJSONObject("off_days")==null)throw new IOException("Нет таблицы off_days");
                return result;
            }catch(Exception e){last=e;android.util.Log.w("Analitika","Calendar endpoint failed: "+base,e);}
            finally{if(connection!=null)connection.disconnect();}
        }
        throw new IOException("Календарь MOEX недоступен: "+from+" — "+till,last);
    }

    private JSONObject fetchStockCalendar() throws Exception {
        java.text.SimpleDateFormat fmt = new java.text.SimpleDateFormat("yyyy-MM-dd", java.util.Locale.US);
        fmt.setTimeZone(java.util.TimeZone.getTimeZone("Europe/Moscow"));
        java.util.Calendar tillCal = java.util.Calendar.getInstance(java.util.TimeZone.getTimeZone("Europe/Moscow"));
        java.util.Calendar fromCal = (java.util.Calendar)tillCal.clone();
        fromCal.add(java.util.Calendar.YEAR, -5);
        java.util.Calendar cursor = (java.util.Calendar)fromCal.clone();
        JSONArray combinedRows = new JSONArray();
        JSONArray combinedColumns = new JSONArray();
        combinedColumns.put("tradedate");
        combinedColumns.put("is_traded");
        combinedColumns.put("reason");
        while (!cursor.after(tillCal)) {
            java.util.Calendar chunkEnd = (java.util.Calendar)cursor.clone();
            chunkEnd.set(java.util.Calendar.MONTH, java.util.Calendar.DECEMBER);
            chunkEnd.set(java.util.Calendar.DAY_OF_MONTH, 31);
            if (chunkEnd.after(tillCal)) chunkEnd = (java.util.Calendar)tillCal.clone();
            String from = fmt.format(cursor.getTime());
            String till = fmt.format(chunkEnd.getTime());
            HashSet<String> calendarDates=new HashSet<>();
            long expectedDays=java.time.temporal.ChronoUnit.DAYS.between(java.time.LocalDate.parse(from),java.time.LocalDate.parse(till))+1;
            for(int page=0;calendarDates.size()<expectedDays;page++){
                if(page>=366)throw new IOException("Превышен лимит страниц календаря");
                JSONObject response=fetchCalendarPage(from,till,calendarDates.size());
                JSONObject block = response.optJSONObject("off_days");
                JSONArray columns = block == null ? null : block.optJSONArray("columns");
                JSONArray rows = block == null ? null : block.optJSONArray("data");
                if (columns == null || rows == null || rows.length() == 0)
                    throw new IOException("MOEX calendar returned no dates for " + from + ".." + till);
                int dateIndex = -1, tradedIndex = -1, reasonIndex = -1;
                for (int i=0; i<columns.length(); i++) {
                    String name = columns.optString(i);
                    if ("tradedate".equals(name)) dateIndex=i;
                    else if ("is_traded".equals(name)) tradedIndex=i;
                    else if ("reason".equals(name)) reasonIndex=i;
                }
                if (dateIndex < 0 || tradedIndex < 0 || reasonIndex < 0)
                    throw new IOException("Unexpected MOEX calendar columns for " + from + ".." + till);
                for (int i=0; i<rows.length(); i++) {
                    JSONArray source = rows.optJSONArray(i);
                    if (source == null) continue;
                    JSONArray row = new JSONArray();
                    String day=source.optString(dateIndex);java.time.LocalDate.parse(day);
                    if(day.compareTo(from)<0||day.compareTo(till)>0||!calendarDates.add(day))throw new IOException("Некорректная дата календаря "+day);
                    row.put(day);
                    row.put(source.opt(tradedIndex));
                    row.put(source.opt(reasonIndex));
                    combinedRows.put(row);
                }
            }
            cursor = (java.util.Calendar)chunkEnd.clone();
            cursor.add(java.util.Calendar.DAY_OF_YEAR, 1);
        }
        if (combinedRows.length() == 0) throw new IOException("MOEX calendar returned no dates");
        JSONObject combined = new JSONObject();
        combined.put("columns", combinedColumns);
        combined.put("data", combinedRows);
        return combined;
    }

    private void updateCandleQualityStatus() {
        if (candleQualityStatus == null) return;
        candleQualityStatus.setText("Загружаю календарь MOEX и проверяю историю…");
        calendarIo.execute(() -> {
            String report;
            ProsperityDatabase db = new ProsperityDatabase(this);
            try {
                String calendarWarning = "";
                try {
                    long lastCalendar=prefs.getLong("calendar_verified_at",0);
                    boolean calendarPresent=false;
                    java.time.LocalDate calendarToday=java.time.LocalDate.now(java.time.ZoneId.of("Europe/Moscow"));
                    try(android.database.Cursor coverage=db.getReadableDatabase().rawQuery("SELECT MIN(tradedate),MAX(tradedate),COUNT(*) FROM stock_calendar WHERE tradedate BETWEEN ? AND ?",new String[]{calendarToday.minusYears(5).toString(),calendarToday.toString()})){
                        if(coverage.moveToFirst()&&!coverage.isNull(0)&&!coverage.isNull(1)){
                            java.time.LocalDate first=java.time.LocalDate.parse(coverage.getString(0)),last=java.time.LocalDate.parse(coverage.getString(1));
                            java.time.LocalDate today=java.time.LocalDate.now(java.time.ZoneId.of("Europe/Moscow"));
                            calendarPresent=!first.isAfter(today.minusYears(5))&&!last.isBefore(today)&&coverage.getLong(2)==java.time.temporal.ChronoUnit.DAYS.between(first,last)+1;
                        }
                    }
                    if(!calendarPresent||lastCalendar>System.currentTimeMillis()||System.currentTimeMillis()-lastCalendar>86400000L){
                    JSONObject calendar = fetchStockCalendar();
                    int expected = calendar.getJSONArray("data").length();
                    int saved = db.replaceStockCalendar(calendar.getJSONArray("columns"), calendar.getJSONArray("data"));
                    if (saved == 0 || saved != expected)
                        throw new IOException("MOEX calendar validation failed: expected " + expected + ", saved " + saved);
                    prefs.edit().putLong("calendar_verified_at",System.currentTimeMillis()).apply();
                    }
                } catch (Exception calendarError) {
                    calendarWarning = "\nКалендарь MOEX не обновлён: " +
                        (calendarError.getMessage()==null?calendarError.getClass().getSimpleName():calendarError.getMessage()) +
                        ". Используется сохранённый календарь, если он есть; без календаря торговые прогнозы блокируются. Резервная проверка по 7 дням.";
                }
                report = db.getCandleQualityReport(24) + calendarWarning;
            } catch (Exception e) { report = "Не удалось выполнить аудит: " + e.getMessage(); }
            finally { db.close(); }
            final String result = report;
            runOnUiThread(() -> { if (candleQualityStatus != null) candleQualityStatus.setText(result); });
        });
    }

    private void showCached() {
        String raw = prefs.getString(CACHE, "");
        if (!raw.isEmpty()) {
            try { parseQuotes(new JSONObject(raw)); render(""); status.setText("Показаны сохранённые котировки. Проверяю обновления…"); }
            catch (Exception cacheError) { status.setText("Кэш котировок повреждён или имеет неизвестный формат. Попробуйте обновить данные. ("+cacheError.getMessage()+")"); }
        } else status.setText("Для первой загрузки котировок нужен интернет. Затем данные будут доступны офлайн.");
    }

    // MOEX ISS pagination: read every page instead of silently stopping at 1,000 rows.
    private JSONObject fetchAllQuotes() throws Exception {
        final int pageSize = 1000;
        JSONArray allSecurities = new JSONArray();
        JSONArray allMarketData = new JSONArray();
        JSONArray securityColumns = null, marketColumns = null;
        int pages = 0;
        HashSet<String> pageSignatures=new HashSet<>();
        for (int start = 0; start < 100000;) {
            String endpoint = "/iss/engines/stock/markets/shares/securities.json?iss.meta=off&iss.only=securities,marketdata&securities.columns=SECID,BOARDID,SHORTNAME,ISIN,LISTLEVEL,PREVPRICE&marketdata.columns=SECID,BOARDID,LAST,CHANGE,VALTODAY,LCURRENTPRICE&limit=" + pageSize + "&start=" + start;
            HttpURLConnection connection = null;
            JSONObject page;
            try {
                URL url = new URL("https://iss.moex.com" + endpoint);
                connection = (HttpURLConnection)url.openConnection();
                connection.setConnectTimeout(12000);
                connection.setReadTimeout(25000);
                connection.setInstanceFollowRedirects(false);
                connection.setRequestProperty("User-Agent", "Analitika-Android/1.0");
                connection.setRequestProperty("Accept", "application/json");
                int code = connection.getResponseCode();
                if (code != 200) throw new IOException("MOEX ISS HTTP " + code + " при загрузке страницы " + (pages + 1));
                ByteArrayOutputStream out = new ByteArrayOutputStream();
                try (InputStream in = connection.getInputStream()) {
                    byte[] buffer = new byte[8192]; int count;
                    while ((count = in.read(buffer)) != -1) out.write(buffer, 0, count);
                }
                page = new JSONObject(new String(out.toByteArray(), StandardCharsets.UTF_8));
            } finally {
                if (connection != null) connection.disconnect();
            }
            JSONObject sec = page.getJSONObject("securities");
            JSONObject md = page.getJSONObject("marketdata");
            JSONArray secRows = sec.getJSONArray("data");
            JSONArray mdRows = md.getJSONArray("data");
            if(secRows.length()==0)break;
            int keyTicker=column(sec.getJSONArray("columns"),"SECID"),keyBoard=column(sec.getJSONArray("columns"),"BOARDID");
            if(keyTicker<0||keyBoard<0)throw new IOException("Нет ключей каталога");
            java.util.TreeSet<String> keys=new java.util.TreeSet<>();
            for(int j=0;j<secRows.length();j++){JSONArray r=secRows.getJSONArray(j);keys.add(r.optString(keyTicker)+"|"+r.optString(keyBoard));}
            if(!pageSignatures.add(keys.toString())){android.util.Log.w("Analitika","Повтор ключей каталога; полнота не подтверждена");break;}
            if (securityColumns == null) securityColumns = sec.getJSONArray("columns");
            if (marketColumns == null) marketColumns = md.getJSONArray("columns");
            for (int i = 0; i < secRows.length(); i++) allSecurities.put(secRows.get(i));
            for (int i = 0; i < mdRows.length(); i++) allMarketData.put(mdRows.get(i));
            pages++;
            if (secRows.length() == 0) break;
            start += secRows.length();
            if(start>=100000)throw new IOException("Каталог не загружен полностью");
        }
        if (securityColumns == null || allSecurities.length() == 0) throw new IOException("Каталог MOEX пуст или недоступен.");
        JSONObject result = new JSONObject();
        result.put("securities", new JSONObject().put("columns", securityColumns).put("data", allSecurities));
        result.put("marketdata", new JSONObject().put("columns", marketColumns).put("data", allMarketData));
        android.util.Log.i("Analitika", "MOEX catalog loaded: " + allSecurities.length() + " securities in " + pages + " pages");
        return result;
    }

    private void enrichHeldQuotes(JSONObject result,boolean force) throws Exception {
        JSONObject sec=result.getJSONObject("securities"),md=result.getJSONObject("marketdata");
        JSONArray sc=sec.getJSONArray("columns"),mc=md.getJSONArray("columns");
        JSONArray sr=sec.getJSONArray("data"),mr=md.getJSONArray("data");
        int ti=column(mc,"SECID"),pi=column(mc,"LAST"),li=column(mc,"LCURRENTPRICE");
        if(ti<0||pi<0)return;
        HashSet<String> priced=new HashSet<>();
        for(int i=0;i<mr.length();i++){JSONArray r=mr.optJSONArray(i);if(r!=null&&(r.optDouble(pi,0)>0||(li>=0&&r.optDouble(li,0)>0)))priced.add(r.optString(ti));}
        JSONArray held=new JSONArray(prefs.getString("holdings","[]"));
        HashSet<String> attempted=new HashSet<>();
        long quoteDeadline=android.os.SystemClock.elapsedRealtime()+25000L;
        for(int i=0;i<held.length()&&attempted.size()<10&&android.os.SystemClock.elapsedRealtime()<quoteDeadline;i++){
            JSONObject h=held.optJSONObject(i);if(h==null)continue;
            String ticker=h.optString("ticker");if(ticker.isEmpty()||(!force&&priced.contains(ticker))||!attempted.add(ticker))continue;
            HttpURLConnection c=null;
            try{
                String endpoint="https://iss.moex.com/iss/engines/stock/markets/shares/securities/"+java.net.URLEncoder.encode(ticker,"UTF-8")+".json?iss.meta=off&iss.only=securities,marketdata";
                c=(HttpURLConnection)new URL(endpoint).openConnection();c.setConnectTimeout(5000);c.setReadTimeout(8000);
                if(c.getResponseCode()!=200)continue;
                ByteArrayOutputStream out=new ByteArrayOutputStream();
                try(InputStream in=c.getInputStream()){byte[] b=new byte[8192];int n;while((n=in.read(b))!=-1)out.write(b,0,n);}
                JSONObject one=new JSONObject(new String(out.toByteArray(),StandardCharsets.UTF_8));
                appendAligned(one.getJSONObject("securities"),sc,sr);
                replaceAlignedQuotes(one.getJSONObject("marketdata"),mc,mr);
            }catch(Exception e){android.util.Log.w("Analitika","Individual quote unavailable: "+ticker,e);}finally{if(c!=null)c.disconnect();}
        }
    }
    private void replaceAlignedQuotes(JSONObject block,JSONArray targetColumns,JSONArray targetRows)throws Exception{
        JSONArray cols=block.getJSONArray("columns"),rows=block.getJSONArray("data");
        int t=column(cols,"SECID"),b=column(cols,"BOARDID"),p=column(cols,"LAST");
        int tt=column(targetColumns,"SECID"),tb=column(targetColumns,"BOARDID");
        if(t<0||b<0||p<0||tt<0||tb<0)return;
        for(int i=0;i<rows.length();i++){
            JSONArray r=rows.optJSONArray(i);if(r==null||!Double.isFinite(r.optDouble(p))||r.optDouble(p)<=0)continue;
            JSONArray aligned=new JSONArray();
            for(int j=0;j<targetColumns.length();j++){int k=column(cols,targetColumns.optString(j));aligned.put(k<0?JSONObject.NULL:r.opt(k));}
            for(int j=targetRows.length()-1;j>=0;j--){JSONArray old=targetRows.optJSONArray(j);if(old!=null&&old.optString(tt).equals(r.optString(t))&&old.optString(tb).equals(r.optString(b)))targetRows.remove(j);}
            targetRows.put(aligned);
        }
    }
    private void appendAligned(JSONObject block,JSONArray targetColumns,JSONArray targetRows)throws Exception{
        JSONArray cols=block.getJSONArray("columns"),rows=block.getJSONArray("data");
        for(int i=0;i<rows.length();i++){JSONArray source=rows.optJSONArray(i);if(source==null)continue;JSONArray row=new JSONArray();
            for(int j=0;j<targetColumns.length();j++){int k=column(cols,targetColumns.optString(j));row.put(k<0?JSONObject.NULL:source.opt(k));}
            targetRows.put(row);
        }
    }
    private void refreshQuotes() {
        status.setText("Получаю актуальные котировки MOEX…");
        io.execute(() -> {
            HttpURLConnection c = null;
            try {
                JSONObject data;
                try{data=fetchAllQuotes();}catch(Exception catalogError){
                    String raw=prefs.getString(CACHE,"");
                    if(raw.isEmpty())throw catalogError;
                    JSONObject fallback=new JSONObject(raw);
                    enrichHeldQuotes(fallback,true);
                    runOnUiThread(()->{try{parseQuotes(fallback);render(search.getText().toString());status.setText("Каталог недоступен. Показан старый кэш с попыткой обновления отдельных позиций; свежесть не подтверждена.");}catch(Exception e){status.setText("Каталог и резервное обновление недоступны.");}});
                    return;
                }
                if (data == null) throw new IOException("MOEX не вернула каталог инструментов.");
                final JSONObject result = data;
                enrichHeldQuotes(result,false);
                JSONObject securityBlock = result.getJSONObject("securities");
                ProsperityDatabase catalogDb = new ProsperityDatabase(this);
                try { catalogDb.upsertSecurities(securityBlock.getJSONArray("columns"), securityBlock.getJSONArray("data")); catalogDb.upsertSecurityLiquidity(result.getJSONObject("marketdata").getJSONArray("columns"), result.getJSONObject("marketdata").getJSONArray("data")); }
                finally { catalogDb.close(); }

                runOnUiThread(() -> { try { parseQuotes(result); prefs.edit().putString(CACHE,result.toString()).putLong("updated",System.currentTimeMillis()).apply(); render(search.getText().toString()); status.setText("Получены котировки MOEX: "+stocks.size()+" инструментов. Полнота каталога не подтверждена. Кэш сохранён."); } catch(Exception parseError) { status.setText("MOEX ответила, но котировки не удалось обработать. Старые данные не заменены. ("+parseError.getMessage()+")"); new AlertDialog.Builder(this).setTitle("Ошибка данных MOEX").setMessage(parseError.getMessage()).setPositiveButton("OK",null).show(); } });
            } catch(Exception ex) {
                runOnUiThread(() -> status.setText("Не удалось обновить каталог MOEX. Сохранённые данные не удалены. ("+ex.getMessage()+")"));
            } finally { if(c!=null)c.disconnect(); }
        });
    }

    private void parseQuotes(JSONObject data) {
        try {
            JSONObject sec = data.getJSONObject("securities"), md = data.getJSONObject("marketdata");
            JSONArray sCols=sec.getJSONArray("columns"), sData=sec.getJSONArray("data");
            JSONArray mCols=md.getJSONArray("columns"), mData=md.getJSONArray("data");
            int ti=column(sCols,"SECID"), ni=column(sCols,"SHORTNAME");
            int mi=column(mCols,"SECID"), pi=column(mCols,"LAST"), ci=column(mCols,"CHANGE");
            if(ti<0||ni<0||mi<0||pi<0||ci<0) throw new IOException("MOEX вернула неполный набор колонок SECID/SHORTNAME/LAST/CHANGE");
            int sb=column(sCols,"BOARDID"),mb=column(mCols,"BOARDID");
            HashMap<String,JSONArray> prices=new HashMap<>();
            for(int i=0;i<mData.length();i++){ JSONArray r=mData.optJSONArray(i); if(r!=null){String key=r.optString(mi)+(mb>=0?"|"+r.optString(mb):"");JSONArray old=prices.get(key);int vi=column(mCols,"VALTODAY");if(old==null||(r.optDouble(pi,0)>0&&(old.optDouble(pi,0)<=0||(vi>=0&&r.optDouble(vi,0)>old.optDouble(vi,0)))))prices.put(key,r);} }
            ArrayList<Stock> parsed=new ArrayList<>();
            for(int i=0;i<sData.length();i++){
                JSONArray r=sData.optJSONArray(i); if(r==null)continue;
                String ticker=r.optString(ti,""), name=r.optString(ni,ticker);
                if(ticker.isEmpty())continue;
                JSONArray q=prices.get(ticker+(sb>=0&&mb>=0?"|"+r.optString(sb):"")); Object p=q==null?null:q.opt(pi), ch=q==null?null:q.opt(ci);
                double pct = Double.NaN;
                try { if(p!=null && p!=JSONObject.NULL && ch!=null && ch!=JSONObject.NULL) { double last=Double.parseDouble(p.toString()), delta=Double.parseDouble(ch.toString()); double prev=last-delta; if(prev>0) pct=(delta/prev)*100.0; } } catch(Exception ignored) {}
                String source="LAST";
                if(p==null||p==JSONObject.NULL||q.optDouble(pi,0)<=0){int li=column(mCols,"LCURRENTPRICE"),prev=column(sCols,"PREVPRICE");p=q!=null&&li>=0&&q.optDouble(li,0)>0?q.opt(li):null;source="LCURRENTPRICE";if(p==null){p=prev>=0&&r.optDouble(prev,0)>0?r.opt(prev):null;source=p==null?"Нет цены":"PREVPRICE";}pct=Double.NaN;ch=null;}
                Stock item=new Stock(ticker,name,number(p),number(ch),pct);item.source=source;int ii=column(sCols,"ISIN");if(ii>=0&&!r.isNull(ii))item.isin=r.optString(ii,"");
                Stock old=null;for(Stock existing:parsed)if(existing.ticker.equals(ticker)){old=existing;break;}
                if(old==null)parsed.add(item);else if("—".equals(old.price)||("LAST".equals(source)&&!"LAST".equals(old.source))){parsed.remove(old);parsed.add(item);}
            }
            if(parsed.isEmpty()) throw new IOException("MOEX вернула пустой список инструментов. Проверьте доступность ISS и параметры запроса.");
            parsed.sort((a,b)->a.ticker.compareTo(b.ticker));
            stocks.clear(); stocks.addAll(parsed);
            updateSearchSuggestions();
            renderAnalytics();
            renderPlans();
        } catch(Exception e) {
            throw new IllegalArgumentException("Не удалось разобрать ответ MOEX: "+e.getMessage(),e);
        }
    }
    private void updateSearchSuggestions() {
        if(search==null)return;
        ArrayList<String> options=new ArrayList<>();
        for(Stock st:stocks) options.add(st.ticker+" — "+st.name);
        searchAdapter=new ArrayAdapter<>(this,android.R.layout.simple_dropdown_item_1line,options);
        search.setAdapter(searchAdapter);
    }
    private int column(JSONArray a,String name) { for(int i=0;i<a.length();i++) if(name.equals(a.optString(i)))return i; return -1; }
    private String number(Object x) {
        if(x==null || x==JSONObject.NULL) return "—";
        try { double v=Double.parseDouble(x.toString());return Double.isFinite(v)?java.math.BigDecimal.valueOf(v).stripTrailingZeros().toPlainString():"—"; } catch(Exception e){return "—";}
    }
    private String money(double v) {
        return Double.isFinite(v)?String.format(Locale.forLanguageTag("ru-RU"),"%,.2f",v):"—";
    }
    private String groupDisplay(String value) {
        int dot=value.indexOf('.');
        if(dot<0)dot=value.indexOf(',');
        String integer=dot<0?value:value.substring(0,dot);
        String fraction=dot<0?"":","+value.substring(dot+1);
        StringBuilder out=new StringBuilder();
        for(int i=0;i<integer.length();i++){
            char ch=integer.charAt(i);
            if(i>0&&Character.isDigit(ch)&&Character.isDigit(integer.charAt(i-1))&&(integer.length()-i)%3==0)out.append('\u00a0');
            out.append(ch);
        }
        return out.append(fraction).toString();
    }
    private String displayPrice(double v) {
        return Double.isFinite(v)?groupDisplay(java.math.BigDecimal.valueOf(v).setScale(8,java.math.RoundingMode.HALF_UP).stripTrailingZeros().toPlainString()):"—";
    }
    private String displayTarget(double v) { return Double.isFinite(v)&&v>0?displayPrice(v)+" ₽":"не задана"; }
    private String displayStopPrice(double v) { return displayTarget(v); }
    private String catalogTime(long millis) {
        if(millis<=0)return "неизвестно";
        java.text.SimpleDateFormat f=new java.text.SimpleDateFormat("dd.MM.yyyy, HH:mm:ss",Locale.forLanguageTag("ru-RU"));
        f.setTimeZone(java.util.TimeZone.getTimeZone("Europe/Moscow"));
        return f.format(new java.util.Date(millis))+" (МСК)";
    }
    private String displayLevel(double v) { return Double.isFinite(v)&&v>0?displayPrice(v)+" ₽":"не задан"; }
    private void renderAnalytics() {
        if(analytics==null) return;
        analytics.removeAllViews();
        ArrayList<Stock> valid=new ArrayList<>(); int up=0, down=0, flat=0; double sum=0;
        for(Stock st:stocks) { if(Double.isNaN(st.changePct)) continue; valid.add(st); sum+=st.changePct; if(st.changePct>0.0001) up++; else if(st.changePct< -0.0001) down++; else flat++; }
        int n=valid.size();
        if(n==0) { analytics.addView(text("Нет данных для расчёта. Обновите котировки при открытом доступе к MOEX.",14,false)); return; }
        analytics.addView(text("Инструментов с котировками: "+n+"   •   Среднее изменение: "+String.format(Locale.forLanguageTag("ru-RU"),"%+.2f%%",sum/n),15,true));
        analytics.addView(text("Растут: "+up+"   •   Снижаются: "+down+"   •   Без изменения: "+flat,14,false));
        ArrayList<Stock> ranked=new ArrayList<>(valid); ranked.sort((a,b)->Double.compare(b.changePct,a.changePct));
        analytics.addView(text("Лидеры роста",16,true));
        for(int i=0;i<Math.min(5,ranked.size());i++) { Stock st=ranked.get(i); analytics.addView(text((i+1)+". "+st.ticker+" — "+String.format(Locale.forLanguageTag("ru-RU"),"%+.2f%%",st.changePct),14,false)); }
        analytics.addView(text("Лидеры снижения",16,true)); ranked.sort((a,b)->Double.compare(a.changePct,b.changePct));
        for(int i=0;i<Math.min(5,ranked.size());i++) { Stock st=ranked.get(i); analytics.addView(text((i+1)+". "+st.ticker+" — "+String.format(Locale.forLanguageTag("ru-RU"),"%+.2f%%",st.changePct),14,false)); }
        analytics.addView(text("Кандидаты для наблюдения",16,true));
        int candidates=0;
        for(int i=0;i<ranked.size() && candidates<5;i++) {
            Stock st=ranked.get(i);
            if(st.changePct>0.0 && st.changePct<=3.0) {
                analytics.addView(text("• "+st.ticker+" — "+String.format(Locale.forLanguageTag("ru-RU"),"%+.2f%%",st.changePct)+" за день",14,false));
                candidates++;
            }
        }
        if(candidates==0) analytics.addView(text("Сейчас нет бумаг с умеренным положительным изменением по текущему фильтру.",13,false));
        analytics.addView(text("Фильтр — только первичный сигнал по дневному изменению. Перед покупкой проверьте график, ликвидность, новости и риск. Рост за день сам по себе не означает, что бумагу стоит покупать.",12,false));
        analytics.addView(text("Изменение рассчитано относительно предыдущей цены закрытия. Это обзор текущего среза, не прогноз.",12,false));
    }

    private void render(String query) {
        list.removeAllViews();
        String q=query==null?"":query.trim().toLowerCase(Locale.ROOT);
        int shown=0;
        for(Stock s:stocks) {
            if(!q.isEmpty() && !s.ticker.toLowerCase(Locale.ROOT).contains(q) && !s.name.toLowerCase(Locale.ROOT).contains(q))continue;
            LinearLayout card=new LinearLayout(this); card.setOrientation(LinearLayout.VERTICAL);
            card.setPadding(dp(12),dp(8),dp(12),dp(8)); card.setBackgroundColor(0xffffffff);
            LinearLayout.LayoutParams cp=new LinearLayout.LayoutParams(-1,-2); cp.bottomMargin=dp(8); list.addView(card,cp);
            card.addView(text(s.ticker+"  ·  "+s.name,17,true));
            card.addView(text("Цена: "+s.price+" ₽     Изменение: "+s.change,14,false));
            String note=prefs.getString("note_"+s.ticker,"");
            TextView nt=text(note.isEmpty()?"Заметок пока нет": "Заметка: "+note,13,false);
            nt.setTextColor(0xff52606d); card.addView(nt);
            Button edit=new Button(this); edit.setText(note.isEmpty()?"Добавить заметку":"Изменить заметку");
            card.addView(edit); edit.setOnClickListener(v->editNote(s,nt,edit));
            Button analysis=new Button(this); analysis.setText("Полный анализ и рекомендация"); card.addView(analysis); analysis.setOnClickListener(v->analyzeStock(s));
            Button fundamental=new Button(this); fundamental.setText("Фундаментальный профиль MOEX"); card.addView(fundamental); fundamental.setOnClickListener(v->fundamentalAnalysis(s));
            shown++; if(shown>=150)break;
        }
        if(shown==0) list.addView(text(stocks.isEmpty()?"Список пока пуст. Нажмите «Обновить котировки» при наличии интернета.":"Ничего не найдено. Проверьте тикер или название.",15,false));
    }
    private EditText field(String hint) {
        EditText e=new EditText(this); e.setSingleLine(true); e.setHint(hint);
        e.setInputType(android.text.InputType.TYPE_CLASS_TEXT);
        return e;
    }
    private EditText numericField(String hint) {
        EditText e=field(hint); e.setInputType(android.text.InputType.TYPE_CLASS_NUMBER|android.text.InputType.TYPE_NUMBER_FLAG_DECIMAL);
        return e;
    }
    private double val(EditText e) {
        try { return Double.parseDouble(e.getText().toString().trim().replace(',','.')); } catch(Exception ex){ return 0; }
    }
    private double current(String ticker) {
        for(Stock st:stocks) if(st.ticker.equalsIgnoreCase(ticker)) {
            try { return Double.parseDouble(st.price.replace(',','.')); } catch(Exception ignored) {}
        }
        return Double.NaN;
    }
    private void loadPlans() {
        try {
            JSONArray a=new JSONArray(prefs.getString("candidates","[]"));
            for(int i=0;i<a.length();i++){JSONObject o=a.getJSONObject(i);Candidate c=new Candidate(o.getString("ticker"),o.optDouble("entry"),o.optDouble("stop"),o.optDouble("target"),o.optString("period","Среднесрочный"));c.score=o.optInt("score",0);c.recommendation=o.optString("recommendation","Не оценено");candidates.add(c);}
        } catch(Exception ignored) {plansReadFailed=true;}
        try {
            JSONArray a=new JSONArray(prefs.getString("holdings","[]"));
            for(int i=0;i<a.length();i++){JSONObject o=a.getJSONObject(i);Holding x=new Holding(o.getString("ticker"),o.optDouble("quantity"),o.optDouble("buy"),o.optDouble("stop"),o.optDouble("target"));holdings.add(x);}
        } catch(Exception ignored) {plansReadFailed=true;}
        // Do not rewrite persisted plans during loading; a malformed row must not truncate storage.
    }
    private void savePlans() {
        if(plansReadFailed){android.widget.Toast.makeText(this,"Сохранение заблокировано: исходные записи повреждены. Восстановите резервную копию.",android.widget.Toast.LENGTH_LONG).show();return;}
        try {
            JSONArray a=new JSONArray();
            for(Candidate c:candidates){JSONObject o=new JSONObject();o.put("ticker",c.ticker);o.put("entry",c.entry);o.put("stop",c.stop);o.put("target",c.target);o.put("period",c.period);o.put("score",c.score);o.put("recommendation",c.recommendation);a.put(o);}
            JSONArray h=new JSONArray();
            for(Holding x:holdings){JSONObject o=new JSONObject();o.put("ticker",x.ticker);o.put("quantity",x.quantity);o.put("buy",x.buy);o.put("stop",x.stop);o.put("target",x.target);h.put(o);}
            prefs.edit().putString("candidates",a.toString()).putString("holdings",h.toString()).apply();
        } catch(Exception ignored) {plansReadFailed=true;}
    }
    private EditText instrumentField(LinearLayout box) {
        EditText e=new EditText(this);
        e.setSingleLine(true);e.setHint("Тикер, название или ISIN");
        box.addView(e);
        LinearLayout results=new LinearLayout(this);results.setOrientation(LinearLayout.VERTICAL);
        box.addView(results);
        e.addTextChangedListener(new android.text.TextWatcher(){
            public void beforeTextChanged(CharSequence s,int start,int count,int after){}
            public void onTextChanged(CharSequence s,int start,int before,int count){
                // IME composition/span updates can notify without changing the selected ticker.
                if(e.getTag() instanceof String && e.getTag().equals(s.toString()))return;
                e.setTag(null);results.removeAllViews();
                String query=s.toString().trim().toLowerCase(Locale.ROOT);
                if(query.isEmpty())return;
                ArrayList<Stock> matches=new ArrayList<>();
                for(Stock st:stocks){
                    if("OZPN".equals(st.ticker))continue;
                    if(st.ticker.toLowerCase(Locale.ROOT).contains(query)||st.name.toLowerCase(Locale.ROOT).contains(query)||st.isin.toLowerCase(Locale.ROOT).contains(query))matches.add(st);
                }
                matches.sort((a,b)->Boolean.compare(!a.ticker.equalsIgnoreCase(query)&&!a.isin.equalsIgnoreCase(query),!b.ticker.equalsIgnoreCase(query)&&!b.isin.equalsIgnoreCase(query)));
                for(int i=0;i<Math.min(4,matches.size());i++){
                    Stock st=matches.get(i);Button choice=new Button(MainActivity.this);
                    choice.setAllCaps(false);choice.setText(st.ticker+" — "+st.name+" — "+st.isin);
                    choice.setOnClickListener(v->{e.setText(st.ticker);e.setSelection(st.ticker.length());e.setTag(st.ticker);results.removeAllViews();});
                    results.addView(choice);
                }
                if(matches.isEmpty()){TextView hint=new TextView(MainActivity.this);hint.setText(stocks.isEmpty()?"Каталог недоступен. Обновите котировки.":"Инструменты не найдены");results.addView(hint);}
            }
            public void afterTextChanged(android.text.Editable s){}
        });
        return e;
    }
    private boolean confirmedInstrument(EditText e,String t,String previous) {
        if(previous!=null&&previous.equals(t))return true;
        if("OZPN".equals(t)||!t.equals(e.getTag()))return false;
        for(Stock st:stocks)if(st.ticker.equals(t))return true;
        return false;
    }
    private void candidateDialog(Candidate existing) {
        LinearLayout box=new LinearLayout(this);box.setPadding(dp(16),dp(8),dp(16),0);box.setOrientation(LinearLayout.VERTICAL);
        EditText ticker=instrumentField(box); EditText entry=numericField("Цена входа (₽, можно оставить пустой)");
        EditText stop=numericField("Стоп-цена (₽, можно рассчитать автоматически)"); EditText target=numericField("Цель (₽, можно рассчитать автоматически)");
        Spinner period=new Spinner(this);String[] periods={"Краткосрочный","Среднесрочный","Долгосрочный"};
        period.setAdapter(new ArrayAdapter<String>(this,android.R.layout.simple_spinner_dropdown_item,periods));
        box.addView(new TextView(this){{setText("Период оценки");}});box.addView(period);box.addView(entry);box.addView(stop);box.addView(target);
        if(existing!=null){ticker.setText(existing.ticker);ticker.setEnabled(true);entry.setText(existing.entry==0?"":String.valueOf(existing.entry));stop.setText(existing.stop==0?"":String.valueOf(existing.stop));target.setText(existing.target==0?"":String.valueOf(existing.target));for(int i=0;i<periods.length;i++)if(periods[i].equals(existing.period))period.setSelection(i);}
        AlertDialog dialog=new AlertDialog.Builder(this).setTitle(existing==null?"Новый кандидат":"Изменить план входа").setView(box)
          .setPositiveButton("Сохранить",null).setNegativeButton("Отмена",null).create();
        dialog.show();
        dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(v->{
            if(plansReadFailed){Toast.makeText(this,"Сохранение заблокировано: исходные записи повреждены",Toast.LENGTH_LONG).show();return;}
            String t=ticker.getText().toString().trim().toUpperCase(Locale.ROOT);
            if(!confirmedInstrument(ticker,t,existing==null?null:existing.ticker)){Toast.makeText(this,"Выберите подтверждённый инструмент из списка",Toast.LENGTH_LONG).show();return;}
            double e=val(entry);
            if(t.isEmpty()){Toast.makeText(this,"Укажите тикер",Toast.LENGTH_LONG).show();return;}
            Candidate c=new Candidate(t,e,val(stop),val(target),period.getSelectedItem().toString());
            
            if(e>0&&((c.stop>0&&c.stop>=e)||(c.target>0&&c.target<=e))){Toast.makeText(this,"Стоп должен быть ниже входа, а цель — выше входа",Toast.LENGTH_LONG).show();return;}
            if(existing!=null)candidates.remove(existing);candidates.add(c);savePlans();renderPlans();dialog.dismiss();
          });
    }
    private void holdingDialog(Holding existing) {
        LinearLayout box=new LinearLayout(this);box.setPadding(dp(16),dp(8),dp(16),0);box.setOrientation(LinearLayout.VERTICAL);
        EditText ticker=instrumentField(box); EditText qty=numericField("Количество акций (шт.)");
        EditText buy=numericField("Средняя цена покупки (₽)"); EditText stop=numericField("Стоп-цена выхода (₽, необязательно)");
        EditText target=numericField("Целевая цена выхода (₽, необязательно)");
        box.addView(qty);box.addView(buy);box.addView(stop);box.addView(target);
        if(existing!=null){ticker.setText(existing.ticker);ticker.setEnabled(true);qty.setText(String.valueOf(existing.quantity));buy.setText(String.valueOf(existing.buy));stop.setText(existing.stop==0?"":String.valueOf(existing.stop));target.setText(existing.target==0?"":String.valueOf(existing.target));}
        AlertDialog dialog=new AlertDialog.Builder(this).setTitle(existing==null?"Добавить позицию":"Изменить позицию").setView(box)
          .setPositiveButton("Сохранить",null).setNegativeButton("Отмена",null).create();
        dialog.show();
        dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(v->{
            if(plansReadFailed){Toast.makeText(this,"Сохранение заблокировано: исходные записи повреждены",Toast.LENGTH_LONG).show();return;}
            String t=ticker.getText().toString().trim().toUpperCase(Locale.ROOT);
            if(!confirmedInstrument(ticker,t,existing==null?null:existing.ticker)){Toast.makeText(this,"Выберите подтверждённый инструмент из списка",Toast.LENGTH_LONG).show();return;}
            if(t.isEmpty()||val(qty)<=0||val(buy)<=0){Toast.makeText(this,"Укажите тикер, количество и цену покупки",Toast.LENGTH_LONG).show();return;}
            double b=val(buy),sl=val(stop),tp=val(target);
            
            if((sl>0&&sl>=b)||(tp>0&&tp<=b)){Toast.makeText(this,"Стоп должен быть ниже цены покупки, а цель — выше неё",Toast.LENGTH_LONG).show();return;}
            Holding h=new Holding(t,val(qty),b,sl,tp);
            if(existing!=null)holdings.remove(existing);holdings.add(h);savePlans();renderPlans();dialog.dismiss();
          });
    }
    private void renderPlans() {
        if(watchList==null||portfolioList==null)return;
        watchList.removeAllViews();portfolioList.removeAllViews();
        if(candidates.isEmpty())watchList.addView(text("Кандидатов пока нет. Добавьте тикер и плановую цену входа.",14,false));
        ArrayList<Candidate> rankedCandidates=new ArrayList<>(candidates);
        rankedCandidates.sort((a,b)->Integer.compare(b.score,a.score));
        int candidateRank=0;
        for(Candidate c:rankedCandidates){
            candidateRank++;
            double p=current(c.ticker);String signal=Double.isNaN(p)?"Нет котировки":c.entry<=0?"Ручной вход не задан":p<=c.entry?"Цена входа достигнута или ниже": "Ожидание входа";
            if(c.stop>0&&!Double.isNaN(p)&&p<=c.stop)signal="Стоп-уровень достигнут";
            if(c.target>0&&!Double.isNaN(p)&&p>=c.target)signal="Цель достигнута";
            LinearLayout card=new LinearLayout(this);card.setOrientation(LinearLayout.VERTICAL);card.setPadding(dp(10),dp(6),dp(10),dp(6));card.setBackgroundColor(0xffffffff);watchList.addView(card);
            card.addView(text(candidateRank+". "+c.ticker+" • текущая цена: "+(Double.isNaN(p)?"—":displayPrice(p)),16,true));
            card.addView(text("Период: "+c.period+" • Оценка тренда: "+c.score+"/6",13,false));
            card.addView(text("Вход: "+displayLevel(c.entry)+" • Стоп: "+displayLevel(c.stop)+" • Цель: "+displayTarget(c.target)+"",13,false));
            card.addView(text("Рекомендация: "+c.recommendation+" • Сигнал цены: "+signal,14,true));
            Button evaluate=new Button(this);evaluate.setText("Оценить по выбранному периоду");card.addView(evaluate);evaluate.setOnClickListener(v->analyzeCandidate(c));
            LinearLayout buttons=new LinearLayout(this);Button edit=new Button(this);edit.setText("Изменить");Button del=new Button(this);del.setText("Удалить");buttons.addView(edit);buttons.addView(del);card.addView(buttons);
            edit.setOnClickListener(v->candidateDialog(c));del.setOnClickListener(v->{candidates.remove(c);savePlans();renderPlans();});
        }
        if(holdings.isEmpty())portfolioList.addView(text("Портфель пуст. Добавьте фактически купленные акции.",14,false));
        double totalCost=0,totalValue=0,totalRiskCash=0,coveredCost=0;
        int missingQuotes=0,missingStops=0;
        for(Holding h:new ArrayList<>(holdings)){
            double p=current(h.ticker);double cost=h.quantity*h.buy;totalCost+=cost;
            String currentText=Double.isNaN(p)?"—":displayPrice(p)+" ₽";
            String pnl=Double.isNaN(p)?"Нет котировки":String.format(Locale.forLanguageTag("ru-RU"),"%+,.2f ₽ (%+.2f%%)",(p-h.buy)*h.quantity,(p-h.buy)/h.buy*100);
            if(Double.isFinite(p)&&p>0){totalValue+=p*h.quantity;coveredCost+=cost;}else missingQuotes++;
            if(h.stop<=0||!Double.isFinite(h.stop))missingStops++;
            if(h.stop>0&&Double.isFinite(p))totalRiskCash+=Math.max(0,p-h.stop)*h.quantity;
            String signal=Double.isNaN(p)?"Нет котировки — контроль уровней недоступен":"Держать под наблюдением";
            if(!Double.isNaN(p)&&h.stop>0&&p<=h.stop)signal="Уровень стоп-выхода достигнут";
            else if(!Double.isNaN(p)&&h.target>0&&p>=h.target)signal="Целевая цена выхода достигнута";
            LinearLayout card=new LinearLayout(this);card.setOrientation(LinearLayout.VERTICAL);card.setPadding(dp(10),dp(6),dp(10),dp(6));card.setBackgroundColor(0xffffffff);portfolioList.addView(card);
            card.addView(text(h.ticker+" • "+groupDisplay(number(h.quantity))+" шт.",16,true));
            card.addView(text("Покупка: "+displayPrice(h.buy)+" ₽ • Сейчас: "+currentText,13,false));
            card.addView(text("Стоимость покупки: "+money(cost)+" ₽ • Результат: "+pnl,13,false));
            
            card.addView(text("Стоп-цена: "+displayStopPrice(h.stop)+" • Цель: "+displayTarget(h.target)+"",13,true));
            double riskPct=Double.isFinite(p)&&p>0?Math.max(0,p-h.stop)/p*100.0:Double.NaN;
            double riskMoney=h.stop>0&&Double.isFinite(p)?Math.max(0,p-h.stop)*h.quantity:Double.NaN;
            card.addView(text(h.stop<=0?"Ручной стоп не задан.":!Double.isFinite(p)?"Риск неизвестен: нет котировки.":p<=h.stop?"Стоп достигнут или пройден. Дальнейший убыток не ограничен этим уровнем.":"Риск до стопа: "+money(riskMoney)+" ₽ ("+fmt(riskPct)+"% от текущей цены). Сохранённые уровни — ручные ориентиры, не прогноз.",11,false));
            card.addView(text("Контроль ручных уровней: "+signal,14,true));
            for(Stock st:stocks)if(st.ticker.equals(h.ticker)){card.addView(text("Источник цены: "+st.source+"; время котировки: неизвестно; время получения каталога: "+catalogTime(prefs.getLong("updated",0)),12,false));break;}
            Button forecastButton=new Button(this);forecastButton.setText("Прогноз и рекомендации");card.addView(forecastButton);forecastButton.setOnClickListener(v->analyzeCandidate(new Candidate(h.ticker,h.buy,h.stop,h.target,"Краткосрочный")));
            LinearLayout buttons=new LinearLayout(this);Button edit=new Button(this);edit.setText("Изменить");Button del=new Button(this);del.setText("Удалить");buttons.addView(edit);buttons.addView(del);card.addView(buttons);
            edit.setOnClickListener(v->holdingDialog(h));del.setOnClickListener(v->{holdings.remove(h);savePlans();renderPlans();});
        }
        if(!holdings.isEmpty()){
            portfolioList.addView(text("Вложено: "+money(totalCost)+" ₽ • Текущая стоимость по доступным котировкам: "+(missingQuotes==holdings.size()?"—":money(totalValue)+" ₽"),14,true));
            if(missingQuotes>0&&totalCost>0)portfolioList.addView(text("Покрытие котировками по стоимости покупки: "+fmt(100*coveredCost/totalCost)+"%. Полная рыночная стоимость неизвестна.",13,true));
            double portfolioRiskPct=totalValue>0&&missingQuotes==0&&missingStops==0?totalRiskCash/totalValue*100.0:Double.NaN;
            if(missingQuotes>0||missingStops>0)portfolioList.addView(text("Общий риск не определён: без цены "+missingQuotes+", без стопа "+missingStops+".",13,true));
            portfolioList.addView(text("Частичная оценка убытка до установленных стопов: "+money(totalRiskCash)+" ₽ ("+fmt(portfolioRiskPct)+"% текущей стоимости портфеля). Это оценка по стопам, не максимальный возможный убыток.",13,true));
        }
    }

    private static class Candle { double open,high,low,close,volume; String date; }
    private ArrayList<Candle> fetchCandles(Stock stock,int interval,int days) throws Exception {
        Calendar cal=Calendar.getInstance(java.util.TimeZone.getTimeZone("Europe/Moscow")); if(days==0)cal.add(Calendar.YEAR,-5);else cal.add(Calendar.DAY_OF_YEAR,-days);
        String from=String.format(Locale.US,"%tF",cal);
        ArrayList<Candle> result=new ArrayList<>();
        int receivedRows=0, rejectedRows=0;
        int start=0;
        for(int page=0;page<100;page++) {
            String path="/iss/engines/stock/markets/shares/securities/"+URLEncoder.encode(stock.ticker,"UTF-8")+"/candles.json?from="+from+"&interval="+interval+"&start="+start;
            JSONObject data=null; Exception last=null;
            for(String scheme:new String[]{"https"}) {
                HttpURLConnection c=null;
                try {
                    c=(HttpURLConnection)new URL(scheme+"://iss.moex.com"+path).openConnection();
                    c.setConnectTimeout(12000);c.setReadTimeout(25000);c.setRequestProperty("User-Agent","Analitika-Android/1.0");
                    if(c.getResponseCode()!=200)throw new IOException("HTTP "+c.getResponseCode());
                    ByteArrayOutputStream out=new ByteArrayOutputStream();
                    try(InputStream in=c.getInputStream()){byte[] b=new byte[8192];int n;while((n=in.read(b))!=-1)out.write(b,0,n);}
                    data=new JSONObject(new String(out.toByteArray(),StandardCharsets.UTF_8));break;
                } catch(Exception e){last=e;} finally {if(c!=null)c.disconnect();}            }
            if(data==null) {
                throw new IOException("Не удалось получить страницу "+(page+1)+" истории интервала "+interval+": "+(last==null?"нет ответа":last.getMessage())+". Частичная история не будет использована.");
            }
            JSONObject block=data.getJSONObject("candles"); JSONArray cols=block.getJSONArray("columns"),rows=block.getJSONArray("data");
            int ci=column(cols,"close"),hi=column(cols,"high"),lo=column(cols,"low"),oi=column(cols,"open"),vi=column(cols,"volume"),di=column(cols,"begin");
            if(ci<0)throw new IOException("В ответе MOEX нет поля close");
            receivedRows += rows.length();
            for(int i=0;i<rows.length();i++) {
                JSONArray r=rows.getJSONArray(i);
                if(r==null || r.isNull(ci)) { rejectedRows++; continue; }
                Candle x=new Candle();x.close=r.optDouble(ci);x.high=hi>=0?r.optDouble(hi):x.close;x.low=lo>=0?r.optDouble(lo):x.close;
                x.open=oi>=0?r.optDouble(oi):x.close;x.volume=vi>=0?r.optDouble(vi):0;x.date=di>=0?r.optString(di):"";
                // Reject malformed candles before they enter indicators or persistent history.
                if (x.date == null || x.date.trim().isEmpty() ||
                    !Double.isFinite(x.open) || !Double.isFinite(x.high) ||
                    !Double.isFinite(x.low) || !Double.isFinite(x.close) ||
                    !Double.isFinite(x.volume) || x.close <= 0 || x.open <= 0 ||
                    x.high < x.low || x.high < Math.max(x.open, x.close) ||
                    x.low > Math.min(x.open, x.close) || x.volume < 0) { rejectedRows++; continue; }
                result.add(x);
            }
            if(rows.length()==0)break;
            start+=rows.length();
            if(page==99)throw new IOException("История превышает предел страниц; неполные данные не используются");
        }
        // Sort and deduplicate by MOEX candle begin timestamp before analysis/storage.
        TreeMap<String,Candle> ordered = new TreeMap<>();
        for (Candle candle : result) ordered.put(candle.date, candle);
        int duplicateRows = result.size() - ordered.size();
        result.clear();
        result.addAll(ordered.values());
        // Persist validated candles locally; a failed network refresh never erases prior history.
        JSONArray storedRows = new JSONArray();
        for (Candle candle : result) {
            storedRows.put(new JSONArray().put(candle.date).put(candle.open).put(candle.high)
                .put(candle.low).put(candle.close).put(candle.volume));
        }
        ProsperityDatabase historyDb = new ProsperityDatabase(this);
        try { historyDb.upsertCandles(stock.ticker, interval, storedRows, receivedRows, rejectedRows, duplicateRows); }
        finally { historyDb.close(); }
        return result;
    }

    private void fundamentalAnalysis(Stock stock) {
        status.setText("Загружаю профиль эмитента "+stock.ticker+" из MOEX ISS…");
        io.execute(() -> {
            HttpURLConnection c=null;
            try {
                String path="/iss/securities/"+URLEncoder.encode(stock.ticker,"UTF-8")+".json?iss.meta=off&iss.only=description,boards";
                c=(HttpURLConnection)new URL("https://iss.moex.com"+path).openConnection();
                c.setConnectTimeout(12000); c.setReadTimeout(18000);
                c.setRequestProperty("User-Agent","Analitika-Android/3.14");
                c.setRequestProperty("Accept","application/json");
                int code=c.getResponseCode();
                if(code!=200)throw new IOException("MOEX ISS HTTP "+code);
                ByteArrayOutputStream out=new ByteArrayOutputStream();
                try(InputStream in=c.getInputStream()){byte[] b=new byte[8192];int n;while((n=in.read(b))!=-1)out.write(b,0,n);}
                JSONObject data=new JSONObject(new String(out.toByteArray(),StandardCharsets.UTF_8));
                JSONObject block=data.optJSONObject("description");
                if(block==null)throw new IOException("MOEX не вернула описание эмитента");
                JSONArray cols=block.optJSONArray("columns"), rows=block.optJSONArray("data");
                if(cols==null||rows==null)throw new IOException("В ответе MOEX нет таблицы description");
                int ni=column(cols,"name"), ti=column(cols,"title"), vi=column(cols,"value");
                if(ni<0||vi<0)throw new IOException("Неизвестный формат описания MOEX");
                LinkedHashMap<String,String> values=new LinkedHashMap<>();
                LinkedHashMap<String,String> titles=new LinkedHashMap<>();
                for(int i=0;i<rows.length();i++){
                    JSONArray row=rows.optJSONArray(i);if(row==null)continue;
                    String key=row.optString(ni,"");
                    if(key.isEmpty())continue;
                    Object value=row.opt(vi);
                    if(value==null||value==JSONObject.NULL)continue;
                    String val=value.toString().trim();
                    if(val.isEmpty()||"null".equalsIgnoreCase(val))continue;
                    values.put(key,val);
                    titles.put(key,ti>=0?row.optString(ti,key):key);
                }
                StringBuilder report=new StringBuilder();
                report.append("ФУНДАМЕНТАЛЬНЫЙ ПРОФИЛЬ • MOEX\n\n");
                report.append(stock.ticker).append(" — ").append(stock.name).append("\n");
                report.append("Рыночная цена: ").append(stock.price).append(" ₽\n\n");
                String[] keys={"SECNAME","SHORTNAME","LATNAME","ISIN","REGNUMBER","ISSUEDATE","SECTYPE","GROUP","TYPE","LISTLEVEL","CURRENCYID","FACEVALUE","FACEUNIT","LOTSIZE","ISSUESIZE","MATDATE"};
                for(String key:keys){
                    String value=values.get(key);
                    if(value!=null)report.append(titles.get(key)).append(": ").append(value).append("\n");
                }
                double shares=parseFundamentalNumber(values.get("ISSUESIZE"));
                double price=parseFundamentalNumber(stock.price);
                if(shares>0&&price>0){
                    double cap=shares*price;
                    report.append("\nОЦЕНКА РАЗМЕРА КОМПАНИИ\n");
                    report.append("Ориентировочная капитализация по числу выпущенных акций: ").append(fmtLarge(cap)).append(" ₽\n");
                    report.append("Расчёт: последняя цена × количество выпущенных акций. Это оценка, а не официальная капитализация MOEX; она может отличаться от free-float капитализации.\n");
                } else {
                    report.append("\nКапитализацию автоматически рассчитать нельзя: MOEX не предоставила количество выпущенных акций.\n");
                }
                report.append("\nФИНАНСОВЫЕ ПОКАЗАТЕЛИ\n");
                report.append("P/E, P/B, EV/EBITDA, ROE, долговая нагрузка, выручка и чистая прибыль пока не включены: открытый базовый ISS не предоставляет полный комплект финансовой отчётности эмитентов.\n");
                report.append("Дивиденды и дивидендная доходность также не подменяются предположениями. Добавим их после подключения проверяемого источника корпоративной отчётности и раскрытия.\n\n");
                report.append("ИСТОЧНИК И ОГРАНИЧЕНИЯ\n");
                report.append("MOEX ISS • описание инструмента. Биржевые сведения не являются аудированной финансовой отчётностью. Данные могут быть неполными или обновляться с задержкой. Это справочный профиль, не индивидуальная инвестиционная рекомендация.");
                String result=report.toString();
                prefs.edit().putString("fundamental_"+stock.ticker,data.toString()).putLong("fundamental_updated_"+stock.ticker,System.currentTimeMillis()).apply();
                runOnUiThread(()->{
                    status.setText("Профиль "+stock.ticker+" загружен из MOEX ISS.");
                    TextView body=text(result,14,false);body.setPadding(dp(18),dp(12),dp(18),dp(12));
                    ScrollView scroll=new ScrollView(this);scroll.addView(body);
                    new AlertDialog.Builder(this).setTitle("Фундаментальный профиль: "+stock.ticker).setView(scroll).setPositiveButton("Закрыть",null).show();
                });
            } catch(Exception e){
                runOnUiThread(()->{
                    status.setText("Не удалось загрузить профиль "+stock.ticker+" из MOEX ISS.");
                    new AlertDialog.Builder(this).setTitle("Фундаментальный профиль недоступен")
                      .setMessage(e.getMessage()+"\nПроверьте интернет и повторите попытку. Котировки и сохранённые данные не затрагиваются.")
                      .setPositiveButton("OK",null).show();
                });
            } finally {if(c!=null)c.disconnect();}
        });
    }
    private double parseFundamentalNumber(String value) {
        if(value==null)return 0;
        try{return Double.parseDouble(value.trim().replace(" ","").replace(',','.'));}catch(Exception e){return 0;}
    }
    private String fmtLarge(double value) {
        if(value>=1.0e12)return String.format(Locale.forLanguageTag("ru-RU"),"%.2f трлн",value/1.0e12);
        if(value>=1.0e9)return String.format(Locale.forLanguageTag("ru-RU"),"%.2f млрд",value/1.0e9);
        if(value>=1.0e6)return String.format(Locale.forLanguageTag("ru-RU"),"%.2f млн",value/1.0e6);
        return String.format(Locale.forLanguageTag("ru-RU"),"%.2f",value);
    }

    private void analyzeStock(Stock stock) {
        status.setText("Загружаю дневную, часовую и 10-минутную историю "+stock.ticker+"…");
        io.execute(() -> {
            try {
                ArrayList<Candle> daily=fetchCandles(stock,24,0);
                ArrayList<Candle> hourly=null,tenMinute=null;
                String hourlyError="",tenError="";
                try{hourly=fetchCandles(stock,60,120);}catch(Exception e){hourlyError=e.getMessage();}
                try{tenMinute=fetchCandles(stock,10,30);}catch(Exception e){tenError=e.getMessage();}
                final ArrayList<Candle> h=hourly, m=tenMinute;
                StringBuilder report=new StringBuilder(buildAnalysis(stock,daily,h,m));
                report.append("\n\n=== СРЕДНЕСРОЧНАЯ КАРТИНА: 1 ЧАС ===\n");
                report.append(h==null?"Часовые данные временно недоступны: "+hourlyError:buildTimeframeSummary(h,"часовой график"));
                report.append("\n\n=== КРАТКОСРОЧНАЯ КАРТИНА: 10 МИНУТ ===\n");
                report.append(m==null?"10-минутные данные временно недоступны: "+tenError:buildTimeframeSummary(m,"10-минутный график"));
                report.append("\n\n=== КАЧЕСТВО И ПОКРЫТИЕ ИСТОРИИ SQLITE ===\n");
                ProsperityDatabase qualityDb = new ProsperityDatabase(this);
                try {
                    report.append("Дневной график: ").append(qualityDb.getCandleHistorySummary(stock.ticker,24)).append("\n");
                    report.append("Часовой график: ").append(qualityDb.getCandleHistorySummary(stock.ticker,60)).append("\n");
                    report.append("10-минутный график: ").append(qualityDb.getCandleHistorySummary(stock.ticker,10));
                } finally { qualityDb.close(); }
                report.append("\n\nКАК ЧИТАТЬ СОВМЕСТНЫЙ СИГНАЛ\nДневной график показывает основной тренд, часовой — состояние движения внутри нескольких торговых сессий, 10-минутный — краткосрочный импульс и возможную точку входа. Наиболее согласованный сценарий — когда направления всех трёх периодов совпадают. Если периоды противоречат друг другу, это признак неопределённости: лучше дождаться подтверждения. Внутридневные колебания шумнее дневных и не должны перевешивать долгосрочную картину.");
                final String result=report.toString();
                runOnUiThread(()->{status.setText("Мультиинтервальный анализ "+stock.ticker+" готов. Дневных свечей: "+daily.size()+", часовых: "+(h==null?0:h.size())+", 10-минутных: "+(m==null?0:m.size())+".");new AlertDialog.Builder(this).setTitle("Аналитика: "+stock.ticker).setMessage(result).setPositiveButton("Понятно",null).show();});
            } catch(Exception e){runOnUiThread(()->{status.setText("Не удалось получить историю "+stock.ticker);new AlertDialog.Builder(this).setTitle("Анализ недоступен").setMessage(e.getMessage()+"\nПроверьте доступ к MOEX и повторите попытку.").setPositiveButton("OK",null).show();});}
        });
    }
    private static class RankedIdea {
        Stock stock; Forecast forecast; double rank;
        RankedIdea(Stock s,Forecast f){stock=s;forecast=f;rank=(f.base/f.reference-1-0.003)/Math.max(0.01,1-f.low/f.reference);}
    }
    private String evaluateForecasts(){
        ProsperityDatabase helper=new ProsperityDatabase(this);
        try{
            android.database.sqlite.SQLiteDatabase db=helper.getWritableDatabase();
            String today=java.time.LocalDate.now(java.time.ZoneId.of("Europe/Moscow")).toString();
            db.execSQL("INSERT OR IGNORE INTO forecast_results(ticker,model,asof,horizon,actual_date,actual,evaluated_at) SELECT f.ticker,f.model,f.asof,f.horizon,c.begin,c.close,? FROM forecast_log f JOIN candles c ON c.ticker=f.ticker AND c.interval=24 AND c.begin>f.asof AND substr(c.begin,1,10)<? AND c.close>0 WHERE f.reference>0 AND substr(c.begin,1,10)>date(f.created_at/1000,\'unixepoch\',\'+3 hours\') AND EXISTS(SELECT 1 FROM stock_calendar sc WHERE sc.tradedate=substr(c.begin,1,10) AND sc.is_traded=1) AND (SELECT COUNT(*) FROM stock_calendar sc WHERE sc.tradedate>substr(f.asof,1,10) AND sc.tradedate<=substr(c.begin,1,10) AND sc.is_traded=1)=f.horizon AND (SELECT COUNT(*) FROM stock_calendar sc WHERE sc.tradedate>substr(f.asof,1,10) AND sc.tradedate<=substr(c.begin,1,10))=CAST(julianday(substr(c.begin,1,10))-julianday(substr(f.asof,1,10)) AS INTEGER) AND NOT EXISTS(SELECT 1 FROM forecast_results r WHERE r.ticker=f.ticker AND r.model=f.model AND r.asof=f.asof AND r.horizon=f.horizon)",new Object[]{System.currentTimeMillis(),today});
            StringBuilder report=new StringBuilder("Фактические результаты (по сохранённым дневным свечам)\n");
            try(android.database.Cursor c=db.rawQuery("SELECT f.model,f.horizon,COUNT(*),AVG(ABS(r.actual-f.base)/f.reference),AVG(ABS(r.actual-f.reference)/f.reference),AVG(CASE WHEN r.actual BETWEEN f.low AND f.high THEN 1.0 ELSE 0.0 END),AVG(CASE WHEN (r.actual-f.reference)*(f.base-f.reference)>0 THEN 1.0 ELSE 0.0 END) FROM forecast_log f JOIN forecast_results r ON r.ticker=f.ticker AND r.model=f.model AND r.asof=f.asof AND r.horizon=f.horizon GROUP BY f.model,f.horizon",null)){
                while(c.moveToNext())report.append(c.getString(0)).append(" / ").append(c.getInt(1)).append(" сессий: ").append(c.getInt(2)).append(" результатов; ошибка ").append(fmt(c.getDouble(3)*100)).append("%; базовая ошибка ").append(fmt(c.getDouble(4)*100)).append("%; диапазон ").append(fmt(c.getDouble(5)*100)).append("%; направление ").append(fmt(c.getDouble(6)*100)).append("%\n");
            }
            try(android.database.Cursor c=db.rawQuery("SELECT COUNT(*) FROM forecast_log f WHERE NOT EXISTS(SELECT 1 FROM forecast_results r WHERE r.ticker=f.ticker AND r.model=f.model AND r.asof=f.asof AND r.horizon=f.horizon)",null)){if(c.moveToFirst())report.append("Ожидают результата: ").append(c.getInt(0));}
            return report.append("\nПропуски торговых дней и корпоративные корректировки пока не проверены. Метрики предварительные; не доходность стратегии.").toString();
        }finally{helper.close();}
    }

    private void logForecast(String ticker,ArrayList<Candle> daily,Forecast f){
        if(!f.usable||daily.isEmpty())return;
        ProsperityDatabase db=new ProsperityDatabase(this);
        try{
            android.content.ContentValues v=new android.content.ContentValues();
            v.put("ticker",ticker);v.put("model","3.16.0");v.put("asof",daily.get(daily.size()-1).date);v.put("horizon",f.horizon);v.put("created_at",System.currentTimeMillis());
            v.put("reference",f.reference);v.put("low",f.low);v.put("base",f.base);v.put("high",f.high);v.put("decision",f.positive?"WATCH_ENTRY":f.negative?"REVIEW_RISK":"WAIT");v.put("tests",f.tests);v.put("error",f.error);
            db.getWritableDatabase().insertWithOnConflict("forecast_log",null,v,android.database.sqlite.SQLiteDatabase.CONFLICT_IGNORE);
        }finally{db.close();}
    }
    private static class MarketContext {
        int count, rising, falling; double median20, median60; String regime="Недостаточно данных";
    }
    private double trailingReturn(ArrayList<Candle> a,int h){
        int n=a.size();return n>h?a.get(n-1).close/a.get(n-1-h).close-1:Double.NaN;
    }
    private boolean freshDaily(ArrayList<Candle> a){
        if(a.size()<61)return false;
        try{
            java.time.LocalDate d=java.time.LocalDate.parse(a.get(a.size()-1).date.substring(0,10));
            long age=java.time.temporal.ChronoUnit.DAYS.between(d,java.time.LocalDate.now(java.time.ZoneId.of("Europe/Moscow")));
            return age>=0&&age<=7;
        }catch(Exception e){return false;}
    }
    private MarketContext marketContext(ArrayList<Stock> pool){
        MarketContext m=new MarketContext();ArrayList<Double> r20=new ArrayList<>(),r60=new ArrayList<>();HashSet<String> seen=new HashSet<>();
        for(Stock st:pool){
            if(!seen.add(st.ticker))continue;
            ArrayList<Candle> a=completedDaily(localDaily(st.ticker));if(!freshDaily(a))continue;
            double x=trailingReturn(a,20),y=trailingReturn(a,60);
            if(!Double.isFinite(x)||!Double.isFinite(y))continue;
            r20.add(x);r60.add(y);if(x>0)m.rising++;else if(x<0)m.falling++;
        }
        m.count=r20.size();if(m.count<30||m.count<seen.size()/2.0)return m;
        Collections.sort(r20);Collections.sort(r60);m.median20=r20.get(m.count/2);m.median60=r60.get(m.count/2);
        m.regime=m.median20>0&&m.median60>0&&m.rising>m.count*0.6?"Рост":m.median20<0&&m.median60<0&&m.falling>m.count*0.6?"Снижение":"Смешанный";
        return m;
    }

    private void scanProspects(Button button) {
        button.setEnabled(false);scanResults.removeAllViews();
        TextView progress=text("Проверяю локальную историю рынка…",14,false);scanResults.addView(progress);
        ArrayList<Stock> pool=new ArrayList<>(stocks);
        pool.sort((a,b)->a.ticker.compareTo(b.ticker));
        scanIo.execute(()->{
            int checked=0,errors=0,blocked=0;
            ArrayList<RankedIdea> ideas=new ArrayList<>();
            TreeMap<String,Integer> reasons=new TreeMap<>();
            ArrayList<String> observations=new ArrayList<>();
            MarketContext market;try{market=marketContext(pool);}catch(Exception e){market=new MarketContext();}
            final String marketSummary="Режим выборки: "+market.regime+"; свежая история: "+market.count+"; медиана 20 сессий: "+("Недостаточно данных".equals(market.regime)?"—":fmt(market.median20*100)+"%");
            HashSet<String> seen=new HashSet<>();
            for(Stock st:pool){
                if(Thread.currentThread().isInterrupted()||isFinishing()||isDestroyed())break;
                if(!seen.add(st.ticker))continue;
                checked++;
                try{
                    ArrayList<Candle> daily=completedDaily(localDaily(st.ticker));
                    Forecast f=forecast(daily,5);
                    logForecast(st.ticker,daily,f);
                    if(!f.usable){blocked++;reasons.put(f.reason,reasons.getOrDefault(f.reason,0)+1);if(observations.size()<100)observations.add(st.ticker+" — "+f.reason);}
                    else if(f.positive&&!"Недостаточно данных".equals(market.regime)&&!"Снижение".equals(market.regime)&&trailingReturn(daily,20)>market.median20){RankedIdea idea=new RankedIdea(st,f);ideas.add(idea); }
                }catch(Exception e){errors++;}
                final String message="Проверено "+checked+"; идей "+ideas.size()+"; заблокировано "+blocked+"; ошибок "+errors;
                runOnUiThread(()->progress.setText(message));
            }
            ideas.sort((x,y)->Double.compare(y.rank,x.rank));
            runOnUiThread(()->{
                scanResults.addView(text(marketSummary,14,true));
                for(RankedIdea idea:ideas){
                    Stock st=idea.stock;Forecast f=idea.forecast;
                    Button add=new Button(this);add.setAllCaps(false);
                    add.setText(st.ticker+" • "+fmt((f.base/f.reference-1)*100)+"% прогноз • "+fmt(f.low)+"–"+fmt(f.high)+" ₽");
                    scanResults.addView(add);
                    add.setOnClickListener(v->{
                        for(Candidate c:candidates)if(c.ticker.equals(st.ticker)){add.setEnabled(false);return;}
                        Candidate c=new Candidate(st.ticker,0,0,0,"Краткосрочный");c.recommendation="Рассмотреть вход после подтверждения";candidates.add(c);savePlans();renderPlans();add.setEnabled(false);
                    });
                }
                if(ideas.isEmpty())scanResults.addView(text("Подтверждённых идей нет.",14,false));
                scanResults.addView(text("Причины блокировки",16,true));
                for(Map.Entry<String,Integer> e:reasons.entrySet())scanResults.addView(text(e.getKey()+": "+e.getValue(),13,false));
                scanResults.addView(text("Наблюдение / недостаточно данных (до 100 инструментов)",14,true));
                for(String observation:observations)scanResults.addView(text(observation,12,false));
                button.setEnabled(true);
            });
        });
    }

    private void analyzeCandidate(Candidate c) {
        Stock stock=null;for(Stock x:stocks)if(x.ticker.equalsIgnoreCase(c.ticker)){stock=x;break;}
        if(stock==null){new AlertDialog.Builder(this).setMessage("Нет актуальной котировки "+c.ticker+". Обновите котировки MOEX.").setPositiveButton("OK",null).show();return;}
        final Stock selected=stock;status.setText("Оцениваю "+c.ticker+" по периоду: "+c.period+"…");
        io.execute(()->{
            try{
                int interval=c.period.startsWith("Кратко")?10:(c.period.startsWith("Средне")?60:24);
                int days=c.period.startsWith("Кратко")?30:(c.period.startsWith("Средне")?120:0);
                ArrayList<Candle>a=fetchCandles(selected,interval,days);
                if(a.size()<55)throw new IOException("Недостаточно истории для выбранного периода: "+a.size()+" свечей.");
                int n=a.size();double p=a.get(n-1).close,s20=sma(a,n,20),s50=sma(a,n,50),r=rsi(a,14);
                double atr=0;for(int i=n-14;i<n;i++){Candle x=a.get(i),pr=a.get(i-1);atr+=Math.max(x.high-x.low,Math.max(Math.abs(x.high-pr.close),Math.abs(x.low-pr.close)));}atr/=14;
                int score=timeframePoints(a);
                if(c.period.startsWith("Долго")){score=0;if(p>s20)score+=2;if(s20>s50)score+=2;if(n>=200&&p>sma(a,n,200))score+=2;if(r>75)score-=2;if(r<50)score--;}
                score=Math.max(-6,Math.min(6,score));
                ArrayList<Candle> daily=interval==24?a:localDaily(selected.ticker);
                if(interval!=24&&(daily.size()<300||!freshDaily(daily)))daily=fetchCandles(selected,24,0);
                int horizon=interval==10?5:interval==60?60:252;
                daily=completedDaily(daily);
                Forecast prediction=forecast(daily,horizon);
                logForecast(c.ticker,daily,prediction);
                c.score=score;
                c.recommendation=!prediction.usable?"ЖДАТЬ — прогноз не подтверждён":prediction.positive?"РАССМОТРЕТЬ ВХОД ПОСЛЕ ПОДТВЕРЖДЕНИЯ":prediction.negative?"НЕ ВХОДИТЬ / ПЕРЕСМОТРЕТЬ РИСК":"НАБЛЮДАТЬ";
                savePlans();
                String report="Период: "+c.period+"\nОценка тренда: "+score+"/6\n"+forecastReport(prediction,horizon)+"\nРанее сохранённые уровни не изменены автоматически.";
                runOnUiThread(()->{renderPlans();status.setText("Оценка кандидата "+c.ticker+" завершена.");new AlertDialog.Builder(this).setTitle("Рекомендация: "+c.ticker).setMessage(report).setPositiveButton("Понятно",null).show();});
            }catch(Exception e){runOnUiThread(()->{status.setText("Не удалось оценить "+c.ticker);new AlertDialog.Builder(this).setTitle("Анализ недоступен").setMessage(e.getMessage()).setPositiveButton("OK",null).show();});}
        });
    }

    private String buildTimeframeSummary(ArrayList<Candle> a,String label) {
        if(a==null||a.size()<20)return "Недостаточно истории для расчёта (нужно минимум 20 свечей, получено "+(a==null?0:a.size())+").";
        int n=a.size();double p=a.get(n-1).close,s20=sma(a,n,20),change5=(p/a.get(Math.max(0,n-6)).close-1)*100.0;
        double strength=a.size()>14?rsi(a,14):Double.NaN;
        String direction=p>s20&&change5>0?"восходящее":p<s20&&change5<0?"нисходящее":"боковое / смешанное";
        StringBuilder b=new StringBuilder();
        b.append("Свечей: ").append(n).append("; период данных: ").append(a.get(0).date).append(" — ").append(a.get(n-1).date).append(".\n");
        b.append("Последняя цена закрытия свечи: ").append(fmt(p)).append(" ₽. SMA20: ").append(fmt(s20)).append(" ₽. Изменение за последние 5 свечей: ").append(fmt(change5)).append("%.\n");
        b.append("Оценка направления: ").append(direction).append(". ");
        if(p>s20)b.append("Цена выше средней за 20 свечей — локальный фон положительный. ");
        else b.append("Цена ниже средней за 20 свечей — локальный фон слабый. ");
        if(change5>0)b.append("Последние свечи показывают положительный импульс. ");
        else if(change5<0)b.append("Последние свечи показывают отрицательный импульс. ");
        else b.append("За последние свечи выраженного изменения нет. ");
        if(!Double.isNaN(strength)){b.append("RSI(14): ").append(fmt(strength)).append(" — ");if(strength<30)b.append("зона возможной перепроданности; нужен разворот вверх.");else if(strength>70)b.append("зона перегрева; возможен откат.");else if(strength>=50)b.append("импульс умеренно положительный.");else b.append("импульс пока слабый.");}
        return b.toString();
    }
    private double sma(ArrayList<Candle> a,int end,int period) {if(end<period)return Double.NaN;double sum=0;for(int i=end-period;i<end;i++)sum+=a.get(i).close;return sum/period;}
    private double ema(ArrayList<Candle> a,int end,int period) {if(end<period)return Double.NaN;double v=0;for(int i=0;i<period;i++)v+=a.get(i).close;v/=period;double k=2.0/(period+1);for(int i=period;i<end;i++)v=a.get(i).close*k+v*(1-k);return v;}
    private double rsi(ArrayList<Candle> a,int period) {if(a.size()<=period)return Double.NaN;double up=0,dn=0;for(int i=1;i<=period;i++){double d=a.get(i).close-a.get(i-1).close;if(d>0)up+=d;else dn-=d;}up/=period;dn/=period;for(int i=period+1;i<a.size();i++){double d=a.get(i).close-a.get(i-1).close;up=(up*(period-1)+Math.max(0,d))/period;dn=(dn*(period-1)+Math.max(0,-d))/period;}if(dn==0)return 100;return 100-100/(1+up/dn);}
    private int timeframePoints(ArrayList<Candle> a) {
        if(a==null||a.size()<55)return -99;
        int n=a.size(); double p=a.get(n-1).close,s20=sma(a,n,20),s50=sma(a,n,50);
        double mom=(p/a.get(Math.max(0,n-6)).close-1.0)*100.0;
        double r=rsi(a,14); int v=0;
        if(p>s20)v+=2; if(s20>s50)v+=2; if(mom>0)v++; if(r>=50&&r<=70)v++; 
        if(r<30 && rsi(new ArrayList<Candle>(a.subList(0,n-1)),14)<30 && r>rsi(new ArrayList<Candle>(a.subList(0,n-1)),14))v++;
        if(p<s20)v-=2; if(s20<s50)v-=2; if(mom<0)v--; if(r>75)v-=2;
        return Math.max(-6,Math.min(6,v));
    }

    private static class Forecast {
        double base, low, high, support, resistance, error, benchmark, turnover, coverage, direction, reference;
        int samples, tests, horizon;
        boolean usable, positive, negative;
        String reason;
    }
    // Historical analogues: all training outcomes must end before the prediction date.
    private ArrayList<Candle> localDaily(String ticker) {
        ArrayList<Candle> out=new ArrayList<>();
        ProsperityDatabase db=new ProsperityDatabase(this);
        try(android.database.Cursor c=db.getReadableDatabase().rawQuery("SELECT begin,open,high,low,close,volume FROM candles WHERE ticker=? AND interval=24 ORDER BY begin",new String[]{ticker})){
            while(c.moveToNext()){Candle x=new Candle();x.date=c.getString(0);x.open=c.getDouble(1);x.high=c.getDouble(2);x.low=c.getDouble(3);x.close=c.getDouble(4);x.volume=c.getDouble(5);if(x.close>0&&x.low>0&&x.high>=x.low)out.add(x);}
        }finally{db.close();}
        return out;
    }
    private double[] features(ArrayList<Candle> a,int i) {
        double p=a.get(i).close, sum=0, sq=0;
        for(int j=i-19;j<=i;j++){double r=Math.log(a.get(j).close/a.get(j-1).close);sum+=r;sq+=r*r;}
        double vol=Math.sqrt(Math.max(1e-8,sq/20-Math.pow(sum/20,2)));
        double volume=0,peak=0;for(int j=i-19;j<=i;j++)volume+=a.get(j).volume/20;
        for(int j=Math.max(0,i-251);j<=i;j++)peak=Math.max(peak,a.get(j).high);
        return new double[]{Math.log(p/a.get(i-5).close)/(vol*Math.sqrt(5)),Math.log(p/a.get(i-20).close)/(vol*Math.sqrt(20)),Math.log(p/sma(a,i+1,50))/(vol*Math.sqrt(50)),Math.log(vol),Math.log(p/a.get(Math.max(0,i-120)).close)/(vol*Math.sqrt(120)),Math.log(p/peak),Math.log1p(a.get(i).volume/Math.max(1,volume))};
    }
    private double[] analogues(ArrayList<Candle> a,int at,int h) {
        double[] current=features(a,at);
        TreeMap<Double,Double> nearest=new TreeMap<>();
        for(int i=251;i+h<=at;i+=Math.max(1,h)){
            double[] x=features(a,i);double d=0;
            for(int j=0;j<x.length;j++)d+=Math.pow(x[j]-current[j],2);
            nearest.put(d+i*1e-12,Math.log(a.get(i+h).close/a.get(i).close));
        }
        int count=Math.min(30,nearest.size());if(count<12)return null;
        double[] values=new double[count];int k=0;
        for(double v:nearest.values()){values[k++]=v;if(k==count)break;}
        Arrays.sort(values);
        return new double[]{values[count/2],values[(int)((count-1)*0.1)],values[(int)((count-1)*0.9)],count};
    }
    private double[] ensemble(ArrayList<Candle> a,int at,int h){
        double[] q=analogues(a,at,h);if(q==null)return null;
        double p=a.get(at).close;
        double momentum=Math.log(p/a.get(at-120).close)*h/120.0;
        double reversal=-Math.log(p/sma(a,at+1,20))*Math.min(1,h/20.0);
        double trend=Math.log(sma(a,at+1,50)/sma(a,at+1,200));
        double second=trend>0?momentum:reversal;
        double center=0.5*q[0]+0.25*second;
        return new double[]{center,Math.min(q[1],center),Math.max(q[2],center),q[3]};
    }
    private ArrayList<Candle> completedDaily(ArrayList<Candle> input){
        ArrayList<Candle> result=new ArrayList<>();String today=java.time.LocalDate.now(java.time.ZoneId.of("Europe/Moscow")).toString();
        for(Candle c:input)if(c.date!=null&&c.date.length()>=10&&c.date.substring(0,10).compareTo(today)<0)result.add(c);
        return result;
    }
    private String historyIntegrity(ArrayList<Candle> a){
        HashSet<String> dates=new HashSet<>();String previous="";
        for(Candle c:a){
            String day;
            try{day=c.date.substring(0,10);java.time.LocalDate.parse(day);}catch(Exception e){return "Некорректная дата свечи";}
            if(day.compareTo(previous)<=0||!dates.add(day))return "Нарушена последовательность дневных свечей";
            if(!Double.isFinite(c.open)||c.open<c.low||c.open>c.high||!Double.isFinite(c.close)||!Double.isFinite(c.high)||!Double.isFinite(c.low)||!Double.isFinite(c.volume)||c.low<=0||c.high<c.low||c.close<c.low||c.close>c.high||c.volume<0)return "Некорректные данные OHLCV";
            previous=day;
        }
        ProsperityDatabase helper=new ProsperityDatabase(this);
        try{
            String first=a.get(0).date.substring(0,10),last=a.get(a.size()-1).date.substring(0,10);
            try(android.database.Cursor coverage=helper.getReadableDatabase().rawQuery("SELECT MIN(tradedate),MAX(tradedate),COUNT(*) FROM stock_calendar WHERE tradedate BETWEEN ? AND ?",new String[]{first,last})){
                if(!coverage.moveToFirst()||coverage.isNull(0)||coverage.isNull(1)||coverage.getString(0).compareTo(first)>0||coverage.getString(1).compareTo(last)<0)return "Торговый календарь отсутствует или устарел; полнота истории не подтверждена";
                long days=java.time.temporal.ChronoUnit.DAYS.between(java.time.LocalDate.parse(coverage.getString(0)),java.time.LocalDate.parse(coverage.getString(1)))+1;
                if(coverage.getLong(2)!=days)return "В календаре есть внутренние пропуски";
            }
            try(android.database.Cursor c=helper.getReadableDatabase().rawQuery("SELECT tradedate FROM stock_calendar WHERE is_traded=1 AND tradedate BETWEEN ? AND ? ORDER BY tradedate",new String[]{first,last})){
                int missing=0;while(c.moveToNext())if(!dates.contains(c.getString(0)))missing++;
                if(missing>0)return "Нет свечей в "+missing+" сессиях: отсутствие торгов или пропуск данных не подтверждены";
            }
        }finally{helper.close();}
        return null;
    }
    private Forecast forecast(ArrayList<Candle> a,int h) {
        a=completedDaily(a);
        Forecast f=new Forecast();f.horizon=h;f.reason="Недостаточно независимых исторических наблюдений";
        int n=a.size();if(n<300){f.reason="Недостаточно дневных свечей: требуется 300";return f;}
        for(int i=1;i<n;i++){double ratio=a.get(i).close/a.get(i-1).close;if(!Double.isFinite(ratio)||ratio<=0||ratio>1.5||ratio<0.5){f.reason="Обнаружен крупный разрыв цены; требуется проверка корпоративных событий";return f;}}
        String integrity=historyIntegrity(a);if(integrity!=null){f.reason=integrity;return f;}
        int at=n-1;double p=a.get(at).close;
        double[] q=ensemble(a,at,h);if(q==null)return f;
        f.samples=(int)q[3];f.base=p*Math.exp(q[0]);f.low=p*Math.exp(q[1]);f.high=p*Math.exp(q[2]);
        f.support=Double.POSITIVE_INFINITY;f.resistance=0;
        for(int i=n-21;i<n-1;i++){f.support=Math.min(f.support,a.get(i).low);f.resistance=Math.max(f.resistance,a.get(i).high);f.turnover+=a.get(i).close*a.get(i).volume/20;}
        double err=0,bench=0;int covered=0,correct=0,up=0,down=0;f.reference=p;
        for(int i=251;i+h<at;i+=h){double[] old=ensemble(a,i,h);if(old==null)continue;double actual=Math.log(a.get(i+h).close/a.get(i).close);err+=Math.abs(actual-old[0]);bench+=Math.abs(actual);if(actual>=old[1]&&actual<=old[2])covered++;if(Math.signum(actual)==Math.signum(old[0]))correct++;if(actual>0)up++;else if(actual<0)down++;f.tests++;}
        f.coverage=f.tests==0?Double.NaN:(double)covered/f.tests;f.direction=f.tests==0?Double.NaN:(double)correct/f.tests;f.error=f.tests==0?Double.NaN:err/f.tests;f.benchmark=f.tests==0?Double.NaN:bench/f.tests;
        f.reason="Модель не доказала преимущество над прогнозом неизменной цены";
        if(f.tests<20||!(f.error<f.benchmark)||f.direction<=Math.max(up,down)/(double)f.tests)return f;
        try {
            java.time.LocalDate last=java.time.LocalDate.parse(a.get(at).date.substring(0,10));
            long age=java.time.temporal.ChronoUnit.DAYS.between(last,java.time.LocalDate.now(java.time.ZoneId.of("Europe/Moscow")));
            if(age<0||age>7){f.reason="История устарела";return f;}
        }catch(Exception e){f.reason="Дата свечи не проверена";return f;}
        if(!Double.isFinite(f.turnover)||!Double.isFinite(f.base)||!Double.isFinite(f.low)||!Double.isFinite(f.high)||f.turnover<1000000){f.reason="Низкий оценочный оборот; требуется проверка ликвидности";return f;}
        f.usable=true;f.reason="Предварительная историческая проверка пройдена; календарь может покрывать только часть истории";
        f.positive=q[0]>f.error+0.003&&p>sma(a,n,50)&&f.high>p&&f.base-p>Math.max(0,p-f.low);
        f.negative=q[0]<-f.error&&p<sma(a,n,50);
        return f;
    }
    private String forecastReport(ArrayList<Candle> a,int h) {
        return forecastReport(forecast(a,h),h);
    }
    private String forecastReport(Forecast f,int h){
        StringBuilder b=new StringBuilder("\nПРОГНОЗ: "+h+" торговых сессий\n");
        b.append(f.reason).append(".\n");
        if(f.samples==0)return b.append("Действие: ждать данных.\n").toString();
        b.append("Негативный / базовый / позитивный ориентир: ").append(fmt(f.low)).append(" / ").append(fmt(f.base)).append(" / ").append(fmt(f.high)).append(" ₽\n");
        b.append("Аналогов: ").append(f.samples).append("; исторических проверок: ").append(f.tests).append("; ошибка модели / неизменной цены: ").append(fmt(f.error*100)).append(" / ").append(fmt(f.benchmark*100)).append("% (лог-доходность).\n");
        b.append("Историческое попадание в диапазон: ").append(fmt(f.coverage*100)).append("%; совпадение направления: ").append(fmt(f.direction*100)).append("%\n");
        b.append("Это экспериментальные диапазоны цен без учёта дивидендов; не калиброванные вероятности.\n");
        if(!f.usable)return b.append("Действие: ждать; торговый сигнал заблокирован.\n").toString();
        b.append(f.positive?"Вне позиции: рассмотреть вход после подтверждения пробоя и объёма. В позиции: удерживать при сохранении сценария.":f.negative?"Вне позиции: не входить. В позиции: пересмотреть риск и рассмотреть сокращение.":"Вне позиции: ждать. В позиции: наблюдать и пересматривать прогноз.").append("\n");
        b.append("Уровни наблюдения: поддержка ").append(fmt(f.support)).append("; сопротивление ").append(fmt(f.resistance)).append(" ₽. Пересмотр при закрытии ниже поддержки, ухудшении прогноза или новых событиях. Проверить спред, отчётность, комиссии и риск портфеля вручную.\n");
        return b.toString();
    }

    private String buildAnalysis(Stock st,ArrayList<Candle> a,ArrayList<Candle> hourly,ArrayList<Candle> tenMinute) {
        if(a.size()<200)return "Для полного анализа нужно не менее 200 дневных свечей. Получено: "+a.size()+".";
        int n=a.size();double p=a.get(n-1).close,s20=sma(a,n,20),s50=sma(a,n,50),s200=sma(a,n,200),r=rsi(a,14);
        double macd=ema(a,n,12)-ema(a,n,26),prevMacd=ema(a,n-1,12)-ema(a,n-1,26);
        double atr=0;for(int i=n-14;i<n;i++){Candle x=a.get(i),pr=a.get(i-1);atr+=Math.max(x.high-x.low,Math.max(Math.abs(x.high-pr.close),Math.abs(x.low-pr.close)));}atr/=14;
        double support=Double.MAX_VALUE,resistance=0,vol=0;int vc=0;
        for(int i=Math.max(0,n-20);i<n-1;i++){Candle x=a.get(i);support=Math.min(support,x.low);resistance=Math.max(resistance,x.high);if(x.volume>0){vol+=x.volume;vc++;}}
        double avgVol=vc==0?0:vol/vc,lastVol=a.get(n-1).volume;
        ArrayList<String> pros=new ArrayList<>(),cons=new ArrayList<>(); int daily=0;
        if(p>s20){daily+=2;pros.add("цена выше SMA20");}else{daily-=2;cons.add("цена ниже SMA20");}
        if(s20>s50){daily+=2;pros.add("SMA20 выше SMA50");}else{daily-=2;cons.add("SMA20 ниже SMA50");}
        if(p>s200){daily+=2;pros.add("цена выше SMA200");}else{daily-=2;cons.add("цена ниже SMA200");}
        if(macd>prevMacd){daily++;pros.add("MACD растёт");}else{daily--;cons.add("MACD снижается");}
        double prevR=rsi(new ArrayList<Candle>(a.subList(0,n-1)),14);
        if(r>=50&&r<=70){daily++;pros.add("RSI в положительной рабочей зоне");}
        else if(r>75){daily-=2;cons.add("RSI выше 75 — риск перегрева");}
        else if(r<30&&r>prevR){daily++;pros.add("RSI разворачивается вверх из зоны перепроданности");}
        else if(r<50){daily--;cons.add("RSI ниже 50 без подтверждённого разворота");}
        if(avgVol>0&&lastVol>avgVol*1.2&&p>a.get(n-2).close){daily++;pros.add("объём выше среднего при росте цены");}
        if(resistance>0&&(resistance-p)/p<0.015){daily--;cons.add("близко сопротивление — потенциал ограничен");}
        int hp=timeframePoints(hourly),mp=timeframePoints(tenMinute);
        double dNorm=Math.max(0,Math.min(100,50+daily*5.0));
        double hNorm=hp==-99?50:Math.max(0,Math.min(100,50+hp*50.0/6.0));
        double mNorm=mp==-99?50:Math.max(0,Math.min(100,50+mp*50.0/6.0));
        double quality=dNorm*0.50+hNorm*0.30+mNorm*0.20;
        boolean aligned=(daily>0&&hp!=-99&&hp>0&&mp!=-99&&mp>0);
        String verdict=quality>=70&&daily>=2&&aligned?"СИЛЬНЫЕ УСЛОВИЯ ДЛЯ НАБЛЮДЕНИЯ":(quality<35||daily<=-2)?"СЛАБЫЙ ФОН — НЕ СПЕШИТЬ":"НЕЙТРАЛЬНО — ЖДАТЬ ПОДТВЕРЖДЕНИЯ";
        
        StringBuilder b=new StringBuilder();
        b.append("ВЫВОД: ").append(verdict).append("\nКачество условий: ").append(fmt(quality)).append("/100 (не вероятность прибыли).\n");
        b.append("Веса: дневной 50%, часовой 30%, 10 минут 20%. Совпадение направлений: ").append(aligned?"да":"не подтверждено / часть данных отсутствует").append(".\n");
        b.append("ДНЕВНЫЕ ПОКАЗАТЕЛИ\nЦена: ").append(fmt(p)).append(" ₽; SMA20: ").append(fmt(s20)).append("; SMA50: ").append(fmt(s50)).append("; SMA200: ").append(fmt(s200)).append("\n");
        b.append("RSI14: ").append(fmt(r)).append("; MACD: ").append(fmt(macd)).append("; ATR14: ").append(fmt(atr)).append(" ₽\n");
        b.append("Поддержка: ").append(fmt(support)).append(" ₽; сопротивление: ").append(fmt(resistance)).append(" ₽\n");
        b.append("Оценка дневного тренда: ").append(fmt(dNorm)).append("/100; часового: ").append(hp==-99?"нет данных":fmt(hNorm)+"/100").append("; 10-минутного: ").append(mp==-99?"нет данных":fmt(mNorm)+"/100").append(".\n");
        if(avgVol>0)b.append("Объём последней сессии / средний: ").append(fmt(lastVol)).append(" / ").append(fmt(avgVol)).append("\n");
        b.append("\nПОДТВЕРЖДЕНИЯ\n");for(String x:pros)b.append("＋ ").append(x).append("\n");for(String x:cons)b.append("− ").append(x).append("\n");
        for(int horizon:new int[]{5,20,60,120,252}) b.append(forecastReport(a,horizon));
        b.append("\n\nДанные MOEX ISS: ").append(a.get(0).date).append(" — ").append(a.get(n-1).date).append(". Часовой свечей: ").append(hourly==null?0:hourly.size()).append("; 10-минутных: ").append(tenMinute==null?0:tenMinute.size()).append(". Издержки и налоги не включены.");
        return b.toString();
    }
    private String fmt(double v){return Double.isNaN(v)?"н/д":String.format(Locale.forLanguageTag("ru-RU"),"%.2f",v);}

    private void chooseBackupExport() {
        Intent i=new Intent(Intent.ACTION_CREATE_DOCUMENT);
        i.addCategory(Intent.CATEGORY_OPENABLE); i.setType("application/json");
        i.putExtra(Intent.EXTRA_TITLE,"analitika-backup-"+new java.text.SimpleDateFormat("yyyyMMdd-HHmm",Locale.US).format(new Date())+".json");
        startActivityForResult(i,REQUEST_EXPORT_BACKUP);
    }
    private void chooseBackupImport() {
        Intent i=new Intent(Intent.ACTION_OPEN_DOCUMENT);
        i.addCategory(Intent.CATEGORY_OPENABLE); i.setType("application/json");
        startActivityForResult(i,REQUEST_IMPORT_BACKUP);
    }
    @Override protected void onActivityResult(int requestCode,int resultCode,Intent data) {
        super.onActivityResult(requestCode,resultCode,data);
        if(resultCode!=RESULT_OK||data==null||data.getData()==null)return;
        android.net.Uri uri=data.getData();
        if(requestCode==REQUEST_EXPORT_BACKUP) {
            try {
                JSONObject backup=new JSONObject(); backup.put("app","ru.mos2.prosperity"); backup.put("schema",1);
                backup.put("createdAt",System.currentTimeMillis()); backup.put("preferences",new JSONObject(prefs.getAll()));
                try(OutputStream out=getContentResolver().openOutputStream(uri,"w")) {
                    if(out==null)throw new IOException("Не удалось открыть файл для записи");
                    out.write(backup.toString(2).getBytes(StandardCharsets.UTF_8)); out.flush();
                }
                Toast.makeText(this,"Резервная копия сохранена",Toast.LENGTH_LONG).show();
            } catch(Exception e) { Toast.makeText(this,"Ошибка экспорта: "+e.getMessage(),Toast.LENGTH_LONG).show(); }
        } else if(requestCode==REQUEST_IMPORT_BACKUP) {
            try {
                StringBuilder raw=new StringBuilder();
                try(InputStream in=getContentResolver().openInputStream(uri); BufferedReader reader=new BufferedReader(new InputStreamReader(in,StandardCharsets.UTF_8))) {
                    if(in==null)throw new IOException("Не удалось открыть файл");
                    String line; while((line=reader.readLine())!=null)raw.append(line);
                }
                JSONObject backup=new JSONObject(raw.toString());
                if(!"ru.mos2.prosperity".equals(backup.optString("app"))||backup.optInt("schema")!=1)throw new IOException("Файл не является резервной копией Аналитики или имеет неподдерживаемый формат");
                JSONObject values=backup.getJSONObject("preferences");
                new AlertDialog.Builder(this).setTitle("Восстановить данные?")
                    .setMessage("Текущие локальные данные будут заменены данными из резервной копии. Перед импортом рекомендуется сохранить текущую копию.")
                    .setNegativeButton("Отмена",null).setPositiveButton("Восстановить",(dialog,which)->{
                        try {
                            SharedPreferences.Editor editor=prefs.edit().clear();
                            Iterator<String> keys=values.keys();
                            while(keys.hasNext()) { String key=keys.next(); Object value=values.get(key);
                                if(value==JSONObject.NULL)continue;
                                if(value instanceof String)editor.putString(key,(String)value);
                                else if(value instanceof Boolean)editor.putBoolean(key,(Boolean)value);
                                else if(value instanceof Number) { double n=((Number)value).doubleValue();
                                    if(n==Math.rint(n)&&n>=Integer.MIN_VALUE&&n<=Integer.MAX_VALUE)editor.putInt(key,(int)n);
                                    else if(n==Math.rint(n)&&n>=Long.MIN_VALUE&&n<=Long.MAX_VALUE)editor.putLong(key,(long)n);
                                    else editor.putFloat(key,(float)n);
                                }
                            }
                            editor.commit(); loadPlansAfterRestore(); showCached(); renderPlans(); render("");
                            Toast.makeText(this,"Данные восстановлены. Проверьте портфель и заметки.",Toast.LENGTH_LONG).show();
                        } catch(Exception e) { Toast.makeText(this,"Ошибка восстановления: "+e.getMessage(),Toast.LENGTH_LONG).show(); }
                    }).show();
            } catch(Exception e) { Toast.makeText(this,"Не удалось прочитать резервную копию: "+e.getMessage(),Toast.LENGTH_LONG).show(); }
        }
    }
    private void loadPlansAfterRestore() {
        candidates.clear(); holdings.clear(); loadPlans();
    }

    private void editNote(Stock s,TextView view,Button button) {
        EditText input=new EditText(this); input.setMinLines(3); input.setGravity(Gravity.TOP);
        input.setText(prefs.getString("note_"+s.ticker,""));
        new AlertDialog.Builder(this).setTitle("Заметка: "+s.ticker).setView(input)
            .setPositiveButton("Сохранить",(d,w)->{String n=input.getText().toString().trim(); prefs.edit().putString("note_"+s.ticker,n).apply(); view.setText(n.isEmpty()?"Заметок пока нет":"Заметка: "+n); button.setText(n.isEmpty()?"Добавить заметку":"Изменить заметку");})
            .setNegativeButton("Отмена",null).show();
    }
    @Override protected void onDestroy(){ super.onDestroy(); io.shutdown(); calendarIo.shutdown(); scanIo.shutdownNow(); }
}
''', encoding="utf-8")

manifest.write_text('''<manifest xmlns:android="http://schemas.android.com/apk/res/android">
    <uses-permission android:name="android.permission.INTERNET" />
    <uses-permission android:name="android.permission.ACCESS_NETWORK_STATE" />
    <uses-permission android:name="android.permission.POST_NOTIFICATIONS" />
    <application
        android:allowBackup="false"
        android:label="@string/app_name"
        android:icon="@drawable/analitika_launcher"
        android:roundIcon="@drawable/analitika_launcher"
        android:usesCleartextTraffic="false"
        android:networkSecurityConfig="@xml/network_security_config"
        android:theme="@style/AppTheme">
        <activity
            android:name=".MainActivity"
            android:exported="true"
            android:configChanges="orientation|screenSize|keyboardHidden">
            <intent-filter>
                <action android:name="android.intent.action.MAIN" />
                <category android:name="android.intent.category.LAUNCHER" />
            </intent-filter>
        </activity>
    </application>
</manifest>
''', encoding="utf-8")
# Scalable launcher artwork; no changes to application identity or signing.
launcher = main / "res/drawable/analitika_launcher.xml"
launcher.parent.mkdir(parents=True, exist_ok=True)
launcher.write_text('''<vector xmlns:android="http://schemas.android.com/apk/res/android"
    android:width="108dp" android:height="108dp"
    android:viewportWidth="108" android:viewportHeight="108">
    <path android:fillColor="#101F38" android:pathData="M54,2 A52,52 0,1 1,54 106 A52,52 0,1 1,54 2 Z"/>
    <path android:fillColor="#00000000" android:strokeColor="#D8AD55" android:strokeWidth="4" android:pathData="M54,5 A49,49 0,1 1,54 103 A49,49 0,1 1,54 5 Z"/>
    <path android:fillColor="#233C57" android:strokeColor="#E4C47D" android:strokeWidth="2" android:pathData="M39,24 L83,24 L83,64 L39,64 Z"/>
    <path android:strokeColor="#8499AC" android:strokeWidth="1.5" android:pathData="M46,31 L46,56 L77,56"/>
    <path android:strokeColor="#F4CF70" android:strokeWidth="3" android:strokeLineJoin="round" android:strokeLineCap="round" android:pathData="M48,51 L56,44 L63,47 L76,33 M68,33 L76,33 L76,41"/>
    <path android:fillColor="#D6AA65" android:pathData="M32,36 A8,8 0,1 1,32 52 A8,8 0,1 1,32 36 Z"/>
    <path android:fillColor="#E4C47D" android:pathData="M24,54 L40,54 L47,73 L40,76 L39,89 L33,89 L32,73 L30,89 L24,89 L24,73 L18,73 Z"/>
    <path android:fillColor="#F4F1E8" android:pathData="M29,54 L35,54 L32,65 Z"/>
</vector>
''', encoding="utf-8")
# Trust user-installed CAs only for the MOEX ISS host. Android apps targeting
# API 24+ do not trust user-added certificates by default, unlike Chrome.
network_xml = main / "res/xml/network_security_config.xml"
network_xml.parent.mkdir(parents=True, exist_ok=True)
network_xml.write_text("""<?xml version="1.0" encoding="utf-8"?>
<network-security-config>
    <domain-config cleartextTrafficPermitted="false">
        <domain includeSubdomains="true">iss.moex.com</domain>
        <trust-anchors>
            <certificates src="system" />
            <certificates src="user" />
        </trust-anchors>
    </domain-config>
</network-security-config>
""", encoding="utf-8")
strings.parent.mkdir(parents=True, exist_ok=True)
strings.write_text("""<resources>
    <string name="app_name">Аналитика</string>
</resources>
""", encoding="utf-8")
if gradle.exists():
    g = gradle.read_text(encoding="utf-8")
    import re
    g = re.sub(r'versionCode\s+\d+', 'versionCode 65', g)
    g = re.sub(r'versionName\s+"[^"]+"', 'versionName "3.17.6"', g)
    # Use assignment syntax for Android DSL properties (Gradle 10 compatibility).
    g = re.sub(r'(?m)^(\s*)(namespace|compileSdk|minSdk|targetSdk)\s+([^\n]+)$', r'\1\2 = \3', g)
    g = g.replace('applicationId "ru.mos2.app"', 'applicationId "ru.mos2.prosperity"')
    gradle.write_text(g, encoding="utf-8")
worker = java.parent / "PriceMonitorWorker.java"
worker.write_text(r'''package ru.mos2.app;

import android.Manifest;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.content.Context;
import android.content.pm.PackageManager;
import android.os.Build;
import androidx.core.app.NotificationCompat;
import androidx.core.content.ContextCompat;
import androidx.work.Worker;
import androidx.work.WorkerParameters;
import org.json.JSONArray;
import org.json.JSONObject;
import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.util.*;

public class PriceMonitorWorker extends Worker {
    public PriceMonitorWorker(Context context, WorkerParameters params) { super(context, params); }

    @Override public Result doWork() {
        try {
            JSONObject data = download();
            HashMap<String,Double> prices = parse(data);
            android.content.SharedPreferences p = getApplicationContext().getSharedPreferences("prosperity", Context.MODE_PRIVATE);
            JSONArray candidates = new JSONArray(p.getString("candidates","[]"));
            JSONArray holdings = new JSONArray(p.getString("holdings","[]"));
            for (int i=0;i<candidates.length();i++) {
                JSONObject o=candidates.getJSONObject(i); String t=o.optString("ticker");
                Double price=prices.get(t); if(price==null) continue;
                double entry=o.optDouble("entry"), stop=o.optDouble("stop"), target=o.optDouble("target");
                alert(p,t,"entry",price<=entry,"Цена входа достигнута: "+t+" — "+fmt(price)+" ₽");
                alert(p,t,"stop",stop>0&&price<=stop,"Стоп-уровень: "+t+" — "+fmt(price)+" ₽");
                alert(p,t,"target",target>0&&price>=target,"Цель достигнута: "+t+" — "+fmt(price)+" ₽");
            }
            for (int i=0;i<holdings.length();i++) {
                JSONObject o=holdings.getJSONObject(i); String t=o.optString("ticker");
                Double price=prices.get(t); if(price==null) continue;
                double stop=o.optDouble("stop"), target=o.optDouble("target");
                alert(p,t,"holding_stop",stop>0&&price<=stop,"Проверить выход по стопу: "+t+" — "+fmt(price)+" ₽");
                alert(p,t,"holding_target",target>0&&price>=target,"Целевая цена выхода: "+t+" — "+fmt(price)+" ₽");
            }
            return Result.success();
        } catch(Exception e) { return Result.retry(); }
    }

    // Read every MOEX page: otherwise alerts silently miss tickers after row 1,000.
    private JSONObject download() throws Exception {
        final int pageSize=1000;
        JSONArray allRows=new JSONArray(), columns=null;
        int pages=0;
        java.util.HashSet<String> pageSignatures=new java.util.HashSet<>();
        for(int start=0;start<100000;) {
            String path="/iss/engines/stock/markets/shares/securities.json?iss.meta=off&iss.only=marketdata&marketdata.columns=SECID,LAST,CHANGE&limit="+pageSize+"&start="+start;
            HttpURLConnection c=null;
            JSONObject page;
            try {
                c=(HttpURLConnection)new URL("https://iss.moex.com"+path).openConnection();
                c.setConnectTimeout(10000); c.setReadTimeout(20000);
                c.setRequestProperty("User-Agent","Analitika-Android/1.0");
                if(c.getResponseCode()!=200) throw new IOException("MOEX HTTP "+c.getResponseCode()+" page "+(pages+1));
                ByteArrayOutputStream out=new ByteArrayOutputStream();
                try(InputStream in=c.getInputStream()){byte[] b=new byte[8192];int n;while((n=in.read(b))!=-1)out.write(b,0,n);}
                page=new JSONObject(new String(out.toByteArray(),StandardCharsets.UTF_8));
            } finally {if(c!=null)c.disconnect();}
            JSONObject md=page.getJSONObject("marketdata");
            JSONArray rows=md.getJSONArray("data");
            if(rows.length()==0||!pageSignatures.add(rows.toString()))break;
            if(columns==null) columns=md.getJSONArray("columns");
            for(int i=0;i<rows.length();i++) allRows.put(rows.get(i));
            pages++;
            if(rows.length()==0) break;
            start+=rows.length();
            if(start>=100000)throw new IOException("Неполный каталог котировок");
        }
        if(columns==null||allRows.length()==0) throw new IOException("MOEX returned empty market data");
        return new JSONObject().put("marketdata",new JSONObject().put("columns",columns).put("data",allRows));
    }

    private HashMap<String,Double> parse(JSONObject data) throws Exception {
        HashMap<String,Double> out=new HashMap<>();
        JSONObject md=data.getJSONObject("marketdata"); JSONArray cols=md.getJSONArray("columns"), rows=md.getJSONArray("data");
        int ti=-1,pi=-1;
        for(int i=0;i<cols.length();i++){if("SECID".equals(cols.optString(i)))ti=i;if("LAST".equals(cols.optString(i)))pi=i;}
        if(ti<0||pi<0) throw new IOException("MOEX response misses SECID/LAST columns");
        for(int i=0;i<rows.length();i++) {
            JSONArray row=rows.getJSONArray(i);
            String ticker=row.optString(ti,"").trim();
            if(ticker.isEmpty()) continue;
            Object raw=row.opt(pi);
            if(!(raw instanceof Number)) continue;
            double price=((Number)raw).doubleValue();
            if(!Double.isNaN(price)&&!Double.isInfinite(price)&&price>0) out.put(ticker,price);
        }
        return out;
    }

    private void alert(android.content.SharedPreferences prefs,String ticker,String kind,boolean condition,String message) {
        String key="alert_"+ticker+"_"+kind;
        if(!condition) { prefs.edit().putBoolean(key,false).apply(); return; }
        if(prefs.getBoolean(key,false)) return;
        Context context=getApplicationContext();
        if(Build.VERSION.SDK_INT>=33 && ContextCompat.checkSelfPermission(context,Manifest.permission.POST_NOTIFICATIONS)!=PackageManager.PERMISSION_GRANTED) return;
        NotificationManager manager=(NotificationManager)context.getSystemService(Context.NOTIFICATION_SERVICE);
        if(manager==null) return;
        if(Build.VERSION.SDK_INT>=24&&!manager.areNotificationsEnabled()) return;
        String channel="prosperity_market_alerts";
        if(Build.VERSION.SDK_INT>=26) {
            NotificationChannel ch=new NotificationChannel(channel,"Сигналы по портфелю",NotificationManager.IMPORTANCE_DEFAULT);
            ch.setDescription("Уведомления о достижении ценовых уровней");
            manager.createNotificationChannel(ch);
        }
        NotificationCompat.Builder notification=new NotificationCompat.Builder(context,channel)
            .setSmallIcon(android.R.drawable.ic_dialog_info)
            .setContentTitle("Аналитика").setContentText(message)
            .setStyle(new NotificationCompat.BigTextStyle().bigText(message))
            .setPriority(NotificationCompat.PRIORITY_DEFAULT).setAutoCancel(true);
        manager.notify((ticker+"_"+kind).hashCode(),notification.build());
        prefs.edit().putBoolean(key,true).apply();
    }

    private String fmt(double value) { return String.format(Locale.forLanguageTag("ru-RU"),"%.2f",value); }
}
''', encoding="utf-8")

# Incremental, resumable MOEX daily candle backfill.
backfill = java.parent / "CandleBackfillWorker.java"
backfill.write_text(r'''package ru.mos2.app;

import android.content.Context;
import android.content.SharedPreferences;
import androidx.work.Worker;
import androidx.work.WorkerParameters;
import org.json.JSONArray;
import org.json.JSONObject;
import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.text.SimpleDateFormat;
import java.util.*;

public class CandleBackfillWorker extends Worker {
    private static final int BATCH_SIZE = 24;
    private static final int PAGE_SIZE = 500;
    private static final int MAX_PAGES = 100;

    public CandleBackfillWorker(Context context, WorkerParameters params) { super(context, params); }

    @Override public Result doWork() {
        Context context = getApplicationContext();
        SharedPreferences progress = context.getSharedPreferences("prosperity", Context.MODE_PRIVATE);
        progress.edit().putLong("candle_backfill_last_attempt", System.currentTimeMillis()).apply();
        try {
            String queueRaw = progress.getString("candle_backfill_queue", "");
            ArrayList<String> tickers = new ArrayList<>();
            boolean reuseQueue = false;
            if (!queueRaw.isEmpty()) {
                try {
                    JSONArray savedQueue = new JSONArray(queueRaw);
                    for (int i = 0; i < savedQueue.length(); i++) {
                        String value = savedQueue.optString(i, "").trim();
                        if (!value.isEmpty()) tickers.add(value);
                    }
                    reuseQueue = !tickers.isEmpty();
                } catch (Exception ignored) { tickers.clear(); }
            }
            if (!reuseQueue) {
                ProsperityDatabase catalog=new ProsperityDatabase(context);
                try{tickers=catalog.getSecurityTickers();}finally{catalog.close();}
                java.util.Set<String> failed=progress.getStringSet("candle_backfill_failed",java.util.Collections.emptySet());
                // Preserve catalog order so permanently unavailable tickers cannot monopolize the start of each pass.
                if (tickers.isEmpty()) return Result.retry();
                JSONArray snapshot = new JSONArray();
                for (String value : tickers) snapshot.put(value);
                progress.edit().putString("candle_backfill_queue", snapshot.toString()).apply();
            }
            int offset = progress.getInt("candle_backfill_offset", 0);
            if (offset < 0 || offset >= tickers.size()) offset = 0;
            int processed = 0;
            long deadline=android.os.SystemClock.elapsedRealtime()+420000L;
            while (processed < BATCH_SIZE && offset < tickers.size() && android.os.SystemClock.elapsedRealtime()<deadline) {
                if (isStopped()) return Result.retry();
                String ticker = tickers.get(offset);
                Exception tickerError = new IOException("Загрузка не начата: бюджет времени исчерпан");
                for (int attempt = 1; attempt <= 2 && android.os.SystemClock.elapsedRealtime()<deadline; attempt++) {
                    try {
                        downloadTicker(context, ticker, deadline);
                        tickerError = null;
                        break;
                    } catch (Exception e) {
                        tickerError = e;
                        if (attempt < 2 && android.os.SystemClock.elapsedRealtime()<deadline) {
                            try { Thread.sleep(attempt * 3000L); }
                            catch (InterruptedException interrupted) {
                                Thread.currentThread().interrupt();
                                return Result.retry();
                            }
                        }
                    }
                }
                if(tickerError!=null&&android.os.SystemClock.elapsedRealtime()>=deadline)break; // Resume this ticker next cycle, not the next ticker.
                java.util.HashSet<String> failedNow=new java.util.HashSet<>(progress.getStringSet("candle_backfill_failed",java.util.Collections.emptySet()));
                if(tickerError==null)failedNow.remove(ticker);else failedNow.add(ticker);
                progress.edit().putStringSet("candle_backfill_failed",failedNow).apply();
                if (tickerError == null) {
                    progress.edit().putLong("candle_backfill_last_success", System.currentTimeMillis()).apply();
                    progress.edit().putLong("candle_backfill_success_count",progress.getLong("candle_backfill_success_count",0)+1).apply();
                } else {
                    progress.edit().putLong("candle_backfill_failure_count",progress.getLong("candle_backfill_failure_count",0)+1).apply();
                    String detail = tickerError.getMessage() == null ? tickerError.getClass().getSimpleName() : tickerError.getMessage();
                    if (detail.length() > 180) detail = detail.substring(0, 180);
                    progress.edit().putString("candle_backfill_last_error", detail)
                        .putString("candle_backfill_last_error_ticker", ticker).apply();
                    android.util.Log.w("AnalitikaBackfill", "Ticker download failed; it remains eligible on the next pass: " + ticker, tickerError);
                }
                offset++;
                processed++;
                progress.edit().putInt("candle_backfill_offset", offset)
                    .putInt("candle_backfill_catalog_size", tickers.size())
                    .putString("candle_backfill_last_ticker", ticker).apply();
                setProgressAsync(new androidx.work.Data.Builder()
                    .putInt("processed_in_batch", processed)
                    .putInt("catalog_size", tickers.size())
                    .putInt("next_offset", offset).build());
                if (processed < BATCH_SIZE && offset < tickers.size()) Thread.sleep(1200L);
            }
            if (offset >= tickers.size()) {
                progress.edit().putInt("candle_backfill_offset", 0)
                    .remove("candle_backfill_queue")
                    .putInt("candle_backfill_completed_passes", progress.getInt("candle_backfill_completed_passes", 0) + 1).apply();
            }
            return Result.success();
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            return Result.retry();
        } catch (Exception e) {
            String detail = e.getMessage() == null ? e.getClass().getSimpleName() : e.getMessage();
            if (detail.length() > 180) detail = detail.substring(0, 180);
            progress.edit().putString("candle_backfill_last_error", detail)
                .remove("candle_backfill_last_error_ticker").apply();
            android.util.Log.w("AnalitikaBackfill", "Backfill batch will resume later", e);
            return Result.retry();
        }
    }

    private void downloadTicker(Context context, String ticker,long deadline) throws Exception {
        Calendar calendar = Calendar.getInstance(java.util.TimeZone.getTimeZone("Europe/Moscow"));
        calendar.add(Calendar.YEAR, -5);
        SimpleDateFormat historyDateFormat = new SimpleDateFormat("yyyy-MM-dd", Locale.US);
        historyDateFormat.setTimeZone(java.util.TimeZone.getTimeZone("Europe/Moscow"));
        String from = historyDateFormat.format(calendar.getTime());
        ProsperityDatabase existing=new ProsperityDatabase(context);
        try(android.database.Cursor c=existing.getReadableDatabase().rawQuery("SELECT COUNT(*),MAX(begin) FROM candles WHERE ticker=? AND interval=24",new String[]{ticker})){
            if(c.moveToFirst()&&c.getInt(0)>=300&&!c.isNull(1)&&context.getSharedPreferences("prosperity",Context.MODE_PRIVATE).getLong("full_history_"+ticker,0)>System.currentTimeMillis()-30L*86400000L){
                java.time.LocalDate last=java.time.LocalDate.parse(c.getString(1).substring(0,10));
                String overlap=last.minusDays(30).toString();if(overlap.compareTo(from)>0)from=overlap;
            }
        }finally{existing.close();}
        TreeMap<String, JSONArray> candles = new TreeMap<>();
        java.util.HashSet<String> pageKeys=new java.util.HashSet<>();
        int received = 0, rejected = 0;
        int start=0;
        for (int page = 0; page < MAX_PAGES; page++) {
            if(isStopped()||android.os.SystemClock.elapsedRealtime()>=deadline)throw new IOException("Истёк бюджет загрузки");
            String path = "/iss/engines/stock/markets/shares/securities/" +
                URLEncoder.encode(ticker, "UTF-8") +
                "/candles.json?from=" + from + "&interval=24&start=" + start;
            JSONObject response = getJson("https://iss.moex.com" + path);
            JSONObject block = response.getJSONObject("candles");
            JSONArray columns = block.getJSONArray("columns");
            JSONArray rows = block.getJSONArray("data");
            int bi = index(columns, "begin"), oi = index(columns, "open"),
                hi = index(columns, "high"), li = index(columns, "low"),
                ci = index(columns, "close"), vi = index(columns, "volume");
            if (bi < 0 || oi < 0 || hi < 0 || li < 0 || ci < 0 || vi < 0)
                throw new IOException("MOEX candle columns missing for " + ticker);
            if(rows.length()>0&&!pageKeys.add(rows.toString()))throw new IOException("Повтор страницы истории "+ticker);
            received += rows.length();
            for (int i = 0; i < rows.length(); i++) {
                JSONArray row = rows.optJSONArray(i);
                if (row == null) { rejected++; continue; }
                String begin = row.optString(bi, "").trim();
                try{java.time.LocalDate day=java.time.LocalDate.parse(begin.substring(0,10));if(day.isBefore(java.time.LocalDate.parse(from))||day.isAfter(java.time.LocalDate.now(java.time.ZoneId.of("Europe/Moscow")))){rejected++;continue;}}catch(Exception invalid){rejected++;continue;}
                double open = row.optDouble(oi, Double.NaN), high = row.optDouble(hi, Double.NaN),
                    low = row.optDouble(li, Double.NaN), close = row.optDouble(ci, Double.NaN),
                    volume = row.optDouble(vi, Double.NaN);
                if (begin.isEmpty() || !Double.isFinite(open) || !Double.isFinite(high) ||
                    !Double.isFinite(low) || !Double.isFinite(close) || !Double.isFinite(volume) ||
                    open <= 0 || close <= 0 || high < low || high < Math.max(open, close) ||
                    low > Math.min(open, close) || volume < 0) { rejected++; continue; }
                candles.put(begin, new JSONArray().put(begin).put(open).put(high).put(low).put(close).put(volume));
            }
            if (rows.length() == 0) break;
            start += rows.length();
            if (page == MAX_PAGES - 1) throw new IOException("Неполная история: достигнут предел страниц");
        }
        JSONArray valid = new JSONArray();
        for (JSONArray row : candles.values()) valid.put(row);
        int duplicates = Math.max(0, received - rejected - valid.length());
        ProsperityDatabase db = new ProsperityDatabase(context);
        try{if(valid.length()==0)throw new IOException("Нет валидных дневных свечей: "+ticker);db.upsertCandles(ticker, 24, valid, received, rejected, duplicates);if(rejected==0&&from.equals(new SimpleDateFormat("yyyy-MM-dd",Locale.US).format(calendar.getTime())))context.getSharedPreferences("prosperity",Context.MODE_PRIVATE).edit().putLong("full_history_"+ticker,System.currentTimeMillis()).apply();}finally{db.close();}
    }

    private JSONObject getJson(String url) throws Exception {
        HttpURLConnection connection = null;
        try {
            connection = (HttpURLConnection) new URL(url).openConnection();
            connection.setConnectTimeout(20000);
            connection.setReadTimeout(45000);
            connection.setRequestProperty("User-Agent", "Analitika-Android/3.14");
            connection.setRequestProperty("Accept", "application/json");
            int code = connection.getResponseCode();
            if (code != 200) throw new IOException("MOEX HTTP " + code);
            ByteArrayOutputStream out = new ByteArrayOutputStream();
            try (InputStream in = connection.getInputStream()) {
                byte[] buffer = new byte[8192]; int n;
                while ((n = in.read(buffer)) != -1) out.write(buffer, 0, n);
            }
            return new JSONObject(new String(out.toByteArray(), StandardCharsets.UTF_8));
        } finally {
            if (connection != null) connection.disconnect();
        }
    }

    private int index(JSONArray columns, String name) {
        for (int i = 0; i < columns.length(); i++) if (name.equals(columns.optString(i))) return i;
        return -1;
    }
}
''', encoding="utf-8")

# MOS 3.14.0: additive SQLite storage. Existing SharedPreferences are never cleared.
database = java.parent / "ProsperityDatabase.java"
database.write_text(r'''package ru.mos2.app;

import android.content.ContentValues;
import android.content.Context;
import android.content.SharedPreferences;
import android.database.sqlite.SQLiteDatabase;
import android.database.sqlite.SQLiteOpenHelper;
import org.json.JSONArray;
import java.util.Map;
import java.util.Set;

public final class ProsperityDatabase extends SQLiteOpenHelper {
    private static final String DB_NAME = "analitika.db";
    private static final int DB_VERSION = 6;

    public ProsperityDatabase(Context context) {
        super(context, DB_NAME, null, DB_VERSION);
        setWriteAheadLoggingEnabled(true);
    }

    @Override public void onCreate(SQLiteDatabase db) {
        createSchema(db);
    }

    @Override public void onUpgrade(SQLiteDatabase db, int oldVersion, int newVersion) {
        // Additive migrations only. Never drop user data during an app update.
        createSchema(db);
    }

    private void createSchema(SQLiteDatabase db) {
        db.execSQL("CREATE TABLE IF NOT EXISTS forecast_results (ticker TEXT NOT NULL, model TEXT NOT NULL, asof TEXT NOT NULL, horizon INTEGER NOT NULL, actual_date TEXT NOT NULL, actual REAL NOT NULL, evaluated_at INTEGER NOT NULL, PRIMARY KEY(ticker,model,asof,horizon))");
        db.execSQL("CREATE TABLE IF NOT EXISTS forecast_log (ticker TEXT NOT NULL, model TEXT NOT NULL, asof TEXT NOT NULL, horizon INTEGER NOT NULL, created_at INTEGER NOT NULL, reference REAL NOT NULL, low REAL NOT NULL, base REAL NOT NULL, high REAL NOT NULL, decision TEXT NOT NULL, tests INTEGER NOT NULL, error REAL NOT NULL, PRIMARY KEY(ticker,model,asof,horizon))");
        db.execSQL("CREATE TABLE IF NOT EXISTS legacy_preferences (" +
            "pref_key TEXT PRIMARY KEY NOT NULL, value_type TEXT NOT NULL, " +
            "value_text TEXT, value_integer INTEGER, value_real REAL, updated_at INTEGER NOT NULL)");
        db.execSQL("CREATE TABLE IF NOT EXISTS securities (" +
            "ticker TEXT PRIMARY KEY NOT NULL, name TEXT, isin TEXT, board_id TEXT, " +
            "list_level INTEGER, lot_size REAL, status TEXT, turnover_value REAL, turnover_updated_at INTEGER, updated_at INTEGER NOT NULL)");
        try { db.execSQL("ALTER TABLE securities ADD COLUMN turnover_value REAL"); } catch (Exception ignored) {}
         try { db.execSQL("ALTER TABLE securities ADD COLUMN turnover_updated_at INTEGER"); } catch (Exception ignored) {}
         db.execSQL("CREATE TABLE IF NOT EXISTS candles (" +
            "ticker TEXT NOT NULL, interval INTEGER NOT NULL, begin TEXT NOT NULL, " +
            "open REAL, high REAL, low REAL, close REAL, volume REAL, " +
            "PRIMARY KEY(ticker, interval, begin))");
        db.execSQL("CREATE INDEX IF NOT EXISTS idx_candles_ticker_interval_begin " +
            "ON candles(ticker, interval, begin)");
        db.execSQL("CREATE TABLE IF NOT EXISTS data_meta (" +
            "meta_key TEXT PRIMARY KEY NOT NULL, meta_value TEXT, updated_at INTEGER NOT NULL)");
        db.execSQL("CREATE TABLE IF NOT EXISTS stock_calendar (" +
            "tradedate TEXT PRIMARY KEY NOT NULL, is_traded INTEGER NOT NULL, reason TEXT, updated_at INTEGER NOT NULL)");
    }

    // Replace the cached official MOEX stock calendar atomically; an empty/invalid response never clears it.
    public int replaceStockCalendar(JSONArray columns, JSONArray rows) {
        int dateIndex = findColumn(columns, "tradedate");
        int tradedIndex = findColumn(columns, "is_traded");
        int reasonIndex = findColumn(columns, "reason");
        if (dateIndex < 0 || tradedIndex < 0 || rows == null || rows.length() == 0) return 0;
        SQLiteDatabase db = getWritableDatabase();
        int saved = 0;
        db.beginTransaction();
        try {
            long now = System.currentTimeMillis();
            java.util.ArrayList<ContentValues> valid = new java.util.ArrayList<>();
            for (int i=0; i<rows.length(); i++) {
                JSONArray row = rows.optJSONArray(i);
                if (row == null) continue;
                String date = row.optString(dateIndex, "").trim();
                if (!date.matches("\\d{4}-\\d{2}-\\d{2}") || row.isNull(tradedIndex)) continue;
                int isTraded = row.optInt(tradedIndex, -1);
                if (isTraded != 0 && isTraded != 1) continue;
                ContentValues values = new ContentValues();
                values.put("tradedate", date);
                values.put("is_traded", isTraded);
                if (reasonIndex >= 0 && !row.isNull(reasonIndex)) values.put("reason", row.optString(reasonIndex));
                values.put("updated_at", now);
                valid.add(values);
            }
            // Never replace a complete cached calendar with a partially parsed response.
            if (valid.size() != rows.length()) return 0;
            if (!valid.isEmpty()) {
                // Preserve previously cached dates outside the rolling five-year fetch window.
                for (ContentValues values : valid) {
                    if(db.insertWithOnConflict("stock_calendar", null, values, SQLiteDatabase.CONFLICT_REPLACE)==-1)throw new android.database.SQLException("Ошибка записи календаря");
                    saved++;
                }
                saveMeta(db, "stock_calendar_updated", String.valueOf(now), now);
            }
            db.setTransactionSuccessful();
        } finally {
            db.endTransaction();
            close();
        }
        return saved;
    }

    // Upserts the complete paginated MOEX catalog. Existing rows are not deleted on partial responses.
    public void upsertSecurities(JSONArray columns, JSONArray rows) {
        int tickerIndex = findColumn(columns, "SECID");
        int nameIndex = findColumn(columns, "SHORTNAME");
        int isinIndex = findColumn(columns, "ISIN");
        int listLevelIndex = findColumn(columns, "LISTLEVEL");
        if (tickerIndex < 0 || nameIndex < 0) return;
        SQLiteDatabase db = getWritableDatabase();
        db.beginTransaction();
        try {
            long now = System.currentTimeMillis();
            for (int i = 0; i < rows.length(); i++) {
                JSONArray source = rows.optJSONArray(i);
                if (source == null) continue;
                String ticker = source.optString(tickerIndex, "").trim();
                if (ticker.isEmpty()) continue;
                ContentValues values = new ContentValues();
                values.put("ticker", ticker);
                values.put("name", source.optString(nameIndex, ticker));
                if (isinIndex >= 0 && !source.isNull(isinIndex)) {
                    String isin = source.optString(isinIndex, "").trim();
                    if (!isin.isEmpty()) values.put("isin", isin);
                }
                if (listLevelIndex >= 0 && !source.isNull(listLevelIndex)) {
                    values.put("list_level", source.optInt(listLevelIndex));
                }
                values.put("updated_at", now);
                // Insert new instruments, then update only fields actually supplied by MOEX.
                // Missing ISIN/LISTLEVEL must not erase previously stored metadata.
                db.insertWithOnConflict("securities", null, values, SQLiteDatabase.CONFLICT_IGNORE);
                db.update("securities", values, "ticker=?", new String[]{ticker});
            }
            ContentValues meta = new ContentValues();
            meta.put("meta_key", "moex_catalog_updated");
            meta.put("meta_value", String.valueOf(rows.length()));
            meta.put("updated_at", now);
            db.insertWithOnConflict("data_meta", null, meta, SQLiteDatabase.CONFLICT_REPLACE);
            db.setTransactionSuccessful();
        } finally {
            db.endTransaction();
            close();
        }
    }

    public void upsertSecurityLiquidity(JSONArray columns, JSONArray rows) {
         int tickerIndex = findColumn(columns, "SECID");
         int turnoverIndex = findColumn(columns, "VALTODAY");
         if (tickerIndex < 0 || turnoverIndex < 0 || rows == null) return;
         SQLiteDatabase db = getWritableDatabase();
         db.beginTransaction();
         try {
             long now = System.currentTimeMillis();
             for (int i = 0; i < rows.length(); i++) {
                 JSONArray row = rows.optJSONArray(i);
                 if (row == null) continue;
                 String ticker = row.optString(tickerIndex, "").trim();
                 Object raw = row.opt(turnoverIndex);
                 if (ticker.isEmpty() || !(raw instanceof Number)) continue;
                 double turnover = ((Number)raw).doubleValue();
                 if (!Double.isFinite(turnover) || turnover < 0) continue;
                 ContentValues values = new ContentValues();
                 values.put("turnover_value", turnover);
                 values.put("turnover_updated_at", now);
                 db.update("securities", values, "ticker=?", new String[]{ticker});
             }
             db.setTransactionSuccessful();
         } finally { db.endTransaction(); close(); }
     }

     // Upsert historical OHLCV rows. Composite key makes repeated downloads idempotent.
    // Row layout: [begin, open, high, low, close, volume].
    public void upsertCandles(String ticker, int interval, JSONArray rows, int receivedRows, int rejectedRows, int duplicateRows) {
        if (ticker == null || ticker.trim().isEmpty() || rows == null) return;
        SQLiteDatabase db = getWritableDatabase();
        db.beginTransaction();
        try {
            long now = System.currentTimeMillis();
            android.content.ContentValues meta = new android.content.ContentValues();
            for (int i = 0; i < rows.length(); i++) {
                JSONArray source = rows.optJSONArray(i);
                if (source == null || source.length() < 6) continue;
                String begin = source.optString(0, "").trim();
                double open = source.optDouble(1, Double.NaN);
                double high = source.optDouble(2, Double.NaN);
                double low = source.optDouble(3, Double.NaN);
                double close = source.optDouble(4, Double.NaN);
                double volume = source.optDouble(5, 0);
                if (begin.isEmpty() || !Double.isFinite(open) || !Double.isFinite(high) ||
                    !Double.isFinite(low) || !Double.isFinite(close) || close <= 0 ||
                    high < low || high < Math.max(open, close) || low > Math.min(open, close)) continue;
                android.content.ContentValues values = new android.content.ContentValues();
                values.put("ticker", ticker);
                values.put("interval", interval);
                values.put("begin", begin);
                values.put("open", open);
                values.put("high", high);
                values.put("low", low);
                values.put("close", close);
                values.put("volume", Math.max(0, volume));
                if(db.insertWithOnConflict("candles", null, values, SQLiteDatabase.CONFLICT_REPLACE)==-1)throw new android.database.SQLException("Не удалось записать свечу "+ticker+" "+begin);
            }
            meta.put("meta_key", "candles_last_update_" + ticker + "_" + interval);
            meta.put("meta_value", String.valueOf(rows.length()));
            meta.put("updated_at", now);
            db.insertWithOnConflict("data_meta", null, meta, SQLiteDatabase.CONFLICT_REPLACE);
            saveMeta(db, "candles_received_" + ticker + "_" + interval, String.valueOf(receivedRows), now);
            saveMeta(db, "candles_rejected_" + ticker + "_" + interval, String.valueOf(rejectedRows), now);
            saveMeta(db, "candles_duplicates_" + ticker + "_" + interval, String.valueOf(duplicateRows), now);
            db.setTransactionSuccessful();
        } finally {
            db.endTransaction();
            close();
        }
    }

    private void saveMeta(SQLiteDatabase db, String key, String value, long now) {
        ContentValues meta = new ContentValues();
        meta.put("meta_key", key);
        meta.put("meta_value", value);
        meta.put("updated_at", now);
        db.insertWithOnConflict("data_meta", null, meta, SQLiteDatabase.CONFLICT_REPLACE);
    }

    // Reports persisted coverage and the last successful refresh without inferring missing trading sessions.
    public String getCandleHistorySummary(String ticker, int interval) {
        SQLiteDatabase db = getReadableDatabase();
        android.database.Cursor cursor = null;
        String summary = "локальная история пока не сохранена";
        try {
            cursor = db.rawQuery("SELECT COUNT(*), MIN(begin), MAX(begin) FROM candles WHERE ticker=? AND interval=?",
                new String[]{ticker, String.valueOf(interval)});
            if (cursor.moveToFirst() && cursor.getLong(0) > 0) {
                long count = cursor.getLong(0);
                String first = cursor.isNull(1) ? "—" : cursor.getString(1);
                String last = cursor.isNull(2) ? "—" : cursor.getString(2);
                long updated = 0;
                android.database.Cursor metaCursor = null;
                try {
                    metaCursor = db.rawQuery("SELECT updated_at FROM data_meta WHERE meta_key=?",
                        new String[]{"candles_last_update_" + ticker + "_" + interval});
                    if (metaCursor.moveToFirst()) updated = metaCursor.getLong(0);
                } finally { if (metaCursor != null) metaCursor.close(); }
                String refreshed = updated > 0
                    ? new java.text.SimpleDateFormat("dd.MM.yyyy HH:mm", java.util.Locale.getDefault()).format(new java.util.Date(updated))
                    : "время обновления неизвестно";
                long received = readMetaLong(db, "candles_received_" + ticker + "_" + interval);
                long rejected = readMetaLong(db, "candles_rejected_" + ticker + "_" + interval);
                long duplicates = readMetaLong(db, "candles_duplicates_" + ticker + "_" + interval);
                summary = count + " свечей; диапазон " + first + " — " + last +
                    "; получено строк: " + received + ", отклонено: " + rejected +
                    ", дубликатов: " + duplicates + "; последнее обновление: " + refreshed;
            }
        } catch (Exception ignored) {
            summary = "не удалось прочитать локальную историю";
        } finally {
            if (cursor != null) cursor.close();
            close();
        }
        return summary;
    }

    private long readMetaLong(SQLiteDatabase db, String key) {
        android.database.Cursor c = null;
        try {
            c = db.rawQuery("SELECT meta_value FROM data_meta WHERE meta_key=?", new String[]{key});
            return c.moveToFirst() ? Long.parseLong(c.getString(0)) : 0;
        } catch (Exception ignored) { return 0; }
        finally { if (c != null) c.close(); }
    }

    // Aggregate daily-candle quality audit and latest per-ticker ingestion counters.
    public String getCandleQualityReport(int interval) {
        SQLiteDatabase db = getReadableDatabase();
        android.database.Cursor c = null;
        StringBuilder report = new StringBuilder();
        try {
            c = db.rawQuery(
                "SELECT COUNT(*), " +
                "SUM(CASE WHEN COALESCE(x.candle_count,0)=0 THEN 1 ELSE 0 END), " +
                "SUM(CASE WHEN x.candle_count>0 AND substr(x.last_begin,1,10)<date('now','+3 hours','-7 day') THEN 1 ELSE 0 END), " +
                "SUM(CASE WHEN COALESCE(CAST(r.meta_value AS INTEGER),0)>0 THEN 1 ELSE 0 END), " +
                "COALESCE(SUM(COALESCE(CAST(q.meta_value AS INTEGER),0)),0), " +
                "COALESCE(SUM(COALESCE(CAST(r.meta_value AS INTEGER),0)),0), " +
                "COALESCE(SUM(COALESCE(CAST(d.meta_value AS INTEGER),0)),0), " +
                "SUM(CASE WHEN COALESCE(CAST(d.meta_value AS INTEGER),0)>0 THEN 1 ELSE 0 END) " +
                "FROM securities s LEFT JOIN (" +
                " SELECT ticker, COUNT(*) AS candle_count, MAX(begin) AS last_begin " +
                " FROM candles WHERE interval=? GROUP BY ticker" +
                ") x ON x.ticker=s.ticker " +
                "LEFT JOIN data_meta r ON r.meta_key=('candles_rejected_'||s.ticker||'_'||?) " +
                "LEFT JOIN data_meta q ON q.meta_key=('candles_received_'||s.ticker||'_'||?) " +
                "LEFT JOIN data_meta d ON d.meta_key=('candles_duplicates_'||s.ticker||'_'||?)",
                new String[]{String.valueOf(interval), String.valueOf(interval),
                    String.valueOf(interval), String.valueOf(interval)});
            long total=0, empty=0, stale=0, rejectedTickers=0;
            long receivedRows=0, rejectedRows=0, duplicateRows=0, duplicateTickers=0;
            if (c.moveToFirst()) {
                total=c.getLong(0); empty=c.getLong(1); stale=c.getLong(2);
                rejectedTickers=c.getLong(3); receivedRows=c.getLong(4);
                rejectedRows=c.getLong(5); duplicateRows=c.getLong(6);
                duplicateTickers=c.getLong(7);
            }
            report.append("Инструментов в каталоге: ").append(total)
                .append("\nБез дневной истории: ").append(empty)
                .append("\nПоследняя свеча старше 7 дней: ").append(stale)
                .append("\nИнструментов с отклонёнными строками: ").append(rejectedTickers)
                .append("\nИнструментов с дубликатами: ").append(duplicateTickers)
                .append("\nВ последних загрузках по тикерам: получено строк ").append(receivedRows)
                .append(", отклонено ").append(rejectedRows)
                .append(", дубликатов ").append(duplicateRows);
            c.close(); c=null;
            android.database.Cursor samples = null;
            try {
                samples = db.rawQuery(
                    "SELECT s.ticker, " +
                    "CASE WHEN COALESCE(x.candle_count,0)=0 THEN 'нет истории' " +
                    "WHEN substr(x.last_begin,1,10)<date('now','-7 day') THEN 'устарела' " +
                    "ELSE 'проверить загрузку' END, " +
                    "COALESCE(CAST(r.meta_value AS INTEGER),0), " +
                    "COALESCE(CAST(d.meta_value AS INTEGER),0) " +
                    "FROM securities s LEFT JOIN (" +
                    " SELECT ticker, COUNT(*) AS candle_count, MAX(begin) AS last_begin " +
                    " FROM candles WHERE interval=? GROUP BY ticker" +
                    ") x ON x.ticker=s.ticker " +
                    "LEFT JOIN data_meta r ON r.meta_key=('candles_rejected_'||s.ticker||'_'||?) " +
                    "LEFT JOIN data_meta d ON d.meta_key=('candles_duplicates_'||s.ticker||'_'||?) " +
                    "WHERE COALESCE(x.candle_count,0)=0 " +
                    "OR (x.candle_count>0 AND substr(x.last_begin,1,10)<date('now','-7 day')) " +
                    "OR COALESCE(CAST(r.meta_value AS INTEGER),0)>0 " +
                    "OR COALESCE(CAST(d.meta_value AS INTEGER),0)>0 " +
                    "ORDER BY CASE WHEN COALESCE(x.candle_count,0)=0 THEN 0 " +
                    "WHEN x.candle_count>0 AND substr(x.last_begin,1,10)<date('now','-7 day') THEN 1 ELSE 2 END, s.ticker LIMIT 12",
                    new String[]{String.valueOf(interval), String.valueOf(interval), String.valueOf(interval)});
                StringBuilder examples = new StringBuilder();
                while (samples.moveToNext()) {
                    if (examples.length()>0) examples.append(", ");
                    examples.append(samples.getString(0)).append(" — ").append(samples.getString(1));
                    long rejected = samples.getLong(2), duplicates = samples.getLong(3);
                    if (rejected>0 || duplicates>0) {
                        examples.append(" (отклонено: ").append(rejected)
                            .append(", дубликатов: ").append(duplicates).append(")");
                    }
                }
                if (examples.length()>0) report.append("\nПримеры: ").append(examples);
            } finally { if (samples!=null) samples.close(); }
            android.database.Cursor calendarInfo = null;
            try {
                calendarInfo = db.rawQuery("SELECT COUNT(*), MIN(tradedate), MAX(tradedate), MAX(updated_at) FROM stock_calendar", null);
                if (calendarInfo.moveToFirst() && calendarInfo.getLong(0) > 0) {
                    String calendarFrom = calendarInfo.getString(1), calendarTill = calendarInfo.getString(2);
                    long calendarUpdated = calendarInfo.getLong(3);
                    android.database.Cursor gaps = null;
                    try {
                        gaps = db.rawQuery(
                            "SELECT COUNT(*), COALESCE(SUM(missing_count),0) FROM (" +
                            " SELECT s.ticker, (" +
                            "  SELECT COUNT(*) FROM stock_calendar cal WHERE cal.is_traded=1 " +
                            "  AND cal.tradedate>substr(x.first_begin,1,10) AND cal.tradedate<substr(x.last_begin,1,10) " +
                            "  AND NOT EXISTS (SELECT 1 FROM candles c2 WHERE c2.ticker=s.ticker AND c2.interval=? " +
                            "   AND substr(c2.begin,1,10)=cal.tradedate)" +
                            " ) AS missing_count " +
                            " FROM securities s JOIN (" +
                            "  SELECT ticker, MIN(begin) AS first_begin, MAX(begin) AS last_begin " +
                            "  FROM candles WHERE interval=? GROUP BY ticker" +
                            " ) x ON x.ticker=s.ticker" +
                            ") WHERE missing_count>0",
                            new String[]{String.valueOf(interval), String.valueOf(interval)});
                        long affected = gaps.moveToFirst() ? gaps.getLong(0) : 0;
                        long missing = gaps.moveToFirst() ? gaps.getLong(1) : 0;
                        report.append("\nВозможные пропуски торговых дат внутри истории: ").append(missing)
                            .append(" по ").append(affected).append(" инструментам.");
                    } finally { if (gaps!=null) gaps.close(); }
                    // Compare the latest stored daily candle with the last completed MOEX trading session.
                    // This is a warning only: an illiquid instrument may legitimately have no trade on that session.
                    android.database.Cursor freshness = null;
                    try {
                        freshness = db.rawQuery(
                            "SELECT COUNT(*) FROM (" +
                            " SELECT ticker, MAX(substr(begin,1,10)) AS last_date FROM candles WHERE interval=? GROUP BY ticker" +
                            ") WHERE last_date < (" +
                            " SELECT MAX(tradedate) FROM stock_calendar WHERE is_traded=1 AND tradedate <= CASE WHEN time('now','+3 hours') >= '23:55:00' THEN date('now','+3 hours') ELSE date('now','+3 hours','-1 day') END" +
                            ")",
                            new String[]{String.valueOf(interval)});
                        long behind = freshness.moveToFirst() ? freshness.getLong(0) : 0;
                        report.append("\nИнструментов без свечи на последнюю завершённую торговую дату MOEX: ").append(behind)
                            .append(" (возможное отставание, не доказательство пропуска сделки).");
                    } finally { if (freshness!=null) freshness.close(); }
                    android.database.Cursor freshnessSamples = null;
                    try {
                        freshnessSamples = db.rawQuery(
                            "SELECT ticker, last_date FROM (" +
                            " SELECT ticker, MAX(substr(begin,1,10)) AS last_date FROM candles WHERE interval=? GROUP BY ticker" +
                            ") WHERE last_date < (" +
                            " SELECT MAX(tradedate) FROM stock_calendar WHERE is_traded=1 AND tradedate <= CASE WHEN time('now','+3 hours') >= '23:55:00' THEN date('now','+3 hours') ELSE date('now','+3 hours','-1 day') END" +
                            ") ORDER BY last_date LIMIT 8",
                            new String[]{String.valueOf(interval)});
                        StringBuilder behindExamples = new StringBuilder();
                        while (freshnessSamples.moveToNext()) {
                            if (behindExamples.length()>0) behindExamples.append(", ");
                            behindExamples.append(freshnessSamples.getString(0)).append(" (последняя свеча ")
                                .append(freshnessSamples.getString(1)).append(")");
                        }
                        if (behindExamples.length()>0) report.append("\nПримеры отстающих: ").append(behindExamples);
                    } finally { if (freshnessSamples!=null) freshnessSamples.close(); }
                    String calendarDate = calendarUpdated>0
                        ? new java.text.SimpleDateFormat("dd.MM.yyyy HH:mm", java.util.Locale.getDefault()).format(new java.util.Date(calendarUpdated))
                        : "время обновления неизвестно";
                    report.append("\nКалендарь MOEX: ").append(calendarFrom).append(" — ").append(calendarTill)
                        .append("; обновлён ").append(calendarDate)
                        .append("\nПропуски — повод проверить историю: в отдельные дни у малоликвидной акции могло не быть сделок.");
                } else {
                    report.append("\nКалендарь MOEX пока не сохранён; проверка торговых пропусков недоступна.");
                }
            } finally { if (calendarInfo!=null) calendarInfo.close(); }
            report.append("\nСчётчики относятся к последнему запросу истории для каждого тикера, не к накопительным итогам.")
                .append("\nПорог устаревания 7 дней оставлен как резервная проверка свежести.");
        } catch (Exception e) {
            report.setLength(0);
            report.append("Ошибка аудита истории: ").append(e.getMessage()==null?e.getClass().getSimpleName():e.getMessage());
        } finally { if (c!=null) c.close(); }
        return report.toString();
    }

    // Stable ordered catalog for resumable background history downloads.
    public java.util.ArrayList<String> getSecurityTickers() {
        java.util.ArrayList<String> tickers = new java.util.ArrayList<>();
        SQLiteDatabase db = getReadableDatabase();
        android.database.Cursor c = null;
        try {
            c = db.rawQuery("SELECT ticker FROM securities WHERE ticker IS NOT NULL AND ticker<>'' ORDER BY CASE WHEN turnover_value IS NULL OR turnover_value<=0 THEN 1 ELSE 0 END, turnover_value DESC, CASE WHEN list_level IS NULL THEN 99 ELSE list_level END, ticker", null);
            while (c.moveToNext()) tickers.add(c.getString(0));
        } finally {
            if (c != null) c.close();
            close();
        }
        return tickers;
    }

    private int findColumn(JSONArray columns, String name) {
        for (int i = 0; i < columns.length(); i++) if (name.equals(columns.optString(i))) return i;
        return -1;
    }

    // Copies every legacy preference using its original primitive type.
    // The operation is atomic; the original SharedPreferences are not modified.
    public void syncLegacyPreferences(SharedPreferences preferences) {
        SQLiteDatabase db = getWritableDatabase();
        Map<String, ?> all = preferences.getAll();
        long now = System.currentTimeMillis();
        db.beginTransaction();
        try {
            db.delete("legacy_preferences", null, null);
            for (Map.Entry<String, ?> entry : all.entrySet()) {
                Object value = entry.getValue();
                if (value == null) continue;
                ContentValues row = new ContentValues();
                row.put("pref_key", entry.getKey());
                row.put("updated_at", now);
                if (value instanceof String) {
                    row.put("value_type", "string");
                    row.put("value_text", (String)value);
                } else if (value instanceof Boolean) {
                    row.put("value_type", "boolean");
                    row.put("value_integer", ((Boolean)value) ? 1 : 0);
                } else if (value instanceof Integer || value instanceof Long) {
                    row.put("value_type", "integer");
                    row.put("value_integer", ((Number)value).longValue());
                } else if (value instanceof Float || value instanceof Double) {
                    row.put("value_type", "real");
                    row.put("value_real", ((Number)value).doubleValue());
                } else if (value instanceof Set) {
                    row.put("value_type", "string_set");
                    JSONArray encoded = new JSONArray();
                    for (Object item : (Set<?>)value) encoded.put(String.valueOf(item));
                    row.put("value_text", encoded.toString());
                } else {
                    row.put("value_type", "string");
                    row.put("value_text", String.valueOf(value));
                }
                db.insertOrThrow("legacy_preferences", null, row);
            }
            ContentValues meta = new ContentValues();
            meta.put("meta_key", "legacy_preferences_snapshot");
            meta.put("meta_value", "complete");
            meta.put("updated_at", now);
            db.insertWithOnConflict("data_meta", null, meta, SQLiteDatabase.CONFLICT_REPLACE);
            db.setTransactionSuccessful();
        } finally {
            db.endTransaction();
            close();
        }
    }
}
''', encoding="utf-8")
