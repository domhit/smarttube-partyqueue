# MediaServer-Anbindung (4.7.11 / 0.4.8)

1. MediaServer auf CT108 im `--host-controlled`-Modus starten; `PQMS_API_TOKEN` im systemd-Environment setzen.
2. In PartyQueue **Host > MediaServer** URL und denselben API-Schlüssel speichern. `pqms` wird automatisch angeboten.
3. Playlist vor der neuen Party auswählen und `pqms` als einzigen Abspieler verwenden. HLS-URL in VLC/Browser: `http://MEDIASERVER:8090/live.m3u8`.
4. PartyQueue bleibt für Queue, Voting, Start und Skip maßgeblich; MediaServer verwaltet Download, SponsorBlock, Encoding, HLS und Cache.
5. Beim Beenden oder Ersetzen der Party wird `/api/flush` bestätigt, bevor PartyQueue die Party schließt/ersetzt. Fehlgeschlagene Flushs verhindern den Wechsel.

**Status:** `/api/admin/mediaserver/status` ist Host-authentifiziert; Cookie-Status/Check/Upload werden ebenfalls über Host weitergeleitet. MediaServer-Status enthält `current`, `requested`, `selected`, `pending_order`, `items` und Cachebelegung.

**Grenzen:** HLS-Clients laufen auf derselben Stream-Timeline, aber nicht frame-synchron. Cache-Limit ist softwareseitig beratend; CT108 verwendet ein separates 4-GiB-tmpfs. Wiederholte Video-IDs werden neu vorbereitet. Ein kurzzeitiger Fehler beim Order-Sync ist möglich und wird im Debug protokolliert.
