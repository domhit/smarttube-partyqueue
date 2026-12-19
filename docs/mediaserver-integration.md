# PartyQueue 4.6.0: Virtual MediaServer player (develop)

The virtual device `pqms` appears automatically when `PQMS_URL` and `PQMS_API_TOKEN` are configured in the running Docker container. Do not configure `PQMS_TARGET_TV`: it is no longer used. Select **PartyQueue MediaServer (HLS)** as the *only* device for a MediaServer party; disable SmartTube synchronization. SmartTube parties remain available with their existing devices.

MediaServer CT108 runs with `--host-controlled`. PartyQueue calls `/api/queue`, `/api/play`, and `/api/skip`; playback completion is polled from `/api/status`. The SmartTube REST monitor, idle fallback, and SmartTube events are not used for `pqms`. Up to two next titles are submitted for preparation. All VLC clients consume the same `http://192.168.0.158:8090/live.m3u8`.

## Deployment
1. Update both repositories on `develop`; build and deploy PartyQueue `develop` image in Portainer.
2. Set `PQMS_URL=http://192.168.0.158:8090`, `PQMS_API_TOKEN` matching `/etc/partyqueue-media.env`; remove `PQMS_TARGET_TV`.
3. Verify `/api/health` reports `4.6.0`, then create a new party with only `pqms`. Existing parties retain their selected TV until reconfigured.
4. Test playback and skip while monitoring `/api/status` on CT108.

## Limitations
MediaServer restart mid-song is not recovered automatically; repeated YouTube IDs may be considered already PLAYED by the current MediaServer cache; HLS clients are not frame-synchronized. No production rollout until end-to-end skip and transition tests succeed.

### v4.7.5
Host -> MediaServer displays a read-only status table refreshed every three seconds. Requires host login. PLAYED/SKIPPED/EVICTED items are submitted again when they reappear in the PartyQueue window.
