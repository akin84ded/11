import re
import subprocess
import time
import xml.etree.ElementTree as ET
from pathlib import Path

PACKAGE = "ru.mos2.prosperity"
REPORT = Path("reports")
REPORT.mkdir(exist_ok=True)
def adb(*args):
    return subprocess.check_output(["adb", *args], timeout=60)
def shell(*args):
    return adb("shell", *args)
def nodes():
    shell("uiautomator", "dump", "/sdcard/functional.xml")
    return ET.fromstring(adb("exec-out", "cat", "/sdcard/functional.xml")).iter("node")
def find(value, prefix=False):
    for _ in range(8):
        for n in nodes():
            t = n.get("text", "")
            if (t.casefold().startswith(value.casefold()) if prefix else t.casefold() == value.casefold()):
                return n
        time.sleep(2)
    raise AssertionError("Missing UI text: " + value)
def find_below(value, prefix=False):
    # UIAutomator exposes only visible children of the portfolio ScrollView.
    # Search the actual UI, never substitute a source-code assertion.
    for _ in range(7):
        current = list(nodes())
        for n in current:
            t = n.get("text", "")
            if n.get("package") == PACKAGE and (t.casefold().startswith(value.casefold()) if prefix else t.casefold() == value.casefold()):
                return n
        scroll = next((n for n in current if n.get("package") == PACKAGE and n.get("scrollable") == "true"), None)
        if scroll is None:
            raise AssertionError("Portfolio scroll container not visible")
        x1,y1,x2,y2 = map(int,re.findall(r"\d+",scroll.attrib["bounds"]))
        x = str((x1+x2)//2)
        shell("input","swipe",x,str(y1+(y2-y1)*4//5),x,str(y1+(y2-y1)//5),"450")
        time.sleep(1)
    raise AssertionError("Missing UI text after scrolling: " + value)
def tap(n):
    x1,y1,x2,y2 = map(int,re.findall(r"\d+",n.attrib["bounds"]))
    shell("input","tap",str((x1+x2)//2),str((y1+y2)//2))
    time.sleep(1)
def click(t):
    tap(find(t))
def launch():
    shell("monkey","-p",PACKAGE,"-c","android.intent.category.LAUNCHER","1")
    time.sleep(8)
    # Fresh installs and pm clear can trigger Android 13+ notification consent.
    # Deny only the known system notification prompt on the test emulator.
    for _ in range(5):
        current = list(nodes())
        if any(n.get("resource-id", "").endswith(":id/permission_message") and "notifications" in n.get("text", "").casefold() for n in current):
            for n in current:
                if n.get("package") in ("com.google.android.permissioncontroller", "com.android.permissioncontroller") and n.get("resource-id", "").rsplit(":id/", 1)[-1] in ("permission_deny_button", "permission_deny_and_dont_ask_again_button"):
                    tap(n)
                    break
            else:
                raise AssertionError("Notification consent dialog has no deny button")
        elif any(n.get("package") == PACKAGE for n in current):
            return
        time.sleep(2)
    raise AssertionError("App UI not visible after launch")
def record(name):
    (REPORT/(name+".xml")).write_bytes(adb("exec-out","cat","/sdcard/functional.xml"))
    (REPORT/(name+".png")).write_bytes(adb("exec-out","screencap","-p"))
try:
    shell("pm","clear",PACKAGE)
    shell("svc","wifi","disable")
    shell("svc","data","disable")
    launch()
    find("Аналитика 3.17.6")
    click("Перспективные")
    find("Добавить кандидата")
    click("Рынок")
    find("Проверить результаты прогнозов")
    click("Мой портфель")
    click("Добавить акцию в портфель")
    # A clean offline install must reject unconfirmed instruments and keep the form open.
    for hint,value in [("Тикер, название или ISIN","OZPN"),("Количество акций (шт.)","2"),("Средняя цена покупки (₽)","100")]:
        tap(find(hint))
        shell("input","text",value)
    shell("input","keyevent","4")
    click("Сохранить")
    find("Добавить позицию")
    find("OZPN")
    click("Отмена")
    # Seed only the disposable emulator's cache, with no market prices.
    # This is a deterministic parser/UI fixture, not evidence of live MOEX availability.
    shell("am","force-stop",PACKAGE)
    import json
    from xml.sax.saxutils import escape
    fixture = {"securities":{"columns":["SECID","BOARDID","SHORTNAME","ISIN"],"data":[["SBER","TQBR","Сбербанк","RU0009029540"],["OZPH","TQBR","Озон Фармацевтика","RU000A109B25"]]},"marketdata":{"columns":["SECID","BOARDID","LAST","CHANGE"],"data":[]}}
    xml = '<?xml version="1.0" encoding="utf-8"?><map><string name="quotes_cache">'+escape(json.dumps(fixture,ensure_ascii=False))+'</string></map>'
    # The release APK must remain non-debuggable. Only the disposable
    # google_apis CI emulator is elevated, never the application itself.
    assert shell("getprop","ro.kernel.qemu").strip() == b"1", "Fixture requires an emulator"
    adb("root")
    adb("wait-for-device")
    assert shell("id","-u").strip() == b"0", "CI emulator root unavailable"
    app_dir = "/data/user/0/" + PACKAGE
    owner = shell("stat","-c","%u:%g",app_dir).decode().strip()
    assert re.fullmatch(r"[0-9]+:[0-9]+",owner), "Unexpected app owner"
    prefs_dir = app_dir + "/shared_prefs"
    prefs_file = prefs_dir + "/prosperity.xml"
    shell("mkdir","-p",prefs_dir)
    subprocess.run(["adb","shell",f"cat > {prefs_file}"],input=xml.encode(),check=True,timeout=60)
    shell("chown",owner,prefs_dir,prefs_file)
    shell("chmod","771",prefs_dir)
    shell("chmod","660",prefs_file)
    shell("restorecon","-RF",prefs_dir)
    stored = adb("exec-out","cat",prefs_file)
    assert ET.fromstring(stored).find("./string[@name='quotes_cache']").text == json.dumps(fixture,ensure_ascii=False), "Catalog fixture write/readback mismatch"
    adb("unroot")
    adb("wait-for-device")
    assert shell("id","-u").strip() != b"0", "CI emulator must drop root before UI tests"
    # Verify the installed application itself cannot be accessed via run-as.
    probe = subprocess.run(["adb","shell","run-as",PACKAGE,"id"],capture_output=True,timeout=60)
    diagnostic = (probe.stdout + probe.stderr).decode(errors="replace")
    (REPORT/"release-run-as.txt").write_text(diagnostic)
    assert probe.returncode != 0 and "not debuggable" in diagnostic.lower(), "Expected non-debuggable release APK: " + diagnostic
    print("PASS fixture readback, root dropped, release run-as rejected", flush=True)
    launch()
    # Capture startup UI before entering the dialog, including cache error status.
    list(nodes())
    record("catalog-startup")
    click("Мой портфель")
    click("Добавить акцию в портфель")
    tap(find("Тикер, название или ISIN"))
    shell("input","text","RU0009029540")
    find("RU0009029540")
    list(nodes())
    record("catalog-isin-query")
    tap(find("SBER — ",True))
    for hint,value in [("Количество акций (шт.)","2"),("Средняя цена покупки (₽)","100")]:
        tap(find(hint))
        shell("input","text",value)
    shell("input","keyevent","4")
    click("Сохранить")
    find("SBER • 2 шт.")
    find("Стоимость покупки: 200,00 ₽ •",True)
    find_below("Вложено: 200,00 ₽ • Текущая стоимость по доступным котировкам: —")
    find_below("Покрытие котировками по стоимости покупки: 0,00%. Полная рыночная стоимость неизвестна.")
    find_below("Общий риск не определён: без цены 1, без стопа 1.")
    record("portfolio-offline")
    shell("am","force-stop",PACKAGE)
    launch()
    click("Мой портфель")
    find("SBER • 2 шт.")
    find("Стоимость покупки: 200,00 ₽ •",True)
    record("portfolio-restarted")
    print("PASS navigation, offline rejection, ISIN selection, offline portfolio cost, unknown risk, restart persistence", flush=True)
    (REPORT/"functional-result.txt").write_text("PASS navigation, offline rejection, ISIN selection, offline portfolio cost, unknown risk, restart persistence\n")
except Exception:
    try:
        list(nodes())
        record("functional-failure")
    except Exception as diagnostic_error:
        print("Could not capture failure UI:", diagnostic_error)
    raise
finally:
    (REPORT/"functional-logcat.txt").write_bytes(adb("logcat","-d"))
    shell("svc","wifi","enable")
    shell("svc","data","enable")
