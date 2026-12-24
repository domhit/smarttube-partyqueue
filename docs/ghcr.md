# GitHub Container Registry

PartyQueue verwendet `ghcr.io/domhit/smarttube-partyqueue`. `develop` erzeugt Entwicklungsimages; Release-Tags `v4.7.11` erzeugen unter anderem `4.7.11` und den Git-Tag-Image-Tag. `docker-compose.ghcr.yml` referenziert den stabilen Versionstag `4.7.11`.

Vor dem Tag: CI (Python-/JS-Syntax, pytest, Docker-Build) prüfen. Anschließend `git tag -a v4.7.11 -m "PartyQueue 4.7.11 stable"` und `git push origin v4.7.11` im `main`-Branch. Der Workflow baut `linux/amd64` und `linux/arm64` und veröffentlicht Provenance/SBOM.

Nicht versehentlich `develop` als produktives Image einsetzen. GHCR-Zugriff/Package-Sichtbarkeit hängen von den Repository-Einstellungen ab.
