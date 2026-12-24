# Migration und Bestandsschutz

Für bestehende SmartTube-Geräte bleiben REST-Zugangsdaten, Event-Token und persistentes `./adb` relevant. Der frühere `/api/playback/progress`-Endpunkt ist deaktiviert (HTTP 410).

Für MediaServer-Partys ab 4.7.11 zusätzlich MediaServer 0.4.8 mit `--host-controlled` bereitstellen, URL/Token im Host konfigurieren, Playlist **vor** Party-Erstellung wählen. Vor Upgrades `data/partyqueue.db` und CT108-Konfiguration sichern. Keine automatische Migration zu einem neuen eigenständigen Repository; SmartTube und MediaServer können im bestehenden Projekt weiterbetrieben werden.
