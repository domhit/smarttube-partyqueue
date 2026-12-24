# SmartTube PartyQueue 4.7.11

Self-hosted Party-Jukebox mit FastAPI, SQLite, Host-/Gast-Weboberfläche, Playlists, Wünschen, Voting, Archiv und Recaps. Zwei Wiedergabewege bleiben verfügbar:

- **MediaServer (HLS):** virtueller Abspieler `pqms`, PartyQueue entscheidet über Reihenfolge, Start und Skip. MediaServer 0.4.8 lädt und encodiert mit yt-dlp/FFmpeg, liefert einen gemeinsamen HLS-Stream an VLC/Browser. Clients sind nicht bildgenau synchron.
- **SmartTube:** REST-first mit Queue-Prefetch, optionalen Events und ADB-Bootstrap; Multi-TV-Synchronisierung ist nur für SmartTube-Geräte vorgesehen.

## Schnellstart

1. `.env` anhand der vorhandenen Umgebung konfigurieren, mindestens `ADMIN_PASSWORD` und den YouTube-API-Schlüssel. Geheimnisse nicht committen.
2. `docker compose up -d --build` ausführen; Host unter `http://SERVER:8787/host`, Gäste unter `http://SERVER:8787/`.
3. Unter **Host > MediaServer** LAN-URL und API-Schlüssel des MediaServers hinterlegen. `pqms` erscheint dann als virtueller Abspieler.
4. Playlists lassen sich auch ohne aktive Party bearbeiten. Beim Erstellen einer Party zuerst die Grundplaylist auswählen.
5. Für eine HLS-Party `pqms` als einzigen Abspieler wählen und SmartTube-Sync deaktivieren. Stream: `http://MEDIASERVER:8090/live.m3u8`.

## Party-Lebenszyklus

Beim Beenden oder Ersetzen einer Party fordert PartyQueue den authentifizierten `/api/flush` des MediaServers an und wartet auf dessen Bestätigung. Dieser stoppt Wiedergabe, Downloads und Encodings und leert den Session-Cache. Bei fehlgeschlagenem Flush wird der Partywechsel abgelehnt. Cookies und Konfiguration bleiben erhalten. Ein fehlgeschlagener `/api/play` hinterlässt keinen laufenden Queue-Eintrag.

## Getesteter Stand

4.7.11 / 0.4.8: Partywechsel, Flush während Download/Encoding, Playlist-Auswahl und automatische Titelwechsel wurden auf der Nutzerhardware getestet; anschließend 12 Stunden unbeaufsichtigter bzw. wechselnder Mehrclient-Betrieb mit bis zu vier Clients. Einzelne temporäre Order-Sync-Netzwerkfehler wurden beobachtet, ohne Wiedergabestillstand. Kein Nachweis bildgenauer Client-Synchronität.

## Entwicklung und Betrieb

- `main`: stabiler Release, `develop`: Entwicklung. Tests: `python -m pytest -q`, `python -m py_compile app/*.py`, `node --check app/static/host.js`.
- Datenbank/Banner unter `./data`, SmartTube-ADB-Schlüssel unter `./adb` persistent sichern.
- Details: [Architektur](docs/architecture.md), [Konfiguration](docs/configuration.md), [MediaServer-Anbindung](docs/mediaserver-integration.md), [Fehlerbehebung](docs/troubleshooting.md), [Container-Images](docs/ghcr.md).
- Der bestehende SmartTube-Pfad bleibt absichtlich erhalten; eine unabhängige PartyQueue-Neuimplementierung ist ein separates Zukunftsprojekt.
