# MediaServer opt-in integration (experimental)

PartyQueue Docker environment: `PQMS_URL=http://192.168.0.158:8090`, `PQMS_API_TOKEN` matching MediaServer, `PQMS_TARGET_TV` matching the PartyQueue target ID. MediaServer service must run with `--host-controlled` (and existing flags). Leave these unset for existing SmartTube operation.

PartyQueue sends /api/queue and /api/play for selected songs; /api/admin/skip sends /api/skip before advancing its database queue. MediaServer only plays host-requested IDs, and /api/skip rejects mismatched IDs. Polling detects PLAYED/FAILED.

**Experimental limitations:** single selected target TV; no automatic resync after a PartyQueue restart; queue prefetch is not yet connected; no frame-accurate client sync; playback state can drift if MediaServer restarts mid-song. Test on develop, not production.
