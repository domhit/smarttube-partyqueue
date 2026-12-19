# Fehlerbehebung

## Health

```bash
curl http://127.0.0.1:8787/api/health
```

Erwartet: `{"ok":true,"version":"4.5.1"}`.

## REST API

Unter **Host -> TVs -> REST testen** prüfen. Standardport des PartyQueue-SmartTube-Forks ist `8090`. Bei Fehlern Host/IP, Port, Benutzer, Passwort und die in SmartTube aktivierte REST API kontrollieren.

## Queue-Prefetch

Relevante Diagnoseereignisse:
- `QUEUE_PREFETCHED`
- `QUEUE_ITEM_REMOVED`
- `QUEUE_WINDOW_READY`
- `QUEUE_PREFETCH_ERROR`

Normal ist `current -> next -> reserve`. `current` darf nicht erneut per Queue-Add eingefügt werden.

## SmartTube startet bei REST-Ausfall nicht

ADB dient nur als Bootstrap/Fallback. Prüfen:
- ADB-Debugging am TV
- ADB-Port und Host/IP
- persistentes `./adb:/root/.android`
- korrektes SmartTube-Paket (Standard dieses Entwicklungsstands: `org.smarttube.beta`)
- Ereignisse `SMARTTUBE_ADB_BOOTSTRAP`, `SMARTTUBE_ADB_VIDEO_START_OK`, `SMARTTUBE_REST_READY`

## Events

Wenn SmartTube Events aktiviert sind, PartyQueue-URL, Device-ID und gemeinsamen Event-Token prüfen. Die Device-ID muss exakt der PartyQueue-TV-ID entsprechen.

## Logs

```bash
docker compose logs --since=10m | grep PLAYBACK_DEBUG > playback-debug.log
```

Im Debug-Tab kann zusätzlich die Diagnose-JSON kopiert werden.


## Gerät aus Party entfernt oder deaktiviert

Ein nicht mehr freigegebenes Gerät wird aus Polling, Sync und Prefetch genommen. Erwartetes Diagnoseereignis: `DEVICE_MONITORING_STOPPED` mit `reason=not_allowed` oder `reason=disabled`. Ein deaktiviertes Gerät soll **keine** REST-Outage-/403-Schleife erzeugen.

## Langsamer natürlicher Titelwechsel

Nach `END_DETECTED` wartet PartyQueue bis zu 20 Sekunden auf den SmartTube-Übergang. Bleibt SmartTube auf dem beendeten Titel, erscheint `END_TRANSITION_REST_RECOVERY`; PartyQueue startet dann den bereits ausgewählten Folgetitel kontrolliert per REST.

### PartyQueue 4.7.6: SQLite startup

Startup configures WAL once, then runs the schema migration with a 10-second busy timeout. Logs include `SQLite WAL configured` and `SQLite schema migration finished` with elapsed seconds. If the container still hangs at `Waiting for application startup`, preserve the database, WAL and SHM files and collect logs; do not delete them. Back up `/volume1/docker/smarttube-partyqueue/data/` before upgrading.

### Recap export security

Recap and export downloads use the `X-Admin-Password` header. Passwords in URL query strings are rejected. Previously copied URLs containing credentials should be removed from browser history and proxy logs where feasible, and the admin password should be rotated.
