#!/usr/bin/env python
# RYSEN DMRMaster+ Version 1.6.6
###############################################################################
# Copyright (C) 2020 Simon Adlem, G7RZU <g7rzu@gb7fr.org.uk>  
# Copyright (C) 2016-2019 Cortney T. Buffington, N0MJS <n0mjs@me.com>
# Copyright (C) 2024-2026 Shane Daley, M0VUB <shane@freestar.network> (IPSC / Hytera / SystemX)
#
#   This program is free software; you can redistribute it and/or modify
#   it under the terms of the GNU General Public License as published by
#   the Free Software Foundation; either version 3 of the License, or
#   (at your option) any later version.
#
#   This program is distributed in the hope that it will be useful,
#   but WITHOUT ANY WARRANTY; without even the implied warranty of
#   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#   GNU General Public License for more details.
#
#   You should have received a copy of the GNU General Public License
#   along with this program; if not, write to the Free Software Foundation,
#   Inc., 51 Franklin Street, Fifth Floor, Boston, MA 02110-1301  USA
###############################################################################

'''
This application, in conjunction with it's rule file (rules.py) will
work like a "conference bridge". This is similar to what most hams think of as a
reflector. You define conference bridges and any system joined to that conference
bridge will both receive traffic from, and send traffic to any other system
joined to the same conference bridge. It does not provide end-to-end connectivity
as each end system must individually be joined to a conference bridge (a name
you create in the configuration file) to pass traffic.

This program currently only works with group voice calls.
'''

# Python modules we need
import sys
from bitarray import bitarray
from time import time,sleep,perf_counter
import importlib.util
import re
import copy
from setproctitle import setproctitle
from collections import deque
from threading import Event

#from crccheck.crc import Crc32

# Twisted is pretty important, so I keep it separate
from twisted.internet.protocol import Factory, Protocol
from twisted.protocols.basic import NetstringReceiver
from twisted.internet import reactor, task
from twisted.internet.defer import inlineCallbacks

# Things we import from the main hblink module
from hblink import HBSYSTEM, OPENBRIDGE, systems, hblink_handler, reportFactory, REPORT_OPCODES, mk_aliases, acl_check, coalesce_alias_dict
from dmr_utils3.utils import bytes_3, int_id, get_alias, bytes_4
from dmr_utils3 import decode, bptc, const
import config
from config import acl_build
import log
from const import *
from mk_voice import pkt_gen
from ipsc_master import IpscMasterMixin
from hytera_master import HyteraMasterMixin
from repeater_modes import is_generated_master, is_routing_master
from nxdn_voice import NxdnPeerMixin
from ysf_voice import YsfPeerMixin
from control_bans import ControlBanStore, radio_id_core as control_radio_id_core
from selfcare_db import (
    HYTERA_CLIENT_MODE,
    IPSC_CLIENT_MODE,
    SelfcareDB,
    find_hotspot_master_peer,
    find_hytera_peer_for_radio_id,
    find_ipsc_peer_for_radio_id,
    effective_master_options,
    ensure_master_default_options,
    master_has_peer_options,
    peer_counts_for_live_statics,
    peer_own_options,
    store_peer_options,
    ts_lists_from_options,
    union_peer_static_lists,
)
from bridge_helpers import iter_routing_master_systems as _iter_routing_master_systems
import talker_alias
from unit_hub import (
    interpret_hub_lookup,
    schedule_off_reactor,
    server_registry_net_ids,
    start_health_reporter,
    unit_lookup_url,
    validate_topology_route,
)
from bridge_helpers import (
    DIAL_A_TG,
    DIAL_A_TG_BYTES,
    PARROT_TG,
    is_dial_service_code,
    is_invalid_dial_reflector,
    is_parrot_talkgroup,
    is_subscriber_unit_destination,
    is_parrot_bridge,
    reflector_bridge_matches_group_call,
    bridge_transmission_matches_rule,
    reflector_single_mode_wrong_tg,
    reflector_timer_reset_allowed,
    set_reflector_link_owner,
    clear_reflector_link_owner,
    reset_dial_reflector_timers_on_user_activity,
    selfcare_disconnect_requested,
    strip_disc_from_options,
    sanitize_invalid_default_reflector_options,
    other_peer_has_sub_map_tg,
    other_peer_has_dynamic_tg,
    forget_peer_dynamic_tg,
    remember_peer_dynamic_tg,
    peer_remembered_dynamic_tgs,
    peer_sub_map_tgs,
    remember_sticky_last_tg,
    forget_sticky_last_tg,
    sticky_last_tgs,
    expire_open_peer_dynamic_tgs,
    unexpire_peer_dynamic_tgs,
    collapse_peer_dynamic_tgs_to_last_slot,
    sticky_ua_holds_bridge,
    runtime_bridge_module,
    bind_runtime_globals,
    sticky_tg_enabled,
    sticky_flag_from_options,
    ua_timer_minutes_from_options,
    ua_timer_minutes,
    should_remember_peer_dynamic_tg,
    remember_peer_reflector,
    peer_remembered_reflectors,
    forget_peer_reflector,
    other_peer_has_reflector,
    drop_peer_stream,
    stream_is_dropped,
    release_dropped_stream,
    prune_dropped_streams,
    mute_peer_tgs,
    unmute_peer_tg,
    forget_peer_rx_state,
    _DROPPED_STREAMS as _CONTROL_DROPPED_STREAMS,
    peer_options_sanitized_dial9,
    deactivate_linked_ipsc_bridge_legs,
    deactivate_peer_dynamic_bridges,
    paired_group_route_bridge,
    clear_default_reflectors_for_system,
    STAT_TRIMMER_INTERVAL_S,
    bridge_has_stat_legs,
    prune_idle_stat_on_legs,
    stat_bridge_should_remove,
    touch_stat_bridge_activity,
    report_include_bridge_leg,
    build_report_bridge_leg,
    mark_options_dirty,
    voice_ident_requested,
    apply_voice_ident_from_options,
    reset_slot_voice_ident,
    dmr_seq_delta,
    earliest_obp_owner,
    hbp_claim_is_local,
    hbp_should_scan_obp,
    hbp_short_gap_continuation,
    hbp_slot_type,
    obp_should_open_new_stream,
    originated_obp_hairpin,
    own_server_obp_echo,
    mark_originated_obp_stub,
    group_voice_event,
    group_voice_end_rx,
    remember_stream_origin,
    reported_origin,
    unit_voice_event,
    peer_matches_subscriber,
    unit_delivery_slot,
    unit_slot_is_idle,
    iter_enhanced_obp_stanzas,
    obp_stanza_for_net_id,
    seed_stream_rssi,
    changed_stream_rssi,
)
# NOTE: 'words' is loaded dynamically via readAMBE() at runtime (see line ~2689)
#from voice_lib import words

#Read voices
from read_ambe import readAMBE
#Remap some words for certain languages
from i8n_voice_map import voiceMap

# Stuff for socket reporting
import pickle
# The module needs logging, but handlers, etc. are controlled by the parent
import logging
logger = logging.getLogger(__name__)

from binascii import b2a_hex as ahex

from AMI import AMI


# Does anybody read this stuff? There's a PEP somewhere that says I should do this.
__author__     = 'Cortney T. Buffington, N0MJS, Forked by Simon Adlem - G7RZU'
__copyright__  = 'Copyright (c) 2016-2019 Cortney T. Buffington, N0MJS and the K0USY Group, Simon Adlem, G7RZU 2020,2021, 2022'
__credits__    = 'Colin Durbridge, G4EML, Steve Zingman, N4IRS; Mike Zingman, N4IRR; Jonathan Naylor, G4KLX; Hans Barthen, DL5DI; Torsten Shultze, DG1HT; Jon Lee, G4TSN; Norman Williams, M6NBP, Eric Craw KF7EEL'
__license__    = 'GNU GPLv3'
__maintainer__ = 'Simon Adlem G7RZU'
__email__      = 'simon@gb7fr.org.uk'

#Set header bits
#used for slot rewrite and type rewrite
def header(slot,call_type,bits):
    
    if not bits:
        bits = 0b00100000
    
    bits = slot << 7 | bits
    
    if call_type == 'unit':
        
        bits = 0b00000011 | bits
    
    return bits
    
        

# Timed loop used for reporting HBP status
#
# REPORT BASED ON THE TYPE SELECTED IN THE MAIN CONFIG FILE
def config_reports(_config, _factory):
    if True: #_config['REPORTS']['REPORT']:
        def reporting_loop(logger, _server):
            logger.debug('(REPORT) Periodic reporting loop started')
            _t0 = time()
            _server.send_config()
            cancel_pending_bridge_table_update()
            _server.send_bridge()
            if hasattr(_server, 'send_server_info'):
                _server.send_server_info()
            _elapsed_ms = (time() - _t0) * 1000.0
            if _elapsed_ms >= 50.0:
                logger.info(
                    '(DIAGNOSTICS) reporting_loop took %.1fms (bridges=%d idx_keys=%d)',
                    _elapsed_ms, len(BRIDGES), len(BRIDGE_IDX))
            i = 0
            for system in CONFIG['SYSTEMS']:
                if 'PEERS' in CONFIG['SYSTEMS'][system] and CONFIG['SYSTEMS'][system]['PEERS']:
                    i = i +1
            logger.info('(REPORT) %s systems have at least one peer',i)
            logger.info('(REPORT) Subscriber Map has %s entries',len(SUB_MAP))

        def _reporting_errback(failure):
            logger.error('(REPORT) Unhandled error in reporting loop.\n %s', failure)
            
        logger.info('(REPORT) HBlink TCP reporting server configured')

        report_server = _factory(_config)
        report_server.clients = []
        reactor.listenTCP(_config['REPORTS']['REPORT_PORT'], report_server)

        reporting = task.LoopingCall(reporting_loop, logger, report_server)
        reporting.start(_config['REPORTS']['REPORT_INTERVAL']).addErrback(_reporting_errback)

        try:
            from control_api import start_control_api
            start_control_api(logger)
        except Exception as err:
            logger.warning('(CONTROL) not started: %s', err)

    return report_server


# ---------------------------------------------------------------------------
# Routing index
# BRIDGE_IDX maps (system_name, ts, tgid_bytes) -> set(bridge_names)
# so per-packet routing can find the relevant bridge names in O(1) instead
# of scanning the entire BRIDGES dict (which can grow to O(GENERATOR * TGs)).
#
# Rules:
#   - Every function that adds/removes entries in BRIDGES MUST update the index.
#   - The hot-path routing loops (routerOBP/routerHBP.dmrd_received) use
#     BRIDGE_IDX to avoid the full O(N*M) scan.
#   - If an index inconsistency is ever detected at runtime the code falls back
#     to the full scan and schedules a rebuild (belt-and-suspenders safety).
# ---------------------------------------------------------------------------
BRIDGE_IDX = {}
# Reverse ownership map used to remove one bridge from BRIDGE_IDX without
# scanning every routing key.  On a busy master BRIDGE_IDX can contain tens of
# thousands of keys, while one bridge normally owns only a few hundred.
_BRIDGE_IDX_KEYS = {}

# Topology updates are routing-critical, but monitor serialization is not.
# Coalesce BRIDGE_SND notifications so a reconnect burst cannot repeatedly
# pickle and queue the complete bridge table on the Twisted reactor.
_BRIDGE_REPORT_DELAY_S = 1.0
_BRIDGE_REPORT_PENDING = [None]

# Routing statistics counters (reset every _ROUTE_STATS_INTERVAL seconds)
_ROUTE_STATS = {'packets': 0, 'index_hits': 0, 'index_misses': 0, 'fallbacks': 0}
_ROUTE_STATS_INTERVAL = 300          # report every 5 minutes
_ROUTE_STATS_NEXT_LOG = [0.0]        # mutable list so inner functions can write it

# Reactor-lag diagnostics
_REACTOR_LAG_INTERVAL = 5.0          # expected loop-call interval (seconds)
_REACTOR_LAG_LAST = [None]           # timestamp of last check
_REACTOR_LAG_WORST = [0.0]           # worst lag in the current routing window
_REACTOR_WINDOW_START = [0.0]
_REACTOR_STATUS_DIR = [None]         # log dir for the status-page snapshot

# Coalesce hot-path full index rebuilds so a miss storm cannot rebuild once per packet.
_BRIDGE_IDX_REBUILD_MIN_INTERVAL_S = 1.0
_BRIDGE_IDX_LAST_REBUILD = [0.0]
_OPENBRIDGE_SYSTEMS = set()
_HBP_STREAM_CLAIMS = {}
_HBP_CLAIM_TIMEOUT_S = 1.0
_OBP_CLAIM_TIMEOUT_S = 1.0
_LATE_JOIN_TARGETS = {}
_LATE_JOIN_TIMEOUT_S = 3.0
# The RD985 sends its three activation headers at 0, 60 and 120 ms. IPSC2
# releases the running voice burst one 60 ms slot after the third header,
# while that activation call is still on the air.
_HYTERA_LATE_JOIN_ARM_S = 0.120
# A slot can release only after group hangtime, then the next admitted burst
# arrives on a 60 ms boundary. Keep the captured VHEAD through that boundary.
_HYTERA_DEFERRED_VHEAD_GRACE_S = 0.120
_LOOP_DIAG = {
    'claim_expired': 0,
    'short_resumes': 0,
    'lineage_reclaims': 0,
    'hbp_yields': 0,
    'obp_yields': 0,
}
_TERM_TOMBSTONES = {}
_TERM_TOMBSTONE_TTL_S = 5.0
CONTROL_BANS = ControlBanStore(logger=logger)


def _arm_late_join_target(system, slot, tgid, now):
    """Let a Hytera key-up join a talkgroup that is already in progress."""
    if CONFIG['SYSTEMS'].get(system, {}).get('MODE') != 'HYTERA':
        return False
    key = (system, slot, tgid)
    _LATE_JOIN_TARGETS[key] = {
        'armed_at': now,
        'stream_id': None,
    }
    if len(_LATE_JOIN_TARGETS) > 512:
        for old_key, entry in list(_LATE_JOIN_TARGETS.items()):
            if now - entry['armed_at'] >= _LATE_JOIN_TIMEOUT_S:
                _LATE_JOIN_TARGETS.pop(old_key, None)
    return True


def _late_join_active(system, slot, tgid, now, stream_id=None):
    key = (system, slot, tgid)
    entry = _LATE_JOIN_TARGETS.get(key)
    if entry is None:
        return False
    armed_at = entry['armed_at']
    if stream_id is not None:
        if entry['stream_id'] is None:
            entry['stream_id'] = stream_id
        elif entry['stream_id'] != stream_id:
            return False
    if now - armed_at < _HYTERA_LATE_JOIN_ARM_S:
        return False
    if now - armed_at >= _LATE_JOIN_TIMEOUT_S:
        _LATE_JOIN_TARGETS.pop(key, None)
        return False
    return True


def _late_join_wire_sequence(sequence, packet_count):
    """Reconstruct the running Hytera sequence from DMRD's low byte."""
    packet_index = max(0, int(packet_count) - 1)
    candidate = (packet_index & ~0xff) | int(sequence)
    if candidate < packet_index - 128:
        candidate += 256
    elif candidate > packet_index + 128 and candidate >= 256:
        candidate -= 256
    return candidate & 0xffffffff


def _hytera_deferred_vhead_valid(header_time, packet_time, group_hangtime):
    """Whether a contention-delayed RD985 header is still safe to replay."""
    return (packet_time - header_time) <= (
        float(group_hangtime) + _HYTERA_DEFERRED_VHEAD_GRACE_S + 0.000001)


def _active_hbp_stream_claim(stream_id, rf_src, now):
    """Return a fresh HBP owner without scanning every generated master."""
    key = (stream_id, rf_src)
    claim = _HBP_STREAM_CLAIMS.get(key)
    if claim is not None and now - claim[2] >= _HBP_CLAIM_TIMEOUT_S:
        _HBP_STREAM_CLAIMS.pop(key, None)
        _LOOP_DIAG['claim_expired'] += 1
        return None
    return claim


def _set_hbp_stream_claim(stream_id, rf_src, system, slot, now, terminal=False):
    key = (stream_id, rf_src)
    if terminal:
        current = _HBP_STREAM_CLAIMS.get(key)
        if current is not None and current[0] == system:
            _HBP_STREAM_CLAIMS.pop(key, None)
        return
    _HBP_STREAM_CLAIMS[key] = (system, slot, now)


def _is_tombstoned_term(key, data, now, sequence_expected=False):
    if sequence_expected:
        return False
    tombstone = _TERM_TOMBSTONES.get(key)
    if tombstone is None:
        return False
    if now - tombstone[1] > _TERM_TOMBSTONE_TTL_S:
        _TERM_TOMBSTONES.pop(key, None)
        return False
    return tombstone[0] == data


def _remember_term(key, data, now):
    _TERM_TOMBSTONES[key] = (data, now)
    if len(_TERM_TOMBSTONES) > 2048:
        expired = [
            old_key for old_key, value in _TERM_TOMBSTONES.items()
            if now - value[1] > _TERM_TOMBSTONE_TTL_S]
        for old_key in expired:
            _TERM_TOMBSTONES.pop(old_key, None)
        if len(_TERM_TOMBSTONES) > 2048:
            oldest = sorted(
                _TERM_TOMBSTONES,
                key=lambda old_key: _TERM_TOMBSTONES[old_key][1])
            for old_key in oldest[:-2048]:
                _TERM_TOMBSTONES.pop(old_key, None)


def _idx_add_bridge(bridge_name):
    """Add all entries for *bridge_name* into BRIDGE_IDX."""
    keys = set()
    for e in BRIDGES.get(bridge_name, ()):
        _key = (e['SYSTEM'], e['TS'], e['TGID'])
        keys.add(_key)
        if _key not in BRIDGE_IDX:
            BRIDGE_IDX[_key] = set()
        BRIDGE_IDX[_key].add(bridge_name)
    _BRIDGE_IDX_KEYS[bridge_name] = keys


def _idx_remove_bridge(bridge_name):
    """Remove all BRIDGE_IDX entries that reference *bridge_name*."""
    keys = _BRIDGE_IDX_KEYS.pop(bridge_name, None)
    if keys is None:
        # Compatibility/self-healing path for an index created by older code or
        # a test fixture. Normal runtime updates always use the reverse map.
        keys = {
            key for key, bridge_names in BRIDGE_IDX.items()
            if bridge_name in bridge_names
        }
    for _key in keys:
        bridge_names = BRIDGE_IDX.get(_key)
        if not bridge_names:
            continue
        bridge_names.discard(bridge_name)
        if not bridge_names:
            BRIDGE_IDX.pop(_key, None)


def _idx_replace_bridge(bridge_name):
    """Refresh BRIDGE_IDX for a single bridge (remove stale, add fresh entries)."""
    _idx_remove_bridge(bridge_name)
    _idx_add_bridge(bridge_name)


def rebuild_bridge_index():
    """Rebuild BRIDGE_IDX from scratch.  Call after bulk BRIDGES mutations."""
    global BRIDGE_IDX, _BRIDGE_IDX_KEYS
    _t0 = time()
    new_idx = {}
    new_keys = {}
    for _bname, _entries in BRIDGES.items():
        bridge_keys = set()
        for e in _entries:
            _key = (e['SYSTEM'], e['TS'], e['TGID'])
            bridge_keys.add(_key)
            if _key not in new_idx:
                new_idx[_key] = set()
            new_idx[_key].add(_bname)
        new_keys[_bname] = bridge_keys
    BRIDGE_IDX = new_idx
    _BRIDGE_IDX_KEYS = new_keys
    _BRIDGE_IDX_LAST_REBUILD[0] = time()
    _elapsed_ms = (_BRIDGE_IDX_LAST_REBUILD[0] - _t0) * 1000.0
    if _elapsed_ms >= 20.0:
        logger.info(
            '(DIAGNOSTICS) BRIDGE_IDX rebuild took %.1fms: %d keys / %d bridges',
            _elapsed_ms, len(BRIDGE_IDX), len(BRIDGES))
    else:
        logger.debug('(ROUTER) BRIDGE_IDX rebuilt: %d keys across %d bridges',
                     len(BRIDGE_IDX), len(BRIDGES))


def _maybe_rebuild_bridge_index_on_miss(system_name, slot, dst_id):
    """Full-scan fallback always; coalesce rebuilds during miss storms."""
    _ROUTE_STATS['index_misses'] += 1
    _ROUTE_STATS['fallbacks'] += 1
    _now = time()
    if (_now - _BRIDGE_IDX_LAST_REBUILD[0]) >= _BRIDGE_IDX_REBUILD_MIN_INTERVAL_S:
        logger.warning(
            '(%s) BRIDGE_IDX miss for key (%s, %s, %s) '
            '- falling back to full scan and rebuilding index',
            system_name, system_name, slot, int_id(dst_id))
        rebuild_bridge_index()
    else:
        logger.warning(
            '(%s) BRIDGE_IDX miss for key (%s, %s, %s) '
            '- falling back to full scan (rebuild throttled)',
            system_name, system_name, slot, int_id(dst_id))


def _publish_reactor_status(_now, _lag):
    """Write a small snapshot for the host status page. Called from the 5s diagnostic only."""
    _dir = _REACTOR_STATUS_DIR[0]
    if not _dir:
        return
    if not _REACTOR_WINDOW_START[0]:
        _REACTOR_WINDOW_START[0] = _now
    from rysen_trace import persist_reactor_status
    persist_reactor_status(_dir, {
        'lag_s': round(_lag, 3),
        'lag_worst_s': round(_REACTOR_LAG_WORST[0], 3),
        'interval_s': _REACTOR_LAG_INTERVAL,
        'keys': len(BRIDGE_IDX),
        'bridges': len(BRIDGES),
        'packets': _ROUTE_STATS['packets'],
        'index_hits': _ROUTE_STATS['index_hits'],
        'index_misses': _ROUTE_STATS['index_misses'],
        'fallbacks': _ROUTE_STATS['fallbacks'],
        'window_s': _ROUTE_STATS_INTERVAL,
        'window_age_s': int(_now - _REACTOR_WINDOW_START[0]),
        'updated_at': int(_now),
    })


def reactorLagCheck():
    """Looping diagnostic: warn when the Twisted reactor falls behind schedule."""
    _now = time()
    _lag = 0.0
    if _REACTOR_LAG_LAST[0] is not None:
        _actual = _now - _REACTOR_LAG_LAST[0]
        _lag = _actual - _REACTOR_LAG_INTERVAL
        if _lag > 0.5:
            logger.warning(
                '(DIAGNOSTICS) Reactor lag: %.3fs behind schedule '
                '(actual interval %.3fs vs expected %.1fs). '
                'Bridge index size: %d keys / %d bridges.',
                _lag, _actual, _REACTOR_LAG_INTERVAL,
                len(BRIDGE_IDX), len(BRIDGES))
    if _lag < 0.0:
        _lag = 0.0
    if _lag > _REACTOR_LAG_WORST[0]:
        _REACTOR_LAG_WORST[0] = _lag
    _REACTOR_LAG_LAST[0] = _now
    _publish_reactor_status(_now, _lag)


def _log_route_stats():
    """Periodically log routing index hit/miss counters (called from hot path)."""
    _now = time()
    if _now >= _ROUTE_STATS_NEXT_LOG[0]:
        logger.info(
            '(DIAGNOSTICS) Routing stats (last %.0fs): '
            'packets=%d idx_hits=%d idx_misses=%d fallbacks=%d '
            'bridges=%d idx_keys=%d claim_expired=%d short_resumes=%d '
            'lineage_reclaims=%d hbp_yields=%d obp_yields=%d',
            _ROUTE_STATS_INTERVAL,
            _ROUTE_STATS['packets'], _ROUTE_STATS['index_hits'],
            _ROUTE_STATS['index_misses'], _ROUTE_STATS['fallbacks'],
            len(BRIDGES), len(BRIDGE_IDX),
            _LOOP_DIAG['claim_expired'], _LOOP_DIAG['short_resumes'],
            _LOOP_DIAG['lineage_reclaims'], _LOOP_DIAG['hbp_yields'],
            _LOOP_DIAG['obp_yields'])
        _ROUTE_STATS['packets'] = 0
        _ROUTE_STATS['index_hits'] = 0
        _ROUTE_STATS['index_misses'] = 0
        _ROUTE_STATS['fallbacks'] = 0
        for _diag_key in _LOOP_DIAG:
            _LOOP_DIAG[_diag_key] = 0
        _REACTOR_LAG_WORST[0] = 0.0
        _REACTOR_WINDOW_START[0] = _now
        _ROUTE_STATS_NEXT_LOG[0] = _now + _ROUTE_STATS_INTERVAL


# Import Bridging rules
# Note: A stanza *must* exist for any MASTER or CLIENT configured in the main
# configuration file and listed as "active". It can be empty,
# but it has to exist.
def make_bridges(_rules):
    # Convert integer GROUP ID numbers from the config into hex strings
    # we need to send in the actual data packets.
    for _bridge in _rules:
        for _system in _rules[_bridge]:
            if _system['SYSTEM'] not in CONFIG['SYSTEMS']:
                sys.exit('ERROR: Conference bridge "{}" references a system named "{}" that is not enabled in the main configuration'.format(_bridge, _system['SYSTEM']))

            _system['TGID']       = bytes_3(_system['TGID'])
            for i, e in enumerate(_system['ON']):
                _system['ON'][i]  = bytes_3(_system['ON'][i])
            for i, e in enumerate(_system['OFF']):
                _system['OFF'][i] = bytes_3(_system['OFF'][i])
            _system['TIMEOUT']    = _system['TIMEOUT']*60
            if _system['ACTIVE'] == True:
                _system['TIMER']  = time() + _system['TIMEOUT']
            else:
                _system['TIMER']  = time()
        
       # if _bridge[0:1] == '#':
        #    continue
        
        for _confsystem in CONFIG['SYSTEMS']:
            #if _confsystem[0:3] == 'OBP':
            if not is_routing_master(CONFIG['SYSTEMS'][_confsystem]['MODE']):
                continue
            ts1 = False 
            ts2 = False
            for i,e in enumerate(_rules[_bridge]):
                if e['SYSTEM'] == _confsystem and e['TS'] == 1:
                    ts1 = True
                if e['SYSTEM'] == _confsystem and e['TS'] == 2:
                    ts2 = True
            if _bridge[0:1] != '#':
                _tmout = CONFIG['SYSTEMS'][_confsystem]['DEFAULT_UA_TIMER']
                if ts1 == False:
                    _rules[_bridge].append({'SYSTEM': _confsystem, 'TS': 1, 'TGID': bytes_3(int(_bridge)),'ACTIVE': False,'TIMEOUT': _tmout * 60,'TO_TYPE': 'ON','OFF': [],'ON': [bytes_3(int(_bridge)),],'RESET': [], 'TIMER': time(), 'LAZY': True})
                if ts2 == False:
                    _rules[_bridge].append({'SYSTEM': _confsystem, 'TS': 2, 'TGID': bytes_3(int(_bridge)),'ACTIVE': False,'TIMEOUT': _tmout * 60,'TO_TYPE': 'ON','OFF': [],'ON': [bytes_3(int(_bridge)),],'RESET': [], 'TIMER': time(), 'LAZY': True})
            else:
                _tmout = CONFIG['SYSTEMS'][_confsystem]['DEFAULT_UA_TIMER']
                if ts2 == False:
                    _rules[_bridge].append({'SYSTEM': _confsystem, 'TS': 2, 'TGID': bytes_3(9),'ACTIVE': False,'TIMEOUT': _tmout * 60,'TO_TYPE': 'ON','OFF': [bytes_3(4000)],'ON': [],'RESET': [], 'TIMER': time()})
    
    return _rules


def iter_routing_master_systems():
    """Yield system names that are bridge routing endpoints (MASTER / IPSC, not OBP)."""
    yield from _iter_routing_master_systems(CONFIG['SYSTEMS'])


def augment_bridges_for_masters():
    """After GENERATOR split, sync each bridge with all current routing masters.

    make_bridges() runs before SYSTEM/IPSC -> SYSTEM-0..N / IPSC-0..N expansion, so
    rules-based bridges may reference removed names and lack generated slots.
    Safe to call with GENERATOR 1 (no-op aside from stale entry cleanup).
    """
    _removed = 0
    _added = 0
    for _bridge in list(BRIDGES.keys()):
        _fresh = []
        for _entry in BRIDGES[_bridge]:
            if _entry['SYSTEM'] not in CONFIG['SYSTEMS']:
                _removed += 1
                logger.info('(ROUTER) Removed stale bridge entry %s / %s (system not in config)',
                            _bridge, _entry['SYSTEM'])
                continue
            _fresh.append(_entry)
        BRIDGES[_bridge] = _fresh

        # Parrot (TG 9990): keep rules-defined legs only (typically PARROT).
        if is_parrot_bridge(_bridge):
            continue

        try:
            _bridge_tgid = int(_bridge[1:]) if _bridge[0:1] == '#' else int(_bridge)
        except ValueError:
            continue

        for _confsystem in CONFIG['SYSTEMS']:
            if not is_routing_master(CONFIG['SYSTEMS'][_confsystem]['MODE']):
                continue
            ts1 = False
            ts2 = False
            for _entry in BRIDGES[_bridge]:
                if _entry['SYSTEM'] == _confsystem and _entry['TS'] == 1:
                    ts1 = True
                if _entry['SYSTEM'] == _confsystem and _entry['TS'] == 2:
                    ts2 = True
            _tmout = CONFIG['SYSTEMS'][_confsystem]['DEFAULT_UA_TIMER']
            if _bridge[0:1] != '#':
                if not ts1:
                    BRIDGES[_bridge].append({
                        'SYSTEM': _confsystem, 'TS': 1, 'TGID': bytes_3(_bridge_tgid),
                        'ACTIVE': False, 'TIMEOUT': _tmout * 60, 'TO_TYPE': 'ON',
                        'OFF': [], 'ON': [bytes_3(_bridge_tgid)], 'RESET': [],
                        'TIMER': time(), 'LAZY': True})
                    _added += 1
                if not ts2:
                    BRIDGES[_bridge].append({
                        'SYSTEM': _confsystem, 'TS': 2, 'TGID': bytes_3(_bridge_tgid),
                        'ACTIVE': False, 'TIMEOUT': _tmout * 60, 'TO_TYPE': 'ON',
                        'OFF': [], 'ON': [bytes_3(_bridge_tgid)], 'RESET': [],
                        'TIMER': time(), 'LAZY': True})
                    _added += 1
            elif not ts2:
                BRIDGES[_bridge].append({
                    'SYSTEM': _confsystem, 'TS': 2, 'TGID': bytes_3(9),
                    'ACTIVE': False, 'TIMEOUT': _tmout * 60, 'TO_TYPE': 'ON',
                    'OFF': [bytes_3(4000)], 'ON': [], 'RESET': [], 'TIMER': time()})
                _added += 1

    if _removed or _added:
        rebuild_bridge_index()
        logger.info('(ROUTER) Post-generator bridge augment: removed %s stale, added %s master slots',
                    _removed, _added)


def _ensure_master_on_legs(bridge_name, system):
    """Add missing UA ON legs for a routing master on a lazy STAT bridge.

    make_stat_bridge only creates OBP STAT legs; master ON legs are added on demand
    when this hotspot/IPSC actually keys or needs the TG.
    """
    if bridge_name not in BRIDGES or system not in CONFIG['SYSTEMS']:
        return False
    if not is_routing_master(CONFIG['SYSTEMS'][system]['MODE']):
        return False
    try:
        _tgid_i = int(bridge_name[1:]) if bridge_name[0:1] == '#' else int(bridge_name)
    except ValueError:
        return False
    _tgid_b = bytes_3(_tgid_i)
    _tmout = CONFIG['SYSTEMS'][system].get('DEFAULT_UA_TIMER', 10)
    if is_parrot_bridge(bridge_name):
        _tmout = 1
    # A static OFF leg already owns this system/slot/TG. Adding a parallel ON
    # leg would make the routing loop fan the same packet out twice. Only add a
    # UA leg when the slot has no leg of any type.
    _existing = {
        (_e['SYSTEM'], _e['TS'])
        for _e in BRIDGES[bridge_name]
        if _e['SYSTEM'] == system
    }
    _added = False
    for _ts in (1, 2):
        if (system, _ts) in _existing:
            continue
        BRIDGES[bridge_name].append({
            'SYSTEM': system, 'TS': _ts, 'TGID': _tgid_b,
            'ACTIVE': False, 'TIMEOUT': _tmout * 60, 'TO_TYPE': 'ON',
            'OFF': [], 'ON': [_tgid_b], 'RESET': [], 'TIMER': time(),
            'LAZY': True,
        })
        _added = True
    if _added:
        _idx_replace_bridge(bridge_name)
    return _added


def activate_ua_bridge_source(bridge_name, system, slot, tmout=None, peer_id=None):
    """Activate this master's UA slot on an existing bridge (e.g. direct TG 9990 PTT)."""
    if bridge_name not in BRIDGES:
        return False
    if system not in CONFIG['SYSTEMS']:
        return False
    _ensure_master_on_legs(bridge_name, system)
    if tmout is None:
        tmout = CONFIG['SYSTEMS'][system].get('DEFAULT_UA_TIMER')
        if tmout is None:
            for _entry in BRIDGES[bridge_name]:
                if _entry['SYSTEM'] == system and _entry['TS'] == slot:
                    _entry_timeout = _entry.get('TIMEOUT')
                    if isinstance(_entry_timeout, (int, float)) and _entry_timeout > 0:
                        tmout = max(1, int(_entry_timeout // 60))
                    break
        if tmout is None:
            tmout = 10
    if is_parrot_bridge(bridge_name):
        tmout = 1
    _timeout_s = tmout * 60
    _changed = False

    # A static subscribe creates bridge 9990 with only the hotspot leg. The
    # echo arrives later as a group call from PARROT and needs this return leg
    # before the first playback frame.
    if is_parrot_bridge(bridge_name) and _ensure_parrot_return_leg(bridge_name):
        _idx_replace_bridge(bridge_name)
        _changed = True

    # Parrot bridges are not pre-filled with every master — ensure the caller has a UA leg.
    if is_parrot_bridge(bridge_name):
        _has_leg = any(
            _e['SYSTEM'] == system and _e['TS'] == slot for _e in BRIDGES[bridge_name])
        if not _has_leg:
            try:
                _tgid = bytes_3(int(bridge_name))
            except ValueError:
                _tgid = bytes_3(PARROT_TG)
            BRIDGES[bridge_name].append({
                'SYSTEM': system, 'TS': slot, 'TGID': _tgid,
                'ACTIVE': True, 'TIMEOUT': _timeout_s, 'TO_TYPE': 'ON',
                'OFF': [], 'ON': [_tgid], 'RESET': [],
                'TIMER': time() + _timeout_s,
            })
            _idx_replace_bridge(bridge_name)
            _changed = True
            logger.info('(ROUTER) Bridge %s added UA leg for %s TS%s (parrot)',
                        bridge_name, system, slot)

    for _entry in BRIDGES[bridge_name]:
        if (_entry['SYSTEM'] == system and _entry['TS'] == slot
                and _entry['TO_TYPE'] != 'NONE'):
            _arm_late_join_target(
                system, slot, _entry['TGID'], time())
            if not _entry['ACTIVE']:
                _entry['ACTIVE'] = True
                _changed = True
                logger.info('(ROUTER) Bridge %s activated for %s TS%s', bridge_name, system, slot)
            # Always refresh TIMER locally; do not BRIDGE_SND on timer-only refresh —
            # pickle stalls the reactor under busy listen key-ups on active TGs.
            _entry['TIMER'] = time() + _timeout_s
    if _activate_linked_ipsc_legs(bridge_name, system, slot, _timeout_s, peer_id):
        _changed = True
    # Notify monitor only on real ACTIVE/topology change (not every PTT timer bump).
    if _changed:
        notify_bridge_table_updated()
    return _changed


def _activate_linked_ipsc_legs(bridge_name, source_system, slot, timeout_s, peer_id=None):
    """Optionally wake linked IPSC slot(s) when a hotspot keys a UA bridge (OPTIONS IPSC=).

    Returns True if any linked leg was newly activated (idle→active).
    """
    from bridge_helpers import activate_linked_bridge_legs
    _now = time()
    _activated = activate_linked_bridge_legs(
            BRIDGES, CONFIG['SYSTEMS'], bridge_name, source_system, slot, timeout_s, _now, peer_id)
    for _target in _activated:
        logger.info('(ROUTER) Bridge %s linked leg activated: %s TS%s (source %s)',
                    bridge_name, _target, slot, source_system)
    return bool(_activated)


#Make a single bridge - used for on-the-fly UA bridges
def make_single_bridge(_tgid,_sourcesystem,_slot,_tmout):
    _tgid_s = str(int_id(_tgid))
    if _tgid_s in BRIDGES:
        _idx_remove_bridge(_tgid_s)
    #Always a 1 min timeout for Echo
    if _tgid_s == '9990':
        _tmout = 1

    # Parrot: calling system UA leg + PARROT peer only — never every MASTER/IPSC.
    if is_parrot_talkgroup(int_id(_tgid)):
        BRIDGES[_tgid_s] = []
        if _slot == 1:
            BRIDGES[_tgid_s].append({
                'SYSTEM': _sourcesystem, 'TS': 1, 'TGID': _tgid, 'ACTIVE': True,
                'TIMEOUT': _tmout * 60, 'TO_TYPE': 'ON', 'OFF': [], 'ON': [_tgid],
                'RESET': [], 'TIMER': time() + (_tmout * 60)})
            BRIDGES[_tgid_s].append({
                'SYSTEM': _sourcesystem, 'TS': 2, 'TGID': _tgid, 'ACTIVE': False,
                'TIMEOUT': _tmout * 60, 'TO_TYPE': 'ON', 'OFF': [], 'ON': [_tgid],
                'RESET': [], 'TIMER': time()})
        else:
            BRIDGES[_tgid_s].append({
                'SYSTEM': _sourcesystem, 'TS': 2, 'TGID': _tgid, 'ACTIVE': True,
                'TIMEOUT': _tmout * 60, 'TO_TYPE': 'ON', 'OFF': [], 'ON': [_tgid],
                'RESET': [], 'TIMER': time() + (_tmout * 60)})
            BRIDGES[_tgid_s].append({
                'SYSTEM': _sourcesystem, 'TS': 1, 'TGID': _tgid, 'ACTIVE': False,
                'TIMEOUT': _tmout * 60, 'TO_TYPE': 'ON', 'OFF': [], 'ON': [_tgid],
                'RESET': [], 'TIMER': time()})
        if ('PARROT' in CONFIG['SYSTEMS']
                and CONFIG['SYSTEMS']['PARROT'].get('ENABLED')
                and _sourcesystem != 'PARROT'):
            BRIDGES[_tgid_s].append({
                'SYSTEM': 'PARROT', 'TS': 2, 'TGID': _tgid, 'ACTIVE': True,
                'TIMEOUT': 15, 'TO_TYPE': 'NONE', 'OFF': [], 'ON': [], 'RESET': [],
                'TIMER': time()})
        _idx_add_bridge(_tgid_s)
        notify_bridge_table_updated()
        return

    BRIDGES[_tgid_s] = []
    for _system in iter_routing_master_systems():
        if _system == _sourcesystem:
            if _slot == 1:
                BRIDGES[_tgid_s].append({'SYSTEM': _system, 'TS': 1, 'TGID': _tgid,'ACTIVE': True,'TIMEOUT': _tmout * 60,'TO_TYPE': 'ON','OFF': [],'ON': [_tgid,],'RESET': [], 'TIMER': time() + (_tmout * 60), 'LAZY': True})
                BRIDGES[_tgid_s].append({'SYSTEM': _system, 'TS': 2, 'TGID': _tgid,'ACTIVE': False,'TIMEOUT': _tmout * 60,'TO_TYPE': 'ON','OFF': [],'ON': [_tgid,],'RESET': [], 'TIMER': time(), 'LAZY': True})
            else:
                BRIDGES[_tgid_s].append({'SYSTEM': _system, 'TS': 2, 'TGID': _tgid,'ACTIVE': True,'TIMEOUT': _tmout * 60,'TO_TYPE': 'ON','OFF': [],'ON': [_tgid,],'RESET': [], 'TIMER': time() + (_tmout * 60), 'LAZY': True})
                BRIDGES[_tgid_s].append({'SYSTEM': _system, 'TS': 1, 'TGID': _tgid,'ACTIVE': False,'TIMEOUT': _tmout * 60,'TO_TYPE': 'ON','OFF': [],'ON': [_tgid,],'RESET': [], 'TIMER': time(), 'LAZY': True})
        else:
            BRIDGES[_tgid_s].append({'SYSTEM': _system, 'TS': 1, 'TGID': _tgid,'ACTIVE': False,'TIMEOUT': _tmout * 60,'TO_TYPE': 'ON','OFF': [],'ON': [_tgid,],'RESET': [], 'TIMER': time(), 'LAZY': True})
            BRIDGES[_tgid_s].append({'SYSTEM': _system, 'TS': 2, 'TGID': _tgid,'ACTIVE': False,'TIMEOUT': _tmout * 60,'TO_TYPE': 'ON','OFF': [],'ON': [_tgid,],'RESET': [], 'TIMER': time(), 'LAZY': True})

    for _system in CONFIG['SYSTEMS']:
        if _system[0:3] == 'OBP' and (int_id(_tgid) >= 59 and (int_id(_tgid) < 9990 or int_id(_tgid) > 9999)):
            BRIDGES[_tgid_s].append({'SYSTEM': _system, 'TS': 1, 'TGID': _tgid,'ACTIVE': True,'TIMEOUT': '','TO_TYPE': 'NONE','OFF': [],'ON': [],'RESET': [], 'TIMER': time()})
    _activate_linked_ipsc_legs(_tgid_s, _sourcesystem, _slot, _tmout * 60)
    # Keep routing index in sync
    _idx_add_bridge(_tgid_s)
    notify_bridge_table_updated()

#Make static bridge - used for on-the-fly relay bridges
def make_stat_bridge(_tgid):
    """Create a lazy STAT bridge: OBP STAT legs only.

    Master UA ON legs are added on demand via _ensure_master_on_legs /
    activate_ua_bridge_source (avoids 2*N_masters BRIDGE_IDX keys per discovered TG).
    """
    if is_parrot_talkgroup(int_id(_tgid)):
        return
    _tgid_s = str(int_id(_tgid))
    if _tgid_s in BRIDGES:
        _idx_remove_bridge(_tgid_s)
    BRIDGES[_tgid_s] = []
    for _system in CONFIG['SYSTEMS']:
        if _system[0:3] == 'OBP':
            BRIDGES[_tgid_s].append({'SYSTEM': _system, 'TS': 1, 'TGID': _tgid,'ACTIVE': True,'TIMEOUT': '','TO_TYPE': 'STAT','OFF': [],'ON': [],'RESET': [], 'TIMER': time()})
    # Keep routing index in sync
    _idx_add_bridge(_tgid_s)
        

_DIAL_A_TG = DIAL_A_TG
_DIAL_A_TG_BYTES = DIAL_A_TG_BYTES


def is_reflector_private_destination(int_dst_id):
    """Private-call dial-a-tg targets handled locally (never unit-voice bridged outward).

    Subscriber IDs (7 digits and hotspot ESSIDs, >= 1000000) are not reflectors.
    They are delivered by _forward_unit_voice(). This stays broad for talkgroup-sized
    IDs so dial-a-tg private calls do not leak onto that path.

    DMR numbering on SystemX (convention, not strict CPS):
      ≤5 digits — talkgroups (dial-a-tg link targets, max 99999)
      6 digits  — repeater radio IDs
      7 digits  — individual subscribers (and some 7-digit hotspots without SSID)
      9 digits  — hotspots with SSID suffix (intended; not always enforced in field)
    """
    if int_dst_id in (4000, 5000):
        return True
    if is_parrot_talkgroup(int_dst_id):
        return True
    if int_dst_id >= 9991 and int_dst_id <= 9999:
        return True
    if int_dst_id >= 5 and int_dst_id not in (8, 9) and int_dst_id <= 999999:
        return True
    return False


def _reflector_bridge_matches_group_call(bridge, int_dst_id):
    return reflector_bridge_matches_group_call(bridge, int_dst_id)


def _build_disconnect_say(system):
    """AMBE phrase list when a user-activated reflector link times out."""
    _lang = CONFIG['SYSTEMS'][system]['ANNOUNCEMENT_LANGUAGE']
    _say = [words[_lang]['silence'], words[_lang]['silence']]
    if CONFIG['SYSTEMS'][system]['DEFAULT_REFLECTOR'] > 0:
        _say.extend([
            words[_lang]['silence'], words[_lang]['linkedto'], words[_lang]['silence'],
            words[_lang]['to'], words[_lang]['silence'], words[_lang]['silence'],
        ])
        for number in str(CONFIG['SYSTEMS'][system]['DEFAULT_REFLECTOR']):
            _say.append(words[_lang][number])
            _say.append(words[_lang]['silence'])
    else:
        _say.append(words[_lang]['notlinked'])
    _say.append(words[_lang]['silence'])
    return _say


def make_default_reflector(reflector,_tmout,system):
    if is_invalid_dial_reflector(reflector):
        logger.warning('(REFLECTOR) Ignoring invalid default reflector %s for %s', reflector, system)
        return
    bridge = ''.join(['#',str(reflector)])
    #_tmout = CONFIG['SYSTEMS'][system]['DEFAULT_UA_TIMER']
    if bridge not in BRIDGES:
        BRIDGES[bridge] = []
        make_single_reflector(bytes_3(reflector),_tmout, system)
    bridgetemp = deque()
    for bridgesystem in BRIDGES[bridge]:
        if bridgesystem['SYSTEM'] == system and bridgesystem['TS'] == 2:
            bridgetemp.append({'SYSTEM': system, 'TS': 2, 'TGID': bytes_3(9),'ACTIVE': True,'TIMEOUT':  _tmout * 60,'TO_TYPE': 'OFF','OFF': [],'ON': [bytes_3(reflector),],'RESET': [], 'TIMER': time() + (_tmout * 60)})
        else:
            bridgetemp.append(bridgesystem)
            
        BRIDGES[bridge] = bridgetemp
    _idx_replace_bridge(bridge)

def static_tg_survives_single_mode_vterm(bridge, entry):
    """Always-on static TGs stay up when SINGLE_MODE sees a different group."""
    if not bridge or str(bridge)[:1] == '#':
        return False
    return entry.get('TO_TYPE') == 'OFF' and entry.get('ACTIVE') is True


def sticky_ua_survives_single_mode_vterm(bridge, system, entry, now=None):
    """Parked sticky last-TG stays up when another hotspot keys a different group."""
    if not bridge or str(bridge)[:1] == '#':
        return False
    if entry.get('TO_TYPE') != 'ON':
        return False
    return sticky_ua_holds_bridge(
        system, entry.get('TS'), entry.get('TGID'), now=now,
        sticky_ok=lambda pid, sys=system: peer_sticky_tg_enabled(sys, pid))


def update_system_bridge_timeouts(system, tmout_minutes):
    """Point this system's ON/OFF legs at a new RelinkTime without GEN_STAT rebuild."""
    try:
        timeout_s = int(tmout_minutes) * 60
    except (TypeError, ValueError):
        return 0
    if timeout_s < 0:
        return 0
    updated = 0
    for entries in BRIDGES.values():
        for entry in entries:
            if entry.get('SYSTEM') != system:
                continue
            if entry.get('TO_TYPE') not in ('ON', 'OFF'):
                continue
            if entry.get('TIMEOUT') == timeout_s:
                continue
            entry['TIMEOUT'] = timeout_s
            updated += 1
    return updated


def _make_static_bridge_shell(tgid_b):
    """Create only the upstream legs needed by a new static talkgroup.

    The old path called make_single_bridge(), which preallocated two inactive
    legs for every routing master. A few dozen statics therefore left tens of
    thousands of permanent entries for rule_timer_loop to scan. Static peers
    are appended by make_static_tg(); any later UA master is added lazily by
    activate_ua_bridge_source().
    """
    tgid_i = int_id(tgid_b)
    bridge_name = str(tgid_i)
    if bridge_name in BRIDGES:
        _idx_remove_bridge(bridge_name)
    BRIDGES[bridge_name] = []
    if tgid_i >= 59 and (tgid_i < 9990 or tgid_i > 9999):
        for system in CONFIG['SYSTEMS']:
            if not system.startswith('OBP'):
                continue
            BRIDGES[bridge_name].append({
                'SYSTEM': system, 'TS': 1, 'TGID': tgid_b,
                'ACTIVE': True, 'TIMEOUT': '', 'TO_TYPE': 'NONE',
                'OFF': [], 'ON': [], 'RESET': [], 'TIMER': time(),
            })
    _idx_add_bridge(bridge_name)


def make_static_tg(tg, ts, _tmout, system):
    #_tmout = CONFIG['SYSTEMS'][system]['DEFAULT_UA_TIMER']
    tg_s = str(tg)
    tgid_b = bytes_3(tg)
    static_entry = {
        'SYSTEM': system, 'TS': ts, 'TGID': tgid_b,
        'ACTIVE': True, 'TIMEOUT': _tmout * 60, 'TO_TYPE': 'OFF',
        'OFF': [], 'ON': [tgid_b], 'RESET': [],
        'TIMER': time() + (_tmout * 60), 'LAZY': True,
    }
    if tg_s not in BRIDGES:
        _make_static_bridge_shell(tgid_b)
    else:
        # make_bridges()/post-generator augmentation mark their synthetic
        # inactive master legs LAZY. A configured static owns only the systems
        # that request it, so discard that startup mesh immediately while
        # preserving explicit rule legs and any active demand-added route.
        BRIDGES[tg_s] = [
            entry for entry in BRIDGES[tg_s]
            if not (
                entry.get('LAZY')
                and entry.get('TO_TYPE') == 'ON'
                and not entry.get('ACTIVE'))
        ]
    bridgetemp = deque()
    matched = False
    for bridgesystem in BRIDGES[tg_s]:
        if bridgesystem['SYSTEM'] == system and bridgesystem['TS'] == ts:
            if not matched:
                replacement = dict(static_entry)
                replacement['LAZY'] = bridgesystem.get('LAZY', False)
                bridgetemp.append(replacement)
                matched = True
        else:
            bridgetemp.append(bridgesystem)
    if not matched:
        bridgetemp.append(static_entry)
        logger.info('(OPTIONS) Added static TG %s TS%s leg for %s (bridge existed without slot)',
                    tg_s, ts, system)
    BRIDGES[tg_s] = bridgetemp
    if is_parrot_talkgroup(tg):
        _ensure_parrot_return_leg(tg_s)
    _idx_replace_bridge(tg_s)


def _ensure_parrot_return_leg(bridge_name):
    """Index an active PARROT TS2 leg so a group-call echo can route back.

    make_single_bridge() adds this leg only when bridge 9990 does not exist.
    Z3DMR subscribes with TS2_1=9990 first, and that static shell has no
    PARROT source, so every echo frame misses (PARROT, 2, 9990).
    """
    if bridge_name not in BRIDGES:
        return False
    parrot = (CONFIG.get('SYSTEMS') or {}).get('PARROT') or {}
    if not parrot.get('ENABLED'):
        return False
    try:
        tgid = bytes_3(int(str(bridge_name).lstrip('#')))
    except (TypeError, ValueError):
        tgid = bytes_3(PARROT_TG)
    for entry in BRIDGES[bridge_name]:
        if entry.get('SYSTEM') != 'PARROT' or int(entry.get('TS') or 0) != 2:
            continue
        changed = False
        if entry.get('TGID') != tgid:
            entry['TGID'] = tgid
            changed = True
        if not entry.get('ACTIVE'):
            entry['ACTIVE'] = True
            changed = True
        if entry.get('TO_TYPE') != 'NONE':
            entry['TO_TYPE'] = 'NONE'
            changed = True
        return changed
    BRIDGES[bridge_name].append({
        'SYSTEM': 'PARROT', 'TS': 2, 'TGID': tgid, 'ACTIVE': True,
        'TIMEOUT': 15, 'TO_TYPE': 'NONE', 'OFF': [], 'ON': [], 'RESET': [],
        'TIMER': time(),
    })
    return True


def _drop_unsubscribed_ua_legs(system, peer_id, removed):
    """Deactivate this peer's keyed UA leg when nobody else still owns it.

    A rules or shared static leg (TO_TYPE OFF) stays up. The departing peer is
    muted separately, so a shared talkgroup does not go silent for everyone.
    """
    if not removed or peer_id is None or not isinstance(globals().get('BRIDGES'), dict):
        return
    now = time()
    touched = set()
    for slot, tgid in removed:
        name = str(int(tgid))
        entries = BRIDGES.get(name)
        if not entries or name[:1] == '#':
            continue
        sub_map = globals().get('SUB_MAP') or {}
        if (other_peer_has_sub_map_tg(
                sub_map, system, slot, tgid, except_peer_id=peer_id)
                or other_peer_has_dynamic_tg(
                    system, slot, tgid, except_peer_id=peer_id)):
            continue
        for entry in entries:
            if (entry.get('SYSTEM') != system
                    or int(entry.get('TS') or 2) != int(slot)):
                continue
            if entry.get('TO_TYPE') != 'ON' or not entry.get('ACTIVE'):
                continue
            entry['ACTIVE'] = False
            entry['TIMER'] = now
            touched.add(name)
    for name in touched:
        _idx_replace_bridge(name)

def reset_static_tg(tg,ts,_tmout,system,except_peer_id=None):
    #_tmout = CONFIG['SYSTEMS'][system]['DEFAULT_UA_TIMER']
    if str(tg) not in BRIDGES:
        logger.debug('(OPTIONS) reset_static_tg skipped, missing bridge %s for %s TS%s', tg, system, ts)
        return
    # Last static peer leaving must not mute radios that still have this TG as
    # UA.  SUB_MAP is only subscriber-location history (retained for up to a
    # day), not proof of a live Hytera dynamic.  Treating it as membership left
    # removed RD985 statics active on their old slot, so later dynamics on the
    # other slot were routed to both/wrong slots.  Hytera dynamics have explicit
    # peer membership and must use that authoritative state.
    _runtime_config = globals().get('CONFIG', {})
    _system_mode = (
        _runtime_config.get('SYSTEMS', {}).get(system, {}).get('MODE')
        if isinstance(_runtime_config, dict) else None)
    keep_ua = (
        (_system_mode != 'HYTERA'
         and other_peer_has_sub_map_tg(
             SUB_MAP, system, ts, tg, except_peer_id=except_peer_id))
        or other_peer_has_dynamic_tg(
            system, ts, tg, except_peer_id=except_peer_id))
    bridgetemp = deque()
    matched = False
    for bridgesystem in BRIDGES[str(tg)]:
        if bridgesystem['SYSTEM'] == system and bridgesystem['TS'] == ts:
            if not matched:
                bridgetemp.append({
                    'SYSTEM': system, 'TS': ts, 'TGID': bytes_3(tg),
                    'ACTIVE': keep_ua, 'TIMEOUT': _tmout * 60, 'TO_TYPE': 'ON',
                    'OFF': [], 'ON': [bytes_3(tg),], 'RESET': [],
                    'TIMER': time() + (_tmout * 60),
                    'LAZY': bridgesystem.get('LAZY', True),
                })
                matched = True
        else:
            bridgetemp.append(bridgesystem)
        
    BRIDGES[str(tg)] = bridgetemp
    _idx_replace_bridge(str(tg))

def reset_default_reflector(reflector,_tmout,system):
    try:
        reflector = int(reflector)
    except (TypeError, ValueError):
        return
    if reflector <= 0 or is_invalid_dial_reflector(reflector):
        return
    bridge = ''.join(['#',str(reflector)])
    #_tmout = CONFIG['SYSTEMS'][system]['DEFAULT_UA_TIMER']
    if bridge not in BRIDGES:
        BRIDGES[bridge] = []
        make_single_reflector(bytes_3(reflector),_tmout, system)
    bridgetemp = deque()
    for bridgesystem in BRIDGES[bridge]:
        if bridgesystem['SYSTEM'] == system and bridgesystem['TS'] == 2:
            bridgetemp.append({'SYSTEM': system, 'TS': 2, 'TGID': bytes_3(9),'ACTIVE': False,'TIMEOUT':  _tmout * 60,'TO_TYPE': 'ON','OFF': [],'ON': [bytes_3(reflector),],'RESET': [], 'TIMER': time() + (_tmout * 60)})
        else:
            bridgetemp.append(bridgesystem)
        BRIDGES[bridge] = bridgetemp
    _idx_replace_bridge(bridge)

def make_single_reflector(_tgid,_tmout,_sourcesystem):
    if is_parrot_talkgroup(int_id(_tgid)):
        logger.warning('(REFLECTOR) Refusing parrot TG 9990 as dial-a-tg reflector for %s',
                       _sourcesystem)
        return
    if is_invalid_dial_reflector(int_id(_tgid)):
        logger.warning('(REFLECTOR) Refusing to create invalid dial reflector #9 for %s', _sourcesystem)
        return
    _tgid_s = str(int_id(_tgid))
    _bridge = ''.join(['#',_tgid_s])
    #1 min timeout for echo
    if _tgid_s == '9990':
        _tmout = 1
    BRIDGES[_bridge] = []
    for _system in iter_routing_master_systems():
        if _system == _sourcesystem:
            BRIDGES[_bridge].append({'SYSTEM': _system, 'TS': 2, 'TGID': bytes_3(9),'ACTIVE': True,'TIMEOUT':  _tmout * 60,'TO_TYPE': 'ON','OFF': [],'ON': [_tgid,],'RESET': [], 'TIMER': time() + (_tmout * 60)})
        else:
            BRIDGES[_bridge].append({'SYSTEM': _system, 'TS': 2, 'TGID': bytes_3(9),'ACTIVE': False,'TIMEOUT':  CONFIG['SYSTEMS'][_system]['DEFAULT_UA_TIMER'] * 60,'TO_TYPE': 'ON','OFF': [],'ON': [_tgid,],'RESET': [], 'TIMER': time()})
    for _system in CONFIG['SYSTEMS']:
        if _system[0:3] == 'OBP' and (int_id(_tgid) >= 59 and (int_id(_tgid) < 9990 or int_id(_tgid) > 9999)):
            BRIDGES[_bridge].append({'SYSTEM': _system, 'TS': 1, 'TGID': _tgid,'ACTIVE': True,'TIMEOUT': '','TO_TYPE': 'NONE','OFF': [],'ON': [],'RESET': [], 'TIMER': time()})
    # Keep routing index in sync
    _idx_add_bridge(_bridge)

def _prepare_bridge_reset(system):
    # Only stanza defaults survive MASTER reuse. The live lists include peer OPTIONS.
    cfg = CONFIG['SYSTEMS'][system]
    defaults = set()
    if cfg.get('MODE') == 'MASTER':
        slots = ts_lists_from_options(cfg.get('_default_options'))
        defaults = {(str(tg), ts, bytes_3(tg)) for ts, groups in enumerate(slots, 1)
                    for tg in _static_group_ids(groups)}
    _bridgestemp = {}
    _bridgetemp = {}
    for _bridge in BRIDGES:
        for _bridgesystem in BRIDGES[_bridge]:
            if (_bridgesystem['SYSTEM'] != system
                    or (_bridgesystem['TO_TYPE'] == 'OFF'
                        and (_bridge, _bridgesystem['TS'], _bridgesystem['TGID']) in defaults)):
                if _bridge not in _bridgestemp:
                    _bridgestemp[_bridge] = []
                _bridgestemp[_bridge].append(_bridgesystem)
            else:
                if _bridge not in _bridgestemp:
                    _bridgestemp[_bridge] = []
                _bridgestemp[_bridge].append({
                    'SYSTEM': system,
                    'TS': _bridgesystem['TS'],
                    'TGID': _bridgesystem['TGID'],
                    'ACTIVE': False,
                    'TIMEOUT': _bridgesystem['TIMEOUT'],
                    'TO_TYPE': _bridgesystem['TO_TYPE'],
                    'OFF': list(_bridgesystem['OFF']),
                    'ON': (list(_bridgesystem['ON']) if _bridgesystem['ON']
                           else ([] if _bridge[0:1] == '#' else [_bridgesystem['TGID']])),
                    'RESET': list(_bridgesystem['RESET']),
                    'TIMER': time() + _bridgesystem['TIMEOUT'],
                })
            
    return _bridgestemp


def clear_default_reflectors(system):
    """Deactivate stale default (TO_TYPE OFF) dial reflectors on one MASTER slot."""
    if clear_default_reflectors_for_system(BRIDGES, system):
        rebuild_bridge_index()
        logger.info('(REFLECTOR) Cleared stale default reflector(s) for %s', system)


def reset_dynamic_reflectors(system):
    """Deactivate dial-a-tg reflector links (TO_TYPE ON, bridge name #...) for one MASTER.

    Default reflector bridges (TO_TYPE OFF) are cleared by clear_default_reflectors().
    """
    _changed = False
    for _bridge in BRIDGES:
        if _bridge[0:1] != '#':
            continue
        for _sys in BRIDGES[_bridge]:
            if _sys['SYSTEM'] != system or _sys['TO_TYPE'] != 'ON':
                continue
            if _sys['ACTIVE']:
                _sys['ACTIVE'] = False
                _sys['TIMER'] = time()
                clear_reflector_link_owner(_sys)
                _changed = True
                logger.info('(REFLECTOR) Cleared dynamic dial-a-tg link %s for %s', _bridge, system)
    return _changed


def disconnect_dial_reflectors(system):
    """Deactivate all # reflector bridges for one MASTER (private call 4000 disconnect)."""
    _changed = False
    for _bridge in BRIDGES:
        if _bridge[0:1] != '#':
            continue
        for _sys in BRIDGES[_bridge]:
            if _sys['SYSTEM'] != system:
                continue
            if _sys['ACTIVE']:
                _sys['ACTIVE'] = False
                _sys['TIMER'] = time()
                clear_reflector_link_owner(_sys)
                _changed = True
                logger.info('(REFLECTOR) Disconnect (4000): deactivated %s for %s', _bridge, system)
    return _changed


def deactivate_user_activated_bridges(system):
    """Deactivate numeric user-activated bridge legs (TO_TYPE ON) for one routing system."""
    _changed = False
    for _bridge in BRIDGES:
        if _bridge[0:1] == '#':
            continue
        for _sys in BRIDGES[_bridge]:
            if (_sys['SYSTEM'] == system and _sys['ACTIVE']
                    and _sys['TO_TYPE'] == 'ON'):
                _sys['ACTIVE'] = False
                _sys['TIMER'] = time()
                _changed = True
                logger.info('(UA) Selfcare disconnect: deactivated bridge %s for %s',
                            _bridge, system)
    return _changed


def selfcare_disconnect(source_system, peer_id=None):
    """Drop dial-a-tg and user-activated links for one hotspot.

    Other radios on the same MASTER keep their dynamics. peer_id None still
    clears the whole system (legacy dashboard path without a peer).
    """
    if peer_id:
        changed, dropped = deactivate_peer_dynamic_bridges(
            BRIDGES, SUB_MAP, source_system, peer_id)
        clear_sub_map_for_peer(peer_id)
        if dropped:
            changed = (
                deactivate_linked_ipsc_bridge_legs(
                    BRIDGES, CONFIG['SYSTEMS'], source_system, peer_id,
                    bridge_names=dropped)
                or changed)
    else:
        changed = disconnect_dial_reflectors(source_system)
        changed = deactivate_user_activated_bridges(source_system) or changed
        if deactivate_linked_ipsc_bridge_legs(
                BRIDGES, CONFIG['SYSTEMS'], source_system, peer_id):
            changed = True
        clear_sub_map_for_system(source_system)
    if changed:
        notify_bridge_table_updated()
    logger.info('(SELF SERVICE) Dynamic links cleared for %s (peer %s)',
                source_system, int_id(peer_id) if peer_id else 'n/a')


def _block_peer_active_streams(system, peer_id):
    """Mute this peer for the live HBP stream(s) until that over's VTERM.

    Incoming RX counts: STATUS RX_PEER is the talker, not the listener.
    Outgoing TX still terminates the local RX slot so routing stops.
    """
    runtime = systems.get(system)
    status = getattr(runtime, 'STATUS', {}) if runtime is not None else {}
    now = time()
    blocked = 0
    seen = set()
    for slot, stream in status.items():
        if not isinstance(slot, int) or not isinstance(stream, dict):
            continue
        this_is_talker = stream.get('RX_PEER') == peer_id
        candidates = []
        rx_id = stream.get('RX_STREAM_ID')
        tx_id = stream.get('TX_STREAM_ID')
        if rx_id and stream.get('RX_TYPE') != HBPF_SLT_VTERM:
            candidates.append(rx_id)
        if (tx_id and stream.get('TX_TYPE', HBPF_SLT_VTERM) != HBPF_SLT_VTERM
                and tx_id not in candidates):
            candidates.append(tx_id)
        for stream_id in candidates:
            stream_key = (slot, stream_id)
            if not stream_id or stream_key in seen:
                continue
            seen.add(stream_key)
            drop_peer_stream(
                system, peer_id, stream_id, slot=slot, now=now)
            blocked += 1
        if this_is_talker and rx_id and stream.get('RX_TYPE') != HBPF_SLT_VTERM:
            stream['RX_TYPE'] = HBPF_SLT_VTERM
            stream['RX_TIME'] = now
    return blocked


def _control_stream_is_dropped(system, peer_id, stream_id, slot=None, now=None,
                               frame_type=None, dtype_vseq=None):
    return stream_is_dropped(
        system, peer_id, stream_id, slot=slot, now=now,
        frame_type=frame_type, dtype_vseq=dtype_vseq)


def drop_peer_call(system, peer_id):
    """Mute this peer's current over (TX or RX) until that stream_id ends."""
    blocked = _block_peer_active_streams(system, peer_id)
    clear_sub_map_for_peer(peer_id)
    notify_bridge_table_updated()
    logger.info('(CONTROL) Dropped %s active stream(s) for peer %s on %s',
                blocked, int_id(peer_id), system)
    return blocked


def kick_hotspot_peer(system, peer_id):
    """Close and remove one connected peer without disturbing its stanza."""
    syscfg = CONFIG.get('SYSTEMS', {}).get(system) or {}
    peers = syscfg.get('PEERS') or {}
    peer = peers.get(peer_id)
    runtime = systems.get(system)
    if peer is None or runtime is None:
        return False
    _block_peer_active_streams(system, peer_id)
    if syscfg.get('MODE') == 'IPSC':
        runtime._remove_ipsc_peer(peer_id)
        logger.warning('(CONTROL) Kicked IPSC peer %s from %s',
                       int_id(peer_id), system)
        return True
    selfcare_disconnect(system, peer_id)
    try:
        runtime.send_peer(peer_id, b''.join([MSTCL, peer_id]))
    except Exception as err:
        logger.warning('(CONTROL) MSTCL failed for peer %s on %s: %s',
                       int_id(peer_id), system, err)
    peers.pop(peer_id, None)
    forget_peer_rx_state(system, peer_id)
    mark_options_dirty(CONFIG)
    if not peers:
        if '_default_options' in syscfg:
            syscfg['OPTIONS'] = syscfg['_default_options']
        else:
            syscfg.pop('OPTIONS', None)
        syscfg['_reset'] = True
        reset_slot_voice_ident(syscfg)
    publish_master_static_bridges(system)
    logger.warning('(CONTROL) Kicked hotspot peer %s from %s',
                   int_id(peer_id), system)
    return True


def ban_hotspot_radio(radio_id, duration_seconds=300, reason=''):
    """Persist a host-wide Radio-ID ban and kick every matching ESSID session."""
    entry = CONTROL_BANS.ban(
        radio_id, duration_seconds=duration_seconds, reason=reason)
    target = control_radio_id_core(radio_id)
    matches = []
    for system, syscfg in CONFIG.get('SYSTEMS', {}).items():
        if syscfg.get('MODE') not in ('MASTER', 'IPSC'):
            continue
        for peer_id, peer in list((syscfg.get('PEERS') or {}).items()):
            peer_radio = peer.get('RADIO_ID')
            if peer_radio in (None, False, ''):
                peer_radio = int_id(peer_id)
            if control_radio_id_core(peer_radio) == target:
                matches.append((system, peer_id))
    entry['kicked'] = sum(
        1 for system, peer_id in matches
        if kick_hotspot_peer(system, peer_id))
    logger.warning('(CONTROL) Banned radio %s for %ss: %s',
                   entry['radio_id'], duration_seconds, reason or 'no reason')
    return entry


def unban_hotspot_radio(radio_id):
    removed = CONTROL_BANS.unban(radio_id)
    logger.warning('(CONTROL) Unban radio %s: %s',
                   radio_id, 'removed' if removed else 'not present')
    return removed


def peer_has_static_tg(system, peer_id, slot, tgid):
    """Whether this exact peer (not merely its shared stanza) owns a static."""
    syscfg = CONFIG.get('SYSTEMS', {}).get(system, {})
    ts1, ts2 = ts_lists_from_options(peer_own_options(syscfg, peer_id))
    groups = ts1 if int(slot or 2) == 1 else ts2
    return str(int(tgid)) in groups


def peer_has_any_static_tgs(system, peer_id):
    """True when this hotspot's OPTIONS or cfg defaults list a static.

    Do not read live TS1_STATIC/TS2_STATIC — on a shared MASTER those are
    the union of every connected peer.
    """
    syscfg = CONFIG.get('SYSTEMS', {}).get(system, {})
    ts1, ts2 = ts_lists_from_options(peer_own_options(syscfg, peer_id))
    if ts1 or ts2:
        return True
    if syscfg:
        ensure_master_default_options(syscfg)
    d1, d2 = ts_lists_from_options(syscfg.get('_default_options'))
    return bool(d1 or d2)


def peer_ua_timer_minutes(system, peer_id):
    """This hotspot's TIMER/RelinkTime, else stanza DEFAULT_UA_TIMER, else 10."""
    syscfg = CONFIG.get('SYSTEMS', {}).get(system, {})
    minutes = ua_timer_minutes_from_options(peer_own_options(syscfg, peer_id))
    if minutes is None:
        minutes = ua_timer_minutes(syscfg)
    if minutes is None:
        return 10
    return minutes


def _sticky_explicitly_disabled(system, peer_id):
    """True when OPTIONS/statics turned sticky off, not merely omitted."""
    if peer_has_any_static_tgs(system, peer_id):
        return True
    syscfg = CONFIG.get('SYSTEMS', {}).get(system, {})
    if sticky_flag_from_options(peer_own_options(syscfg, peer_id)) is False:
        return True
    peer = (syscfg.get('PEERS') or {}).get(peer_id) if peer_id else None
    return bool(peer is not None and peer.get('STICKY') is False)


def _expire_sticky_membership_if_disabled(system, peer_id):
    """When sticky no longer applies, start RelinkTime on open UA memberships."""
    if peer_sticky_tg_enabled(system, peer_id):
        return
    if _sticky_explicitly_disabled(system, peer_id):
        forget_sticky_last_tg(peer_id)
    minutes = peer_ua_timer_minutes(system, peer_id)
    filled = expire_open_peer_dynamic_tgs(
        system, peer_id, time() + minutes * 60)
    if filled:
        logger.info(
            '(OPTIONS) %s - Peer %s sticky off; %s UA TG(s) now use RelinkTime',
            system, int_id(peer_id), filled)


def _sync_peer_sticky_membership(system, peer_id):
    """Expire or unexpire live UA rows to match whether sticky applies now."""
    if peer_sticky_tg_enabled(system, peer_id):
        peer = _peer_record(system, peer_id)
        if peer is not None and peer.get('_STICKY_RESTORE'):
            restored = restore_peer_sticky_last_tgs(system, peer_id)
            if restored > 0 or not sticky_last_tgs(peer_id):
                peer['_STICKY_RESTORE'] = False
        last = sticky_last_tgs(peer_id)
        kept = collapse_peer_dynamic_tgs_to_last_slot(system, peer_id, last)
        if not last:
            for slot, tgid in peer_remembered_dynamic_tgs(system, peer_id):
                remember_sticky_last_tg(peer_id, slot, tgid)
        if kept:
            logger.debug(
                '(OPTIONS) %s - Peer %s sticky on; last-TG slot(s) held',
                system, int_id(peer_id))
        return
    _expire_sticky_membership_if_disabled(system, peer_id)


def _apply_peer_sticky_from_options(system, peer_id, options_str):
    """Parse STICKY= onto the peer now and expire UA rows if sticky is off."""
    syscfg = CONFIG.get('SYSTEMS', {}).get(system, {})
    peer = (syscfg.get('PEERS') or {}).get(peer_id) if peer_id else None
    if peer is not None:
        flag = sticky_flag_from_options(options_str)
        if flag is None:
            peer.pop('STICKY', None)
        else:
            peer['STICKY'] = flag
    _sync_peer_sticky_membership(system, peer_id)


def peer_sticky_tg_enabled(system, peer_id):
    """Sticky last-TG only when this peer has no statics and sticky is on."""
    if not peer_id:
        return False
    syscfg = CONFIG.get('SYSTEMS', {}).get(system, {})
    peer_cfg = (syscfg.get('PEERS') or {}).get(peer_id)
    options = peer_own_options(syscfg, peer_id)
    flag = sticky_flag_from_options(options)
    if flag is not None:
        overlay = dict(peer_cfg or {})
        overlay['STICKY'] = flag
        peer_cfg = overlay
    return sticky_tg_enabled(
        syscfg, peer_cfg, peer_has_any_static_tgs(system, peer_id))


def _remember_source_dynamic_tg(system, peer_id, slot, tgid, pkt_time, timeout_s):
    """Record UA membership; sticky peers never expire or mute after RelinkTime."""
    sticky = peer_sticky_tg_enabled(system, peer_id)
    expires_at = None
    if not sticky and timeout_s is not None:
        try:
            expires_at = pkt_time + float(timeout_s)
        except (TypeError, ValueError):
            expires_at = pkt_time
    remember_peer_dynamic_tg(
        system, peer_id, slot, tgid,
        expires_at=expires_at, exclusive_slot=sticky)
    if sticky:
        remember_sticky_last_tg(peer_id, slot, tgid)
    elif _sticky_explicitly_disabled(system, peer_id):
        forget_sticky_last_tg(peer_id, slot)
    else:
        peer = _peer_record(system, peer_id)
        if peer is not None and peer.get('_STICKY_RESTORE'):
            remember_sticky_last_tg(peer_id, slot, tgid)


def restore_peer_sticky_last_tgs(system, peer_id):
    """Re-park this hotspot on its last sticky TG after a Pi-Star reconnect.

    Last-TG is keyed by hotspot ID, not SYSTEM-N, so a generator-slot move
    still comes back on the same talkgroup. 4000 / DISC / statics skip this.
    """
    if peer_id is None or not system:
        return 0
    if not peer_sticky_tg_enabled(system, peer_id):
        return 0
    last = sticky_last_tgs(peer_id)
    if not last:
        return 0
    syscfg = CONFIG.get('SYSTEMS', {}).get(system) or {}
    restored = 0
    timeout = peer_ua_timer_minutes(system, peer_id)
    for slot, tgid in last.items():
        item = (int(slot), int(tgid))
        if peer_has_static_tg(system, peer_id, slot, tgid):
            continue
        if not should_remember_peer_dynamic_tg(syscfg, tgid):
            continue
        name = str(item[1])
        tgid_b = bytes_3(item[1])
        if name not in BRIDGES:
            make_single_bridge(tgid_b, system, item[0], timeout)
        else:
            activate_ua_bridge_source(
                name, system, item[0], tmout=timeout, peer_id=peer_id)
        remember_peer_dynamic_tg(
            system, peer_id, item[0], item[1],
            expires_at=None, exclusive_slot=True)
        restored += 1
    if restored:
        logger.info(
            '(STICKY_TG) Restored %s last TG(s) for peer %s on %s',
            restored, int_id(peer_id), system)
        notify_bridge_table_updated()
    return restored


def _ensure_runtime_globals():
    """Import twin (`import bridge_master`) has no CONFIG; bind the live process."""
    bind_runtime_globals(target=sys.modules[__name__])


def _runtime_config():
    _ensure_runtime_globals()
    cfg = globals().get('CONFIG')
    if isinstance(cfg, dict):
        return cfg
    live = runtime_bridge_module()
    cfg = getattr(live, 'CONFIG', None) if live is not None else None
    return cfg if isinstance(cfg, dict) else {}


def _peer_record(system, peer_id):
    syscfg = _runtime_config().get('SYSTEMS', {}).get(system) or {}
    return (syscfg.get('PEERS') or {}).get(peer_id) if peer_id else None


def _complete_sticky_login_restore(system, peer_id):
    """Restore now if sticky is already known; else wait for the first OPTIONS."""
    restored = restore_peer_sticky_last_tgs(system, peer_id)
    peer = _peer_record(system, peer_id)
    if peer is None:
        return restored
    peer['_STICKY_RESTORE'] = restored == 0 and bool(sticky_last_tgs(peer_id))
    return restored


def _static_group_ids(value):
    """Talkgroup numbers from a published static list. Drops blanks and 0."""
    if value in (None, False, ''):
        return []
    parts = value if isinstance(value, (list, tuple)) else str(value).split(',')
    groups = []
    for part in parts:
        text = str(part).strip()
        if not text.isdigit():
            continue
        tgid = int(text)
        if tgid <= 0 or tgid >= 16777215:
            continue
        groups.append(tgid)
    return groups


def _slot_status(system, slot):
    registry = globals().get('systems')
    if not isinstance(registry, dict):
        return None
    inst = registry.get(system)
    status = getattr(inst, 'STATUS', None)
    if not isinstance(status, dict):
        return None
    slot_status = status.get(slot)
    if not isinstance(slot_status, dict):
        return None
    return slot_status


def _release_slot_hangtime(system, slot, next_groups=()):
    """Allow the next wanted static frame without falsifying stream timestamps."""
    slot_status = _slot_status(system, slot)
    if slot_status is None:
        return
    syscfg = _runtime_config().get('SYSTEMS', {}).get(system, {})
    try:
        group_hangtime = max(0.0, float(syscfg.get('GROUP_HANGTIME', 0)))
    except (TypeError, ValueError):
        group_hangtime = 0.0
    # Long enough to outlive the slot's normal hold, but never a permanent
    # contention exemption if no audio arrives for the new subscription.
    deadline = time() + min(max(group_hangtime + STREAM_TO + 1.0, 2.0), 30.0)
    wanted = {
        bytes_3(int(tgid)): deadline
        for tgid in next_groups if int(tgid) > 0
    }
    if wanted:
        slot_status['_STATIC_HANGTIME_BYPASS'] = wanted
    else:
        slot_status.pop('_STATIC_HANGTIME_BYPASS', None)


def _static_hangtime_bypass(slot_status, tgid, now=None):
    """Bypass ended-call hangtime once, never an actively transmitting slot."""
    now = time() if now is None else now
    armed = slot_status.get('_STATIC_HANGTIME_BYPASS')
    if not isinstance(armed, dict):
        return False
    for armed_tgid, deadline in list(armed.items()):
        if deadline < now:
            armed.pop(armed_tgid, None)
    if not armed:
        slot_status.pop('_STATIC_HANGTIME_BYPASS', None)
        return False
    if tgid not in armed:
        return False
    # Keep the guard interval even if the last packet was a terminator.
    rx_active = now - slot_status.get('RX_TIME', 0) < STREAM_TO
    tx_active = now - slot_status.get('TX_TIME', 0) < STREAM_TO
    return not (rx_active or tx_active)


def _consume_static_hangtime_bypass(slot_status, tgid):
    """Consume only the static TG whose first replacement frame routed."""
    armed = slot_status.get('_STATIC_HANGTIME_BYPASS')
    if not isinstance(armed, dict):
        return
    armed.pop(tgid, None)
    if not armed:
        slot_status.pop('_STATIC_HANGTIME_BYPASS', None)


def _hung_talkgroups(slot_status):
    """Talkgroups this slot is still holding in RX or TX hangtime."""
    found = []
    for key in ('RX_TGID', 'TX_TGID'):
        raw = slot_status.get(key)
        if raw in (None, b'', b'\x00', b'\x00\x00\x00'):
            continue
        try:
            tgid = int(int_id(raw))
        except (TypeError, ValueError):
            continue
        if tgid > 0:
            found.append(tgid)
    return found


def _release_obsolete_hangtime(
        system, slot, still_wanted, next_groups=()):
    """Clear hangtime only when the held talkgroup is no longer a static.

    A shared master must keep hangtime for a talkgroup another hotspot still
    has. A talkgroup nobody wants any more should not block the new one.
    """
    slot_status = _slot_status(system, slot)
    if slot_status is None:
        return
    hung = _hung_talkgroups(slot_status)
    if not hung or any(tgid in still_wanted for tgid in hung):
        return
    _release_slot_hangtime(system, slot, next_groups)


def publish_master_static_bridges(system, changed_peer_id=None):
    """Build or drop static legs now, instead of waiting for the 26s options pass.

    A hotspot such as Z3DMR subscribes by replacing TS2_1. The options string is
    stored on the RPTO, but the bridge stayed down until options_config(). On a
    single-peer slot, group hangtime is cleared too, so audio already in
    progress on the new talkgroup is admitted on the next frame.
    """
    _ensure_runtime_globals()
    if not isinstance(globals().get('BRIDGES'), dict):
        return False
    cfg = _runtime_config()
    syscfg = (cfg.get('SYSTEMS') or {}).get(system)
    if not isinstance(syscfg, dict) or syscfg.get('MODE') != 'MASTER':
        return False
    ensure_master_default_options(syscfg)
    raw1, raw2 = union_peer_static_lists(syscfg)
    want1 = _static_group_ids(raw1)
    want2 = _static_group_ids(raw2)
    have1 = _static_group_ids(syscfg.get('TS1_STATIC'))
    have2 = _static_group_ids(syscfg.get('TS2_STATIC'))
    connected = [
        peer for peer in (syscfg.get('PEERS') or {}).values()
        if isinstance(peer, dict) and peer_counts_for_live_statics(syscfg, peer)
    ]
    # Match options_config(): one connected hotspot may set TIMER/RelinkTime.
    # A shared master keeps the stanza timer.
    current_minutes = ua_timer_minutes(syscfg)
    stanza_minutes = ua_timer_minutes_from_options(
        syscfg.get('_default_options'))
    if stanza_minutes is None:
        stanza_minutes = current_minutes
    if stanza_minutes is None:
        stanza_minutes = 10
    tmout = stanza_minutes
    if len(connected) == 1:
        peer_minutes = ua_timer_minutes_from_options(connected[0].get('OPTIONS'))
        if peer_minutes is not None:
            tmout = peer_minutes
    statics_changed = set(want1) != set(have1) or set(want2) != set(have2)
    timer_changed = tmout != current_minutes
    if not statics_changed and not timer_changed:
        return False
    if timer_changed:
        update_system_bridge_timeouts(system, tmout)
        syscfg['DEFAULT_UA_TIMER'] = tmout
    for tgid in have1:
        if tgid not in want1:
            reset_static_tg(
                tgid, 1, tmout, system, except_peer_id=changed_peer_id)
    for tgid in want1:
        if tgid not in have1:
            make_static_tg(tgid, 1, tmout, system)
    for tgid in have2:
        if tgid not in want2:
            reset_static_tg(
                tgid, 2, tmout, system, except_peer_id=changed_peer_id)
    for tgid in want2:
        if tgid not in have2:
            make_static_tg(tgid, 2, tmout, system)
    if statics_changed:
        syscfg['TS1_STATIC'] = ','.join(str(tgid) for tgid in want1) if want1 else False
        syscfg['TS2_STATIC'] = ','.join(str(tgid) for tgid in want2) if want2 else False
        if len(connected) <= 1:
            if set(want1) != set(have1):
                _release_slot_hangtime(
                    system, 1, set(want1) - set(have1))
            if set(want2) != set(have2):
                _release_slot_hangtime(
                    system, 2, set(want2) - set(have2))
        else:
            if set(want1) != set(have1):
                _release_obsolete_hangtime(
                    system, 1, set(want1), set(want1) - set(have1))
            if set(want2) != set(have2):
                _release_obsolete_hangtime(
                    system, 2, set(want2), set(want2) - set(have2))
        logger.info(
            '(OPTIONS) %s statics live now TS1=%s TS2=%s',
            system, syscfg['TS1_STATIC'] or '', syscfg['TS2_STATIC'] or '')
    elif timer_changed:
        logger.info('(OPTIONS) %s RelinkTime live now %s min', system, tmout)
    notify_bridge_table_updated()
    return True


def apply_selfcare_options(source_system, peer_id, options_str):
    """Process DISC=1 immediately; return remaining OPTIONS text (without DISC)."""
    _ensure_runtime_globals()
    _had_disc = selfcare_disconnect_requested(options_str)
    peer = _peer_record(source_system, peer_id)
    if _had_disc:
        if peer is not None:
            peer.pop('_STICKY_RESTORE', None)
        forget_sticky_last_tg(peer_id)
        selfcare_disconnect(source_system, peer_id)
    remaining = strip_disc_from_options(options_str) if _had_disc else options_str
    ts1, ts2 = ts_lists_from_options(remaining)
    syscfg = _runtime_config().get('SYSTEMS', {}).get(source_system, {})
    old_ts1, old_ts2 = ts_lists_from_options(
        peer_own_options(syscfg, peer_id))
    # A static replacement is also an unsubscribe for this destination peer.
    # Drop its remembered UA ownership and mute the removed TG immediately so
    # an in-progress source stream cannot continue through a shared MASTER leg.
    # Other peers' static/dynamic ownership is retained during reconciliation.
    removed = []
    seen = set()
    for slot, old_groups, new_groups in (
            (1, old_ts1, ts1), (2, old_ts2, ts2)):
        new_set = {int(tgid) for tgid in new_groups}
        old_set = {int(tgid) for tgid in old_groups}
        candidates = list(old_groups)
        # Z3DMR keeps one group on the slot. A talkgroup it keyed while the
        # previous static was selected is a dynamic, not the old static, and
        # must stop when that static is replaced. A peer gaining its first
        # static still has a RelinkTime on any sticky dynamic.
        sub_map = globals().get('SUB_MAP') or {}
        if old_set and old_set != new_set and peer_id:
            for dyn_slot, dyn_tg in peer_remembered_dynamic_tgs(
                    source_system, peer_id):
                if int(dyn_slot) == slot:
                    candidates.append(dyn_tg)
            for sub_slot, sub_tg in peer_sub_map_tgs(
                    sub_map, source_system, peer_id):
                if int(sub_slot) == slot:
                    candidates.append(sub_tg)
        for tgid in candidates:
            tgid = int(tgid)
            if tgid in new_set or (slot, tgid) in seen:
                continue
            seen.add((slot, tgid))
            forget_peer_dynamic_tg(source_system, peer_id, slot, tgid)
            removed.append((slot, tgid))
    if removed:
        clear_peer_sub_map_tgs(source_system, peer_id, removed)
        mute_peer_tgs(source_system, peer_id, removed)
        _drop_unsubscribed_ua_legs(source_system, peer_id, removed)
    for slot, groups in ((1, ts1), (2, ts2)):
        for tgid in groups:
            forget_peer_dynamic_tg(source_system, peer_id, slot, tgid)
            unmute_peer_tg(source_system, peer_id, slot, tgid)
    if peer_id:
        store_peer_options(syscfg, peer_id, remaining)
        _apply_peer_sticky_from_options(source_system, peer_id, remaining)
        peer = _peer_record(source_system, peer_id)
        if peer is not None and peer.get('_STICKY_RESTORE') and not _had_disc:
            restored = restore_peer_sticky_last_tgs(source_system, peer_id)
            if (restored > 0
                    or peer_sticky_tg_enabled(source_system, peer_id)
                    or not sticky_last_tgs(peer_id)):
                peer['_STICKY_RESTORE'] = False
        publish_master_static_bridges(
            source_system, changed_peer_id=peer_id)
    return remaining, _had_disc


def sanitize_dial_reflectors(system):
    """Deactivate service-code reflectors and strip dial TG from poisoned ON lists."""
    _changed = False
    for _bridge in BRIDGES:
        if _bridge[0:1] != '#':
            continue
        for _sys in BRIDGES[_bridge]:
            if _sys['SYSTEM'] != system:
                continue
            if is_dial_service_code(_bridge[1:]):
                if _sys['ACTIVE']:
                    _sys['ACTIVE'] = False
                    _sys['TIMER'] = time()
                    _changed = True
                    logger.info('(REFLECTOR) Cleared dial service reflector %s for %s', _bridge, system)
                if _sys['ON']:
                    _sys['ON'] = []
                    _changed = True
            elif _DIAL_A_TG_BYTES in _sys['ON']:
                _sys['ON'] = [x for x in _sys['ON'] if x != _DIAL_A_TG_BYTES]
                _changed = True
                logger.info('(REFLECTOR) Removed dial TG from ON list on %s for %s', _bridge, system)
    return _changed


def deactivate_other_dynamic_reflectors(system, keep_bridge, slot=2, peer_id=None):
    """Ensure one dial reflector per peer without unlinking another hotspot."""
    _changed = False
    for _bridge in BRIDGES:
        if _bridge[0:1] != '#' or _bridge == keep_bridge:
            continue
        for _sys in BRIDGES[_bridge]:
            if (_sys['SYSTEM'] == system and _sys['TS'] == slot
                    and _sys['TO_TYPE'] == 'ON' and _sys['ACTIVE']):
                try:
                    _group = int(_bridge[1:])
                except ValueError:
                    continue
                if peer_id is not None:
                    _memberships = peer_remembered_reflectors(system, peer_id)
                    if ((slot, _group) not in _memberships
                            and _sys.get('LINKER_PEER') != peer_id):
                        continue
                    forget_peer_reflector(system, peer_id, slot, _group)
                    if other_peer_has_reflector(
                            system, slot, _group,
                            except_peer_id=peer_id):
                        if _sys.get('LINKER_PEER') == peer_id:
                            clear_reflector_link_owner(_sys)
                        continue
                _sys['ACTIVE'] = False
                _sys['TIMER'] = time()
                clear_reflector_link_owner(_sys)
                _changed = True
                logger.info('(REFLECTOR) Single dial-a-tg mode: deactivated %s for %s (keeping %s)',
                            _bridge, system, keep_bridge)
    return _changed


def clear_sub_map_for_system(system):
    """Remove persisted subscriber entries for a MASTER (e.g. on hotspot login/disconnect)."""
    _remove = []
    for _subscriber in SUB_MAP:
        try:
            if SUB_MAP[_subscriber][0] == system:
                _remove.append(_subscriber)
        except (TypeError, IndexError):
            pass
    for _subscriber in _remove:
        SUB_MAP.pop(_subscriber, None)
    if _remove:
        logger.info('(SUBSCRIBER) Cleared %s SUB_MAP entries for %s', len(_remove), system)


def clear_sub_map_for_peer(peer_id):
    """Remove RF subscriber routes belonging to one hotspot peer."""
    _remove = []
    for _subscriber in SUB_MAP:
        try:
            _entry = SUB_MAP[_subscriber]
            if len(_entry) >= 5 and _entry[4] == peer_id:
                _remove.append(_subscriber)
        except (TypeError, IndexError):
            pass
    for _subscriber in _remove:
        SUB_MAP.pop(_subscriber, None)
    if _remove:
        logger.info('(SUBSCRIBER) Cleared %s SUB_MAP entries for peer %s', len(_remove), int_id(peer_id))


def clear_peer_sub_map_tgs(system, peer_id, tgs):
    """Remove only this peer's subscriber rows for unsubscribed slot/TGs."""
    wanted = {(int(slot), int(tgid)) for slot, tgid in tgs}
    if not wanted:
        return 0
    remove = []
    for subscriber, entry in list(SUB_MAP.items()):
        try:
            if (len(entry) < 5 or entry[0] != system
                    or entry[4] != peer_id):
                continue
            slot = int(entry[1] or 2)
            raw_tgid = entry[2]
            tgid = (
                int_id(raw_tgid)
                if isinstance(raw_tgid, (bytes, bytearray))
                else int(raw_tgid))
            if (slot, tgid) in wanted:
                remove.append(subscriber)
        except (TypeError, ValueError, IndexError):
            continue
    for subscriber in remove:
        SUB_MAP.pop(subscriber, None)
    if remove:
        logger.info(
            '(SUBSCRIBER) Cleared %s removed static SUB_MAP entries for peer %s',
            len(remove), int_id(peer_id))
    return len(remove)


def clear_subscriber_on_disconnect(system, subscriber_id, peer_id):
    """Drop sticky-TG state when the user dials disconnect (4000)."""
    forget_sticky_last_tg(peer_id)
    peer = _peer_record(system, peer_id)
    if peer is not None:
        # A pending reconnect restore must not outlive an explicit 4000.
        peer['_STICKY_RESTORE'] = False
    if peer_id:
        changed, dropped = deactivate_peer_dynamic_bridges(
            BRIDGES, SUB_MAP, system, peer_id)
        systems_cfg = (CONFIG or {}).get('SYSTEMS')
        if dropped and systems_cfg and deactivate_linked_ipsc_bridge_legs(
                BRIDGES, systems_cfg, system, peer_id,
                bridge_names=dropped):
            changed = True
    if subscriber_id in SUB_MAP:
        try:
            _entry = SUB_MAP[subscriber_id]
            if _entry[0] == system or (len(_entry) >= 5 and _entry[4] == peer_id):
                SUB_MAP.pop(subscriber_id, None)
                logger.info(
                    '(SUBSCRIBER) Cleared sticky TG for subscriber %s on disconnect',
                    int_id(subscriber_id))
        except (TypeError, IndexError):
            pass
    if peer_id and changed:
        notify_bridge_table_updated()


def cancel_pending_bridge_table_update():
    """Cancel a queued topology report when a periodic report supersedes it."""
    pending = _BRIDGE_REPORT_PENDING[0]
    _BRIDGE_REPORT_PENDING[0] = None
    if pending is None:
        return
    try:
        if pending.active():
            pending.cancel()
    except Exception:
        pass


def _send_pending_bridge_table_update():
    """Send the latest topology after a reconnect/update burst settles."""
    _BRIDGE_REPORT_PENDING[0] = None
    if not CONFIG.get('REPORTS', {}).get('REPORT'):
        return
    _server = globals().get('report_server')
    if _server is None:
        return
    try:
        _server.send_bridge()
    except Exception as exc:
        logger.debug('(REPORT) send_bridge after dial-a-tg timer reset failed: %s', exc)


def notify_bridge_table_updated():
    """Queue one fresh BRIDGE_SND without delaying routing changes.

    BRIDGES and BRIDGE_IDX are updated synchronously before this is called, so
    audio routing remains immediate. Only the monitor snapshot is delayed and
    coalesced; this keeps reconnect storms from blocking the reactor with a
    full-table pickle/send for every hotspot.
    """
    if not CONFIG.get('REPORTS', {}).get('REPORT'):
        return
    if globals().get('report_server') is None:
        return
    pending = _BRIDGE_REPORT_PENDING[0]
    if pending is not None:
        try:
            if pending.active():
                return
        except Exception:
            _BRIDGE_REPORT_PENDING[0] = None
    try:
        _BRIDGE_REPORT_PENDING[0] = reactor.callLater(
            _BRIDGE_REPORT_DELAY_S, _send_pending_bridge_table_update)
    except Exception as exc:
        logger.debug('(REPORT) bridge update scheduling failed: %s', exc)
        _send_pending_bridge_table_update()


# Run this every minute for rule timer updates
def rule_timer_loop():
    logger.debug('(ROUTER) routerHBP Rule timer loop started')
    _t0 = time()
    _now = time()
    _changed = False
    _remove_bridges = deque()

    # Pre-compute set of systems that have any sticky-TG feature enabled.
    # This avoids scanning the full SUB_MAP for every active bridge entry on
    # systems where stickiness is not configured at all.
    _sticky_enabled_systems = set()
    for _sys in CONFIG['SYSTEMS']:
        if CONFIG['SYSTEMS'][_sys].get('STICKY_TG', False):
            _sticky_enabled_systems.add(_sys)
        elif 'PEERS' in CONFIG['SYSTEMS'][_sys]:
            for _pid in CONFIG['SYSTEMS'][_sys]['PEERS']:
                _peer = CONFIG['SYSTEMS'][_sys]['PEERS'][_pid]
                if (_peer.get('STICKY')
                        or sticky_flag_from_options(_peer.get('OPTIONS'))):
                    _sticky_enabled_systems.add(_sys)
                    break

    for _bridge in BRIDGES:
        _bridge_used = False
        for _system in BRIDGES[_bridge]:
            if _system['TO_TYPE'] == 'ON':
                # STICKY_TG LOGIC: Check if this bridge should remain active due to sticky TG
                # PRODUCTION SAFETY: Feature flag check - only apply sticky logic if enabled
                # Priority: Peer STICKY > System STICKY_TG > Default (False)
                # Dial-a-tg reflector bridges (#...) must not use sticky TG — they share TGID 9
                # and would all stay active while the user is on TG 9.
                _sticky_active = False
                # Optimisation: only scan SUB_MAP for systems that actually have
                # sticky TG enabled (pre-computed above).  Avoids O(N_subscribers)
                # scan for every active bridge entry on non-sticky systems.
                if (_bridge[0:1] != '#' and
                        is_routing_master(CONFIG['SYSTEMS'][_system['SYSTEM']]['MODE'])):
                    _sys_name = _system['SYSTEM']
                    if sticky_ua_holds_bridge(
                            _sys_name, _system['TS'], _system['TGID'],
                            now=_now,
                            sticky_ok=lambda pid, sys=_sys_name: (
                                peer_sticky_tg_enabled(sys, pid))):
                        _sticky_active = True
                    elif (_system['ACTIVE'] == True
                            and _sys_name in _sticky_enabled_systems):
                        for _subscriber in SUB_MAP:
                            try:
                                _sub_peer_id = None
                                if len(SUB_MAP[_subscriber]) == 5:
                                    _sub_system, _sub_ts, _sub_tg, _sub_time, _sub_peer_id = SUB_MAP[_subscriber]
                                elif len(SUB_MAP[_subscriber]) == 4:
                                    _sub_system, _sub_ts, _sub_tg, _sub_time = SUB_MAP[_subscriber]
                                else:
                                    continue  # Old 3-element format doesn't support sticky TG

                                if (_sub_system == _system['SYSTEM'] and
                                        _sub_ts == _system['TS'] and
                                        _sub_tg == _system['TGID'] and
                                        _sub_tg is not None and
                                        _sub_peer_id is not None):
                                    if peer_sticky_tg_enabled(
                                            _system['SYSTEM'], _sub_peer_id):
                                        _sticky_active = True
                                        logger.debug(
                                            '(%s) STICKY_TG: Bridge %s kept active for subscriber %s on TG %s',
                                            _system['SYSTEM'], _bridge,
                                            int_id(_subscriber),
                                            int_id(_sub_tg))
                                        break
                            except (TypeError, ValueError, IndexError):
                                pass

                if _sticky_active:
                    # Keep (or restore) the bridge due to sticky TG - don't timeout
                    if _system['ACTIVE'] != True:
                        _system['ACTIVE'] = True
                        _changed = True
                    _bridge_used = True
                    _timeout_s = _system.get('TIMEOUT') or 0
                    if _timeout_s:
                        _system['TIMER'] = _now + _timeout_s
                    logger.debug('(ROUTER) Conference Bridge ACTIVE (STICKY_TG): System: %s Bridge: %s, TS: %s, TGID: %s',
                               _system['SYSTEM'], _bridge, _system['TS'], int_id(_system['TGID']))
                elif _system['ACTIVE'] == True:
                    _bridge_used = True
                    if _system['TIMER'] < _now:
                        # Normal timeout behavior when sticky TG not active
                        _system['ACTIVE'] = False
                        _changed = True
                        if _bridge[0:1] == '#':
                            clear_reflector_link_owner(_system)
                        _timeout_min = int(_system['TIMEOUT'] // 60) if _system['TIMEOUT'] else 0
                        logger.info(
                            '(ROUTER) Conference Bridge TIMEOUT (%s min): DEACTIVATE System: %s, Bridge: %s, TS: %s, TGID: %s',
                            _timeout_min, _system['SYSTEM'], _bridge, _system['TS'], int_id(_system['TGID']))
                        if _bridge[0:1] == '#':
                            reactor.callInThread(disconnectedVoice, _system['SYSTEM'])
                    else:
                        timeout_in = _system['TIMER'] - _now
                        _bridge_used = True
                        logger.debug('(ROUTER) Conference Bridge ACTIVE (ON timer running): System: %s Bridge: %s, TS: %s, TGID: %s, Timeout in: %.2fs,', _system['SYSTEM'], _bridge, _system['TS'], int_id(_system['TGID']),  timeout_in)
            elif _system['TO_TYPE'] == 'OFF':
                # PRIORITY: Static TGs always override - they use TO_TYPE='OFF'
                # Static TGs (TS1_STATIC/TS2_STATIC) have highest priority and always remain active
                if _system['ACTIVE'] == False:
                    if _system['TIMER'] < _now:
                        _system['ACTIVE'] = True
                        _changed = True
                        _bridge_used = True 
                        logger.info('(ROUTER) Conference Bridge TIMEOUT: ACTIVATE System: %s, Bridge: %s, TS: %s, TGID: %s', _system['SYSTEM'], _bridge, _system['TS'], int_id(_system['TGID']))
                    else:
                        timeout_in = _system['TIMER'] - _now
                        _bridge_used = True
                        logger.debug('(ROUTER) Conference Bridge INACTIVE (OFF timer running): System: %s Bridge: %s, TS: %s, TGID: %s, Timeout in: %.2fs,', _system['SYSTEM'], _bridge, _system['TS'], int_id(_system['TGID']),  timeout_in)
                elif _system['ACTIVE'] == True:
                    _bridge_used = True
                    logger.debug('(ROUTER) Conference Bridge ACTIVE (no change): System: %s Bridge: %s, TS: %s, TGID: %s', _system['SYSTEM'], _bridge, _system['TS'], int_id(_system['TGID']))
            else:
                if _system['SYSTEM'][0:3] != 'OBP':
                    _bridge_used = True
                elif _system['SYSTEM'][0:3] == 'OBP' and _system['TO_TYPE'] == 'STAT':
                    _bridge_used = True
                logger.debug('(ROUTER) Conference Bridge NO ACTION: System: %s, Bridge: %s, TS: %s, TGID: %s', _system['SYSTEM'], _bridge, _system['TS'], int_id(_system['TGID']))
                
        if _bridge_used == False:
            _remove_bridges.append(_bridge)
                
    for _bridgerem in _remove_bridges:
        _idx_remove_bridge(_bridgerem)
        del BRIDGES[_bridgerem]
        _changed = True
        logger.debug('(ROUTER) Unused conference bridge %s removed',_bridgerem)

    if _changed:
        notify_bridge_table_updated()

    _elapsed_ms = (time() - _t0) * 1000.0
    if _elapsed_ms >= 50.0:
        logger.info(
            '(DIAGNOSTICS) rule_timer_loop took %.1fms (bridges=%d idx_keys=%d)',
            _elapsed_ms, len(BRIDGES), len(BRIDGE_IDX))

def statTrimmer():
    logger.debug('(ROUTER) STAT trimmer loop started')
    _now = time()
    _remove_bridges = deque()
    _on_legs_pruned = 0
    _changed = False
    for _bridge in list(BRIDGES.keys()):
        _entries = BRIDGES[_bridge]
        _is_stat_bridge = bridge_has_stat_legs(_entries)
        if (not _is_stat_bridge
                and not any(entry.get('LAZY') for entry in _entries)):
            continue
        _pruned, _removed = prune_idle_stat_on_legs(_entries, _now)
        if _removed:
            BRIDGES[_bridge] = _pruned
            _idx_replace_bridge(_bridge)
            _on_legs_pruned += _removed
            _changed = True
            logger.info(
                '(ROUTER) STAT trimmer pruned %d idle ON leg(s) from bridge %s',
                _removed, _bridge)
        if _is_stat_bridge and stat_bridge_should_remove(BRIDGES[_bridge], _now):
            _remove_bridges.append(_bridge)
    for _bridgerem in _remove_bridges:
        _idx_remove_bridge(_bridgerem)
        del BRIDGES[_bridgerem]
        _changed = True
        logger.info('(ROUTER) STAT bridge %s removed (idle)', _bridgerem)
    if _on_legs_pruned:
        logger.info(
            '(ROUTER) STAT trimmer pass complete: %d ON leg(s) pruned, '
            '%d bridge(s) removed, idx_keys=%d bridges=%d',
            _on_legs_pruned, len(_remove_bridges), len(BRIDGE_IDX), len(BRIDGES))
    if _changed:
        notify_bridge_table_updated()

def kaReporting():
    logger.debug('(ROUTER) KeepAlive reporting loop started')
    for system in systems:
        if CONFIG['SYSTEMS'][system]['MODE'] == 'OPENBRIDGE':
            if CONFIG['SYSTEMS'][system]['ENHANCED_OBP']:
                if '_bcka' not in CONFIG['SYSTEMS'][system]:
                   logger.warning('(ROUTER) not sending to system %s as KeepAlive never seen',system)
                elif CONFIG['SYSTEMS'][system]['_bcka'] < time() - 60:
                    logger.warning('(ROUTER) not sending to system %s as last KeepAlive was %s seconds ago',system, int(time() - CONFIG['SYSTEMS'][system]['_bcka']))
 
#Write SUB_MAP to disk 
def subMapWrite():
    try:
        _fh = open(CONFIG['ALIASES']['PATH'] + CONFIG['ALIASES']['SUB_MAP_FILE'],'wb')
        pickle.dump(SUB_MAP,_fh)
        _fh.close()
        logger.info('(SUBSCRIBER) Writing SUB_MAP to disk')
    except:
        logger.warning('(SUBSCRIBER) Cannot write SUB_MAP to file')
        

#Subscriber Map trimmer loop
def SubMapTrimmer():
    logger.debug('(SUBSCRIBER) Subscriber Map trimmer loop started')
    _sub_time = time()
    _remove_list = deque()
    for _subscriber in SUB_MAP:
        # BACKWARDS COMPATIBILITY: Handle 3, 4, and 5-element formats
        try:
            # Determine timestamp index based on format
            if len(SUB_MAP[_subscriber]) == 5:
                # New format: (system, ts, tg, timestamp, peer_id)
                _timestamp_idx = 3
            elif len(SUB_MAP[_subscriber]) == 4:
                # Old format: (system, ts, tg, timestamp)
                _timestamp_idx = 3
            elif len(SUB_MAP[_subscriber]) == 3:
                # Old format: (system, ts, timestamp)
                _timestamp_idx = 2
            else:
                logger.warning('(SUBSCRIBER) Invalid SUB_MAP entry for subscriber %s: unexpected length %s', 
                             int_id(_subscriber), len(SUB_MAP[_subscriber]))
                _remove_list.append(_subscriber)
                continue
            
            # Check if entry should be removed (older than 24 hours)
            if SUB_MAP[_subscriber][_timestamp_idx] < (_sub_time - 86400):
                _remove_list.append(_subscriber)
        except (TypeError, IndexError) as e:
            logger.warning('(SUBSCRIBER) Invalid SUB_MAP entry for subscriber %s, removing: %s', int_id(_subscriber), e)
            _remove_list.append(_subscriber)
    
    for _remove in _remove_list:
        SUB_MAP.pop(_remove)
    if CONFIG['ALIASES']['SUB_MAP_FILE']:
        subMapWrite()
 

# run this every 10 seconds to trim stream ids
def stream_trimmer_loop():
    logger.debug('(ROUTER) Trimming inactive stream IDs from system lists')
    _now = time()
    prune_dropped_streams(_now)
    for _claim_key, _claim in list(_HBP_STREAM_CLAIMS.items()):
        if _now - _claim[2] >= _HBP_CLAIM_TIMEOUT_S:
            _HBP_STREAM_CLAIMS.pop(_claim_key, None)
    for _term_key, _term in list(_TERM_TOMBSTONES.items()):
        if _now - _term[1] > _TERM_TOMBSTONE_TTL_S:
            _TERM_TOMBSTONES.pop(_term_key, None)

    for system in systems:
        # HBP systems, master and peer
        if CONFIG['SYSTEMS'][system]['MODE'] != 'OPENBRIDGE':
            for slot in range(1,3):
                _slot  = systems[system].STATUS[slot]

                # Dashboard END follows the audio idle (STREAM_TO is 0.36s).
                # The slot itself stays up until the 5s teardown below.
                _dash_idle = 1.15
                if _slot['RX_TIME'] >= _now - _dash_idle:
                    _slot['_dash_end'] = False
                elif (not _slot.get('_dash_end')
                      and _slot['RX_TIME'] < _now - _dash_idle):
                    _slot['_dash_end'] = True
                    if CONFIG['REPORTS']['REPORT']:
                        systems[system]._report.send_bridgeEvent(group_voice_end_rx(system, int_id(_slot['RX_STREAM_ID']), int_id(_slot['RX_PEER']), int_id(_slot['RX_RFS']), slot, int_id(_slot['RX_TGID']), _slot['RX_TIME'] - _slot['RX_START'], reported_origin(_slot, CONFIG['GLOBAL']['SERVER_ID'])))
                if _slot['TX_TIME'] >= _now - _dash_idle:
                    _slot['_dash_end_tx'] = False
                elif (not _slot.get('_dash_end_tx')
                      and _slot['TX_TYPE'] != HBPF_SLT_VTERM
                      and _slot['TX_TIME'] < _now - _dash_idle):
                    _slot['_dash_end_tx'] = True
                    if CONFIG['REPORTS']['REPORT']:
                        systems[system]._report.send_bridgeEvent('GROUP VOICE,END,TX,{},{},{},{},{},{},{:.2f}'.format(system, int_id(_slot['TX_STREAM_ID']), int_id(_slot['TX_PEER']), int_id(_slot['TX_RFS']), slot, int_id(_slot['TX_TGID']), _slot['TX_TIME'] - _slot['TX_START']).encode(encoding='utf-8', errors='ignore'))

                # RX slot check
                if _slot['RX_TYPE'] != HBPF_SLT_VTERM and _slot['RX_TIME'] <  _now - 5:
                    _slot['RX_TYPE'] = HBPF_SLT_VTERM
                    if 'loss' in _slot and 'packets' in _slot and _slot['packets']:
                        loss = (_slot['loss'] / _slot['packets']) * 100
                        logger.info('(%s) *TIME OUT*  RX STREAM ID: %s SUB: %s TGID %s, TS %s, Duration: %.2f, LOSS: %.2f%%', \
                            system, int_id(_slot['RX_STREAM_ID']), int_id(_slot['RX_RFS']), int_id(_slot['RX_TGID']), slot, _slot['RX_TIME'] - _slot['RX_START'],loss)
                    else:
                        logger.info('(%s) *TIME OUT*  RX STREAM ID: %s SUB: %s TGID %s, TS %s, Duration: %.2f', \
                            system, int_id(_slot['RX_STREAM_ID']), int_id(_slot['RX_RFS']), int_id(_slot['RX_TGID']), slot, _slot['RX_TIME'] - _slot['RX_START'])
                    if CONFIG['REPORTS']['REPORT']:
                        systems[system]._report.send_bridgeEvent(group_voice_end_rx(system, int_id(_slot['RX_STREAM_ID']), int_id(_slot['RX_PEER']), int_id(_slot['RX_RFS']), slot, int_id(_slot['RX_TGID']), _slot['RX_TIME'] - _slot['RX_START'], reported_origin(_slot, CONFIG['GLOBAL']['SERVER_ID'])))
                #Null stream_id - for loop control 
                if _slot['RX_TIME'] < _now - 60:
                    _slot['RX_STREAM_ID'] = b'\x00'

                # TX slot check
                if _slot['TX_TYPE'] != HBPF_SLT_VTERM and _slot['TX_TIME'] <  _now - 5:
                    _slot['TX_TYPE'] = HBPF_SLT_VTERM
                    logger.debug('(%s) *TIME OUT*  TX STREAM ID: %s SUB: %s TGID %s, TS %s, Duration: %.2f', \
                        system, int_id(_slot['TX_STREAM_ID']), int_id(_slot['TX_RFS']), int_id(_slot['TX_TGID']), slot, _slot['TX_TIME'] - _slot['TX_START'])
                    if CONFIG['REPORTS']['REPORT']:
                        systems[system]._report.send_bridgeEvent('GROUP VOICE,END,TX,{},{},{},{},{},{},{:.2f}'.format(system, int_id(_slot['TX_STREAM_ID']), int_id(_slot['TX_PEER']), int_id(_slot['TX_RFS']), slot, int_id(_slot['TX_TGID']), _slot['TX_TIME'] - _slot['TX_START']).encode(encoding='utf-8', errors='ignore'))

        # OBP systems
        # We can't delete items from a dicationry that's being iterated, so we have to make a temporarly list of entrys to remove later
        if CONFIG['SYSTEMS'][system]['MODE'] == 'OPENBRIDGE':
            remove_list = deque()
            fin_list = deque()
            for stream_id in systems[system].STATUS:
                
                #if stream already marked as finished, just remove it
                if '_fin' in systems[system].STATUS[stream_id] and systems[system].STATUS[stream_id]['LAST'] < _now - 180:
                    logger.debug('(%s) *FINISHED STREAM* STREAM ID: %s',system, int_id(stream_id))
                    fin_list.append(stream_id)
                    continue
                
                try:
                    _obp = systems[system].STATUS[stream_id]
                    if '_fin' not in _obp and '_to' not in _obp:
                        if _obp['LAST'] >= _now - 1.15:
                            _obp['_dash_end'] = False
                        elif not _obp.get('_dash_end') and _obp['LAST'] < _now - 1.15:
                            _obp['_dash_end'] = True
                            if CONFIG['REPORTS']['REPORT']:
                                systems[system]._report.send_bridgeEvent(group_voice_end_rx(system, int_id(stream_id), int_id(_obp['RX_PEER']), int_id(_obp['RFS']), 1, int_id(_obp['TGID']), _obp['LAST'] - _obp['START'], reported_origin(_obp)))
                    if '_to' not in systems[system].STATUS[stream_id] and '_fin' not in systems[system].STATUS[stream_id] and systems[system].STATUS[stream_id]['LAST'] < _now - 5:
                        _stream = systems[system].STATUS[stream_id]
                        _sysconfig = CONFIG['SYSTEMS'][system]
                        #systems[system].STATUS[stream_id]['_fin'] = True
                        if '_bcsq' in _sysconfig and _stream['TGID'] in _sysconfig['_bcsq'] and _sysconfig['_bcsq'][_stream['TGID']] == stream_id:
                            logger.debug('(%s) *TIME OUT*   STREAM ID: %s SUB: %s PEER: %s TGID: %s TS 1 (BCSQ)', \
                                system, int_id(stream_id), get_alias(int_id(_stream['RFS']), subscriber_ids), get_alias(int_id(_stream['RX_PEER']), peer_ids), get_alias(int_id(_stream['TGID']), talkgroup_ids))
                        elif '_bcsq' in systems[system].STATUS[stream_id] :
                            logger.debug('(%s) *TIME OUT*   STREAM ID: %s SUB: %s PEER: %s TGID: %s TS 1 (BCSQ)', \
                                system, int_id(stream_id), get_alias(int_id(_stream['RFS']), subscriber_ids), get_alias(int_id(_stream['RX_PEER']), peer_ids), get_alias(int_id(_stream['TGID']), talkgroup_ids))
                        else:
                            if 'loss' in _stream and 'packets' in _stream and _stream['packets']:
                                loss = _stream['loss'] / _stream['packets'] * 100
                                #Only report this at INFO level if it has loss information as this will be a source
                                #stream not a target stream
                                #These represent streams where the stream has been lost - i.e. no TERM packet.
                                logger.info('(%s) *TIME OUT - STREAM LOST*   STREAM ID: %s SUB: %s PEER: %s TGID: %s TS 1 Duration: %.2f, Loss: %.2f%%', \
                                    system, int_id(stream_id), get_alias(int_id(_stream['RFS']), subscriber_ids), get_alias(int_id(_stream['RX_PEER']), peer_ids), get_alias(int_id(_stream['TGID']), talkgroup_ids), _stream['LAST'] - _stream['START'],loss)
                            else:
                                logger.debug('(%s) *TIME OUT*   STREAM ID: %s SUB: %s PEER: %s TGID: %s TS 1 Duration: %.2f', \
                                    system, int_id(stream_id), get_alias(int_id(_stream['RFS']), subscriber_ids), get_alias(int_id(_stream['RX_PEER']), peer_ids), get_alias(int_id(_stream['TGID']), talkgroup_ids), _stream['LAST'] - _stream['START'])
                            
                        if CONFIG['REPORTS']['REPORT']:
                                systems[system]._report.send_bridgeEvent(group_voice_end_rx(system, int_id(stream_id), int_id(_stream['RX_PEER']), int_id(_stream['RFS']), 1, int_id(_stream['TGID']), _stream['LAST'] - _stream['START'], reported_origin(_stream)))
                        systems[system].STATUS[stream_id]['_to'] = True
                        continue
                except Exception as e:
                    logger.exception("(%s) Keyerror - stream trimmer Stream ID: %s",system,stream_id, exc_info=e)
                    systems[system].STATUS[stream_id]['LAST'] = _now
                    continue

                    
                try:
                    if systems[system].STATUS[stream_id]['LAST'] < _now - 180:
                        remove_list.append(stream_id)
                except Exception as e:
                    logger.exception("(%s) Keyerror - stream trimmer Stream ID: %s",system,stream_id, exc_info=e)
                    systems[system].STATUS[stream_id]['LAST'] = _now
                    continue
                
            #remove finished     
            for stream_id in fin_list:
                removed = systems[system].STATUS.pop(stream_id)
                
            for stream_id in remove_list:
                if stream_id in systems[system].STATUS:
                    _stream = systems[system].STATUS[stream_id]
                    _sysconfig = CONFIG['SYSTEMS'][system]
                    
                    removed = systems[system].STATUS.pop(stream_id)
                
                    try:
                        _bcsq_remove = deque()
                        for tgid in _sysconfig['_bcsq']:
                            if _sysconfig['_bcsq'][tgid] == stream_id:
                                _bcsq_remove.append(tgid)
                        for bcrm in _bcsq_remove:
                            removed = _sysconfig['_bcsq'].pop(bcrm)
                    except KeyError:
                        pass
                else:
                    logger.debug('(%s) Attemped to remove OpenBridge Stream ID %s not in the Stream ID list: %s', system, int_id(stream_id), [id for id in systems[system].STATUS])

def sendVoicePacket(self, pkt, _source_id, _dest_id, _slot):
    _system = self._system
    _stream_id = pkt[16:20]
    _pkt_time = time()
    if _stream_id not in systems[_system].STATUS:
        systems[_system].STATUS[_stream_id] = {
            'START': _pkt_time,
            'CONTENTION': False,
            'RFS': _source_id,
            'TGID': _dest_id,
            'LAST': _pkt_time,
        }
        _slot['TX_TGID'] = _dest_id
    else:
        systems[_system].STATUS[_stream_id]['LAST'] = _pkt_time
        _slot['TX_TIME'] = _pkt_time

    self.send_system(pkt)


def _send_voice_from_worker(*args):
    """Backpressure canned audio with a bounded shutdown-safe wait."""
    if not getattr(reactor, 'running', False):
        return False
    done = Event()
    sent = [False]

    def _send():
        try:
            sendVoicePacket(*args)
            sent[0] = True
        finally:
            done.set()

    reactor.callFromThread(_send)
    return done.wait(1.0) and sent[0]


def sendSpeech(self, speech, source_id=None, destination_id=None, slot_number=2):
    logger.debug('(%s) Inside sendspeech thread', self._system)
    sleep(1)
    _destination_id = destination_id or bytes_3(9)
    _source_id = source_id or bytes_3(5000)
    _slot = systems[self._system].STATUS[slot_number]
    while True:
        try:
            pkt = next(speech)
        except StopIteration:
            break
        #Packet every 60ms
        sleep(0.058)
        if not _send_voice_from_worker(
                self, pkt, _source_id, _destination_id, _slot):
            break

    logger.debug('(%s) Sendspeech thread ended',self._system)

def disconnectedVoice(system):
    _say = _build_disconnect_say(system)
    if CONFIG['SYSTEMS'][system]['MODE'] == 'IPSC':
        _master = systems.get(system)
        if _master is None or not hasattr(_master, 'ipsc_reflector_speech'):
            logger.warning('(%s) IPSC reflector timeout — no router for disconnect voice', system)
            return
        logger.info('(%s) IPSC reflector timeout — sending disconnect voice to subscribers', system)
        for _subscriber, _entry in list(SUB_MAP.items()):
            try:
                if _entry[0] != system:
                    continue
                _slot = _entry[1]
                _peer_id = _entry[4] if len(_entry) >= 5 else None
            except (TypeError, IndexError):
                continue
            if not _peer_id:
                _peer_id = _master.STATUS.get(_slot, {}).get('RX_PEER')
            if not _peer_id:
                continue
            _master._reflector_speech_gen = getattr(_master, '_reflector_speech_gen', 0) + 1
            _gen = _master._reflector_speech_gen
            hbp_slot = 1 if _slot == 2 else 0
            speech = pkt_gen(
                bytes_3(5000), _subscriber, _peer_id, hbp_slot, _say, private_call=True)
            reactor.callInThread(
                _master.ipsc_reflector_speech, speech, _slot, _peer_id, _gen, 5000)
        return

    _nine = bytes_3(9)
    _source_id = bytes_3(5000)
    logger.debug('(%s) Sending disconnected voice', system)
    speech = pkt_gen(_source_id, _nine, bytes_4(9), 1, _say)

    sleep(1)
    _master = systems[system]
    _slot = _master.STATUS[2]
    while True:
        try:
            pkt = next(speech)
        except StopIteration:
            break
        sleep(0.058)
        if not _send_voice_from_worker(
                _master, pkt, _source_id, _nine, _slot):
            break

    logger.debug('(%s) disconnected voice thread end', system)

def playFileOnRequest(self,fileNumber):
    system = self._system
    _lang = CONFIG['SYSTEMS'][system]['ANNOUNCEMENT_LANGUAGE']
    _nine = bytes_3(9)
    _source_id = bytes_3(5000)
    logger.debug('(%s) Sending contents of AMBE file: %s',system,fileNumber)
    sleep(1)
    _say = []
    try:
        _say.append(AMBEobj.readSingleFile(''.join(['/',_lang,'/ondemand/',str(fileNumber),'.ambe'])))
    except IOError:
        logger.warning('(%s) cannot read file for number %s',system,fileNumber)
        return
    speech = pkt_gen(_source_id, _nine, bytes_4(9), 1, _say)
    sleep(1)
    _slot  = systems[system].STATUS[2]
    while True:
        try:
            pkt = next(speech)
        except StopIteration:
                break
        #Packet every 60ms
        sleep(0.058)
        _stream_id = pkt[16:20]
        _pkt_time = time()
        if not _send_voice_from_worker(
                self, pkt, _source_id, _nine, _slot):
            break
    logger.debug('(%s) Sending AMBE file %s end',system,fileNumber)

    

def threadIdent():
    logger.debug('(IDENT) starting ident thread')
    reactor.callInThread(ident)
    
def threadAlias():
    logger.debug('(ALIAS) starting alias thread')
    reactor.callInThread(aliasb)

def _refresh_talker_alias_flag():
    """Apply [GLOBAL] TALKER_ALIAS from the config file the process was started with."""
    path = CONFIG.get('_CONFIG_FILE')
    if not path:
        return
    flag = talker_alias.refresh_from_file(path)
    if flag is None or 'GLOBAL' not in CONFIG:
        return
    previous = CONFIG['GLOBAL'].get('TALKER_ALIAS', True)
    CONFIG['GLOBAL']['TALKER_ALIAS'] = flag
    if flag != previous:
        logger.info('(GLOBAL) TALKER_ALIAS is %s', 'enabled' if flag else 'disabled')


def setAlias(_peer_ids, _subscriber_ids, _talkgroup_ids, _local_subscriber_ids, _server_ids):
    global peer_ids, subscriber_ids, talkgroup_ids, local_subscriber_ids, server_ids
    peer_ids = coalesce_alias_dict(_peer_ids, CONFIG.get('_PEER_IDS'), 'peer_ids')
    subscriber_ids = coalesce_alias_dict(
        _subscriber_ids, CONFIG.get('_SUB_IDS'), 'subscriber_ids')
    talkgroup_ids = coalesce_alias_dict(
        _talkgroup_ids, CONFIG.get('_TG_IDS'), 'talkgroup_ids')
    local_subscriber_ids = coalesce_alias_dict(
        _local_subscriber_ids, CONFIG.get('_LOCAL_SUBSCRIBER_IDS'),
        'local_subscriber_ids')
    if _server_ids:
        server_ids = _server_ids
    elif CONFIG.get('_SERVER_IDS'):
        server_ids = CONFIG['_SERVER_IDS']
    subscriber_ids[900999] = 'D-APRS'
    subscriber_ids[4294967295] = 'SC'
    CONFIG['_SUB_IDS'] = subscriber_ids
    CONFIG['_PEER_IDS'] = peer_ids
    CONFIG['_TG_IDS'] = talkgroup_ids
    CONFIG['_LOCAL_SUBSCRIBER_IDS'] = local_subscriber_ids
    if server_ids:
        CONFIG['_SERVER_IDS'] = server_ids
    from nxdn_aliases import attach_callsign_index
    attach_callsign_index(CONFIG)
    talker_alias.set_tables(local_subscriber_ids, subscriber_ids)
    _refresh_talker_alias_flag()
    
def aliasb():
    _peer_ids, _subscriber_ids, _talkgroup_ids, _local_subscriber_ids, _server_ids = mk_aliases(CONFIG)
    reactor.callFromThread(setAlias,_peer_ids, _subscriber_ids, _talkgroup_ids, _local_subscriber_ids, _server_ids)

def ident():
    for system in systems:
        if CONFIG['SYSTEMS'][system]['MODE'] != 'MASTER':
            continue
        # Source of truth is the live OPTIONS string. The VOICE_IDENT flag can
        # stick True on a reused generator slot after a VOICE=1 peer leaves.
        if voice_ident_requested(CONFIG['SYSTEMS'][system].get('OPTIONS')):
            _lang = CONFIG['SYSTEMS'][system]['ANNOUNCEMENT_LANGUAGE']
            _connected_peers = [
                peer for peer in CONFIG['SYSTEMS'][system]['PEERS'].values()
                if peer.get('CONNECTION') == 'YES'
            ]
            if len(_connected_peers) > 1:
                logger.debug(
                    "(IDENT) %s has multiple connected peers, skipping", system)
                continue
            _callsign = False
            for _peer in _connected_peers:
                if _peer.get('CALLSIGN'):
                    _callsign = _peer['CALLSIGN'].decode()
            if not _callsign:
                logger.debug("(IDENT) %s System has no peers or no recorded callsign (%s), skipping",system,_callsign)
                continue
            _slot  = systems[system].STATUS[2]
            #If slot is idle for RX and TX for over 30 seconds
            if (_slot['RX_TYPE'] == HBPF_SLT_VTERM) and (_slot['TX_TYPE'] == HBPF_SLT_VTERM) and (time() - _slot['TX_TIME'] > 30 and time() - _slot['RX_TIME'] > 30):
                _all_call = bytes_3(16777215)
                _source_id= bytes_3(5000)

                _dst_id = b''
                
                if 'OVERRIDE_IDENT_TG' in CONFIG['SYSTEMS'][system] and CONFIG['SYSTEMS'][system]['OVERRIDE_IDENT_TG'] and int(CONFIG['SYSTEMS'][system]['OVERRIDE_IDENT_TG']) > 0 and int(CONFIG['SYSTEMS'][system]['OVERRIDE_IDENT_TG'] < 16777215):
                    _dst_id = bytes_3(CONFIG['SYSTEMS'][system]['OVERRIDE_IDENT_TG'])
                else:
                    _dst_id = _all_call
                logger.info('(%s) %s System idle. Sending voice ident to TG %s',system,_callsign,get_alias(_dst_id,talkgroup_ids))
                _say = [words[_lang]['silence']]
                _say.append(words[_lang]['silence'])
                _say.append(words[_lang]['silence'])
                _say.append(words[_lang]['this-is'])
                _say.append(words[_lang]['silence'])
                _say.append(words[_lang]['silence'])
                _say.append(words[_lang]['silence'])
                _say.append(words[_lang]['silence'])
                _say.append(words[_lang]['silence'])
                _say.append(words[_lang]['silence'])
                _say.append(words[_lang]['silence'])
                
                _systemcs = re.sub(r'\W+', '', _callsign)
                _systemcs.upper()
                for character in _systemcs:
                    _say.append(words[_lang][character])
                    _say.append(words[_lang]['silence'])
                _say.append(words[_lang]['silence'])
                _say.append(words[_lang]['silence'])
                _say.append(words[_lang]['silence'])
                _say.append(words[_lang]['silence'])
                _say.append(words[_lang]['silence'])
                _say.append(words[_lang]['silence'])
                
                # _say.append(words[_lang]['freedmr'])
                
                #test 
                #_say.append(AMBEobj.readSingleFile('alpha.ambe'))

                _peer_id = CONFIG['GLOBAL']['SERVER_ID']
                speech = pkt_gen(_source_id, _dst_id, _peer_id, 1, _say)

                sleep(1)
                _slot  = systems[system].STATUS[2]
                while True:
                    try:
                        pkt = next(speech)
                    except StopIteration:
                            break
                    #Packet every 60ms
                    sleep(0.058)
                    
                    _stream_id = pkt[16:20]
                    _pkt_time = time()
                    if not _send_voice_from_worker(
                            systems[system], pkt, _source_id, _dst_id, _slot):
                        break

def _commit_bridge_reset(system, prepared):
    # Reset changes leg state, never the (system, TS, TGID) index keys.
    BRIDGES.update(prepared)
    cfg = CONFIG['SYSTEMS'][system]
    cfg['_reset'] = False
    reset_slot_voice_ident(cfg)


def _rebuild_reset_index():
    # Retry the index against current routes, never replay a committed reset.
    try:
        rebuild_bridge_index()
    except Exception:
        CONFIG['_RESET_INDEX_PENDING'] = True
        logger.exception('(OPTIONS) Bridge index rebuild failed; retry on next OPTIONS pass')
    else:
        CONFIG.pop('_RESET_INDEX_PENDING', None)


def options_config():
    # TALKER_ALIAS is a file flag, not peer OPTIONS. Re-read it on every tick
    # so an edit applies without a restart, including when OPTIONS are clean.
    _refresh_talker_alias_flag()
    # RPTO/selfcare/disconnect paths mark this dirty. Keep the 26-second timer
    # for coalescing, but never rebuild unchanged bridge state on the reactor.
    if not CONFIG.get('_OPTIONS_DIRTY', True):
        if CONFIG.get('_RESET_INDEX_PENDING'):
            _rebuild_reset_index()
        logger.trace('(OPTIONS) Configuration unchanged; parser skipped')
        return
    # Clear first so a clean pass idles. _reset / except re-arm via mark_options_dirty.
    CONFIG['_OPTIONS_DIRTY'] = False
    logger.debug('(OPTIONS) Running options parser')
    _t0 = time()
    _need_idx = CONFIG.get('_RESET_INDEX_PENDING', False)
    _static_changed = False
    for _system in CONFIG['SYSTEMS']:
        try:
            if CONFIG['SYSTEMS'][_system].get('_reset'):
                _commit_bridge_reset(_system, _prepare_bridge_reset(_system))
                _need_idx = True
                # Parse restored defaults this tick; batch the index rebuild.
            _mode = CONFIG['SYSTEMS'][_system]['MODE']
            if _mode not in ('MASTER', 'IPSC', 'HYTERA'):
                continue
            if CONFIG['SYSTEMS'][_system]['ENABLED'] == True:
                # Process per-peer OPTIONS first (MMDVM hotspots on MASTER only)
                if _mode == 'MASTER' and 'PEERS' in CONFIG['SYSTEMS'][_system]:
                    for _peer_id in CONFIG['SYSTEMS'][_system]['PEERS']:
                        _peer = CONFIG['SYSTEMS'][_system]['PEERS'][_peer_id]
                        # Omitted values mean fallback to cfg, not retention of
                        # a previous RPTO from this peer.
                        _prev_sticky = _peer.get('STICKY')
                        _prev_link_ipsc = _peer.get('LINK_IPSC')
                        _peer.pop('STICKY', None)
                        _peer.pop('LINK_IPSC', None)
                        if 'OPTIONS' in _peer and _peer['OPTIONS']:
                            try:
                                _peer_options_str = _peer['OPTIONS'].decode() if isinstance(_peer['OPTIONS'], bytes) else str(_peer['OPTIONS'])
                                _peer_options_str = _peer_options_str.rstrip('\x00')
                                _peer_options_str = _peer_options_str.encode('ascii', 'ignore').decode()
                                _peer_options_str = re.sub("\'","",_peer_options_str)
                                _peer_options_str = re.sub("\"","",_peer_options_str)
                                
                                # Parse STICKY / LINK_IPSC from peer OPTIONS
                                for x in _peer_options_str.split(";"):
                                    try:
                                        k, v = x.split('=')
                                        if k == 'STICKY':
                                            # Validate and store per-peer STICKY setting
                                            # Accept: "1", "0", "true", "false", "yes", "no"
                                            if v.lower() in ['1', 'true', 'yes']:
                                                _peer['STICKY'] = True
                                            elif v.lower() in ['0', 'false', 'no']:
                                                _peer['STICKY'] = False
                                            else:
                                                logger.warning('(OPTIONS) %s - Peer %s invalid STICKY value "%s", ignoring', 
                                                             _system, int_id(_peer_id), v)
                                                continue
                                            if _peer['STICKY'] != _prev_sticky:
                                                logger.info('(OPTIONS) %s - Peer %s set STICKY=%s', _system, int_id(_peer_id), _peer['STICKY'])
                                        elif k in ('IPSC', 'LINK_IPSC'):
                                            _link_slot = v.strip()
                                            if (_link_slot in CONFIG['SYSTEMS']
                                                    and CONFIG['SYSTEMS'][_link_slot]['MODE'] == 'IPSC'):
                                                _peer['LINK_IPSC'] = _link_slot
                                                if _link_slot != _prev_link_ipsc:
                                                    logger.info('(OPTIONS) %s - Peer %s set LINK_IPSC=%s',
                                                                _system, int_id(_peer_id), _link_slot)
                                            else:
                                                logger.warning('(OPTIONS) %s - Peer %s invalid LINK_IPSC "%s", ignoring',
                                                             _system, int_id(_peer_id), _link_slot)
                                        elif k == 'ALIAS' and v.lower() not in (
                                                '0', '1', 'true', 'false', 'yes', 'no'):
                                            logger.warning('(OPTIONS) %s - Peer %s invalid ALIAS value "%s", ignoring',
                                                           _system, int_id(_peer_id), v)
                                    except (ValueError, KeyError):
                                        continue
                                _alias_now = talker_alias.parse_alias_option(_peer_options_str)
                                _alias_label = (
                                    '1' if _alias_now else '0' if _alias_now is False else 'default')
                                if _peer.get('_ALIAS_LOG') != _alias_label:
                                    _alias_prev = _peer.get('_ALIAS_LOG')
                                    _peer['_ALIAS_LOG'] = _alias_label
                                    if _alias_now is not None or _alias_prev not in (None, 'default'):
                                        logger.info('(OPTIONS) %s - Peer %s ALIAS=%s',
                                                    _system, int_id(_peer_id), _alias_label)
                            except Exception as e:
                                logger.debug('(OPTIONS) %s - Error parsing peer %s OPTIONS: %s', _system, int_id(_peer_id), e)
                        _sync_peer_sticky_membership(_system, _peer_id)
                
                if _mode == 'MASTER':
                    # Preserve full legacy RPTO policy on a dedicated hotspot
                    # stanza, but keep cfg policy when a MASTER is shared.
                    # Static lists are unioned below in either case.
                    _options_value = effective_master_options(
                        CONFIG['SYSTEMS'][_system])
                else:
                    _options_value = CONFIG['SYSTEMS'][_system].get('OPTIONS')

                if _options_value is not None:
                    _options = {}
                    if isinstance(_options_value, bytes):
                        _options_value = _options_value.decode(
                            'ascii', errors='ignore')
                    CONFIG['SYSTEMS'][_system]['OPTIONS'] = str(
                        _options_value).rstrip('\x00')
                    CONFIG['SYSTEMS'][_system]['OPTIONS'] = CONFIG['SYSTEMS'][_system]['OPTIONS'].encode('ascii', 'ignore').decode()
                    CONFIG['SYSTEMS'][_system]['OPTIONS'] = re.sub("\'","",CONFIG['SYSTEMS'][_system]['OPTIONS'])
                    CONFIG['SYSTEMS'][_system]['OPTIONS'] = re.sub("\"","",CONFIG['SYSTEMS'][_system]['OPTIONS'])
                    for x in CONFIG['SYSTEMS'][_system]['OPTIONS'].split(";"):
                        try:
                            k,v = x.split('=')
                        except ValueError:
                            #logger.debug('(OPTIONS) Value error %s ignoring %s %s',_system,k,v)
                            continue
                        if k == 'DISC':
                            continue
                        _options[k] = v
                    logger.debug('(OPTIONS) Options found for %s',_system)

                    if _mode == 'MASTER':
                        # linked_ipsc_slots() reads the effective stanza and
                        # current peer OPTIONS directly. Never retain a peer's
                        # old choice as shared system state.
                        CONFIG['SYSTEMS'][_system].pop('LINK_IPSC', None)
                    _link_slot = _options.get('IPSC') or _options.get('LINK_IPSC')
                    if _link_slot and _mode != 'MASTER':
                        _link_slot = _link_slot.strip()
                        if (_link_slot in CONFIG['SYSTEMS']
                                and CONFIG['SYSTEMS'][_link_slot]['MODE'] == 'IPSC'):
                            CONFIG['SYSTEMS'][_system]['LINK_IPSC'] = _link_slot
                            logger.info('(OPTIONS) %s - LINK_IPSC=%s', _system, _link_slot)
                        else:
                            logger.warning('(OPTIONS) %s - invalid LINK_IPSC "%s", ignoring',
                                           _system, _link_slot)
                    
                    if 'DIAL' in _options:
                        _options['DEFAULT_REFLECTOR'] = _options.pop('DIAL')
                    if 'TIMER' in _options:
                        _options['DEFAULT_UA_TIMER'] = _options.pop('TIMER')
                    if 'TS1' in _options:
                        _options['TS1_STATIC'] = _options.pop('TS1')
                    if 'TS2' in _options:
                        _options['TS2_STATIC'] = _options.pop('TS2')
                    if 'IDENTTG' in _options:
                        _options['OVERRIDE_IDENT_TG'] = _options.pop('IDENTTG')
                    elif 'VOICETG' in _options:
                        _options['OVERRIDE_IDENT_TG'] = _options.pop('VOICETG')                         
                    if 'IDENT' in _options:
                        _options['VOICE'] = _options.pop('IDENT')
                     
                    #DMR+ style options
                    if 'StartRef' in _options:
                        _options['DEFAULT_REFLECTOR'] = _options.pop('StartRef')
                    if 'RelinkTime' in _options:
                        # IPSC2 / DMR+ selfcare name for UA relink timer (minutes)
                        _options['DEFAULT_UA_TIMER'] = _options.pop('RelinkTime')
                    if 'TS1_1' in _options:
                        _options['TS1_STATIC'] = _options.pop('TS1_1')
                        if 'TS1_2' in _options:
                            _options['TS1_STATIC'] = ''.join([_options['TS1_STATIC'],',',_options.pop('TS1_2')])
                        if 'TS1_3' in _options:
                            _options['TS1_STATIC'] = ''.join([_options['TS1_STATIC'],',',_options.pop('TS1_3')])
                        if 'TS1_4' in _options:
                            _options['TS1_STATIC'] = ''.join([_options['TS1_STATIC'],',',_options.pop('TS1_4')])
                        if 'TS1_5' in _options:
                            _options['TS1_STATIC'] = ''.join([_options['TS1_STATIC'],',',_options.pop('TS1_5')])
                        if 'TS1_6' in _options:
                            _options['TS1_STATIC'] = ''.join([_options['TS1_STATIC'],',',_options.pop('TS1_6')])
                        if 'TS1_7' in _options:
                            _options['TS1_STATIC'] = ''.join([_options['TS1_STATIC'],',',_options.pop('TS1_7')])
                        if 'TS1_8' in _options:
                            _options['TS1_STATIC'] = ''.join([_options['TS1_STATIC'],',',_options.pop('TS1_8')])
                        if 'TS1_9' in _options:
                            _options['TS1_STATIC'] = ''.join([_options['TS1_STATIC'],',',_options.pop('TS1_9')])
                    if 'TS2_1' in _options:
                        _options['TS2_STATIC'] = _options.pop('TS2_1')
                        if 'TS2_2' in _options:
                            _options['TS2_STATIC'] = ''.join([_options['TS2_STATIC'],',', _options.pop('TS2_2')])
                        if 'TS2_3' in _options:
                            _options['TS2_STATIC'] = ''.join([_options['TS2_STATIC'],',',_options.pop('TS2_3')])
                        if 'TS2_4' in _options:
                            _options['TS2_STATIC'] = ''.join([_options['TS2_STATIC'],',',_options.pop('TS2_4')])
                        if 'TS2_5' in _options:
                            _options['TS2_STATIC'] = ''.join([_options['TS2_STATIC'],',',_options.pop('TS2_5')])
                        if 'TS2_6' in _options:
                            _options['TS2_STATIC'] = ''.join([_options['TS2_STATIC'],',',_options.pop('TS2_6')])
                        if 'TS2_7' in _options:
                            _options['TS2_STATIC'] = ''.join([_options['TS2_STATIC'],',',_options.pop('TS2_7')])
                        if 'TS2_8' in _options:
                            _options['TS2_STATIC'] = ''.join([_options['TS2_STATIC'],',',_options.pop('TS2_8')])
                        if 'TS2_9' in _options:
                            _options['TS2_STATIC'] = ''.join([_options['TS2_STATIC'],',',_options.pop('TS2_9')])

                    if 'UserLink' in _options:
                        _options.pop('UserLink')

                    if _mode in ('IPSC', 'HYTERA'):
                        _alias_now = talker_alias.parse_alias_option(
                            CONFIG['SYSTEMS'][_system].get('OPTIONS'))
                        _alias_label = (
                            '1' if _alias_now else '0' if _alias_now is False else 'default')
                        if CONFIG['SYSTEMS'][_system].get('_ALIAS_LOG') != _alias_label:
                            _alias_prev = CONFIG['SYSTEMS'][_system].get('_ALIAS_LOG')
                            CONFIG['SYSTEMS'][_system]['_ALIAS_LOG'] = _alias_label
                            if _alias_now is not None or _alias_prev not in (None, 'default'):
                                logger.info('(OPTIONS) %s ALIAS=%s', _system, _alias_label)
                        if 'ALIAS' in _options and _options['ALIAS'].lower() not in (
                                '0', '1', 'true', 'false', 'yes', 'no'):
                            logger.warning('(OPTIONS) %s - invalid ALIAS value "%s", ignoring',
                                           _system, _options['ALIAS'])
                    
                    if 'TS1_STATIC' not in _options:
                        _options['TS1_STATIC'] = False
                    
                    if 'TS2_STATIC' not in _options:
                        _options['TS2_STATIC'] = False
                        
                    if 'DEFAULT_REFLECTOR' not in _options:
                        _options['DEFAULT_REFLECTOR'] = 0
                    if is_invalid_dial_reflector(_options['DEFAULT_REFLECTOR']):
                        if not CONFIG['SYSTEMS'][_system].get('_opt_dial9_warned'):
                            logger.warning(
                                '(OPTIONS) %s DEFAULT_REFLECTOR=9 is invalid (dial-a-tg channel), treating as 0',
                                _system)
                            CONFIG['SYSTEMS'][_system]['_opt_dial9_warned'] = True
                        _options['DEFAULT_REFLECTOR'] = 0
                        _sanitized, _opt_changed = sanitize_invalid_default_reflector_options(
                            CONFIG['SYSTEMS'][_system].get('OPTIONS'))
                        if _opt_changed:
                            CONFIG['SYSTEMS'][_system]['OPTIONS'] = _sanitized
                        _persist_sanitized_options_to_selfcare(
                            _system, _sanitized if _opt_changed else None)
                    
                    if 'OVERRIDE_IDENT_TG' not in _options:
                        _options['OVERRIDE_IDENT_TG'] = False
                        
                    if 'DEFAULT_UA_TIMER' not in _options:
                        _options['DEFAULT_UA_TIMER'] = CONFIG['SYSTEMS'][_system]['DEFAULT_UA_TIMER']
                    
                    _prev_ident = CONFIG['SYSTEMS'][_system].get('VOICE_IDENT')
                    _new_ident = apply_voice_ident_from_options(
                        CONFIG['SYSTEMS'][_system], _options)
                    if _new_ident != _prev_ident:
                        logger.debug("(OPTIONS) %s - Setting voice ident to %s",_system,_new_ident)
                        
                    _override_ident_tg = int(
                        _options.get('OVERRIDE_IDENT_TG') or 0)
                    if int(CONFIG['SYSTEMS'][_system].get('OVERRIDE_IDENT_TG') or 0) != _override_ident_tg:
                        CONFIG['SYSTEMS'][_system]['OVERRIDE_IDENT_TG'] = _override_ident_tg
                        logger.debug("(OPTIONS) %s - Setting OVERRIDE_IDENT_TG to %s",_system,CONFIG['SYSTEMS'][_system]['OVERRIDE_IDENT_TG'])
                        
                    if 'LANG' in _options and _options['LANG'] in words and _options['LANG'] != CONFIG['SYSTEMS'][_system]['ANNOUNCEMENT_LANGUAGE'] :
                        CONFIG['SYSTEMS'][_system]['ANNOUNCEMENT_LANGUAGE'] = _options['LANG']
                        logger.debug("(OPTIONS) %s - Setting voice language to  %s",_system,CONFIG['SYSTEMS'][_system]['ANNOUNCEMENT_LANGUAGE'])
                        
                        
                    if 'SINGLE' in _options and (CONFIG['SYSTEMS'][_system]['SINGLE_MODE'] != bool(int(_options['SINGLE']))):
                        CONFIG['SYSTEMS'][_system]['SINGLE_MODE'] = bool(int(_options['SINGLE']))
                        logger.debug("(OPTIONS) %s - Setting SINGLE_MODE to %s",_system,CONFIG['SYSTEMS'][_system]['SINGLE_MODE'])
                    
                    if 'TS1_STATIC' not in _options or 'TS2_STATIC' not in _options or 'DEFAULT_REFLECTOR' not in _options or 'DEFAULT_UA_TIMER' not in _options:
                        logger.debug('(OPTIONS) %s - Required field missing, ignoring',_system)
                        continue
                    
                    if _options['TS1_STATIC'] == '':
                        _options['TS1_STATIC'] = False
                    if _options['TS2_STATIC'] == '':
                        _options['TS2_STATIC'] = False
                        
                    if _options['TS1_STATIC']:
                        _options['TS1_STATIC'] = re.sub(r"\s", "", str(_options['TS1_STATIC']))
                        if re.search(r"[^\d,]", _options['TS1_STATIC']):
                            logger.debug('(OPTIONS) %s - TS1_STATIC contains characters other than numbers and comma, ignoring',_system)
                            continue
                    
                    if _options['TS2_STATIC']:
                        _options['TS2_STATIC'] = re.sub(r"\s", "", str(_options['TS2_STATIC']))
                        if re.search(r"[^\d,]", _options['TS2_STATIC']):
                            logger.debug('(OPTIONS) %s - TS2_STATIC contains characters other than numbers and comma, ignoring',_system)
                            continue

                    # Shared MASTER: live statics are the union of connected peer
                    # OPTIONS (plus cfg defaults). Do not let one RPTO last-writer
                    # reset everyone else's TS1/TS2.
                    if _mode == 'MASTER' and master_has_peer_options(CONFIG['SYSTEMS'][_system]):
                        _u1, _u2 = union_peer_static_lists(CONFIG['SYSTEMS'][_system])
                        _options['TS1_STATIC'] = ','.join(_u1) if _u1 else False
                        _options['TS2_STATIC'] = ','.join(_u2) if _u2 else False
                    
                    if isinstance(_options['DEFAULT_REFLECTOR'], str) and not _options['DEFAULT_REFLECTOR'].isdigit():
                        logger.debug('(OPTIONS) %s - DEFAULT_REFLECTOR is not an integer, ignoring',_system)
                        continue
                    
                    if isinstance(_options['OVERRIDE_IDENT_TG'], str) and not _options['OVERRIDE_IDENT_TG'].isdigit():
                        logger.debug('(OPTIONS) %s - OVERRIDE_IDENT_TG is not an integer, ignoring',_system)
                        continue
                    
                    
                    if isinstance(_options['DEFAULT_UA_TIMER'], str) and not _options['DEFAULT_UA_TIMER'].isdigit():
                        logger.debug('(OPTIONS) %s - DEFAULT_REFLECTOR is not an integer, ignoring',_system)
                        continue
                        
                    _tmout = int(_options['DEFAULT_UA_TIMER'])
                    
                    if int(_options['DEFAULT_UA_TIMER']) != CONFIG['SYSTEMS'][_system]['DEFAULT_UA_TIMER']:
                        # Assign happens below. Do not remove_bridge_system + rebuild_bridge_index
                        # here: that walked every GEN_STAT leg and stalled USA ~2.8s every 26s.
                        # Existing ON/OFF legs keep the old TIMEOUT unless we patch them here.
                        logger.debug(
                            '(OPTIONS) %s DEFAULT_UA_TIMER %s -> %s',
                            _system,
                            CONFIG['SYSTEMS'][_system]['DEFAULT_UA_TIMER'],
                            int(_options['DEFAULT_UA_TIMER']))
                        update_system_bridge_timeouts(
                            _system, int(_options['DEFAULT_UA_TIMER']))
             
                    if int(_options['DEFAULT_REFLECTOR']) != CONFIG['SYSTEMS'][_system]['DEFAULT_REFLECTOR']:
                        if int(_options['DEFAULT_REFLECTOR']) > 0:
                            logger.debug('(OPTIONS) %s default reflector changed, updating',_system) 
                            reset_default_reflector(CONFIG['SYSTEMS'][_system]['DEFAULT_REFLECTOR'],_tmout,_system)
                            make_default_reflector(int(_options['DEFAULT_REFLECTOR']),_tmout,_system)
                        else:
                            logger.debug('(OPTIONS) %s default reflector disabled, updating',_system)
                            reset_default_reflector(CONFIG['SYSTEMS'][_system]['DEFAULT_REFLECTOR'],_tmout,_system)
                    
                    ts1 = []
                    if _options['TS1_STATIC'] != CONFIG['SYSTEMS'][_system]['TS1_STATIC']:
                        _static_changed = True
                        _tmout = int(_options['DEFAULT_UA_TIMER'])
                        logger.debug('(OPTIONS) %s TS1 static TGs changed, updating',_system)
                        ts1 = []
                        if CONFIG['SYSTEMS'][_system]['TS1_STATIC']:
                            ts1 = CONFIG['SYSTEMS'][_system]['TS1_STATIC'].split(',')
                            for tg in ts1:
                                if not tg:
                                    continue
                                tg = int(tg)
                                reset_static_tg(tg,1,_tmout,_system)   
                        if _options['TS1_STATIC']:
                            ts1 = _options['TS1_STATIC'].split(',')
                            for tg in ts1:
                                if not tg:
                                    continue
                                tg = int(tg)
                                make_static_tg(tg,1,_tmout,_system)
                    ts2 = []
                    if _options['TS2_STATIC'] != CONFIG['SYSTEMS'][_system]['TS2_STATIC']:
                        _static_changed = True
                        _tmout = int(_options['DEFAULT_UA_TIMER'])
                        logger.debug('(OPTIONS) %s TS2 static TGs changed, updating',_system)
                        if CONFIG['SYSTEMS'][_system]['TS2_STATIC']:
                            ts2 = CONFIG['SYSTEMS'][_system]['TS2_STATIC'].split(',')
                            for tg in ts2:
                                if not tg or int(tg) == 0 or int(tg) >= 16777215:
                                    continue
                                tg = int(tg)
                                reset_static_tg(tg,2,_tmout,_system)
                        ts2 = []
                        if _options['TS2_STATIC']:
                            ts2 = _options['TS2_STATIC'].split(',')
                            for tg in ts2:
                                if not tg or int(tg) == 0 or int(tg) >= 16777215:
                                    continue
                                tg = int(tg)
                                make_static_tg(tg,2,_tmout,_system)
                    
                    CONFIG['SYSTEMS'][_system]['TS1_STATIC'] =  _options['TS1_STATIC']
                    CONFIG['SYSTEMS'][_system]['TS2_STATIC'] = _options['TS2_STATIC']
                    CONFIG['SYSTEMS'][_system]['DEFAULT_REFLECTOR'] = int(_options['DEFAULT_REFLECTOR'])
                    CONFIG['SYSTEMS'][_system]['DEFAULT_UA_TIMER'] = int(_options['DEFAULT_UA_TIMER'])
        except Exception as e:
            logger.exception('(OPTIONS) caught exception: %s',e)
            mark_options_dirty(CONFIG)
            continue

    if _need_idx:
        _rebuild_reset_index()
    if _static_changed:
        notify_bridge_table_updated()

    _elapsed_ms = (time() - _t0) * 1000.0
    if _elapsed_ms >= 50.0:
        logger.info(
            '(DIAGNOSTICS) options_config took %.1fms (bridges=%d idx_keys=%d)',
            _elapsed_ms, len(BRIDGES), len(BRIDGE_IDX))


_selfcare_db = None


def _clients_id_from_peer(peer_id, peer):
    radio_id = (peer or {}).get('RADIO_ID')
    try:
        if radio_id not in (None, False, ''):
            if isinstance(radio_id, (bytes, bytearray)):
                return int(int_id(radio_id))
            return int(radio_id)
    except (TypeError, ValueError):
        pass
    try:
        return int(int_id(peer_id))
    except (TypeError, ValueError):
        return None


def _persist_sanitized_options_to_selfcare(system, options_str=None):
    """Rewrite sticky DIAL=9 on each connected peer's own OPTIONS, not a shared stanza string."""
    if _selfcare_db is None:
        return
    syscfg = CONFIG['SYSTEMS'].get(system) or {}
    if syscfg.get('MODE') == 'MASTER':
        updates = peer_options_sanitized_dial9(syscfg)
        for peer_id, remaining in updates:
            store_peer_options(syscfg, peer_id, remaining)
            int_id_val = _clients_id_from_peer(peer_id, (syscfg.get('PEERS') or {}).get(peer_id))
            if int_id_val is None:
                continue
            try:
                d = _selfcare_db.save_client_options(int_id_val, remaining)
                if hasattr(d, 'addErrback'):
                    d.addErrback(
                        lambda f, rid=int_id_val: logger.warning(
                            '(OPTIONS) selfcare persist failed for %s: %s', rid, f.getErrorMessage()))
            except Exception as err:
                logger.warning('(OPTIONS) selfcare persist failed for %s: %s', int_id_val, err)
        return
    if not options_str:
        return
    for peer_id, peer in (syscfg.get('PEERS') or {}).items():
        if peer.get('CONNECTION') not in (None, 'YES'):
            continue
        int_id_val = _clients_id_from_peer(peer_id, peer)
        if int_id_val is None:
            continue
        try:
            d = _selfcare_db.save_client_options(int_id_val, options_str)
            if hasattr(d, 'addErrback'):
                d.addErrback(
                    lambda f, rid=int_id_val: logger.warning(
                        '(OPTIONS) selfcare persist failed for %s: %s', rid, f.getErrorMessage()))
        except Exception as err:
            logger.warning('(OPTIONS) selfcare persist failed for %s: %s', int_id_val, err)


@inlineCallbacks
def ipsc_selfcare_poll():
    """Apply selfcare TS1/TS2 options for connected IPSC and Hytera repeaters."""
    ss = CONFIG.get('SELF SERVICE', {})
    if not ss.get('ENABLED') or _selfcare_db is None:
        return
    try:
        rows = yield _selfcare_db.select_modified_repeaters()
        if not rows:
            return
        for int_id_val, options, mode in rows:
            protocol = 'HYTERA' if mode == HYTERA_CLIENT_MODE else 'IPSC'
            opt_str = (options.decode('utf-8', errors='ignore')
                       if isinstance(options, bytes) else str(options))
            if not opt_str or not opt_str.strip():
                logger.warning(
                    '(SELF SERVICE) %s int_id %s modified but options empty — clearing flag',
                    protocol, int_id_val)
                yield _selfcare_db.clear_modified(int_id_val)
                continue
            finder = (find_hytera_peer_for_radio_id
                      if mode == HYTERA_CLIENT_MODE
                      else find_ipsc_peer_for_radio_id)
            slot, peer_id = finder(CONFIG['SYSTEMS'], int_id_val)
            if not slot:
                logger.warning(
                    '(SELF SERVICE) %s int_id %s modified but no connected %s slot',
                    protocol, int_id_val, protocol)
                continue
            CONFIG['SYSTEMS'][slot]['OPTIONS'] = opt_str
            mark_options_dirty(CONFIG)
            remaining, had_disc = apply_selfcare_options(slot, peer_id, opt_str)
            if had_disc:
                CONFIG['SYSTEMS'][slot]['OPTIONS'] = remaining
                mark_options_dirty(CONFIG)
                yield _selfcare_db.save_client_options(int_id_val, remaining)
            try:
                if remaining or not had_disc:
                    options_config()
            except Exception:
                logger.exception(
                    '(SELF SERVICE) options_config failed for %s %s on %s',
                    protocol, int_id_val, slot)
                continue
            yield _selfcare_db.clear_modified(int_id_val)
            logger.info('(SELF SERVICE) Applied options for %s %s on %s: %s',
                        protocol, int_id_val, slot,
                        remaining if had_disc else opt_str)
    except Exception as err:
        logger.exception('(SELF SERVICE) poll error: %s', err)


@inlineCallbacks
def hotspot_selfcare_disc_poll():
    """Apply DISC=1 from MariaDB for hotspots without waiting for proxy RPTO."""
    ss = CONFIG.get('SELF SERVICE', {})
    if not ss.get('ENABLED') or _selfcare_db is None:
        return
    try:
        rows = yield _selfcare_db.select_hotspot_disc_pending()
        if not rows:
            return
        for int_id_val, options in rows:
            opt_str = (options.decode('utf-8', errors='ignore')
                       if isinstance(options, bytes) else str(options))
            if not opt_str or not selfcare_disconnect_requested(opt_str):
                continue
            system, peer_id = find_hotspot_master_peer(CONFIG['SYSTEMS'], int_id_val)
            if not system:
                logger.warning(
                    '(SELF SERVICE) Hotspot int_id %s DISC=1 but no connected master peer',
                    int_id_val)
                continue
            remaining, had_disc = apply_selfcare_options(system, peer_id, opt_str)
            store_peer_options(CONFIG['SYSTEMS'][system], peer_id, remaining)
            yield _selfcare_db.save_client_options(int_id_val, remaining)
            yield _selfcare_db.clear_modified_client(int_id_val)
            logger.info('(SELF SERVICE) Hotspot disconnect applied for int_id %s on %s',
                        int_id_val, system)
    except Exception as err:
        logger.exception('(SELF SERVICE) hotspot disc poll error: %s', err)


def _ta_fragment(schedule, frame_type, vseq, voice_emb):
    """Voice LC, or a talker-alias block when this superframe carries one."""
    if schedule is None:
        return voice_emb[vseq]
    try:
        return schedule.fragment(frame_type, vseq, voice_emb)
    except Exception:
        logger.debug('Talker Alias embed failed', exc_info=True)
        return voice_emb[vseq]


def _emb_for_target(schedule, frame_type, vseq, voice_emb, system_cfg):
    """Alias block, or talkgroup LC when this repeater has ALIAS=0.

    Homebrew masters keep the alias in the packet. send_peers strips it
    for an individual hotspot that opted out. Hytera and IPSC are one
    repeater, so the choice is made here.
    """
    mode = (system_cfg or {}).get('MODE')
    if mode in ('HYTERA', 'IPSC') and not talker_alias.destination_enabled(system_cfg):
        return voice_emb[vseq]
    return _ta_fragment(schedule, frame_type, vseq, voice_emb)


class routerOBP(OPENBRIDGE):

    def __init__(self, _name, _config, _report):
        OPENBRIDGE.__init__(self, _name, _config, _report)
        self.STATUS = {}
        
    def get_rptr(self,_sid):
        _int_peer_id = int_id(_sid)
        if _int_peer_id in local_subscriber_ids:
            return local_subscriber_ids[_int_peer_id]
        elif _int_peer_id in subscriber_ids:
            return subscriber_ids[_int_peer_id]
        elif _int_peer_id in peer_ids:
            return peer_ids[_int_peer_id]
        else:
            return _int_peer_id

                
    def to_target(self, _peer_id, _rf_src, _dst_id, _seq, _slot, _call_type, _frame_type, _dtype_vseq, _stream_id, _data, pkt_time, dmrpkt, _bits,_bridge,_system,_noOBP,sysIgnore, _hops = b'', _source_server = b'\x00\x00\x00\x00', _ber = b'\x00', _rssi = b'\x00', _source_rptr = b'\x00\x00\x00\x00', _new_generation=False):
        _sysIgnore = sysIgnore
        try:
            talker_alias.note_embedded(_rf_src, _frame_type, _dtype_vseq, dmrpkt)
        except Exception:
            logger.debug('(%s) Talker Alias ingest failed', self._system, exc_info=True)
        for _target in BRIDGES[_bridge]:
            if (_target['SYSTEM'] != self._system) and (_target['ACTIVE']):
                _target_status = systems[_target['SYSTEM']].STATUS
                _target_system = self._CONFIG['SYSTEMS'][_target['SYSTEM']]
                _late_join = _late_join_active(
                    _target['SYSTEM'], _target['TS'], _target['TGID'],
                    pkt_time, _stream_id)
                # A Hytera RF slot can reject a new stream while its previous
                # call is winding down. Retain a real incoming VHEAD until the
                # stream is admitted so a delayed start keeps valid LC and
                # identity context rather than requiring a synthetic header.
                _hytera_header_key = (
                    _target['SYSTEM'], _target['TS'], _target['TGID'])
                if (_target_system['MODE'] == 'HYTERA'
                        and _frame_type == HBPF_DATA_SYNC
                        and _dtype_vseq == HBPF_SLT_VHEAD):
                    self.STATUS[_stream_id].setdefault(
                        '_HYTERA_DEFERRED_VHEAD', {})[_hytera_header_key] = (
                            _data, _bits, dmrpkt, pkt_time)
                # A destination system/slot may appear through several bridge
                # aliases. Send this packet only once: delivering the same
                # stream ID under multiple TGIDs corrupts single-stream
                # consumers such as HosePipe.
                _ignore_key = (_target['SYSTEM'], _target['TS'])
                if _ignore_key in _sysIgnore:
                    #logger.debug("(DEDUP) OBP Source Skipping system %s TS: %s",_target['SYSTEM'],_target['TS'])
                    continue
                if _target_system['MODE'] == 'OPENBRIDGE':
                    if _noOBP == True or is_parrot_bridge(_bridge):
                        continue
                    #If target has quenched us, don't send
                    if _target_system.get('_bcsq', {}).get(_target['TGID']) == _stream_id:
                        #logger.info('(%s) Conference Bridge: %s, is Source Quenched for Stream ID: %s, skipping system: %s TS: %s, TGID: %s', self._system, _bridge, int_id(_stream_id), _target['SYSTEM'], _target['TS'], int_id(_target['TGID']))
                        continue
                    
                    #If target has missed 6 (on 1 min) of keepalives, don't send
                    if _target_system['ENHANCED_OBP'] and ('_bcka' not in _target_system or _target_system['_bcka'] < pkt_time - 60):
                        continue
                    
                    #If talkgroup is prohibited by ACL
                    if self._CONFIG['GLOBAL']['USE_ACL']:
                        if not acl_check(_target['TGID'], self._CONFIG['GLOBAL']['TG1_ACL']):
                            #logger.info('(%s) TGID prohibited by ACL, not sending', _target['SYSTEM'], int_id(_dst_id))
                            continue
                        
                        if not acl_check(_target['TGID'],_target_system['TG1_ACL']):
                            #logger.info('(%s) TGID prohibited by ACL, not sending', _target['SYSTEM'])
                            continue
                        
                    
                    # Is this a new call stream on the target?
                    _target_generation_changed = (
                        _new_generation
                        or (_stream_id in _target_status
                            and (_target_status[_stream_id].get('RFS') != _rf_src
                                 or _target_status[_stream_id].get('TGID') != _dst_id
                                 or _target_status[_stream_id].get('RX_PEER') != _peer_id)))
                    if (_stream_id not in _target_status or _target_generation_changed):
                        # This is a new call stream on the target
                        _target_status[_stream_id] = {
                            'START':     pkt_time,
                            'CONTENTION':False,
                            'RFS':       _rf_src,
                            'TGID':      _dst_id,
                            'RX_PEER': _peer_id,
                            # Inbound LoopControl may see this stub first — keep packet stats present
                            'packets': 0,
                            'loss': 0,
                            'crcs': set(),
                            'lastSeq': False,
                            'lastData': False,
                            'TARGET_LC': {},
                        }
                    remember_stream_origin(
                        _target_status[_stream_id], _source_server)
                    mark_originated_obp_stub(
                        _target_status[_stream_id], perf_counter())
                    _target_lc_map = _target_status[_stream_id].setdefault(
                        'TARGET_LC', {})
                    if _target['TGID'] not in _target_lc_map:
                        _src_lc = LC_OPT
                        if _stream_id in self.STATUS and 'LC' in self.STATUS[_stream_id]:
                            _src_lc = self.STATUS[_stream_id]['LC'][0:3]
                        dst_lc = b''.join([_src_lc, _target['TGID'], _rf_src])
                        _target_lc_map[_target['TGID']] = {
                            'START': pkt_time,
                            'H_LC': bptc.encode_header_lc(dst_lc),
                            'T_LC': bptc.encode_terminator_lc(dst_lc),
                            'EMB_LC': bptc.encode_emblc(dst_lc),
                            'TA': talker_alias.AliasSchedule(_rf_src),
                        }
                        logger.debug('(%s) Conference Bridge: %s, Call Bridged to OBP System: %s TS: %s, TGID: %s', self._system, _bridge, _target['SYSTEM'], _target['TS'], int_id(_target['TGID']))
                        if CONFIG['REPORTS']['REPORT']:
                            systems[_target['SYSTEM']]._report.send_bridgeEvent(group_voice_event('START', 'TX', _target['SYSTEM'], int_id(_stream_id), int_id(_peer_id), int_id(_rf_src), _target['TS'], int_id(_target['TGID']), _rssi))
                    _target_lc = _target_lc_map[_target['TGID']]

                    # Record the time of this packet so we can later identify a stale stream
                    _target_status[_stream_id]['LAST'] = pkt_time
                    # Clear the TS bit -- all OpenBridge streams are effectively on TS1
                    _tmp_bits = _bits & ~(1 << 7)

                    # Assemble transmit HBP packet header
                    _tmp_data = b''.join([_data[:8], _target['TGID'], _data[11:15], _tmp_bits.to_bytes(1, 'big'), _data[16:20]])

                    # MUST TEST FOR NEW STREAM AND IF SO, RE-WRITE THE LC FOR THE TARGET
                    # MUST RE-WRITE DESTINATION TGID IF DIFFERENT
                    # if _dst_id != rule['DST_GROUP']:
                    # Keep each fanout leg isolated: LC rewriting for one target
                    # must never become the input payload for the next target.
                    _tx_dmrpkt = dmrpkt
                    dmrbits = bitarray(endian='big')
                    dmrbits.frombytes(_tx_dmrpkt)
                    # Create a voice header packet (FULL LC)
                    if _frame_type == HBPF_DATA_SYNC and _dtype_vseq == HBPF_SLT_VHEAD:
                        try:
                            dmrbits = _target_lc['H_LC'][0:98] + dmrbits[98:166] + _target_lc['H_LC'][98:197]
                        except KeyError:
                            logger.debug('(%s) KeyError - H_LC, skipping', self._system)
                            continue
                    # Create a voice terminator packet (FULL LC)
                    elif _frame_type == HBPF_DATA_SYNC and _dtype_vseq == HBPF_SLT_VTERM:
                        try:
                            dmrbits = _target_lc['T_LC'][0:98] + dmrbits[98:166] + _target_lc['T_LC'][98:197]
                        except KeyError:
                            logger.debug('(%s) KeyError - T_LC, skipping', self._system)
                        if CONFIG['REPORTS']['REPORT']:
                            call_duration = pkt_time - _target_lc['START']
                            systems[_target['SYSTEM']]._report.send_bridgeEvent('GROUP VOICE,END,TX,{},{},{},{},{},{},{:.2f}'.format(_target['SYSTEM'], int_id(_stream_id), int_id(_peer_id), int_id(_rf_src), _target['TS'], int_id(_target['TGID']), call_duration).encode(encoding='utf-8', errors='ignore'))
                    # Create a Burst B-E packet (Embedded LC)
                    elif _dtype_vseq in [1,2,3,4]:
                        try:
                            dmrbits = dmrbits[0:116] + _ta_fragment(_target_lc.get('TA'), _frame_type, _dtype_vseq, _target_lc['EMB_LC']) + dmrbits[148:264]
                        except KeyError:
                            logger.debug('(%s) KeyError - EMB_LC, skipping', self._system)
                            continue
                    _tx_dmrpkt = dmrbits.tobytes()
                    _tmp_data = b''.join([_tmp_data, _tx_dmrpkt])

                else:
                    # BEGIN CONTENTION HANDLING
                    #
                    # The rules for each of the 4 "ifs" below are listed here for readability. The Frame To Send is:
                    #   From a different group than last RX from this HBSystem, but it has been less than Group Hangtime
                    #   From a different group than last TX to this HBSystem, but it has been less than Group Hangtime
                    #   From the same group as the last RX from this HBSystem, but from a different subscriber, and it has been less than stream timeout
                    #   From the same group as the last TX to this HBSystem, but from a different subscriber, and it has been less than stream timeout
                    # The "continue" at the end of each means the next iteration of the for loop that tests for matching rules
                    #
                    # Hang time of zero does not reserve the slot, but a stream
                    # that is still transmitting does. Private calls are not
                    # this talkgroup, so the hang-time test below would miss them.
                    _target_slot_status = _target_status[_target['TS']]
                    _static_bypass = _static_hangtime_bypass(
                        _target_slot_status, _target['TGID'])
                    if (not _static_bypass
                            and _target_system['GROUP_HANGTIME'] <= 0 and (
                            (_target_status[_target['TS']]['RX_TYPE'] != HBPF_SLT_VTERM
                             and _target['TGID'] != _target_status[_target['TS']]['RX_TGID']
                             and (pkt_time - _target_status[_target['TS']]['RX_TIME']) < STREAM_TO)
                            or (_target_status[_target['TS']]['TX_TYPE'] != HBPF_SLT_VTERM
                                and _target['TGID'] != _target_status[_target['TS']]['TX_TGID']
                                and (pkt_time - _target_status[_target['TS']]['TX_TIME']) < STREAM_TO))):
                        if self.STATUS[_stream_id]['CONTENTION'] == False:
                            self.STATUS[_stream_id]['CONTENTION'] = True
                            logger.info('(%s) Call not routed to TGID %s, target slot is in a call: HBSystem: %s, TS: %s', self._system, int_id(_target['TGID']), _target['SYSTEM'], _target['TS'])
                        continue
                    if (not _static_bypass
                            and (_target['TGID'] != _target_status[_target['TS']]['RX_TGID'])
                            and ((pkt_time - _target_status[_target['TS']]['RX_TIME']) < _target_system['GROUP_HANGTIME'])):
                        if self.STATUS[_stream_id]['CONTENTION'] == False:
                            self.STATUS[_stream_id]['CONTENTION'] = True
                            logger.info('(%s) Call not routed to TGID %s, target active or in group hangtime: HBSystem: %s, TS: %s, TGID: %s', self._system, int_id(_target['TGID']), _target['SYSTEM'], _target['TS'], int_id(_target_status[_target['TS']]['RX_TGID']))
                        continue
                    if (not _static_bypass
                            and (_target['TGID'] != _target_status[_target['TS']]['TX_TGID'])
                            and ((pkt_time - _target_status[_target['TS']]['TX_TIME']) < _target_system['GROUP_HANGTIME'])):
                        if self.STATUS[_stream_id]['CONTENTION'] == False:
                            self.STATUS[_stream_id]['CONTENTION'] = True
                            logger.info('(%s) Call not routed to TGID%s, target in group hangtime: HBSystem: %s, TS: %s, TGID: %s', self._system, int_id(_target['TGID']), _target['SYSTEM'], _target['TS'], int_id(_target_status[_target['TS']]['TX_TGID']))
                        continue
                    if (not _late_join
                            and not _static_bypass
                            and (_target['TGID'] == _target_status[_target['TS']]['RX_TGID'])
                            and _target_status[_target['TS']]['RX_TYPE'] != HBPF_SLT_VTERM
                            and ((pkt_time - _target_status[_target['TS']]['RX_TIME']) < STREAM_TO)):
                        if self.STATUS[_stream_id]['CONTENTION'] == False:
                            self.STATUS[_stream_id]['CONTENTION'] = True
                            logger.info('(%s) Call not routed to TGID%s, matching call already active on target: HBSystem: %s, TS: %s, TGID: %s', self._system, int_id(_target['TGID']), _target['SYSTEM'], _target['TS'], int_id(_target_status[_target['TS']]['RX_TGID']))
                        continue
                    if (not _late_join
                            and not _static_bypass
                            and (_target['TGID'] == _target_status[_target['TS']]['TX_TGID'])
                            and _target_status[_target['TS']]['TX_TYPE'] != HBPF_SLT_VTERM
                            and (_rf_src != _target_status[_target['TS']]['TX_RFS'])
                            and ((pkt_time - _target_status[_target['TS']]['TX_TIME']) < STREAM_TO)):
                        if self.STATUS[_stream_id]['CONTENTION'] == False:
                            self.STATUS[_stream_id]['CONTENTION'] = True
                            logger.info('(%s) Call not routed for subscriber %s, call route in progress on target: HBSystem: %s, TS: %s, TGID: %s, SUB: %s', self._system, int_id(_rf_src), _target['SYSTEM'], _target['TS'], int_id(_target_status[_target['TS']]['TX_TGID']), int_id(_target_status[_target['TS']]['TX_RFS']))
                        continue

                    if _static_bypass:
                        _consume_static_hangtime_bypass(
                            _target_slot_status, _target['TGID'])

                    # Is this a new call stream?
                    if (_new_generation
                            or _target_status[_target['TS']]['TX_STREAM_ID'] != _stream_id
                            or _target_status[_target['TS']]['TX_TGID'] != _target['TGID']
                            or _target_status[_target['TS']]['TX_RFS'] != _rf_src
                            or _target_status[_target['TS']]['TX_PEER'] != _peer_id):
                        # Record the DST TGID and Stream ID
                        _target_status[_target['TS']]['TX_START'] = pkt_time
                        _target_status[_target['TS']]['TX_TGID'] = _target['TGID']
                        _target_status[_target['TS']]['TX_STREAM_ID'] = _stream_id
                        _target_status[_target['TS']]['TX_RFS'] = _rf_src
                        _target_status[_target['TS']]['TX_PEER'] = _peer_id
                        # Generate LCs (full and EMB) for the TX stream
                        dst_lc = b''.join([self.STATUS[_stream_id]['LC'][0:3], _target['TGID'], _rf_src])
                        _target_status[_target['TS']]['TX_H_LC'] = bptc.encode_header_lc(dst_lc)
                        _target_status[_target['TS']]['TX_T_LC'] = bptc.encode_terminator_lc(dst_lc)
                        _target_status[_target['TS']]['TX_EMB_LC'] = bptc.encode_emblc(dst_lc)
                        _target_status[_target['TS']]['TX_TA'] = talker_alias.AliasSchedule(_rf_src)
                        talker_alias.remember_voice(
                            _target['SYSTEM'], _stream_id,
                            _target_status[_target['TS']]['TX_EMB_LC'])
                        logger.debug('(%s) Generating TX FULL and EMB LCs for HomeBrew destination: System: %s, TS: %s, TGID: %s', self._system, _target['SYSTEM'], _target['TS'], int_id(_target['TGID']))
                        logger.debug('(%s) Conference Bridge: %s, Call Bridged to HBP System: %s TS: %s, TGID: %s', self._system, _bridge, _target['SYSTEM'], _target['TS'], int_id(_target['TGID']))
                        if CONFIG['REPORTS']['REPORT']:
                            systems[_target['SYSTEM']]._report.send_bridgeEvent(group_voice_event('START', 'TX', _target['SYSTEM'], int_id(_stream_id), int_id(_peer_id), int_id(_rf_src), _target['TS'], int_id(_target['TGID']), _rssi))

                    # Set other values for the contention handler to test next time there is a frame to forward
                    _target_status[_target['TS']]['TX_TIME'] = pkt_time
                    _target_status[_target['TS']]['TX_TYPE'] = hbp_slot_type(_frame_type, _dtype_vseq)

                    # Handle any necessary re-writes for the destination
                    if _system['TS'] != _target['TS']:
                        _tmp_bits = _bits ^ 1 << 7
                    else:
                        _tmp_bits = _bits

                    # Assemble transmit HBP packet header
                    _tmp_data = b''.join([_data[:8], _target['TGID'], _data[11:15], _tmp_bits.to_bytes(1, 'big'), _data[16:20]])

                    # MUST TEST FOR NEW STREAM AND IF SO, RE-WRITE THE LC FOR THE TARGET
                    # MUST RE-WRITE DESTINATION TGID IF DIFFERENT
                    # if _dst_id != rule['DST_GROUP']:
                    # Keep each fanout leg isolated: LC rewriting for one target
                    # must never become the input payload for the next target.
                    _tx_dmrpkt = dmrpkt
                    dmrbits = bitarray(endian='big')
                    dmrbits.frombytes(_tx_dmrpkt)
                    # Create a voice header packet (FULL LC)
                    if _frame_type == HBPF_DATA_SYNC and _dtype_vseq == HBPF_SLT_VHEAD:
                        dmrbits = _target_status[_target['TS']]['TX_H_LC'][0:98] + dmrbits[98:166] + _target_status[_target['TS']]['TX_H_LC'][98:197]
                    # Create a voice terminator packet (FULL LC)
                    elif _frame_type == HBPF_DATA_SYNC and _dtype_vseq == HBPF_SLT_VTERM:
                        dmrbits = _target_status[_target['TS']]['TX_T_LC'][0:98] + dmrbits[98:166] + _target_status[_target['TS']]['TX_T_LC'][98:197]
                        if CONFIG['REPORTS']['REPORT']:
                            call_duration = pkt_time - _target_status[_target['TS']]['TX_START']
                            systems[_target['SYSTEM']]._report.send_bridgeEvent('GROUP VOICE,END,TX,{},{},{},{},{},{},{:.2f}'.format(_target['SYSTEM'], int_id(_stream_id), int_id(_peer_id), int_id(_rf_src), _target['TS'], int_id(_target['TGID']), call_duration).encode(encoding='utf-8', errors='ignore'))
                    # Create a Burst B-E packet (Embedded LC)
                    elif _dtype_vseq in [1,2,3,4]:
                        dmrbits = dmrbits[0:116] + _emb_for_target(_target_status[_target['TS']].get('TX_TA'), _frame_type, _dtype_vseq, _target_status[_target['TS']]['TX_EMB_LC'], _target_system) + dmrbits[148:264]
                    _tx_dmrpkt = dmrbits.tobytes()
                    #_tmp_data = b''.join([_tmp_data, _tx_dmrpkt, b'\x00\x00']) # Add two bytes of nothing since OBP doesn't include BER & RSSI bytes #_data[53:55]
                    _tmp_data = b''.join([_tmp_data, _tx_dmrpkt])

                # Transmit the packet to the destination system
                if _target_system['MODE'] == 'HYTERA':
                    # If contention suppressed the real VHEAD but later
                    # admitted a voice burst, send that original header first.
                    # Otherwise the Hytera encoder starts with the headerless
                    # EEEE fallback, which causes intermittent audio and stale
                    # TG/source displays on an RD985.
                    _deferred_headers = self.STATUS[_stream_id].get(
                        '_HYTERA_DEFERRED_VHEAD', {})
                    _deferred_vhead = _deferred_headers.pop(
                        _hytera_header_key, None)
                    _is_vhead = (
                        _frame_type == HBPF_DATA_SYNC
                        and _dtype_vseq == HBPF_SLT_VHEAD)
                    _is_voice = _frame_type in (
                        HBPF_VOICE, HBPF_VOICE_SYNC)
                    if (_deferred_vhead is not None and not _is_vhead
                            and _is_voice and not _late_join):
                        (_header_data, _header_bits, _header_dmrd,
                         _header_time) = _deferred_vhead
                        # A target can suppress a new stream for its whole
                        # group-hangtime window. Keep its genuine VHEAD long
                        # enough to replay it when the first voice burst is
                        # admitted, rather than falling back to headerless
                        # native framing. Never replay it for a terminator.
                        if _hytera_deferred_vhead_valid(
                                _header_time, pkt_time,
                                _target_system['GROUP_HANGTIME']):
                            if _system['TS'] != _target['TS']:
                                _header_bits ^= 1 << 7
                            _header_lc_bits = bitarray(endian='big')
                            _header_lc_bits.frombytes(_header_dmrd)
                            _header_lc_bits = (
                                _target_status[_target['TS']]['TX_H_LC'][0:98]
                                + _header_lc_bits[98:166]
                                + _target_status[_target['TS']]['TX_H_LC'][98:197])
                            _header_packet = b''.join([
                                _header_data[:8], _target['TGID'],
                                _header_data[11:15],
                                _header_bits.to_bytes(1, 'big'),
                                _header_data[16:20],
                                _header_lc_bits.tobytes()])
                            systems[_target['SYSTEM']].send_system(
                                _header_packet, _hops, _ber, _rssi,
                                _source_server, _source_rptr)
                            logger.info(
                                '(%s) Replayed deferred Hytera VHEAD to %s '
                                'TS%s TGID %s after %.2fs contention',
                                self._system, _target['SYSTEM'],
                                _target['TS'], int_id(_target['TGID']),
                                pkt_time - _header_time)
                    systems[_target['SYSTEM']].send_system(
                        _tmp_data, _hops, _ber, _rssi, _source_server,
                        _source_rptr, _late_join=_late_join,
                        _late_join_sequence=(
                            _late_join_wire_sequence(
                                _seq, self.STATUS[_stream_id].get('packets', 1))
                            if _late_join else None))
                else:
                    systems[_target['SYSTEM']].send_system(
                        _tmp_data, _hops, _ber, _rssi, _source_server,
                        _source_rptr)
                _sysIgnore.append(_ignore_key)
                    #logger.debug('(%s) Packet routed by bridge: %s to system: %s TS: %s, TGID: %s', self._system, _bridge, _target['SYSTEM'], _target['TS'], int_id(_target['TGID']))
                #Ignore this system and TS pair if it's called again on this packet
        return(_sysIgnore)
    
    def sendDataToHBP(self,_d_system,_d_slot,_dst_id,_tmp_bits,_data,dmrpkt,_rf_src,_stream_id,_peer_id):
        _int_dst_id = int_id(_dst_id)
        #Assemble transmit HBP packet header
        _tmp_data = b''.join([_data[:15], _tmp_bits.to_bytes(1, 'big'), _data[16:20]])
        _tmp_data = b''.join([_tmp_data, dmrpkt])
        systems[_d_system].send_system(_tmp_data)
        logger.debug('(%s) UNIT Data Bridged to HBP on slot 1: %s DST_ID: %s',self._system,_d_system,_int_dst_id)
        if CONFIG['REPORTS']['REPORT']:
            systems[_d_system]._report.send_bridgeEvent('UNIT DATA,DATA,TX,{},{},{},{},{},{}'.format(_d_system, int_id(_stream_id), int_id(_peer_id), int_id(_rf_src), 1, _int_dst_id).encode(encoding='utf-8', errors='ignore'))
        
    def sendDataToOBP(self,_target,_data,dmrpkt,pkt_time,_stream_id,_dst_id,_peer_id,_rf_src,_bits,_slot,_hops = b'',_source_server = b'\x00\x00\x00\x00', _ber = b'\x00', _rssi = b'\x00', _source_rptr = b'\x00\x00\x00\x00', _voice=False):

        _int_dst_id = int_id(_dst_id)
        _target_status = systems[_target].STATUS
        _target_system = self._CONFIG['SYSTEMS'][_target]

        
        #If target has missed 6 (on 1 min) of keepalives, don't send
        if _target_system['ENHANCED_OBP'] and '_bcka' in _target_system and _target_system['_bcka'] < pkt_time - 60:
            return
        
        if (_stream_id not in _target_status):
            # This is a new call stream on the target
            _target_status[_stream_id] = {
                'START':     pkt_time,
                'CONTENTION':False,
                'RFS':       _rf_src,
                'TGID':      _dst_id,
                'RX_PEER':   _peer_id,
                # Match group OBP stub counters — inbound may see this first
                'packets': 0,
                'loss': 0,
                'crcs': set(),
                'lastSeq': False,
                'lastData': False,
            }
        remember_stream_origin(_target_status[_stream_id], _source_server)
            
        mark_originated_obp_stub(_target_status[_stream_id], perf_counter())
        # Record the time of this packet so we can later identify a stale stream
        _target_status[_stream_id]['LAST'] = pkt_time
        # Clear the TS bit -- all OpenBridge streams are effectively on TS1
        #_tmp_bits = _bits & ~(1 << 7)
        #rewrite slot if required
        if _slot == 2:
            _tmp_bits = _bits ^ 1 << 7
        else: 
            _tmp_bits = _bits 
        #Assemble transmit HBP packet header
        _tmp_data = b''.join([_data[:15], _tmp_bits.to_bytes(1, 'big'), _data[16:20]])
        _tmp_data = b''.join([_tmp_data, dmrpkt])
        systems[_target].send_system(_tmp_data,_hops,_ber,_rssi, _source_server, _source_rptr)
        if _voice:
            logger.debug('(%s) UNIT voice transited to OBP System: %s DST_ID: %s',
                         self._system, _target, _int_dst_id)
            return
        logger.debug('(%s) UNIT Data Bridged to OBP System: %s DST_ID: %s', self._system, _target,_int_dst_id)
        if CONFIG['REPORTS']['REPORT']:
            systems[_target]._report.send_bridgeEvent('UNIT DATA,DATA,TX,{},{},{},{},{},{}'.format(_target, int_id(_stream_id), int_id(_peer_id), int_id(_rf_src), 1, _int_dst_id).encode(encoding='utf-8', errors='ignore'))


    def dmrd_received(self, _peer_id, _rf_src, _dst_id, _seq, _slot, _call_type, _frame_type, _dtype_vseq, _stream_id, _data,_hash, _hops = b'', _source_server = b'\x00\x00\x00\x00', _ber = b'\x00', _rssi = b'\x00', _source_rptr = b'\x00\x00\x00\x00'):
        
        pkt_time = time()
        dmrpkt = _data[20:53]
        _bits = _data[15]

        #pkt_crc = Crc32.calc(_data[4:53])
        #_pkt_crc = Crc32.calc(dmrpkt)
        
        _int_dst_id = int_id(_dst_id)

        # Parrot (TG 9990) is HBP/PEER only — never bridge through OpenBridge.
        if is_parrot_talkgroup(_int_dst_id):
            return

        _data_call = False

        # Match UNIT data, SMS/GPS, and send it to the dst_id if it is in SUB_MAP.
        # A text is several CSBKs then the body. The first CSBK creates the
        # stream, so later CSBKs must stay data. Otherwise they open a private
        # voice call on the far master and the message never assembles.
        _obp_unit_data = False
        _obp_stream = self.STATUS.get(_stream_id)
        _obp_csbk = (
            _dtype_vseq == 3
            and (_obp_stream is None or _obp_stream.get('DATA')))
        if (_call_type == 'unit'
                and _frame_type == HBPF_DATA_SYNC
                and (_dtype_vseq in (6, 7, 8) or _obp_csbk)):
            _obp_unit_data = True
        
            _int_dst_id = int_id(_dst_id)
##        if ahex(dmrpkt)[27:-27] == b'd5d7f77fd757':
            # This is a data call
            _data_call = True
            
            # Is this a new call stream?
            if (_stream_id not in self.STATUS):
                
                # This is a new call stream
                self.STATUS[_stream_id] = {
                    'START':     pkt_time,
                    'CONTENTION':False,
                    'RFS':       _rf_src,
                    'TGID':      _dst_id,
                    '1ST': perf_counter(),
                    'lastSeq': False,
                    'lastData': False,
                    'RX_PEER': _peer_id,
                    'packets': 0,
                    'crcs': set(),
                    'LC': b''.join([LC_OPT,_dst_id,_rf_src]),
                    'DATA': True,
                }
                remember_stream_origin(self.STATUS[_stream_id], _source_server)
            else:
                # Outbound stubs / races — harden before LoopControl
                _obp_st = self.STATUS[_stream_id]
                remember_stream_origin(_obp_st, _source_server)
                _obp_st.setdefault('1ST', perf_counter())
                _obp_st.setdefault('LC', b''.join([LC_OPT,_dst_id,_rf_src]))
                _obp_st.setdefault('packets', 0)
                _obp_st.setdefault('crcs', set())
                _obp_st.setdefault('lastSeq', False)
                _obp_st.setdefault('lastData', False)
                _obp_st['DATA'] = True
            
            self.STATUS[_stream_id]['LAST'] = pkt_time
            self.STATUS[_stream_id].setdefault('packets', 0)
            self.STATUS[_stream_id].setdefault('crcs', set())
            self.STATUS[_stream_id]['packets'] = self.STATUS[_stream_id]['packets'] + 1
            
            hr_times = {}
            for system in systems: 
                if system != self._system and CONFIG['SYSTEMS'][system]['MODE'] != 'OPENBRIDGE':
                        for _sysslot in systems[system].STATUS:
                            if 'RX_STREAM_ID' in systems[system].STATUS[_sysslot] and _stream_id == systems[system].STATUS[_sysslot]['RX_STREAM_ID']:
                                if 'LOOPLOG' not in self.STATUS[_stream_id] or not self.STATUS[_stream_id]['LOOPLOG']: 
                                    logger.debug("(%s) OBP UNIT *LoopControl* FIRST HBP: %s, STREAM ID: %s, TG: %s, TS: %s, IGNORE THIS SOURCE",self._system, system, int_id(_stream_id), int_id(_dst_id),_sysslot)
                                    self.STATUS[_stream_id]['LOOPLOG'] = True
                                self.STATUS[_stream_id]['LAST'] = pkt_time
                                return
                else:
                    if _stream_id in systems[system].STATUS and '1ST' in systems[system].STATUS[_stream_id] and    systems[system].STATUS[_stream_id]['TGID'] == _dst_id:
                        hr_times[system] = systems[system].STATUS[_stream_id]['1ST']
                    
            #use the minimum perf_counter to ensure
            #We always use only the earliest packet
            fi = min(hr_times, key=hr_times.get, default = False)
            
            hr_times = None
            
            if not fi:
                # Stub race — keep the existing unit stream, do not re-claim.
                if 'LOOPLOG' not in self.STATUS[_stream_id] or not self.STATUS[_stream_id]['LOOPLOG']:
                    logger.debug("(%s) OBP UNIT *LoopControl* fi is empty; continuing existing stream. STREAM ID: %s, TG: %s, TS: %s",self._system, int_id(_stream_id), int_id(_dst_id),_slot)
                    self.STATUS[_stream_id]['LOOPLOG'] = True
                self.STATUS[_stream_id].setdefault('1ST', perf_counter())
                self.STATUS[_stream_id].setdefault('LC', b''.join([LC_OPT,_dst_id,_rf_src]))
            elif self._system != fi:
                if 'LOOPLOG' not in self.STATUS[_stream_id] or not self.STATUS[_stream_id]['LOOPLOG']:
                    call_duration = pkt_time - self.STATUS[_stream_id]['START']
                    packet_rate = 0
                    if 'packets' in self.STATUS[_stream_id]:
                        packet_rate = self.STATUS[_stream_id]['packets'] / call_duration
                    logger.debug("(%s) OBP UNIT *LoopControl* FIRST OBP %s, STREAM ID: %s, TG %s, IGNORE THIS SOURCE. PACKET RATE %0.2f/s",self._system, fi, int_id(_stream_id), int_id(_dst_id),packet_rate)
                    self.STATUS[_stream_id]['LOOPLOG'] = True
                self.STATUS[_stream_id]['LAST'] = pkt_time
                return
            

            
            if _dtype_vseq == 3:
                logger.info('(%s) *UNIT CSBK* STREAM ID: %s, RPTR: %s SUB: %s (%s) PEER: %s (%s) DST_ID %s (%s), TS %s, SRC: %s, RPTR: %s', \
                        self._system, int_id(_stream_id), self.get_rptr(_source_rptr), get_alias(_rf_src, subscriber_ids), int_id(_rf_src), get_alias(_peer_id, peer_ids), int_id(_peer_id), get_alias(_dst_id, talkgroup_ids), int_id(_dst_id), _slot, int_id(_source_server),int_id(_source_rptr))
                if CONFIG['REPORTS']['REPORT']:
                        self._report.send_bridgeEvent('UNIT CSBK,DATA,RX,{},{},{},{},{},{}'.format(self._system, int_id(_stream_id), int_id(_peer_id), int_id(_rf_src), _slot, int_id(_dst_id)).encode(encoding='utf-8', errors='ignore'))
            elif _dtype_vseq == 6:
                logger.info('(%s) *UNIT DATA HEADER* STREAM ID: %s, RPTR: %s SUB: %s (%s) PEER: %s (%s) DST_ID %s (%s), TS %s, SRC: %s, RPTR: %s', \
                        self._system, int_id(_stream_id),self.get_rptr(_source_rptr), get_alias(_rf_src, subscriber_ids), int_id(_rf_src), get_alias(_peer_id, peer_ids), int_id(_peer_id), get_alias(_dst_id, talkgroup_ids), int_id(_dst_id), _slot,int_id(_source_server),int_id(_source_rptr))
                if CONFIG['REPORTS']['REPORT']:
                        self._report.send_bridgeEvent('UNIT DATA HEADER,DATA,RX,{},{},{},{},{},{}'.format(self._system, int_id(_stream_id), int_id(_peer_id), int_id(_rf_src), _slot, int_id(_dst_id)).encode(encoding='utf-8', errors='ignore'))
            elif _dtype_vseq == 7:
                    logger.info('(%s) *UNIT VCSBK 1/2 DATA BLOCK * STREAM ID: %s, RPTR: %s SUB: %s (%s) PEER: %s (%s) TGID %s (%s), TS %s, SRC: %s, RPTR: %s', \
                            self._system, int_id(_stream_id), self.get_rptr(_source_rptr), get_alias(_rf_src, subscriber_ids), int_id(_rf_src), get_alias(_peer_id, peer_ids), int_id(_peer_id), get_alias(_dst_id, talkgroup_ids), int_id(_dst_id), _slot, int_id(_source_server),int_id(_source_rptr))
                    if CONFIG['REPORTS']['REPORT']:
                        self._report.send_bridgeEvent('UNIT VCSBK 1/2 DATA BLOCK,DATA,RX,{},{},{},{},{},{}'.format(self._system, int_id(_stream_id), int_id(_peer_id), int_id(_rf_src), _slot, int_id(_dst_id)).encode(encoding='utf-8', errors='ignore'))
            elif _dtype_vseq == 8:
                    logger.info('(%s) *UNIT VCSBK 3/4 DATA BLOCK * STREAM ID: %s, RPTR: %s, SUB: %s (%s) PEER: %s (%s) TGID %s (%s), TS %s, SRC: %s, RPTR: %s', \
                            self._system, int_id(_stream_id), self.get_rptr(_source_rptr), get_alias(_rf_src, subscriber_ids), int_id(_rf_src), get_alias(_peer_id, peer_ids), int_id(_peer_id), get_alias(_dst_id, talkgroup_ids), int_id(_dst_id), _slot,int_id(_source_server),int_id(_source_rptr))
                    if CONFIG['REPORTS']['REPORT']:
                        self._report.send_bridgeEvent('UNIT VCSBK 3/4 DATA BLOCK,DATA,RX,{},{},{},{},{},{}'.format(self._system, int_id(_stream_id), int_id(_peer_id), int_id(_rf_src), _slot, int_id(_dst_id)).encode(encoding='utf-8', errors='ignore'))
            else:
                    logger.info('(%s) *UNKNOWN DATA TYPE* STREAM ID: %s, RPTR: %s, SUB: %s (%s) PEER: %s (%s) TGID %s (%s), TS %s, SRC: %s, RPTR: %s', \
                            self._system, int_id(_stream_id), self.get_rptr(_source_rptr), get_alias(_rf_src, subscriber_ids), int_id(_rf_src), get_alias(_peer_id, peer_ids), int_id(_peer_id), get_alias(_dst_id, talkgroup_ids), int_id(_dst_id), _slot,int_id(_source_server),int_id(_source_rptr))
            
            #Send all data to DATA-GATEWAY if enabled and valid
            if CONFIG['GLOBAL']['DATA_GATEWAY'] and 'DATA-GATEWAY' in CONFIG['SYSTEMS'] and CONFIG['SYSTEMS']['DATA-GATEWAY']['MODE'] == 'OPENBRIDGE' and CONFIG['SYSTEMS']['DATA-GATEWAY']['ENABLED']:
                logger.debug('(%s) DATA packet sent to DATA-GATEWAY',self._system)
                self.sendDataToOBP('DATA-GATEWAY',_data,dmrpkt,pkt_time,_stream_id,_dst_id,_peer_id,_rf_src,_bits,_slot,_source_rptr,_ber,_rssi)
                 
            
            #Send other openbridges
            for system in systems:
                if system  == self._system:
                    continue
                if system == 'DATA-GATEWAY':
                    continue
                #We only want to send data calls to individual IDs via OpenBridge
                #Only send if proto ver for bridge is > 1
                if CONFIG['SYSTEMS'][system]['MODE'] == 'OPENBRIDGE' and CONFIG['SYSTEMS'][system]['VER'] > 1 and (_int_dst_id >= 1000000):
                    self.sendDataToOBP(system,_data,dmrpkt,pkt_time,_stream_id,_dst_id,_peer_id,_rf_src,_bits,_slot,_hops,_source_server,_ber,_rssi)
            
            #If destination ID is in the Subscriber Map
            if _dst_id in SUB_MAP:
                # BACKWARDS COMPATIBILITY: Handle 3, 4, and 5-element formats
                try:
                    if len(SUB_MAP[_dst_id]) == 5:
                        (_d_system, _d_slot, _d_tg, _d_time, _d_peer_id) = SUB_MAP[_dst_id]
                    elif len(SUB_MAP[_dst_id]) == 4:
                        (_d_system, _d_slot, _d_tg, _d_time) = SUB_MAP[_dst_id]
                    else:  # Old 3-element format
                        (_d_system, _d_slot, _d_time) = SUB_MAP[_dst_id]
                except (TypeError, ValueError):
                    logger.warning('(%s) Invalid SUB_MAP entry for destination %s', self._system, int_id(_dst_id))
                else:
                    _dst_slot  = systems[_d_system].STATUS[_d_slot]
                    logger.info('(%s) SUB_MAP matched, System: %s Slot: %s, Time: %s',self._system, _d_system,_d_slot,_d_time)
                    #If slot is idle for RX and TX
                if (_dst_slot['RX_TYPE'] == HBPF_SLT_VTERM) and (_dst_slot['TX_TYPE'] == HBPF_SLT_VTERM) and (time() - _dst_slot['TX_TIME'] > CONFIG['SYSTEMS'][_d_system]['GROUP_HANGTIME']):                
                #rewrite slot if required
                    if _slot != _d_slot:
                        _tmp_bits = _bits ^ 1 << 7
                    else: 
                        _tmp_bits = _bits                        
                    self.sendDataToHBP(_d_system,_d_slot,_dst_id,_tmp_bits,_data,dmrpkt,_rf_src,_stream_id,_peer_id)
                        
                else:
                    logger.debug('(%s) UNIT Data not bridged to HBP on slot 1 - target busy: %s DST_ID: %s',self._system,_d_system,_int_dst_id)
      
            else:                
                #If destination ID is logged in as a hotspot or IPSC repeater
                for _d_system in systems:
                    if not is_routing_master(CONFIG['SYSTEMS'][_d_system]['MODE']):
                        continue
                    for _to_peer in CONFIG['SYSTEMS'][_d_system]['PEERS']:
                            _int_to_peer = int_id(_to_peer)
                            if (str(_int_to_peer)[:7] == str(_int_dst_id)[:7]):
                                #(_d_system,_d_slot,_d_time) = SUB_MAP[_dst_id]
                                _d_slot = 2
                                _dst_slot  = systems[_d_system].STATUS[_d_slot]
                                logger.info('(%s) User Peer Hotspot ID matched, System: %s Slot: %s',self._system, _d_system,_d_slot)
                                #If slot is idle for RX and TX
                                if (_dst_slot['RX_TYPE'] == HBPF_SLT_VTERM) and (_dst_slot['TX_TYPE'] == HBPF_SLT_VTERM) and (time() - _dst_slot['TX_TIME'] > CONFIG['SYSTEMS'][_d_system]['GROUP_HANGTIME']):
                                #Always use slot2 for hotspots - many of them are simplex and this 
                                #is the convention 
                                    #rewrite slot if required (slot 2 is used on hotspots)
                                    if _slot != 2:
                                        _tmp_bits = _bits ^ 1 << 7
                                    else: 
                                        _tmp_bits = _bits
                                    self.sendDataToHBP(_d_system,_d_slot,_dst_id,_tmp_bits,_data,dmrpkt,_rf_src,_stream_id,_peer_id)
                                    
                                else:
                                    logger.debug('(%s) UNIT Data not bridged to HBP on slot %s - target busy: %s DST_ID: %s',self._system,_d_slot,_d_system,_int_dst_id)

        # Subscriber unit voice stays out of the group block, so it cannot
        # open a STAT bridge or a dial reflector. Parrot and 4000/5000 never
        # match a subscriber destination.
        if (_call_type == 'unit' and not _obp_unit_data
                and is_subscriber_unit_destination(_int_dst_id)):
            _obp_previous = self.STATUS.get(_stream_id)
            if originated_obp_hairpin(_obp_previous, pkt_time, STREAM_TO):
                _obp_previous['LAST'] = pkt_time
                return
            if own_server_obp_echo(
                    _source_server, CONFIG['GLOBAL']['SERVER_ID']):
                if _obp_previous is not None:
                    _obp_previous['LAST'] = pkt_time
                return
            # The caller has just transmitted on the originating master. This
            # is stronger and newer evidence than a cached login on this one,
            # and makes the answer route back without another hub request.
            _source_net = int_id(_source_server)
            _our_net = int_id(CONFIG['GLOBAL'].get('SERVER_ID') or 0)
            if _source_net and _source_net != _our_net:
                self._remember_unit_home(
                    int_id(_rf_src), pkt_time, net_id=_source_net)
            self._forward_unit_voice(
                _dst_id, _slot, _bits, _data, dmrpkt, _stream_id,
                _peer_id, _rf_src, _frame_type, _dtype_vseq, pkt_time,
                allow_global=True, origin_local=False,
                ingress_system=self._system, hops=_hops,
                source_server=_source_server, source_rptr=_source_rptr,
                ber=_ber, rssi=_rssi)
            return

        if ((_call_type == 'group' or _call_type == 'vcsbk')
                and _frame_type == HBPF_DATA_SYNC
                and (_dtype_vseq in (6, 7, 8)
                     or (_stream_id not in self.STATUS
                         and _dtype_vseq == 3))):
            _data_call = True
            if _dtype_vseq == 3:
                logger.info(
                    '(%s) *GROUP CSBK* STREAM ID: %s, RPTR: %s SUB: %s (%s) PEER: %s (%s) TGID %s (%s), TS %s, SRC: %s, RPTR: %s',
                    self._system, int_id(_stream_id),
                    self.get_rptr(_source_rptr),
                    get_alias(_rf_src, subscriber_ids), int_id(_rf_src),
                    get_alias(_peer_id, peer_ids), int_id(_peer_id),
                    get_alias(_dst_id, talkgroup_ids), int_id(_dst_id),
                    _slot, int_id(_source_server), int_id(_source_rptr))
            elif _dtype_vseq == 6:
                logger.info(
                    '(%s) *GROUP DATA HEADER* STREAM ID: %s, RPTR: %s SUB: %s (%s) PEER: %s (%s) TGID %s (%s), TS %s, SRC: %s, RPTR: %s',
                    self._system, int_id(_stream_id),
                    self.get_rptr(_source_rptr),
                    get_alias(_rf_src, subscriber_ids), int_id(_rf_src),
                    get_alias(_peer_id, peer_ids), int_id(_peer_id),
                    get_alias(_dst_id, talkgroup_ids), int_id(_dst_id),
                    _slot, int_id(_source_server), int_id(_source_rptr))
            elif _dtype_vseq == 7:
                logger.info(
                    '(%s) *GROUP 1/2 DATA BLOCK* STREAM ID: %s, RPTR: %s SUB: %s (%s) PEER: %s (%s) TGID %s (%s), TS %s, SRC: %s, RPTR: %s',
                    self._system, int_id(_stream_id),
                    self.get_rptr(_source_rptr),
                    get_alias(_rf_src, subscriber_ids), int_id(_rf_src),
                    get_alias(_peer_id, peer_ids), int_id(_peer_id),
                    get_alias(_dst_id, talkgroup_ids), int_id(_dst_id),
                    _slot, int_id(_source_server), int_id(_source_rptr))
            elif _dtype_vseq == 8:
                logger.info(
                    '(%s) *GROUP 3/4 DATA BLOCK* STREAM ID: %s, RPTR: %s SUB: %s (%s) PEER: %s (%s) TGID %s (%s), TS %s, SRC: %s, RPTR: %s',
                    self._system, int_id(_stream_id),
                    self.get_rptr(_source_rptr),
                    get_alias(_rf_src, subscriber_ids), int_id(_rf_src),
                    get_alias(_peer_id, peer_ids), int_id(_peer_id),
                    get_alias(_dst_id, talkgroup_ids), int_id(_dst_id),
                    _slot, int_id(_source_server), int_id(_source_rptr))
            self._forward_group_data(
                _dst_id, _slot, _bits, _data, dmrpkt, _rf_src, _stream_id,
                _peer_id, pkt_time)
            return
            
        if (_call_type == 'group' or _call_type == 'vcsbk') and not _data_call:
            _obp_is_vterm = (
                _frame_type == HBPF_DATA_SYNC
                and _dtype_vseq == HBPF_SLT_VTERM)
            _term_key = (
                self._system, _slot, _stream_id,
                _rf_src, _peer_id, _dst_id)
            _obp_active = self.STATUS.get(_stream_id)
            _obp_sequence_expected = (
                _obp_active is not None
                and dmr_seq_delta(
                    _seq, _obp_active.get('lastSeq')) == 1)
            if (_obp_is_vterm
                    and _is_tombstoned_term(
                        _term_key, _data, pkt_time,
                        _obp_sequence_expected)):
                logger.debug(
                    '(%s) Ignoring tombstoned OBP VTERM for stream %s',
                    self._system, int_id(_stream_id))
                return

            # Is this a new call stream?
            _obp_previous = self.STATUS.get(_stream_id)
            if originated_obp_hairpin(
                    _obp_previous, pkt_time, STREAM_TO):
                _obp_previous['LAST'] = pkt_time
                return
            if own_server_obp_echo(
                    _source_server, CONFIG['GLOBAL']['SERVER_ID']):
                if _obp_previous is not None:
                    _obp_previous['LAST'] = pkt_time
                logger.debug(
                    '(%s) OBP own-server echo dropped STREAM ID: %s TG: %s SRC: %s',
                    self._system, int_id(_stream_id), int_id(_dst_id),
                    int_id(_source_server))
                return
            _obp_idle = (
                _obp_previous is not None
                and pkt_time - _obp_previous.get(
                    'LAST', _obp_previous.get('START', 0)) >= STREAM_TO)
            _obp_is_vhead = (
                _frame_type == HBPF_DATA_SYNC
                and _dtype_vseq == HBPF_SLT_VHEAD)
            # Stream IDs are per-over. Do not CALL START again just because
            # LAST aged past STREAM_TO — that re-fans 2350 across the mesh.
            _obp_new_stream = obp_should_open_new_stream(
                _obp_previous, _obp_idle, _obp_is_vhead, _obp_is_vterm)
            # UA activate once: brand-new STATUS, or first inbound claim on an outbound stub
            _obp_ua_arm = False
            if _obp_new_stream:
                _pre_owner = earliest_obp_owner(
                    _OPENBRIDGE_SYSTEMS, systems, _stream_id,
                    _dst_id, _rf_src, pkt_time, _OBP_CLAIM_TIMEOUT_S)
                if _pre_owner and _pre_owner != self._system:
                    if _obp_previous is None or not _obp_previous.get('LOOPLOG'):
                        logger.debug(
                            '(%s) OBP *LoopControl* FIRST OBP %s, STREAM ID: %s, '
                            'TG %s, IGNORE THIS SOURCE',
                            self._system, _pre_owner, int_id(_stream_id),
                            int_id(_dst_id))
                    if _obp_previous is None:
                        self.STATUS[_stream_id] = {
                            'START':     pkt_time,
                            'LAST':      pkt_time,
                            'CONTENTION':False,
                            'RFS':       _rf_src,
                            'TGID':      _dst_id,
                            '1ST': perf_counter(),
                            'lastSeq': False,
                            'lastData': False,
                            'RX_PEER': _peer_id,
                            'packets': 0,
                            'loss': 0,
                            'crcs': set(),
                            'LOOPLOG': True,
                            'LC': b''.join([LC_OPT,_dst_id,_rf_src]),
                        }
                        remember_stream_origin(self.STATUS[_stream_id], _source_server)
                    else:
                        _obp_previous['LAST'] = pkt_time
                        _obp_previous['LOOPLOG'] = True
                        remember_stream_origin(_obp_previous, _source_server)
                    if (CONFIG['SYSTEMS'][self._system]['ENHANCED_OBP']
                            and '_bcsq' not in self.STATUS[_stream_id]):
                        systems[self._system].send_bcsq(_dst_id,_stream_id)
                        self.STATUS[_stream_id]['_bcsq'] = True
                    return

                # This is a new call stream
                self.STATUS[_stream_id] = {
                    'START':     pkt_time,
                    'LAST':      pkt_time,
                    'CONTENTION':False,
                    'RFS':       _rf_src,
                    'TGID':      _dst_id,
                    '1ST': perf_counter(),
                    'lastSeq': False,
                    'lastData': False,
                    'RX_PEER': _peer_id,
                    'packets': 0,
                    'loss': 0,
                    'crcs': set(),

                }
                remember_stream_origin(self.STATUS[_stream_id], _source_server)
                _obp_ua_arm = True

                # If we can, use the LC from the voice header as to keep all options intact
                if _frame_type == HBPF_DATA_SYNC and _dtype_vseq == HBPF_SLT_VHEAD:
                    decoded = decode.voice_head_term(dmrpkt)
                    self.STATUS[_stream_id]['LC'] = decoded['LC']

                # If we don't have a voice header then don't wait to decode the Embedded LC
                # just make a new one from the HBP header. This is good enough, and it saves lots of time
                else:
                    self.STATUS[_stream_id]['LC'] = b''.join([LC_OPT,_dst_id,_rf_src])

                # Count first frame (CALL END / rate stats)
                self.STATUS[_stream_id]['packets'] = 1

                _inthops = 0 
                if _hops:
                    _inthops = int.from_bytes(_hops,'big')
                logger.info('(%s) *CALL START* STREAM ID: %s, SUB: %s (%s), RPTR: %s (%s), PEER: %s (%s) TGID %s (%s), TS %s, SRC: %s, HOPS %s', 
                        self._system, int_id(_stream_id),get_alias(_rf_src, subscriber_ids),int_id(_rf_src),self.get_rptr(_source_rptr), int_id(_source_rptr),  get_alias(_peer_id, peer_ids), int_id(_peer_id), get_alias(_dst_id, talkgroup_ids), int_id(_dst_id), _slot,int_id(_source_server),_inthops)
                if CONFIG['REPORTS']['REPORT']:
                    self._report.send_bridgeEvent(group_voice_event('START', 'RX', self._system, int_id(_stream_id), int_id(_peer_id), int_id(_rf_src), _slot, int_id(_dst_id), _rssi))
                    seed_stream_rssi(self.STATUS[_stream_id], _rssi, pkt_time)


            else:
                # Outbound OBP stubs may lack inbound LC/1ST/counters — harden before LoopControl.
                _obp_st = self.STATUS[_stream_id]
                if '1ST' not in _obp_st:
                    _obp_ua_arm = True
                _obp_st.setdefault('1ST', perf_counter())
                _obp_st.setdefault('LC', b''.join([LC_OPT,_dst_id,_rf_src]))
                _obp_st.setdefault('packets', 0)
                _obp_st.setdefault('loss', 0)
                _obp_st.setdefault('crcs', set())
                _obp_st.setdefault('lastSeq', False)
                _obp_st.setdefault('lastData', False)
                remember_stream_origin(_obp_st, _source_server)
                _obp_st['packets'] = _obp_st['packets'] + 1
                _obp_st['LAST'] = pkt_time
                #Finished stream handling#
                if '_fin' in self.STATUS[_stream_id]:
                    if '_finlog' not in self.STATUS[_stream_id]:
                        logger.debug("(%s) OBP *LoopControl* STREAM ID: %s ALREADY FINISHED FROM THIS SOURCE, IGNORING",self._system, int_id(_stream_id))
                    self.STATUS[_stream_id]['_finlog'] = True
                    return
                
                #TIMEOUT
                if self.STATUS[_stream_id]['START'] + 180 < pkt_time:
                    if 'LOOPLOG' not in self.STATUS[_stream_id] or not self.STATUS[_stream_id]['LOOPLOG']: 
                        logger.info("(%s) OBP *TIMEOUT*, STREAM ID: %s, TG: %s, IGNORE THIS SOURCE",self._system, int_id(_stream_id), int_id(_dst_id))
                        self.STATUS[_stream_id]['LOOPLOG'] = True
                    self.STATUS[_stream_id]['LAST'] = pkt_time
                    return
                    
                
                #LoopControl
                _hbp_claim = _active_hbp_stream_claim(
                    _stream_id, _rf_src, pkt_time)
                if _hbp_claim is not None:
                    if 'LOOPLOG' not in self.STATUS[_stream_id] or not self.STATUS[_stream_id]['LOOPLOG']:
                        logger.debug(
                            '(%s) OBP *LoopControl* FIRST HBP: %s, STREAM ID: %s, '
                            'TG: %s, TS: %s, IGNORE THIS SOURCE',
                            self._system, _hbp_claim[0], int_id(_stream_id),
                            int_id(_dst_id), _hbp_claim[1])
                        self.STATUS[_stream_id]['LOOPLOG'] = True
                    self.STATUS[_stream_id]['LAST'] = pkt_time
                    return
                # Include this ingress in the election. Excluding it lets two
                # mirrored OBP links each select the other and suppress both.
                fi = earliest_obp_owner(
                    _OPENBRIDGE_SYSTEMS, systems, _stream_id,
                    _dst_id, _rf_src, pkt_time, _OBP_CLAIM_TIMEOUT_S)
                
                if not fi:
                    # Local LAST was just refreshed; empty fi is a stub race,
                    # not a signal to re-announce ownership.
                    if 'LOOPLOG' not in self.STATUS[_stream_id] or not self.STATUS[_stream_id]['LOOPLOG']:
                        logger.debug("(%s) OBP *LoopControl* fi is empty; continuing existing stream. STREAM ID: %s, TG: %s, TS: %s",self._system, int_id(_stream_id), int_id(_dst_id),_slot)
                        self.STATUS[_stream_id]['LOOPLOG'] = True
                    self.STATUS[_stream_id].setdefault('1ST', perf_counter())
                    self.STATUS[_stream_id].setdefault('LC', b''.join([LC_OPT,_dst_id,_rf_src]))
                elif self._system != fi:
                    if 'LOOPLOG' not in self.STATUS[_stream_id] or not self.STATUS[_stream_id]['LOOPLOG']:
                        call_duration = pkt_time - self.STATUS[_stream_id]['START']
                        packet_rate = 0
                        if 'packets' in self.STATUS[_stream_id]:
                            packet_rate = self.STATUS[_stream_id]['packets'] / call_duration
                        logger.debug("(%s) OBP *LoopControl* FIRST OBP %s, STREAM ID: %s, TG %s, IGNORE THIS SOURCE. PACKET RATE %0.2f/s",self._system, fi, int_id(_stream_id), int_id(_dst_id),call_duration)
                        self.STATUS[_stream_id]['LOOPLOG'] = True
                    self.STATUS[_stream_id]['LAST'] = pkt_time
                    
                    if CONFIG['SYSTEMS'][self._system]['ENHANCED_OBP'] and '_bcsq' not in self.STATUS[_stream_id]:
                        systems[self._system].send_bcsq(_dst_id,_stream_id)
                        self.STATUS[_stream_id]['_bcsq'] = True
                    return
                
                #Duplicate handling#
                _seq_delta = dmr_seq_delta(
                    _seq, self.STATUS[_stream_id]['lastSeq'])
                if (_seq_delta is not None and _seq_delta > 127
                        and pkt_time - self.STATUS[_stream_id]['LAST'] >= 1.0):
                    # After a real idle gap the old 8-bit baseline is ambiguous;
                    # accept this packet as the new ordering baseline.
                    _seq_delta = None
                #Handle inbound duplicates
                #Duplicate complete packet
                if self.STATUS[_stream_id]['lastData'] and self.STATUS[_stream_id]['lastData'] == _data and _seq > 1:
                    self.STATUS[_stream_id]['loss'] += 1
                    logger.debug("(%s) *PacketControl* last packet is a complete duplicate of the previous one, disgarding. Stream ID:, %s TGID: %s, LOSS: %.2f%%",self._system,int_id(_stream_id),int_id(_dst_id),((self.STATUS[_stream_id]['loss'] / self.STATUS[_stream_id]['packets']) * 100))
                    return
                #Duplicate SEQ number
                if _seq_delta == 0:
                    self.STATUS[_stream_id]['loss'] += 1
                    logger.debug("(%s) *PacketControl* Duplicate sequence number %s, disgarding. Stream ID:, %s TGID: %s, LOSS: %.2f%%",self._system,_seq,int_id(_stream_id),int_id(_dst_id),((self.STATUS[_stream_id]['loss'] / self.STATUS[_stream_id]['packets']) * 100))
                    return
                #Inbound out-of-order packets
                if _seq_delta is not None and _seq_delta > 127:
                    self.STATUS[_stream_id]['loss'] += 1
                    logger.debug("%s) *PacketControl* Out of order packet - last SEQ: %s, this SEQ: %s,  disgarding. Stream ID:, %s TGID: %s, LOSS: %.2f%%",self._system,self.STATUS[_stream_id]['lastSeq'],_seq,int_id(_stream_id),int_id(_dst_id),((self.STATUS[_stream_id]['loss'] / self.STATUS[_stream_id]['packets']) * 100))
                    return
                #Inbound missed packets
                if _seq_delta is not None and 1 < _seq_delta <= 127:
                    self.STATUS[_stream_id]['loss'] += 1
                    logger.debug("(%s) *PacketControl* Missed packet(s) - last SEQ: %s, this SEQ: %s. Stream ID:, %s TGID: %s , LOSS: %.2f%%",self._system,self.STATUS[_stream_id]['lastSeq'],_seq,int_id(_stream_id),int_id(_dst_id),((self.STATUS[_stream_id]['loss'] / self.STATUS[_stream_id]['packets']) * 100))

            
                #Save this sequence number 
                self.STATUS[_stream_id]['lastSeq'] = _seq
                #Save this packet
                self.STATUS[_stream_id]['lastData'] = _data
               

            
            self.STATUS[_stream_id]['LAST'] = pkt_time
            if _call_type == 'group' and CONFIG['REPORTS']['REPORT']:
                _rssi_now = changed_stream_rssi(
                    self.STATUS[_stream_id], _rssi, pkt_time)
                if _rssi_now is not None:
                    self._report.send_bridgeEvent(group_voice_event(
                        'RSSI', 'RX', self._system, int_id(_stream_id),
                        int_id(_peer_id), int_id(_rf_src), _slot,
                        int_id(_dst_id), _rssi_now))
            
            #Create STAT bridge for unknown TG
            if CONFIG['GLOBAL']['GEN_STAT_BRIDGES']:
                if (int_id(_dst_id) >= 5 and int_id(_dst_id) != 9
                        and not is_dial_service_code(int_id(_dst_id))
                        and not is_parrot_talkgroup(int_id(_dst_id))
                        and (str(int_id(_dst_id)) not in BRIDGES)):
                    logger.debug('(%s) Bridge for STAT TG %s does not exist. Creating',self._system, int_id(_dst_id))
                    make_stat_bridge(_dst_id)

            # Activate OBP UA leg once per call (parity with HBP / FreeDMR hot path —
            # never every voice frame; that burned reactor CPU under busy OBP).
            # New STATUS or first inbound claim on an outbound stub (1ST was missing).
            if _obp_ua_arm:
                _int_dst = int_id(_dst_id)
                if (_int_dst >= 5 and _int_dst != 9 and _int_dst not in (4000, 5000)
                        and not is_parrot_talkgroup(_int_dst)
                        and not (_int_dst >= 9991 and _int_dst <= 9999)
                        and str(_int_dst) in BRIDGES):
                    activate_ua_bridge_source(str(_int_dst), self._system, _slot, peer_id=_peer_id)
                    touch_stat_bridge_activity(BRIDGES[str(_int_dst)], pkt_time)
            
            # --- OPTIMISED ROUTING: use BRIDGE_IDX for O(1) lookup instead of O(N*M) full scan ---
            _sysIgnore = deque()
            _lookup_key = (self._system, _slot, _dst_id)
            _candidate_bridges = BRIDGE_IDX.get(_lookup_key)
            _ROUTE_STATS['packets'] += 1
            if _candidate_bridges is None:
                _maybe_rebuild_bridge_index_on_miss(self._system, _slot, _dst_id)
                _candidate_bridges = BRIDGE_IDX.get(_lookup_key, set())
                # Full-scan fallback for safety
                for _bridge in BRIDGES:
                    for _system in BRIDGES[_bridge]:
                        if _system['SYSTEM'] == self._system and _system['TGID'] == _dst_id and _system['TS'] == _slot and _system['ACTIVE'] == True:
                            _sysIgnore = self.to_target(_peer_id, _rf_src, _dst_id, _seq, _slot, _call_type, _frame_type, _dtype_vseq, _stream_id, _data, pkt_time, dmrpkt, _bits,_bridge,_system,False,_sysIgnore,_hops, _source_server, _ber, _rssi, _source_rptr, _obp_new_stream)
            else:
                _ROUTE_STATS['index_hits'] += 1
                for _orig_bridge in list(_candidate_bridges):
                    if _orig_bridge not in BRIDGES:
                        # Stale index entry - skip and schedule a rebuild
                        logger.debug('(%s) OBP BRIDGE_IDX stale entry for bridge %s, skipping',
                                     self._system, _orig_bridge)
                        _maybe_rebuild_bridge_index_on_miss(self._system, _slot, _dst_id)
                        continue
                    for _system in BRIDGES[_orig_bridge]:
                        if _system['SYSTEM'] == self._system and _system['TGID'] == _dst_id and _system['TS'] == _slot and _system['ACTIVE'] == True:
                            _sysIgnore = self.to_target(_peer_id, _rf_src, _dst_id, _seq, _slot, _call_type, _frame_type, _dtype_vseq, _stream_id, _data, pkt_time, dmrpkt, _bits,_orig_bridge,_system,False,_sysIgnore,_hops, _source_server, _ber, _rssi, _source_rptr, _obp_new_stream)
            _log_route_stats()


            # Final actions - Is this a voice terminator?
            if (_frame_type == HBPF_DATA_SYNC) and (_dtype_vseq == HBPF_SLT_VTERM):
                call_duration = pkt_time - self.STATUS[_stream_id]['START']
                packet_rate = 0
                loss = 0.00
                _obp_pkts = self.STATUS[_stream_id].get('packets', 0)
                if call_duration and _obp_pkts:
                    packet_rate = _obp_pkts / call_duration
                    loss = (self.STATUS[_stream_id].get('loss', 0) / _obp_pkts) * 100
                logger.info('(%s) *CALL END*   STREAM ID: %s SUB: %s (%s) PEER: %s (%s) TGID %s (%s), TS %s, Duration: %.2f, Packet rate: %.2f/s, Loss: %.2f%%', \
                        self._system, int_id(_stream_id), get_alias(_rf_src, subscriber_ids), int_id(_rf_src), get_alias(_peer_id, peer_ids), int_id(_peer_id), get_alias(_dst_id, talkgroup_ids), int_id(_dst_id), _slot, call_duration, packet_rate,loss)
                if CONFIG['REPORTS']['REPORT']:
                   self._report.send_bridgeEvent(group_voice_end_rx(self._system, int_id(_stream_id), int_id(_peer_id), int_id(_rf_src), _slot, int_id(_dst_id), call_duration, reported_origin(self.STATUS[_stream_id], _source_server)))
                self.STATUS[_stream_id]['_fin'] = True
                _remember_term(_term_key, _data, pkt_time)
                   
                self.STATUS[_stream_id]['lastSeq'] = False

def fetch_unit_sub_map(radio_id, current_master=None):
    """GET one home for a 7-digit radio. Timeout, a missing token, and HTTP errors fail closed."""
    import json
    from urllib import error, request
    aliases = CONFIG.get('ALIASES') or {}
    token_path = str(aliases.get('UNIT_SUB_MAP_TOKEN_FILE') or '').strip()
    url = unit_lookup_url(
        CONFIG, radio_id,
        current_master if current_master is not None
        else (CONFIG.get('GLOBAL') or {}).get('SERVER_ID'))
    if not url or not token_path:
        return {'error': True}
    try:
        with open(token_path, 'r', encoding='utf-8') as handle:
            token = handle.read().strip()
    except OSError:
        return {'error': True}
    if not token:
        return {'error': True}
    req = request.Request(
        url,
        headers={
            'Authorization': 'Bearer ' + token,
            'Accept': 'application/json',
        })
    try:
        with request.urlopen(req, timeout=1.5) as resp:
            payload = json.loads(resp.read().decode('utf-8'))
            status = getattr(resp, 'status', 200)
    except error.HTTPError as exc:
        body = b''
        try:
            body = exc.read()
        except Exception:
            body = b''
        try:
            payload = json.loads(body.decode('utf-8')) if body else None
        except Exception:
            payload = None
        return interpret_hub_lookup(payload, exc.code)
    except Exception:
        return {'error': True}
    return interpret_hub_lookup(payload, status)


# One hub lookup per radio, then route from that home. A later transmission
# heard on this master replaces it at once. Otherwise ask again after the hold
# so a move to another master is noticed without a query on every over.
UNIT_HOME_HOLD = 600
UNIT_HOME_MISS_HOLD = 60
_UNIT_HOMES = {}
UNIT_TRANSIT_STREAM_HOLD = 30
_UNIT_TRANSIT_STREAMS = {}


class routerHBP(HBSYSTEM):

    def __init__(self, _name, _config, _report):
        HBSYSTEM.__init__(self, _name, _config, _report)
        # Status information for the system, TS1 & TS2
        # 1 & 2 are "timeslot"
        # In TX_EMB_LC, 2-5 are burst B-E
        self.STATUS = {
            1: {
                'RX_START':     time(),
                'TX_START':     time(),
                'RX_SEQ':       0,
                'RX_RFS':       b'\x00',
                'TX_RFS':       b'\x00',
                'RX_PEER':      b'\x00',
                'TX_PEER':      b'\x00',
                'RX_STREAM_ID': b'\x00',
                'TX_STREAM_ID': b'\x00',
                'RX_TGID':      b'\x00\x00\x00',
                'TX_TGID':      b'\x00\x00\x00',
                'RX_TIME':      time(),
                'TX_TIME':      time(),
                'RX_TYPE':      HBPF_SLT_VTERM,
                'TX_TYPE':      HBPF_SLT_VTERM,
                'RX_LC':        b'\x00',
                'TX_H_LC':      b'\x00',
                'TX_T_LC':      b'\x00',
                'TX_EMB_LC': {
                    1: b'\x00',
                    2: b'\x00',
                    3: b'\x00',
                    4: b'\x00',
                    },
                'lastSeq': False,
                'lastData': False,
                'packets': 0,
                'crcs': set(),
                '_allStarMode': False
                },
            2: {
                'RX_START':     time(),
                'TX_START':     time(),
                'RX_SEQ':       0,
                'RX_RFS':       b'\x00',
                'TX_RFS':       b'\x00',
                'RX_PEER':      b'\x00',
                'TX_PEER':      b'\x00',
                'RX_STREAM_ID': b'\x00',
                'TX_STREAM_ID': b'\x00',
                'RX_TGID':      b'\x00\x00\x00',
                'TX_TGID':      b'\x00\x00\x00',
                'RX_TIME':      time(),
                'TX_TIME':      time(),
                'RX_TYPE':      HBPF_SLT_VTERM,
                'TX_TYPE':      HBPF_SLT_VTERM,
                'RX_LC':        b'\x00',
                'TX_H_LC':      b'\x00',
                'TX_T_LC':      b'\x00',
                'TX_EMB_LC': {
                    1: b'\x00',
                    2: b'\x00',
                    3: b'\x00',
                    4: b'\x00',
                    },
                'lastSeq': False,
                'lastData': False,
                'packets': 0,
                'crcs': set(),
                '_allStarMode': False
                }
            }

    def master_maintenance_loop(self):
        """Clear only the timed-out peer's runtime state before HBP removes it."""
        _ping_deadline = (
            self._CONFIG['GLOBAL']['PING_TIME'] * self._CONFIG['GLOBAL']['MAX_MISSED'])
        _now = time()
        _publish_statics = False
        for _peer_id in list(self._peers):
            _this_peer = self._peers[_peer_id]
            if _this_peer['LAST_PING'] + _ping_deadline < _now:
                selfcare_disconnect(self._system, _peer_id)
                _block_peer_active_streams(self._system, _peer_id)
                mark_options_dirty(CONFIG)
                _publish_statics = True
        HBSYSTEM.master_maintenance_loop(self)
        if _publish_statics:
            publish_master_static_bridges(self._system)

    def master_datagramReceived(self, _data, _sockaddr):
        _command = _data[:4]
        _publish_statics = False
        if _command == RPTL and len(_data) >= 8:
            _peer_id = _data[4:8]
            _ban = CONTROL_BANS.get(int_id(_peer_id))
            if _ban is not None:
                self.transport.write(
                    b''.join([MSTNAK, _peer_id]), _sockaddr)
                logger.warning(
                    '(%s) Rejected banned hotspot %s: %s',
                    self._system, int_id(_peer_id),
                    _ban.get('reason') or 'operator ban')
                return
            _existing = self._peers.get(_peer_id)
            if (_existing is not None
                    and _existing.get('SOCKADDR') != _sockaddr):
                selfcare_disconnect(self._system, _peer_id)
                _block_peer_active_streams(self._system, _peer_id)
                forget_peer_rx_state(self._system, _peer_id)
                mark_options_dirty(CONFIG)
                _publish_statics = True
        if _command == RPTC:
            if _data[:5] == RPTCL and len(_data) >= 9:
                _peer_id = _data[5:9]
                if (_peer_id in self._peers
                        and self._peers[_peer_id]['CONNECTION'] == 'YES'
                        and self._peers[_peer_id]['SOCKADDR'] == _sockaddr):
                    selfcare_disconnect(self._system, _peer_id)
                    _block_peer_active_streams(self._system, _peer_id)
                    mark_options_dirty(CONFIG)
                    _publish_statics = True
            elif len(_data) >= 8:
                _peer_id = _data[4:8]
                if (_peer_id in self._peers
                        and self._peers[_peer_id]['CONNECTION'] == 'WAITING_CONFIG'
                        and self._peers[_peer_id]['SOCKADDR'] == _sockaddr):
                    selfcare_disconnect(self._system, _peer_id)
                    _block_peer_active_streams(self._system, _peer_id)
                    forget_peer_rx_state(self._system, _peer_id)
                    mark_options_dirty(CONFIG)
        _restore_peer = None
        _prepared_reset = None
        if (_command == RPTC and len(_data) >= 8 and _data[:5] != RPTCL):
            _peer_id = _data[4:8]
            _peer = self._peers.get(_peer_id)
            if _peer and _peer.get('CONNECTION') == 'WAITING_CONFIG':
                _restore_peer = _peer_id
                # Stage before HBP accepts the session. Rejection leaves cleanup pending.
                if (_peer.get('SOCKADDR') == _sockaddr
                        and CONFIG['SYSTEMS'][self._system].get('_reset')):
                    _prepared_reset = _prepare_bridge_reset(self._system)
        try:
            HBSYSTEM.master_datagramReceived(self, _data, _sockaddr)
        finally:
            # HBP can set YES before an ACK or logging error propagates.
            if (_prepared_reset is not None
                    and self._peers.get(_restore_peer, {}).get('CONNECTION') == 'YES'):
                _commit_bridge_reset(self._system, _prepared_reset)
                _rebuild_reset_index()
        if _publish_statics:
            publish_master_static_bridges(self._system)
        if _restore_peer:
            _peer = self._peers.get(_restore_peer)
            if _peer and _peer.get('CONNECTION') == 'YES':
                _complete_sticky_login_restore(self._system, _restore_peer)

    def to_target(self, _peer_id, _rf_src, _dst_id, _seq, _slot, _call_type, _frame_type, _dtype_vseq, _stream_id, _data, pkt_time, dmrpkt, _bits,_bridge,_system,_noOBP,sysIgnore,_source_server, _ber, _rssi, _source_rptr, _new_generation=False):
        _sysIgnore = sysIgnore
        try:
            talker_alias.note_embedded(_rf_src, _frame_type, _dtype_vseq, dmrpkt)
        except Exception:
            logger.debug('(%s) Talker Alias ingest failed', self._system, exc_info=True)
        for _target in BRIDGES[_bridge]:
            #if _target['SYSTEM'] != self._system or (_target['SYSTEM'] == self._system and _target['TS'] != _slot):
            if _target['SYSTEM'] != self._system and _target['ACTIVE']:
                #if _target['ACTIVE']:
                    _target_status = systems[_target['SYSTEM']].STATUS
                    _target_system = self._CONFIG['SYSTEMS'][_target['SYSTEM']]
                    _late_join = _late_join_active(
                        _target['SYSTEM'], _target['TS'], _target['TGID'],
                        pkt_time, _stream_id)
                    _hytera_header_key = (
                        _target['SYSTEM'], _target['TS'], _target['TGID'])
                    if (_target_system['MODE'] == 'HYTERA'
                            and _frame_type == HBPF_DATA_SYNC
                            and _dtype_vseq == HBPF_SLT_VHEAD):
                        self.STATUS[_slot].setdefault(
                            '_HYTERA_DEFERRED_VHEAD', {})[
                                _hytera_header_key] = (
                                    _data, _bits, dmrpkt, pkt_time)

                    # Deduplicate aliases by physical destination, not TGID.
                    # One packet sent twice with the same stream ID can make
                    # downstream decoders repeatedly replace the active call.
                    _ignore_key = (_target['SYSTEM'], _target['TS'])
                    if _ignore_key in _sysIgnore:
                        #logger.debug("(DEDUP) HBP Source - Skipping system %s TS: %s",_target['SYSTEM'],_target['TS'])
                        continue
                    # Group 9990 is already handed to playback by
                    # _forward_parrot_unit_voice. Bridging it again doubles
                    # every AMBE burst. The echo still uses this bridge to
                    # leave PARROT toward the caller.
                    if _target['SYSTEM'] == 'PARROT' and is_parrot_bridge(_bridge):
                        continue
                    if _target_system['MODE'] == 'OPENBRIDGE':
                        if _noOBP == True or is_parrot_bridge(_bridge):
                            continue
                        #If target has quenched us, don't send
                        if _target_system.get('_bcsq', {}).get(_target['TGID']) == _stream_id:
                            continue
                        
                        #If target has missed 6 (on 1 min) of keepalives, don't send
                        if _target_system['ENHANCED_OBP'] and '_bcka' in _target_system and _target_system['_bcka'] < pkt_time - 60:
                            continue
                        
                        #If talkgroup is prohibited by ACL
                        if self._CONFIG['GLOBAL']['USE_ACL']:
                            if not acl_check(_target['TGID'],self._CONFIG['GLOBAL']['TG1_ACL']):
                                continue
                        
                        if _target_system['USE_ACL']:
                            if not acl_check(_target['TGID'],_target_system['TG1_ACL']):
                                continue
                        
        
                        # Is this a new call stream on the target?
                        _target_generation_changed = (
                            _new_generation
                            or (_stream_id in _target_status
                                and (_target_status[_stream_id].get('RFS') != _rf_src
                                     or _target_status[_stream_id].get('TGID') != _dst_id
                                     or _target_status[_stream_id].get('RX_PEER') != _peer_id)))
                        if (_stream_id not in _target_status or _target_generation_changed):
                            # This is a new call stream on the target
                            _target_status[_stream_id] = {
                                'START':     pkt_time,
                                'CONTENTION':False,
                                'RFS':       _rf_src,
                                'TGID':      _dst_id,
                                'RX_PEER':   _peer_id,
                                # Inbound LoopControl may see this stub first — keep packet stats present
                                'packets': 0,
                                'loss': 0,
                                'crcs': set(),
                                'lastSeq': False,
                                'lastData': False,
                                'TARGET_LC': {},
                            }
                        remember_stream_origin(
                            _target_status[_stream_id], _source_server)
                        mark_originated_obp_stub(
                            _target_status[_stream_id], perf_counter())
                        _target_lc_map = _target_status[_stream_id].setdefault(
                            'TARGET_LC', {})
                        if _target['TGID'] not in _target_lc_map:
                            dst_lc = b''.join([self.STATUS[_slot]['RX_LC'][0:3], _target['TGID'], _rf_src])
                            _target_lc_map[_target['TGID']] = {
                                'START': pkt_time,
                                'H_LC': bptc.encode_header_lc(dst_lc),
                                'T_LC': bptc.encode_terminator_lc(dst_lc),
                                'EMB_LC': bptc.encode_emblc(dst_lc),
                                'TA': talker_alias.AliasSchedule(_rf_src),
                            }
                            logger.debug('(%s) Conference Bridge: %s, Call Bridged to OBP System: %s TS: %s, TGID: %s', self._system, _bridge, _target['SYSTEM'], _target['TS'], int_id(_target['TGID']))
                            if CONFIG['REPORTS']['REPORT']:
                                systems[_target['SYSTEM']]._report.send_bridgeEvent(group_voice_event('START', 'TX', _target['SYSTEM'], int_id(_stream_id), int_id(_peer_id), int_id(_rf_src), _target['TS'], int_id(_target['TGID']), _rssi))
                        _target_lc = _target_lc_map[_target['TGID']]
                            
                        # Record the time of this packet so we can later identify a stale stream
                        _target_status[_stream_id]['LAST'] = pkt_time
                        # Clear the TS bit -- all OpenBridge streams are effectively on TS1
                        _tmp_bits = _bits & ~(1 << 7)

                        # Assemble transmit HBP packet header
                        _tmp_data = b''.join([_data[:8], _target['TGID'], _data[11:15], _tmp_bits.to_bytes(1, 'big'), _data[16:20]])

                        # MUST TEST FOR NEW STREAM AND IF SO, RE-WRITE THE LC FOR THE TARGET
                        # MUST RE-WRITE DESTINATION TGID IF DIFFERENT
                        # if _dst_id != rule['DST_GROUP']:
                        # Keep each fanout leg isolated: LC rewriting for one target
                        # must never become the input payload for the next target.
                        _tx_dmrpkt = dmrpkt
                        dmrbits = bitarray(endian='big')
                        dmrbits.frombytes(_tx_dmrpkt)
                        # Create a voice header packet (FULL LC)
                        if _frame_type == HBPF_DATA_SYNC and _dtype_vseq == HBPF_SLT_VHEAD:
                            dmrbits = _target_lc['H_LC'][0:98] + dmrbits[98:166] + _target_lc['H_LC'][98:197]
                        # Create a voice terminator packet (FULL LC)
                        elif _frame_type == HBPF_DATA_SYNC and _dtype_vseq == HBPF_SLT_VTERM:
                            dmrbits = _target_lc['T_LC'][0:98] + dmrbits[98:166] + _target_lc['T_LC'][98:197]
                            if CONFIG['REPORTS']['REPORT']:
                                call_duration = pkt_time - _target_lc['START']
                                systems[_target['SYSTEM']]._report.send_bridgeEvent('GROUP VOICE,END,TX,{},{},{},{},{},{},{:.2f}'.format(_target['SYSTEM'], int_id(_stream_id), int_id(_peer_id), int_id(_rf_src), _target['TS'], int_id(_target['TGID']), call_duration).encode(encoding='utf-8', errors='ignore'))
                        # Create a Burst B-E packet (Embedded LC)
                        elif _dtype_vseq in [1,2,3,4]:
                            dmrbits = dmrbits[0:116] + _ta_fragment(_target_lc.get('TA'), _frame_type, _dtype_vseq, _target_lc['EMB_LC']) + dmrbits[148:264]
                        _tx_dmrpkt = dmrbits.tobytes()
                        _tmp_data = b''.join([_tmp_data, _tx_dmrpkt])

                    else:
                        # BEGIN STANDARD CONTENTION HANDLING
                        #
                        # The rules for each of the 4 "ifs" below are listed here for readability. The Frame To Send is:
                        #   From a different group than last RX from this HBSystem, but it has been less than Group Hangtime
                        #   From a different group than last TX to this HBSystem, but it has been less than Group Hangtime
                        #   From the same group as the last RX from this HBSystem, but from a different subscriber, and it has been less than stream timeout
                        #   From the same group as the last TX to this HBSystem, but from a different subscriber, and it has been less than stream timeout
                        # The "continue" at the end of each means the next iteration of the for loop that tests for matching rules
                        #
                        # Parrot playback is the reason this slot was keyed.
                        # Do not drop the echo because the slot still remembers
                        # that over, or a different TG inside hangtime.
                        _parrot_echo = (
                            self._system == 'PARROT' and is_parrot_bridge(_bridge))
                        _target_slot_status = _target_status[_target['TS']]
                        _static_bypass = _static_hangtime_bypass(
                            _target_slot_status, _target['TGID'])
                        if (not _parrot_echo
                                and not _static_bypass
                                and _target_system['GROUP_HANGTIME'] <= 0 and (
                                (_target_status[_target['TS']]['RX_TYPE'] != HBPF_SLT_VTERM
                                 and _target['TGID'] != _target_status[_target['TS']]['RX_TGID']
                                 and (pkt_time - _target_status[_target['TS']]['RX_TIME']) < STREAM_TO)
                                or (_target_status[_target['TS']]['TX_TYPE'] != HBPF_SLT_VTERM
                                    and _target['TGID'] != _target_status[_target['TS']]['TX_TGID']
                                    and (pkt_time - _target_status[_target['TS']]['TX_TIME']) < STREAM_TO))):
                            if _frame_type == HBPF_DATA_SYNC and _dtype_vseq == HBPF_SLT_VHEAD and self.STATUS[_slot]['RX_STREAM_ID'] != _stream_id:
                                logger.info('(%s) Call not routed to TGID %s, target slot is in a call: HBSystem: %s, TS: %s', self._system, int_id(_target['TGID']), _target['SYSTEM'], _target['TS'])
                            continue
                        if (not _parrot_echo
                                and not _static_bypass
                                and (_target['TGID'] != _target_status[_target['TS']]['RX_TGID'])
                                and ((pkt_time - _target_status[_target['TS']]['RX_TIME']) < _target_system['GROUP_HANGTIME'])):
                            if _frame_type == HBPF_DATA_SYNC and _dtype_vseq == HBPF_SLT_VHEAD and self.STATUS[_slot]['RX_STREAM_ID'] != _stream_id:
                                logger.info('(%s) Call not routed to TGID %s, target active or in group hangtime: HBSystem: %s, TS: %s, TGID: %s', self._system, int_id(_target['TGID']), _target['SYSTEM'], _target['TS'], int_id(_target_status[_target['TS']]['RX_TGID']))
                            continue
                        if (not _parrot_echo
                                and not _static_bypass
                                and (_target['TGID'] != _target_status[_target['TS']]['TX_TGID'])
                                and ((pkt_time - _target_status[_target['TS']]['TX_TIME']) < _target_system['GROUP_HANGTIME'])):
                            if _frame_type == HBPF_DATA_SYNC and _dtype_vseq == HBPF_SLT_VHEAD and self.STATUS[_slot]['RX_STREAM_ID'] != _stream_id:
                                logger.info('(%s) Call not routed to TGID%s, target in group hangtime: HBSystem: %s, TS: %s, TGID: %s', self._system, int_id(_target['TGID']), _target['SYSTEM'], _target['TS'], int_id(_target_status[_target['TS']]['TX_TGID']))
                            continue
                        if (not _parrot_echo
                                and not _static_bypass
                                and not _late_join
                                and (_target['TGID'] == _target_status[_target['TS']]['RX_TGID'])
                                and _target_status[_target['TS']]['RX_TYPE'] != HBPF_SLT_VTERM
                                and ((pkt_time - _target_status[_target['TS']]['RX_TIME']) < STREAM_TO)):
                            if _frame_type == HBPF_DATA_SYNC and _dtype_vseq == HBPF_SLT_VHEAD and self.STATUS[_slot]['RX_STREAM_ID'] != _stream_id:
                                logger.info('(%s) Call not routed to TGID%s, matching call already active on target: HBSystem: %s, TS: %s, TGID: %s', self._system, int_id(_target['TGID']), _target['SYSTEM'], _target['TS'], int_id(_target_status[_target['TS']]['RX_TGID']))
                            continue
                        if (not _parrot_echo
                                and not _static_bypass
                                and not _late_join
                                and (_target['TGID'] == _target_status[_target['TS']]['TX_TGID'])
                                and _target_status[_target['TS']]['TX_TYPE'] != HBPF_SLT_VTERM
                                and (_rf_src != _target_status[_target['TS']]['TX_RFS'])
                                and ((pkt_time - _target_status[_target['TS']]['TX_TIME']) < STREAM_TO)):
                            if _frame_type == HBPF_DATA_SYNC and _dtype_vseq == HBPF_SLT_VHEAD and self.STATUS[_slot]['RX_STREAM_ID'] != _stream_id:
                                logger.info('(%s) Call not routed for subscriber %s, call route in progress on target: HBSystem: %s, TS: %s, TGID: %s, SUB: %s', self._system, int_id(_rf_src), _target['SYSTEM'], _target['TS'], int_id(_target_status[_target['TS']]['TX_TGID']), int_id(_target_status[_target['TS']]['TX_RFS']))
                            continue

                        if _static_bypass:
                            _consume_static_hangtime_bypass(
                                _target_slot_status, _target['TGID'])

                        # Initialize TX state from the destination, not the source.
                        # A target can reject the first frames during hangtime while
                        # source RX state advances; source-gating then leaves stale LC.
                        if (_new_generation
                                or _target_status[_target['TS']]['TX_STREAM_ID'] != _stream_id
                                or _target_status[_target['TS']]['TX_TGID'] != _target['TGID']
                                or _target_status[_target['TS']]['TX_RFS'] != _rf_src
                                or _target_status[_target['TS']]['TX_PEER'] != _peer_id):
                                # Record the DST TGID and Stream ID
                                _target_status[_target['TS']]['TX_START'] = pkt_time
                                _target_status[_target['TS']]['TX_TGID'] = _target['TGID']
                                _target_status[_target['TS']]['TX_STREAM_ID'] = _stream_id
                                _target_status[_target['TS']]['TX_RFS'] = _rf_src
                                _target_status[_target['TS']]['TX_PEER'] = _peer_id
                                # Generate LCs (full and EMB) for the TX stream
                                dst_lc = b''.join([self.STATUS[_slot]['RX_LC'][0:3],_target['TGID'],_rf_src])
                                _target_status[_target['TS']]['TX_H_LC'] = bptc.encode_header_lc(dst_lc)
                                _target_status[_target['TS']]['TX_T_LC'] = bptc.encode_terminator_lc(dst_lc)
                                _target_status[_target['TS']]['TX_EMB_LC'] = bptc.encode_emblc(dst_lc)
                                _target_status[_target['TS']]['TX_TA'] = talker_alias.AliasSchedule(_rf_src)
                                talker_alias.remember_voice(
                                    _target['SYSTEM'], _stream_id,
                                    _target_status[_target['TS']]['TX_EMB_LC'])
                                logger.debug('(%s) Generating TX FULL and EMB LCs for HomeBrew destination: System: %s, TS: %s, TGID: %s', self._system, _target['SYSTEM'], _target['TS'], int_id(_target['TGID']))
                                logger.debug('(%s) Conference Bridge: %s, Call Bridged to HBP System: %s TS: %s, TGID: %s', self._system, _bridge, _target['SYSTEM'], _target['TS'], int_id(_target['TGID']))
                                if CONFIG['REPORTS']['REPORT']:
                                    systems[_target['SYSTEM']]._report.send_bridgeEvent(group_voice_event('START', 'TX', _target['SYSTEM'], int_id(_stream_id), int_id(_peer_id), int_id(_rf_src), _target['TS'], int_id(_target['TGID']), _rssi))

                        # Set other values for the contention handler to test next time there is a frame to forward
                        _target_status[_target['TS']]['TX_TIME'] = pkt_time
                        _target_status[_target['TS']]['TX_TYPE'] = hbp_slot_type(_frame_type, _dtype_vseq)

                        # Handle any necessary re-writes for the destination
                        if _system['TS'] != _target['TS']:
                            _tmp_bits = _bits ^ 1 << 7
                        else:
                            _tmp_bits = _bits

                        # Assemble transmit HBP packet header
                        _tmp_data = b''.join([_data[:8], _target['TGID'], _data[11:15], _tmp_bits.to_bytes(1, 'big'), _data[16:20]])

                        # MUST TEST FOR NEW STREAM AND IF SO, RE-WRITE THE LC FOR THE TARGET
                        # MUST RE-WRITE DESTINATION TGID IF DIFFERENT
                        # if _dst_id != rule['DST_GROUP']:
                        # Keep each fanout leg isolated: LC rewriting for one target
                        # must never become the input payload for the next target.
                        _tx_dmrpkt = dmrpkt
                        dmrbits = bitarray(endian='big')
                        dmrbits.frombytes(_tx_dmrpkt)
                        # Create a voice header packet (FULL LC)
                        if _frame_type == HBPF_DATA_SYNC and _dtype_vseq == HBPF_SLT_VHEAD:
                            dmrbits = _target_status[_target['TS']]['TX_H_LC'][0:98] + dmrbits[98:166] + _target_status[_target['TS']]['TX_H_LC'][98:197]
                        # Create a voice terminator packet (FULL LC)
                        elif _frame_type == HBPF_DATA_SYNC and _dtype_vseq == HBPF_SLT_VTERM:
                            dmrbits = _target_status[_target['TS']]['TX_T_LC'][0:98] + dmrbits[98:166] + _target_status[_target['TS']]['TX_T_LC'][98:197]
                            if CONFIG['REPORTS']['REPORT']:
                                call_duration = pkt_time - _target_status[_target['TS']]['TX_START']
                                systems[_target['SYSTEM']]._report.send_bridgeEvent('GROUP VOICE,END,TX,{},{},{},{},{},{},{:.2f}'.format(_target['SYSTEM'], int_id(_stream_id), int_id(_peer_id), int_id(_rf_src), _target['TS'], int_id(_target['TGID']), call_duration).encode(encoding='utf-8', errors='ignore'))
                        # Create a Burst B-E packet (Embedded LC)
                        elif _dtype_vseq in [1,2,3,4]:
                            dmrbits = dmrbits[0:116] + _emb_for_target(_target_status[_target['TS']].get('TX_TA'), _frame_type, _dtype_vseq, _target_status[_target['TS']]['TX_EMB_LC'], _target_system) + dmrbits[148:264]
                        try:
                            _tx_dmrpkt = dmrbits.tobytes()
                        except AttributeError:
                            logger.exception('(%s) Non-fatal AttributeError - dmrbits.tobytes()',self._system)
                            
                        _tmp_data = b''.join([_tmp_data, _tx_dmrpkt, _data[53:55]])

                    # Hytera requires the real Voice LC Header when a target
                    # admitted voice after contention. Mirror the OpenBridge
                    # path so an HBP-fed call cannot fall back to headerless
                    # EEEE acquisition and stale RF display context.
                    if _target_system['MODE'] == 'HYTERA':
                        _deferred_headers = self.STATUS[_slot].get(
                            '_HYTERA_DEFERRED_VHEAD', {})
                        _deferred_vhead = _deferred_headers.pop(
                            _hytera_header_key, None)
                        _is_vhead = (
                            _frame_type == HBPF_DATA_SYNC
                            and _dtype_vseq == HBPF_SLT_VHEAD)
                        _is_voice = _frame_type in (
                            HBPF_VOICE, HBPF_VOICE_SYNC)
                        if _is_vhead:
                            # The header is being forwarded immediately, so it
                            # must not be replayed again before the next burst.
                            _deferred_headers.pop(_hytera_header_key, None)
                        elif (_deferred_vhead is not None
                                and _is_voice and not _late_join):
                            (_header_data, _header_bits, _header_dmrd,
                             _header_time) = _deferred_vhead
                            if _hytera_deferred_vhead_valid(
                                    _header_time, pkt_time,
                                    _target_system['GROUP_HANGTIME']):
                                if _system['TS'] != _target['TS']:
                                    _header_bits ^= 1 << 7
                                _header_lc_bits = bitarray(endian='big')
                                _header_lc_bits.frombytes(_header_dmrd)
                                _header_lc_bits = (
                                    _target_status[_target['TS']]['TX_H_LC'][0:98]
                                    + _header_lc_bits[98:166]
                                    + _target_status[_target['TS']]['TX_H_LC'][98:197])
                                _header_packet = b''.join([
                                    _header_data[:8], _target['TGID'],
                                    _header_data[11:15],
                                    _header_bits.to_bytes(1, 'big'),
                                    _header_data[16:20],
                                    _header_lc_bits.tobytes(),
                                    _header_data[53:55]])
                                systems[_target['SYSTEM']].send_system(
                                    _header_packet, b'', _ber, _rssi,
                                    _source_server, _source_rptr)
                                logger.info(
                                    '(%s) Replayed deferred Hytera VHEAD to %s '
                                    'TS%s TGID %s after %.2fs contention',
                                    self._system, _target['SYSTEM'],
                                    _target['TS'], int_id(_target['TGID']),
                                    pkt_time - _header_time)
                    # Transmit the packet to the destination system
                    if _target_system['MODE'] == 'HYTERA':
                        systems[_target['SYSTEM']].send_system(
                            _tmp_data, b'', _ber, _rssi, _source_server,
                            _source_rptr, _late_join=_late_join,
                            _late_join_sequence=(
                                _late_join_wire_sequence(
                                    _seq, self.STATUS[_slot].get('packets', 1))
                                if _late_join else None))
                    else:
                        systems[_target['SYSTEM']].send_system(
                            _tmp_data, b'', _ber, _rssi, _source_server,
                            _source_rptr)
                    _sysIgnore.append(_ignore_key)
       
        return _sysIgnore

    def _forward_group_data(self, _dst_id, _slot, _bits, _data, dmrpkt,
                            _rf_src, _stream_id, _peer_id, pkt_time):
        """Fan group SMS/data out the TG bridge without opening a voice call."""
        _int_dst_id = int_id(_dst_id)
        _bridge = str(_int_dst_id)
        if _bridge not in BRIDGES:
            logger.info(
                '(%s) GROUP Data TG %s has no bridge',
                self._system, _int_dst_id)
            return
        if is_routing_master(
                CONFIG['SYSTEMS'].get(self._system, {}).get('MODE')):
            activate_ua_bridge_source(
                _bridge, self._system, _slot, peer_id=_peer_id)
        for _target in BRIDGES[_bridge]:
            if (not _target.get('ACTIVE')
                    or _target.get('TGID') != _dst_id
                    or _target.get('SYSTEM') == self._system):
                continue
            _d_system = _target['SYSTEM']
            if _d_system not in systems:
                continue
            _d_slot = _target['TS']
            _tmp_bits = _bits ^ (1 << 7) if _slot != _d_slot else _bits
            _mode = CONFIG['SYSTEMS'][_d_system]['MODE']
            if _mode == 'OPENBRIDGE':
                if CONFIG['SYSTEMS'][_d_system].get('VER', 1) > 1:
                    self.sendDataToOBP(
                        _d_system, _data, dmrpkt, pkt_time, _stream_id,
                        _dst_id, _peer_id, _rf_src, _tmp_bits, _d_slot)
                continue
            _dst_status = systems[_d_system].STATUS[_d_slot]
            _hang = CONFIG['SYSTEMS'][_d_system].get('GROUP_HANGTIME', 0)
            if (_dst_status['RX_TYPE'] == HBPF_SLT_VTERM
                    and _dst_status['TX_TYPE'] == HBPF_SLT_VTERM
                    and time() - _dst_status['TX_TIME'] > _hang):
                self.sendDataToHBP(
                    _d_system, _d_slot, _dst_id, _tmp_bits, _data, dmrpkt,
                    _rf_src, _stream_id, _peer_id)
            else:
                logger.debug(
                    '(%s) GROUP Data not bridged to %s slot %s - target busy',
                    self._system, _d_system, _d_slot)
    
    def sendDataToHBP(self,_d_system,_d_slot,_dst_id,_tmp_bits,_data,dmrpkt,_rf_src,_stream_id,_peer_id):
        #Assemble transmit HBP packet header
        _int_dst_id = int_id(_dst_id)
        _tmp_data = b''.join([_data[:15], _tmp_bits.to_bytes(1, 'big'), _data[16:20]])
        _tmp_data = b''.join([_tmp_data, dmrpkt])
        systems[_d_system].send_system(_tmp_data,None)
        logger.debug('(%s) UNIT Data Bridged to HBP on slot 1: %s DST_ID: %s',self._system,_d_system,_int_dst_id)
        if CONFIG['REPORTS']['REPORT']:
            systems[_d_system]._report.send_bridgeEvent('UNIT DATA,DATA,TX,{},{},{},{},{},{}'.format(_d_system, int_id(_stream_id), int_id(_peer_id), int_id(_rf_src), 1, _int_dst_id).encode(encoding='utf-8', errors='ignore'))

    def _cancel_reflector_fallback(self, slot):
        timer = self.STATUS[slot].pop('_reflect_fallback', None)
        if timer is not None and timer.active():
            timer.cancel()

    def _cancel_reflector_timers(self, slot):
        self._cancel_reflector_fallback(slot)

    def _reflector_fallback_cb(self, int_dst_id, rf_src, peer_id, slot, stream_id, lang):
        if self.STATUS[slot].get('_reflect_announced') == stream_id:
            return
        if self.STATUS[slot].get('RX_STREAM_ID') != stream_id:
            return
        _say = self._build_reflector_announce_say(int_dst_id, slot, lang)
        if _say:
            logger.info('(%s) IPSC reflector speech fallback (no VTERM, private call to %s)',
                        self._system, int_dst_id)
            self._play_reflector_announcement(
                _say, rf_src, peer_id, slot, stream_id, int_dst_id)

    def _schedule_reflector_fallback(self, int_dst_id, rf_src, peer_id, slot, stream_id, lang):
        self._cancel_reflector_fallback(slot)
        self.STATUS[slot]['_reflect_fallback'] = reactor.callLater(
            6.0, self._reflector_fallback_cb,
            int_dst_id, rf_src, peer_id, slot, stream_id, lang)

    def _build_reflector_announce_say(self, int_dst_id, slot, lang):
        """Build AMBE phrase list for dial-a-tg private-call announcements."""
        _ipsc = CONFIG['SYSTEMS'][self._system]['MODE'] == 'IPSC'
        _say = [words[lang]['silence']]

        if int_dst_id < 8 or int_dst_id == 9:
            logger.info('(%s) Reflector: voice called - TG <  8 or 9 - "busy""', self._system)
            _say.append(words[lang]['busy'])
            _say.append(words[lang]['silence'])
            self.STATUS[slot]['_stopTgAnnounce'] = True

        if CONFIG['ALLSTAR']['ENABLED'] and int_dst_id == 8:
            logger.info('(%s) Reflector: voice called - TG 8 AllStar"', self._system)
            _say.append(words[lang]['all-star-link-mode'])
            _say.append(words[lang]['silence'])
            self.STATUS[slot]['_stopTgAnnounce'] = True
            self.STATUS[slot]['_allStarMode'] = True
            reactor.callLater(30, self._reset_allstar_mode, slot)
        elif not CONFIG['ALLSTAR']['ENABLED'] and int_dst_id == 8:
            logger.info('(%s) Reflector: TG 8 AllStar not enabled"', self._system)
            _say.append(words[lang]['busy'])
            _say.append(words[lang]['silence'])
            self.STATUS[slot]['_stopTgAnnounce'] = True

        if int_dst_id == 4000:
            logger.info('(%s) Reflector: voice called - 4000 "not linked"', self._system)
            _say.append(words[lang]['notlinked'])
            _say.append(words[lang]['silence'])

        elif int_dst_id == 5000:
            _active = False
            for _bridge in BRIDGES:
                if _bridge[0:1] != '#' or is_dial_service_code(_bridge[1:]):
                    continue
                for _system in BRIDGES[_bridge]:
                    _dehash_bridge = _bridge[1:]
                    if _system['SYSTEM'] == self._system and slot == _system['TS']:
                        if _system['ACTIVE'] == True:
                            logger.info('(%s) Reflector: voice called - 5000 status - "linked to %s"',
                                        self._system, _dehash_bridge)
                            if not _ipsc:
                                _say.append(words[lang]['silence'])
                            _say.append(words[lang]['linkedto'])
                            if not _ipsc:
                                _say.append(words[lang]['silence'])
                            _say.append(words[lang]['to'])
                            if not _ipsc:
                                _say.append(words[lang]['silence'])
                                _say.append(words[lang]['silence'])
                            for num in str(_dehash_bridge):
                                _say.append(words[lang][num])
                            _active = True
                            break
            if _active == False:
                logger.info('(%s) Reflector: voice called - 5000 status - "not linked"', self._system)
                _say.append(words[lang]['notlinked'])

        elif int_dst_id >= 9991 and int_dst_id <= 9999:
            self.STATUS[slot]['_stopTgAnnounce'] = True
            reactor.callInThread(playFileOnRequest, self, int_dst_id)
            return None

        elif is_parrot_talkgroup(int_dst_id):
            # Parrot uses echo playback — no dial-a-tg / TG9 announcement.
            self.STATUS[slot]['_stopTgAnnounce'] = True
            return None

        elif not self.STATUS[slot]['_stopTgAnnounce']:
            logger.info('(%s) Reflector: voice called (linking)  "linked to %s"', self._system, int_dst_id)
            if not _ipsc:
                _say.append(words[lang]['silence'])
            _say.append(words[lang]['linkedto'])
            if not _ipsc:
                _say.append(words[lang]['silence'])
            _say.append(words[lang]['to'])
            if not _ipsc:
                _say.append(words[lang]['silence'])
                _say.append(words[lang]['silence'])
            for num in str(int_dst_id):
                _say.append(words[lang][num])

        return _say if len(_say) > 1 else None

    def _play_reflector_announcement(self, _say, rf_src, peer_id, slot, stream_id,
                                     int_dst_id=None):
        if not _say:
            return
        if self.STATUS[slot].get('_reflect_announced') == stream_id:
            return
        self.STATUS[slot]['_reflect_announced'] = stream_id
        self._cancel_reflector_timers(slot)
        if CONFIG['SYSTEMS'][self._system]['MODE'] == 'IPSC':
            self._reflector_speech_gen = getattr(self, '_reflector_speech_gen', 0) + 1
            _gen = self._reflector_speech_gen
            # Moto repeaters expect the reply from the ID that was private-called.
            reply_as = bytes_3(int_dst_id if int_dst_id is not None else 5000)
            hbp_slot = 1 if slot == 2 else 0
            speech = pkt_gen(reply_as, rf_src, peer_id, hbp_slot, _say, private_call=True)
            reactor.callInThread(
                self.ipsc_reflector_speech, speech, slot, peer_id, _gen, int_dst_id)
        elif CONFIG['SYSTEMS'][self._system]['MODE'] == 'HYTERA':
            # The RD985 capture returns the announcement as group voice from
            # the reflector that was private-called, to TG9 on the same slot.
            source_id = bytes_3(int_dst_id if int_dst_id is not None else 5000)
            speech = pkt_gen(source_id, bytes_3(9), bytes_4(9), slot - 1, _say)
            reactor.callInThread(
                sendSpeech, self, speech, source_id, bytes_3(9), slot)
        else:
            speech = pkt_gen(bytes_3(5000), bytes_3(9), bytes_4(9), 1, _say)
            reactor.callInThread(sendSpeech, self, speech)

    def _reset_allstar_mode(self, slot):
        self.STATUS[slot]['_allStarMode'] = False
        logger.info('(%s) Reset all star mode -> dial mode', self._system)

    def _relay_unit_voice_packet(self, _dst_id, _slot, _bits, _data, dmrpkt, _peer_id=None):
        """Forward one unit-voice DMRD frame toward a destination system (parrot echo path).

        Returns (system, slot, peer) when a frame is sent, otherwise None.
        """
        _int_dst_id = int_id(_dst_id)

        def _send(_d_system, _d_slot, _d_peer=None):
            if _d_system == self._system or _d_system not in systems:
                return None
            _send_bits = _bits ^ (1 << 7) if _slot != _d_slot else _bits
            _tmp_data = b''.join([
                _data[:15], _send_bits.to_bytes(1, 'big'), _data[16:20], dmrpkt,
            ])
            systems[_d_system].send_system(_tmp_data)
            logger.debug('(%s) UNIT voice bridged to %s slot %s DST %s',
                         self._system, _d_system, _d_slot, _int_dst_id)
            return (_d_system, _d_slot, _d_peer)

        if _dst_id in SUB_MAP:
            try:
                _entry = SUB_MAP[_dst_id]
                _d_system = _entry[0]
                _d_slot = _entry[1]
                _d_peer = _entry[4] if len(_entry) >= 5 else None
                _delivered = _send(_d_system, _d_slot, _d_peer)
                if _delivered:
                    return _delivered
            except (TypeError, ValueError, IndexError):
                pass

        for _d_system in systems:
            if _d_system == self._system:
                continue
            _mode = CONFIG['SYSTEMS'][_d_system].get('MODE')
            if _mode not in ('MASTER', 'IPSC', 'HYTERA'):
                continue
            _peers = CONFIG['SYSTEMS'][_d_system].get('PEERS') or {}
            for _to_peer in _peers:
                if str(int_id(_to_peer))[:7] == str(_int_dst_id)[:7]:
                    _delivered = _send(_d_system, _slot, _to_peer)
                    if _delivered:
                        return _delivered

        if CONFIG['SYSTEMS'][self._system].get('MODE') != 'IPSC':
            for _d_system in systems:
                if _d_system == self._system:
                    continue
                if CONFIG['SYSTEMS'][_d_system].get('MODE') != 'IPSC':
                    continue
                if not CONFIG['SYSTEMS'][_d_system].get('ENABLED'):
                    continue
                _peers = CONFIG['SYSTEMS'][_d_system].get('PEERS') or {}
                for _to_peer in _peers:
                    _int_peer = int_id(_to_peer)
                    if (_int_peer == _int_dst_id
                            or str(_int_peer)[:7] == str(_int_dst_id)[:7]):
                        _delivered = _send(_d_system, _slot, _to_peer)
                        if _delivered:
                            return _delivered
        return None

    def _unit_route_cache(self):
        cache = getattr(self, '_unit_voice_routes', None)
        if cache is None:
            cache = {}
            self._unit_voice_routes = cache
        return cache

    def _id_alias(self, raw, table_name):
        table = globals().get(table_name) or {}
        try:
            return get_alias(raw, table)
        except Exception:
            return ''

    def _unit_peer_connected(self, system, peer_id):
        peers = CONFIG['SYSTEMS'].get(system, {}).get('PEERS') or {}
        record = peers.get(peer_id)
        if record is None:
            return False
        return record.get('CONNECTION', 'YES') == 'YES'

    def _resolve_unit_target(self, _dst_id, _int_dst_id):
        """Return (system, peer, slot, via) for a subscriber on another slot."""
        mapped = SUB_MAP.get(_dst_id) if 'SUB_MAP' in globals() else None
        if mapped:
            try:
                system = mapped[0]
                heard_slot = mapped[1]
                peer_id = mapped[4] if len(mapped) >= 5 else None
            except (TypeError, IndexError, KeyError):
                system = None
                heard_slot = None
                peer_id = None
            cfg = CONFIG['SYSTEMS'].get(system, {}) if system else {}
            mode = cfg.get('MODE')
            if (system and system != self._system and system in systems
                    and mode in ('MASTER', 'IPSC', 'HYTERA')
                    and cfg.get('ENABLED', True)
                    and (peer_id is None or self._unit_peer_connected(system, peer_id))):
                if peer_id is None:
                    for candidate, record in (cfg.get('PEERS') or {}).items():
                        if (record.get('CONNECTION', 'YES') == 'YES'
                                and peer_matches_subscriber(
                                    int_id(candidate), _int_dst_id)):
                            peer_id = candidate
                            break
                return (
                    system, peer_id,
                    unit_delivery_slot(mode, heard_slot), 'sub_map')

        for system in systems:
            if system == self._system:
                continue
            cfg = CONFIG['SYSTEMS'].get(system) or {}
            mode = cfg.get('MODE')
            if mode not in ('MASTER', 'IPSC', 'HYTERA') or not cfg.get('ENABLED', True):
                continue
            for peer_id, record in (cfg.get('PEERS') or {}).items():
                if record.get('CONNECTION', 'YES') != 'YES':
                    continue
                if peer_matches_subscriber(int_id(peer_id), _int_dst_id):
                    return system, peer_id, unit_delivery_slot(mode, None), 'peer'
        return None

    def _unit_target_idle(self, system, slot, stream_id, now):
        target = systems.get(system)
        state = getattr(target, 'STATUS', {}).get(slot) if target is not None else None
        if not state:
            return False
        hang = CONFIG['SYSTEMS'].get(system, {}).get('GROUP_HANGTIME', 0)
        return unit_slot_is_idle(
            state.get('RX_TYPE'), state.get('TX_TYPE'),
            state.get('RX_TIME', 0), state.get('TX_TIME', 0),
            now, hang, state.get('TX_STREAM_ID'), stream_id, HBPF_SLT_VTERM,
            quiet_floor=STREAM_TO,
            rx_tgid=state.get('RX_TGID', 0), tx_tgid=state.get('TX_TGID', 0))

    def _note_unit_tx(self, system, slot, stream_id, dst_id, rf_src, peer_id,
                      now, terminal):
        target = systems.get(system)
        state = getattr(target, 'STATUS', {}).get(slot) if target is not None else None
        if not state:
            return
        if (state.get('TX_STREAM_ID') != stream_id
                or state.get('TX_TGID') != dst_id
                or state.get('TX_RFS') != rf_src):
            state['TX_START'] = now
        state['TX_TIME'] = now
        state['TX_STREAM_ID'] = stream_id
        state['TX_TGID'] = dst_id
        state['TX_RFS'] = rf_src
        state['TX_PEER'] = peer_id
        # Burst C shares its nibble with HBPF_SLT_VTERM. Keep a real header
        # marker until the terminator so the slot does not look finished.
        state['TX_TYPE'] = HBPF_SLT_VTERM if terminal else HBPF_SLT_VHEAD

    def _report_unit_event(self, kind, trx, system, stream_id, peer_id, rf_src,
                           slot, dst_id, duration=None):
        if not CONFIG.get('REPORTS', {}).get('REPORT'):
            return
        report = getattr(self, '_report', None)
        if report is None:
            return
        report.send_bridgeEvent(unit_voice_event(
            kind, trx, system, int_id(stream_id), int_id(peer_id),
            int_id(rf_src), slot, int_id(dst_id), duration))

    def _report_unit_voice(self, kind, stream_id, peer_id, rf_src, slot, dst_id,
                           duration=None):
        """Publish the backward-compatible caller-side hear."""
        self._report_unit_event(
            kind, 'RX', self._system, stream_id, peer_id, rf_src, slot,
            dst_id, duration)

    def _unit_via_peer(self, system):
        cfg = (CONFIG.get('SYSTEMS') or {}).get(system) or {}
        return cfg.get('NETWORK_ID') or b'\x00\x00\x00\x00'

    def _report_unit_via_frame(self, route, trx, system, peer_id, slot,
                               pkt_time, terminal):
        """Publish one START/END pair for an observed fleet OpenBridge leg."""
        if system not in self._configured_unit_fleet().values():
            return
        leg = (trx, system, int_id(peer_id), slot)
        starts = route.setdefault('via_starts', {})
        ends = route.setdefault('via_ends', set())
        if leg not in starts:
            starts[leg] = pkt_time
            self._report_unit_event(
                'VIA START', trx, system, route['stream'], peer_id,
                route['src'], slot, route['dst'])
        if terminal and leg not in ends:
            self._report_unit_event(
                'VIA END', trx, system, route['stream'], peer_id,
                route['src'], slot, route['dst'], pkt_time - starts[leg])
            ends.add(leg)

    def _remember_unit_terminal(self, route, pkt_time):
        terminals = getattr(self, '_unit_voice_terminals', None)
        if terminals is None:
            terminals = {}
            self._unit_voice_terminals = terminals
        terminals[(route['stream'], route['src'], route['dst'])] = pkt_time
        cutoff = pkt_time - UNIT_TRANSIT_STREAM_HOLD
        if len(terminals) > 256:
            for stale, seen in list(terminals.items()):
                if seen < cutoff:
                    terminals.pop(stale, None)

    def _remember_unit_home(self, radio_id, when, *, local=False, net_id=None,
                            absent=False, next_hop=None, path=None,
                            topology_version=None, expires_at=None):
        _UNIT_HOMES[int(radio_id)] = {
            'local': bool(local),
            'net_id': None if net_id is None else int(net_id),
            'absent': bool(absent),
            'at': float(when),
            'next_hop': None if next_hop is None else int(next_hop),
            'path': tuple(path or ()),
            'topology_version': topology_version,
            'expires_at': expires_at,
        }
        if len(_UNIT_HOMES) <= 4096:
            return
        oldest = min(_UNIT_HOMES, key=lambda key: _UNIT_HOMES[key]['at'])
        _UNIT_HOMES.pop(oldest, None)

    def _fresh_unit_home(self, radio_id, now):
        row = _UNIT_HOMES.get(int(radio_id))
        if not row:
            return None
        expires_at = row.get('expires_at')
        if expires_at is not None and float(now) >= float(expires_at):
            _UNIT_HOMES.pop(int(radio_id), None)
            return None
        limit = UNIT_HOME_MISS_HOLD if row.get('absent') else UNIT_HOME_HOLD
        if float(now) - float(row['at']) >= limit:
            return None
        return row

    def _local_hear_time(self, dst_id):
        """When this subscriber last transmitted on another slot here, or None."""
        mapped = SUB_MAP.get(dst_id) if 'SUB_MAP' in globals() else None
        if not mapped or len(mapped) < 4:
            return None
        try:
            system = mapped[0]
            heard = float(mapped[3])
        except (TypeError, ValueError, IndexError):
            return None
        if not system or system == self._system or system not in systems:
            return None
        return heard

    def _our_server_net_id(self):
        raw = (CONFIG.get('GLOBAL') or {}).get('SERVER_ID')
        if raw is None:
            return None
        try:
            return int_id(raw)
        except (TypeError, ValueError):
            return None

    def _open_unit_route(self, _dst_id, _slot, _stream_id, _peer_id, _rf_src, pkt_time, log_miss=True, hold=False):
        _int_dst_id = int_id(_dst_id)
        found = self._resolve_unit_target(_dst_id, _int_dst_id)
        route = {
            'send': False,
            'system': None,
            'slot': None,
            'start': pkt_time,
            'packets': 0,
            'src': _rf_src,
            'peer': _peer_id,
            'rx_slot': _slot,
            'dst': _dst_id,
        }
        if found is None:
            if log_miss:
                logger.info('(%s) UNIT call not routed, subscriber %s is not on another slot',
                            self._system, _int_dst_id)
            return route
        system, peer_id, slot, via = found
        route['local'] = True
        route['local_system'] = system
        route['local_peer'] = peer_id
        route['local_slot'] = slot
        route['local_via'] = via
        # A hub lookup decides whether this login is still the home.
        if hold:
            return route
        if not self._unit_target_idle(system, slot, _stream_id, pkt_time):
            logger.info('(%s) UNIT call not routed, target busy: %s TS%s DST %s',
                        self._system, system, slot, _int_dst_id)
            return route
        route['send'] = True
        route['system'] = system
        route['dest_peer'] = peer_id
        route['slot'] = slot
        logger.info(
            '(%s) *UNIT CALL START* STREAM ID: %s SUB: %s (%s) PEER: %s (%s) '
            'DST %s (%s), TS %s -> %s TS%s via %s',
            self._system, int_id(_stream_id),
            self._id_alias(_rf_src, 'subscriber_ids'), int_id(_rf_src),
            self._id_alias(_peer_id, 'peer_ids'), int_id(_peer_id),
            self._id_alias(_dst_id, 'subscriber_ids'), _int_dst_id,
            _slot, system, slot, via)
        return route

    def _send_resolved_unit_voice(self, route, _slot, _bits, _data, dmrpkt, _stream_id,
                                  _dst_id, _rf_src, _dtype_vseq, pkt_time, terminal):
        target_slot = route['slot']
        send_bits = _bits ^ (1 << 7) if _slot != target_slot else _bits
        ber = _data[53:54] if len(_data) >= 54 else b'\x00'
        rssi = _data[54:55] if len(_data) >= 55 else b'\x00'
        packet = b''.join([
            _data[:15], send_bits.to_bytes(1, 'big'), _data[16:20], dmrpkt, ber, rssi,
        ])
        systems[route['system']].send_system(packet, b'', ber, rssi)
        route['packets'] += 1
        if route.get('dest_peer') is not None and not route.get('to_start_reported'):
            self._report_unit_event(
                'TO START', 'TX', route['system'], _stream_id,
                route['dest_peer'], _rf_src, target_slot, _dst_id)
            route['to_start_reported'] = True
        self._note_unit_tx(
            route['system'], target_slot, _stream_id, _dst_id, _rf_src,
            route['dest_peer'], pkt_time, terminal)
        if (terminal and route.get('dest_peer') is not None
                and not route.get('to_end_reported')):
            self._report_unit_event(
                'TO END', 'TX', route['system'], _stream_id,
                route['dest_peer'], _rf_src, target_slot, _dst_id,
                pkt_time - route['start'])
            route['to_end_reported'] = True
        logger.debug('(%s) UNIT voice bridged to %s slot %s DST %s',
                     self._system, route['system'], target_slot, int_id(_dst_id))

    def _unit_global_enabled(self):
        aliases = CONFIG.get('ALIASES') or {}
        url = str(aliases.get('UNIT_SUB_MAP_URL') or '').strip()
        return bool(url)

    def _unit_frame(self, _dst_id, _slot, _bits, _data, dmrpkt, _stream_id,
                    _peer_id, _rf_src, _dtype_vseq, pkt_time, terminal,
                    hops=b'', source_server=b'\x00\x00\x00\x00',
                    source_rptr=b'\x00\x00\x00\x00', ber=None, rssi=None):
        return {
            'dst': _dst_id,
            'slot': _slot,
            'bits': _bits,
            'data': _data,
            'dmrpkt': dmrpkt,
            'stream': _stream_id,
            'peer': _peer_id,
            'rf': _rf_src,
            'time': pkt_time,
            'terminal': terminal,
            'ber': (
                ber if ber is not None
                else (_data[53:54] if len(_data) >= 54 else b'\x00')),
            'rssi': (
                rssi if rssi is not None
                else (_data[54:55] if len(_data) >= 55 else b'\x00')),
            'hops': hops,
            'source_server': source_server,
            'source_rptr': source_rptr,
        }

    def _remember_global_frame(self, route, frame):
        # Keep the voice header. Later bursts can wait; the header cannot.
        buf = route.setdefault('buffer', [])
        if len(buf) >= 48:
            return
        buf.append(frame)

    def _lookup_unit_hub(self, radio_id):
        fn = getattr(self, '_unit_hub_lookup', None)
        if fn is not None:
            return fn(radio_id)
        return fetch_unit_sub_map(radio_id, self._our_server_net_id())

    def _schedule_unit_hub_lookup(self, radio_id, stream_id):
        if getattr(self, '_unit_hub_inline', False):
            try:
                result = self._lookup_unit_hub(radio_id)
            except Exception:
                logger.info('(%s) UNIT call not routed, subscriber map lookup failed',
                            self._system)
                result = {'error': True}
            self._apply_unit_hub_result(stream_id, result)
            return
        schedule_off_reactor(
            self._lookup_unit_hub, (radio_id,),
            lambda result: self._apply_unit_hub_result(stream_id, result),
            lambda _failure: self._apply_unit_hub_result(stream_id, {'error': True}))

    def _drop_global_unit(self, route, reason):
        route['pending'] = False
        route['send'] = False
        route['buffer'] = []
        if (route.get('origin_local') and route.get('start_reported')
                and not route.get('end_reported')):
            ended = route.get('time', route.get('start', 0))
            self._report_unit_voice(
                'END', route['stream'], route['peer'], route['src'],
                route['rx_slot'], route['dst'],
                max(0.0, float(ended) - float(route['start'])))
            route['end_reported'] = True
        if not route.get('logged_drop'):
            route['logged_drop'] = True
            logger.info('(%s) UNIT call not routed, %s', self._system, reason)
        route['closed'] = True
        stream = route.get('stream')
        if stream is not None:
            self._unit_route_cache().pop(stream, None)

    def _send_unit_obp_frame(self, route, frame):
        target = route.get('obp_target')
        if target not in systems:
            return False
        if not self._unit_obp_healthy(target, frame['time']):
            return False
        self.sendDataToOBP(
            target, frame['data'], frame['dmrpkt'], frame['time'],
            frame['stream'], frame['dst'], frame['peer'], frame['rf'],
            frame['bits'], frame['slot'], _hops=frame.get('hops', b''),
            _ber=frame['ber'], _rssi=frame['rssi'],
            _source_server=frame.get('source_server', b'\x00\x00\x00\x00'),
            _source_rptr=frame.get('source_rptr', b'\x00\x00\x00\x00'),
            _voice=True)
        self._report_unit_via_frame(
            route, 'TX', target, self._unit_via_peer(target), frame['slot'],
            frame['time'], frame['terminal'])
        return True

    def _unit_obp_healthy(self, system, now):
        item = (CONFIG.get('SYSTEMS') or {}).get(system) or {}
        if (system not in systems or not item.get('ENABLED', True)
                or item.get('MODE') != 'OPENBRIDGE'
                or not item.get('ENHANCED_OBP')
                or int(item.get('VER', 0) or 0) < 5):
            return False
        last = item.get('_bcka')
        if last is None:
            return False
        try:
            return float(last) >= float(now) - 60.0
        except (TypeError, ValueError):
            return False

    def _configured_unit_fleet(self):
        fleet = server_registry_net_ids(CONFIG)
        found = {}
        for name, item in (CONFIG.get('SYSTEMS') or {}).items():
            if (item.get('MODE') != 'OPENBRIDGE'
                    or not item.get('ENHANCED_OBP')
                    or int(item.get('VER', 0) or 0) < 5):
                continue
            try:
                net_id = int_id(item.get('NETWORK_ID'))
            except (TypeError, ValueError):
                continue
            if net_id in fleet:
                found[net_id] = name
        return found

    def _finish_unit_obp(self, route):
        duration = route.get('time', route['start']) - route['start']
        if route.get('end_time'):
            duration = route['end_time'] - route['start']
        logger.info(
            '(%s) *UNIT CALL END*   STREAM ID: %s SUB: %s (%s) PEER: %s (%s) '
            'DST %s (%s), TS %s -> OBP %s, Duration: %.2f',
            self._system, int_id(route['stream']),
            self._id_alias(route['src'], 'subscriber_ids'), int_id(route['src']),
            self._id_alias(route['peer'], 'peer_ids'), int_id(route['peer']),
            self._id_alias(route['dst'], 'subscriber_ids'), int_id(route['dst']),
            route['rx_slot'], route.get('obp_target') or '', duration)
        if route.get('origin_local'):
            self._report_unit_voice(
                'END', route['stream'], route['peer'], route['src'],
                route['rx_slot'], route['dst'], duration)
        self._remember_unit_terminal(
            route, route.get('end_time', route.get('time', route['start'])))
        route['closed'] = True

    def _commit_global_unit_route(self, route, target, via):
        route['pending'] = False
        route['buffer'] = route.get('buffer') or []
        if not target or target not in systems:
            self._drop_global_unit(route, 'no enhanced OpenBridge peer for subscriber %s' % int_id(route['dst']))
            return
        check_time = (
            route['buffer'][-1]['time']
            if route.get('buffer') else route.get('time', time()))
        if not self._unit_obp_healthy(target, check_time):
            self._retry_global_unit_route(route, 'next hop is unhealthy')
            return
        route['obp_target'] = target
        route['send'] = True
        route['via'] = via
        logger.info(
            '(%s) *UNIT CALL START* STREAM ID: %s SUB: %s (%s) PEER: %s (%s) '
            'DST %s (%s), TS %s -> OBP %s via %s',
            self._system, int_id(route['stream']),
            self._id_alias(route['src'], 'subscriber_ids'), int_id(route['src']),
            self._id_alias(route['peer'], 'peer_ids'), int_id(route['peer']),
            self._id_alias(route['dst'], 'subscriber_ids'), int_id(route['dst']),
            route['rx_slot'], target, via)
        if route.get('origin_local') and not route.get('start_reported'):
            self._report_unit_voice(
                'START', route['stream'], route['peer'], route['src'],
                route['rx_slot'], route['dst'])
            route['start_reported'] = True
        frames = route['buffer']
        route['buffer'] = []
        saw_terminal = False
        for frame in frames:
            if not self._send_unit_obp_frame(route, frame):
                self._remember_global_frame(route, frame)
            if frame['terminal']:
                saw_terminal = True
                route['end_time'] = frame['time']
        if saw_terminal:
            self._finish_unit_obp(route)

    def _retry_global_unit_route(self, route, reason):
        route.pop('obp_target', None)
        route['send'] = False
        retries = int(route.get('retries', 0))
        if retries >= 2 or route.get('closed'):
            self._drop_global_unit(route, reason)
            return
        route['retries'] = retries + 1
        route['pending'] = True
        radio_id = int_id(route['dst'])

        def retry():
            if route.get('pending'):
                self._schedule_unit_hub_lookup(radio_id, route['stream'])

        if getattr(self, '_unit_hub_inline', False):
            retry()
        else:
            reactor.callLater(min(1.0, 0.25 * (retries + 1)), retry)

    def _commit_local_unit_route(self, route):
        """Play a buffered private call on the local slot once the hub agrees."""
        system = route.get('local_system')
        slot = route.get('local_slot')
        frames = route.get('buffer') or []
        now = frames[-1]['time'] if frames else route['start']
        stream_id = route.get('stream')
        route['pending'] = False
        if not system:
            self._drop_global_unit(
                route, 'subscriber %s is not on another slot' % int_id(route['dst']))
            return
        if not self._unit_target_idle(system, slot, stream_id, now):
            route['send'] = False
            route['buffer'] = []
            logger.info('(%s) UNIT call not routed, target busy: %s TS%s DST %s',
                        self._system, system, slot, int_id(route['dst']))
            if any(frame['terminal'] for frame in frames):
                route['closed'] = True
            return
        route['send'] = True
        route['system'] = system
        route['dest_peer'] = route.get('local_peer')
        route['slot'] = slot
        route['local'] = True
        logger.info(
            '(%s) *UNIT CALL START* STREAM ID: %s SUB: %s (%s) PEER: %s (%s) '
            'DST %s (%s), TS %s -> %s TS%s via %s',
            self._system, int_id(stream_id),
            self._id_alias(route['src'], 'subscriber_ids'), int_id(route['src']),
            self._id_alias(route['peer'], 'peer_ids'), int_id(route['peer']),
            self._id_alias(route['dst'], 'subscriber_ids'), int_id(route['dst']),
            route['rx_slot'], system, slot, route.get('local_via') or 'sub_map')
        if route.get('origin_local') and not route.get('start_reported'):
            self._report_unit_voice(
                'START', stream_id, route['peer'], route['src'],
                route['rx_slot'], route['dst'])
            route['start_reported'] = True
        route['buffer'] = []
        saw_terminal = False
        for frame in frames:
            self._send_resolved_unit_voice(
                route, frame['slot'], frame['bits'], frame['data'], frame['dmrpkt'],
                frame['stream'], frame['dst'], frame['rf'], 0, frame['time'],
                frame['terminal'])
            if frame['terminal']:
                saw_terminal = True
                route['end_time'] = frame['time']
        if not saw_terminal:
            return
        duration = route['end_time'] - route['start']
        logger.info(
            '(%s) *UNIT CALL END*   STREAM ID: %s SUB: %s (%s) PEER: %s (%s) '
            'DST %s (%s), TS %s -> %s TS%s, Duration: %.2f',
            self._system, int_id(stream_id),
            self._id_alias(route['src'], 'subscriber_ids'), int_id(route['src']),
            self._id_alias(route['peer'], 'peer_ids'), int_id(route['peer']),
            self._id_alias(route['dst'], 'subscriber_ids'), int_id(route['dst']),
            route['rx_slot'], system, slot, duration)
        if route.get('origin_local'):
            self._report_unit_voice(
                'END', stream_id, route['peer'], route['src'],
                route['rx_slot'], route['dst'], duration)
        self._remember_unit_terminal(route, route['end_time'])
        route['closed'] = True

    def _hub_net_id(self, result):
        if not result or result.get('error') or result.get('miss'):
            return None
        if result.get('opb_net_id') is None:
            return None
        try:
            return int(result.get('opb_net_id'))
        except (TypeError, ValueError):
            return None

    def _hub_route(self, result, ingress_system=None, now=None):
        configured = self._configured_unit_fleet()
        ingress = None
        if ingress_system:
            ingress_cfg = (CONFIG.get('SYSTEMS') or {}).get(ingress_system) or {}
            try:
                ingress = int_id(ingress_cfg.get('NETWORK_ID'))
            except (TypeError, ValueError):
                ingress = None
        return validate_topology_route(
            result, self._our_server_net_id(), server_registry_net_ids(CONFIG),
            configured_next_hops=configured, ingress_master=ingress, now=now)

    def _apply_unit_hub_result(self, stream_id, result):
        route = self._unit_route_cache().get(stream_id)
        if not route or not route.get('pending'):
            return
        result = result or {'error': True}
        topology = self._hub_route(
            result, route.get('ingress_system'), route.get('time', route['start']))
        home = topology['home'] if topology else self._hub_net_id(result)
        ours = self._our_server_net_id()
        # This master is the home. Place the radio locally, including a busy slot.
        if home is not None and ours is not None and home == ours:
            self._remember_unit_home(
                int_id(route['dst']), route['start'], local=True, net_id=home,
                path=topology.get('path') if topology else None,
                topology_version=(
                    topology.get('topology_version') if topology else None),
                expires_at=topology.get('expires_at') if topology else None)
            self._commit_local_unit_route(route)
            if route.get('closed'):
                self._unit_route_cache().pop(stream_id, None)
            return
        if topology is not None and home != ours:
            next_hop = topology.get('next_hop')
            name = self._configured_unit_fleet().get(next_hop)
            if name:
                route['local'] = False
                self._remember_unit_home(
                    int_id(route['dst']), route['start'], net_id=home,
                    next_hop=next_hop, path=topology.get('path'),
                    topology_version=topology.get('topology_version'),
                    expires_at=topology.get('expires_at'))
                self._commit_global_unit_route(route, name, 'hub')
                if route.get('closed'):
                    self._unit_route_cache().pop(stream_id, None)
                return
        # No other home. A login on this master still gets the call.
        if route.get('local_system'):
            self._remember_unit_home(int_id(route['dst']), route['start'], local=True)
            self._commit_local_unit_route(route)
            if route.get('closed'):
                self._unit_route_cache().pop(stream_id, None)
            return
        if result.get('error'):
            self._drop_global_unit(
                route, 'subscriber map lookup failed for %s' % int_id(route['dst']))
            return
        if result.get('miss') or home is None:
            # 404 and a body with no home stay here. Do not flood those.
            self._remember_unit_home(int_id(route['dst']), route['start'], absent=True)
            self._drop_global_unit(
                route, 'subscriber %s is not on another master' % int_id(route['dst']))
            return
        self._drop_global_unit(
            route, 'invalid or unusable topology route for subscriber %s'
            % int_id(route['dst']))

    def _begin_global_unit_route(self, route, _dst_id, _slot, _bits, _data, dmrpkt,
                                 _stream_id, _peer_id, _rf_src, _dtype_vseq,
                                 pkt_time, terminal, hops=b'',
                                 source_server=b'\x00\x00\x00\x00',
                                 source_rptr=b'\x00\x00\x00\x00',
                                 ber=None, rssi=None):
        route['pending'] = True
        route['stream'] = _stream_id
        route['buffer'] = []
        self._remember_global_frame(route, self._unit_frame(
            _dst_id, _slot, _bits, _data, dmrpkt, _stream_id, _peer_id,
            _rf_src, _dtype_vseq, pkt_time, terminal, hops,
            source_server, source_rptr, ber, rssi))
        self._schedule_unit_hub_lookup(int_id(_dst_id), _stream_id)

    def _forward_unit_voice(self, _dst_id, _slot, _bits, _data, dmrpkt, _stream_id,
                            _peer_id, _rf_src, _frame_type, _dtype_vseq, pkt_time,
                            allow_global=True, origin_local=True,
                            ingress_system=None, hops=b'',
                            source_server=b'\x00\x00\x00\x00',
                            source_rptr=b'\x00\x00\x00\x00',
                            ber=None, rssi=None):
        """Deliver one subscriber private-call frame to the callee's slot.

        The target is resolved once per stream. Later frames reuse it. AMBE is
        forwarded unchanged; only the timeslot bit is rewritten. With a hub URL,
        the last transmission is learned once and reused until it is stale or
        the radio is heard on this master.
        """
        cache = self._unit_route_cache()
        terminal = (
            _frame_type == HBPF_DATA_SYNC and _dtype_vseq == HBPF_SLT_VTERM)
        terminal_key = (_stream_id, _rf_src, _dst_id)
        terminals = getattr(self, '_unit_voice_terminals', {})
        terminal_seen = terminals.get(terminal_key)
        if terminal_seen is not None:
            if pkt_time - terminal_seen < UNIT_TRANSIT_STREAM_HOLD:
                return
            terminals.pop(terminal_key, None)
        if not origin_local:
            transit_key = (_stream_id, _rf_src, _dst_id)
            previous = _UNIT_TRANSIT_STREAMS.get(transit_key)
            if (previous
                    and pkt_time - previous['at'] < UNIT_TRANSIT_STREAM_HOLD
                    and previous['ingress'] != ingress_system):
                logger.warning(
                    '(%s) UNIT transit loop dropped STREAM ID: %s ingress %s '
                    'first seen on %s', self._system, int_id(_stream_id),
                    ingress_system, previous['ingress'])
                return
            _UNIT_TRANSIT_STREAMS[transit_key] = {
                'ingress': ingress_system,
                'at': pkt_time,
            }
            if len(_UNIT_TRANSIT_STREAMS) > 2048:
                cutoff = pkt_time - UNIT_TRANSIT_STREAM_HOLD
                for key, value in list(_UNIT_TRANSIT_STREAMS.items()):
                    if value['at'] < cutoff:
                        _UNIT_TRANSIT_STREAMS.pop(key, None)
        route = cache.get(_stream_id)
        if route is not None and route.get('dst') != _dst_id:
            route = None
        if (route is not None and not origin_local
                and route.get('ingress_system')
                and route.get('ingress_system') != ingress_system):
            logger.warning(
                '(%s) UNIT transit loop dropped STREAM ID: %s ingress %s '
                'expected %s', self._system, int_id(_stream_id),
                ingress_system, route.get('ingress_system'))
            return
        inbound_via_reported = False
        if route is None:
            # A VTERM without an active route is stale. It must not become a
            # fresh caller hear or a second delivery after the route was closed.
            if terminal:
                return
            try_global = allow_global and self._unit_global_enabled()
            start_reported = False
            if origin_local:
                # Publish the caller's hear before any local or hub destination
                # resolution. Inbound/transit traffic must not create a local hear.
                self._report_unit_voice(
                    'START', _stream_id, _peer_id, _rf_src, _slot, _dst_id)
                start_reported = True
            # Transit frames follow the same evidence order as local calls.
            # A recent RF hear here wins. Otherwise the learned or hub home
            # decides, and a mere login on this master is only the fallback.
            # A subscriber ID logged in on two masters at once would otherwise
            # pull the call onto whichever one happens to sit mid-path. The
            # ingress link is never used as the next hop.
            url_set = (
                allow_global
                and bool(str((CONFIG.get('ALIASES') or {}).get(
                    'UNIT_SUB_MAP_URL') or '').strip()))
            radio = int_id(_dst_id)
            learned = self._fresh_unit_home(radio, pkt_time) if url_set else None
            heard = self._local_hear_time(_dst_id) if url_set else None
            heard_here = (
                heard is not None
                and pkt_time - heard < UNIT_HOME_HOLD
                and (learned is None or heard >= learned['at']))
            cached_net = None
            if url_set and heard_here:
                self._remember_unit_home(radio, heard, local=True)
                hold = False
            elif learned and not learned.get('absent') and (
                    learned.get('local') or learned.get('net_id') in (None, self._our_server_net_id())):
                hold = False
            elif learned and learned.get('net_id') not in (None, self._our_server_net_id()):
                cached_net = learned['net_id']
                hold = True
            elif learned and learned.get('absent'):
                hold = False
            else:
                hold = try_global and url_set
            route = self._open_unit_route(
                _dst_id, _slot, _stream_id, _peer_id, _rf_src, pkt_time,
                log_miss=not try_global and not (learned and learned.get('absent')),
                hold=hold)
            route['origin_local'] = origin_local
            route['start_reported'] = start_reported
            route['ingress_system'] = ingress_system
            route['time'] = pkt_time
            route['stream'] = _stream_id
            cache[_stream_id] = route
            if not origin_local:
                self._report_unit_via_frame(
                    route, 'RX', ingress_system,
                    self._unit_via_peer(ingress_system), _slot, pkt_time, False)
                inbound_via_reported = True
            if cached_net is not None:
                cached_hop = learned.get('next_hop') or cached_net
                name = self._configured_unit_fleet().get(cached_hop)
                if name and ingress_system and name == ingress_system:
                    # The cached hop points back where this came from. Let
                    # the hub decide; its ingress check handles it.
                    name = None
                if name:
                    route['pending'] = True
                    route['stream'] = _stream_id
                    route['buffer'] = []
                    route['local'] = False
                    self._remember_global_frame(route, self._unit_frame(
                        _dst_id, _slot, _bits, _data, dmrpkt, _stream_id, _peer_id,
                        _rf_src, _dtype_vseq, pkt_time, terminal, hops,
                        source_server, source_rptr, ber, rssi))
                    self._commit_global_unit_route(route, name, 'home')
                else:
                    cached_net = None
            elif learned and learned.get('absent') and not route.get('local'):
                self._drop_global_unit(
                    route, 'subscriber %s is not on another master' % radio)
            asked = (
                cached_net is not None
                or route.get('pending')
                or route.get('obp_target')
                or (learned and learned.get('absent') and not route.get('local'))
                or hold
                or (not route['send'] and not route.get('local') and try_global))
            if asked and not route.get('obp_target') and not route.get('closed') and cached_net is None:
                if not (learned and learned.get('absent') and not route.get('local')):
                    self._begin_global_unit_route(
                        route, _dst_id, _slot, _bits, _data, dmrpkt, _stream_id,
                        _peer_id, _rf_src, _dtype_vseq, pkt_time, terminal,
                        hops, source_server, source_rptr, ber, rssi)
            if route.get('closed'):
                cache.pop(_stream_id, None)
            if len(cache) > 128:
                for stale in list(cache):
                    if stale != _stream_id and len(cache) > 128:
                        cache.pop(stale, None)
            # The opening frame is already in the hub buffer. Do not send it twice.
            if asked or route.get('pending') or route.get('obp_target') or route.get('closed'):
                return
        if not origin_local and not inbound_via_reported:
            self._report_unit_via_frame(
                route, 'RX', ingress_system,
                self._unit_via_peer(ingress_system), _slot, pkt_time, terminal)
        if route.get('pending'):
            self._remember_global_frame(route, self._unit_frame(
                _dst_id, _slot, _bits, _data, dmrpkt, _stream_id, _peer_id,
                _rf_src, _dtype_vseq, pkt_time, terminal, hops,
                source_server, source_rptr, ber, rssi))
            return
        if route.get('obp_target'):
            frame = self._unit_frame(
                _dst_id, _slot, _bits, _data, dmrpkt, _stream_id, _peer_id,
                _rf_src, _dtype_vseq, pkt_time, terminal, hops,
                source_server, source_rptr, ber, rssi)
            if not self._send_unit_obp_frame(route, frame):
                self._remember_global_frame(route, frame)
                self._retry_global_unit_route(route, 'next hop became unhealthy')
                return
            if terminal:
                route['end_time'] = pkt_time
                self._finish_unit_obp(route)
                cache.pop(_stream_id, None)
            return
        if route.get('send'):
            self._send_resolved_unit_voice(
                route, _slot, _bits, _data, dmrpkt, _stream_id, _dst_id,
                _rf_src, _dtype_vseq, pkt_time, terminal)
        if terminal and route.get('send'):
            duration = pkt_time - route['start']
            logger.info(
                '(%s) *UNIT CALL END*   STREAM ID: %s SUB: %s (%s) PEER: %s (%s) '
                'DST %s (%s), TS %s -> %s TS%s, Duration: %.2f',
                self._system, int_id(_stream_id),
                self._id_alias(route['src'], 'subscriber_ids'), int_id(route['src']),
                self._id_alias(route['peer'], 'peer_ids'), int_id(route['peer']),
                self._id_alias(_dst_id, 'subscriber_ids'), int_id(_dst_id),
                route['rx_slot'], route['system'], route['slot'], duration)
            if route.get('origin_local'):
                self._report_unit_voice(
                    'END', _stream_id, route['peer'], route['src'],
                    route['rx_slot'], _dst_id, duration)
        if terminal:
            self._remember_unit_terminal(route, pkt_time)
            cache.pop(_stream_id, None)

    def _parrot_monitor_state(self):
        state = getattr(self, '_parrot_monitor', None)
        if state is None:
            state = {
                'current': None,
                'start': 0,
                'ended': True,
                'echo_to': None,
            }
            self._parrot_monitor = state
        return state

    def _parrot_report(self):
        """Monitor socket for parrot events. Audio still forwards when this is None."""
        if not CONFIG.get('REPORTS', {}).get('REPORT'):
            return None
        parrot_cfg = CONFIG.get('SYSTEMS', {}).get('PARROT') or {}
        if not parrot_cfg.get('ENABLED'):
            return None
        if 'PARROT' not in systems:
            return None
        parrot = systems.get('PARROT')
        report = getattr(parrot, '_report', None) if parrot is not None else None
        if report is None:
            report = getattr(self, '_report', None)
        if report is None or not hasattr(report, 'send_bridgeEvent'):
            return None
        return report

    def _parrot_monitor_open(self, stream_id, pkt_time, terminal=False):
        state = self._parrot_monitor_state()
        current = state.get('current')
        if current == stream_id:
            return False
        if current is not None and not state.get('ended') and terminal:
            return False
        state['current'] = stream_id
        state['start'] = pkt_time
        state['ended'] = False
        state['echo_to'] = None
        return True

    def _parrot_monitor_close(self, stream_id, pkt_time):
        state = self._parrot_monitor_state()
        if state.get('current') != stream_id or state.get('ended'):
            return None
        state['ended'] = True
        return max(0.0, float(pkt_time) - float(state.get('start', pkt_time)))

    def _report_parrot_unit(self, kind, trx, system, stream_id, peer_id, rf_src,
                            slot, dst_id, duration=None):
        report = self._parrot_report()
        if report is None or peer_id is None:
            return
        report.send_bridgeEvent(unit_voice_event(
            kind, trx, system, int_id(stream_id), int_id(peer_id),
            int_id(rf_src), slot, int_id(dst_id), duration))

    def _report_parrot_group_leg(self, stream_id, peer_id, rf_src, rssi,
                                 frame_type, dtype_vseq, pkt_time):
        report = self._parrot_report()
        if report is None:
            return
        terminal = (
            frame_type == HBPF_DATA_SYNC and dtype_vseq == HBPF_SLT_VTERM)
        if self._parrot_monitor_open(stream_id, pkt_time, terminal=terminal):
            report.send_bridgeEvent(group_voice_event(
                'START', 'TX', 'PARROT', int_id(stream_id), int_id(peer_id),
                int_id(rf_src), 2, PARROT_TG, rssi))
        if terminal:
            duration = self._parrot_monitor_close(stream_id, pkt_time)
            if duration is None:
                return
            report.send_bridgeEvent(
                'GROUP VOICE,END,TX,PARROT,{},{},{},{},{},{:.2f}'.format(
                    int_id(stream_id), int_id(peer_id), int_id(rf_src),
                    2, PARROT_TG, duration).encode('utf-8', 'ignore'))

    def _report_parrot_private_inbound(self, stream_id, peer_id, rf_src, dst_id,
                                       slot, frame_type, dtype_vseq, pkt_time):
        if self._parrot_report() is None:
            return
        terminal = (
            frame_type == HBPF_DATA_SYNC and dtype_vseq == HBPF_SLT_VTERM)
        if self._parrot_monitor_open(stream_id, pkt_time, terminal=terminal):
            self._report_parrot_unit(
                'START', 'RX', self._system, stream_id, peer_id, rf_src,
                slot, dst_id)
            self._report_parrot_unit(
                'TO START', 'TX', 'PARROT', stream_id, peer_id, rf_src,
                2, dst_id)
        if terminal:
            duration = self._parrot_monitor_close(stream_id, pkt_time)
            if duration is None:
                return
            self._report_parrot_unit(
                'END', 'RX', self._system, stream_id, peer_id, rf_src,
                slot, dst_id, duration)
            self._report_parrot_unit(
                'TO END', 'TX', 'PARROT', stream_id, peer_id, rf_src,
                2, dst_id, duration)

    def _report_parrot_private_echo(self, stream_id, peer_id, rf_src, dst_id,
                                    slot, frame_type, dtype_vseq, pkt_time,
                                    delivered):
        if self._parrot_report() is None:
            return
        terminal = (
            frame_type == HBPF_DATA_SYNC and dtype_vseq == HBPF_SLT_VTERM)
        state = self._parrot_monitor_state()
        if self._parrot_monitor_open(stream_id, pkt_time, terminal=terminal):
            self._report_parrot_unit(
                'START', 'RX', 'PARROT', stream_id, peer_id, rf_src,
                slot, dst_id)
            if delivered:
                d_system, d_slot, d_peer = delivered
                state['echo_to'] = delivered
                self._report_parrot_unit(
                    'TO START', 'TX', d_system, stream_id, d_peer, rf_src,
                    d_slot, dst_id)
        elif (delivered and state.get('current') == stream_id
                and not state.get('ended') and not state.get('echo_to')):
            d_system, d_slot, d_peer = delivered
            state['echo_to'] = delivered
            self._report_parrot_unit(
                'TO START', 'TX', d_system, stream_id, d_peer, rf_src,
                d_slot, dst_id)
        if terminal:
            duration = self._parrot_monitor_close(stream_id, pkt_time)
            if duration is None:
                return
            self._report_parrot_unit(
                'END', 'RX', 'PARROT', stream_id, peer_id, rf_src,
                slot, dst_id, duration)
            echo_to = state.get('echo_to') or delivered
            if echo_to:
                d_system, d_slot, d_peer = echo_to
                self._report_parrot_unit(
                    'TO END', 'TX', d_system, stream_id, d_peer, rf_src,
                    d_slot, dst_id, duration)

    def _forward_parrot_unit_voice(self, _dst_id, _slot, _bits, _data, dmrpkt):
        """Send one voice frame to the PARROT playback peer (group or private 9990).

        This does not go through bridge hangtime. A private echo leaves the
        PARROT slot showing the caller's radio ID, and that hangtime was
        dropping the next group call before playback ever saw it.
        """
        if 'PARROT' not in systems or not CONFIG['SYSTEMS'].get('PARROT', {}).get('ENABLED'):
            logger.warning('(%s) Parrot private call but PARROT system is not enabled', self._system)
            return
        _target_slot = 2
        _send_bits = _bits ^ (1 << 7) if _slot != _target_slot else _bits
        _tmp_data = b''.join([
            _data[:15], _send_bits.to_bytes(1, 'big'), _data[16:20], dmrpkt,
        ])
        systems['PARROT'].send_system(_tmp_data)
        logger.debug('(%s) Parrot unit voice forwarded to PARROT DST %s',
                     self._system, int_id(_dst_id))

    def sendDataToOBP(self,_target,_data,dmrpkt,pkt_time,_stream_id,_dst_id,_peer_id,_rf_src,_bits,_slot,_hops = b'',_ber = b'\x00', _rssi = b'\x00',_source_server = b'\x00\x00\x00\x00', _source_rptr = b'\x00\x00\x00\x00', _voice=False):
 #       _sysIgnore = sysIgnore
        _source_server = self._CONFIG['GLOBAL']['SERVER_ID']
        _source_rptr = _peer_id
        _int_dst_id = int_id(_dst_id)
        _target_status = systems[_target].STATUS
        _target_system = self._CONFIG['SYSTEMS'][_target]
        
        #We want to ignore this system and TS combination if it's called again for this packet
#        _sysIgnore.append((_target,_target['TS']))
        
        #If target has missed 6 (in 1 min) of keepalives, don't send
        if _target_system['ENHANCED_OBP'] and '_bcka' in _target_system and _target_system['_bcka'] < pkt_time - 60:
            return
        
        if (_stream_id not in _target_status):
            # This is a new call stream on the target
            _target_status[_stream_id] = {
                'START':     pkt_time,
                'CONTENTION':False,
                'RFS':       _rf_src,
                'TGID':      _dst_id,
                'RX_PEER':   _peer_id,
                # Match group OBP stub counters — inbound may see this first
                'packets': 0,
                'loss': 0,
                'crcs': set(),
                'lastSeq': False,
                'lastData': False,
            }
        remember_stream_origin(_target_status[_stream_id], _source_server)
            
        mark_originated_obp_stub(_target_status[_stream_id], perf_counter())
        # Record the time of this packet so we can later identify a stale stream
        _target_status[_stream_id]['LAST'] = pkt_time
        # Clear the TS bit -- all OpenBridge streams are effectively on TS1
        #_tmp_bits = _bits & ~(1 << 7)
        #rewrite slot if required
        if _slot == 2:
            _tmp_bits = _bits ^ 1 << 7
        else: 
            _tmp_bits = _bits 
        #Assemble transmit HBP packet header
        _tmp_data = b''.join([_data[:15], _tmp_bits.to_bytes(1, 'big'), _data[16:20]])
        _tmp_data = b''.join([_tmp_data, dmrpkt])
        systems[_target].send_system(_tmp_data,b'',_ber,_rssi,_source_server,_source_rptr)
        if _voice:
            logger.debug('(%s) UNIT voice bridged to OBP System: %s DST_ID: %s', self._system, _target, _int_dst_id)
            return
        logger.debug('(%s) UNIT Data Bridged to OBP System: %s DST_ID: %s', self._system, _target,_int_dst_id)
        if CONFIG['REPORTS']['REPORT']:
            systems[system]._report.send_bridgeEvent('UNIT DATA,DATA,TX,{},{},{},{},{},{}'.format(_target, int_id(_stream_id), int_id(_peer_id), int_id(_rf_src), 1, _int_dst_id).encode(encoding='utf-8', errors='ignore'))
    

    def dmrd_received(self, _peer_id, _rf_src, _dst_id, _seq, _slot, _call_type, _frame_type, _dtype_vseq, _stream_id, _data):
        pkt_time = time()
        _control_dropped = _control_stream_is_dropped(
            self._system, _peer_id, _stream_id, slot=_slot, now=pkt_time,
            frame_type=_frame_type, dtype_vseq=_dtype_vseq)
        if _control_dropped:
            if (_frame_type == HBPF_DATA_SYNC
                    and _dtype_vseq == HBPF_SLT_VTERM):
                release_dropped_stream(
                    self._system, _stream_id, slot=_slot)
            logger.debug(
                '(%s) Dropping operator-blocked stream %s from peer %s',
                self._system, int_id(_stream_id), int_id(_peer_id))
            return
        if (_frame_type == HBPF_DATA_SYNC
                and _dtype_vseq == HBPF_SLT_VTERM):
            release_dropped_stream(
                self._system, _stream_id, slot=_slot)
        dmrpkt = _data[20:53]
        
        _ber = _data[53:54]
        _rssi = _data[54:55]
        
        _bits = _data[15]
        
        _source_server = self._CONFIG['GLOBAL']['SERVER_ID']
        
        _source_rptr = _peer_id
        
        #_pkt_crc = Crc32.calc(_data[4:53])
        #_pkt_crc = hash(_data).digest()
        
        _nine = bytes_3(9)
        
        _lang = CONFIG['SYSTEMS'][self._system]['ANNOUNCEMENT_LANGUAGE']
        
        _int_dst_id = int_id(_dst_id)

        # Assume this is not a data call. We use this to prevent SMS/GPS data from triggering a reflector.
        _data_call = False
        _voice_call = False
        
        # Add system to SUB_MAP - initialize with current TG as None (will be updated for group calls)
        # New format: SUB_MAP[subscriber] = (system, ts, tg, timestamp, peer_id)
        # Keep existing TG if subscriber already in map, else set to None
        _existing_tg = None
        if _rf_src in SUB_MAP:
            try:
                if len(SUB_MAP[_rf_src]) == 5:
                    _existing_tg = SUB_MAP[_rf_src][2]  # Keep existing sticky TG
                elif len(SUB_MAP[_rf_src]) == 4:
                    _existing_tg = SUB_MAP[_rf_src][2]  # Keep existing sticky TG (old format)
                elif len(SUB_MAP[_rf_src]) == 3:
                    _existing_tg = None  # Old format, no TG
            except (TypeError, IndexError):
                _existing_tg = None
        # Service destinations are control operations, not subscriber routing
        # destinations. In particular, a group-call 4000 must not overwrite the
        # parked TG before the disconnect path clears it.
        if not is_dial_service_code(_int_dst_id):
            SUB_MAP[_rf_src] = (
                self._system, _slot, _existing_tg, pkt_time, _peer_id)
        
        def resetallStarMode():
            self.STATUS[_slot]['_allStarMode'] = False
            logger.info('(%s) Reset all star mode -> dial mode',self._system)
        
        #Rewrite GPS Data comming in as a group call to a unit call
        #if (_call_type == 'group' or _call_type == 'vcsbk') and _int_dst_id == 900999:
            #_bits = header(_slot,'unit',_bits)
            #logger.info('(%s) Type Rewrite - GPS data from ID: %s,  on TG 900999 rewritten to unit call to ID 900999 : bits %s',self._system,int_id(_rf_src),_bits)
            #_call_type == 'unit'
       
        #Rewrite incoming loro request to group call
        #if _call_type == 'unit' and _int_dst_id == 9990:
            #_bits = header(_slot,'group',_bits)
            #logger.info('(%s) Type Rewrite - Echo data from ID: %s,  on PC 9990 rewritten to group call to TG 9990',self._system,int_id(_rf_src))
            #_call_type == 'group'
       
       
        if (_call_type == 'unit'
                and _frame_type == HBPF_DATA_SYNC
                and (_dtype_vseq in (6, 7, 8)
                     or (_stream_id != self.STATUS[_slot]['RX_STREAM_ID']
                         and _dtype_vseq == 3))):
            _data_call = True
            
            self.STATUS[_slot]['packets'] = 0
            self.STATUS[_slot]['crcs'] = set()
            
            if _dtype_vseq == 3:
                logger.info('(%s) *UNIT CSBK* STREAM ID: %s SUB: %s (%s) PEER: %s (%s) DST_ID %s (%s), TS %s', \
                        self._system, int_id(_stream_id), get_alias(_rf_src, subscriber_ids), int_id(_rf_src), get_alias(_peer_id, peer_ids), int_id(_peer_id), get_alias(_dst_id, talkgroup_ids), int_id(_dst_id), _slot)
                if CONFIG['REPORTS']['REPORT']:
                        self._report.send_bridgeEvent('UNIT CSBK,DATA,RX,{},{},{},{},{},{}'.format(self._system, int_id(_stream_id), int_id(_peer_id), int_id(_rf_src), _slot, int_id(_dst_id)).encode(encoding='utf-8', errors='ignore'))
            elif _dtype_vseq == 6:
                logger.info('(%s) *UNIT DATA HEADER* STREAM ID: %s SUB: %s (%s) PEER: %s (%s) DST_ID %s (%s), TS %s', \
                        self._system, int_id(_stream_id), get_alias(_rf_src, subscriber_ids), int_id(_rf_src), get_alias(_peer_id, peer_ids), int_id(_peer_id), get_alias(_dst_id, talkgroup_ids), int_id(_dst_id), _slot)
                if CONFIG['REPORTS']['REPORT']:
                        self._report.send_bridgeEvent('UNIT DATA HEADER,DATA,RX,{},{},{},{},{},{}'.format(self._system, int_id(_stream_id), int_id(_peer_id), int_id(_rf_src), _slot, int_id(_dst_id)).encode(encoding='utf-8', errors='ignore'))
            elif _dtype_vseq == 7:
                    logger.info('(%s) *UNIT VCSBK 1/2 DATA BLOCK * STREAM ID: %s SUB: %s (%s) PEER: %s (%s) TGID %s (%s), TS %s', \
                            self._system, int_id(_stream_id), get_alias(_rf_src, subscriber_ids), int_id(_rf_src), get_alias(_peer_id, peer_ids), int_id(_peer_id), get_alias(_dst_id, talkgroup_ids), int_id(_dst_id), _slot)
                    if CONFIG['REPORTS']['REPORT']:
                        self._report.send_bridgeEvent('UNIT VCSBK 1/2 DATA BLOCK,DATA,RX,{},{},{},{},{},{}'.format(self._system, int_id(_stream_id), int_id(_peer_id), int_id(_rf_src), _slot, int_id(_dst_id)).encode(encoding='utf-8', errors='ignore'))
            elif _dtype_vseq == 8:
                    logger.info('(%s) *UNIT VCSBK 3/4 DATA BLOCK * STREAM ID: %s SUB: %s (%s) PEER: %s (%s) TGID %s (%s), TS %s', \
                            self._system, int_id(_stream_id), get_alias(_rf_src, subscriber_ids), int_id(_rf_src), get_alias(_peer_id, peer_ids), int_id(_peer_id), get_alias(_dst_id, talkgroup_ids), int_id(_dst_id), _slot)
                    if CONFIG['REPORTS']['REPORT']:
                        self._report.send_bridgeEvent('UNIT VCSBK 3/4 DATA BLOCK,DATA,RX,{},{},{},{},{},{}'.format(self._system, int_id(_stream_id), int_id(_peer_id), int_id(_rf_src), _slot, int_id(_dst_id)).encode(encoding='utf-8', errors='ignore'))
            else:
                    logger.info('(%s) *UNKNOW TYPE* STREAM ID: %s SUB: %s (%s) PEER: %s (%s) TGID %s (%s), TS %s', \
                            self._system, int_id(_stream_id), get_alias(_rf_src, subscriber_ids), int_id(_rf_src), get_alias(_peer_id, peer_ids), int_id(_peer_id), get_alias(_dst_id, talkgroup_ids), int_id(_dst_id), _slot)
            
            
            #Send all data to DATA-GATEWAY if enabled and valid
            if CONFIG['GLOBAL']['DATA_GATEWAY'] and 'DATA-GATEWAY' in CONFIG['SYSTEMS'] and CONFIG['SYSTEMS']['DATA-GATEWAY']['MODE'] == 'OPENBRIDGE' and CONFIG['SYSTEMS']['DATA-GATEWAY']['ENABLED']:
                logger.debug('(%s) DATA packet sent to DATA-GATEWAY',self._system)
                self.sendDataToOBP('DATA-GATEWAY',_data,dmrpkt,pkt_time,_stream_id,_dst_id,_peer_id,_rf_src,_bits,_slot,_source_rptr)
                
            #Send to all openbridges 
            # sysIgnore = []
            for system in systems:
                if system  == self._system:
                    continue
                if system == 'DATA-GATEWAY':
                    continue
                #We only want to send data calls to individual IDs via FreeBridge (not OpenBridge)
                if CONFIG['SYSTEMS'][system]['MODE'] == 'OPENBRIDGE' and CONFIG['SYSTEMS'][system]['VER'] > 1 and (_int_dst_id >= 1000000):
                    self.sendDataToOBP(system,_data,dmrpkt,pkt_time,_stream_id,_dst_id,_peer_id,_rf_src,_bits,_slot,_source_rptr)
                    
            #If destination ID is in the Subscriber Map
            if _dst_id in SUB_MAP:
                # BACKWARDS COMPATIBILITY: Handle 3, 4, and 5-element formats
                try:
                    if len(SUB_MAP[_dst_id]) == 5:
                        (_d_system, _d_slot, _d_tg, _d_time, _d_peer_id) = SUB_MAP[_dst_id]
                    elif len(SUB_MAP[_dst_id]) == 4:
                        (_d_system, _d_slot, _d_tg, _d_time) = SUB_MAP[_dst_id]
                    else:  # Old 3-element format
                        (_d_system, _d_slot, _d_time) = SUB_MAP[_dst_id]
                except (TypeError, ValueError):
                    logger.warning('(%s) Invalid SUB_MAP entry for destination %s', self._system, int_id(_dst_id))
                else:
                    _dst_slot  = systems[_d_system].STATUS[_d_slot]
                    logger.info('(%s) SUB_MAP matched, System: %s Slot: %s, Time: %s',self._system, _d_system,_d_slot,_d_time)
                    #If slot is idle for RX and TX
                    if (_dst_slot['RX_TYPE'] == HBPF_SLT_VTERM) and (_dst_slot['TX_TYPE'] == HBPF_SLT_VTERM) and (time() - _dst_slot['TX_TIME'] > CONFIG['SYSTEMS'][_d_system]['GROUP_HANGTIME']):                
                    #rewrite slot if required
                        if _slot != _d_slot:
                            _tmp_bits = _bits ^ 1 << 7
                        else: 
                            _tmp_bits = _bits                        
                        self.sendDataToHBP(_d_system,_d_slot,_dst_id,_tmp_bits,_data,dmrpkt,_rf_src,_stream_id,_peer_id)
                            
                    else:
                        logger.debug('(%s) UNIT Data not bridged to HBP on slot 1 - target busy: %s DST_ID: %s',self._system,_d_system,_int_dst_id)
            
            elif _int_dst_id == 900999:
                    if 'D-APRS' in systems and CONFIG['SYSTEMS']['D-APRS']['MODE'] == 'MASTER':
                        _d_system = 'D-APRS'
                        _d_slot = _slot
                        _dst_slot  = systems['D-APRS'].STATUS[_slot]
                        logger.info('(%s) D-APRS ID matched, System: %s Slot: %s',self._system, _d_system,_slot)
                        #If slot is idle for RX and TX
                        if (_dst_slot['RX_TYPE'] == HBPF_SLT_VTERM) and (_dst_slot['TX_TYPE'] == HBPF_SLT_VTERM) and (time() - _dst_slot['TX_TIME'] > CONFIG['SYSTEMS'][_d_system]['GROUP_HANGTIME']):
                            #We will allow the system to use both slots
                            _tmp_bits = _bits
                            self.sendDataToHBP(_d_system,_d_slot,_dst_id,_tmp_bits,_data,dmrpkt,_rf_src,_stream_id,_peer_id)
                                
                        else:
                            logger.debug('(%s) UNIT Data not bridged to HBP on slot %s - target busy: %s DST_ID: %s',self._system,_d_slot,_d_system,_int_dst_id)
      
            else:                
                #If destination ID is logged in as a hotspot or IPSC repeater
                for _d_system in systems:
                    if not is_routing_master(CONFIG['SYSTEMS'][_d_system]['MODE']):
                        continue
                    for _to_peer in CONFIG['SYSTEMS'][_d_system]['PEERS']:
                            _int_to_peer = int_id(_to_peer)
                            if (str(_int_to_peer)[:7] == str(_int_dst_id)[:7]):
                                #(_d_system,_d_slot,_d_time) = SUB_MAP[_dst_id]
                                _d_slot = 2
                                _dst_slot  = systems[_d_system].STATUS[_d_slot]
                                logger.info('(%s) User Peer Hotspot ID matched, System: %s Slot: %s',self._system, _d_system,_d_slot)
                                #If slot is idle for RX and TX
                                if (_dst_slot['RX_TYPE'] == HBPF_SLT_VTERM) and (_dst_slot['TX_TYPE'] == HBPF_SLT_VTERM) and (time() - _dst_slot['TX_TIME'] > CONFIG['SYSTEMS'][_d_system]['GROUP_HANGTIME']):
                                #Always use slot2 for hotspots - many of them are simplex and this 
                                #is the convention 
                                    #rewrite slot if required (slot 2 is used on hotspots)
                                    if _slot != 2:
                                        _tmp_bits = _bits ^ 1 << 7
                                    else: 
                                        _tmp_bits = _bits
                                    self.sendDataToHBP(_d_system,_d_slot,_dst_id,_tmp_bits,_data,dmrpkt,_rf_src,_stream_id,_peer_id)
                                    
                                else:
                                    logger.debug('(%s) UNIT Data not bridged to HBP on slot %s - target busy: %s DST_ID: %s',self._system,_d_slot,_d_system,_int_dst_id)

        if ((_call_type == 'group' or _call_type == 'vcsbk')
                and _frame_type == HBPF_DATA_SYNC
                and (_dtype_vseq in (6, 7, 8)
                     or (_stream_id != self.STATUS[_slot]['RX_STREAM_ID']
                         and _dtype_vseq == 3))):
            _data_call = True
            if _dtype_vseq == 3:
                logger.info(
                    '(%s) *GROUP CSBK* STREAM ID: %s SUB: %s (%s) PEER: %s (%s) TGID %s (%s), TS %s',
                    self._system, int_id(_stream_id),
                    get_alias(_rf_src, subscriber_ids), int_id(_rf_src),
                    get_alias(_peer_id, peer_ids), int_id(_peer_id),
                    get_alias(_dst_id, talkgroup_ids), int_id(_dst_id), _slot)
            elif _dtype_vseq == 6:
                logger.info(
                    '(%s) *GROUP DATA HEADER* STREAM ID: %s SUB: %s (%s) PEER: %s (%s) TGID %s (%s), TS %s',
                    self._system, int_id(_stream_id),
                    get_alias(_rf_src, subscriber_ids), int_id(_rf_src),
                    get_alias(_peer_id, peer_ids), int_id(_peer_id),
                    get_alias(_dst_id, talkgroup_ids), int_id(_dst_id), _slot)
            elif _dtype_vseq == 7:
                logger.info(
                    '(%s) *GROUP 1/2 DATA BLOCK* STREAM ID: %s SUB: %s (%s) PEER: %s (%s) TGID %s (%s), TS %s',
                    self._system, int_id(_stream_id),
                    get_alias(_rf_src, subscriber_ids), int_id(_rf_src),
                    get_alias(_peer_id, peer_ids), int_id(_peer_id),
                    get_alias(_dst_id, talkgroup_ids), int_id(_dst_id), _slot)
            elif _dtype_vseq == 8:
                logger.info(
                    '(%s) *GROUP 3/4 DATA BLOCK* STREAM ID: %s SUB: %s (%s) PEER: %s (%s) TGID %s (%s), TS %s',
                    self._system, int_id(_stream_id),
                    get_alias(_rf_src, subscriber_ids), int_id(_rf_src),
                    get_alias(_peer_id, peer_ids), int_id(_peer_id),
                    get_alias(_dst_id, talkgroup_ids), int_id(_dst_id), _slot)
            self._forward_group_data(
                _dst_id, _slot, _bits, _data, dmrpkt, _rf_src, _stream_id,
                _peer_id, pkt_time)
                                
        #Handle AMI private calls
        if _call_type == 'unit' and not _data_call and self.STATUS[_slot]['_allStarMode'] and CONFIG['ALLSTAR']['ENABLED']:
            if (_stream_id != self.STATUS[_slot]['RX_STREAM_ID']):
                 logger.info('(%s) AMI: Private call from %s to %s',self._system, int_id(_rf_src), _int_dst_id)
                
                    
            if (_frame_type == HBPF_DATA_SYNC) and (_dtype_vseq == HBPF_SLT_VTERM) and (self.STATUS[_slot]['RX_TYPE'] != HBPF_SLT_VTERM):
                
                if _int_dst_id == 4000:
                    logger.info('(%s) AMI: Private call from %s to %s (Disconnect)',self._system, int_id(_rf_src), _int_dst_id)
                    AMIOBJ.send_command('ilink 6 0')                    
                elif _int_dst_id == 5000:
                    logger.info('(%s) AMI: Private call from %s to %s (Status)',self._system, int_id(_rf_src), _int_dst_id)
                    AMIOBJ.send_command('ilink 5 0')                    
                else:
                    logger.info('(%s) AMI: Private call from %s to %s (Link)',self._system, int_id(_rf_src), _int_dst_id)
                    AMIOBJ.send_command('ilink 6 0')
                    AMIOBJ.send_command('ilink 3 ' + str(_int_dst_id))
                
            # Mark status variables for use later
            self.STATUS[_slot]['RX_PEER']      = _peer_id
            self.STATUS[_slot]['RX_SEQ']       = _seq
            self.STATUS[_slot]['RX_RFS']       = _rf_src
            self.STATUS[_slot]['RX_TYPE']      = hbp_slot_type(_frame_type, _dtype_vseq)
            self.STATUS[_slot]['RX_TGID']      = _dst_id
            self.STATUS[_slot]['RX_TIME']      = pkt_time
            self.STATUS[_slot]['RX_STREAM_ID'] = _stream_id
            self.STATUS[_slot]['VOICE_STREAM'] = _voice_call
            
            self.STATUS[_slot]['packets'] = self.STATUS[_slot]['packets'] +1 
            
                
        
        #Handle  private voice calls (for reflectors and parrot)
        elif _call_type == 'unit' and not _data_call:
            # Handle disconnect independently of reflector/AllStar mode. Some
            # radios send PC 4000 while AllStar mode is active; it must still
            # clear every UA/sticky state owned by this hotspot.
            if (_int_dst_id == 4000
                    and (_stream_id != self.STATUS[_slot]['RX_STREAM_ID']
                         or (_frame_type == HBPF_DATA_SYNC
                             and _dtype_vseq == HBPF_SLT_VHEAD
                             and self.STATUS[_slot]['RX_TYPE']
                             == HBPF_SLT_VTERM))):
                disconnect_dial_reflectors(self._system)
                clear_subscriber_on_disconnect(
                    self._system, _rf_src, _peer_id)
            if self._system == 'PARROT':
                _parrot_delivered = self._relay_unit_voice_packet(
                    _dst_id, _slot, _bits, _data, dmrpkt, _peer_id)
                self._report_parrot_private_echo(
                    _stream_id, _peer_id, _rf_src, _dst_id, _slot,
                    _frame_type, _dtype_vseq, pkt_time, _parrot_delivered)
                self.STATUS[_slot]['RX_PEER']      = _peer_id
                self.STATUS[_slot]['RX_SEQ']       = _seq
                self.STATUS[_slot]['RX_RFS']       = _rf_src
                self.STATUS[_slot]['RX_TYPE']      = hbp_slot_type(_frame_type, _dtype_vseq)
                self.STATUS[_slot]['RX_TGID']      = _dst_id
                self.STATUS[_slot]['RX_TIME']      = pkt_time
                self.STATUS[_slot]['RX_STREAM_ID'] = _stream_id
                self.STATUS[_slot]['VOICE_STREAM'] = _voice_call
                self.STATUS[_slot]['packets'] = self.STATUS[_slot]['packets'] + 1

            elif is_parrot_talkgroup(_int_dst_id):
                if (_stream_id != self.STATUS[_slot]['RX_STREAM_ID']):
                    self.STATUS[_slot]['packets'] = 0
                    self.STATUS[_slot]['crcs'] = set()
                    logger.info('(%s) Parrot: Private call from %s to %s',
                                self._system, int_id(_rf_src), _int_dst_id)
                self._forward_parrot_unit_voice(_dst_id, _slot, _bits, _data, dmrpkt)
                self._report_parrot_private_inbound(
                    _stream_id, _peer_id, _rf_src, _dst_id, _slot,
                    _frame_type, _dtype_vseq, pkt_time)
                self.STATUS[_slot]['RX_PEER']      = _peer_id
                self.STATUS[_slot]['RX_SEQ']       = _seq
                self.STATUS[_slot]['RX_RFS']       = _rf_src
                self.STATUS[_slot]['RX_TYPE']      = hbp_slot_type(_frame_type, _dtype_vseq)
                self.STATUS[_slot]['RX_TGID']      = _dst_id
                self.STATUS[_slot]['RX_TIME']      = pkt_time
                self.STATUS[_slot]['RX_STREAM_ID'] = _stream_id
                self.STATUS[_slot]['VOICE_STREAM'] = _voice_call
                self.STATUS[_slot]['packets'] = self.STATUS[_slot]['packets'] + 1

            elif is_subscriber_unit_destination(_int_dst_id):
                # Another radio. Do not create, tear down, or announce a reflector.
                if _stream_id != self.STATUS[_slot]['RX_STREAM_ID']:
                    self.STATUS[_slot]['packets'] = 0
                    self.STATUS[_slot]['crcs'] = set()
                self._forward_unit_voice(
                    _dst_id, _slot, _bits, _data, dmrpkt, _stream_id, _peer_id,
                    _rf_src, _frame_type, _dtype_vseq, pkt_time)

            elif not self.STATUS[_slot]['_allStarMode']:
                if (_stream_id != self.STATUS[_slot]['RX_STREAM_ID']):
                
                    self.STATUS[_slot]['packets'] = 0
                    self.STATUS[_slot]['crcs'] = set()
                
                    self.STATUS[_slot]['_stopTgAnnounce'] = False
                    self.STATUS[_slot]['_reflect_announced'] = None
                    self._cancel_reflector_timers(_slot)
                
                    logger.info('(%s) Reflector: Private call from %s to %s',self._system, int_id(_rf_src), _int_dst_id)
                    if _int_dst_id >= 5 and _int_dst_id != 8  and _int_dst_id != 9 and _int_dst_id <= 999999:
                        _bridgename = ''.join(['#',str(_int_dst_id)])
                        if _bridgename not in BRIDGES and not (_int_dst_id >= 4000 and _int_dst_id <= 5000) and not (_int_dst_id >=9991 and _int_dst_id <= 9999):
                                logger.info('(%s) [A] Reflector for TG %s does not exist. Creating as User Activated. Timeout: %s',self._system, _int_dst_id,CONFIG['SYSTEMS'][self._system]['DEFAULT_UA_TIMER'])
                                make_single_reflector(_dst_id,CONFIG['SYSTEMS'][self._system]['DEFAULT_UA_TIMER'],self._system)
                    
                    if (_int_dst_id > 5 and _int_dst_id != 9 and not is_dial_service_code(_int_dst_id)
                            and not (_int_dst_id >=9991 and _int_dst_id <= 9999)):
                        for _bridge in BRIDGES:
                            if _bridge[0:1] != '#':
                                continue
                            for _system in BRIDGES[_bridge]:
                                _dehash_bridge = _bridge[1:]
                                if _system['SYSTEM'] == self._system:
                                    # TGID matches a rule source, reset its timer
                                    if (bridge_transmission_matches_rule(
                                            _bridge, _int_dst_id, _dst_id, _slot, _system)
                                            and reflector_timer_reset_allowed(
                                                _bridge, _system, _rf_src, _peer_id)
                                            and ((_system['TO_TYPE'] == 'ON' and (_system['ACTIVE'] == True))
                                                 or (_system['TO_TYPE'] == 'OFF' and _system['ACTIVE'] == False))):
                                        _system['TIMER'] = pkt_time + _system['TIMEOUT']
                                        logger.info('(%s) [B] Transmission match for Reflector: %s. Reset timeout to %s', self._system, _bridge, _system['TIMER'])
                            
                                # TGID matches an ACTIVATION trigger
                                if (not is_dial_service_code(_int_dst_id)
                                        and _int_dst_id == int(_dehash_bridge) and _system['SYSTEM'] == self._system and  _slot == _system['TS']):
                                    _system['TIMER'] = pkt_time + _system['TIMEOUT']
                                    remember_peer_reflector(
                                        self._system, _peer_id, _slot,
                                        _int_dst_id,
                                        expires_at=_system['TIMER'])
                                    set_reflector_link_owner(
                                        _system, _rf_src, _peer_id)
                                    # Set the matching rule as ACTIVE
                                    if _system['ACTIVE'] == False:
                                        _system['ACTIVE'] = True
                                        logger.info('(%s) [C] Reflector: %s, connection changed to state: %s', self._system, _bridge, _system['ACTIVE'])
                                        # Cancel the timer if we've enabled an "OFF" type timeout
                                        if _system['TO_TYPE'] == 'OFF':
                                            _system['TIMER'] = pkt_time
                                            logger.info('(%s) [D] Reflector: %s has an "OFF" timer and set to "ON": timeout timer cancelled', self._system, _bridge)
                                # Reset the timer for the rule (linked private call only)
                                if (_system['SYSTEM'] == self._system
                                        and not is_dial_service_code(_int_dst_id)
                                        and _int_dst_id == int(_dehash_bridge)
                                        and _system['ACTIVE'] == True and _system['TO_TYPE'] == 'ON'):
                                    _system['TIMER'] = pkt_time + _system['TIMEOUT']
                                    logger.info('(%s) [E] Reflector: %s, timeout timer reset to: %s', self._system, _bridge, _system['TIMER'] - pkt_time)

                                # TGID matches an DE-ACTIVATION trigger
                                #Single TG mode
                                if (_dst_id in _system['OFF']  or _dst_id in _system['RESET'] or (_int_dst_id != int(_dehash_bridge)) and _system['SYSTEM'] == self._system and _slot == _system['TS']):
                                        # Set the matching rule as ACTIVE
                                        #Single TG mode
                                        if _dst_id in _system['OFF'] or _int_dst_id != int(_dehash_bridge) :
                                            if _system['ACTIVE'] == True:
                                                _system['ACTIVE'] = False
                                                clear_reflector_link_owner(_system)
                                                logger.info('(%s) [F] Reflector: %s, connection changed to state: %s', self._system, _bridge, _system['ACTIVE'])
                                                # Cancel the timer if we've enabled an "ON" type timeout
                                                if _system['TO_TYPE'] == 'ON':
                                                    _system['TIMER'] = pkt_time
                                                    logger.info('(%s) [G] Reflector: %s has ON timer and set to "OFF": timeout timer cancelled', self._system, _bridge)
                                        # Reset the timer for the rule
                                        if _system['ACTIVE'] == False and _system['TO_TYPE'] == 'OFF':
                                            _system['TIMER'] = pkt_time + _system['TIMEOUT']
                                            logger.info('(%s) [H] Reflector: %s, timeout timer reset to: %s', self._system, _bridge, _system['TIMER'] - pkt_time)
                                        # Cancel the timer if we've enabled an "ON" type timeout
                                        if _system['ACTIVE'] == True and _system['TO_TYPE'] == 'ON' and _dst_id in _system['OFF']:
                                            _system['TIMER'] = pkt_time
                                            logger.info('(%s) [I] Reflector: %s has ON timer and set to "OFF": timeout timer cancelled', self._system, _bridge)
                        deactivate_other_dynamic_reflectors(
                            self._system, _bridgename, _slot, _peer_id)

                if (CONFIG['SYSTEMS'][self._system]['MODE'] == 'IPSC'
                        and is_reflector_private_destination(_int_dst_id)):
                    self._schedule_reflector_fallback(
                        _int_dst_id, _rf_src, _peer_id, _slot, _stream_id, _lang)
            
            
            if (not is_subscriber_unit_destination(_int_dst_id)
                    and (_frame_type == HBPF_DATA_SYNC) and (_dtype_vseq == HBPF_SLT_VTERM)
                    and (self.STATUS[_slot]['RX_TYPE'] != HBPF_SLT_VTERM)):
                _reset = reset_dial_reflector_timers_on_user_activity(
                    BRIDGES, self._system, _rf_src, _peer_id, _slot, pkt_time,
                    _int_dst_id, group_call=False)
                for _rb in _reset:
                    logger.info('(%s) [P] Dial-a-tg timer reset on private call end: %s', self._system, _rb)
                if _reset:
                    notify_bridge_table_updated()
                _say = self._build_reflector_announce_say(_int_dst_id, _slot, _lang)
                if _say:
                    logger.info('(%s) IPSC reflector: PTT released, speech in 1s', self._system)
                    self._play_reflector_announcement(
                        _say, _rf_src, _peer_id, _slot, _stream_id, _int_dst_id)

            # PARROT playback was already relayed by the dedicated branch
            # above. Sending it through the generic unit path as well queues
            # every AMBE burst twice and stretches private echo to ~2x length.
            if (self._system != 'PARROT'
                    and not is_subscriber_unit_destination(_int_dst_id)
                    and not is_reflector_private_destination(_int_dst_id)
                    and _int_dst_id not in (8, 9)):
                self._relay_unit_voice_packet(
                    _dst_id, _slot, _bits, _data, dmrpkt, _peer_id)

            # Mark status variables for use later
            self.STATUS[_slot]['RX_PEER']      = _peer_id
            self.STATUS[_slot]['RX_SEQ']       = _seq
            self.STATUS[_slot]['RX_RFS']       = _rf_src
            self.STATUS[_slot]['RX_TYPE']      = hbp_slot_type(_frame_type, _dtype_vseq)
            self.STATUS[_slot]['RX_TGID']      = _dst_id
            self.STATUS[_slot]['RX_TIME']      = pkt_time
            self.STATUS[_slot]['RX_STREAM_ID'] = _stream_id
            self.STATUS[_slot]['VOICE_STREAM'] = _voice_call
            
            self.STATUS[_slot]['packets'] = self.STATUS[_slot]['packets'] +1                
        
        #Handle group calls
        if (_call_type == 'group' or _call_type == 'vcsbk') and not _data_call:
            # Before the voice-terminator guards. Those can return without
            # bridging, and playback only echoes once it sees the terminator.
            # Private 9990 already uses this direct handoff.
            if (self._system != 'PARROT'
                    and _call_type == 'group'
                    and is_parrot_talkgroup(_int_dst_id)):
                self._forward_parrot_unit_voice(
                    _dst_id, _slot, _bits, _data, dmrpkt)
                self._report_parrot_group_leg(
                    _stream_id, _peer_id, _rf_src, _rssi,
                    _frame_type, _dtype_vseq, pkt_time)

            _hbp_is_vterm = (
                _frame_type == HBPF_DATA_SYNC
                and _dtype_vseq == HBPF_SLT_VTERM)
            if _hbp_is_vterm:
                _term_key = (
                    self._system, _slot, _stream_id,
                    _rf_src, _peer_id, _dst_id)
                _hbp_sequence_expected = (
                    dmr_seq_delta(
                        _seq, self.STATUS[_slot].get('lastSeq')) == 1)
                if _is_tombstoned_term(
                        _term_key, _data, pkt_time,
                        _hbp_sequence_expected):
                    logger.debug(
                        '(%s) Ignoring tombstoned HBP VTERM for stream %s',
                        self._system, int_id(_stream_id))
                    return
                if self.STATUS[_slot]['RX_TYPE'] == HBPF_SLT_VTERM:
                    return
                _active_identity = (
                    self.STATUS[_slot]['RX_STREAM_ID'],
                    self.STATUS[_slot]['RX_RFS'],
                    self.STATUS[_slot]['RX_PEER'],
                    self.STATUS[_slot]['RX_TGID'])
                _incoming_identity = (
                    _stream_id, _rf_src, _peer_id, _dst_id)
                if _incoming_identity != _active_identity:
                    logger.debug(
                        '(%s) Ignoring stale VTERM for stream %s while active '
                        'stream is %s on TS%s',
                        self._system, int_id(_stream_id),
                        int_id(self.STATUS[_slot]['RX_STREAM_ID']), _slot)
                    return

            _hbp_active_identity = (
                self.STATUS[_slot]['RX_STREAM_ID'],
                self.STATUS[_slot]['RX_RFS'],
                self.STATUS[_slot]['RX_PEER'],
                self.STATUS[_slot]['RX_TGID'])
            _hbp_incoming_identity = (
                _stream_id, _rf_src, _peer_id, _dst_id)
            _hbp_idle = pkt_time - self.STATUS[_slot]['RX_TIME']
            _hbp_is_vhead = (
                _frame_type == HBPF_DATA_SYNC
                and _dtype_vseq == HBPF_SLT_VHEAD)
            _hbp_active_finished = (
                self.STATUS[_slot]['RX_TYPE'] == HBPF_SLT_VTERM)
            _hbp_short_resume = hbp_short_gap_continuation(
                _hbp_incoming_identity, _hbp_active_identity, _hbp_idle,
                STREAM_TO, _HBP_CLAIM_TIMEOUT_S,
                is_voice_header=_hbp_is_vhead,
                active_finished=_hbp_active_finished)
            if _hbp_short_resume:
                _LOOP_DIAG['short_resumes'] += 1
            # The physical HBP lineage remains authoritative while its slot
            # still identifies this call, even if its cache claim just expired.
            _hbp_local_lineage = (
                _hbp_incoming_identity == _hbp_active_identity
                and not _hbp_active_finished)
            if (_hbp_idle >= _HBP_CLAIM_TIMEOUT_S and _hbp_local_lineage
                    and not _hbp_is_vhead and isinstance(self, YsfPeerMixin)):
                _hbp_short_resume = self.ysf_resume_after_stall(_stream_id, _slot, _hbp_idle)

            # Is this a new call stream?
            _hbp_new_stream = (
                _stream_id != self.STATUS[_slot]['RX_STREAM_ID']
                or (_hbp_idle >= STREAM_TO and not _hbp_short_resume)
                or (_hbp_is_vhead and _hbp_active_finished))
            if _hbp_new_stream:
                # A dashboard START always owns a fresh end lifecycle. Do not
                # inherit the previous stream's completed fallback state.
                self.STATUS[_slot]['_dash_end'] = False
                if (self.STATUS[_slot]['RX_TYPE'] != HBPF_SLT_VTERM) and (pkt_time < (self.STATUS[_slot]['RX_TIME'] + STREAM_TO)) and (_rf_src != self.STATUS[_slot]['RX_RFS']):
                    logger.warning('(%s) Packet received with STREAM ID: %s <FROM> SUB: %s PEER: %s <TO> TGID %s, SLOT %s collided with existing call', self._system, int_id(_stream_id), int_id(_rf_src), int_id(_peer_id), int_id(_dst_id), _slot)
                    return

                # BM-style disconnect is accepted as either a private or group
                # call. A group-call 4000 used to hit only bridge OFF rules,
                # leaving per-peer sticky membership alive for the timer loop
                # to reactivate a few minutes later.
                if _call_type == 'group' and _int_dst_id == 4000:
                    disconnect_dial_reflectors(self._system)
                    clear_subscriber_on_disconnect(
                        self._system, _rf_src, _peer_id)
                    logger.info(
                        '(%s) Group-call 4000 cleared UA/sticky state for '
                        'subscriber %s (peer %s)',
                        self._system, int_id(_rf_src), int_id(_peer_id))

                self.STATUS[_slot]['packets'] = 0
                self.STATUS[_slot]['loss'] = 0
                self.STATUS[_slot]['crcs'] = set()
                self.STATUS[_slot]['lastSeq'] = False
                self.STATUS[_slot]['lastData'] = False

                # This is a new call stream
                self.STATUS[_slot]['RX_START'] = pkt_time
                remember_stream_origin(self.STATUS[_slot], _source_server)
                
                if _call_type == 'group' :
                    if _dtype_vseq == 6:
                        logger.info('(%s) *DATA HEADER* STREAM ID: %s SUB: %s (%s) PEER: %s (%s) TGID %s (%s), TS %s', \
                                self._system, int_id(_stream_id), get_alias(_rf_src, subscriber_ids), int_id(_rf_src), get_alias(_peer_id, peer_ids), int_id(_peer_id), get_alias(_dst_id, talkgroup_ids), int_id(_dst_id), _slot)
                        if CONFIG['REPORTS']['REPORT']:
                            self._report.send_bridgeEvent('DATA HEADER,DATA,RX,{},{},{},{},{},{}'.format(self._system, int_id(_stream_id), int_id(_peer_id), int_id(_rf_src), _slot, int_id(_dst_id)).encode(encoding='utf-8', errors='ignore'))
                    
                    else:
                        logger.info('(%s) *CALL START* STREAM ID: %s SUB: %s (%s) PEER: %s (%s) TGID %s (%s), TS %s', \
                            self._system, int_id(_stream_id), get_alias(_rf_src, subscriber_ids), int_id(_rf_src), get_alias(_peer_id, peer_ids), int_id(_peer_id), get_alias(_dst_id, talkgroup_ids), int_id(_dst_id), _slot)
                        if CONFIG['REPORTS']['REPORT']:
                            self._report.send_bridgeEvent(group_voice_event('START', 'RX', self._system, int_id(_stream_id), int_id(_peer_id), int_id(_rf_src), _slot, int_id(_dst_id), _rssi))
                            seed_stream_rssi(self.STATUS[_slot], _rssi, pkt_time)
                else:
                    logger.info('(%s) *VCSBK* STREAM ID: %s SUB: %s (%s) PEER: %s (%s) TGID %s (%s), TS %s _dtype_vseq: %s', 
                            self._system, int_id(_stream_id), get_alias(_rf_src, subscriber_ids), int_id(_rf_src), get_alias(_peer_id, peer_ids), int_id(_peer_id), get_alias(_dst_id, talkgroup_ids), int_id(_dst_id), _slot, _dtype_vseq)
                    if CONFIG['REPORTS']['REPORT']:
                        self._report.send_bridgeEvent('OTHER DATA,DATA,RX,{},{},{},{},{},{}'.format(self._system, int_id(_stream_id), int_id(_peer_id), int_id(_rf_src), _slot, int_id(_dst_id)).encode(encoding='utf-8', errors='ignore'))

                # If we can, use the LC from the voice header as to keep all options intact
                if _frame_type == HBPF_DATA_SYNC and _dtype_vseq == HBPF_SLT_VHEAD:
                    decoded = decode.voice_head_term(dmrpkt)
                    self.STATUS[_slot]['RX_LC'] = decoded['LC']

                # If we don't have a voice header then don't wait to decode it from the Embedded LC
                # just make a new one from the HBP header. This is good enough, and it saves lots of time
                else:
                    self.STATUS[_slot]['RX_LC'] = b''.join([LC_OPT,_dst_id,_rf_src])

            #Create default bridge for unknown TG
                _ua_timer = ua_timer_minutes(CONFIG['SYSTEMS'][self._system])
                if (_ua_timer is not None
                        and int_id(_dst_id) >= 5 and int_id(_dst_id) != 9
                        and int_id(_dst_id) != 4000 and int_id(_dst_id) != 5000
                        and (str(int_id(_dst_id)) not in BRIDGES)):
                    logger.info('(%s) Bridge for TG %s does not exist. Creating as User Activated. Timeout %s',self._system, int_id(_dst_id),_ua_timer)
                    make_single_bridge(_dst_id,self._system,_slot,_ua_timer)
                elif (not is_dial_service_code(_int_dst_id)
                        and is_routing_master(
                            CONFIG['SYSTEMS'][self._system]['MODE'])
                        and str(int_id(_dst_id)) in BRIDGES):
                    activate_ua_bridge_source(str(int_id(_dst_id)), self._system, _slot, peer_id=_peer_id)
                if (should_remember_peer_dynamic_tg(
                        CONFIG['SYSTEMS'][self._system], _int_dst_id)
                        and not peer_has_static_tg(
                            self._system, _peer_id, _slot, _int_dst_id)):
                    _remember_source_dynamic_tg(
                        self._system, _peer_id, _slot, _int_dst_id,
                        pkt_time,
                        peer_ua_timer_minutes(self._system, _peer_id) * 60)
                
                # Update SUB_MAP with the TG for this call
                # This enables sticky TG functionality - subscriber is now associated with this TG
                if (_rf_src in SUB_MAP
                        and not is_dial_service_code(_int_dst_id)):
                    # BACKWARDS COMPATIBILITY: Handle 3, 4, and 5-element formats
                    _sub_peer_id = None  # Initialize for backwards compatibility
                    try:
                        if len(SUB_MAP[_rf_src]) == 5:
                            _system, _ts, _old_tg, _timestamp, _sub_peer_id = SUB_MAP[_rf_src]
                        elif len(SUB_MAP[_rf_src]) == 4:
                            _system, _ts, _old_tg, _timestamp = SUB_MAP[_rf_src]
                        else:  # Old 3-element format
                            _system, _ts, _timestamp = SUB_MAP[_rf_src]
                            _old_tg = None
                    except (TypeError, ValueError) as e:
                        logger.warning('(%s) Invalid SUB_MAP entry for subscriber %s: %s', 
                                      self._system, int_id(_rf_src), e)
                        _system, _ts, _old_tg, _timestamp = self._system, _slot, None, pkt_time
                    
                    SUB_MAP[_rf_src] = (_system, _ts, _dst_id, pkt_time, _peer_id)
                    
                    _sticky_enabled = (
                        is_routing_master(CONFIG['SYSTEMS'][self._system]['MODE'])
                        and peer_sticky_tg_enabled(self._system, _peer_id))
                    
                    if _sticky_enabled and _old_tg and _old_tg != _dst_id:
                        logger.info('(%s) STICKY_TG: Subscriber %s (Peer %s) changed from TG %s to TG %s', 
                                   self._system, int_id(_rf_src), int_id(_peer_id), int_id(_old_tg), int_id(_dst_id))

            self.STATUS[_slot]['packets'] = self.STATUS[_slot]['packets'] +1
            
            if _call_type == 'vcsbk':
                if _dtype_vseq == 7:
                    logger.info('(%s) *VCSBK 1/2 DATA BLOCK * STREAM ID: %s SUB: %s (%s) PEER: %s (%s) TGID %s (%s), TS %s', \
                            self._system, int_id(_stream_id), get_alias(_rf_src, subscriber_ids), int_id(_rf_src), get_alias(_peer_id, peer_ids), int_id(_peer_id), get_alias(_dst_id, talkgroup_ids), int_id(_dst_id), _slot)
                    if CONFIG['REPORTS']['REPORT']:
                        self._report.send_bridgeEvent('VCSBK 1/2 DATA BLOCK,DATA,RX,{},{},{},{},{},{}'.format(self._system, int_id(_stream_id), int_id(_peer_id), int_id(_rf_src), _slot, int_id(_dst_id)).encode(encoding='utf-8', errors='ignore'))
                elif _dtype_vseq == 8:
                    logger.info('(%s) *VCSBK 3/4 DATA BLOCK * STREAM ID: %s SUB: %s (%s) PEER: %s (%s) TGID %s (%s), TS %s', \
                            self._system, int_id(_stream_id), get_alias(_rf_src, subscriber_ids), int_id(_rf_src), get_alias(_peer_id, peer_ids), int_id(_peer_id), get_alias(_dst_id, talkgroup_ids), int_id(_dst_id), _slot)
                    if CONFIG['REPORTS']['REPORT']:
                        self._report.send_bridgeEvent('VCSBK 3/4 DATA BLOCK,DATA,RX,{},{},{},{},{},{}'.format(self._system, int_id(_stream_id), int_id(_peer_id), int_id(_rf_src), _slot, int_id(_dst_id)).encode(encoding='utf-8', errors='ignore'))
                        
            #Timeout
            if self.STATUS[_slot]['RX_START'] + 180 < pkt_time:
                if 'LOOPLOG' not in self.STATUS[_slot] or not self.STATUS[_slot]['LOOPLOG']: 
                    logger.info("(%s) HBP *SOURCE TIMEOUT* STREAM ID: %s, TG: %s, TS: %s, IGNORE THIS SOURCE",self._system, int_id(_stream_id), int_id(_dst_id),_slot)
                    self.STATUS[_slot]['LOOPLOG'] = True
                self.STATUS[_slot]['LAST'] = pkt_time
                return
            
            #LoopControl#
            _hbp_claim = _active_hbp_stream_claim(
                _stream_id, _rf_src, pkt_time)
            _hbp_local_owner = hbp_claim_is_local(
                _hbp_claim, self._system, _slot)
            if _hbp_claim is not None and not _hbp_local_owner:
                _LOOP_DIAG['hbp_yields'] += 1
                if 'LOOPLOG' not in self.STATUS[_slot] or not self.STATUS[_slot]['LOOPLOG']:
                    logger.debug(
                        '(%s) HBP *LoopControl* FIRST HBP: %s, STREAM ID: %s, '
                        'TG: %s, TS: %s, IGNORE THIS SOURCE',
                        self._system, _hbp_claim[0], int_id(_stream_id),
                        int_id(_dst_id), _hbp_claim[1])
                    self.STATUS[_slot]['LOOPLOG'] = True
                self.STATUS[_slot]['LAST'] = pkt_time
                return
            if (_hbp_claim is None and _hbp_local_lineage
                    and _hbp_idle >= _HBP_CLAIM_TIMEOUT_S):
                _LOOP_DIAG['lineage_reclaims'] += 1
            if hbp_should_scan_obp(
                    _hbp_claim, self._system, _slot,
                    _hbp_local_lineage):
                for system in _OPENBRIDGE_SYSTEMS:
                    if system not in systems or _stream_id not in systems[system].STATUS:
                        continue
                    _claim = systems[system].STATUS[_stream_id]
                    if ('1ST' in _claim
                            and _claim.get('TGID') == _dst_id
                            and _claim.get('RFS') == _rf_src
                            and not _claim.get('_fin')
                            and pkt_time - _claim.get('LAST', 0) < STREAM_TO):
                        if 'LOOPLOG' not in self.STATUS[_slot] or not self.STATUS[_slot]['LOOPLOG']:
                            logger.debug("(%s) OBP *LoopControl* FIRST OBP %s, STREAM ID: %s, TG %s, IGNORE THIS SOURCE",self._system, system, int_id(_stream_id), int_id(_dst_id))
                            self.STATUS[_slot]['LOOPLOG'] = True
                        self.STATUS[_slot]['LAST'] = pkt_time
                        if ('ENHANCED_OBP' in CONFIG['SYSTEMS'][self._system]
                                and CONFIG['SYSTEMS'][self._system]['ENHANCED_OBP']
                                and '_bcsq' not in self.STATUS[_slot]):
                            systems[self._system].send_bcsq(_dst_id,_stream_id)
                            self.STATUS[_slot]['_bcsq'] = True
                        _LOOP_DIAG['obp_yields'] += 1
                        return

            #Duplicate handling#
            _seq_delta = dmr_seq_delta(
                _seq, self.STATUS[_slot]['lastSeq'])
            if (_seq_delta is not None and _seq_delta > 127
                    and pkt_time - self.STATUS[_slot]['RX_TIME'] >= 1.0):
                _seq_delta = None
            #Duplicate complete packet
            if self.STATUS[_slot]['lastData'] and self.STATUS[_slot]['lastData'] == _data and _seq > 1:
                self.STATUS[_slot]['loss'] += 1
                logger.info("(%s) *PacketControl* last packet is a complete duplicate of the previous one, disgarding. Stream ID:, %s TGID: %s",self._system,int_id(_stream_id),int_id(_dst_id))
                return
            #Handle inbound duplicates
            if _seq_delta == 0:
                self.STATUS[_slot]['loss'] += 1
                logger.debug("(%s) *PacketControl* Duplicate sequence number %s, disgarding. Stream ID:, %s TGID: %s",self._system,_seq,int_id(_stream_id),int_id(_dst_id))
                return
            #Inbound out-of-order packets
            if _seq_delta is not None and _seq_delta > 127:
                self.STATUS[_slot]['loss'] += 1
                logger.debug("%s) *PacketControl* Out of order packet - last SEQ: %s, this SEQ: %s,  disgarding. Stream ID:, %s TGID: %s ",self._system,self.STATUS[_slot]['lastSeq'],_seq,int_id(_stream_id),int_id(_dst_id))
                return
            #Inbound missed packets
            if _seq_delta is not None and 1 < _seq_delta <= 127:
                self.STATUS[_slot]['loss'] += 1
                logger.debug("(%s) *PacketControl* Missed packet(s) - last SEQ: %s, this SEQ: %s. Stream ID:, %s TGID: %s ",self._system,self.STATUS[_slot]['lastSeq'],_seq,int_id(_stream_id),int_id(_dst_id))
        
            #Save this sequence number 
            self.STATUS[_slot]['lastSeq'] = _seq
            if (_call_type == 'group' and CONFIG['REPORTS']['REPORT']
                    and not _hbp_is_vterm):
                _rssi_now = changed_stream_rssi(
                    self.STATUS[_slot], _rssi, pkt_time)
                if _rssi_now is not None:
                    self._report.send_bridgeEvent(group_voice_event(
                        'RSSI', 'RX', self._system, int_id(_stream_id),
                        int_id(_peer_id), int_id(_rf_src), _slot,
                        int_id(_dst_id), _rssi_now))
            #Save this packet
            self.STATUS[_slot]['lastData'] = _data
            if not _hbp_is_vterm:
                _set_hbp_stream_claim(
                    _stream_id, _rf_src, self._system, _slot, pkt_time)
                          
            # --- OPTIMISED ROUTING: use BRIDGE_IDX for O(1) lookup instead of O(N*M) full scan ---
            _sysIgnore = deque()
            _lookup_key = (self._system, _slot, _dst_id)
            _candidate_bridges = BRIDGE_IDX.get(_lookup_key)
            _ROUTE_STATS['packets'] += 1
            if _candidate_bridges is None:
                _maybe_rebuild_bridge_index_on_miss(self._system, _slot, _dst_id)
                _candidate_bridges = BRIDGE_IDX.get(_lookup_key, set())
                # Full-scan fallback for safety
                for _bridge in BRIDGES:
                    for _system in BRIDGES[_bridge]:
                        if _system['SYSTEM'] == self._system and _system['TGID'] == _dst_id and _system['TS'] == _slot and _system['ACTIVE'] == True:
                            _sysIgnore = self.to_target(_peer_id, _rf_src, _dst_id, _seq, _slot, _call_type, _frame_type, _dtype_vseq, _stream_id, _data, pkt_time, dmrpkt, _bits,_bridge,_system,False,_sysIgnore,_source_server,_ber,_rssi, _source_rptr, _hbp_new_stream)
                            _paired_bridge = paired_group_route_bridge(
                                _bridge, BRIDGES, _dst_id)
                            if _paired_bridge:
                                _sysIgnore = self.to_target(_peer_id, _rf_src, _dst_id, _seq, _slot, _call_type, _frame_type, _dtype_vseq, _stream_id, _data, pkt_time, dmrpkt, _bits,_paired_bridge,_system,False,_sysIgnore,_source_server,_ber,_rssi,_source_rptr, _hbp_new_stream)
            else:
                _ROUTE_STATS['index_hits'] += 1
                for _orig_bridge in list(_candidate_bridges):
                    if _orig_bridge not in BRIDGES:
                        # Stale index entry - skip and schedule a rebuild
                        logger.debug('(%s) HBP BRIDGE_IDX stale entry for bridge %s, skipping',
                                     self._system, _orig_bridge)
                        _maybe_rebuild_bridge_index_on_miss(self._system, _slot, _dst_id)
                        continue
                    for _system in BRIDGES[_orig_bridge]:
                        if _system['SYSTEM'] == self._system and _system['TGID'] == _dst_id and _system['TS'] == _slot and _system['ACTIVE'] == True:
                            _sysIgnore = self.to_target(_peer_id, _rf_src, _dst_id, _seq, _slot, _call_type, _frame_type, _dtype_vseq, _stream_id, _data, pkt_time, dmrpkt, _bits,_orig_bridge,_system,False,_sysIgnore,_source_server,_ber,_rssi, _source_rptr, _hbp_new_stream)
                            # Also route to paired reflector/TG bridge on dial-a-tg (TG 9) only
                            _paired_bridge = paired_group_route_bridge(
                                _orig_bridge, BRIDGES, _dst_id)
                            if _paired_bridge:
                                _sysIgnore = self.to_target(_peer_id, _rf_src, _dst_id, _seq, _slot, _call_type, _frame_type, _dtype_vseq, _stream_id, _data, pkt_time, dmrpkt, _bits,_paired_bridge,_system,False,_sysIgnore,_source_server,_ber,_rssi,_source_rptr, _hbp_new_stream)
            _log_route_stats()

            # Final actions - Is this a voice terminator?
            if (_frame_type == HBPF_DATA_SYNC) and (_dtype_vseq == HBPF_SLT_VTERM) and (self.STATUS[_slot]['RX_TYPE'] != HBPF_SLT_VTERM):
                _remember_term(_term_key, _data, pkt_time)
                packet_rate = 0
                loss = 0.00
                call_duration = pkt_time - self.STATUS[_slot]['RX_START']
                if call_duration:
                    packet_rate = self.STATUS[_slot]['packets'] / call_duration
                    loss = (self.STATUS[_slot]['loss'] / self.STATUS[_slot]['packets']) * 100
                logger.info('(%s) *CALL END*   STREAM ID: %s SUB: %s (%s) PEER: %s (%s) TGID %s (%s), TS %s, Duration: %.2f,  Packet rate: %.2f/s, LOSS: %.2f%%', \
                        self._system, int_id(_stream_id), get_alias(_rf_src, subscriber_ids), int_id(_rf_src), get_alias(_peer_id, peer_ids), int_id(_peer_id), get_alias(_dst_id, talkgroup_ids), int_id(_dst_id), _slot, call_duration, packet_rate, loss)
                if CONFIG['REPORTS']['REPORT']:
                   self._report.send_bridgeEvent(group_voice_end_rx(self._system, int_id(_stream_id), int_id(_peer_id), int_id(_rf_src), _slot, int_id(_dst_id), call_duration, reported_origin(self.STATUS[_slot], _source_server)))
                # The regular terminator path completed the dashboard lifecycle.
                # The idle fallback may still recover a missed path, but must not
                # duplicate this event.
                self.STATUS[_slot]['_dash_end'] = True
                
                #Reset back to False  
                self.STATUS[_slot]['lastSeq'] = False
                self.STATUS[_slot]['lastData'] = False

                #
                # Begin in-band signalling for call end. This has nothign to do with routing traffic directly.
                #

                # Iterate the rules dictionary
                _reset = reset_dial_reflector_timers_on_user_activity(
                    BRIDGES, self._system, _rf_src, _peer_id, _slot, pkt_time,
                    _int_dst_id, group_call=True)
                for _rb in _reset:
                    logger.info('(%s) [G9] Dial-a-tg timer reset on group call end: %s', self._system, _rb)
                if _reset:
                    notify_bridge_table_updated()

                for _bridge in BRIDGES:
                    if not _reflector_bridge_matches_group_call(_bridge, _int_dst_id):
                        continue
                    for _system in BRIDGES[_bridge]:
                        if _system['SYSTEM'] == self._system:

                            # TGID matches a rule source, reset its timer
                            if (bridge_transmission_matches_rule(
                                    _bridge, _int_dst_id, _dst_id, _slot, _system)
                                    and reflector_timer_reset_allowed(
                                        _bridge, _system, _rf_src, _peer_id)
                                    and ((_system['TO_TYPE'] == 'ON' and (_system['ACTIVE'] == True))
                                         or (_system['TO_TYPE'] == 'OFF' and _system['ACTIVE'] == False))):
                                _system['TIMER'] = pkt_time + _system['TIMEOUT']
                                logger.info('(%s) [1] Transmission match for Bridge: %s. Reset timeout to %s', self._system, _bridge, _system['TIMER'])

                            # TGID matches an ACTIVATION trigger
                            # Dial-a-tg # reflectors link via private call only — not group PTT
                            if (_bridge[0:1] != '#'
                                    and not is_dial_service_code(_int_dst_id)
                                    and (_dst_id in _system['ON']
                                         or _dst_id in _system['RESET'])
                                    and _slot == _system['TS']):
                                # Set the matching rule as ACTIVE
                                if _dst_id in _system['ON']:
                                    if not peer_has_static_tg(
                                            self._system, _peer_id, _slot,
                                            _int_dst_id):
                                        _remember_source_dynamic_tg(
                                            self._system, _peer_id, _slot,
                                            _int_dst_id, pkt_time,
                                            peer_ua_timer_minutes(
                                                self._system, _peer_id) * 60)
                                    if _system['ACTIVE'] == False:
                                        _system['ACTIVE'] = True
                                        _system['TIMER'] = pkt_time + _system['TIMEOUT']
                                        if _bridge[0:1] == '#':
                                            set_reflector_link_owner(_system, _rf_src, _peer_id)
                                        logger.info('(%s) [2] Bridge: %s, connection changed to state: %s', self._system, _bridge, _system['ACTIVE'])
                                        notify_bridge_table_updated()
                                        # Cancel the timer if we've enabled an "OFF" type timeout
                                        if _system['TO_TYPE'] == 'OFF':
                                            _system['TIMER'] = pkt_time
                                            logger.info('(%s) [3] Bridge: %s set to "OFF" with an on timer rule: timeout timer cancelled', self._system, _bridge)
                                # Reset the timer for the rule (link owner PTT only on # reflectors)
                                if (_system['ACTIVE'] == True and _system['TO_TYPE'] == 'ON'
                                        and reflector_timer_reset_allowed(
                                            _bridge, _system, _rf_src, _peer_id)):
                                    _system['TIMER'] = pkt_time + _system['TIMEOUT']
                                    logger.info('(%s) [4] Bridge: %s, timeout timer reset to: %s', self._system, _bridge, _system['TIMER'] - pkt_time)

                            # TGID matches an DE-ACTIVATION trigger
                            #Single TG mode
                            # TO_TYPE NONE bridges (e.g. parrot rules) must not be cleared here —
                            # dial-a-tg PTT on TG 9 would otherwise deactivate bridge 9990 (9 != 9990).
                            if (is_routing_master(CONFIG['SYSTEMS'][self._system]['MODE']) and CONFIG['SYSTEMS'][self._system]['SINGLE_MODE']) == True and _system['TO_TYPE'] != 'NONE':
                                if static_tg_survives_single_mode_vterm(_bridge, _system):
                                    continue
                                if sticky_ua_survives_single_mode_vterm(
                                        _bridge, self._system, _system,
                                        now=pkt_time):
                                    continue
                                if (_dst_id in _system['OFF'] or _dst_id in _system['RESET']
                                        or reflector_single_mode_wrong_tg(
                                            _int_dst_id, _dst_id, _bridge, _system)) and _slot == _system['TS']:
                                #if (_dst_id in _system['OFF']  or _dst_id in _system['RESET']) and _slot == _system['TS']:
                                    # Set the matching rule as ACTIVE
                                    #Single TG mode
                                    if (_dst_id in _system['OFF']
                                            or reflector_single_mode_wrong_tg(
                                                _int_dst_id, _dst_id, _bridge, _system)):
                                    #if _dst_id in _system['OFF']:
                                        if _system['ACTIVE'] == True:
                                            _system['ACTIVE'] = False
                                            if _bridge[0:1] == '#':
                                                clear_reflector_link_owner(_system)
                                            logger.info('(%s) [5] Bridge: %s, connection changed to state: %s', self._system, _bridge, _system['ACTIVE'])
                                            # Cancel the timer if we've enabled an "ON" type timeout
                                            if _system['TO_TYPE'] == 'ON':
                                                _system['TIMER'] = pkt_time
                                                logger.info('(%s) [6] Bridge: %s set to ON with an "OFF" timer rule: timeout timer cancelled', self._system, _bridge)
                                    # Reset the timer for the rule
                                    if _system['ACTIVE'] == False and _system['TO_TYPE'] == 'OFF':
                                        _system['TIMER'] = pkt_time + _system['TIMEOUT']
                                        logger.info('(%s) [7] Bridge: %s, timeout timer reset to: %s', self._system, _bridge, _system['TIMER'] - pkt_time)
                                    # Cancel the timer if we've enabled an "ON" type timeout
                                    if _system['ACTIVE'] == True and _system['TO_TYPE'] == 'ON' and _dst_id in _system['OFF']:
                                        _system['TIMER'] = pkt_time
                                        logger.info('(%s) [8] Bridge: %s set to ON with and "OFF" timer rule: timeout timer cancelled', self._system, _bridge)
                            else:
                                
                                if (_dst_id in _system['OFF']  or _dst_id in _system['RESET']) and _slot == _system['TS']:
                                    # Set the matching rule as ACTIVE
                                    if _dst_id in _system['OFF']:
                                        if _system['ACTIVE'] == True:
                                            _system['ACTIVE'] = False
                                            logger.info('(%s) [9] Bridge: %s, connection changed to state: %s', self._system, _bridge, _system['ACTIVE'])
                                            # Cancel the timer if we've enabled an "ON" type timeout
                                        if _system['TO_TYPE'] == 'ON':
                                            _system['TIMER'] = pkt_time
                                            logger.info('(%s) [10] Bridge: %s set to ON with and "OFF" timer rule: timeout timer cancelled', self._system, _bridge)
                                    # Reset the timer for the rule
                                    if _system['ACTIVE'] == False and _system['TO_TYPE'] == 'OFF':
                                        _system['TIMER'] = pkt_time + _system['TIMEOUT']
                                        logger.info('(%s) [11] Bridge: %s, timeout timer reset to: %s', self._system, _bridge, _system['TIMER'] - pkt_time)
                                    # Cancel the timer if we've enabled an "ON" type timeout
                                    if _system['ACTIVE'] == True and _system['TO_TYPE'] == 'ON' and _dst_id in _system['OFF']:
                                        _system['TIMER'] = pkt_time
                                        logger.info('(%s) [12] Bridge: %s set to ON with and "OFF" timer rule: timeout timer cancelled', self._system, _bridge)

            #
            # END IN-BAND SIGNALLING
            #


            # Mark status variables for use later
            self.STATUS[_slot]['RX_PEER']      = _peer_id
            self.STATUS[_slot]['RX_SEQ']       = _seq
            self.STATUS[_slot]['RX_RFS']       = _rf_src
            self.STATUS[_slot]['RX_TYPE']      = hbp_slot_type(_frame_type, _dtype_vseq)
            self.STATUS[_slot]['RX_TGID']      = _dst_id
            self.STATUS[_slot]['RX_TIME']      = pkt_time
            self.STATUS[_slot]['RX_STREAM_ID'] = _stream_id
            if (_frame_type == HBPF_DATA_SYNC
                    and _dtype_vseq == HBPF_SLT_VTERM):
                _set_hbp_stream_claim(
                    _stream_id, _rf_src, self._system, _slot, pkt_time,
                    terminal=True)
            
#
# Motorola IPSC master (MODE: IPSC) — Copyright (C) 2026 Shane Daley, M0VUB
# See ipsc_master.py, ipsc_voice.py
#
for _unit_voice_name in (
        '_unit_route_cache',
        '_id_alias',
        '_unit_peer_connected',
        '_resolve_unit_target',
        '_unit_target_idle',
        '_note_unit_tx',
        '_report_unit_event',
        '_report_unit_voice',
        '_unit_via_peer',
        '_report_unit_via_frame',
        '_remember_unit_terminal',
        '_remember_unit_home',
        '_fresh_unit_home',
        '_local_hear_time',
        '_our_server_net_id',
        '_open_unit_route',
        '_send_resolved_unit_voice',
        '_unit_global_enabled',
        '_unit_frame',
        '_remember_global_frame',
        '_lookup_unit_hub',
        '_schedule_unit_hub_lookup',
        '_drop_global_unit',
        '_send_unit_obp_frame',
        '_unit_obp_healthy',
        '_configured_unit_fleet',
        '_finish_unit_obp',
        '_commit_global_unit_route',
        '_retry_global_unit_route',
        '_commit_local_unit_route',
        '_hub_net_id',
        '_hub_route',
        '_apply_unit_hub_result',
        '_begin_global_unit_route',
        '_forward_unit_voice',
        '_forward_group_data',
):
    setattr(routerOBP, _unit_voice_name, getattr(routerHBP, _unit_voice_name))


class routerYSF(YsfPeerMixin, routerHBP):
    """Outbound YSF reflector. Rules legs use this system name like an XLX peer."""

    def __init__(self, _name, _config, _report):
        routerHBP.__init__(self, _name, _config, _report)
        self.init_ysf()


class routerNXDN(NxdnPeerMixin, routerHBP):
    """Outbound NXDN reflector. Rules legs use this system name like an XLX peer."""

    def __init__(self, _name, _config, _report):
        routerHBP.__init__(self, _name, _config, _report)
        self.init_nxdn()


class routerIPSC(IpscMasterMixin, routerHBP):

    def __init__(self, _name, _config, _report):
        if 'PEERS' not in _config['SYSTEMS'][_name]:
            _config['SYSTEMS'][_name]['PEERS'] = {}
        routerHBP.__init__(self, _name, _config, _report)
        self._peers = _config['SYSTEMS'][_name]['PEERS']
        self.init_ipsc()

    def control_radio_banned(self, radio_id):
        return CONTROL_BANS.get(radio_id)

    def _remove_ipsc_peer(self, peer_id):
        """Remove one IPSC repeater's state without disturbing stanza peers."""
        selfcare_disconnect(self._system, peer_id)
        last_peer = len(self._ipsc_peers) <= 1 and peer_id in self._ipsc_peers
        IpscMasterMixin._remove_ipsc_peer(self, peer_id)
        forget_peer_rx_state(self._system, peer_id)
        mark_options_dirty(self._CONFIG)
        if last_peer and 'OPTIONS' in self._CONFIG['SYSTEMS'][self._system]:
            _sys = self._CONFIG['SYSTEMS'][self._system]
            if '_default_options' in _sys:
                _sys['OPTIONS'] = _sys['_default_options']
                logger.info('(%s) IPSC peer gone — restoring default OPTIONS', self._system)
                _sys['_reset'] = True
            else:
                del _sys['OPTIONS']
                logger.info('(%s) IPSC peer gone — clearing OPTIONS', self._system)
                _sys['_reset'] = True
            reset_slot_voice_ident(_sys)


#
# Hytera IP Multi-site Connect master (MODE: HYTERA)
#
class routerHYTERA(HyteraMasterMixin, routerHBP):

    def __init__(self, _name, _config, _report):
        if 'PEERS' not in _config['SYSTEMS'][_name]:
            _config['SYSTEMS'][_name]['PEERS'] = {}
        routerHBP.__init__(self, _name, _config, _report)
        self._peers = _config['SYSTEMS'][_name]['PEERS']
        self.init_hytera()


#
# Socket-based reporting section
#
class bridgeReportFactory(reportFactory):

    @staticmethod
    def _clean_trigger_list(value):
        if value is None:
            return []
        if isinstance(value, (list, tuple, deque)):
            return list(value)
        return [value]

    @classmethod
    def _safe_bridges_payload(cls):
        safe_bridges = {}
        for bridge, systems in BRIDGES.items():
            if not isinstance(systems, (list, tuple, deque)):
                logger.warning('(REPORT) Skipping malformed bridge %s payload type: %s', bridge, type(systems))
                continue
            safe_systems = []
            for bridge_system in systems:
                if not isinstance(bridge_system, dict):
                    logger.warning('(REPORT) Skipping malformed bridge entry in %s payload type: %s', bridge, type(bridge_system))
                    continue
                leg = build_report_bridge_leg(bridge_system)
                if leg is None:
                    if not report_include_bridge_leg(
                            bridge_system.get('TO_TYPE', 'NONE'),
                            bool(bridge_system.get('ACTIVE', False))):
                        continue
                    logger.warning('(REPORT) Skipping incomplete bridge entry in %s: %s', bridge, bridge_system)
                    continue
                safe_systems.append(leg)
            safe_bridges[str(bridge)] = safe_systems
        return safe_bridges

    def send_bridge(self):
        _t0 = time()
        serialized = pickle.dumps(self._safe_bridges_payload(), protocol=2) #.decode("utf-8", errors='ignore')
        self.send_clients(b''.join([REPORT_OPCODES['BRIDGE_SND'],serialized]))
        _elapsed_ms = (time() - _t0) * 1000.0
        if _elapsed_ms >= 50.0:
            logger.info(
                '(DIAGNOSTICS) send_bridge took %.1fms (payload=%d bytes, bridges=%d)',
                _elapsed_ms, len(serialized), len(BRIDGES))

    def send_bridgeEvent(self, _data):
        if isinstance(_data, str):
            _data = _data.decode('utf-8', error='ignore')
        self.send_clients(b''.join([REPORT_OPCODES['BRDG_EVENT'],_data]))

    def send_server_info(self):
        from rysen_trace import server_info_message
        self.send_clients(b''.join([REPORT_OPCODES['SERVER_INFO_SND'], server_info_message()]))


#************************************************
#      MAIN PROGRAM LOOP STARTS HERE
#************************************************

if __name__ == '__main__':

    import argparse
    import sys
    import os
    import signal
    
    # Higheset peer ID permitted by HBP
    PEER_MAX = 4294967295
    
    ID_MAX = 16776415

    #Set process title early
    setproctitle(__file__)
    
    # Change the current directory to the location of the application
    os.chdir(os.path.dirname(os.path.realpath(sys.argv[0])))

    # CLI argument parser - handles picking up the config file from the command line, and sending a "help" message
    parser = argparse.ArgumentParser()
    parser.add_argument('-c', '--config', action='store', dest='CONFIG_FILE', help='/full/path/to/config.file (usually hblink.cfg)')
    parser.add_argument('-r', '--rules', action='store', dest='RULES_FILE', help='/full/path/to/rules.file (usually rules.py)')
    parser.add_argument('-l', '--logging', action='store', dest='LOG_LEVEL', help='Override config file logging level.')
    parser.add_argument('--version', action='store_true', dest='SHOW_VERSION', help='Print RYSEN version and exit.')
    cli_args = parser.parse_args()

    if cli_args.SHOW_VERSION:
        from rysen_version import __version__, GITHUB_URL
        print('RYSEN {}'.format(__version__))
        print(GITHUB_URL)
        sys.exit(0)

    # Ensure we have a path for the config file
    if not cli_args.CONFIG_FILE:
        cli_args.CONFIG_FILE = os.path.dirname(os.path.abspath(__file__))+'/hblink.cfg'


    #configP = False
    #if os.path.isfile('config.pkl'):
        #if os.path.getmtime('config.pkl') > (time() - 25):
            #try:
                #with open('config.pkl','rb') as _fh:
                    #CONFIG = pickle.load(_fh)
                    #print('(CONFIG) loaded config .pkl from previous shutdown')
                    #configP = True
            #except:
                #print('(CONFIG) Cannot load config.pkl file')
                #CONFIG = config.build_config(cli_args.CONFIG_FILE)
        #else:
            #os.unlink("config.pkl")
    #else:
    
    CONFIG = config.build_config(cli_args.CONFIG_FILE)
    CONFIG['_CONFIG_FILE'] = cli_args.CONFIG_FILE
    talker_alias.set_enabled(CONFIG['GLOBAL'].get('TALKER_ALIAS', True))

    _ipsc_enabled = any(
        CONFIG['SYSTEMS'][s].get('ENABLED') and CONFIG['SYSTEMS'][s].get('MODE') == 'IPSC'
        for s in CONFIG['SYSTEMS']
    )

    # Ensure we have a path for the rules file, if one wasn't specified, then use the default (top of file)
    if not cli_args.RULES_FILE:
        cli_args.RULES_FILE = os.path.dirname(os.path.abspath(__file__))+'/rules.py'

    # Start the system logger
    if cli_args.LOG_LEVEL:
        CONFIG['LOGGER']['LOG_LEVEL'] = cli_args.LOG_LEVEL
    logger = log.config_logging(CONFIG['LOGGER'])
    logger.info('\n\nCopyright (c) 2020, 2021, 2022 Simon G7RZU simon@gb7fr.org.uk')
    logger.info('Copyright (c) 2013, 2014, 2015, 2016, 2018, 2019\n\tThe Regents of the K0USY Group. All rights reserved.\n')
    if _ipsc_enabled:
        logger.info('(IPSC) Copyright (c) 2026 Shane Daley, M0VUB <shane@freestar.network>')
    logger.debug('(GLOBAL) Logging system started, anything from here on gets logged')

        
    if CONFIG['ALLSTAR']['ENABLED']:
        logger.info('(AMI) Setting up AMI: Server: %s, Port: %s, User: %s, Pass: %s, Node: %s',CONFIG['ALLSTAR']['SERVER'],CONFIG['ALLSTAR']['PORT'],CONFIG['ALLSTAR']['USER'],CONFIG['ALLSTAR']['PASS'],CONFIG['ALLSTAR']['NODE'])
        
        AMIOBJ = AMI(CONFIG['ALLSTAR']['SERVER'],CONFIG['ALLSTAR']['PORT'],CONFIG['ALLSTAR']['USER'],CONFIG['ALLSTAR']['PASS'],CONFIG['ALLSTAR']['NODE'])
            

    # Set up the signal handler
    def sig_handler(_signal, _frame):
        logger.info('(GLOBAL) SHUTDOWN: CONFBRIDGE IS TERMINATING WITH SIGNAL %s', str(_signal))
        hblink_handler(_signal, _frame)
        logger.info('(GLOBAL) SHUTDOWN: ALL SYSTEM HANDLERS EXECUTED - STOPPING REACTOR')
        reactor.stop()
        if CONFIG['ALIASES']['SUB_MAP_FILE']:
            subMapWrite()

    # Set signal handers so that we can gracefully exit if need be
    for sig in [signal.SIGINT, signal.SIGTERM]:
        signal.signal(sig, sig_handler)

    # Create the name-number mapping dictionaries
    peer_ids, subscriber_ids, talkgroup_ids, local_subscriber_ids, server_ids = mk_aliases(CONFIG)
    
    #Add special IDs to DB
    subscriber_ids[900999] = 'D-APRS'
    subscriber_ids[4294967295] = 'SC'
    
    CONFIG['_SUB_IDS'] = subscriber_ids
    CONFIG['_PEER_IDS'] = peer_ids
    CONFIG['_TG_IDS'] = talkgroup_ids
    CONFIG['_LOCAL_SUBSCRIBER_IDS'] = local_subscriber_ids
    CONFIG['_SERVER_IDS'] = server_ids
    
    
    
    # Import the ruiles file as a module, and create BRIDGES from it
    spec = importlib.util.spec_from_file_location("module.name", cli_args.RULES_FILE)
    rules_module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(rules_module)
        logger.info('(ROUTER) Routing bridges file found and bridges imported: %s', cli_args.RULES_FILE)
    except (ImportError, FileNotFoundError):
        sys.exit('(ROUTER) TERMINATING: Routing bridges file not found or invalid: {}'.format(cli_args.RULES_FILE))

    #Load pickle of bridges if it's less than 25 seconds old 
    #if os.path.isfile('bridge.pkl'):
        #if os.path.getmtime('config.pkl') > (time() - 25):
            #try:
                #with open('bridge.pkl','rb') as _fh:
                    #BRIDGES = pickle.load(_fh)
                    #logger.info('(BRIDGE) loaded bridge.pkl from previous shutdown')
            #except:
                #logger.warning('(BRIDGE) Cannot load bridge.pkl file')
                #BRIDGES = make_bridges(rules_module.BRIDGES)
        #else:
            #BRIDGES = make_bridges(rules_module.BRIDGES)
        #os.unlink("bridge.pkl")
    #else:
    
    BRIDGES = make_bridges(rules_module.BRIDGES)
    # Build initial routing index from the just-created BRIDGES dict
    rebuild_bridge_index()
    logger.info('(ROUTER) Initial BRIDGE_IDX built: %d keys across %d bridges',
                len(BRIDGE_IDX), len(BRIDGES))
    
    #Subscriber map for unit calls - complete with test entry
    #SUB_MAP = {bytes_3(73578):('REP-1',1,time())}
    SUB_MAP = {}
    
    
    if CONFIG['ALIASES']['SUB_MAP_FILE']:
        try:
            with open(CONFIG['ALIASES']['PATH'] + CONFIG['ALIASES']['SUB_MAP_FILE'],'rb') as _fh:
                SUB_MAP = pickle.load(_fh)
            
            # BACKWARDS COMPATIBILITY: Handle old SUB_MAP formats
            # Old 3-element format: SUB_MAP[subscriber] = (system, ts, timestamp)
            # Old 4-element format: SUB_MAP[subscriber] = (system, ts, tg, timestamp)
            # New 5-element format: SUB_MAP[subscriber] = (system, ts, tg, timestamp, peer_id)
            # Convert old formats to new format by adding None for missing fields
            _converted_count = 0
            for _subscriber in list(SUB_MAP.keys()):
                try:
                    if len(SUB_MAP[_subscriber]) == 3:  # Old 3-element format
                        _system, _ts, _timestamp = SUB_MAP[_subscriber]
                        SUB_MAP[_subscriber] = (_system, _ts, None, _timestamp, None)
                        _converted_count += 1
                    elif len(SUB_MAP[_subscriber]) == 4:  # Old 4-element format
                        _system, _ts, _tg, _timestamp = SUB_MAP[_subscriber]
                        SUB_MAP[_subscriber] = (_system, _ts, _tg, _timestamp, None)
                        _converted_count += 1
                except (TypeError, ValueError) as e:
                    logger.warning('(SUBSCRIBER) Invalid SUB_MAP entry for subscriber %s, removing: %s', int_id(_subscriber), e)
                    SUB_MAP.pop(_subscriber, None)
            
            if _converted_count > 0:
                logger.info('(SUBSCRIBER) Converted %s SUB_MAP entries to new 5-element format', _converted_count)
            logger.info('(SUBSCRIBER) Loaded SUB_MAP with %s entries', len(SUB_MAP))
        except Exception as e:
            logger.warning('(SUBSCRIBER) Cannot load SUB_MAP file: %s', e)
            #sys.exit('(SUBSCRIBER) TERMINATING: SUB_MAP file not found or invalid')
        
        #Test value
        #SUB_MAP[bytes_3(73578)] = ('REP-1',1,None,time())
    
    
    #Generator
    generator = {}
    systemdelete = deque()
    for system in CONFIG['SYSTEMS']:
        if CONFIG['SYSTEMS'][system]['ENABLED']:
            if (is_generated_master(CONFIG['SYSTEMS'][system]['MODE'])
                    and (CONFIG['SYSTEMS'][system]['GENERATOR'] > 1)):
                for count in range(CONFIG['SYSTEMS'][system]['GENERATOR']):
                    _systemname = ''.join([system,'-',str(count)])
                    generator[_systemname] = copy.deepcopy(CONFIG['SYSTEMS'][system])
                    if generator[_systemname]['MODE'] == 'HYTERA':
                        generator[_systemname]['PORT'] += (
                            count * generator[_systemname]['PORTS_PER_SLOT'])
                        generator[_systemname]['DMR_PORT'] += (
                            count * generator[_systemname]['PORTS_PER_SLOT'])
                        generator[_systemname]['RDAC_PORT'] += (
                            count * generator[_systemname]['PORTS_PER_SLOT'])
                    else:
                        generator[_systemname]['PORT'] += count
                    ensure_master_default_options(generator[_systemname])
                    logger.debug('(GLOBAL) Generator - generated system %s',_systemname)
                systemdelete.append(system)
    
    for _system in generator:
        CONFIG['SYSTEMS'][_system] = generator[_system]
    for _system in systemdelete:
            CONFIG['SYSTEMS'].pop(_system)

    # Non-generated MASTER stanzas need the same immutable cfg baseline. It is
    # used for shared-master policy and restored when the final peer leaves.
    for _system in CONFIG['SYSTEMS']:
        if CONFIG['SYSTEMS'][_system].get('MODE') == 'MASTER':
            ensure_master_default_options(CONFIG['SYSTEMS'][_system])
    
    del generator
    del systemdelete

    augment_bridges_for_masters()
    
    # Default reflector
    logger.debug('(ROUTER) Setting default reflectors')
    for system in CONFIG['SYSTEMS']:
        if not is_routing_master(CONFIG['SYSTEMS'][system]['MODE']):
            continue
        if CONFIG['SYSTEMS'][system]['DEFAULT_REFLECTOR'] > 0 and not is_invalid_dial_reflector(CONFIG['SYSTEMS'][system]['DEFAULT_REFLECTOR']):
            make_default_reflector(CONFIG['SYSTEMS'][system]['DEFAULT_REFLECTOR'],CONFIG['SYSTEMS'][system]['DEFAULT_UA_TIMER'],system)
            
    #static TGs 
    logger.debug('(ROUTER) setting static TGs')
    for system in CONFIG['SYSTEMS']:
        if not is_routing_master(CONFIG['SYSTEMS'][system]['MODE']):
            continue
        _tmout = CONFIG['SYSTEMS'][system]['DEFAULT_UA_TIMER']
        ts1 = []
        ts2 = []
        if CONFIG['SYSTEMS'][system]['TS1_STATIC']:
            ts1 = CONFIG['SYSTEMS'][system]['TS1_STATIC'].split(',')
        if CONFIG['SYSTEMS'][system]['TS2_STATIC']:
            ts2 = CONFIG['SYSTEMS'][system]['TS2_STATIC'].split(',')
            
        for tg in ts1:
                if not tg:
                    continue
                tg = int(tg)
                make_static_tg(tg,1,_tmout,system)
        for tg in ts2:
                if not tg:
                    continue
                tg = int(tg)
                make_static_tg(tg,2,_tmout,system)

    # INITIALIZE THE REPORTING LOOP
    if CONFIG['REPORTS']['REPORT']:
        report_server = config_reports(CONFIG, bridgeReportFactory)
    else:
        report_server = None
        logger.info('(REPORT) TCP Socket reporting not configured')
        
    #Read AMBE
    AMBEobj = readAMBE(CONFIG['GLOBAL']['ANNOUNCEMENT_LANGUAGES'],'./Audio/')
    
    #global words
    words = AMBEobj.readfiles()
    
    for lang in words.keys():
        logger.info('(AMBE) for language %s, read %s words into voice dict',lang,len(words[lang]) - 1)

        #Remap words for internationalisation
        if lang in voiceMap:
            logger.info('(AMBE) i8n voice map entry for language %s',lang)
            _map = voiceMap[lang]
            for _mapword in _map:
                logger.info('(AMBE) Mapping \"%s\" to \"%s\"',_mapword,_map[_mapword])
                words[lang][_mapword] = words[lang][_map[_mapword]]

    # HBlink instance creation
    from rysen_version import __version__, GITHUB_URL
    logger.info('(RYSEN) v%s — %s', __version__, GITHUB_URL)
    logger.info('(GLOBAL) RYSEN \'bridge_master.py\' -- SYSTEM STARTING...')

    
    listeningPorts = {}

    
    for system in CONFIG['SYSTEMS']:
        if CONFIG['SYSTEMS'][system]['ENABLED']:
            if CONFIG['SYSTEMS'][system]['MODE'] == 'OPENBRIDGE':
                systems[system] = routerOBP(system, CONFIG, report_server)
                _OPENBRIDGE_SYSTEMS.add(system)
            elif CONFIG['SYSTEMS'][system]['MODE'] == 'IPSC':
                systems[system] = routerIPSC(system, CONFIG, report_server)
            elif CONFIG['SYSTEMS'][system]['MODE'] == 'HYTERA':
                systems[system] = routerHYTERA(system, CONFIG, report_server)
            elif CONFIG['SYSTEMS'][system]['MODE'] == 'YSFPEER':
                systems[system] = routerYSF(system, CONFIG, report_server)
            elif CONFIG['SYSTEMS'][system]['MODE'] == 'NXDNPEER':
                systems[system] = routerNXDN(system, CONFIG, report_server)
            else:
                if (is_routing_master(CONFIG['SYSTEMS'][system]['MODE'])
                        and CONFIG['SYSTEMS'][system]['ANNOUNCEMENT_LANGUAGE']
                        not in CONFIG['GLOBAL']['ANNOUNCEMENT_LANGUAGES'].split(',')):
                    logger.warning('(GLOBAL) Invalid language in ANNOUNCEMENT_LANGUAGE, skipping system %s',system)
                    continue
                systems[system] = routerHBP(system, CONFIG, report_server)
            listeningPorts[system] = reactor.listenUDP(CONFIG['SYSTEMS'][system]['PORT'], systems[system], interface=CONFIG['SYSTEMS'][system]['IP'])
            logger.debug('(GLOBAL) %s instance created: %s, %s', CONFIG['SYSTEMS'][system]['MODE'], system, systems[system])

    def loopingErrHandle(failure):
        # Log only — do not stop the reactor. Soft timer bugs must not cause
        # multi-minute TG blackouts (align with hblink.py maintenance errback).
        logger.error('(GLOBAL) Unhandled error in timed loop.\n %s', failure)

    # Initialize the rule timer -- this if for user activated stuff
    rule_timer_task = task.LoopingCall(rule_timer_loop)
    rule_timer = rule_timer_task.start(52)
    rule_timer.addErrback(loopingErrHandle)

    # Initialize the stream trimmer
    stream_trimmer_task = task.LoopingCall(stream_trimmer_loop)
    stream_trimmer = stream_trimmer_task.start(1)
    stream_trimmer.addErrback(loopingErrHandle)
   
    # Ident
    #This runs in a thread so as not to block the reactor
    ident_task = task.LoopingCall(threadIdent)
    identa = ident_task.start(914)
    identa.addErrback(loopingErrHandle)
    
    #Alias reloader
    # config.py already converts STALE_DAYS to seconds.
    alias_time = CONFIG['ALIASES']['STALE_TIME']
    aliasa_task = task.LoopingCall(threadAlias)
    aliasa = aliasa_task.start(alias_time, now=False)
    aliasa.addErrback(loopingErrHandle)
    
    #Options parsing
    options_task = task.LoopingCall(options_config)
    options = options_task.start(26)
    options.addErrback(loopingErrHandle)

    # Native repeater selfcare — poll IPSC (0) and Hytera (-1) static options.
    if CONFIG.get('SELF SERVICE', {}).get('ENABLED'):
        ss = CONFIG['SELF SERVICE']
        _selfcare_db = SelfcareDB(
            ss['DB_HOST'], ss['DB_USER'], ss['DB_PASS'], ss['DB_NAME'], ss['DB_PORT'])
        CONFIG['_SELF_SERVICE_DB'] = _selfcare_db
        _selfcare_db.test_db(reactor, logger)
        ipsc_sc_task = task.LoopingCall(ipsc_selfcare_poll)
        ipsc_sc = ipsc_sc_task.start(ss.get('POLL_INTERVAL', 5))
        ipsc_sc.addErrback(loopingErrHandle)
        logger.info('(SELF SERVICE) Repeater selfcare enabled (poll every %ss)',
                    ss.get('POLL_INTERVAL', 5))
        hs_disc_task = task.LoopingCall(hotspot_selfcare_disc_poll)
        hs_disc = hs_disc_task.start(ss.get('DISC_POLL_INTERVAL', 2))
        hs_disc.addErrback(loopingErrHandle)
        logger.info('(SELF SERVICE) Hotspot DISC=1 poll every %ss',
                    ss.get('DISC_POLL_INTERVAL', 2))
        
    # STAT trimmer — prune idle ON legs and expire cold stat bridges
    if CONFIG['GLOBAL']['GEN_STAT_BRIDGES']:
        stat_trimmer_task = task.LoopingCall(statTrimmer)
        stat_trimmer = stat_trimmer_task.start(STAT_TRIMMER_INTERVAL_S)
        stat_trimmer.addErrback(loopingErrHandle)
        logger.info('(ROUTER) STAT trimmer every %ss', STAT_TRIMMER_INTERVAL_S)
        
    #KA Reporting
    ka_task = task.LoopingCall(kaReporting)
    ka = ka_task.start(60)
    ka.addErrback(loopingErrHandle)
    
    #Subscriber map trimmer
    sub_trimmer_task = task.LoopingCall(SubMapTrimmer)
    sub_trimmer = sub_trimmer_task.start(3600)#3600
    sub_trimmer.addErrback(loopingErrHandle)

    # Reactor lag / event-loop health diagnostics
    _REACTOR_LAG_LAST[0] = time()  # seed with current time so first check is meaningful
    _ROUTE_STATS_NEXT_LOG[0] = time() + _ROUTE_STATS_INTERVAL
    reactor_lag_task = task.LoopingCall(reactorLagCheck)
    reactor_lag = reactor_lag_task.start(_REACTOR_LAG_INTERVAL)
    reactor_lag.addErrback(loopingErrHandle)

    # Topology participation is opt-in. The first health snapshot is queued
    # immediately; all HTTP work runs in Twisted's thread pool.
    unit_health_reporter = start_health_reporter(CONFIG, logger, reactor=reactor)

    #more threads
    reactor.suggestThreadPoolSize(100)

    _log_file = CONFIG['LOGGER'].get('LOG_FILE', '/opt/rysen/log/rysen.log')
    _log_dir = os.path.dirname(_log_file) or '/opt/rysen/log'
    _REACTOR_STATUS_DIR[0] = _log_dir
    _REACTOR_WINDOW_START[0] = time()
    from rysen_trace import persist_runtime_version, schedule_version_ping
    persist_runtime_version(_log_dir)
    schedule_version_ping(reactor, _log_dir)
    bind_runtime_globals()

    reactor.run()
