# RYSEN DMRMaster+ Changelog

## Unreleased

- Fixed a MASTER reconnect race that could drop newly selected talkgroups on the next OPTIONS check. Configured static talkgroups stay linked across slot reuse.
- OpenBridge now processes a backlog of DMR voice frames four at a time per socket, giving other ready links and timers a turn between batches. Remaining packets stay queued in order.
- YSF peers now pace DMR and DN audio on fixed 60 ms and 100 ms clocks. Timer delays no longer accumulate throughout an over, and normal unkey drains speech at playback speed before the terminator. Queues retain at most 300 ms of audio. A flipped DN padding bit no longer discards all five voice words.
- YSF peers briefly wait for late DMR audio before padding a partial DN frame. Both directions handle closely spaced duplicates and adjacent packet swaps. A delayed playout tick no longer starts the same active YSF call twice when the local stream claim expires.
- Fixed intermittent missing DMR call ends on both the conference bridge and the master. Voice burst C and a terminator both have a low nibble of 2. Only a data-sync terminator closes the slot, so a real end immediately after C now reaches linked systems and dashboards. This affects native DMR as well as YSF and NXDN calls.
- YSF and NXDN peers send a DMR voice terminator when the reflector unkeys. A DN FICH terminator closes the call the way YSF2DMR does, including when the YSFD end bit is clear. An NXDN end flag closes the matching call even when the payload is not voice, and a first frame that is already the end still bridges its audio. Silence sends the terminator after 0.7s, while the HBP stream claim still belongs to that call. A leftover one or two AMBE words are dropped instead of being played as a chirp after that gap.

## Version 1.6.6 (2026-11-18)

Stop audio on a static talkgroup as soon as that peer replaces it.

Released on **`master`** — `shaymez/rysen:1.6.6` and `:latest`.

- Replacing a static, such as `TS2_1=2350` with `TS2_1=23516`, mutes the removed talkgroup for that peer on the next voice frame, including audio already in progress.
- The peer's stale dynamic membership and subscriber route for the removed talkgroup are cleared, so the old talkgroup cannot be reactivated later by that route.
- Another peer that still owns the talkgroup keeps it. Keying the removed talkgroup again hears it immediately.
- A talkgroup the peer keyed on that slot, while a different static was selected, stops when the static is replaced. Another peer that still has it keeps hearing it.
- Group parrot on TG 9990 routes the echo back when a hotspot subscribes to 9990 before it transmits.

## Version 1.6.5 (2026-11-18)

RapidStatic: immediate, efficient static-talkgroup replacement.

Released on **`master`** — `shaymez/rysen:1.6.5` and `:latest`.

### Immediate static routing

- Hotspot RPTO, selfcare, control, disconnect, and timer changes now reconcile
  static talkgroups synchronously. Replacing `TS1_1=2350` with
  `TS1_1=23516` removes 2350 and activates 23516 before the OPTIONS update
  returns, without waiting for the periodic options timer.
- A replaced static can route the next call immediately. A bounded, one-shot
  hangtime bypass applies only to the newly routed static and never preempts
  an active call.
- Shared MASTER slots retain statics still owned by another peer. Peer
  disconnect and control kick remove only the departed peer's unique statics,
  and per-peer `TIMER` / `RelinkTime` changes take effect immediately.

### Static bridge efficiency

- Static bridges are built lazily instead of preallocating a leg for every
  master. Legs are added on demand, duplicate system/slot legs are collapsed,
  and idle lazy legs and cold removed statics are pruned safely.
- `BRIDGE_IDX` now has a reverse ownership index, allowing one changed bridge
  to update its routing keys without scanning the global index. Routing keeps
  the existing guarded miss recovery.
- Bursts of topology changes coalesce monitor snapshots, reducing redundant
  reporting work while preserving the existing dashboard protocol.

## Version 1.6.4 (2026-11-02)

Per-peer sticky last-TG, persisted across Pi-Star reconnect.

Released on **`master`** — `shaymez/rysen:1.6.4` and `:latest`.

### Sticky talkgroups

- Per-peer UA membership no longer expires or mutes after RelinkTime when
  sticky applies (system `STICKY_TG` or `STICKY=1`, and no TS1/TS2 statics).
- Statics still disable sticky, so UA TGs time out and statics come back.
- Sticky is decided from this hotspot's OPTIONS plus cfg defaults, not the
  live union of every peer's statics on a shared MASTER.
- TG 4000 (private or group call) clears per-peer UA membership, SUB_MAP,
  reconnect restore state, and remembered last-TG. Service destinations never
  become a hotspot's sticky TG, so timer/OPTIONS rebuilds cannot bring the
  disconnected TG back; the next ordinary TG PTT starts a new sticky park.
- OPTIONS that add statics or `STICKY=0` start RelinkTime on open sticky
  memberships instead of leaving them immortal. RPTO/selfcare apply that
  immediately (not only on the 26s options timer). RelinkTime follows the
  hotspot `TIMER=` / `RelinkTime=` when set. SUB_MAP rows without a peer
  id no longer keep a shared-MASTER bridge sticky. Control API static add/
  remove expires open sticky UA rows immediately. PTT membership uses the
  same per-hotspot timer. Cfg default statics are read even before the
  options snapshot exists.
- CONFIG_SND now includes per-peer `UA` (slot, TG, expiry) so RYSEN-MONITOR
  can show that hotspot's last unique TG and `Sticky` instead of painting
  the shared MASTER bridge onto every peer.
- Last sticky TG is kept by hotspot ID across reconnects (Pi-Star auto-update
  / generator-slot move), like Brandmeister auto-static and TGIF park.
  Restore runs on WAITING_CONFIG → YES, then on OPTIONS until sticky is
  enabled (`STICKY=1` or system `STICKY_TG`) and restore succeeds or is
  known not to apply (not on later RPTO or drop-dynamic). Partial OPTIONS
  without `STICKY=` and PTT before the first `STICKY=1` OPTIONS do not
  wipe last-TG persist. 4000,
  selfcare `DISC=1`, statics, and `STICKY=0` still clear it. The timer loop
  keeps a restored UA bridge up from per-peer membership even before the
  next PTT, including OPTIONS-only sticky. Turning sticky back on (statics
  removed / `STICKY=1`) restores last-TG if still pending, holds only that
  TG per slot, and clears RelinkTime on those rows.
- SINGLE_MODE no longer knocks always-on static (`TO_TYPE=OFF`) or parked
  sticky UA bridges offline at the end of a different talkgroup. The timer
  loop turns those sticky legs back on if they were already down.
  `DEFAULT_UA_TIMER` / RelinkTime changes now update live ON/OFF bridge
  `TIMEOUT` values without rebuilding GEN_STAT.

### OPTIONS apply

- RPTO/selfcare OPTIONS apply uses the live `python bridge_master.py`
  process (`__main__`), not the import twin that has no `CONFIG`. Missing
  runtime globals are copied onto that twin so apply cannot `NameError`.
  A later DISC selfcare save failure does not write `DISC=1` back onto
  the peer after apply already stripped it.

## Version 1.6.3 (2026-10-31)

Talker Alias on bridged voice.

Released on **`master`** — `shaymez/rysen:1.6.3` and `:latest`.

### Talker Alias

- A bridged over, and a call repeated to other peers on the same master,
  carries the transmitting subscriber's callsign in the embedded link
  control. The first superframe stays group or unit voice LC so late entry
  still learns the talkgroup; alias blocks follow. Receiving radios,
  MMDVMHost, Hytera, and IPSC see that alias. A callsign from the subscriber
  list is used until the radio sends its own. Same-master repeat leaves
  voice superframes unchanged and rewrites only the alias superframes.
- Homebrew `DMRA` is learned from a logged-in peer. Current MMDVMHost sends
  the 15-byte form (radio id, no repeater id); the hotspot proxy routes
  that by the logged-in socket. The 19-byte form still carries the repeater
  id. The radio's alias replaces the database callsign for that DMR ID.
- `ALIAS: False` on a `MASTER`, `HYTERA`, or `IPSC` stanza stops talker
  alias for that master. Omitted follows `[GLOBAL] TALKER_ALIAS`. A
  hotspot's own `ALIAS=` still overrides its master. OpenBridge is
  unchanged.
- `ALIAS=0` or `ALIAS=1` in a hotspot or repeater OPTIONS string turns
  talker alias off or on for that destination. MMDVM peers use their own
  RPTO string. Hytera and IPSC use the repeater's system OPTIONS. Omitted
  follows `[GLOBAL] TALKER_ALIAS`. A radio that cannot display an alias
  keeps talkgroup LC and still receives the over.
- `[GLOBAL] TALKER_ALIAS` defaults to on. Set it `False` to leave embedded
  signalling as talkgroup LC only. Existing configs pick up the default
  without an edit. The running process re-reads that flag on the options
  timer and when subscriber aliases reload, so the change does not wait
  for a restart.
- A repeated voice header for the same over does not restart the alias
  cadence. Voice that arrives before the header is repeated unchanged.
  A repeat schedule with no terminator is dropped after a few seconds of
  silence.
- A dial-a-TG prompt starts a fresh alias schedule. An incomplete embedded
  superframe is discarded when the next one begins, so a torn burst is not
  learned as the callsign. Hytera forwards the bridged DMR burst, which
  already carries that alias.

## Version 1.6.2 (2026-10-27)

HR1065 native HMTP support, RD625 field validation, and Hytera downlink
pacing under jitter.

Released on **`master`** — `shaymez/rysen:1.6.2` and `:latest`.

### Native Hytera

- RD625 firmware `A8.05.07.001` is field-validated. Repeater 262326
  (DO1KBL) registered on Europe, completed RDAC, and passed group voice
  both ways on TG 91 TS1 with subscriber 2623266 at about 16.7 packets/s
  and 0% loss. It uses the same 72-byte path as the RD985. See
  [doc/hytera.md](doc/hytera.md).
- An isolated Hytera address may register, but its DMR voice is not
  forwarded in either direction. `ISOLATE_IPS` in the Hytera proxy config.
- HR1065 direct support unwraps captured 76-byte `HMTP` and 86-byte
  `HMTPP2P1` P2P media into the existing 72-byte Hytera translator, and
  returns media in the plain `HMTP` envelope to the learned endpoint.
  Europe field testing of firmware `A3.0.20.010` / radio data
  `D3.2.01.002` on 27 Oct 2026 confirmed bidirectional TG91 group voice,
  private voice and SMS over LTE. RDAC-less units require a direct stanza
  with `HYTERA_REPEATER_ID`, `HMTP_MODE: True`, and `RDAC_DISCOVERY: False`.
- A transient outbound queue overflow now drops only the frames above the
  eight-frame ceiling. The field-test capture showed that the previous
  drop-to-three policy manufactured six-burst audio holes from each overflow.

## Version 1.6.1 (2026-10-23)

Hytera production release, native YSF/NXDN peer legs, parrot hardening, and
fleet unit-routing fixes.

Released on **`master`** — `shaymez/rysen:1.6.1` and `:latest`.

### Native Hytera

- **Feature-complete in 1.6.1** (October 2026). Native Hytera IP Multi-site
  Connect on RD985 is production-ready: voice, SMS, parrot, selfcare,
  proxy, live RSSI, and OpenBridge interconnect. Further Hytera work is
  maintenance only; see [doc/hytera.md](doc/hytera.md) limits and out-of-scope.
- Private SMS both ways on 1/2-rate (`3333`/`4444`/`5555`). MD380 ↔ hotspot
  including confirmed read, same-repeater MD380 ↔ Anytone on the same slot,
  and Anytone H-SMS ↔ Z3DMR beta (2345875 ↔ 2348831) on one master and
  across UK and Europe. Later wakeups stay SMS when they cross OpenBridge.
  Split CSBK/header streams no longer drop the preamble. Same-repeater
  texts are hairpinned; the RD985 does not repeat unit SMS itself.
- Group SMS stays off voice and fans out on the talkgroup, including
  Homebrew `vcsbk` CSBKs.
- PD685G radio 3/4-rate `6666` in and out. PD685G ↔ Z3DMR beta both ways on
  GB7NR and UK (2348831 ↔ 2345875) field-validated with Z3DMR 1.9.9
  (20261023); RYSEN passes Hytera confirmed SAP 3 / 3/4-rate unchanged.
  Anytone H-SMS is still 1/2-rate only.
- Anytone GPS to D-APRS `9059` reached APRS-IS.
- Unknown non-72-byte media is dumped to `CAPTURE_FILE`. 103-byte packets
  stay rejected.
- Selfcare keeps a Hytera repeater **Online** after the hotspot proxy starts
  (`touch_hytera_seen` on RDAC poll) instead of waiting for a fresh
  registration.
- Hytera downlink pacing on a fixed 60 ms grid with minimum burst spacing,
  180 ms startup buffer, 50 ms catch-up while buffered, and one-shot shed
  only above 480 ms. Stops steady voice drops under normal OpenBridge
  jitter; occasional holes remain on reactor stalls. GB7NR on busy static
  TG 326 field-validated (~20 min capture). ChatterBox 2350 on RD985 stays
  usable. OpenBridge stream-ID changes no longer dump the queue. TRACE
  does not hex-dump voice. DEBUG no longer logs every idle bridge.

### YSFPEER

- A talkgroup can reach a YSF room as a native `YSFPEER` without MMDVM_CM.
  Each over opens with a header and closes with a terminator and the end
  bit, stamped like an XLX leg (slot 2, TG 9), so a pYSF reflector carries
  the voice. Callsign bytes are whitened before the DCH CRC. The bridge
  radio identifies as `SYSTEMX`.
- A DN call stays up when another YSF mode ends. The reflector is looked
  up again after a disconnect. A DMR unkey that arrives after the YSF over
  has already closed is ignored.
- The first reflector poll ack stamps `YSFPEER CONNECTED` (RYMon was
  crashing because `CONNECTION` was YES while `CONNECTED` stayed None).
  Login is logged with the reflector address, the same way a Homebrew
  peer is.

### NXDNPEER

- A talkgroup can reach an NXDN room as a native `NXDNPEER` without a
  separate gateway. Talkers map DMR and NXDN IDs by callsign from RadioID
  `nxdn.csv` plus `subscriber_ids.json`, the same join YSF already uses.
  Stanza `NXDN_ID` is the fallback (sample `1272` / M0JKT). A callsign with
  two DMR IDs uses the lower one. Voice is paced on a fixed 80 ms NXDN /
  60 ms DMR clock, with two frames buffered before the first voice frame.

### Parrot 9990

- Group 9990 goes straight to parrot, the same bypass private 9990 already
  had, so playback sees the terminator instead of dying on hangtime.
  Linked Systems still reports PARROT START/END.
- A long parrot over survives the hotspot minting a new stream about every
  10 seconds. A late VTERM from the previous stream ID is ignored, and a
  lone terminator after the over has finished is not treated as a new
  kerchunk.

### Unit routing and aliases

- Transit unit voice follows the same home evidence as a locally originated
  call. A subscriber that is only logged in on a mid-path master is no
  longer stolen from the hub or learned home, which was dropping one
  direction of NZ ↔ England private calls when the callee also had a
  hotspot on Apollo.
- Fleet `server_ids` loading accepts the hub CSV (comment line, commas,
  BOM) as well as the older TSV copy. A failed reload keeps the last good
  registry. An empty registry logs instead of silently disabling topology
  health reports. Alias reloads apply the new dictionaries, including
  `_SERVER_IDS`.
- A hub "no healthy fleet route" is a lookup failure, not an absent radio.
  Dropping a private call that already reported START also reports END so
  the dashboard does not stick in TX.
- A failed or empty subscriber/peer/TGID reload no longer wipes in-memory
  registration maps, so `ALLOW_UNREG_ID: False` stays enforced after a bad
  second read at startup. The periodic alias loop defers its first run
  until after `STALE_TIME`.

## Version 1.6.0 (2026-10-06)

Released on **`master`** — `shaymez/rysen:1.6.0` and `:latest`.

### Topology-aware unit routing

- Global unit voice remains opt-in through the existing
  `UNIT_SUB_MAP_URL` / token-file configuration. Local-only installations do
  no topology HTTP and never relay private voice over OpenBridge.
- Participating masters publish immediate, then bounded-jitter health
  snapshots for configured proto-v5 enhanced-OBP fleet links. Fleet membership
  comes from the downloaded server registry; credentials and passphrases are
  never included.
- Hub routes are validated for home, immediate next hop, simple path, topology
  version and expiry. Transit uses one healthy next hop, never ingress, with no
  flood or third-party fallback and a bounded retry buffer.
- DMRE v5 origin server/repeater and hop metadata survive transit. Local
  placement is attempted first, while inbound/transit calls do not emit local
  caller hears. Unit data, SMS and GPS are unchanged.
- Unit-call monitor telemetry keeps the existing `UNIT VOICE,START|END`
  caller events and CSV positions, and adds `TO START|END` for the exact local
  callee system/peer/slot plus `VIA START|END` for inbound and outbound fleet
  OpenBridge legs. Stream IDs are retained; each leg is emitted once and stale
  terminators cannot create duplicate events.
- A master whose local server ID disagrees with the fleet registry cannot
  publish topology. Scotland therefore remains local-only until its current
  `2355` identity is reconciled with registry ID `2354` and it has a reciprocal
  link to a participating fleet master; its CQ-UK link is never transit.

### OpenBridge stream ownership

- Unfinished OpenBridge streams no longer open a new CALL START when `LAST` ages past 360ms. That restart was re-claiming 2350 across the mesh after jitter or reactor lag.
- Owner election now uses a 1s claim window and refreshes `LAST` before the vote. Empty `fi` continues the existing over instead of treating every master as a new owner.
- A looped first packet on a second OBP yields before CALL START.
- IPSC and Hytera default `SINGLE_MODE` to False. Dual statics stay
  subscribed; hangtime still serialises the RF slot. Homebrew MASTER
  hotspots stay last-TG-wins.

### Native Hytera

Capture-derived native Hytera IP Multi-site Connect support is field-validated
on RD985 repeaters running `A9.02.03.009` and `A8.00.09.001`.

- Three-port P2P/DMR/RDAC registration, service redirects, keepalives, identity
  discovery and read-only repeater metadata.
- Capture-validated 72-byte group/private voice translation in both directions,
  with correct TS1/TS2 source and talkgroup display.
- Outbound DMR Voice A-F phase aligned to the IPSC2 downlink
  (`7777`–`CCCC`), including the `EEEE1111` Voice E envelope, captured packet
  types and terminator fields.
- Delayed static admission preserves the original Voice LC Header instead of
  beginning with a headerless fallback.
- Mid-stream group join (late entry) is field-validated on active TG `67498`:
  immediate RF audio after de-key and stable source/TG identity.
- TG `9990` group and private/unit parrot both return clear audio at normal
  speed. PARROT playback no longer traverses the generic unit relay a second
  time.
- NAT-aware multi-repeater `hytera_proxy.py` with byte-transparent media
  forwarding and clean session replacement after a repeater power cycle.
- Regression suite covers capture fixtures, burst phase, identity, pacing,
  late-entry sequence continuity, proxy lifecycle and parrot routing.
- Live RSSI is appended to `GROUP VOICE,START` and updated at most once per
  second while the raw Homebrew byte changes. Direct Homebrew and enhanced
  OpenBridge v4/v5 already carry that byte. A Hytera repeater does not put
  the level in the voice frame; RYSEN keeps the RDAC session open, waits for
  the call-state event, then polls and copies the latest slot sample into
  DMRD byte 54. Classic OpenBridge and Motorola IPSC are unchanged.
- A8 firmware is field-validated. An RD985 running `A8.00.09.001` registered
  beside an A9 repeater and passed voice.

See [doc/hytera.md](doc/hytera.md) for operator setup and supported behaviour.

---

## Version 1.5.4 (2026-09-22)

Idle reactor, STAT OpenBridge hairpin, and FreeSTAR hub device control.

Released on **`master`** — `shaymez/rysen:1.5.4` and `:latest`.

Reactor stall (USA): idle 26s `options_config` no longer blocks Homebrew RPTPING / voice for ~2.5–3.2s.

- Dirty-gate actually idles: `get('_OPTIONS_DIRTY')` then set False after starting a parse; RPTO / disconnect / selfcare still `mark_options_dirty`.
- `DEFAULT_UA_TIMER` changes no longer `remove_bridge_system` + full `BRIDGE_IDX` rebuild (~34 rebuilds/tick of 16k keys on USA).
- `STICKY` / `LINK_IPSC` INFO only when the value actually changes.
- Empty generator slots no longer restore default OPTIONS / `_reset` on every `PING_TIME`. That loop re-armed dirty and rebuilt `BRIDGE_IDX` ~40 times per 26s after the first fix. `_reset` now parses defaults in the same tick with one index rebuild.
- Alias JSON `try_download` now uses a 10s `urlopen` timeout so a hung download cannot pin a thread-pool worker. `rule_timer_loop` only pokes the monitor when a leg actually changes, and OFF-timer waiting logs at debug (same as ON-timer).
- STAT/OpenBridge hairpin: outbound OBP stubs are `_originated`, inbound copies with this server's ID are dropped, and MAX HOPS of our own SRC no longer BCSQ. Stops a key-up on a network TG (e.g. 67498) bouncing Apollo↔EU to hop 11 and stomping HosePipe.
- PARROT (PEER) group echo no longer `KeyError`s on missing `DEFAULT_UA_TIMER`. UA membership is recorded only on MASTER/IPSC stanzas, not parrot TG 9990.

FreeSTAR hub device control on `:8765` (needs matching `freestar-api-v2` device API).

- Owner endpoints are isolated under `/device/*`; root actions remain operator-only. `GET /device/peer/{radio_id}` returns connected state, per-radio statics, and active RF/dial dynamics. Exact ID wins; ESSID 01-99 falls back to the 7-digit ID.
- `POST/DELETE /device/static-talkgroup` updates only that peer's OPTIONS / `Clients` (`TS1=`/`TS2=`). Slot 0 is simplex (TS2). Live MASTER statics are the union of cfg defaults and connected peer OPTIONS. Removal cannot take down a cfg default or another peer's static, and offline peers do not keep a static live.
- `POST /device/drop-dynamic` and `/device/disconnect` clear only that hotspot's RF/dial links and mute that radio's RX of those TGs. The shared MASTER leg stays up if another radio still has the talkgroup. Disconnect additionally queues one-shot `DISC=1`; neither action logs the HBP session out. `POST /device/drop-call` mutes this radio for the current over (`stream_id`) whether it is talking or only listening; the next over after VTERM is forwarded again.
- Ops `POST/DELETE /talkgroup` is deliberately stanza-wide: POST raises the shared MASTER UA leg (plus the stanza-configured IPSC link) and DELETE force-drops those UA legs without muting static OPTIONS legs. It no longer invents per-radio ops membership in `SUB_MAP`; audio cannot be private inside a shared MASTER stanza.
- Ops `/kick` sends `MSTCL` and removes one session. `/ban` persists a 7-digit Radio-ID/ESSID-family ban (1–86400 seconds), kicks every matching session, and rejects reconnects; `/unban` works while the radio is offline. Ban state defaults to `/etc/rysen/freestar-control-bans.json`.
- Peer timeout, logout, and reconfiguration cleanup is peer-scoped. It no longer clears every hotspot's reflectors or `SUB_MAP` rows. Dial-reflector single-mode replacement is likewise scoped to the linking peer.
- DIAL=9 sanitization rewrites each connected peer's own OPTIONS rather than copying the MASTER stanza onto every `Clients` row.
- Legacy/API-free HBP control remains supported: a sole hotspot's RPTO policy (`RelinkTime`/`TIMER`, `StartRef`/`DIAL`, `SINGLE`, voice/ident and language) overlays the cfg defaults, while shared MASTER stanzas keep cfg-wide policy instead of accepting an unsafe last-writer. Standard `TS1`/`TS2` and DMR+ `TS1_1`…`TS2_9` statics are activated from the per-peer union even when the stanza did not already have an `OPTIONS` key.
- IPSC voice fanout now applies the same per-destination drop-call and drop-dynamic filters as HBP fanout; an owner action no longer mutes unrelated IPSC peers.
- Alias reload scheduling now uses the configured `STALE_DAYS` interval once, rather than converting the already-parsed seconds a second time.

## Version 1.5.3 (2026-08-07)

Built-in version traceability — no operator config required.

Released on **`master`** — `shaymez/rysen:1.5.3` and `:latest`.

### Traceability (always on)

- **`rysen_version.py`** — single source from `version.txt`; startup log, `--version`, Docker OCI label
- **HBP `PACKAGE_ID`** — stock values advertise `RYSEN-x.y.z` on the wire
- **Report socket `SERVER_INFO_SND`** — live version to RYSEN-MONITOR dashboard footer
- **`User-Agent: RYSEN/x`** on alias JSON downloads
- **`.rysen_version`** in log dir for host status page (`/status/index.php`)
- Optional anonymous **`api.freestar.network/v1/rysen/ping.php`** (silent fail)

### Fixes

- **`try_download` `Request` import** — fixed startup crash when fetching alias files (1.5.3 image)

### Companion updates

- **RYSEN-MONITOR** — live `Ver x.y.z` in footer via websocket; wwservers RYSEN column
- **System-X-Installer** — broadcaster `rysen_version` POST; verified-server CSV column 8

---

## Version 1.5.2 (2026-08-05)

Scale and audio stability release. Field-tested on Freestar SYSTEM-X UK / USA / Europe under busy OBP load (BRIDGE_IDX held ~9–14k keys; reactor lag stayed under 1s; zero HBP rate-drops during hammer tests on TG 116 / 2350).

Released on **`master`** — rebuild/push `shaymez/rysen:latest` (and satellite proxies as needed).

### Performance and scaling

- **STAT bridge trimmer** — prune idle UA ON legs on GEN_STAT bridges; expire cold stat bridges; bump STAT activity on OBP call-start (not per frame)
- **Slim BRIDGE_SND reports** — omit idle ON legs from monitor pickles to cut reactor stalls
- **Index / UA hot-path** — lazy STAT, throttle index rebuilds, skip BRIDGE_SND on already-active UA key-up
- **Soft-client stretch** — gate OBP activate and stabilize SC proxy sessions under load

### Audio and routing reliability

- **OBP LoopControl** — do not hard-drop when `fi is empty`; treat as owner and continue routing; harden empty-fi stubs and packet counters
- **OBP / HBP generation** — mirrored owner election, duplicate fanout guards, stream generation boundaries and pacing
- **Endpoint audio** — ordering and reactor pacing across HBP / OBP / IPSC paths; preserve HBP ownership across short jitter gaps
- **Hotspot dekey echo** — `send_peers()` suppresses delivery back to the originating peer / RF source so OBP round-trips cannot play a post-PTT “parrot” tail
- **Orphan RPTPING (hotfix)** — hotspot proxy / HBP stay silent on unknown `RPTPING` (no synthesized `MSTNAK`/`MSTCL`) so IPSC2-style reconnects are not knocked offline mid-session

### Tests and docs

- Regression coverage for STAT trimmer, upstream audio guards, soft-client audio, OBP stubs, orphan RPTPING
- Deployment / endpoint audio safeguard notes

### Ops notes

- TG **4000** remains disconnect (dial service code); BRIDGE_IDX miss on that TG is expected full-scan fallback, not a routing failure
- Enhanced OBP peers should use `PROTO_VER: 5` (DMRE v4–5); invalid version bytes are discarded

See [doc/features.md](doc/features.md) and [doc/architecture.md](doc/architecture.md).

---

## Version 1.5.1 (2026-07-24)

Selfcare reliability rewrite, parrot 9990 private echo, documentation overhaul.

### Bug fixes

- **IPSC selfcare reconnect** — `mark_ipsc_options_pending()` re-queues stored MariaDB options on register
- **DISC=1 one-shot** — strip and persist stripped OPTIONS after apply (IPSC/hotspot poll, HBP RPTO)
- **Hotspot ping-timeout** — fix empty-peer OPTIONS reset; clear default/dynamic reflectors + SUB_MAP
- **Stale dial reflectors** — clear TO_TYPE OFF `#` defaults on slot reuse / disconnect
- **Parrot TG 9990** — group or private call in → private echo out; never OBP / dial-a-tg TG 9; slim MASTER fanout

### Documentation and maintenance

- Selfcare docs: poll intervals, DISC persist, IPSC vs hotspot apply paths
- Full doc overhaul: features, architecture, options, selfcare guides
- Remove legacy install artifacts (hdstack, systemd-scripts, obsolete docker-configs)
- Move ops scripts to `scripts/`; update credits for Shane Daley M0VUB (ShaYmez)

See [doc/selfcare.md](doc/selfcare.md) and [doc/options.md](doc/options.md).

---

## Version 1.5.0 (2026-06-30)

Major release: Motorola IP Site Connect for SystemX — group voice, selfcare, monitor integration, and private/unit voice (Phase 3). Field-tested on SYSTEM-XTEST (GB7NR). Companion dashboard: [RYSEN-MONITOR](https://github.com/ShaYmez/RYSEN-MONITOR) **v1.5.0**.

Released on **`master`** — `shaymez/rysen:latest` and satellite proxy images are published on push.

See [doc/ipsc-roadmap.md](doc/ipsc-roadmap.md) for post-1.5.0 phases. Feature reference: [doc/ipsc.md](doc/ipsc.md).

### New Features

**IPSC master (`MODE: IPSC`)**
- Registration, keepalives, peer list, de-register with optional HMAC auth
- `ipsc_proxy.py` — CPS Master UDP **56002** front-end to `IPSC-0`…`N` backends
- Inbound GROUP_VOICE → standard `dmrd_received()` bridge routing
- Outbound DMRD → Motorola extended GROUP_VOICE (54/52-byte packets, RTP + embedded LC)
- 60 ms jitter-buffered outbound voice delivery (ipsc2hbp model)
- `learn_peer_header()` — echo repeater call-control bytes on outbound
- Bridge parity: `augment_bridges_for_masters()`, UA/stat bridges include IPSC slots
- Linked IPSC UA activation via `OPTIONS: IPSC=` / `LINK_IPSC=` (per-connection isolation; no blanket peer wake)
- IPSC peer monitor fields: `peer_ids.json` callsign alias + protocol metadata from registration ([node-dmr-lib](https://github.com/rick51231/node-dmr-lib) layout)
- HBP-shaped `PEERS` records + lifecycle `send_config()` for FDMR-Monitor / RYSEN-MONITOR

**IPSC repeater selfcare**
- `[SELF SERVICE]` — MariaDB `Clients` table (`mode = 0`) upsert on register, logout on de-register
- `ipsc_selfcare_poll()` — apply `TS1_STATIC` / `TS2_STATIC` from dashboard when `modified = 1`
- Re-register re-applies stored options (`modified` set when options non-empty)
- Hotspot proxy poll excludes IPSC rows (`proxy_db.py`: `mode > 0` only)

**IPSC private / unit voice (`PRIVATE_VOICE 0x81`) — Phase 3, included in 1.5.0**
- Inbound `0x81` → unit DMRD (`byte 15 |= 0x40`) → existing `dmrd_received()` path
- Outbound unit DMRD → `0x81` on **TS1 and TS2** with shared jitter-buffer delivery
- `ipsc_send_system()` no longer drops unit calls
- `_forward_unit_voice()` hook for cross-system private voice (routing policy — unit-to-unit in Phase 4)

**IPSC dial-a-tg reflector (field-tested GB7NR / SYSTEM-XTEST, 2026-06)**
- Private-call announcements on IPSC: PRIVATE_VOICE reply **as called ID** (5000, 4000, link TG)
- VTERM + 1s delay; monotonic call_seq / RTP seq; RelinkTime / `DEFAULT_UA_TIMER` timeout
- Timeout disconnect voice via private prompt (not GROUP TG 9)
- Hotspot reflector path unchanged (`sendSpeech` on TG 9)

**IPSC / HBP parity polish**
- GLOBAL + system ACL on IPSC inbound; peer cleanup on IPSC timeout
- Unit-data routing includes IPSC peers; reflector timer reset on linked-TG activity
- `sendVoicePacket()` uses correct system reference (HBP reflector speech fix)

### Configuration

- `[IPSC]` stanza in `rysen.cfg` / `IPSC-SAMPLE.cfg` (`IPSC_MASTER_ID`, `AUTH_KEY`, `GENERATOR`, etc.)
- `[SELF SERVICE]` for MariaDB selfcare DB (optional; requires RYSEN-MONITOR stack)
- Docker compose: `ipsc-proxy` service on port 56002
- Install path: Docker Hub `shaymez/rysen:latest` — [doc/install.md](doc/install.md)

### Tests

- `tests/test_ipsc_phase1.py`, `test_ipsc_outbound.py`, `test_ipsc_proxy.py`, `test_ipsc_bridge.py`, `test_ipsc_peers.py`, `test_ipsc_selfcare.py`, `test_static_tg_bridges.py`, `test_ipsc_private_voice.py`

### Planned after 1.5.0

- **Phase 4:** Unit-to-unit private voice — local delivery followed on `master`; the optional fleet hop shipped in **1.6.0**. See [doc/ipsc-roadmap.md](doc/ipsc-roadmap.md).
- **Phase 5:** `GROUP_DATA` / `PRIVATE_DATA` — SMS, GPS, UDT (still deferred)
- Phase 6+: TMS, LRRP, ARS (node-dmr-lib reference)

---

## Version 1.4.1 (2026-06-09)

### Performance Improvements

**Optimised Bridge Routing**
- Added `BRIDGE_IDX`, an indexed routing map for bridge lookups keyed by system, timeslot, and TGID.
- Replaced repeated full `BRIDGES` scans in the HBP and OBP packet routing hot paths with indexed lookups.
- Added safe full-scan fallback and index rebuild behaviour if an index miss or stale entry is detected.
- Keeps the routing index in sync when bridges are created, replaced, reset, trimmed, or removed.
- Improved scalability for large generated bridge configurations and high talkgroup counts.

**Sticky Talkgroup Timer Optimisation**
- Pre-computes systems with sticky TG enabled before timer processing.
- Avoids scanning the full subscriber map for non-sticky systems during bridge timer maintenance.

### Reliability Improvements

**Duplicate Peer Login Handling**
- Handles duplicate `RPTL`, `RPTK`, and repeater configuration packets without incorrectly resetting peer state.
- Re-sends the correct acknowledgement/challenge for duplicate login attempts from the same peer and socket.
- Updates peer ping timestamps when duplicate authentication/configuration packets are received.
- Only restores default OPTIONS when the final peer disconnects, preventing active peers from losing runtime options.

**Hotspot Proxy Stability**
- Fixed destination port range handling so the configured end port is included.
- Added safer peer cleanup that cancels timers, releases connection tracking entries, and avoids missing-peer errors.
- Handles master NAK/close messages more defensively.
- Added packet length checks before reading peer IDs from incoming proxy packets.
- Fixed DMRA peer ID parsing.
- Uses available-port selection to avoid infinite loops when no proxy ports are free.
- Corrected proxy stats to report the full configured port range.

**Bridge Report Safety**
- Sanitises bridge report payloads before pickling and sending to report clients.
- Skips malformed or incomplete bridge entries with warnings instead of sending unsafe data.
- Normalises bridge trigger lists for safer dashboard/report consumption.

### Diagnostics and Testing

**Routing Diagnostics**
- Added periodic routing statistics for packets, index hits, index misses, fallbacks, bridge count, and index key count.
- Added Twisted reactor lag diagnostics to warn when the event loop falls behind schedule.
- Logs initial bridge index build details at startup.

**Validation Tooling**
- Added `tools/validate_bridge_index.py` to smoke-test routing index behaviour offline.
- Covers index rebuild, add/remove/replace helpers, lookup parity with the old full-scan logic, missing bridge removal, sequence consistency, and large generated-system scenarios.

### Technical Details

**Files Modified**
- `bridge_master.py` - Routing index, hot-path lookup optimisation, timer optimisation, report payload safety, route stats, reactor lag diagnostics.
- `hblink.py` - Duplicate login/config packet handling and safer default OPTIONS restore logic.
- `hotspot_proxy_v2.py` - Proxy cleanup, port allocation, defensive packet parsing, and stats fixes.
- `tools/validate_bridge_index.py` - New offline validation/smoke-test tool for bridge index correctness.

### Backwards Compatibility

- Existing bridge rules and configuration formats remain unchanged.
- Routing falls back safely if the bridge index needs rebuilding.
- Existing dashboard/report consumers continue receiving bridge data, now with malformed entries filtered out.
- Hotspot proxy configuration remains compatible while using the full configured port range.

---

## Version 1.4.0 (2026-01-10)

### New Features

**Sticky Talkgroups (Brandmeister-style behavior)**
- System-wide sticky TG support: Configure STICKY_TG: True/False in MASTER system config
- Per-peer sticky TG control: Hotspots can override with STICKY=1 or STICKY=0 in OPTIONS string
- Priority hierarchy: Peer OPTIONS > System STICKY_TG > Default (False)
- Persistent TG behavior: Once a user keys a talkgroup, it remains active until they key a different TG
- No timeout on active TGs: Sticky talkgroups bypass DEFAULT_UA_TIMER for persistent connections
- Static TG priority: TS1_STATIC/TS2_STATIC always override sticky TGs (highest priority)
- Per-user independence: Each subscriber maintains their own sticky TG independently
- Dashboard compatible: FDMR-Monitor correctly displays sticky TG status without modification

### Improvements

**Enhanced SUB_MAP**
- Extended SUB_MAP from 4 to 5 elements: (system, ts, tg, timestamp, peer_id)
- Backwards compatible with 3-element and 4-element formats
- Per-peer tracking enables granular sticky TG control
- Improved subscriber-to-peer linkage for accurate routing

**OPTIONS String Enhancement**
- New STICKY=1 / STICKY=0 keyword support
- Accepts multiple formats: 1/0, true/false, yes/no
- Validation and error logging for invalid values
- Per-peer configuration without server restart

**Configuration**
- New STICKY_TG parameter for MASTER systems
- Explicit configuration required (no silent defaults)
- Clear error messages guide admins to fix incomplete configs
- Documented in sample configs with detailed comments

### Bug Fixes

**PEER System Crash Fix**
- CRITICAL: Fixed KeyError crash on PEER mode systems accessing undefined STICKY_TG
- Added defensive checks: CONFIG['SYSTEMS'][system].get('STICKY_TG', False)
- MODE check ensures STICKY_TG only evaluated for MASTER systems
- PEER systems unaffected by sticky TG logic

**Safe OPTIONS Parsing**
- Added error handling for malformed OPTIONS strings
- Graceful degradation on parse failures
- Invalid STICKY values logged and ignored (doesn't crash)

### Technical Details

**Files Modified**
- bridge_master.py - Core sticky TG logic, SUB_MAP extension, OPTIONS parsing
- config.py - STICKY_TG parameter for MASTER systems
- RYSEN-SAMPLE.cfg - Example configuration with documentation
- RYSEN-SAMPLE-commented.cfg - Detailed sticky TG comments
- Sample configs updated (`RYSEN-SAMPLE.cfg`, `docker-configs/config/rysen.cfg`)
- docker-configs/config/rysen.cfg - Docker config updated
- loro.cfg - Parrot system configuration

**Backwards Compatibility**
- Old config files work (if STICKY_TG added to MASTER sections)
- Old SUB_MAP format supported (3/4/5 element handling)
- Peers without STICKY in OPTIONS use system default
- Systems with STICKY_TG=False behave as before (normal timeout)
- Existing hotspots continue working without OPTIONS changes

### User Documentation

**Enabling Sticky TG (System-Wide)**
```ini
[SYSTEM]
MODE: MASTER
STICKY_TG: True   # Enable for all users
DEFAULT_UA_TIMER: 60
```

**Enabling Sticky TG (Per-Hotspot)**
```ini
# Pi-Star: /etc/pistar-dmr/DMRGateway.ini
[DMR Network 1]
Options=TS1_1=23426;TIMER=10;STICKY=1
```

**Priority Order**
1. Static TGs (TS1_STATIC/TS2_STATIC) - Always highest priority
2. Peer OPTIONS (STICKY=1/0) - User choice overrides system
3. System STICKY_TG (True/False) - Server-wide default
4. Default - False (normal timeout behavior)

### Breaking Changes

**Configuration Requirement:**
- All MASTER systems MUST now include STICKY_TG: True or STICKY_TG: False in config
- Server will error on startup if STICKY_TG missing from MASTER sections
- This is intentional to force explicit configuration

**Migration Steps:**
1. Edit all config files with MASTER systems
2. Add STICKY_TG: False (or True to enable)
3. Typically add after DEFAULT_REFLECTOR line
4. Restart RYSEN

### Recommended Settings

- Normal Talkgroup Systems: STICKY_TG: True
- Test Systems (PARROT): STICKY_TG: False
- Utility Systems: STICKY_TG: False

---

## Version 1.3.9r3 (2024-12-08)

Baseline SystemX release before the 1.4.x performance and sticky-TG work. Inherited from the HBlink3 / FreeDMR lineage with RYSEN branding.

### Platform (carried forward)

- **HBP MASTER / PEER** — Homebrew Protocol master and peer modes with `GENERATOR` slot expansion (`SYSTEM-N`)
- **OpenBridge (OBP)** — Brandmeister / IPSC2 interconnect
- **Bridges** — `rules.py` conference bridges, dial-a-tg reflectors (`#NNNN`), UA/stat bridges
- **Hotspot proxy** — UDP port multiplexing (`hotspot_proxy_v2.py`)
- **ACLs** — Global and per-system subscriber, peer, and talkgroup access control
- **SUB_MAP** — Per-subscriber routing state
- **Voice announcements** — Multi-language prompts (`Audio/`)
- **Reporting** — TCP socket for FDMR-Monitor / dashboard (`[REPORTS]`)
- **Docker install** — `docker-configs/docker-compose_install.sh` and `shaymez/rysen` image path

See [doc/features.md](doc/features.md) for the full version history from 1.3.9r3 onward.
