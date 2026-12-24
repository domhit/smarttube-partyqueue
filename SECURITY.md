# Sicherheit

## Unterstützter Stand

Aktueller stabiler Release: **4.7.11**. Ältere 4.x-Versionen sind historische Stände; Sicherheitskorrekturen sind nicht garantiert.

## Betrieb

- `ADMIN_PASSWORD` setzen, Host nicht ungeschützt öffentlich anbieten.
- YouTube-API-Schlüssel, SmartTube-REST-Zugänge, Event-Token und MediaServer-API-Token geheim halten.
- Datenbank und `./adb` sichern; Secrets nicht in Git oder Diagnoseexporte aufnehmen.
- MediaServer-HLS/Status sind im LAN lesbar; bei externem Zugriff Reverse Proxy mit TLS, Authentifizierung und Zugriffsbeschränkung verwenden.

Sicherheitslücken privat an den Maintainer melden, vorzugsweise über GitHub Private Vulnerability Reporting, falls aktiviert.
