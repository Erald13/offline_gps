[app]
title = Offline GPS
package.name = offlinegps
package.domain = org.example
version = 0.1.0
icon.filename = %(source.dir)s/assets/icons/icon.png
icon.adaptive_foreground.filename = %(source.dir)s/assets/icons/icon_fg.png
icon.adaptive_background.filename = %(source.dir)s/assets/icons/icon_bg.png
presplash.filename = %(source.dir)s/assets/icons/presplash.png
android.presplash_color = #091C30

# main.py lives in app/
source.dir = app
source.include_exts = py,kv,png,jpg,ttf,json,mbtiles

requirements = python3,kivy==2.3.0,kivymd==1.1.1,pillow,sqlite3,plyer,pyjnius,android

orientation = portrait
fullscreen = 0

android.api = 35
android.minapi = 24
android.ndk = 25b
android.archs = arm64-v8a
android.accept_sdk_license = True
android.private_storage = True

# The legacy storage permissions are capped: they do nothing on Android 15
android.permissions = android.permission.ACCESS_FINE_LOCATION, android.permission.ACCESS_COARSE_LOCATION, android.permission.ACCESS_BACKGROUND_LOCATION, android.permission.FOREGROUND_SERVICE, android.permission.FOREGROUND_SERVICE_LOCATION, (name=android.permission.READ_EXTERNAL_STORAGE;maxSdkVersion=32), (name=android.permission.WRITE_EXTERNAL_STORAGE;maxSdkVersion=29)

p4a.branch = v2024.01.21

[buildozer]
log_level = 2
warn_on_root = 1
