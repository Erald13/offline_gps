# Offline GPS

Offline map and track recorder built with Kivy.

## Desktop
    pip install -r requirements.txt
    cd app && python main.py

Set `GPS_GPX=/path/file.gpx` to replay a route.

## Android
Push to `main` and download the APK from the workflow run.
Copy raster `.mbtiles` packs to `Android/data/<package>/files/maps/`.
Crash reports: `Android/data/<package>/files/gps_crash.log`.

Recording stops while the app is in the background.
