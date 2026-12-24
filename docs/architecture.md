# Architektur

Browser (Host/Gäste) kommunizieren mit PartyQueue (FastAPI, SQLite, WebSocket). PartyQueue ist die einzige Instanz für Partys, Wünsche, Votes, Queue-Reihenfolge, Titelwahl und Skip.

## MediaServer-Modus

`pqms` ist ein virtueller Abspieler, kein SmartTube-TV. PartyQueue schickt vorbereitbare Videos über `POST /api/queue`, Prioritäten über `PUT /api/queue/order`, Start über `POST /api/play`, Skip über `POST /api/skip` und liest `/api/status`. Bis zu 20 Queue-Kandidaten werden vorbereitet; mindestens zwei bereite Grundplaylist-Titel werden nach Möglichkeit reserviert. Der MediaServer führt Download und Encoding parallel mit je einem Worker aus und liefert eine gemeinsame HLS-Live-Playlist. Clients können unabhängig verbinden, sind aber nicht frame-synchron.

Beim Partyende/-wechsel fordert PartyQueue `POST /api/flush` an. Bei Fehler bleibt die Party unverändert. Die Wiedergabe- und VAAPI-Pipeline wird dadurch nicht umgestellt.

## SmartTube-Modus

REST ist primärer Steuer- und Statuspfad. PartyQueue pflegt `current -> next -> reserve`, optionale SmartTube-Events melden Start/Ende/Skip; ADB dient ausschließlich Bootstrap/Recovery. Multi-TV-Sync steuert Lead und Follower über REST. Dieser Pfad wird nicht für `pqms` verwendet.

## Persistenz

`./data` enthält SQLite und Banner, `./adb` die SmartTube-ADB-Schlüssel. MediaServer-Cache und YouTube-Cookies liegen getrennt auf CT108.
