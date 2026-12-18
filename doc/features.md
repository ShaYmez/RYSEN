# RYSEN Features

Version history and feature reference for RYSEN DMRMaster+ (SystemX). Current release: **1.6.6** on `master`.

Maintained by **Shane Daley M0VUB** (aka **ShaYmez**) — primary RYSEN / SystemX development since v1.3.9. Lineage: HBlink3 (N0MJS) → FreeDMR (G7RZU) → RYSEN.

| Version | Date | Summary |
|---------|------|---------|
| 1.6.6 | 2026-11-18 | Replaced static audio stops immediately for the peer that left it |
| 1.6.5 | 2026-11-18 | RapidStatic immediate static replacement and lazy indexed bridge topology |
| 1.6.4 | 2026-11-02 | Per-peer sticky last-TG, persisted across Pi-Star reconnect |
| 1.6.3 | 2026-10-31 | Talker Alias on bridged voice, with per-master and per-hotspot switches |
| 1.6.2 | 2026-10-27 | HR1065 HMTP voice/SMS, RD625 validation, Hytera pacing under jitter |
| 1.6.1 | 2026-10-23 | Hytera production, YSF/NXDN peer, parrot 9990, unit-routing hardening |
| 1.6.0 | 2026-10-06 | Topology-aware unit routing, native Hytera, OpenBridge stream ownership |
| 1.5.4 | 2026-09-22 | Reactor stall/idle hygiene, STAT OBP hairpin, hub device control, parrot UA KeyError |
| 1.5.3 | 2026-08-07 | Built-in version traceability, status page live version, monitor footer |
| 1.5.2 | 2026-08-05 | BRIDGE_IDX bloat trim, reactor/audio stability, hotspot echo fix |
| 1.5.1 | 2026-07-24 | Selfcare fixes, documentation overhaul, legacy cleanup |
| 1.5.0 | 2026-06-30 | Motorola IPSC, selfcare, private voice, dial-a-tg on IPSC |
| 1.4.1 | 2026-06-09 | Bridge routing index, proxy stability, diagnostics |
| 1.4.0 | 2026-01-10 | Sticky talkgroups (Brandmeister-style) |
| 1.3.9r3 | 2024-12-08 | SystemX baseline (HBP, OBP, bridges, proxy, Docker) |

Full release notes: [CHANGELOG.md](../CHANGELOG.md).

---

## Core platform (1.3.9r3 baseline)

Inherited from the HBlink3 / FreeDMR lineage, maintained under the RYSEN / SystemX fork.

### Homebrew Protocol (HBP)

- **MASTER** — UDP listener; hotspots and repeaters register as peers
- **PEER** — Outbound connection to another master (parrot, links)
- **GENERATOR** — Expand one config stanza into `SYSTEM-0` … `SYSTEM-N` slots (one UDP port per slot)
- **ACLs** — `REG_ACL`, `SUB_ACL`, `TGID_TS1_ACL`, `TGID_TS2_ACL` (global + per-system)
- **OPTIONS** — Runtime peer/system settings via semicolon strings — see [options.md](options.md)

Config reference: [RYSEN-SAMPLE-commented.cfg](../RYSEN-SAMPLE-commented.cfg).

### OpenBridge (OBP)

- Interconnect to Brandmeister, IPSC2, or other OBP servers
- `MODE: OPENBRIDGE` with `TARGET_IP`, `PASSPHRASE`, `NETWORK_ID`
- `ENHANCED_OBP` for extended bridge behaviour

### Bridges and reflectors

- **`rules.py`** — Static conference bridges between systems/timeslots/TGs
- **`bridge.py`** — Dedicated conference-bridge process (`BRIDGE_SERVER=1`, or `python bridge.py -c rysen.cfg -r rules.py`). Systems share group voice only inside a bridge named in `rules.py`. One bridge that lists every Homebrew system is the all-to-all link. This replaces the removed `bridge_all.py` / `bridge_all_master.py` fan-out.
- **YSFPEER** — One stanza logs into one YSF reflector (DN / V/D mode 2). A rules leg on TS 2 / TG 9 ties that room to a talkgroup, the same way an XLX leg does. Voice FR is not bridged. The peer buffers 80 ms before sending DMR voice and 120 ms before sending YSF voice, then paces packets every 60 ms and 100 ms respectively. Each playback queue holds at most 300 ms. Both directions suppress close duplicates and can hold one out-of-order packet for 20 ms to repair an adjacent swap. An incomplete DN frame gets 20–40 ms for late DMR audio before silence padding. In-order, complete frames do not wait. On unkey, the remaining audio plays at normal speed before the terminator. A new over takes priority over queued speech. If the reflector just stops, the bridge sends a DMR terminator after 0.7s. The peer logs undecodable frames, trimmed audio and long DMR output gaps on a resumed call.
- **NXDNPEER** — One stanza logs into one NXDN reflector. A rules leg on TS 2 / TG 9 ties that room to a talkgroup. `TALKGROUP` in the stanza is the reflector room. RadioID `nxdn.csv` is downloaded with the other `[ALIASES]` tables and joined to `subscriber_ids.json` by callsign, the same way YSF maps DMR IDs. `NXDN_ID` is only the fallback source when that join misses. When a callsign has more than one DMR ID, the lower one is used. Voice is paced on a fixed 80 ms / 60 ms clock. Data calls are not bridged. An end flag closes that radio's DMR stream even when the payload is not voice, and silence for 0.7s does too.
- **UA bridges** — Created on first PTT to a talkgroup
- **Dial-a-tg reflectors** — `#NNNN` bridges; private-call codes 4000 (connect), 5000 (status), link TGs
- **Stat bridges** — Always-on TG routing (`GEN_STAT_BRIDGES`, static TG entries)
- **DEFAULT_REFLECTOR** — Startup reflector per system

### Hotspot proxy

- **`hotspot_proxy_v2.py`** — Single public UDP port → range of backend master ports
- Routes by DMR ID embedded in HBP packets
- Selfcare variant: `hotspot_proxy_v2_sc.py` + MariaDB — see [selfcare.md](selfcare.md)
- Satellite images: `shaymez/rysen-sp`, `shaymez/rysen-sp-selfcare` — [satellite-proxy-repos.md](satellite-proxy-repos.md)

### Subscriber routing

- **SUB_MAP** — Per-subscriber location `(system, timeslot, talkgroup, timestamp, peer)`. A private unit call on this master is placed from that record when the callee was heard on another MASTER, IPSC, or Hytera slot. Hotspot delivery uses TS2. A repeater callee uses the slot they were last heard on. If `SUB_MAP` has no row, a connected hotspot ESSID is used. The fleet hop stays off unless `[ALIASES] UNIT_SUB_MAP_URL` is set — see [unit-call.md](unit-call.md)
- **Voice announcements** — Multi-language prompts from `Audio/`
- **Alias downloads** — `peer_ids.json`, `subscriber_ids.json`, `talkgroup_ids.json` via `[ALIASES]`

### Reporting

- **`[REPORTS]`** stanza — TCP socket (default port 4321) sends config and bridge state
- Consumed by [RYSEN-MONITOR](https://github.com/ShaYmez/RYSEN-MONITOR) or compatible dashboards

### Docker deployment

- One-shot install: [install.md](install.md)
- Images: `shaymez/rysen:latest`, `shaymez/rysen-sp-ipsc:latest`
- Config on host: `/etc/rysen/`

---

## v1.6.6 — Replaced static audio stops

A peer that replaces its static talkgroup stops hearing the old one on the next frame, including a talkgroup it keyed on that slot while a different static was selected. Its stale dynamic membership and subscriber route are removed. Another peer that still owns that talkgroup keeps receiving it, and keying the old talkgroup again restores audio for the returning peer. A group call to parrot TG 9990 routes the echo back when the hotspot subscribes to 9990 before it transmits.

---

## v1.6.5 — RapidStatic

Static OPTIONS changes are applied synchronously, so the old talkgroup stops
and the replacement can route immediately without waiting for a timer pass.

| Feature | Detail |
|---------|--------|
| Immediate replace | RPTO, selfcare, control, disconnect, and timer changes reconcile static ownership before returning |
| Shared masters | Each peer owns its statics; replacing or disconnecting one peer preserves talkgroups still owned by another |
| Hangtime | A bounded one-shot bypass admits the newly selected static without interrupting an active call |
| Lazy topology | Static bridges add master legs only when needed instead of preallocating every master |
| Indexed updates | Reverse `BRIDGE_IDX` ownership updates only the changed bridge; idle lazy legs and cold statics are pruned |
| Reporting | Rapid topology bursts coalesce monitor snapshots; the dashboard wire format is unchanged |

---

## v1.4.0 — Sticky talkgroups

Brandmeister-style "last talkgroup" memory per subscriber.

| Setting | Where | Effect |
|---------|-------|--------|
| `STICKY_TG: True/False` | MASTER system in `rysen.cfg` | Server-wide default |
| `STICKY=1/0` | Peer OPTIONS string | Per-hotspot override |

**Priority:** static TGs > peer STICKY > system STICKY_TG > normal timeout.

Sticky runs only when that hotspot has **no** static TGs. With statics set, UA talkgroups follow `DEFAULT_UA_TIMER` / `RelinkTime` and then drop. With no statics, the last keyed TG stays (no 10-minute mute) until the user keys another TG or disconnects (4000). **1.6.4** keeps that last TG across Pi-Star reconnect and generator-slot move.

**Required:** every MASTER stanza must include `STICKY_TG: True` or `STICKY_TG: False`.

See [options.md](options.md) and CHANGELOG 1.4.0.

---

## v1.4.1 — Routing performance

| Feature | Detail |
|---------|--------|
| `BRIDGE_IDX` | Indexed bridge lookups by system + timeslot + TGID |
| Safe fallback | Full scan if index miss; rebuild on bridge changes |
| Proxy stability | Port range fixes, peer cleanup, defensive parsing |
| Diagnostics | Route stats, reactor lag warnings |
| Validation tool | `tools/validate_bridge_index.py` |

---

## v1.5.0 — Motorola IPSC

Full reference: [ipsc.md](ipsc.md). Roadmap for future phases: [ipsc-roadmap.md](ipsc-roadmap.md).

| Feature | Detail |
|---------|--------|
| IPSC master | `MODE: IPSC`, registration, keepalives, optional HMAC auth |
| `ipsc_proxy.py` | Public UDP **56002** → `IPSC-0`…`N` backends |
| Group voice | Inbound/outbound with 60 ms jitter-buffered delivery |
| Bridge parity | IPSC slots in UA/stat bridges; `LINK_IPSC=` per-connection isolation |
| Selfcare | MariaDB static TS1/TS2 for repeaters — [selfcare.md](selfcare.md) |
| Private voice (0x81) | Wire layer on TS1 + TS2; dial-a-tg reflector on IPSC (field-tested) |
| Monitor | HBP-shaped `PEERS` records for RYSEN-MONITOR v1.5.0 |

**Not in 1.5.0:** unit-to-unit private routing (Phase 4, shipped in **1.6.0**) and SMS/GPS (Phase 5, still deferred).

---

## v1.5.1 — Selfcare fixes and documentation

| Feature | Detail |
|---------|--------|
| `DISC=1` disconnect | Dashboard-triggered hotspot/IPSC disconnect |
| Selfcare apply fixes | Race conditions and stuck "applying" state resolved |
| Dial reflector fix | Numeric TGs no longer paired with dial reflectors on group calls |
| Documentation | Full doc overhaul; legacy install artifacts removed |

---

## v1.5.2 — Scale and audio stability

Field-hardened on high-cardinality masters (UK / USA / Europe) under busy OBP load.

| Feature | Detail |
|---------|--------|
| STAT / BRIDGE_IDX trim | Prune idle UA ON legs; slim monitor reports; stop index bloat (~50k+ → ~9–14k keys) |
| OBP LoopControl | Keep routing when `fi is empty` (continue the existing stream); harden stubs and packet counters |
| Reactor / audio pacing | Endpoint ordering, UA activate without BRIDGE_SND thrash, soft-client stretch cuts |
| Hotspot dekey echo | `send_peers()` skips originating peer / RF source so round-tripped audio cannot parrot after PTT |
| HBP continuity | Preserve ownership across short jitter gaps; generation / fanout isolation |

---

## v1.5.3 — Version traceability

Always on. No operator config.

| Feature | Detail |
|---------|--------|
| `rysen_version.py` | Single source from `version.txt`; startup log, `--version`, Docker OCI label |
| HBP `PACKAGE_ID` | Stock values advertise `RYSEN-x.y.z` on the wire |
| Report socket | Live version to the RYSEN-MONITOR footer |
| Alias downloads | `User-Agent: RYSEN/x` |
| Host status page | `.rysen_version` written in the log directory |

---

## v1.5.4 — Reactor, hairpin, device control

Field-hardened on the FreeSTAR fleet after USA Homebrew RPTPING stalls and STAT OpenBridge TG quench.

| Feature | Detail |
|---------|--------|
| Idle reactor | Dirty-gate OPTIONS parse; empty MASTER slots no longer reset OPTIONS every ping; rule_timer notify-on-change |
| STAT OBP hairpin | Originated outbound stubs; drop own-server echo; no BCSQ for own SRC on MAX HOPS |
| Hub device control | Owner `/device/*` isolated from ops; per-peer statics, drop-dynamic, drop-call |
| PARROT UA KeyError | PEER parrot echo no longer requires `DEFAULT_UA_TIMER`; TG 9990 is not recorded as a dynamic UA |

---

## v1.6.4 — Sticky last-TG persist

Per-peer sticky membership, last-TG kept by hotspot ID across reconnect, and monitor Unique TG from that peer's own UA.

| Feature | Detail |
|---------|--------|
| Per hotspot | Statics on this OPTIONS string disable sticky. Another radio's statics on the same MASTER do not |
| Persist | Last TG is stored by hotspot ID. Pi-Star auto-update and generator-slot move restore it on login / first `STICKY=1` |
| Clear | `4000`, selfcare `DISC=1`, statics, and `STICKY=0` drop persist |
| Monitor | CONFIG_SND `UA` is per-peer so Unique TG / Sticky T/O is this hotspot, not the shared bridge |
| SINGLE_MODE | Always-on statics and parked sticky UA stay up when another talkgroup ends |
| OPTIONS apply | RPTO uses the live process so `CONFIG` is defined; a failed DISC save does not put `DISC=1` back on the peer |

---

## v1.6.3 — Talker Alias

Stable ETSI talker alias on bridged and repeated voice. Field-checked on Europe with Homebrew, Hytera, and IPSC masters.

| Feature | Detail |
|---------|--------|
| Air format | 7-bit embedded LC, FLCO `0x04`–`0x07`. First superframe stays group or unit LC |
| Text source | Radio text wins. Subscriber-file callsign is the fallback. Digit-only text is ignored |
| Whole server | `[GLOBAL] TALKER_ALIAS: False` sends talkgroup LC everywhere, including OpenBridge |
| Per master | `ALIAS: True/False` on a `MASTER`, `HYTERA`, or `IPSC` stanza. A generator copies it onto every slot |
| Per hotspot | `ALIAS=0` or `ALIAS=1` in that peer's OPTIONS overrides the master |
| OpenBridge | The trunk keeps the alias while the global flag is on. The next master decides |

Operator reference: [talker-alias.md](talker-alias.md).

---

## v1.6.2 — HR1065 HMTP, RD625, Hytera pacing

| Feature | Detail |
|---------|--------|
| HR1065 | Firmware `A3.0.20.010`, radio data `D3.2.01.002`: bidirectional TG91 group voice, private voice and SMS over LTE |
| HMTP | Direct 76-byte `HMTP` and routed 86-byte `HMTPP2P1` inbound media; plain `HMTP` outbound |
| RD625 | Firmware `A8.05.07.001`: RDAC and bidirectional TG91 TS1 group voice, 0% loss |
| Pacing | Overflow trims only above the eight-frame ceiling |

---

## v1.6.1 — Hytera production, YSF/NXDN peer, parrot

Field-validated on GB7NR (Europe) and FreeSTAR UK/Europe fleet traffic.

| Feature | Detail |
|---------|--------|
| Native Hytera | Feature-complete in 1.6.1: SMS both ways, PD685G 3/4-rate, downlink pacer on busy static TGs, cross-client SMS/GPS, OpenBridge private voice; selfcare Online after proxy wipe |
| YSFPEER | Talkgroup to pYSF reflector without MMDVM_CM; whitened callsign CRC; DN survives other mode teardown; DMR terminator on a DN unkey or after 0.7s of silence |
| NXDNPEER | Talkgroup to NXDN room; RadioID `nxdn.csv` ID map; paced 80 ms NXDN / 60 ms DMR; matching end flag or 0.7s silence sends the DMR terminator |
| Parrot 9990 | Group bypass like private; long TX survives hotspot stream-ID churn |
| Unit routing | Home evidence matches transit; hub CSV reload; failed alias reload no longer wipes registrations |

---

## v1.6.0 — Unit routing, Hytera, OpenBridge ownership

### Topology-aware unit routing

Local subscriber private calls (hotspot, IPSC, and Hytera on the same server) are placed from `SUB_MAP` or a connected hotspot ESSID. Hotspot delivery uses TS2. A repeater callee uses the slot they were last heard on. Dial-a-tg (`4000`, `5000`, link TGs) and parrot `9990` stay on their own paths. A busy target slot drops the private call.

The optional global topology stays off unless `[ALIASES] UNIT_SUB_MAP_URL` is set; the existing bearer-token file remains the credential. Participating masters publish secret-free enhanced-OBP health immediately at startup and then at jittered intervals, with fleet membership taken from the downloaded server registry. Route replies carry the home, one next hop, a validated loop-free path, topology version and expiry. Voice is forwarded only along that validated next hop. A short bounded buffer permits a fresh lookup when the chosen hop fails. DMRE v5 origin server/repeater identity and hop count survive transit. In 1.6.0 any local callee won; **1.6.1** delivers locally on a recent RF hear and does not steal a learned or hub home from a login-only presence on a mid-path master. Inbound and transit calls do not create local caller hears. Unit data, SMS and GPS are unchanged. A master whose local server ID disagrees with the fleet registry cannot publish topology. See [unit-call.md](unit-call.md).

### OpenBridge stream ownership

| Feature | Detail |
|---------|--------|
| Unfinished streams | No new CALL START when `LAST` ages past 360 ms |
| Owner election | 1 s claim window; `LAST` refreshed before the vote; empty `fi` continues the over |
| Second OBP | A looped first packet yields before CALL START |
| `SINGLE_MODE` | Default off on IPSC and Hytera so dual statics stay subscribed; hangtime still serialises the RF slot. Homebrew MASTER hotspots stay last-TG-wins |

### Native Hytera

Field-validated on RD985 repeaters running firmware `A9.02.03.009` and
`A8.00.09.001`. **Feature-complete as of 1.6.1** (see
[hytera.md](hytera.md) for the full matrix, limits, and out-of-scope list).

| Feature | Detail |
|---------|--------|
| Native master | Hytera P2P, DMR and RDAC registration, redirects and keepalives |
| Group/private voice | Bidirectional 72-byte translation; private voice across OpenBridge |
| Outbound pacing | 60 ms grid, 180 ms call-start buffer, catch-up and stall shed (GB7NR static TGs) |
| Late entry | Immediate audio and correct display when joining an active group call mid-stream |
| Private SMS | 1/2 and 3/4 Hytera blocks; same-repeater hairpin; OpenBridge wakeups stay on data path |
| Parrot 9990 | Clear normal-speed group and private/unit echo without duplicate unit relay |
| Proxy | NAT-aware multi-repeater allocation, service redirect rewriting and byte-transparent media |
| Monitor/selfcare | Hytera peer reporting, repeater ownership/statics and read-only RDAC metadata |
| Live RSSI | Homebrew byte 54 on call start and a throttled in-call update; Hytera reads it from the RDAC call-state poll |
| A8 firmware | RD985 `A8.00.09.001` registered beside an A9 repeater and passed voice |
| RD625 | `A8.05.07.001` on Europe, 26 Oct 2026: repeater 262326, RDAC, group voice both ways on TG 91 TS1, 72-byte media, 0% loss |
| HR1065 | Firmware `A3.0.20.010`, radio data `D3.2.01.002`; `HMTP`/`HMTPP2P1` P2P media; field-validated on Europe 27 Oct 2026 with bidirectional TG91 group voice, private voice and SMS over LTE |
| Cross-client SMS | Anytone and PD685G via RD985 to Homebrew/Z3DMR (client decodes radio dialect) |

Operator setup: [hytera.md](hytera.md). The proxy is a local compose profile (`--profile hytera`); it is not a Docker Hub image.

---

## Talker Alias

Outbound voice carries the transmitting station's talker alias in ETSI embedded link control (FLCO `0x04`–`0x07`, 7-bit). The voice header and the first superframe stay group or unit LC. Later superframes alternate the alias with voice LC, so late entry still learns the talkgroup and the receiving radio can show the callsign.

| Source | What is shown |
|--------|----------------|
| Radio `DMRA` or embedded alias | The text the radio sent |
| Subscriber list | Callsign from `subscriber_ids` / `local_subscriber_ids` |
| Neither | No alias; embedded LC stays the talkgroup |

`[GLOBAL] TALKER_ALIAS` defaults to `True`. `False` leaves every embedded burst as talkgroup LC. A `MASTER`, `HYTERA`, or `IPSC` stanza sets `ALIAS: True` or `ALIAS: False` for that master and for every slot its generator creates. A hotspot overrides its own master with `ALIAS=0` or `ALIAS=1`. Full air-interface, Brandmeister comparison, and the send path: [talker-alias.md](talker-alias.md).

---

## Related documentation

- [architecture.md](architecture.md) — stack overview
- [hytera.md](hytera.md) — native Hytera setup and supported behaviour
- [unit-call.md](unit-call.md) — private unit calls, local and optional fleet hop
- [options.md](options.md) — OPTIONS string syntax
- [talker-alias.md](talker-alias.md) — talker alias air interface, switches, and comparison
- [install.md](install.md) — Docker install
- [selfcare.md](selfcare.md) — MariaDB selfcare
- [hotspot-proxy-v2.md](hotspot-proxy-v2.md) — hotspot proxy setup
- [why-docker.md](why-docker.md) — why Docker is recommended
