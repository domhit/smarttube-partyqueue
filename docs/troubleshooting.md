# Fehlerbehebung

## Version und Host-Oberfläche

`GET /api/health` muss `4.7.11` melden. Wenn Login oder Buttons nicht reagieren: Browser-Konsole (F12) prüfen, Host-JavaScript und HTML zusammen aktualisieren und Cache hart neu laden. Die Dialogelemente müssen vor `host.js` im HTML stehen.

## MediaServer-Verbindung

Im Host-MediaServer-Tab URL und Token prüfen. Auf CT108 `systemctl status partyqueue-media` und `journalctl -u partyqueue-media -n 100 --no-pager`; `GET http://MEDIASERVER:8090/api/health` muss `0.4.8` melden. Authentifizierte Schreibaufrufe benötigen `X-API-Key`.

## Partywechsel/Flush

`PQMS_FLUSH_OK` bestätigt einen erfolgreichen Flush; `PQMS_FLUSH_FAILED` bedeutet, dass PartyQueue den Wechsel verweigert. Bei 503 des MediaServers zuerst aktive FFmpeg-/yt-dlp-Prozesse und Cachezugriff prüfen, nicht die Datenbank löschen.

## Playback/Prefetch

`PQMS_PLAY_FAILED`, `PQMS_ORPHAN_RECOVERY` und `PQMS_ORDER_SYNC_FAILED` im Debug beachten. Letzteres kann ein vorübergehender Verbindungsfehler sein; prüfen, ob der nächste Titel trotzdem gestartet wurde. Bei fehlenden Titeln `READY_FULL`, `READY_PARTIAL`, `UNAVAILABLE`, `AUTH_REQUIRED` und Cookie-Status kontrollieren.

## SmartTube

Unter **Host > TVs** REST testen; ADB-Bootstrap und Event-Token nur bei SmartTube-Geräten prüfen. Die SmartTube-Queue soll `current -> next -> reserve` enthalten.

## Logs und Datenschutz

`docker compose logs --since=10m` und Host-Debug-JSON verwenden. Vor dem Teilen Tokens, Passwörter und private Adressen entfernen.
