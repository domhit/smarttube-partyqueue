# Konfiguration

## PartyQueue (Docker)

`ADMIN_PASSWORD` vor dem Start setzen; `DATA_DIR=/app/data` und den persistenten Compose-Mount `./data:/app/data` beibehalten. YouTube API Key, Suchlimits, Queue-Regeln und SmartTube-Parameter werden unter **Host > Einstellungen** in SQLite verwaltet. Änderungen gelten zur Laufzeit.

## MediaServer

Unter **Host > MediaServer** `http://MEDIASERVER:8090` und den API-Schlüssel aus `/etc/partyqueue-media.env` eintragen. Alternativ initial `PQMS_URL` und `PQMS_API_TOKEN` als Umgebungsvariablen setzen. Der Schlüssel wird nicht in Statusantworten ausgegeben. Nur LAN; keine direkte Internetfreigabe von Port 8090.

Die Cookie-Anzeige, Prüfung und Uploadfunktion stehen im MediaServer-Tab bereit. Cookies verbleiben auf CT108; anonyme Downloads werden bevorzugt, Cookie-Fallback erfolgt nur bei Anmelde-/Altersproblemen.

## SmartTube

Unter **Host > TVs** pro Gerät ID, Host, REST-Port (typisch 8090), REST-Zugang und Aktivstatus eintragen. ADB benötigt `./adb:/root/.android` und ist nur Bootstrap/Fallback. SmartTube-Event-Token optional unter Einstellungen setzen; SmartTube sendet an `/api/smarttube/event` mit passender Geräte-ID.

Für HLS-Partys nur `pqms` verwenden und SmartTube-Multi-TV-Sync deaktivieren.
