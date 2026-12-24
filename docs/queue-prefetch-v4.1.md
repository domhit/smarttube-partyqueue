# Queue-Prefetch

## SmartTube

REST-Queue: `current -> next -> reserve`. Die aktuelle Video-ID wird nicht erneut eingefügt; `items[]`-Reihenfolge ist maßgeblich. Queue-Priorität: Admin-Priorität, Wünsche vor Grundplaylist, Votes (falls aktiviert), Position und ID. Bei einem natürlichen Titelende wartet die REST-Recovery bis zu 20 Sekunden.

## MediaServer

PartyQueue bereitet bis zu 20 unterschiedliche Kandidaten vor, priorisiert Wünsche und Admin-Umsortierungen und hält nach Möglichkeit zwei bereite Grundplaylist-Titel vor. `READY_PARTIAL` und `READY_FULL` gelten als startbereit. Eine kurze Playlist wird nicht künstlich mit Duplikaten aufgefüllt. Wiederholte Video-IDs werden nach Abschluss erneut vorbereitet. Der aktuelle Titel bleibt bei Queue-Umsortierungen unangetastet.
