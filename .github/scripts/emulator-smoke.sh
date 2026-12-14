#!/usr/bin/env bash
set -euo pipefail
cd "$GITHUB_WORKSPACE"
mkdir -p reports
trap 'adb logcat -d > reports/logcat.txt || true' EXIT
test -s "$TEST_APK"
adb install "$TEST_APK"
adb logcat -c
adb shell monkey -p ru.mos2.prosperity -c android.intent.category.LAUNCHER 1
sleep 30
adb shell pidof ru.mos2.prosperity
adb shell uiautomator dump /sdcard/window.xml
adb pull /sdcard/window.xml reports/launch.xml
adb exec-out screencap -p > reports/launch.png
adb shell monkey -p ru.mos2.prosperity --throttle 300 -s 3171 100 > reports/monkey.txt
adb shell am force-stop ru.mos2.prosperity
adb shell monkey -p ru.mos2.prosperity -c android.intent.category.LAUNCHER 1
sleep 15
adb shell pidof ru.mos2.prosperity
adb logcat -d > reports/logcat.txt
if grep -E 'FATAL EXCEPTION|ANR in ru.mos2.prosperity' reports/logcat.txt; then exit 1; fi
