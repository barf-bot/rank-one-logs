#!/usr/bin/env python3
"""SQLite canonical database builder, editorial writer, and read-only CLI for Rank One raid logs.

Pure Python 3.10+ stdlib. Compiles archived WCL v4 reports (`data/`), curated boss rules
& Top-Clean baselines (`reference/`), and schema-validated editorial JSON (`editorial/`)
into `data/raids.sqlite` (Schema v2) — the single source of truth for the static website,
on-demand exports, and the `raid_logs` Hermes plugin.

Usage:
  python3 scripts/raid_db.py build [--report CODE] [--editorial-only] [--db PATH]
  python3 scripts/raid_db.py validate-editorial [--db PATH]
  python3 scripts/raid_db.py validate-rules [--ref-dir PATH]
  python3 scripts/raid_db.py write-audit --file PATH|'-' [--db PATH]
  python3 scripts/raid_db.py delete-audit SLUG [--db PATH]
  python3 scripts/raid_db.py add-annotation --report CODE --tag TAG --title T --body B [...]
  python3 scripts/raid_db.py delete-annotation --report CODE --id ID [--db PATH]
  python3 scripts/raid_db.py raids|priorities|boss|player|deaths|mechanics|gear|casts|utility|rules|audits|annotations|compare|schema|sql ...
"""
from __future__ import annotations

import argparse
import collections
import datetime as dt
import glob
import json
import os
import re
import sqlite3
import sys
import time
from typing import Any

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(SCRIPT_DIR)
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import analyze  # noqa: E402
import editorial  # noqa: E402
from analyzers import common, mechanics as mech_mod  # noqa: E402

SCHEMA_VERSION = "2"
DEFAULT_DB_PATH = os.path.join(common.DATA_DIR, "raids.sqlite")
MAX_RESULT_CHARS = 8000
MAX_SQL_LIMIT = 100
DEFAULT_SQL_LIMIT = 50
QUERY_TIMEOUT_S = 2.0

RANK_SUFFIX_RE = re.compile(r"\s*\(rank\s+\d+\)\s*$", re.IGNORECASE)

FALLBACK_ABILITY_ICONS: dict[str, str] = {
    "sunder / expose armor": "ability_warrior_sunder.jpg",
    "expose armor": "ability_warrior_riposte.jpg",
    "demo shout / roar": "ability_warrior_warcry.jpg",
    "thunder clap / thunderfury": "spell_nature_thunderclap.jpg",
    "blessing of might / battle shout": "spell_holy_fistofjustice.jpg",
    "blessing of might": "spell_holy_fistofjustice.jpg",
    "battle shout": "ability_warrior_battleshout.jpg",
    "faerie fire": "spell_nature_faeriefire.jpg",
    "faerie fire / cor": "spell_nature_faeriefire.jpg",
    "curse of recklessness": "spell_shadow_unholystrength.jpg",
    "curse of the elements": "warlock_curse_shadow.jpg",
    "curse of shadow": "spell_shadow_curseofachimonde.jpg",
    "judgement of wisdom": "spell_holy_righteousnessaura.jpg",
    "judgement of the crusader": "spell_holy_holysmite.jpg",
    "judgement of light": "spell_holy_healingaura.jpg",
    "hunter's mark": "ability_hunter_snipershot.jpg",
    "insect swarm": "spell_nature_insectswarm.jpg",
    "insect swarm / scorpid sting": "spell_nature_insectswarm.jpg",
    "shadow weaving": "spell_shadow_blackplague.jpg",
    "winter's chill": "spell_frost_chillingblast.jpg",
    "fire vulnerability": "spell_fire_soulburn.jpg",
    "gift of arthas": "spell_shadow_fingerofdeath.jpg",
    "rebirth": "spell_nature_reincarnation.jpg",
    "vanish": "ability_vanish.jpg",
    "melee": "ability_meleedamage.jpg",
}

REPORT_SCOPED_TABLES = (
    "report_players",
    "encounters",
    "fights",
    "player_performance",
    "player_readiness",
    "player_gear",
    "deaths",
    "mechanics",
    "mechanic_offenders",
    "mechanic_faults",
    "dispel_summary",
    "dispel_participants",
    "clump_events",
    "tank_armor_shred",
    "add_switches",
    "raid_debuffs",
    "raid_debuff_casters",
    "ability_casts",
    "tank_survivability",
    "healer_details",
    "raid_buffs",
    "cooldown_usage",
    "mvp_awards",
    "mvp_rankings",
    "report_priorities",
    "player_actions",
)

SCHEMA_SQL = """
CREATE TABLE meta (
    key TEXT PRIMARY KEY,
    value TEXT
);

CREATE TABLE icons (
    kind TEXT NOT NULL,
    key_lower TEXT NOT NULL,
    display_name TEXT,
    icon_value TEXT NOT NULL,
    PRIMARY KEY (kind, key_lower)
);

CREATE TABLE consume_recommendations (
    subrole TEXT NOT NULL,
    spec TEXT NOT NULL DEFAULT '',
    slot_key TEXT NOT NULL,
    slot_label TEXT NOT NULL,
    sort_order INTEGER NOT NULL DEFAULT 0,
    bis_name TEXT NOT NULL,
    bis_detail TEXT DEFAULT '',
    cheap_name TEXT NOT NULL,
    cheap_detail TEXT DEFAULT '',
    notes TEXT DEFAULT '',
    PRIMARY KEY (subrole, spec, slot_key)
);

CREATE TABLE encounter_rules (
    encounter_id INTEGER PRIMARY KEY,
    name TEXT,
    zone TEXT,
    raid_size INTEGER,
    target_kill_duration_s INTEGER,
    summary TEXT,
    tank_swap_ability TEXT,
    tank_swap_max_stacks INTEGER,
    tank_swap_explanation TEXT,
    analysis_notes_json TEXT,
    has_curated INTEGER,
    has_baseline INTEGER
);

CREATE TABLE mechanic_rules (
    encounter_id INTEGER NOT NULL,
    ability_name TEXT NOT NULL,
    classification TEXT,
    mechanic_kind TEXT DEFAULT '',
    spell_ids_json TEXT DEFAULT '[]',
    applies_to TEXT,
    spread_yards REAL,
    school TEXT,
    armor_shred_check INTEGER,
    boss_distance_check INTEGER,
    base_nt_dpm REAL,
    base_nt_pull REAL,
    base_tank_dpm REAL,
    base_hit_pct REAL,
    how_to_fix TEXT,
    description TEXT DEFAULT '',
    description_source TEXT DEFAULT '',
    source TEXT,
    fault_type TEXT DEFAULT '',
    fault_label_singular TEXT DEFAULT '',
    fault_label_plural TEXT DEFAULT '',
    fault_config_json TEXT DEFAULT '{}',
    dispel_school TEXT DEFAULT '',
    dispel_mode TEXT DEFAULT '',
    dispel_too_fast_s REAL,
    dispel_too_slow_s REAL,
    dispel_on_dispel TEXT DEFAULT '',
    dispel_config_json TEXT DEFAULT '{}',
    PRIMARY KEY (encounter_id, ability_name)
);

CREATE TABLE mechanic_links (
    encounter_id INTEGER NOT NULL,
    source_ability TEXT NOT NULL,
    trigger_event TEXT NOT NULL,
    target_ability TEXT NOT NULL,
    target_kind TEXT NOT NULL DEFAULT 'spell',
    delay_s REAL,
    notes TEXT DEFAULT '',
    PRIMARY KEY (encounter_id, source_ability, trigger_event, target_ability)
);

CREATE INDEX idx_mechanic_links_enc ON mechanic_links(encounter_id);

CREATE TABLE sim_items (
    item_id INTEGER PRIMARY KEY,
    name TEXT,
    slot INTEGER,
    slot_name TEXT,
    quality INTEGER,
    ilvl INTEGER,
    phase INTEGER,
    set_name TEXT,
    source TEXT,
    icon TEXT DEFAULT '',
    stats_json TEXT,
    area_stats_json TEXT DEFAULT '[]'
);

CREATE TABLE sim_enchants (
    effect_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    item_id INTEGER,
    spell_id INTEGER,
    slot INTEGER,
    slot_name TEXT,
    extra_slots_json TEXT,
    quality INTEGER,
    phase INTEGER,
    stats_json TEXT,
    source TEXT,
    PRIMARY KEY (effect_id, name)
);

CREATE TABLE sim_consumables (
    item_id INTEGER PRIMARY KEY,
    name TEXT,
    category TEXT,
    lvl INTEGER,
    buff_id INTEGER,
    temp_enchant_id INTEGER,
    stats_json TEXT,
    zone_stats_json TEXT DEFAULT '[]',
    mob_type_stats_json TEXT DEFAULT '[]',
    group_key TEXT DEFAULT '',
    group_name TEXT DEFAULT '',
    counts_with_elixirs INTEGER DEFAULT 0,
    stacks_with_elixirs INTEGER DEFAULT 0
);

CREATE TABLE sim_buffs (
    field TEXT PRIMARY KEY,
    scope TEXT,
    label TEXT,
    spell_id INTEGER,
    cast_id INTEGER,
    rank_spell_ids_json TEXT DEFAULT '[]',
    owner_class TEXT DEFAULT '',
    kind TEXT DEFAULT 'plain',
    deprecated INTEGER DEFAULT 0,
    category TEXT DEFAULT '',
    shared_category TEXT DEFAULT '',
    elixir_category TEXT DEFAULT '',
    single_aura INTEGER DEFAULT 0,
    stats_json TEXT DEFAULT '[]',
    resistance_schools_json TEXT DEFAULT '[]',
    overwrites_stats_json TEXT DEFAULT '{}'
);

CREATE TABLE sim_debuffs (
    field TEXT PRIMARY KEY,
    label TEXT,
    spell_id INTEGER,
    cast_id INTEGER,
    owner_class TEXT DEFAULT '',
    kind TEXT DEFAULT 'plain',
    category TEXT DEFAULT '',
    single_aura INTEGER DEFAULT 0,
    stats_json TEXT DEFAULT '[]'
);

CREATE TABLE sim_zones (
    zone_id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    instance_type INTEGER DEFAULT 0,
    parent_zone_id INTEGER DEFAULT 0,
    area_types_json TEXT DEFAULT '[]',
    area_type_names_json TEXT DEFAULT '[]'
);

CREATE TABLE sim_encounters (
    path TEXT PRIMARY KEY,
    category TEXT,
    name TEXT NOT NULL,
    is_template INTEGER DEFAULT 0,
    zone_id INTEGER DEFAULT 0,
    zone_name TEXT,
    npc_id INTEGER DEFAULT 0,
    level INTEGER DEFAULT 0,
    mob_type INTEGER DEFAULT 0,
    mob_type_name TEXT,
    creature_family INTEGER DEFAULT 0,
    creature_family_name TEXT,
    health INTEGER DEFAULT 0,
    armor INTEGER DEFAULT 0,
    attack_power REAL DEFAULT 0.0,
    min_base_damage REAL DEFAULT 0.0,
    damage_spread REAL DEFAULT 0.0,
    swing_speed REAL DEFAULT 0.0,
    creature_melee_damage_mod REAL DEFAULT 0.0,
    parry_haste INTEGER DEFAULT 0,
    can_crush INTEGER DEFAULT 0,
    dual_wield INTEGER DEFAULT 0,
    bleed_immune INTEGER DEFAULT 0,
    mounted INTEGER DEFAULT 0,
    suppress_dodge INTEGER DEFAULT 0,
    healing_model_json TEXT,
    adds_json TEXT DEFAULT '[]',
    target_inputs_json TEXT DEFAULT '[]',
    raw_targets_json TEXT DEFAULT '[]'
);

CREATE TABLE sim_presets (
    wcl_spec TEXT NOT NULL,
    preset_name TEXT NOT NULL,
    tier TEXT,
    wcl_slot INTEGER NOT NULL,
    slot_name TEXT,
    item_id INTEGER,
    item_name TEXT,
    ilvl INTEGER,
    enchant_id INTEGER,
    enchant_name TEXT,
    source_file TEXT,
    PRIMARY KEY (wcl_spec, preset_name, wcl_slot)
);

CREATE TABLE sim_stat_weights (
    wcl_spec TEXT NOT NULL,
    stat_key TEXT NOT NULL,
    dps_per_pt REAL NOT NULL DEFAULT 0.0,
    pct_dps_per_pt REAL NOT NULL DEFAULT 0.0,
    base_dps REAL NOT NULL DEFAULT 0.0,
    PRIMARY KEY (wcl_spec, stat_key)
);

CREATE TABLE player_gear_sim (
    player_name TEXT NOT NULL,
    spec TEXT NOT NULL,
    report_code TEXT,
    slot TEXT NOT NULL,
    equipped_item_id INTEGER,
    target_item_id INTEGER NOT NULL,
    base_dps REAL NOT NULL DEFAULT 0.0,
    cand_dps REAL NOT NULL DEFAULT 0.0,
    delta_dps REAL NOT NULL DEFAULT 0.0,
    delta_pct REAL NOT NULL DEFAULT 0.0,
    iterations INTEGER NOT NULL DEFAULT 0,
    wowsims_version TEXT,
    gear_hash TEXT,
    clears_offhand INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (player_name, spec, slot, target_item_id)
);

CREATE INDEX idx_player_gear_sim_player ON player_gear_sim (player_name, spec);

CREATE INDEX idx_sim_items_name ON sim_items (name COLLATE NOCASE);
CREATE INDEX idx_sim_items_slot_ilvl ON sim_items (slot, ilvl);
CREATE INDEX idx_sim_enchants_slot ON sim_enchants (slot);
CREATE INDEX idx_sim_consumables_cat ON sim_consumables (category);
CREATE INDEX idx_sim_consumables_buff ON sim_consumables (buff_id);
CREATE INDEX idx_sim_buffs_cat ON sim_buffs (category);
CREATE INDEX idx_sim_debuffs_cat ON sim_debuffs (category);
CREATE INDEX idx_sim_zones_name ON sim_zones (name COLLATE NOCASE);
CREATE INDEX idx_sim_encounters_name ON sim_encounters (name COLLATE NOCASE);
CREATE INDEX idx_sim_presets_spec ON sim_presets (wcl_spec);
CREATE INDEX idx_sim_presets_item ON sim_presets (item_id);

CREATE TABLE roster_members (
    main_name TEXT PRIMARY KEY,
    discord_id TEXT,
    discord_name TEXT,
    primary_role TEXT,
    active INTEGER DEFAULT 1,
    notes TEXT
);

CREATE TABLE roster_aliases (
    character_name TEXT PRIMARY KEY,
    main_name TEXT NOT NULL,
    is_main INTEGER NOT NULL DEFAULT 0,
    discord_id TEXT,
    discord_name TEXT
);

CREATE INDEX idx_roster_aliases_main ON roster_aliases (main_name);
CREATE INDEX idx_roster_aliases_discord ON roster_aliases (discord_id);

CREATE TABLE player_gear_diff (
    player_name TEXT NOT NULL,
    report_code TEXT,
    raid_date TEXT,
    spec TEXT,
    slot TEXT NOT NULL,
    wcl_slot INTEGER,
    equipped_item_id INTEGER,
    equipped_item_name TEXT,
    equipped_ilvl INTEGER,
    equipped_enchant TEXT,
    status TEXT,
    bis_item_id INTEGER,
    bis_item_name TEXT,
    bis_ilvl INTEGER,
    bis_source TEXT,
    prebis_item_id INTEGER,
    prebis_item_name TEXT,
    prebis_ilvl INTEGER,
    prebis_source TEXT,
    target_item_id INTEGER,
    target_item_name TEXT,
    target_ilvl INTEGER,
    target_source TEXT,
    recommended_enchant TEXT,
    enchant_ok INTEGER,
    PRIMARY KEY (player_name, slot)
);

CREATE INDEX idx_gear_diff_player ON player_gear_diff (player_name);
CREATE INDEX idx_gear_diff_target ON player_gear_diff (target_item_id);

CREATE TABLE reports (
    code TEXT PRIMARY KEY,
    slug TEXT,
    title TEXT,
    label TEXT,
    zone TEXT,
    zone_id INTEGER,
    raid_date TEXT,
    start_iso TEXT,
    start_ms INTEGER,
    end_ms INTEGER,
    owner TEXT,
    guild TEXT,
    source_url TEXT,
    pulls INTEGER,
    kills INTEGER,
    wipes INTEGER,
    trash_pulls INTEGER,
    trash_duration_ms INTEGER,
    has_trash_casts INTEGER,
    schema_version INTEGER,
    fetched_at TEXT
);

CREATE TABLE report_players (
    report_code TEXT NOT NULL,
    player_id INTEGER,
    player_name TEXT NOT NULL,
    class TEXT,
    spec TEXT,
    role TEXT,
    subrole TEXT,
    item_level INTEGER,
    min_ilvl INTEGER,
    max_ilvl INTEGER,
    PRIMARY KEY (report_code, player_name)
);

CREATE TABLE encounters (
    report_code TEXT,
    raid_date TEXT,
    encounter_id INTEGER,
    encounter_name TEXT,
    sort_order INTEGER,
    pulls INTEGER,
    kills INTEGER,
    wipes INTEGER,
    deaths INTEGER,
    early_deaths INTEGER,
    is_progression INTEGER,
    is_deep_dive INTEGER,
    best_fight_id INTEGER,
    best_kill INTEGER,
    best_hp_left_pct REAL,
    best_duration_s INTEGER,
    median_kill_duration_s REAL,
    boss_max_hp INTEGER,
    kill_gap_hp INTEGER,
    kill_gap_s REAL,
    kill_gap_exact_hp INTEGER,
    kill_gap_raid_boss_dps INTEGER,
    raid_dps INTEGER,
    raid_hps INTEGER,
    primary_bottleneck TEXT,
    primary_bottleneck_ability TEXT,
    avoidable_deaths INTEGER,
    starved_deaths INTEGER,
    aggro_deaths INTEGER,
    burst_deaths INTEGER,
    overwhelmed_deaths INTEGER,
    close_call_count INTEGER,
    zero_heal_slow_count INTEGER,
    no_consume_slow_count INTEGER,
    has_positioning INTEGER,
    has_rankings INTEGER,
    PRIMARY KEY (report_code, encounter_id)
);

CREATE TABLE fights (
    report_code TEXT,
    raid_date TEXT,
    encounter_id INTEGER,
    encounter_name TEXT,
    fight_id INTEGER,
    pull_num INTEGER,
    kill INTEGER,
    start_ms INTEGER,
    end_ms INTEGER,
    duration_ms INTEGER,
    duration_s INTEGER,
    hp_left_pct REAL,
    total_deaths INTEGER,
    first_death_s REAL,
    first_death_player TEXT,
    first_death_role TEXT,
    first_deaths_json TEXT,
    PRIMARY KEY (report_code, fight_id)
);

CREATE TABLE player_performance (
    report_code TEXT,
    raid_date TEXT,
    encounter_id INTEGER,
    encounter_name TEXT,
    player_name TEXT,
    class TEXT,
    spec TEXT,
    role TEXT,
    ilvl INTEGER,
    overall_dps REAL,
    best_dps REAL,
    boss_dps REAL,
    add_dps REAL,
    overall_hps REAL,
    best_hps REAL,
    overheal_pct REAL,
    active_pct REAL,
    alive_pct REAL,
    active_while_alive_pct REAL,
    cpm REAL,
    dispels INTEGER,
    interrupts INTEGER,
    rank_pct INTEGER,
    bracket_pct INTEGER,
    bench_pct REAL,
    deaths INTEGER,
    early_deaths INTEGER,
    avoidable_dmg INTEGER,
    flags TEXT,
    PRIMARY KEY (report_code, encounter_id, player_name)
);

CREATE TABLE player_readiness (
    report_code TEXT,
    raid_date TEXT,
    player_name TEXT,
    class TEXT,
    spec TEXT,
    role TEXT,
    subrole TEXT,
    ilvl INTEGER,
    ref_median_ilvl REAL,
    missing_std_enchants_count INTEGER,
    missing_std_enchants TEXT,
    missing_rep_enchants TEXT,
    weak_items_count INTEGER,
    weak_items TEXT,
    weak_items_json TEXT,
    prebis_matches INTEGER,
    prebis_checked INTEGER,
    prebis_pct REAL,
    prebis_source TEXT,
    consume_score INTEGER,
    flasks TEXT,
    elixirs TEXT,
    elixir_uptime_pct REAL,
    slot_uptimes_json TEXT DEFAULT '{}',
    buff_uptimes_json TEXT DEFAULT '[]',
    food_uptime_pct REAL,
    best_has_flask_or_elix INTEGER,
    best_has_food INTEGER,
    weapon_enchants TEXT,
    weapon_enchant_pct REAL,
    combat_consumes_total INTEGER,
    combat_consumes TEXT,
    missing_consumes TEXT,
    consume_notes TEXT DEFAULT '',
    active_pct REAL,
    alive_pct REAL,
    early_deaths INTEGER,
    avoidable_per_pull REAL,
    PRIMARY KEY (report_code, player_name)
);

CREATE TABLE player_gear (
    report_code TEXT,
    raid_date TEXT,
    encounter_id INTEGER,
    encounter_name TEXT,
    player_name TEXT,
    spec TEXT,
    slot TEXT,
    item_id INTEGER,
    item_name TEXT,
    ilvl INTEGER,
    quality INTEGER,
    enchant_name TEXT,
    enchant_tier TEXT,
    enchant_missing INTEGER,
    match_status TEXT,
    is_weak INTEGER,
    weak_reason TEXT,
    upgrade_target TEXT,
    PRIMARY KEY (report_code, encounter_id, player_name, slot)
);

CREATE TABLE deaths (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    report_code TEXT,
    raid_date TEXT,
    encounter_id INTEGER,
    encounter_name TEXT,
    fight_id INTEGER,
    death_order INTEGER,
    is_early INTEGER,
    offset_s REAL,
    danger_s REAL,
    win_s REAL,
    player_name TEXT,
    player_class TEXT,
    role TEXT,
    spec TEXT,
    killing_blow TEXT,
    fatal_chain TEXT,
    damage_abilities_json TEXT,
    damage_total INTEGER,
    healing_total INTEGER,
    heal_sources_json TEXT,
    heal_ratio_pct REAL,
    max_hp INTEGER,
    overkill INTEGER,
    is_close_call INTEGER,
    armor_shred_hit INTEGER,
    healer_mana_summary TEXT,
    healer_mana_json TEXT,
    survival_consume TEXT,
    avoidable_dmg INTEGER,
    category TEXT,
    tags TEXT,
    tags_json TEXT
);

CREATE TABLE mechanics (
    report_code TEXT,
    raid_date TEXT,
    encounter_id INTEGER,
    encounter_name TEXT,
    ability_name TEXT,
    classification TEXT,
    label TEXT,
    applies_to TEXT,
    flagged INTEGER,
    is_unavoidable_normal INTEGER,
    sort_order INTEGER,
    our_nt_dpm INTEGER,
    base_nt_dpm INTEGER,
    baseline_ratio REAL,
    ratio_is_inf INTEGER,
    total_raid_dmg INTEGER,
    nt_dmg INTEGER,
    tank_dmg INTEGER,
    clumps_count INTEGER,
    closest_yd REAL,
    pos_note TEXT,
    how_to_fix TEXT,
    top_offenders_json TEXT,
    attribution_mode TEXT DEFAULT 'damage_taken',
    fault_type TEXT DEFAULT '',
    fault_unit TEXT DEFAULT '',
    fault_label_singular TEXT DEFAULT '',
    fault_label_plural TEXT DEFAULT '',
    fault_count_total INTEGER DEFAULT 0,
    attributed_pulls INTEGER DEFAULT 0,
    total_pulls INTEGER DEFAULT 0,
    PRIMARY KEY (report_code, encounter_id, ability_name)
);

CREATE TABLE mechanic_offenders (
    report_code TEXT,
    raid_date TEXT,
    encounter_id INTEGER,
    encounter_name TEXT,
    ability_name TEXT,
    classification TEXT,
    flagged INTEGER,
    player_name TEXT,
    player_class TEXT,
    role TEXT,
    spec TEXT,
    total_dmg INTEGER,
    per_pull_dmg INTEGER,
    best_pull_dmg INTEGER,
    attribution_mode TEXT DEFAULT 'damage_taken',
    fault_count INTEGER DEFAULT 0,
    per_pull_faults REAL DEFAULT 0.0,
    best_pull_faults INTEGER DEFAULT 0,
    raid_dmg_caused INTEGER DEFAULT 0,
    victims_total INTEGER DEFAULT 0,
    avg_distance_yd REAL,
    metric_label TEXT DEFAULT '',
    PRIMARY KEY (report_code, encounter_id, ability_name, player_name)
);

CREATE TABLE mechanic_faults (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    report_code TEXT NOT NULL,
    raid_date TEXT,
    encounter_id INTEGER NOT NULL,
    encounter_name TEXT,
    fight_id INTEGER,
    offset_s REAL,
    ability_name TEXT NOT NULL,
    fault_type TEXT NOT NULL,
    player_name TEXT NOT NULL,
    player_class TEXT,
    role TEXT,
    spec TEXT,
    evidence TEXT,
    primary_target TEXT,
    distance_yd REAL,
    victims_count INTEGER,
    raid_dmg_caused INTEGER,
    victims_text TEXT,
    detail TEXT
);

CREATE TABLE clump_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    report_code TEXT,
    raid_date TEXT,
    encounter_id INTEGER,
    encounter_name TEXT,
    fight_id INTEGER,
    offset_s REAL,
    ability_name TEXT,
    target_spread_yd REAL,
    player_count INTEGER,
    min_dist_yd REAL,
    avg_dist_yd REAL,
    total_dmg INTEGER,
    players_hit TEXT,
    close_pairs TEXT,
    actors_json TEXT
);

CREATE TABLE tank_armor_shred (
    report_code TEXT,
    raid_date TEXT,
    encounter_id INTEGER,
    encounter_name TEXT,
    fight_id INTEGER,
    tank_name TEXT,
    tank_class TEXT,
    tank_spec TEXT,
    baseline_armor INTEGER,
    threshold_armor INTEGER,
    shredded_hits INTEGER,
    shredded_dmg INTEGER,
    min_armor INTEGER,
    total_melee_hits INTEGER,
    non_tank_hits_json TEXT,
    PRIMARY KEY (report_code, encounter_id, fight_id, tank_name)
);

CREATE TABLE add_switches (
    report_code TEXT,
    raid_date TEXT,
    encounter_id INTEGER,
    encounter_name TEXT,
    fight_id INTEGER,
    add_name TEXT,
    add_share_pct REAL,
    add_active_s REAL,
    player_name TEXT,
    player_class TEXT,
    role TEXT,
    spec TEXT,
    delay_s REAL,
    total_dmg INTEGER,
    hits INTEGER,
    PRIMARY KEY (report_code, encounter_id, fight_id, add_name, player_name)
);

CREATE TABLE raid_debuffs (
    report_code TEXT,
    raid_date TEXT,
    encounter_id INTEGER,
    encounter_name TEXT,
    debuff_name TEXT,
    category TEXT,
    icon_spell_id INTEGER,
    uptime_pct REAL,
    target_pct REAL,
    uses INTEGER,
    is_low INTEGER,
    impact TEXT,
    boss_casts_total INTEGER,
    boss_casts_per_pull REAL,
    trash_casts_total INTEGER,
    trash_casts_per_pull REAL,
    trash_uptime_pct REAL,
    casters_json TEXT,
    PRIMARY KEY (report_code, encounter_id, debuff_name)
);

CREATE TABLE raid_debuff_casters (
    report_code TEXT,
    raid_date TEXT,
    debuff_name TEXT,
    player_name TEXT,
    class TEXT,
    spec TEXT,
    role TEXT,
    boss_casts INTEGER,
    boss_per_pull REAL,
    boss_cpm REAL,
    trash_casts INTEGER,
    trash_per_pull REAL,
    trash_cpm REAL,
    PRIMARY KEY (report_code, debuff_name, player_name)
);

CREATE TABLE ability_casts (
    report_code TEXT,
    raid_date TEXT,
    encounter_id INTEGER,
    encounter_name TEXT,
    player_name TEXT,
    role TEXT,
    spec TEXT,
    ability_name TEXT,
    casts INTEGER,
    cpm REAL,
    PRIMARY KEY (report_code, encounter_id, player_name, ability_name)
);

CREATE TABLE tank_survivability (
    report_code TEXT,
    raid_date TEXT,
    encounter_id INTEGER,
    encounter_name TEXT,
    tank_name TEXT,
    class TEXT,
    spec TEXT,
    dmg_taken INTEGER,
    heal_received INTEGER,
    coverage_pct REAL,
    melee_mit_pct REAL,
    melee_crits INTEGER,
    melee_crushes INTEGER,
    early_deaths INTEGER,
    shredded_hits INTEGER,
    top_healers_json TEXT,
    flags_json TEXT,
    PRIMARY KEY (report_code, encounter_id, tank_name)
);

CREATE TABLE healer_details (
    report_code TEXT,
    raid_date TEXT,
    encounter_id INTEGER,
    encounter_name TEXT,
    player_name TEXT,
    class TEXT,
    spec TEXT,
    overall_hps REAL,
    raw_hps REAL,
    best_hps REAL,
    overheal_pct REAL,
    active_pct REAL,
    cpm REAL,
    dispels INTEGER,
    dispel_schools TEXT,
    mana_min_pct REAL,
    mana_med_pct REAL,
    tank_share_pct REAL,
    triage_attempts INTEGER,
    triage_healing INTEGER,
    mana_recovery TEXT,
    top_spells TEXT,
    top_spells_json TEXT,
    PRIMARY KEY (report_code, encounter_id, player_name)
);

CREATE TABLE raid_buffs (
    report_code TEXT,
    raid_date TEXT,
    buff_name TEXT,
    kind TEXT,
    covered INTEGER,
    eligible INTEGER,
    coverage_pct REAL,
    avg_uptime_pct REAL,
    missing_json TEXT,
    low_json TEXT,
    PRIMARY KEY (report_code, buff_name)
);

CREATE TABLE cooldown_usage (
    report_code TEXT,
    raid_date TEXT,
    cooldown_name TEXT,
    category TEXT,
    total_casts INTEGER,
    eligible_count INTEGER,
    high_impact INTEGER,
    buff_note TEXT,
    used_by_json TEXT,
    unused_by_json TEXT,
    PRIMARY KEY (report_code, cooldown_name)
);

CREATE TABLE mvp_awards (
    report_code TEXT,
    raid_date TEXT,
    sort_order INTEGER,
    award TEXT,
    player_name TEXT,
    player_class TEXT,
    player_role TEXT,
    detail TEXT,
    PRIMARY KEY (report_code, sort_order)
);

CREATE TABLE mvp_rankings (
    report_code TEXT,
    raid_date TEXT,
    rank_order INTEGER,
    player_name TEXT,
    class TEXT,
    spec TEXT,
    role TEXT,
    score REAL,
    early_deaths INTEGER,
    total_deaths INTEGER,
    avoidable_dmg INTEGER,
    consume_score INTEGER,
    PRIMARY KEY (report_code, player_name)
);

CREATE TABLE report_priorities (
    report_code TEXT,
    raid_date TEXT,
    priority_rank INTEGER,
    impact TEXT,
    finding_type TEXT,
    encounter_id INTEGER,
    boss_name TEXT,
    ability_name TEXT,
    headline TEXT,
    subdetail TEXT,
    owners_json TEXT,
    owner_text TEXT,
    fix_lines_json TEXT,
    fix_text TEXT,
    debuffs_json TEXT,
    source TEXT,
    PRIMARY KEY (report_code, priority_rank)
);

CREATE TABLE player_actions (
    report_code TEXT,
    raid_date TEXT,
    player_name TEXT,
    class TEXT,
    spec TEXT,
    role TEXT,
    gaps_json TEXT,
    fix_text TEXT,
    PRIMARY KEY (report_code, player_name)
);

CREATE TABLE audits (
    slug TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    kind TEXT NOT NULL,
    audit_date TEXT,
    report_code TEXT,
    encounter_id INTEGER,
    boss_name TEXT,
    player_name TEXT,
    player_class TEXT,
    player_role TEXT,
    author TEXT,
    source_url TEXT,
    scope_summary TEXT,
    summary TEXT,
    created_at TEXT,
    updated_at TEXT
);

CREATE TABLE audit_metrics (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    audit_slug TEXT NOT NULL,
    sort_order INTEGER,
    group_name TEXT,
    label TEXT,
    value TEXT,
    detail TEXT,
    benchmark TEXT,
    tone TEXT
);

CREATE TABLE audit_findings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    audit_slug TEXT NOT NULL,
    sort_order INTEGER,
    impact TEXT,
    category TEXT,
    title TEXT,
    boss_name TEXT,
    ability_name TEXT,
    fight_id INTEGER,
    timestamp_s REAL,
    evidence_json TEXT,
    recommendation TEXT
);

CREATE TABLE audit_priorities (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    audit_slug TEXT NOT NULL,
    sort_order INTEGER,
    title TEXT,
    detail TEXT
);

CREATE TABLE report_annotations (
    id TEXT NOT NULL,
    report_code TEXT NOT NULL,
    encounter_id INTEGER,
    boss_name TEXT,
    player_name TEXT,
    author TEXT,
    tag TEXT,
    title TEXT,
    body TEXT,
    created_at TEXT,
    PRIMARY KEY (report_code, id)
);

CREATE TABLE dispel_summary (
    report_code TEXT NOT NULL,
    raid_date TEXT,
    encounter_id INTEGER NOT NULL,
    encounter_name TEXT,
    ability_name TEXT NOT NULL,
    school TEXT DEFAULT '',
    mode TEXT DEFAULT 'all_capable',
    applications INTEGER DEFAULT 0,
    dispels INTEGER DEFAULT 0,
    self_dispels INTEGER DEFAULT 0,
    deaths INTEGER DEFAULT 0,
    too_fast_s REAL,
    too_slow_s REAL,
    median_delay_s REAL,
    too_fast_count INTEGER DEFAULT 0,
    good_window_count INTEGER DEFAULT 0,
    too_slow_count INTEGER DEFAULT 0,
    eligible_count INTEGER DEFAULT 0,
    fair_share REAL DEFAULT 0.0,
    on_dispel TEXT DEFAULT '',
    explanation TEXT DEFAULT '',
    bozo_count INTEGER DEFAULT 0,
    low_count INTEGER DEFAULT 0,
    praise_count INTEGER DEFAULT 0,
    PRIMARY KEY (report_code, encounter_id, ability_name)
);

CREATE TABLE dispel_participants (
    report_code TEXT NOT NULL,
    raid_date TEXT,
    encounter_id INTEGER NOT NULL,
    encounter_name TEXT,
    ability_name TEXT NOT NULL,
    school TEXT DEFAULT '',
    mode TEXT DEFAULT 'all_capable',
    player_name TEXT NOT NULL,
    class TEXT DEFAULT '',
    spec TEXT DEFAULT '',
    role TEXT DEFAULT '',
    dispels INTEGER DEFAULT 0,
    fast_dispels INTEGER DEFAULT 0,
    self_dispels INTEGER DEFAULT 0,
    eligible INTEGER DEFAULT 0,
    alive_pct REAL,
    status TEXT DEFAULT 'ok',
    detail TEXT DEFAULT '',
    PRIMARY KEY (report_code, encounter_id, ability_name, player_name)
);

CREATE INDEX idx_perf_player_date ON player_performance(player_name, raid_date);
CREATE INDEX idx_deaths_player_date ON deaths(player_name, raid_date);
CREATE INDEX idx_deaths_enc_fight ON deaths(report_code, encounter_id, fight_id);
CREATE INDEX idx_offenders_player_flag ON mechanic_offenders(player_name, flagged);
CREATE INDEX idx_mech_faults_enc ON mechanic_faults(report_code, encounter_id, ability_name);
CREATE INDEX idx_mech_faults_player ON mechanic_faults(player_name, encounter_id);
CREATE INDEX idx_dispel_sum_enc ON dispel_summary(report_code, encounter_id);
CREATE INDEX idx_dispel_part_enc ON dispel_participants(report_code, encounter_id);
CREATE INDEX idx_dispel_part_player_status ON dispel_participants(player_name, status);
CREATE INDEX idx_casts_player_ability ON ability_casts(player_name, ability_name);
CREATE INDEX idx_debuff_casters_report ON raid_debuff_casters(report_code, debuff_name);
CREATE INDEX idx_gear_player_report ON player_gear(player_name, report_code);
CREATE INDEX idx_clumps_enc ON clump_events(report_code, encounter_id);
CREATE INDEX idx_audits_report ON audits(report_code);
CREATE INDEX idx_audits_player ON audits(player_name);
CREATE INDEX idx_annotations_report_enc ON report_annotations(report_code, encounter_id);
"""


# --- Builder helpers -------------------------------------------------------------------------

def _list_report_codes(data_dir: str) -> list[str]:
    if not os.path.isdir(data_dir):
        return []
    codes = [
        d
        for d in os.listdir(data_dir)
        if os.path.isdir(os.path.join(data_dir, d))
        and os.path.isfile(os.path.join(data_dir, d, "manifest.json"))
    ]
    return sorted(codes)


def _raid_date(manifest: dict[str, Any]) -> str:
    start = str(manifest.get("start") or "")
    if len(start) >= 10 and start[4] == "-" and start[7] == "-":
        return start[:10]
    m = re.search(r"(\d{4}-\d{2}-\d{2})", str(manifest.get("label") or ""))
    if m:
        return m.group(1)
    fetched = str(manifest.get("fetched_at") or "")
    return fetched[:10] if len(fetched) >= 10 else ""


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (s or "raid").lower()).strip("-") or "raid"


def _report_slug(manifest: dict[str, Any], code: str) -> str:
    date_s = _raid_date(manifest) or "undated"
    zone_s = _slug(manifest.get("zone") or manifest.get("title") or "raid")
    return f"{date_s}-{zone_s}-{code}"


def _fmt_fatal_chain(dmg_abs: list[dict[str, Any]]) -> str:
    return " + ".join(
        f"{a.get('name', '?')} {int(a.get('total') or 0):,}"
        for a in (dmg_abs or [])[:3]
        if int(a.get("total") or 0) > 0
    )


def _fmt_healer_mana(hm: list[dict[str, Any]]) -> str:
    if not hm:
        return ""
    return " / ".join(
        f"{str(h.get('name', '?')).split()[0]} {float(h.get('mana_pct') or 0):.0f}%"
        for h in hm[:4]
    )


_NON_LINKABLE_SPELL_NAMES = frozenset({"melee", "attack", "falling", "environment", "unknown"})
_SPELL_SIGNAL_KEYS = (
    "abilityIcon",
    "abilityGameID",
    "totalUptime",
    "totalUses",
    "hitCount",
    "tickCount",
    "type",
)


def _walk_collect_ability_icons(
    obj: Any,
    out: dict[str, tuple[str, str]],
    spell_counts: dict[str, collections.Counter[int]] | None = None,
    spell_disp: dict[str, str] | None = None,
) -> None:
    if isinstance(obj, dict):
        name = obj.get("name")
        ic = obj.get("abilityIcon") or obj.get("icon")
        if (
            isinstance(name, str)
            and isinstance(ic, str)
            and name
            and ic
            and ".jpg" in ic
            and ic.strip().lower() != "temp.jpg"
            and not ic.startswith("custom-icon-")
        ):
            clean_name = name.strip()
            low = clean_name.lower()
            out.setdefault(low, (clean_name, ic))
            base = RANK_SUFFIX_RE.sub("", low).strip()
            if base:
                out.setdefault(base, (RANK_SUFFIX_RE.sub("", clean_name).strip(), ic))
        if spell_counts is not None and "slot" not in obj and "itemLevel" not in obj:
            gid = obj.get("guid") or obj.get("gameID")
            if (
                isinstance(name, str)
                and name.strip()
                and isinstance(gid, int)
                and not isinstance(gid, bool)
                and gid >= 10
                and any(k in obj for k in _SPELL_SIGNAL_KEYS)
            ):
                clean_name = name.strip()
                low = clean_name.lower()
                if low not in _NON_LINKABLE_SPELL_NAMES:
                    spell_counts[low][gid] += 1
                    if spell_disp is not None:
                        spell_disp.setdefault(low, clean_name)
                base = RANK_SUFFIX_RE.sub("", low).strip()
                if base and base != low and base not in _NON_LINKABLE_SPELL_NAMES:
                    spell_counts[base][gid] += 1
                    if spell_disp is not None:
                        spell_disp.setdefault(base, RANK_SUFFIX_RE.sub("", clean_name).strip())
        for v in obj.values():
            _walk_collect_ability_icons(v, out, spell_counts, spell_disp)
    elif isinstance(obj, list):
        for v in obj:
            _walk_collect_ability_icons(v, out, spell_counts, spell_disp)


def _ingest_icons_for_report(cur: sqlite3.Cursor, report_dir: str) -> None:
    rows: list[tuple[str, str, str, str]] = []
    rep_path = os.path.join(report_dir, "report.json")
    if os.path.isfile(rep_path):
        try:
            with open(rep_path, encoding="utf-8") as fh:
                rep = json.load(fh)
        except (OSError, json.JSONDecodeError):
            rep = None
        if isinstance(rep, dict):
            z = rep.get("zone") or {}
            if isinstance(z, dict) and z.get("id") and z.get("name"):
                zname = str(z["name"]).strip()
                rows.append(("zone", zname.lower(), zname, str(int(z["id"]))))
            for f in rep.get("fights") or []:
                if isinstance(f, dict) and (f.get("encounterID") or 0) > 0 and f.get("name"):
                    bname = str(f["name"]).strip()
                    rows.append(("boss", bname.lower(), bname, str(int(f["encounterID"]))))

    ability_map: dict[str, tuple[str, str]] = {}
    spell_counts: dict[str, collections.Counter[int]] = collections.defaultdict(collections.Counter)
    spell_disp: dict[str, str] = {}
    for root_dir, dirnames, filenames in os.walk(report_dir):
        if "events" in dirnames:
            dirnames.remove("events")
        for fn in sorted(filenames):
            if not fn.endswith(".json"):
                continue
            fpath = os.path.join(root_dir, fn)
            try:
                with open(fpath, encoding="utf-8") as fh:
                    payload = json.load(fh)
            except (OSError, json.JSONDecodeError):
                continue
            _walk_collect_ability_icons(payload, ability_map, spell_counts, spell_disp)

    for low, (disp, ic) in ability_map.items():
        rows.append(("ability", low, disp, ic))

    for low, counts in spell_counts.items():
        if not counts:
            continue
        best_id = max(counts.items(), key=lambda kv: (kv[1], kv[0]))[0]
        rows.append(("spell_id", low, spell_disp.get(low, low), str(best_id)))

    if rows:
        cur.executemany(
            "INSERT OR IGNORE INTO icons (kind, key_lower, display_name, icon_value) VALUES (?, ?, ?, ?)",
            rows,
        )

    # Collect exact WCL gear icons from players.json (take precedence over static fallback/wowsims)
    item_rows: list[tuple[str, str, str, str]] = []
    players_path = os.path.join(report_dir, "players.json")
    if os.path.isfile(players_path):
        try:
            with open(players_path, encoding="utf-8") as fh:
                players_data = json.load(fh)
        except (OSError, json.JSONDecodeError):
            players_data = []
        if isinstance(players_data, list):
            for pl in players_data:
                if not isinstance(pl, dict):
                    continue
                for g in pl.get("gear") or []:
                    if not isinstance(g, dict):
                        continue
                    ic = str(g.get("icon") or "").strip().lower()
                    if not ic or ic == "temp.jpg" or ic.startswith("custom-icon-") or ".jpg" not in ic:
                        continue
                    iid = g.get("id")
                    nm = str(g.get("name") or "").strip()
                    if iid:
                        item_rows.append(("item_id", str(int(iid)), nm, ic))
                    if nm:
                        item_rows.append(("item_name", nm.lower(), nm, ic))
    if item_rows:
        cur.executemany(
            "INSERT OR REPLACE INTO icons (kind, key_lower, display_name, icon_value) VALUES (?, ?, ?, ?)",
            item_rows,
        )


def _ingest_fallback_icons(cur: sqlite3.Cursor) -> None:
    cur.executemany(
        "INSERT OR IGNORE INTO icons (kind, key_lower, display_name, icon_value) VALUES (?, ?, ?, ?)",
        [("ability", k, k, v) for k, v in FALLBACK_ABILITY_ICONS.items()],
    )


def _ingest_consume_reference(cur: sqlite3.Cursor, ref_dir: str) -> None:
    """Ingest verified consumable icons and BiS/budget recommendations from reference/consumes.json."""
    cur.execute(
        """CREATE TABLE IF NOT EXISTS consume_recommendations (
            subrole TEXT NOT NULL,
            spec TEXT NOT NULL DEFAULT '',
            slot_key TEXT NOT NULL,
            slot_label TEXT NOT NULL,
            sort_order INTEGER NOT NULL DEFAULT 0,
            bis_name TEXT NOT NULL,
            bis_detail TEXT DEFAULT '',
            cheap_name TEXT NOT NULL,
            cheap_detail TEXT DEFAULT '',
            notes TEXT DEFAULT '',
            PRIMARY KEY (subrole, spec, slot_key)
        )"""
    )
    cons_path = os.path.join(ref_dir, "consumes.json")
    cfg = common.load_json(cons_path, {}) or {}
    if not isinstance(cfg, dict):
        return

    icon_map = cfg.get("icons") or {}
    if isinstance(icon_map, dict) and icon_map:
        icon_rows = [
            ("ability", str(name).strip().lower(), str(name).strip(), str(icon).strip())
            for name, icon in icon_map.items()
            if name and icon and str(icon).strip().lower() != "temp.jpg"
        ]
        if icon_rows:
            cur.executemany(
                "INSERT OR IGNORE INTO icons (kind, key_lower, display_name, icon_value) VALUES (?, ?, ?, ?)",
                icon_rows,
            )

    recs = cfg.get("recommendations") or {}
    if not isinstance(recs, dict):
        return
    cur.execute("DELETE FROM consume_recommendations")
    rec_rows: list[tuple[Any, ...]] = []
    for subrole, entries in (recs.get("subroles") or {}).items():
        for e in entries or []:
            if not isinstance(e, dict) or not e.get("slot_key"):
                continue
            rec_rows.append((
                str(subrole).strip(),
                "",
                str(e["slot_key"]).strip(),
                str(e.get("slot_label") or e["slot_key"]).strip(),
                int(e.get("sort_order") or 0),
                str(e.get("bis_name") or "").strip(),
                str(e.get("bis_detail") or "").strip(),
                str(e.get("cheap_name") or "").strip(),
                str(e.get("cheap_detail") or "").strip(),
                str(e.get("notes") or "").strip(),
            ))
    for spec_name, entries in (recs.get("spec_overrides") or {}).items():
        subrole = common.classify_subrole("", str(spec_name), str(spec_name).split("-", 1)[0])
        for e in entries or []:
            if not isinstance(e, dict) or not e.get("slot_key"):
                continue
            rec_rows.append((
                subrole,
                str(spec_name).strip(),
                str(e["slot_key"]).strip(),
                str(e.get("slot_label") or e["slot_key"]).strip(),
                int(e.get("sort_order") or 0),
                str(e.get("bis_name") or "").strip(),
                str(e.get("bis_detail") or "").strip(),
                str(e.get("cheap_name") or "").strip(),
                str(e.get("cheap_detail") or "").strip(),
                str(e.get("notes") or "").strip(),
            ))
    if rec_rows:
        cur.executemany(
            """INSERT OR REPLACE INTO consume_recommendations (
                subrole, spec, slot_key, slot_label, sort_order,
                bis_name, bis_detail, cheap_name, cheap_detail, notes
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            rec_rows,
        )


def get_consume_recommendations(
    conn: sqlite3.Connection,
    subrole: str,
    spec: str = "",
) -> list[dict[str, Any]]:
    """Return merged BiS + budget consumable recommendations from SQLite."""
    if not _has_table(conn, "consume_recommendations"):
        return []
    merged: dict[str, dict[str, Any]] = {}
    if subrole:
        for r in conn.execute(
            "SELECT * FROM consume_recommendations WHERE subrole = ? AND spec = '' ORDER BY sort_order, slot_key",
            (subrole,),
        ).fetchall():
            merged[r["slot_key"]] = dict(r)
    if spec:
        for r in conn.execute(
            "SELECT * FROM consume_recommendations WHERE spec = ? ORDER BY sort_order, slot_key",
            (spec,),
        ).fetchall():
            merged[r["slot_key"]] = dict(r)
    return sorted(merged.values(), key=lambda x: (int(x.get("sort_order") or 0), str(x.get("slot_key") or "")))


def _ingest_reference_rules(cur: sqlite3.Cursor, ref_dir: str) -> None:
    """Populate encounter_rules, mechanic_rules, and mechanic_links from reference/encounters/."""
    cur.execute("DELETE FROM mechanic_links")
    cur.execute("DELETE FROM mechanic_rules")
    cur.execute("DELETE FROM encounter_rules")
    enc_dir = os.path.join(ref_dir, "encounters")
    if not os.path.isdir(enc_dir):
        return

    curated_by_eid: dict[int, dict[str, Any]] = {}
    for path in sorted(glob.glob(os.path.join(enc_dir, "*.json"))):
        cfg = common.load_json(path)
        if isinstance(cfg, dict) and cfg.get("encounter_id"):
            curated_by_eid[int(cfg["encounter_id"])] = cfg

    baseline_by_eid: dict[int, dict[str, Any]] = {}
    bl_dir = os.path.join(enc_dir, "baselines")
    if os.path.isdir(bl_dir):
        for path in sorted(glob.glob(os.path.join(bl_dir, "*.json"))):
            bl = common.load_json(path)
            if isinstance(bl, dict):
                eid = bl.get("encounter_id")
                if not eid:
                    stem = os.path.splitext(os.path.basename(path))[0]
                    eid = int(stem) if stem.isdigit() else None
                if eid:
                    baseline_by_eid[int(eid)] = bl

    all_eids = sorted(set(curated_by_eid.keys()) | set(baseline_by_eid.keys()))
    enc_rows = []
    mech_rows = []
    link_rows = []
    for eid in all_eids:
        cfg = curated_by_eid.get(eid)
        bl = baseline_by_eid.get(eid)
        ts = (cfg or {}).get("tank_swap_debuff") or {}
        name = (cfg or {}).get("name") or (bl or {}).get("encounter_name") or (bl or {}).get("name") or f"Encounter {eid}"
        zone = (cfg or {}).get("zone") or (bl or {}).get("zone") or ""
        notes = (cfg or {}).get("analysis_notes") or []
        enc_rows.append((
            eid,
            name,
            zone,
            (cfg or {}).get("raid_size"),
            (cfg or {}).get("target_kill_duration_s"),
            (cfg or {}).get("summary") or "",
            ts.get("name") or "",
            ts.get("max_safe_stacks"),
            ts.get("explanation") or "",
            json.dumps(notes, ensure_ascii=False),
            1 if cfg else 0,
            1 if bl else 0,
        ))
        curated_meta = {
            (m.get("name") or "").lower(): m
            for m in ((cfg or {}).get("mechanics") or [])
            if m.get("name")
        }
        merged = mech_mod._merged_rules(cfg, bl)
        for r in merged:
            cm = curated_meta.get(r["name"].lower()) or {}
            fr = r.get("fault_rule") if isinstance(r.get("fault_rule"), dict) else {}
            ds = r.get("dispel") if isinstance(r.get("dispel"), dict) else {}
            spell_ids = sorted(int(x) for x in (r.get("ids") or []))
            mech_rows.append((
                eid,
                r["name"],
                r.get("classification") or "",
                str(r.get("mechanic_kind") or cm.get("mechanic_kind") or ""),
                json.dumps(spell_ids),
                r.get("applies_to") or "",
                r.get("spread_yards"),
                cm.get("school") or "",
                1 if cm.get("armor_shred_check") else 0,
                1 if cm.get("boss_distance_check") else 0,
                round(float(r.get("base_nt_dpm") or 0.0), 1),
                round(float(r.get("base_nt_pull") or 0.0), 1),
                round(float(r.get("base_tank_dpm") or 0.0), 1),
                round(float(r.get("base_hit_pct") or 0.0), 1),
                r.get("how_to_fix") or "",
                str(r.get("description") or cm.get("description") or ""),
                str(r.get("description_source") or cm.get("description_source") or ""),
                r.get("source") or "",
                str(fr.get("type") or ""),
                str(fr.get("label_singular") or ""),
                str(fr.get("label_plural") or ""),
                json.dumps(fr, ensure_ascii=False) if fr else "{}",
                str(ds.get("school") or ""),
                str(ds.get("mode") or ""),
                float(ds["too_fast_s"]) if ds.get("too_fast_s") is not None else None,
                float(ds["too_slow_s"]) if ds.get("too_slow_s") is not None else None,
                str(ds.get("on_dispel") or ""),
                json.dumps(ds, ensure_ascii=False) if ds else "{}",
            ))
            for tr in r.get("triggers") or []:
                if not isinstance(tr, dict):
                    continue
                ev_name = str(tr.get("event") or "").strip()
                tgt = str(tr.get("target") or "").strip()
                if not (ev_name and tgt):
                    continue
                link_rows.append((
                    eid,
                    r["name"],
                    ev_name,
                    tgt,
                    str(tr.get("target_kind") or "spell").strip() or "spell",
                    float(tr["delay_s"]) if tr.get("delay_s") is not None else None,
                    str(tr.get("notes") or ""),
                ))
    cur.executemany(
        """INSERT OR REPLACE INTO encounter_rules (
            encounter_id, name, zone, raid_size, target_kill_duration_s, summary,
            tank_swap_ability, tank_swap_max_stacks, tank_swap_explanation,
            analysis_notes_json, has_curated, has_baseline
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        enc_rows,
    )
    cur.executemany(
        """INSERT OR REPLACE INTO mechanic_rules (
            encounter_id, ability_name, classification, mechanic_kind, spell_ids_json,
            applies_to, spread_yards, school, armor_shred_check, boss_distance_check,
            base_nt_dpm, base_nt_pull, base_tank_dpm, base_hit_pct, how_to_fix,
            description, description_source, source,
            fault_type, fault_label_singular, fault_label_plural, fault_config_json,
            dispel_school, dispel_mode, dispel_too_fast_s, dispel_too_slow_s, dispel_on_dispel, dispel_config_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        mech_rows,
    )
    if link_rows:
        cur.executemany(
            """INSERT OR REPLACE INTO mechanic_links (
                encounter_id, source_ability, trigger_event, target_ability,
                target_kind, delay_s, notes
            ) VALUES (?, ?, ?, ?, ?, ?, ?)""",
            link_rows,
        )


def validate_encounter_rules(ref_dir: str = common.REF_DIR) -> list[str]:
    """Validate all curated encounter rule JSON files under reference/encounters/."""
    enc_dir = os.path.join(ref_dir, "encounters")
    if not os.path.isdir(enc_dir):
        return [f"Missing directory: {enc_dir}"]
    bl_dir = os.path.join(enc_dir, "baselines")
    valid_cls = set(mech_mod.MECHANIC_CLASSIFICATIONS)
    valid_kinds = set(mech_mod.MECHANIC_KINDS)
    valid_desc_src = set(mech_mod.DESCRIPTION_SOURCES)
    valid_events = set(mech_mod.TRIGGER_EVENTS)
    valid_target_kinds = set(mech_mod.TRIGGER_TARGET_KINDS)
    valid_dispel_tokens = set(mech_mod.DISPEL_SCHOOL_TOKENS)
    valid_fault_types = {"trigger_unit_melee", "chain_jump", "debuff_splash"}
    valid_applies = {"all", "non_tanks", "tanks"}

    errors: list[str] = []
    for path in sorted(glob.glob(os.path.join(enc_dir, "*.json"))):
        fname = os.path.basename(path)
        try:
            with open(path, encoding="utf-8") as fh:
                cfg = json.load(fh)
        except (OSError, json.JSONDecodeError) as e:
            errors.append(f"{fname}: invalid JSON: {e}")
            continue
        if not isinstance(cfg, dict):
            errors.append(f"{fname}: root must be a JSON object")
            continue
        eid = cfg.get("encounter_id")
        if not isinstance(eid, int) or isinstance(eid, bool) or eid <= 0:
            errors.append(f"{fname}: invalid or missing integer encounter_id")
            continue
        if not str(cfg.get("name") or "").strip():
            errors.append(f"{fname}: missing non-empty name")

        bl = common.load_json(os.path.join(bl_dir, f"{eid}.json"), {}) or {}
        known_targets: set[str] = set()
        for nm in (bl.get("abilities") or {}):
            if nm:
                known_targets.add(str(nm).strip().lower())
        for key in ("tank_swap_debuff", "stacking_penalty_debuff"):
            obj = cfg.get(key)
            if isinstance(obj, dict) and obj.get("name"):
                known_targets.add(str(obj["name"]).strip().lower())

        mechs = cfg.get("mechanics")
        if mechs is None:
            mechs = []
        if not isinstance(mechs, list):
            errors.append(f"{fname}: mechanics must be a list")
            continue

        seen_names: set[str] = set()
        for idx, m in enumerate(mechs):
            if not isinstance(m, dict):
                errors.append(f"{fname}: mechanics[{idx}] must be an object")
                continue
            mname = str(m.get("name") or "").strip()
            if not mname:
                errors.append(f"{fname}: mechanics[{idx}] missing name")
                continue
            mlow = mname.lower()
            if mlow in seen_names:
                errors.append(f"{fname}: duplicate mechanic name {mname!r}")
            seen_names.add(mlow)
            known_targets.add(mlow)

        for idx, m in enumerate(mechs):
            if not isinstance(m, dict):
                continue
            mname = str(m.get("name") or f"mechanics[{idx}]").strip()
            ctx = f"{fname} [{mname}]"

            cls = m.get("classification")
            if cls is not None and cls not in valid_cls:
                errors.append(f"{ctx}: invalid classification {cls!r}")

            app = m.get("applies_to")
            if app is not None and app not in valid_applies:
                errors.append(f"{ctx}: invalid applies_to {app!r}")

            mids = m.get("ids")
            if mids is not None:
                if not isinstance(mids, list) or not all(isinstance(x, int) and not isinstance(x, bool) for x in mids):
                    errors.append(f"{ctx}: ids must be a list of integers")

            mkind = m.get("mechanic_kind")
            if mkind is not None and mkind != "" and mkind not in valid_kinds:
                errors.append(f"{ctx}: invalid mechanic_kind {mkind!r}")

            desc = str(m.get("description") or "").strip()
            dsrc = str(m.get("description_source") or "").strip()
            if desc and not dsrc:
                errors.append(f"{ctx}: description requires description_source")
            if dsrc and dsrc not in valid_desc_src:
                errors.append(f"{ctx}: invalid description_source {dsrc!r}")

            fr = m.get("fault_rule")
            fr_type = ""
            if fr is not None:
                if not isinstance(fr, dict) or fr.get("type") not in valid_fault_types:
                    errors.append(f"{ctx}: invalid fault_rule.type {(fr or {}).get('type') if isinstance(fr, dict) else fr!r}")
                else:
                    fr_type = str(fr["type"])

            dspec = m.get("dispel")
            has_dispel = False
            dispel_fast = 0.0
            if dspec is not None:
                if not isinstance(dspec, dict):
                    errors.append(f"{ctx}: dispel must be an object")
                else:
                    has_dispel = True
                    school_str = str(dspec.get("school") or "").strip()
                    if not school_str:
                        errors.append(f"{ctx}: dispel.school is required")
                    else:
                        for tok in school_str.split("/"):
                            if tok.strip() not in valid_dispel_tokens:
                                errors.append(f"{ctx}: invalid dispel.school token {tok.strip()!r}")
                    dmode = dspec.get("mode")
                    if dmode is not None and str(dmode).strip().lower() not in mech_mod.DISPEL_MODES:
                        errors.append(f"{ctx}: invalid dispel.mode {dmode!r} (expected one of {mech_mod.DISPEL_MODES})")
                    dexcl = dspec.get("exclude_roles")
                    if dexcl is not None and (not isinstance(dexcl, list) or not all(isinstance(x, str) for x in dexcl)):
                        errors.append(f"{ctx}: dispel.exclude_roles must be a list of strings")
                    dmin = dspec.get("min_apps_to_flag")
                    if dmin is not None and (not isinstance(dmin, int) or isinstance(dmin, bool) or dmin < 1):
                        errors.append(f"{ctx}: dispel.min_apps_to_flag must be an integer >= 1")
                    tf = dspec.get("too_fast_s", 0.0)
                    ts = dspec.get("too_slow_s")
                    if not isinstance(tf, (int, float)) or isinstance(tf, bool) or tf < 0:
                        errors.append(f"{ctx}: dispel.too_fast_s must be a number >= 0")
                    else:
                        dispel_fast = float(tf)
                    if not isinstance(ts, (int, float)) or isinstance(ts, bool) or ts < 0:
                        errors.append(f"{ctx}: dispel.too_slow_s must be a number >= 0 (0 disables slow warnings)")
                    elif ts > 0 and isinstance(tf, (int, float)) and not isinstance(tf, bool) and ts < tf:
                        errors.append(f"{ctx}: dispel.too_slow_s ({ts}) must be >= too_fast_s ({tf})")
                    dids = dspec.get("ids")
                    if dids is not None:
                        if not isinstance(dids, list) or not dids or not all(isinstance(x, int) and not isinstance(x, bool) for x in dids):
                            errors.append(f"{ctx}: dispel.ids must be a non-empty list of integers")
                    elif not (isinstance(mids, list) and mids):
                        errors.append(f"{ctx}: dispel requires dispel.ids or mechanic ids")

            triggers = m.get("triggers")
            trigger_events: set[str] = set()
            if triggers is not None:
                if not isinstance(triggers, list):
                    errors.append(f"{ctx}: triggers must be a list")
                else:
                    for tidx, tr in enumerate(triggers):
                        if not isinstance(tr, dict):
                            errors.append(f"{ctx}: triggers[{tidx}] must be an object")
                            continue
                        tev = str(tr.get("event") or "").strip()
                        ttgt = str(tr.get("target") or "").strip()
                        tkind = str(tr.get("target_kind") or "spell").strip()
                        if tev not in valid_events:
                            errors.append(f"{ctx}: triggers[{tidx}] invalid event {tev!r}")
                        else:
                            trigger_events.add(tev)
                        if not ttgt:
                            errors.append(f"{ctx}: triggers[{tidx}] missing target")
                        if tkind not in valid_target_kinds:
                            errors.append(f"{ctx}: triggers[{tidx}] invalid target_kind {tkind!r}")
                        if ttgt and tkind in ("spell", "hazard") and ttgt.lower() not in known_targets:
                            errors.append(f"{ctx}: triggers[{tidx}] target {ttgt!r} ({tkind}) not found in encounter mechanics/baseline/debuffs")
                        delay_s = tr.get("delay_s")
                        if delay_s is not None and (not isinstance(delay_s, (int, float)) or isinstance(delay_s, bool) or delay_s < 0):
                            errors.append(f"{ctx}: triggers[{tidx}] delay_s must be a number >= 0")

            # Cross-field behavioral invariants
            if mkind == "dispel_drops_hazard":
                if "on_dispel" not in trigger_events:
                    errors.append(f"{ctx}: mechanic_kind 'dispel_drops_hazard' requires an on_dispel trigger")
                if not has_dispel or dispel_fast <= 0:
                    errors.append(f"{ctx}: mechanic_kind 'dispel_drops_hazard' requires dispel with too_fast_s > 0")
            elif mkind == "dispel_bomb":
                if not has_dispel and fr_type != "debuff_splash":
                    errors.append(f"{ctx}: mechanic_kind 'dispel_bomb' requires dispel or fault_rule.type='debuff_splash'")
                if has_dispel and fr_type != "debuff_splash" and "on_dispel" not in trigger_events:
                    errors.append(f"{ctx}: mechanic_kind 'dispel_bomb' with dispel requires an on_dispel trigger")
            elif mkind == "expire_bomb":
                if "on_expire" not in trigger_events and fr_type != "debuff_splash":
                    errors.append(f"{ctx}: mechanic_kind 'expire_bomb' requires an on_expire trigger or fault_rule.type='debuff_splash'")

    errors.extend(_validate_wowsims_buff_rules(ref_dir))
    return errors


def _validate_wowsims_buff_rules(ref_dir: str) -> list[str]:
    """Cross-check cooldowns.json and raid_debuffs.json links against reference/wowsims/{buffs,debuffs}.json."""
    errors: list[str] = []
    ws_buffs = common.load_json(os.path.join(ref_dir, "wowsims", "buffs.json"))
    ws_debuffs = common.load_json(os.path.join(ref_dir, "wowsims", "debuffs.json"))
    if isinstance(ws_buffs, dict) and ws_buffs:
        b_groups = ws_buffs.get("exclusivity_groups") or {}
        r_groups = ws_buffs.get("resistance_groups") or {}
        cooldowns = common.load_json(os.path.join(ref_dir, "cooldowns.json"), {}) or {}
        for rb in cooldowns.get("raid_buffs") or []:
            nm = rb.get("name") or "?"
            wcat = rb.get("wowsims_category")
            if wcat and wcat not in b_groups:
                errors.append(f"cooldowns.json raid_buff {nm!r}: wowsims_category {wcat!r} not in wowsims/buffs.json exclusivity_groups")
            rsch = rb.get("wowsims_resistance_school")
            if rsch and rsch not in r_groups:
                errors.append(f"cooldowns.json raid_buff {nm!r}: wowsims_resistance_school {rsch!r} not in wowsims/buffs.json resistance_groups")
    if isinstance(ws_debuffs, dict) and ws_debuffs:
        d_groups = ws_debuffs.get("exclusivity_groups") or {}
        rdeb = common.load_json(os.path.join(ref_dir, "raid_debuffs.json"), {}) or {}
        for rd in rdeb.get("debuffs") or []:
            nm = rd.get("name") or "?"
            wcat = rd.get("wowsims_category")
            if wcat and wcat not in d_groups:
                errors.append(f"raid_debuffs.json debuff {nm!r}: wowsims_category {wcat!r} not in wowsims/debuffs.json exclusivity_groups")
    return errors


def _normalize_zone_key(name: str) -> str:
    """Normalize zone name so 'Barrow Deeps' matches 'The Barrow Deeps'."""
    s = (name or "").strip().lower()
    if s.startswith("the "):
        s = s[4:]
    return s


def _table_cols(conn_or_cur: sqlite3.Connection | sqlite3.Cursor, table: str) -> set[str]:
    """Return column names using sqlite_master (safe under SQLITE_PRAGMA-denying RO authorizer)."""
    row = conn_or_cur.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (table,)
    ).fetchone()
    if not row or not row[0]:
        return set()
    raw_sql = str(row[0])
    inner = raw_sql[raw_sql.find("(") + 1 : raw_sql.rfind(")")] if "(" in raw_sql and ")" in raw_sql else ""
    inner = re.split(r",\s*(?:PRIMARY|UNIQUE|FOREIGN|CHECK|CONSTRAINT)\b", inner, maxsplit=1, flags=re.I)[0]
    cols: set[str] = set()
    for part in inner.split(","):
        toks = part.strip().split()
        if toks:
            cols.add(toks[0].strip('"`[]'))
    return cols


def _has_table(conn_or_cur: sqlite3.Connection | sqlite3.Cursor, table: str) -> bool:
    return bool(
        conn_or_cur.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
        ).fetchone()
    )


def _ingest_wowsims_reference(cur: sqlite3.Cursor, ref_dir: str) -> None:
    """Populate sim_* tables (items, enchants, consumables, zones, encounters, presets) from reference/wowsims/."""
    cur.executescript(
        """
        CREATE TABLE IF NOT EXISTS sim_items (
            item_id INTEGER PRIMARY KEY, name TEXT, slot INTEGER, slot_name TEXT,
            quality INTEGER, ilvl INTEGER, phase INTEGER, set_name TEXT, source TEXT,
            icon TEXT DEFAULT '', stats_json TEXT, area_stats_json TEXT DEFAULT '[]'
        );
        CREATE TABLE IF NOT EXISTS sim_enchants (
            effect_id INTEGER NOT NULL, name TEXT NOT NULL, item_id INTEGER, spell_id INTEGER,
            slot INTEGER, slot_name TEXT, extra_slots_json TEXT, quality INTEGER, phase INTEGER,
            stats_json TEXT, source TEXT, PRIMARY KEY (effect_id, name)
        );
        CREATE TABLE IF NOT EXISTS sim_consumables (
            item_id INTEGER PRIMARY KEY, name TEXT, category TEXT, lvl INTEGER,
            buff_id INTEGER, temp_enchant_id INTEGER, stats_json TEXT,
            zone_stats_json TEXT DEFAULT '[]', mob_type_stats_json TEXT DEFAULT '[]',
            group_key TEXT DEFAULT '', group_name TEXT DEFAULT '',
            counts_with_elixirs INTEGER DEFAULT 0, stacks_with_elixirs INTEGER DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS sim_buffs (
            field TEXT PRIMARY KEY, scope TEXT, label TEXT, spell_id INTEGER, cast_id INTEGER,
            rank_spell_ids_json TEXT DEFAULT '[]', owner_class TEXT DEFAULT '', kind TEXT DEFAULT 'plain',
            deprecated INTEGER DEFAULT 0, category TEXT DEFAULT '', shared_category TEXT DEFAULT '',
            elixir_category TEXT DEFAULT '', single_aura INTEGER DEFAULT 0, stats_json TEXT DEFAULT '[]',
            resistance_schools_json TEXT DEFAULT '[]', overwrites_stats_json TEXT DEFAULT '{}'
        );
        CREATE TABLE IF NOT EXISTS sim_debuffs (
            field TEXT PRIMARY KEY, label TEXT, spell_id INTEGER, cast_id INTEGER,
            owner_class TEXT DEFAULT '', kind TEXT DEFAULT 'plain', category TEXT DEFAULT '',
            single_aura INTEGER DEFAULT 0, stats_json TEXT DEFAULT '[]'
        );
        CREATE TABLE IF NOT EXISTS sim_zones (
            zone_id INTEGER PRIMARY KEY, name TEXT NOT NULL, instance_type INTEGER DEFAULT 0,
            parent_zone_id INTEGER DEFAULT 0, area_types_json TEXT DEFAULT '[]',
            area_type_names_json TEXT DEFAULT '[]'
        );
        CREATE TABLE IF NOT EXISTS sim_encounters (
            path TEXT PRIMARY KEY, category TEXT, name TEXT NOT NULL, is_template INTEGER DEFAULT 0,
            zone_id INTEGER DEFAULT 0, zone_name TEXT, npc_id INTEGER DEFAULT 0, level INTEGER DEFAULT 0,
            mob_type INTEGER DEFAULT 0, mob_type_name TEXT, creature_family INTEGER DEFAULT 0,
            creature_family_name TEXT, health INTEGER DEFAULT 0, armor INTEGER DEFAULT 0,
            attack_power REAL DEFAULT 0.0, min_base_damage REAL DEFAULT 0.0, damage_spread REAL DEFAULT 0.0,
            swing_speed REAL DEFAULT 0.0, creature_melee_damage_mod REAL DEFAULT 0.0,
            parry_haste INTEGER DEFAULT 0, can_crush INTEGER DEFAULT 0, dual_wield INTEGER DEFAULT 0,
            bleed_immune INTEGER DEFAULT 0, mounted INTEGER DEFAULT 0, suppress_dodge INTEGER DEFAULT 0,
            healing_model_json TEXT, adds_json TEXT DEFAULT '[]',
            target_inputs_json TEXT DEFAULT '[]', raw_targets_json TEXT DEFAULT '[]'
        );
        CREATE TABLE IF NOT EXISTS sim_presets (
            wcl_spec TEXT NOT NULL, preset_name TEXT NOT NULL, tier TEXT, wcl_slot INTEGER NOT NULL,
            slot_name TEXT, item_id INTEGER, item_name TEXT, ilvl INTEGER, enchant_id INTEGER,
            enchant_name TEXT, source_file TEXT, PRIMARY KEY (wcl_spec, preset_name, wcl_slot)
        );
        CREATE TABLE IF NOT EXISTS sim_stat_weights (
            wcl_spec TEXT NOT NULL, stat_key TEXT NOT NULL,
            dps_per_pt REAL NOT NULL DEFAULT 0.0, pct_dps_per_pt REAL NOT NULL DEFAULT 0.0,
            base_dps REAL NOT NULL DEFAULT 0.0, PRIMARY KEY (wcl_spec, stat_key)
        );
        CREATE TABLE IF NOT EXISTS player_gear_sim (
            player_name TEXT NOT NULL, spec TEXT NOT NULL, report_code TEXT,
            slot TEXT NOT NULL, equipped_item_id INTEGER, target_item_id INTEGER NOT NULL,
            base_dps REAL NOT NULL DEFAULT 0.0, cand_dps REAL NOT NULL DEFAULT 0.0,
            delta_dps REAL NOT NULL DEFAULT 0.0, delta_pct REAL NOT NULL DEFAULT 0.0,
            iterations INTEGER NOT NULL DEFAULT 0, wowsims_version TEXT, gear_hash TEXT,
            clears_offhand INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (player_name, spec, slot, target_item_id)
        );
        CREATE INDEX IF NOT EXISTS idx_player_gear_sim_player ON player_gear_sim (player_name, spec);
        CREATE INDEX IF NOT EXISTS idx_sim_zones_name ON sim_zones (name COLLATE NOCASE);
        CREATE INDEX IF NOT EXISTS idx_sim_encounters_name ON sim_encounters (name COLLATE NOCASE);
        CREATE INDEX IF NOT EXISTS idx_sim_buffs_cat ON sim_buffs (category);
        CREATE INDEX IF NOT EXISTS idx_sim_debuffs_cat ON sim_debuffs (category);
        """
    )
    # In-place migrations for pre-existing DBs
    item_cols = _table_cols(cur, "sim_items")
    if "area_stats_json" not in item_cols:
        cur.execute("ALTER TABLE sim_items ADD COLUMN area_stats_json TEXT DEFAULT '[]'")
    if "icon" not in item_cols:
        cur.execute("ALTER TABLE sim_items ADD COLUMN icon TEXT DEFAULT ''")
    cons_cols = _table_cols(cur, "sim_consumables")
    if "zone_stats_json" not in cons_cols:
        cur.execute("ALTER TABLE sim_consumables ADD COLUMN zone_stats_json TEXT DEFAULT '[]'")
    if "mob_type_stats_json" not in cons_cols:
        cur.execute("ALTER TABLE sim_consumables ADD COLUMN mob_type_stats_json TEXT DEFAULT '[]'")
    if "group_key" not in cons_cols:
        cur.execute("ALTER TABLE sim_consumables ADD COLUMN group_key TEXT DEFAULT ''")
    if "group_name" not in cons_cols:
        cur.execute("ALTER TABLE sim_consumables ADD COLUMN group_name TEXT DEFAULT ''")
    if "counts_with_elixirs" not in cons_cols:
        cur.execute("ALTER TABLE sim_consumables ADD COLUMN counts_with_elixirs INTEGER DEFAULT 0")
    if "stacks_with_elixirs" not in cons_cols:
        cur.execute("ALTER TABLE sim_consumables ADD COLUMN stacks_with_elixirs INTEGER DEFAULT 0")
    pr_cols = _table_cols(cur, "player_readiness")
    if pr_cols and "consume_notes" not in pr_cols:
        cur.execute("ALTER TABLE player_readiness ADD COLUMN consume_notes TEXT DEFAULT ''")
    if pr_cols and "slot_uptimes_json" not in pr_cols:
        cur.execute("ALTER TABLE player_readiness ADD COLUMN slot_uptimes_json TEXT DEFAULT '{}'")
    if pr_cols and "buff_uptimes_json" not in pr_cols:
        cur.execute("ALTER TABLE player_readiness ADD COLUMN buff_uptimes_json TEXT DEFAULT '[]'")

    for tbl in ("sim_items", "sim_enchants", "sim_consumables", "sim_buffs", "sim_debuffs", "sim_zones", "sim_encounters", "sim_presets", "sim_stat_weights", "player_gear_sim"):
        cur.execute(f"DELETE FROM {tbl}")

    ws_dir = os.path.join(ref_dir, "wowsims")
    if not os.path.isdir(ws_dir):
        return

    items = common.load_json(os.path.join(ws_dir, "items.json"), []) or []
    cur.executemany(
        """INSERT OR REPLACE INTO sim_items (
            item_id, name, slot, slot_name, quality, ilvl, phase, set_name, source, icon, stats_json, area_stats_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        [
            (
                int(it["id"]),
                it.get("name") or "",
                it.get("slot"),
                it.get("slot_name") or "",
                int(it.get("quality") or 0),
                int(it.get("ilvl") or 0),
                int(it.get("phase") or 0),
                it.get("set_name") or "",
                _normalize_item_source(int(it["id"]), str(it.get("source") or "")),
                it.get("icon") or "",
                json.dumps(it.get("stats") or {}, sort_keys=True),
                json.dumps(it.get("area_stats") or [], sort_keys=True),
            )
            for it in items
            if it.get("id")
        ],
    )
    sim_icon_rows: list[tuple[str, str, str, str]] = []
    for it in items:
        iid = it.get("id")
        ic = str(it.get("icon") or "").strip().lower()
        if not iid or not ic or ic == "temp.jpg":
            continue
        nm = str(it.get("name") or "").strip()
        sim_icon_rows.append(("item_id", str(int(iid)), nm, ic))
        if nm:
            sim_icon_rows.append(("item_name", nm.lower(), nm, ic))
    if sim_icon_rows:
        cur.executemany(
            "INSERT OR IGNORE INTO icons (kind, key_lower, display_name, icon_value) VALUES (?, ?, ?, ?)",
            sim_icon_rows,
        )

    enchants = common.load_json(os.path.join(ws_dir, "enchants.json"), []) or []
    cur.executemany(
        """INSERT OR REPLACE INTO sim_enchants (
            effect_id, name, item_id, spell_id, slot, slot_name,
            extra_slots_json, quality, phase, stats_json, source
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        [
            (
                int(e["effect_id"]),
                e.get("name") or "",
                e.get("item_id"),
                e.get("spell_id"),
                e.get("slot"),
                e.get("slot_name") or "",
                json.dumps(e.get("extra_slots") or []),
                int(e.get("quality") or 0),
                int(e.get("phase") or 0),
                json.dumps(e.get("stats") or {}, sort_keys=True),
                e.get("source") or "",
            )
            for e in enchants
            if e.get("effect_id") and e.get("name")
        ],
    )

    consumables = common.load_json(os.path.join(ws_dir, "consumables.json"), []) or []
    cur.executemany(
        """INSERT OR REPLACE INTO sim_consumables (
            item_id, name, category, lvl, buff_id, temp_enchant_id, stats_json,
            zone_stats_json, mob_type_stats_json, group_key, group_name,
            counts_with_elixirs, stacks_with_elixirs
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        [
            (
                int(c["item_id"]),
                c.get("name") or "",
                c.get("category") or "",
                int(c.get("lvl") or 0),
                c.get("buff_id"),
                c.get("temp_enchant_id"),
                json.dumps(c.get("stats") or {}, sort_keys=True),
                json.dumps(c.get("zone_stats") or [], sort_keys=True),
                json.dumps(c.get("mob_type_stats") or [], sort_keys=True),
                c.get("group_key") or "",
                c.get("group_name") or "",
                1 if c.get("counts_with_elixirs") else 0,
                1 if c.get("stacks_with_elixirs") else 0,
            )
            for c in consumables
            if c.get("item_id")
        ],
    )

    ws_buffs = common.load_json(os.path.join(ws_dir, "buffs.json"), {}) or {}
    buff_entries = ws_buffs.get("entries") or [] if isinstance(ws_buffs, dict) else []
    if buff_entries:
        cur.executemany(
            """INSERT OR REPLACE INTO sim_buffs (
                field, scope, label, spell_id, cast_id, rank_spell_ids_json,
                owner_class, kind, deprecated, category, shared_category,
                elixir_category, single_aura, stats_json, resistance_schools_json,
                overwrites_stats_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            [
                (
                    str(b["field"]),
                    b.get("scope") or "",
                    b.get("label") or "",
                    b.get("spell_id"),
                    b.get("cast_id"),
                    json.dumps(b.get("rank_spell_ids") or []),
                    b.get("owner_class") or "",
                    b.get("kind") or "plain",
                    1 if b.get("deprecated") else 0,
                    b.get("category") or "",
                    b.get("shared_category") or "",
                    b.get("elixir_category") or "",
                    1 if b.get("single_aura") else 0,
                    json.dumps(b.get("stats") or []),
                    json.dumps(b.get("resistance_schools") or []),
                    json.dumps(b.get("overwrites_stats") or {}, sort_keys=True),
                )
                for b in buff_entries
                if b.get("field")
            ],
        )

    ws_debuffs = common.load_json(os.path.join(ws_dir, "debuffs.json"), {}) or {}
    debuff_entries = ws_debuffs.get("entries") or [] if isinstance(ws_debuffs, dict) else []
    if debuff_entries:
        cur.executemany(
            """INSERT OR REPLACE INTO sim_debuffs (
                field, label, spell_id, cast_id, owner_class, kind,
                category, single_aura, stats_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            [
                (
                    str(d["field"]),
                    d.get("label") or "",
                    d.get("spell_id"),
                    d.get("cast_id"),
                    d.get("owner_class") or "",
                    d.get("kind") or "plain",
                    d.get("category") or "",
                    1 if d.get("single_aura") else 0,
                    json.dumps(d.get("stats") or []),
                )
                for d in debuff_entries
                if d.get("field")
            ],
        )

    zones = common.load_json(os.path.join(ws_dir, "zones.json"), []) or []
    cur.executemany(
        """INSERT OR REPLACE INTO sim_zones (
            zone_id, name, instance_type, parent_zone_id, area_types_json, area_type_names_json
        ) VALUES (?, ?, ?, ?, ?, ?)""",
        [
            (
                int(z["id"]),
                z.get("name") or "",
                int(z.get("instance_type") or 0),
                int(z.get("parent_zone_id") or 0),
                json.dumps(z.get("area_types") or []),
                json.dumps(z.get("area_type_names") or []),
            )
            for z in zones
            if z.get("id")
        ],
    )

    encounters = common.load_json(os.path.join(ws_dir, "encounters.json"), []) or []
    cur.executemany(
        """INSERT OR REPLACE INTO sim_encounters (
            path, category, name, is_template, zone_id, zone_name, npc_id, level,
            mob_type, mob_type_name, creature_family, creature_family_name,
            health, armor, attack_power, min_base_damage, damage_spread, swing_speed,
            creature_melee_damage_mod, parry_haste, can_crush, dual_wield, bleed_immune,
            mounted, suppress_dodge, healing_model_json, adds_json, target_inputs_json,
            raw_targets_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        [
            (
                str(ec["path"]),
                ec.get("category") or "",
                ec.get("name") or "",
                1 if ec.get("is_template") else 0,
                int(ec.get("zone_id") or 0),
                ec.get("zone_name") or "",
                int(ec.get("npc_id") or 0),
                int(ec.get("level") or 0),
                int(ec.get("mob_type") or 0),
                ec.get("mob_type_name") or "",
                int(ec.get("creature_family") or 0),
                ec.get("creature_family_name") or "",
                int(ec.get("health") or 0),
                int(ec.get("armor") or 0),
                float(ec.get("attack_power") or 0.0),
                float(ec.get("min_base_damage") or 0.0),
                float(ec.get("damage_spread") or 0.0),
                float(ec.get("swing_speed") or 0.0),
                float(ec.get("creature_melee_damage_mod") or 0.0),
                1 if ec.get("parry_haste") else 0,
                1 if ec.get("can_crush") else 0,
                1 if ec.get("dual_wield") else 0,
                1 if ec.get("bleed_immune") else 0,
                1 if ec.get("mounted") else 0,
                1 if ec.get("suppress_dodge") else 0,
                json.dumps(ec["healing_model"], sort_keys=True) if ec.get("healing_model") else None,
                json.dumps(ec.get("adds") or [], sort_keys=True),
                json.dumps(ec.get("target_inputs") or []),
                json.dumps(ec.get("raw_targets") or []),
            )
            for ec in encounters
            if ec.get("path")
        ],
    )

    presets = common.load_json(os.path.join(ws_dir, "presets.json"), []) or []
    p_rows = []
    for pr in presets:
        wspec = pr.get("wcl_spec") or ""
        pname = pr.get("preset_name") or ""
        tier = pr.get("tier") or "bis"
        sfile = pr.get("source_file") or ""
        for s in pr.get("slots") or []:
            if s.get("wcl_slot") is None:
                continue
            p_rows.append((
                wspec,
                pname,
                tier,
                int(s["wcl_slot"]),
                s.get("slot_name") or "",
                s.get("item_id"),
                s.get("item_name") or "",
                int(s.get("ilvl") or 0),
                s.get("enchant_id"),
                s.get("enchant_name") or "",
                sfile,
            ))
    cur.executemany(
        """INSERT OR REPLACE INTO sim_presets (
            wcl_spec, preset_name, tier, wcl_slot, slot_name,
            item_id, item_name, ilvl, enchant_id, enchant_name, source_file
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        p_rows,
    )

    sw_data = common.load_json(os.path.join(ws_dir, "stat_weights.json"), {}) or {}
    sw_rows = []
    for wspec, spec_info in sorted((sw_data.get("specs") or {}).items()):
        base_dps = float(spec_info.get("base_dps") or 0.0)
        for skey, svals in sorted((spec_info.get("weights") or {}).items()):
            sw_rows.append((
                str(wspec),
                str(skey),
                float(svals.get("dps") or 0.0),
                float(svals.get("pct") or 0.0),
                base_dps,
            ))
    if sw_rows:
        cur.executemany(
            """INSERT OR REPLACE INTO sim_stat_weights (
                wcl_spec, stat_key, dps_per_pt, pct_dps_per_pt, base_dps
            ) VALUES (?, ?, ?, ?, ?)""",
            sw_rows,
        )

    gs_data = common.load_json(os.path.join(ws_dir, "player_gear_sims.json"), {}) or {}
    gs_iters = int(gs_data.get("iterations") or 0)
    gs_ver = str(gs_data.get("wowsims_version") or "")
    gs_rows = []
    for pname, pinfo in sorted((gs_data.get("players") or {}).items()):
        if not isinstance(pinfo, dict):
            continue
        pspec = str(pinfo.get("spec") or "")
        rc = str(pinfo.get("report_code") or "")
        gh = str(pinfo.get("gear_hash") or "")
        base_dps = float(pinfo.get("base_dps") or 0.0)
        for sl_name, sinfo in sorted((pinfo.get("slots") or {}).items()):
            if not isinstance(sinfo, dict) or not sinfo.get("target_item_id"):
                continue
            gs_rows.append((
                str(pname),
                pspec,
                rc,
                str(sl_name),
                int(sinfo["equipped_item_id"]) if sinfo.get("equipped_item_id") is not None else None,
                int(sinfo["target_item_id"]),
                base_dps,
                float(sinfo.get("cand_dps") or 0.0),
                float(sinfo.get("delta_dps") or 0.0),
                float(sinfo.get("delta_pct") or 0.0),
                gs_iters,
                gs_ver,
                gh,
                1 if sinfo.get("clears_offhand") else 0,
            ))
    if gs_rows:
        cur.executemany(
            """INSERT OR REPLACE INTO player_gear_sim (
                player_name, spec, report_code, slot, equipped_item_id, target_item_id,
                base_dps, cand_dps, delta_dps, delta_pct, iterations, wowsims_version,
                gear_hash, clears_offhand
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            gs_rows,
        )

    meta = common.load_json(os.path.join(ws_dir, "meta.json"), {}) or {}
    if meta:
        cur.executemany(
            "INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
            [
                ("wowsims_tag", str(meta.get("wowsims_tag") or "")),
                ("wowsims_commit", str(meta.get("wowsims_commit") or "")),
            ],
        )


def get_boss_sim_profile(conn: sqlite3.Connection, boss_name: str, zone_name: str = "") -> dict[str, Any]:
    """Defensively resolve WoWSims zone terrain, boss combat profile, healing ref, and active consumes."""
    out: dict[str, Any] = {}
    z_row = None
    enc_row = None

    if _has_table(conn, "sim_encounters") and boss_name:
        r = conn.execute(
            "SELECT * FROM sim_encounters WHERE is_template = 0 AND LOWER(name) = LOWER(?) LIMIT 1",
            (boss_name.strip(),),
        ).fetchone()
        if r:
            enc_row = r
            hm = json.loads(r["healing_model_json"]) if r["healing_model_json"] else None
            flags: list[str] = []
            for col, lbl in (
                ("parry_haste", "Parry Haste"),
                ("can_crush", "Can Crush"),
                ("dual_wield", "Dual Wield"),
                ("bleed_immune", "Bleed Immune"),
                ("mounted", "Mounted"),
                ("suppress_dodge", "Suppress Dodge"),
            ):
                if r[col]:
                    flags.append(lbl)
            out["encounter"] = {
                "path": r["path"],
                "name": r["name"],
                "zone_id": int(r["zone_id"] or 0),
                "zone_name": r["zone_name"] or "",
                "npc_id": int(r["npc_id"] or 0),
                "level": int(r["level"] or 0),
                "mob_type": int(r["mob_type"] or 0),
                "mob_type_name": r["mob_type_name"] or "",
                "creature_family": int(r["creature_family"] or 0),
                "creature_family_name": r["creature_family_name"] or "",
                "health": int(r["health"] or 0),
                "armor": int(r["armor"] or 0),
                "attack_power": float(r["attack_power"] or 0.0),
                "min_base_damage": float(r["min_base_damage"] or 0.0),
                "damage_spread": float(r["damage_spread"] or 0.0),
                "swing_speed": float(r["swing_speed"] or 0.0),
                "flags": flags,
                "healing_model": hm,
                "adds": json.loads(r["adds_json"] or "[]"),
            }

    if _has_table(conn, "sim_zones"):
        target_zone_id = int((enc_row["zone_id"] if enc_row else 0) or 0)
        if target_zone_id:
            z_row = conn.execute("SELECT * FROM sim_zones WHERE zone_id = ?", (target_zone_id,)).fetchone()
        if not z_row and zone_name:
            z_norm = _normalize_zone_key(zone_name)
            for cand in conn.execute("SELECT * FROM sim_zones").fetchall():
                if _normalize_zone_key(str(cand["name"] or "")) == z_norm:
                    z_row = cand
                    break
        if z_row:
            out["zone"] = {
                "zone_id": int(z_row["zone_id"]),
                "name": z_row["name"],
                "area_types": json.loads(z_row["area_types_json"] or "[]"),
                "area_type_names": json.loads(z_row["area_type_names_json"] or "[]"),
            }

    zone_id = int((out.get("zone") or {}).get("zone_id") or 0)
    mob_type = int((out.get("encounter") or {}).get("mob_type") or 0)
    zone_consumables: list[dict[str, Any]] = []
    mob_consumables: list[dict[str, Any]] = []
    if _has_table(conn, "sim_consumables") and (zone_id or mob_type):
        ccols = _table_cols(conn, "sim_consumables")
        if zone_id and "zone_stats_json" in ccols:
            for cr in conn.execute(
                "SELECT item_id, name, category, zone_stats_json FROM sim_consumables WHERE zone_stats_json IS NOT NULL AND zone_stats_json != '[]' ORDER BY name"
            ).fetchall():
                try:
                    entries = json.loads(cr["zone_stats_json"] or "[]")
                except (TypeError, ValueError):
                    entries = []
                for e in entries:
                    if zone_id in (e.get("zone_ids") or []):
                        zone_consumables.append({"item_id": int(cr["item_id"]), "name": cr["name"], "category": cr["category"], "stats": e.get("stats") or {}})
                        break
        if mob_type and "mob_type_stats_json" in ccols:
            for cr in conn.execute(
                "SELECT item_id, name, category, mob_type_stats_json FROM sim_consumables WHERE mob_type_stats_json IS NOT NULL AND mob_type_stats_json != '[]' ORDER BY name"
            ).fetchall():
                try:
                    entries = json.loads(cr["mob_type_stats_json"] or "[]")
                except (TypeError, ValueError):
                    entries = []
                for e in entries:
                    if mob_type in (e.get("mob_types") or []):
                        mob_consumables.append({"item_id": int(cr["item_id"]), "name": cr["name"], "category": cr["category"], "stats": e.get("stats") or {}})
                        break
    if zone_consumables:
        out["zone_consumables"] = zone_consumables
    if mob_consumables:
        out["mob_consumables"] = mob_consumables
    return out


def _format_boss_sim_profile_md(profile: dict[str, Any]) -> list[str]:
    if not profile:
        return []
    lines = ["", "#### WoWSims Combat Profile"]
    z = profile.get("zone")
    if z and z.get("area_type_names"):
        lines.append(f"- **Zone / Terrain:** {z['name']} ({', '.join(z['area_type_names'])})")
    ec = profile.get("encounter")
    if ec:
        tparts = []
        if ec.get("mob_type_name"):
            fam = f" ({ec['creature_family_name']})" if ec.get("creature_family_name") else ""
            tparts.append(f"{ec['mob_type_name']}{fam}")
        if ec.get("armor"):
            tparts.append(f"Armor {ec['armor']:,}")
        if ec.get("min_base_damage") and ec.get("swing_speed"):
            tparts.append(f"Melee {ec['min_base_damage']:,.0f} / {ec['swing_speed']:.1f}s")
        if ec.get("flags"):
            tparts.append(", ".join(ec["flags"]))
        if tparts:
            lines.append("- **Combat:** " + " · ".join(tparts))
        hm = ec.get("healing_model")
        if hm and hm.get("hps"):
            lines.append(
                f"- **Tank Healing Ref:** {hm['hps']:.0f} HPS · {hm.get('cadence_seconds', 0):.2f}s cadence · {hm.get('inspiration_uptime', 0) * 100:.0f}% Insp"
            )
    zc = profile.get("zone_consumables") or []
    if zc:
        lines.append("- **Active Zone Consumes:** " + ", ".join(c["name"] for c in zc))
    mc = profile.get("mob_consumables") or []
    if mc:
        lines.append("- **Active Slaying Consumes:** " + ", ".join(c["name"] for c in mc))
    return lines


def _ingest_roster(cur: sqlite3.Cursor, ref_dir: str) -> None:
    """Populate roster_members and roster_aliases from optional reference/roster.json."""
    cur.execute("DELETE FROM roster_aliases")
    cur.execute("DELETE FROM roster_members")
    rpath = os.path.join(ref_dir, "roster.json")
    if not os.path.isfile(rpath):
        return
    data = common.load_json(rpath, {}) or {}
    members = data.get("members") or []
    if not isinstance(members, list):
        return
    member_rows = []
    alias_rows = []
    for m in members:
        if not isinstance(m, dict):
            continue
        main_name = str(m.get("main") or "").strip()
        if not main_name:
            continue
        did = str(m.get("discord_id") or "").strip()
        dname = str(m.get("discord_name") or "").strip()
        prole = str(m.get("role") or "").strip().lower()
        active = 1 if m.get("active", True) else 0
        notes = str(m.get("notes") or "").strip()
        member_rows.append((main_name, did, dname, prole, active, notes))
        alias_rows.append((main_name, main_name, 1, did, dname))
        for alt in m.get("alts") or []:
            alt_name = str(alt or "").strip()
            if alt_name and alt_name.lower() != main_name.lower():
                alias_rows.append((alt_name, main_name, 0, did, dname))
    if member_rows:
        cur.executemany(
            """INSERT OR REPLACE INTO roster_members (
                main_name, discord_id, discord_name, primary_role, active, notes
            ) VALUES (?, ?, ?, ?, ?, ?)""",
            member_rows,
        )
    if alias_rows:
        cur.executemany(
            """INSERT OR REPLACE INTO roster_aliases (
                character_name, main_name, is_main, discord_id, discord_name
            ) VALUES (?, ?, ?, ?, ?)""",
            alias_rows,
        )


_SLOT_NAME_TO_WCL: dict[str, int] = {
    "Head": 0, "Neck": 1, "Shoulder": 2, "Chest": 4, "Waist": 5, "Legs": 6,
    "Feet": 7, "Wrist": 8, "Hands": 9, "Finger 1": 10, "Finger 2": 11,
    "Trinket 1": 12, "Trinket 2": 13, "Back": 14, "Main Hand": 15,
    "Off Hand": 16, "Ranged": 17,
}
_DUAL_SLOT_GROUPS: dict[int, tuple[int, int]] = {
    10: (10, 11), 11: (10, 11),
    12: (12, 13), 13: (12, 13),
}
_PAIRED_SLOT_NAME: dict[str, str] = {
    "Finger 1": "Finger 2", "Finger 2": "Finger 1",
    "Trinket 1": "Trinket 2", "Trinket 2": "Trinket 1",
}
_STD_ENCHANT_SLOTS = {"Chest", "Wrist", "Hands", "Feet", "Back", "Main Hand"}


_ITEM_SOURCE_BACKFILL: dict[int, str] = {
    18821: "Drop: Molten Core Bosses (Molten Core)",
    276786: "Quest: Umbrinoth (The Barrow Deeps)",
    272591: "PvP: Rank 14 (High Warlord)",
}

_SOURCE_NAME_NORMALIZATION: dict[str, str] = {
    "Council of Thorns": "Drop: Council of Thorns (Hyjal Summit)",
    "Cache of the Warden": "Drop: Sonya Darkhallow (The Barrow Deeps)",
    "Del'lynar's Effects": "Drop: Del'lynar Songwood (The Barrow Deeps)",
}


def _normalize_item_source(item_id: int, raw_source: str) -> str:
    """Normalize and backfill missing or bare boss/container item source strings."""
    s = (raw_source or "").strip()
    while s.startswith("Drop: Drop: "):
        s = s[6:].strip()
    if not s:
        return _ITEM_SOURCE_BACKFILL.get(int(item_id), "")
    if s in _SOURCE_NAME_NORMALIZATION:
        return _SOURCE_NAME_NORMALIZATION[s]
    return s


def _build_player_gear_diff(cur: sqlite3.Connection, ref_dir: str) -> None:
    """Populate player_gear_diff by joining each player's latest raid gear with sim_presets/sim_items."""
    cur.execute("DELETE FROM player_gear_diff")
    ref_ench = common.load_json(os.path.join(ref_dir, "enchants.json"), {}) or {}
    rec_std_by_role: dict[str, dict[str, str]] = ref_ench.get("recommended_standard_enchants") or {}

    # Load sim_items lookup
    items_info: dict[int, tuple[str, int, str]] = {}
    for r in cur.execute("SELECT item_id, name, ilvl, source FROM sim_items").fetchall():
        iid = int(r[0])
        items_info[iid] = (str(r[1] or ""), int(r[2] or 0), _normalize_item_source(iid, str(r[3] or "")))

    # Load sim_presets grouped by (wcl_spec, tier, wcl_slot)
    presets_by_spec: dict[str, dict[str, dict[int, list[tuple[int, str, int, str]]]]] = collections.defaultdict(
        lambda: {"bis": collections.defaultdict(list), "prebis": collections.defaultdict(list)}
    )
    ench_counts: dict[tuple[str, int, str], collections.Counter] = collections.defaultdict(collections.Counter)
    spec_uses_oh: dict[str, bool] = {}

    for row in cur.execute(
        """SELECT p.wcl_spec, p.tier, p.wcl_slot, p.item_id, p.item_name, p.ilvl, p.enchant_name,
                  COALESCE(i.source, '') AS source
           FROM sim_presets p
           LEFT JOIN sim_items i ON i.item_id = p.item_id"""
    ).fetchall():
        wspec, tier, wslot, iid, iname, ilvl, ename, src = row
        tier_k = "bis" if str(tier).lower() == "bis" else "prebis"
        if iid:
            iid_i = int(iid)
            presets_by_spec[wspec][tier_k][int(wslot)].append(
                (iid_i, str(iname or ""), int(ilvl or 0), _normalize_item_source(iid_i, str(src or "")))
            )
            if int(wslot) == 16:
                spec_uses_oh[wspec] = True
        if ename:
            ench_counts[(wspec, int(wslot), tier_k)][str(ename)] += 1

    # Dedupe & sort each preset candidate list by (-ilvl, item_id)
    for wspec, tiers in presets_by_spec.items():
        for tier_k in ("bis", "prebis"):
            for wslot, cands in list(tiers[tier_k].items()):
                seen_ids: set[int] = set()
                uniq = []
                for c in sorted(cands, key=lambda x: (-x[2], x[0])):
                    if c[0] not in seen_ids:
                        seen_ids.add(c[0])
                        uniq.append(c)
                tiers[tier_k][wslot] = uniq

    # Pick each player's latest report_code from player_gear (encounter_id = 0) joined with reports
    latest_by_player: dict[str, tuple[str, str, str]] = {}
    for r in cur.execute(
        """SELECT pg.player_name, pg.report_code, pg.raid_date, COALESCE(rp.subrole, rp.role, '') AS subrole
           FROM (SELECT DISTINCT player_name, report_code, raid_date FROM player_gear WHERE encounter_id = 0) pg
           JOIN reports rep ON rep.code = pg.report_code
           LEFT JOIN report_players rp ON rp.report_code = pg.report_code AND rp.player_name = pg.player_name
           ORDER BY rep.raid_date DESC, COALESCE(rep.start_ms, 0) DESC, rep.code DESC"""
    ).fetchall():
        pn = r[0]
        if pn not in latest_by_player:
            latest_by_player[pn] = (r[1], r[2], str(r[3] or ""))

    out_rows = []
    for pname, (rc, rdate, subrole) in sorted(latest_by_player.items()):
        gear_rows = cur.execute(
            """SELECT slot, spec, item_id, item_name, ilvl, enchant_name, enchant_missing
               FROM player_gear
               WHERE report_code = ? AND encounter_id = 0 AND player_name = ?""",
            (rc, pname),
        ).fetchall()
        if not gear_rows:
            continue
        by_slot_name = {r[0]: r for r in gear_rows}
        has_oh_equipped = "Off Hand" in by_slot_name and int(by_slot_name["Off Hand"][2] or 0) > 0
        # Determine role fallback key for enchants.json
        role_key = subrole if subrole in rec_std_by_role else "melee_dps"
        suggested_by_slot: dict[str, int] = {}

        for gr in sorted(gear_rows, key=lambda r: _SLOT_NAME_TO_WCL.get(r[0], 99)):
            slot_name, spec, eq_id, eq_name, eq_ilvl, eq_ench, ench_missing = gr
            eq_id_int = int(eq_id or 0)
            eq_ilvl_int = int(eq_ilvl or 0)
            wcl_slot = _SLOT_NAME_TO_WCL.get(slot_name)
            spec_data = presets_by_spec.get(spec)

            # Determine recommended enchant (sim_presets bis -> prebis -> enchants.json fallback)
            rec_ench = ""
            if wcl_slot is not None and spec_data:
                bis_ec = ench_counts.get((spec, wcl_slot, "bis"))
                pre_ec = ench_counts.get((spec, wcl_slot, "prebis"))
                if bis_ec:
                    rec_ench = bis_ec.most_common(1)[0][0]
                elif pre_ec:
                    rec_ench = pre_ec.most_common(1)[0][0]
            if not rec_ench and slot_name in _STD_ENCHANT_SLOTS:
                rec_ench = (rec_std_by_role.get(role_key) or {}).get(slot_name, "")

            has_ench = bool(str(eq_ench or "").strip()) and not bool(ench_missing)
            if slot_name in _STD_ENCHANT_SLOTS:
                ench_ok = 1 if has_ench else 0
            elif rec_ench:
                ench_ok = 1 if has_ench else 0
            else:
                ench_ok = 1

            if not spec_data or wcl_slot is None:
                out_rows.append((
                    pname, rc, rdate, spec, slot_name, wcl_slot,
                    eq_id_int, eq_name or "", eq_ilvl_int, eq_ench or "",
                    "No Preset",
                    None, "", None, "",
                    None, "", None, "",
                    None, "", None, "",
                    rec_ench, ench_ok,
                ))
                continue

            # Build dual-slot pools for Finger 1/2 and Trinket 1/2
            slot_pool = _DUAL_SLOT_GROUPS.get(wcl_slot, (wcl_slot,))
            bis_cands: list[tuple[int, str, int, str]] = []
            pre_cands: list[tuple[int, str, int, str]] = []
            seen_b: set[int] = set()
            seen_p: set[int] = set()
            for sp_slot in slot_pool:
                for c in spec_data["bis"].get(sp_slot) or []:
                    if c[0] not in seen_b:
                        seen_b.add(c[0])
                        bis_cands.append(c)
                for c in spec_data["prebis"].get(sp_slot) or []:
                    if c[0] not in seen_p:
                        seen_p.add(c[0])
                        pre_cands.append(c)
            bis_cands.sort(key=lambda x: (-x[2], x[0]))
            pre_cands.sort(key=lambda x: (-x[2], x[0]))

            bis_ids = {c[0] for c in bis_cands}
            pre_ids = {c[0] for c in pre_cands}

            # For paired slot suggestions, avoid recommending an item already worn or suggested in the sibling slot
            paired_skip: set[int] = set()
            paired_name = _PAIRED_SLOT_NAME.get(slot_name)
            if paired_name:
                if paired_name in by_slot_name and int(by_slot_name[paired_name][2] or 0):
                    paired_skip.add(int(by_slot_name[paired_name][2]))
                if paired_name in suggested_by_slot:
                    paired_skip.add(suggested_by_slot[paired_name])

            def _pick_top(cands: list[tuple[int, str, int, str]]) -> tuple[int | None, str, int | None, str]:
                if not cands:
                    return None, "", None, ""
                filtered = [c for c in cands if c[0] not in paired_skip] if paired_skip else cands
                chosen = (filtered or cands)[0]
                return chosen

            bis_t = _pick_top(bis_cands)
            pre_t = _pick_top(pre_cands)

            # Skip Off Hand suggestion when player runs a 2H weapon (no OH equipped)
            if slot_name == "Off Hand" and not has_oh_equipped:
                status = "2H Equipped"
                tgt = (None, "", None, "")
            elif eq_id_int and eq_id_int in bis_ids:
                status = "BiS"
                tgt = (None, "", None, "")
            elif eq_id_int and eq_id_int in pre_ids:
                status = "Pre-BiS"
                tgt = bis_t if bis_t[0] else (None, "", None, "")
            elif bis_t[0]:
                status = "Upgrade Available"
                tgt = bis_t
            elif pre_t[0]:
                pre_ilvl = int(pre_t[2] or 0)
                if eq_ilvl_int > 0 and pre_ilvl > 0 and eq_ilvl_int > pre_ilvl:
                    status = "Above Pre-BiS"
                    tgt = (None, "", None, "")
                else:
                    status = "Upgrade Available"
                    tgt = pre_t
            else:
                status = "2H / Optional" if slot_name == "Off Hand" else "No Preset"
                tgt = (None, "", None, "")
            if tgt[0]:
                suggested_by_slot[slot_name] = int(tgt[0])

            out_rows.append((
                pname, rc, rdate, spec, slot_name, wcl_slot,
                eq_id_int, eq_name or "", eq_ilvl_int, eq_ench or "",
                status,
                bis_t[0], bis_t[1], bis_t[2], bis_t[3],
                pre_t[0], pre_t[1], pre_t[2], pre_t[3],
                tgt[0], tgt[1], tgt[2], tgt[3],
                rec_ench, ench_ok,
            ))

    if out_rows:
        cur.executemany(
            """INSERT OR REPLACE INTO player_gear_diff (
                player_name, report_code, raid_date, spec, slot, wcl_slot,
                equipped_item_id, equipped_item_name, equipped_ilvl, equipped_enchant,
                status,
                bis_item_id, bis_item_name, bis_ilvl, bis_source,
                prebis_item_id, prebis_item_name, prebis_ilvl, prebis_source,
                target_item_id, target_item_name, target_ilvl, target_source,
                recommended_enchant, enchant_ok
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            out_rows,
        )


def _insert_gear_rows(
    cur: sqlite3.Cursor,
    report_code: str,
    raid_date: str,
    encounter_id: int,
    encounter_name: str,
    gear_res: dict[str, Any],
) -> None:
    rows = []
    for p in gear_res.get("players") or []:
        pname = p.get("name") or ""
        spec = p.get("spec") or ""
        missing_std = set(p.get("missing_standard") or [])
        missing_rep = set(p.get("missing_rep") or [])
        weak_by_slot = {
            w.get("slot"): w.get("reason") or ""
            for w in (p.get("weak_items") or [])
            if w.get("slot")
        }
        up_by_slot = {
            u.get("slot"): u.get("target") or ""
            for u in (p.get("upgrade_suggestions") or [])
            if u.get("slot")
        }
        seen_slots: set[str] = set()
        for sl in p.get("slots") or []:
            sname = sl.get("slot") or ""
            if not sname:
                continue
            seen_slots.add(sname)
            ench_missing = 1 if (sname in missing_std or sname in missing_rep) else 0
            is_weak = 1 if sname in weak_by_slot else 0
            rows.append((
                report_code,
                raid_date,
                encounter_id,
                encounter_name,
                pname,
                spec,
                sname,
                sl.get("item_id"),
                sl.get("name") or "",
                sl.get("ilvl"),
                sl.get("quality"),
                sl.get("enchant") or "",
                sl.get("enchant_tier") or "none",
                ench_missing,
                sl.get("ref_status") or "",
                is_weak,
                weak_by_slot.get(sname, ""),
                up_by_slot.get(sname, ""),
            ))
        for w in p.get("weak_items") or []:
            sname = w.get("slot") or ""
            if sname and sname not in seen_slots:
                seen_slots.add(sname)
                rows.append((
                    report_code,
                    raid_date,
                    encounter_id,
                    encounter_name,
                    pname,
                    spec,
                    sname,
                    0,
                    w.get("name") or "(EMPTY)",
                    w.get("ilvl") or 0,
                    0,
                    "",
                    "none",
                    0,
                    "",
                    1,
                    w.get("reason") or "empty slot",
                    up_by_slot.get(sname, ""),
                ))
    cur.executemany(
        """INSERT OR REPLACE INTO player_gear (
            report_code, raid_date, encounter_id, encounter_name, player_name, spec,
            slot, item_id, item_name, ilvl, quality, enchant_name, enchant_tier,
            enchant_missing, match_status, is_weak, weak_reason, upgrade_target
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        rows,
    )


def _ingest_report_conn(
    conn: sqlite3.Connection,
    code: str,
    data_dir: str,
    ref_dir: str,
) -> None:
    cur = conn.cursor()
    root_out, enc_outs = analyze.run_multi(code, data_dir=data_dir, ref_dir=ref_dir)
    root_bundle = root_out["bundle"]
    manifest = root_bundle["manifest"]
    raw_report = root_bundle.get("report") or {}
    rdate = _raid_date(manifest)
    rslug = _report_slug(manifest, code)

    # Collect icons from this report archive
    _ingest_icons_for_report(cur, os.path.join(data_dir, code))

    # Delete existing rows for this report (idempotent upsert)
    cur.execute("DELETE FROM reports WHERE code = ?", (code,))
    for tbl in REPORT_SCOPED_TABLES:
        cur.execute(f"DELETE FROM {tbl} WHERE report_code = ?", (code,))

    start_ms = int(raw_report.get("startTime") or 0) or None
    end_ms = int(raw_report.get("endTime") or 0) or None

    trash_pull_cnt = len(root_bundle.get("meaningful_trash_fights") or [])
    trash_dur_ms = int(root_bundle.get("total_trash_ms") or 0)
    has_trash_casts = 1 if root_bundle.get("has_trash_data") else 0

    cur.execute(
        """INSERT INTO reports (
            code, slug, title, label, zone, zone_id, raid_date, start_iso,
            start_ms, end_ms, owner, guild, source_url, pulls, kills, wipes,
            trash_pulls, trash_duration_ms, has_trash_casts,
            schema_version, fetched_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            code,
            rslug,
            manifest.get("title") or manifest.get("label") or code,
            manifest.get("label") or code,
            manifest.get("zone") or "",
            manifest.get("zone_id"),
            rdate,
            manifest.get("start") or "",
            start_ms,
            end_ms,
            manifest.get("owner") or "",
            manifest.get("guild") or "",
            manifest.get("source_url") or "",
            int(manifest.get("boss_pulls") or 0),
            int(manifest.get("kills") or 0),
            int(manifest.get("wipes") or 0),
            trash_pull_cnt,
            trash_dur_ms,
            has_trash_casts,
            int(manifest.get("schema_version") or 3),
            manifest.get("fetched_at") or "",
        ),
    )

    # Canonical report roster (report_players)
    roster_map = {p["name"]: p for p in root_bundle["players"]}
    cur.executemany(
        """INSERT OR REPLACE INTO report_players (
            report_code, player_id, player_name, class, spec, role, subrole,
            item_level, min_ilvl, max_ilvl
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        [
            (
                code,
                p.get("id"),
                p["name"],
                p.get("class") or "",
                p.get("spec") or "",
                p.get("role") or "",
                p.get("subrole") or "",
                p.get("item_level"),
                p.get("min_item_level"),
                p.get("max_item_level"),
            )
            for p in root_bundle["players"]
        ],
    )

    # Player readiness (raid-wide merge of gear + consumes + active/early deaths/avoidable)
    gear_by_player = {p["name"]: p for p in (root_out["gear"].get("players") or [])}
    cons_by_player = {p["name"]: p for p in (root_out["consumes"].get("players") or [])}
    root_perf_map = {
        r["name"]: r
        for grp in ("dps", "tanks", "healers")
        for r in (root_out["performance"].get(grp) or [])
    }
    root_early_map = dict(root_out["wipes"].get("early_by_player") or [])
    root_pulls = max(1, int(manifest.get("boss_pulls") or 1))
    root_avoid_map: dict[str, int] = {}
    for eo in enc_outs:
        for u in eo["mechanics"].get("unified") or []:
            if not mech_mod.is_personal_avoidable_mechanic(u):
                continue
            for o in u.get("offenders") or []:
                root_avoid_map[o["name"]] = root_avoid_map.get(o["name"], 0) + int(o.get("total") or 0)

    readiness_rows = []
    for p in root_bundle["players"]:
        pname = p["name"]
        gp = gear_by_player.get(pname) or {}
        cp = cons_by_player.get(pname) or {}
        pr = root_perf_map.get(pname) or {}
        weak_list = gp.get("weak_items") or []
        weak_str = ", ".join(
            f"{w.get('slot')}: {w.get('name')} ({w.get('reason')})"
            for w in weak_list
        )
        cc_dict = cp.get("combat_consumables") or {}
        cc_str = ", ".join(f"{k} x{v}" for k, v in sorted(cc_dict.items()))
        avoid_pp = round(root_avoid_map[pname] / root_pulls, 1) if root_avoid_map.get(pname) else None
        readiness_rows.append((
            code,
            rdate,
            pname,
            p.get("class") or "",
            gp.get("spec") or p.get("spec") or "",
            p.get("role") or "",
            p.get("subrole") or "",
            gp.get("ilvl") or p.get("item_level") or 0,
            gp.get("ref_median_ilvl"),
            len(gp.get("missing_standard") or []),
            ", ".join(gp.get("missing_standard") or []),
            ", ".join(gp.get("missing_rep") or []),
            len(weak_list),
            weak_str,
            json.dumps(weak_list, ensure_ascii=False),
            gp.get("prebis_matches") or 0,
            gp.get("prebis_checked") or 0,
            gp.get("prebis_pct"),
            gp.get("prebis_source") or "",
            cp.get("score"),
            ", ".join(cp.get("flasks") or []),
            ", ".join(cp.get("elixirs") or []),
            cp.get("elixir_uptime_pct"),
            json.dumps(cp.get("slot_uptimes") or {}, ensure_ascii=False),
            json.dumps(cp.get("buff_uptimes") or [], ensure_ascii=False),
            cp.get("food_uptime_pct"),
            1 if cp.get("best_has_flask_or_elix", True) else 0,
            1 if cp.get("best_has_food", True) else 0,
            ", ".join(cp.get("weapon_enchants") or []),
            cp.get("weapon_enchant_pct"),
            int(cp.get("total_combat_uses") or 0),
            cc_str,
            "; ".join(cp.get("missing") or []),
            "; ".join(cp.get("stacking_notes") or []),
            pr.get("active_pct"),
            pr.get("alive_pct"),
            int(root_early_map.get(pname, 0)),
            avoid_pp,
        ))
    cur.executemany(
        """INSERT INTO player_readiness (
            report_code, raid_date, player_name, class, spec, role, subrole, ilvl,
            ref_median_ilvl, missing_std_enchants_count, missing_std_enchants,
            missing_rep_enchants, weak_items_count, weak_items, weak_items_json,
            prebis_matches, prebis_checked, prebis_pct, prebis_source,
            consume_score, flasks, elixirs, elixir_uptime_pct, slot_uptimes_json, buff_uptimes_json, food_uptime_pct,
            best_has_flask_or_elix, best_has_food, weapon_enchants, weapon_enchant_pct,
            combat_consumes_total, combat_consumes, missing_consumes, consume_notes,
            active_pct, alive_pct, early_deaths, avoidable_per_pull
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        readiness_rows,
    )

    # Raid-wide gear snapshot (encounter_id = 0)
    _insert_gear_rows(cur, code, rdate, 0, "__RAID__", root_out["gear"])

    # Raid-wide ability casts (encounter_id = 0)
    root_boss_min = max(1e-6, float(root_bundle.get("total_boss_ms") or 0) / 60_000.0)
    pcasts_raw = (root_bundle["tables"].get("player_casts") or {})
    raid_cast_rows = []
    for pid_s, ab_list in pcasts_raw.items():
        try:
            pid = int(pid_s)
        except ValueError:
            continue
        p = root_bundle["players_by_id"].get(pid)
        if not p:
            continue
        merged: dict[str, int] = collections.defaultdict(int)
        for ab in ab_list or []:
            nm = ab.get("name") or ""
            cnt = int(ab.get("total") or 0)
            if nm and cnt > 0:
                merged[nm] += cnt
        for nm, cnt in merged.items():
            raid_cast_rows.append((
                code, rdate, 0, "__RAID__", p["name"], p["role"], p["spec"],
                nm, cnt, round(cnt / root_boss_min, 2),
            ))
    cur.executemany(
        """INSERT OR REPLACE INTO ability_casts (
            report_code, raid_date, encounter_id, encounter_name, player_name,
            role, spec, ability_name, casts, cpm
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        raid_cast_rows,
    )

    # Trash ability casts (encounter_id = -1) when archived
    if root_bundle.get("has_trash_data"):
        trash_min = max(1e-6, float(root_bundle.get("total_trash_ms") or 0) / 60_000.0)
        tpcasts_raw = (root_bundle["tables"].get("trash_player_casts") or {})
        trash_cast_rows = []
        for pid_s, ab_list in tpcasts_raw.items():
            try:
                pid = int(pid_s)
            except ValueError:
                continue
            p = root_bundle["players_by_id"].get(pid)
            if not p:
                continue
            merged_t: dict[str, int] = collections.defaultdict(int)
            for ab in ab_list or []:
                nm = ab.get("name") or ""
                cnt = int(ab.get("total") or 0)
                if nm and cnt > 0:
                    merged_t[nm] += cnt
            for nm, cnt in merged_t.items():
                trash_cast_rows.append((
                    code, rdate, -1, "__TRASH__", p["name"], p["role"], p["spec"],
                    nm, cnt, round(cnt / trash_min, 2),
                ))
        if trash_cast_rows:
            cur.executemany(
                """INSERT OR REPLACE INTO ability_casts (
                    report_code, raid_date, encounter_id, encounter_name, player_name,
                    role, spec, ability_name, casts, cpm
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                trash_cast_rows,
            )

    # Raid-wide debuff uptimes + caster breakdowns (encounter_id = 0)
    root_debuffs = (root_out.get("performance") or {}).get("raid_debuffs") or []
    if root_debuffs:
        cur.executemany(
            """INSERT OR REPLACE INTO raid_debuffs (
                report_code, raid_date, encounter_id, encounter_name, debuff_name,
                category, icon_spell_id, uptime_pct, target_pct, uses, is_low, impact,
                boss_casts_total, boss_casts_per_pull, trash_casts_total,
                trash_casts_per_pull, trash_uptime_pct, casters_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            [
                (
                    code,
                    rdate,
                    0,
                    "__RAID__",
                    rd.get("name") or "",
                    rd.get("category") or "utility",
                    rd.get("icon_spell_id"),
                    rd.get("uptime_pct"),
                    rd.get("target_pct"),
                    int(rd.get("uses") or 0),
                    1 if rd.get("low") else 0,
                    rd.get("impact") or "",
                    rd.get("boss_casts_total"),
                    rd.get("boss_casts_per_pull"),
                    rd.get("trash_casts_total"),
                    rd.get("trash_casts_per_pull"),
                    rd.get("trash_uptime_pct"),
                    json.dumps(rd.get("casters") or [], ensure_ascii=False),
                )
                for rd in root_debuffs
            ],
        )
        caster_rows = []
        for rd in root_debuffs:
            dname = rd.get("name") or ""
            for c in rd.get("casters") or []:
                caster_rows.append((
                    code,
                    rdate,
                    dname,
                    c.get("name") or "",
                    c.get("class") or "",
                    c.get("spec") or "",
                    c.get("role") or "",
                    int(c.get("boss_casts") or 0),
                    c.get("boss_per_pull"),
                    c.get("boss_cpm"),
                    c.get("trash_casts"),
                    c.get("trash_per_pull"),
                    c.get("trash_cpm"),
                ))
        if caster_rows:
            cur.executemany(
                """INSERT OR REPLACE INTO raid_debuff_casters (
                    report_code, raid_date, debuff_name, player_name, class, spec, role,
                    boss_casts, boss_per_pull, boss_cpm,
                    trash_casts, trash_per_pull, trash_cpm
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                caster_rows,
            )

    # Raid-wide utility: buffs, cooldowns, MVP awards & rankings
    util_res = root_out["utility"]
    cur.executemany(
        """INSERT OR REPLACE INTO raid_buffs (
            report_code, raid_date, buff_name, kind, covered, eligible,
            coverage_pct, avg_uptime_pct, missing_json, low_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        [
            (
                code,
                rdate,
                rb["name"],
                rb.get("kind") or "long_buff",
                int(rb.get("covered") or 0),
                int(rb.get("eligible") or 0),
                rb.get("coverage_pct"),
                rb.get("avg_uptime_pct"),
                json.dumps(rb.get("missing") or [], ensure_ascii=False),
                json.dumps(rb.get("low") or [], ensure_ascii=False),
            )
            for rb in (util_res.get("raid_buffs") or [])
        ],
    )
    cur.executemany(
        """INSERT OR REPLACE INTO cooldown_usage (
            report_code, raid_date, cooldown_name, category, total_casts,
            eligible_count, high_impact, buff_note, used_by_json, unused_by_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        [
            (
                code,
                rdate,
                cd["name"],
                cd.get("category") or "utility",
                int(cd.get("total_casts") or 0),
                int(cd.get("eligible_count") or 0),
                1 if cd.get("high_impact") else 0,
                cd.get("buff_note") or "",
                json.dumps(cd.get("used_by") or [], ensure_ascii=False),
                json.dumps(cd.get("unused_by") or [], ensure_ascii=False),
            )
            for cd in (util_res.get("cooldowns") or [])
        ],
    )
    cur.executemany(
        """INSERT OR REPLACE INTO mvp_awards (
            report_code, raid_date, sort_order, award, player_name,
            player_class, player_role, detail
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        [
            (
                code,
                rdate,
                idx,
                aw["award"],
                aw["player"],
                (roster_map.get(aw["player"]) or {}).get("class") or "",
                (roster_map.get(aw["player"]) or {}).get("role") or "",
                aw.get("detail") or "",
            )
            for idx, aw in enumerate(util_res.get("awards") or [], start=1)
        ],
    )
    cur.executemany(
        """INSERT OR REPLACE INTO mvp_rankings (
            report_code, raid_date, rank_order, player_name, class, spec, role,
            score, early_deaths, total_deaths, avoidable_dmg, consume_score
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        [
            (
                code,
                rdate,
                idx,
                mr["name"],
                (roster_map.get(mr["name"]) or {}).get("class") or "",
                mr.get("spec") or "",
                mr.get("role") or "",
                mr.get("score"),
                int(mr.get("early_deaths") or 0),
                int(mr.get("total_deaths") or 0),
                int(mr.get("avoidable_dmg") or 0),
                int(mr.get("consume_score") or 0),
            )
            for idx, mr in enumerate(util_res.get("mvp_rankings") or [], start=1)
        ],
    )

    # Top Priorities & Player Action Table (shared deterministic builders from analyze.py!)
    prios = analyze.build_priority_rows(root_out, enc_outs)
    cur.executemany(
        """INSERT OR REPLACE INTO report_priorities (
            report_code, raid_date, priority_rank, impact, finding_type,
            encounter_id, boss_name, ability_name, headline, subdetail,
            owners_json, owner_text, fix_lines_json, fix_text, debuffs_json, source
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        [
            (
                code,
                rdate,
                idx,
                pr["impact"],
                pr.get("finding_type") or "",
                pr.get("encounter_id"),
                pr["boss"],
                pr.get("ability_name") or "",
                pr.get("headline") or pr["finding"],
                pr.get("subdetail") or "",
                json.dumps(pr.get("owners_list") or [], ensure_ascii=False),
                pr["owners"],
                json.dumps(pr.get("fix_lines") or [], ensure_ascii=False),
                pr["fix"],
                json.dumps(pr.get("debuffs_detail") or [], ensure_ascii=False),
                "deterministic",
            )
            for idx, pr in enumerate(prios, start=1)
        ],
    )

    actions = analyze.build_player_action_rows(root_out, enc_outs)
    cur.executemany(
        """INSERT OR REPLACE INTO player_actions (
            report_code, raid_date, player_name, class, spec, role, gaps_json, fix_text
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        [
            (
                code,
                rdate,
                a["player_name"],
                a["class"],
                a["spec"],
                a["role"],
                json.dumps(a["gaps"], ensure_ascii=False),
                a["fix"],
            )
            for a in actions
        ],
    )

    # Auto-fold clean 1-shot kills (0 wipes, no tank/mechanic alert) into Farm Bosses Summary
    deep_dive_indices = {
        idx
        for idx, eo in enumerate(enc_outs)
        if analyze.is_deep_dive_encounter(eo)
    }

    # Per-encounter tables
    enc_meta_map = {
        int(e.get("id") or 0): e for e in (manifest.get("encounters") or [])
    }
    for sort_idx, enc_out in enumerate(enc_outs, start=1):
        eb = enc_out["bundle"]
        eid = int(eb.get("encounter_id") or ((eb["manifest"].get("best_pull") or {}).get("encounter_id")) or 0)
        ename = eb.get("encounter_name") or ((eb["manifest"].get("best_pull") or {}).get("encounter_name")) or f"Encounter {eid}"
        em = enc_meta_map.get(eid) or eb.get("encounter_meta") or {}
        best_meta = eb["manifest"].get("best_pull") or {}
        pos_res = enc_out["positioning"]
        wipes_res = enc_out["wipes"]
        perf_res = enc_out["performance"]
        mech_res = enc_out["mechanics"]
        death_res = enc_out["deaths"]
        heal_res = enc_out["healing"]

        kg = wipes_res.get("kill_gap") or {}
        kills = int(em.get("kills") if em.get("kills") is not None else eb["manifest"].get("kills") or 0)
        wipes_cnt = int(em.get("wipes") if em.get("wipes") is not None else eb["manifest"].get("wipes") or 0)
        pulls_cnt = int(em.get("pulls") if em.get("pulls") is not None else len(eb.get("boss_fights") or []))
        total_deaths = int(death_res.get("total_deaths") or 0)
        early_deaths_cnt = int(death_res.get("early_deaths_count") or 0)
        cat_counts = death_res.get("category_counts") or {}
        rdps = round(sum(r["best_dps"] for r in (perf_res.get("dps") or []) + (perf_res.get("tanks") or [])))
        rhps = round(sum(r["best_hps"] for r in (perf_res.get("healers") or [])))
        bn_label, bn_ability = analyze.boss_bottleneck_detail(enc_out)

        cur.execute(
            """INSERT OR REPLACE INTO encounters (
                report_code, raid_date, encounter_id, encounter_name, sort_order,
                pulls, kills, wipes, deaths, early_deaths, is_progression, is_deep_dive,
                best_fight_id, best_kill, best_hp_left_pct, best_duration_s,
                median_kill_duration_s, boss_max_hp, kill_gap_hp, kill_gap_s,
                kill_gap_exact_hp, kill_gap_raid_boss_dps, raid_dps, raid_hps,
                primary_bottleneck, primary_bottleneck_ability,
                avoidable_deaths, starved_deaths, aggro_deaths, burst_deaths,
                overwhelmed_deaths, close_call_count, zero_heal_slow_count,
                no_consume_slow_count, has_positioning, has_rankings
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                code,
                rdate,
                eid,
                ename,
                sort_idx,
                pulls_cnt,
                kills,
                wipes_cnt,
                total_deaths,
                early_deaths_cnt,
                1 if wipes_cnt > 0 else 0,
                1 if (sort_idx - 1) in deep_dive_indices else 0,
                best_meta.get("fight"),
                1 if best_meta.get("kill") else 0,
                best_meta.get("boss_hp_left_pct"),
                best_meta.get("duration_s"),
                perf_res.get("median_kill_duration_s"),
                pos_res.get("boss_max_hp") or kg.get("est_boss_max_hp"),
                kg.get("est_remaining_hp"),
                kg.get("seconds_short"),
                1 if kg.get("exact_hp") else 0,
                kg.get("raid_boss_dps"),
                rdps,
                rhps,
                bn_label,
                bn_ability,
                int(cat_counts.get("avoidable", 0)),
                int(cat_counts.get("starved", 0)),
                int(cat_counts.get("aggro_pull", 0)),
                int(cat_counts.get("burst", 0)),
                int(cat_counts.get("overwhelmed", 0)),
                int(death_res.get("close_call_count") or 0),
                int(death_res.get("zero_heal_slow_count") or 0),
                int(death_res.get("no_consume_slow_count") or 0),
                1 if pos_res.get("available") else 0,
                1 if perf_res.get("has_rankings") else 0,
            ),
        )

        # Fights (with exact start_ms / end_ms / duration_ms and top-2 early deaths JSON)
        p_by_name = eb["players_by_name"]
        bf_by_id = eb.get("boss_fights_by_id") or {}
        fight_rows = []
        for idx, fl in enumerate(wipes_res.get("pulls") or [], start=1):
            fid = fl.get("fight")
            raw_f = bf_by_id.get(fid) or {}
            f_start = int(raw_f.get("startTime") or 0)
            f_end = int(raw_f.get("endTime") or 0)
            f_dur_ms = max(1000, f_end - f_start) if (f_end > f_start) else max(1000, int((fl.get("duration_s") or 1) * 1000))
            early = fl.get("early_deaths") or []
            d0 = early[0] if early else None
            first_deaths_clean = [
                {
                    "player": d.get("player") or "",
                    "class": (p_by_name.get(d.get("player") or "") or roster_map.get(d.get("player") or "") or {}).get("class") or "",
                    "role": d.get("role") or (p_by_name.get(d.get("player") or "") or {}).get("role") or "",
                    "ability": d.get("ability") or "Unknown",
                    "offset_s": d.get("offset_s"),
                }
                for d in early[:2]
            ]
            fight_rows.append((
                code,
                rdate,
                eid,
                ename,
                fid,
                idx,
                1 if fl.get("kill") else 0,
                f_start or None,
                f_end or None,
                f_dur_ms,
                fl.get("duration_s"),
                fl.get("hp_left_pct"),
                int(fl.get("total_deaths") or 0),
                d0.get("offset_s") if d0 else None,
                d0.get("player") if d0 else "",
                d0.get("role") if d0 else "",
                json.dumps(first_deaths_clean, ensure_ascii=False),
            ))
        cur.executemany(
            """INSERT OR REPLACE INTO fights (
                report_code, raid_date, encounter_id, encounter_name, fight_id,
                pull_num, kill, start_ms, end_ms, duration_ms, duration_s,
                hp_left_pct, total_deaths, first_death_s, first_death_player,
                first_death_role, first_deaths_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            fight_rows,
        )

        # Deaths (full structured damage abilities, heal sources, healer mana, tags)
        all_death_recs = death_res.get("all_records") or []
        deaths_by_player: collections.Counter = collections.Counter()
        early_by_player: collections.Counter = collections.Counter()
        death_rows = []
        for d in all_death_recs:
            pname = d.get("player") or ""
            pmeta = p_by_name.get(pname) or roster_map.get(pname) or {}
            deaths_by_player[pname] += 1
            if d.get("is_early"):
                early_by_player[pname] += 1
            kb = d.get("killing_blow")
            kb_str = (kb.get("name") or "") if isinstance(kb, dict) else str(kb or "")
            surv = ", ".join(d.get("used_survival_consume") or [])
            dmg_abs_clean = [
                {"name": a.get("name") or "?", "total": int(a.get("total") or 0)}
                for a in (d.get("damage_abilities") or [])[:4]
                if int(a.get("total") or 0) > 0
            ]
            heal_srcs_clean = [
                {
                    "name": s.get("name") or "?",
                    "total": int(s.get("total") or 0),
                    "class": (p_by_name.get(s.get("name") or "") or roster_map.get(s.get("name") or "") or {}).get("class") or "",
                    "role": (p_by_name.get(s.get("name") or "") or roster_map.get(s.get("name") or "") or {}).get("role") or "",
                }
                for s in (d.get("heal_sources") or [])[:4]
                if int(s.get("total") or 0) > 0
            ]
            hm_clean = [
                {"name": h.get("name") or "?", "mana_pct": round(float(h.get("mana_pct") or 0), 1)}
                for h in (d.get("healer_mana") or [])[:4]
            ]
            tags_list = list(d.get("tags") or [])
            death_rows.append((
                code,
                rdate,
                eid,
                ename,
                d.get("fight"),
                int(d.get("death_order") or 0),
                1 if d.get("is_early") else 0,
                d.get("offset_s"),
                d.get("danger_s"),
                d.get("win_s"),
                pname,
                pmeta.get("class") or "",
                d.get("role") or "",
                d.get("spec") or "",
                kb_str,
                _fmt_fatal_chain(d.get("damage_abilities") or []),
                json.dumps(dmg_abs_clean, ensure_ascii=False),
                int(d.get("damage_total") or 0),
                int(d.get("healing_total") or 0),
                json.dumps(heal_srcs_clean, ensure_ascii=False),
                d.get("heal_ratio_pct"),
                d.get("max_hp"),
                int(d.get("overkill") or 0),
                1 if d.get("is_close_call") else 0,
                1 if d.get("armor_shred_hit") else 0,
                _fmt_healer_mana(d.get("healer_mana") or []),
                json.dumps(hm_clean, ensure_ascii=False),
                surv,
                int(d.get("avoidable_dmg") or 0),
                d.get("category") or "",
                ", ".join(tags_list),
                json.dumps(tags_list, ensure_ascii=False),
            ))
        cur.executemany(
            """INSERT INTO deaths (
                report_code, raid_date, encounter_id, encounter_name, fight_id,
                death_order, is_early, offset_s, danger_s, win_s, player_name,
                player_class, role, spec, killing_blow, fatal_chain,
                damage_abilities_json, damage_total, healing_total, heal_sources_json,
                heal_ratio_pct, max_hp, overkill, is_close_call, armor_shred_hit,
                healer_mana_summary, healer_mana_json, survival_consume, avoidable_dmg,
                category, tags, tags_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            death_rows,
        )

        # Mechanics + mechanic offenders + unavoidable normal flag
        unav_names = {u.get("ability") for u in (mech_res.get("unavoidable_summary") or [])}
        full_clumps_count: collections.Counter = collections.Counter()
        for ab_nm, cl_list in (pos_res.get("clumps_by_ability") or {}).items():
            full_clumps_count[ab_nm] = len(cl_list or [])
        avoidable_by_player: collections.Counter = collections.Counter()
        mech_rows = []
        off_rows = []
        fault_event_rows = []
        for m_idx, u in enumerate(mech_res.get("unified") or [], start=1):
            aname = u.get("ability") or ""
            cls = u.get("classification") or ""
            flagged = 1 if u.get("flagged") else 0
            clumps = u.get("clumps") or []
            closest_yd = min((c.get("min_dist_yd") for c in clumps if c.get("min_dist_yd") is not None), default=None)
            clumps_cnt = max(len(clumps), full_clumps_count.get(aname, 0))
            ratio = u.get("ratio")
            attr_mode = u.get("attribution_mode") or "damage_taken"
            top_offs = []
            for o in (u.get("offenders") or [])[:3]:
                oname_t = o.get("name") or ""
                ocls_t = (p_by_name.get(oname_t) or roster_map.get(oname_t) or {}).get("class") or ""
                item: dict[str, Any] = {
                    "name": oname_t,
                    "class": ocls_t,
                    "role": o.get("role") or "",
                    "total": int(o.get("total") or 0),
                }
                if attr_mode == "fault":
                    item["attribution_mode"] = "fault"
                    item["fault_count"] = int(o.get("fault_count") or 0)
                    item["victims_total"] = int(o.get("victims_total") or 0)
                    item["avg_distance_yd"] = o.get("avg_distance_yd")
                    item["metric_label"] = o.get("metric_label") or ""
                top_offs.append(item)
            mech_rows.append((
                code,
                rdate,
                eid,
                ename,
                aname,
                cls,
                u.get("label") or "",
                u.get("applies_to") or "",
                flagged,
                1 if (aname in unav_names and not flagged) else 0,
                m_idx,
                int(u.get("our_nt_dpm") or 0),
                int(u.get("base_nt_dpm") or 0),
                float(ratio) if ratio is not None else None,
                1 if u.get("ratio_is_inf") else 0,
                int(u.get("total_raid_dmg") or 0),
                int(u.get("nt_dmg") or 0),
                int(u.get("tank_dmg") or 0),
                clumps_cnt,
                closest_yd,
                u.get("pos_note") or "",
                u.get("how_to_fix") or "",
                json.dumps(top_offs, ensure_ascii=False),
                attr_mode,
                u.get("fault_type") or "",
                u.get("fault_unit") or "",
                u.get("fault_label_singular") or "",
                u.get("fault_label_plural") or "",
                int(u.get("fault_count_total") or 0),
                int(u.get("attributed_pulls") or 0),
                int(u.get("total_pulls") or 0),
            ))
            for off in u.get("offenders") or []:
                oname = off.get("name") or ""
                orole = off.get("role") or ""
                ocls = (p_by_name.get(oname) or roster_map.get(oname) or {}).get("class") or ""
                otot = int(off.get("total") or 0)
                if flagged and cls in ("strictly_avoidable", "spread_positioning", "tank_only"):
                    if not (cls == "tank_only" and orole == "tank"):
                        avoidable_by_player[oname] += otot
                off_rows.append((
                    code,
                    rdate,
                    eid,
                    ename,
                    aname,
                    cls,
                    flagged,
                    oname,
                    ocls,
                    orole,
                    off.get("spec") or "",
                    otot,
                    int(off.get("per_pull") or 0),
                    int(off.get("best_pull") or 0),
                    off.get("attribution_mode") or "damage_taken",
                    int(off.get("fault_count") or 0),
                    float(off.get("per_pull_faults") or 0.0),
                    int(off.get("best_pull_faults") or 0),
                    int(off.get("raid_dmg_caused") or 0),
                    int(off.get("victims_total") or 0),
                    off.get("avg_distance_yd"),
                    off.get("metric_label") or "",
                ))
            for fev in u.get("fault_events") or []:
                fault_event_rows.append((
                    code,
                    rdate,
                    eid,
                    ename,
                    fev.get("fight_id"),
                    fev.get("offset_s"),
                    fev.get("ability_name") or aname,
                    fev.get("fault_type") or "",
                    fev.get("player_name") or "",
                    fev.get("player_class") or "",
                    fev.get("role") or "",
                    fev.get("spec") or "",
                    fev.get("evidence") or "",
                    fev.get("primary_target") or "",
                    fev.get("distance_yd"),
                    int(fev.get("victims_count") or 0),
                    int(fev.get("raid_dmg_caused") or 0),
                    ", ".join(fev.get("victims") or []),
                    fev.get("detail") or "",
                ))
        cur.executemany(
            """INSERT OR REPLACE INTO mechanics (
                report_code, raid_date, encounter_id, encounter_name, ability_name,
                classification, label, applies_to, flagged, is_unavoidable_normal,
                sort_order, our_nt_dpm, base_nt_dpm, baseline_ratio, ratio_is_inf,
                total_raid_dmg, nt_dmg, tank_dmg, clumps_count, closest_yd,
                pos_note, how_to_fix, top_offenders_json,
                attribution_mode, fault_type, fault_unit, fault_label_singular,
                fault_label_plural, fault_count_total, attributed_pulls, total_pulls
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            mech_rows,
        )
        cur.executemany(
            """INSERT OR REPLACE INTO mechanic_offenders (
                report_code, raid_date, encounter_id, encounter_name, ability_name,
                classification, flagged, player_name, player_class, role, spec,
                total_dmg, per_pull_dmg, best_pull_dmg,
                attribution_mode, fault_count, per_pull_faults, best_pull_faults,
                raid_dmg_caused, victims_total, avg_distance_yd, metric_label
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            off_rows,
        )
        if fault_event_rows:
            cur.executemany(
                """INSERT INTO mechanic_faults (
                    report_code, raid_date, encounter_id, encounter_name, fight_id,
                    offset_s, ability_name, fault_type, player_name, player_class,
                    role, spec, evidence, primary_target, distance_yd,
                    victims_count, raid_dmg_caused, victims_text, detail
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                fault_event_rows,
            )

        # Clump events (deduplicated)
        seen_clumps: set[tuple[Any, Any, Any]] = set()
        clump_rows = []
        raw_clumps = list(pos_res.get("clump_violations") or [])
        for cl_list in (pos_res.get("clumps_by_ability") or {}).values():
            raw_clumps.extend(cl_list or [])
        for cl in raw_clumps:
            key = (cl.get("fight"), cl.get("offset_s"), cl.get("ability"))
            if key in seen_clumps:
                continue
            seen_clumps.add(key)
            pairs_str = ", ".join(
                f"{a}-{b} ({d}yd)" for a, b, d in (cl.get("close_pairs") or [])
            )
            clump_rows.append((
                code,
                rdate,
                eid,
                ename,
                cl.get("fight"),
                cl.get("offset_s"),
                cl.get("ability") or "",
                cl.get("target_spread_yd"),
                int(cl.get("player_count") or 0),
                cl.get("min_dist_yd"),
                cl.get("avg_dist_yd"),
                int(cl.get("total_dmg") or 0),
                ", ".join(cl.get("players_hit") or []),
                pairs_str,
                json.dumps(cl.get("actors") or [], ensure_ascii=False),
            ))
        cur.executemany(
            """INSERT INTO clump_events (
                report_code, raid_date, encounter_id, encounter_name, fight_id,
                offset_s, ability_name, target_spread_yd, player_count,
                min_dist_yd, avg_dist_yd, total_dmg, players_hit, close_pairs,
                actors_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            clump_rows,
        )

        # Dispel discipline summary & participants (fight-aware all_capable vs controlled)
        disp_sum_rows = []
        disp_part_rows = []
        for dm in (mech_res.get("dispels") or []):
            if int(dm.get("applications") or 0) == 0 and int(dm.get("dispels") or 0) == 0:
                continue
            ab_nm = str(dm.get("ability") or "")
            sch = str(dm.get("school") or "")
            dmode = str(dm.get("mode") or "all_capable")
            bozo_l = dm.get("bozo_list") or []
            low_l = dm.get("low_list") or []
            praise_l = dm.get("praise_list") or []
            disp_sum_rows.append((
                code,
                rdate,
                eid,
                ename,
                ab_nm,
                sch,
                dmode,
                int(dm.get("applications") or 0),
                int(dm.get("dispels") or 0),
                int(dm.get("self_dispels") or 0),
                int(dm.get("deaths") or 0),
                float(dm["too_fast_s"]) if dm.get("too_fast_s") is not None else None,
                float(dm["too_slow_s"]) if dm.get("too_slow_s") is not None else None,
                float(dm["median_delay_s"]) if dm.get("median_delay_s") is not None else None,
                int(dm.get("too_fast_count") or 0),
                int(dm.get("good_window_count") or 0),
                int(dm.get("too_slow_count") or 0),
                int(dm.get("eligible_count") or 0),
                float(dm.get("fair_share") or 0.0),
                str(dm.get("on_dispel") or ""),
                str(dm.get("explanation") or ""),
                len(bozo_l),
                len(low_l),
                len(praise_l),
            ))
            for pt in (dm.get("participants") or []):
                pnm = str(pt.get("player_name") or "")
                if not pnm:
                    continue
                disp_part_rows.append((
                    code,
                    rdate,
                    eid,
                    ename,
                    ab_nm,
                    sch,
                    dmode,
                    pnm,
                    str(pt.get("class") or ""),
                    str(pt.get("spec") or ""),
                    str(pt.get("role") or ""),
                    int(pt.get("dispels") or 0),
                    int(pt.get("fast_dispels") or 0),
                    int(pt.get("self_dispels") or 0),
                    1 if pt.get("eligible") else 0,
                    float(pt["alive_pct"]) if pt.get("alive_pct") is not None else None,
                    str(pt.get("status") or "ok"),
                    str(pt.get("detail") or ""),
                ))
        if disp_sum_rows:
            cur.executemany(
                """INSERT OR REPLACE INTO dispel_summary (
                    report_code, raid_date, encounter_id, encounter_name, ability_name,
                    school, mode, applications, dispels, self_dispels, deaths,
                    too_fast_s, too_slow_s, median_delay_s,
                    too_fast_count, good_window_count, too_slow_count,
                    eligible_count, fair_share, on_dispel, explanation,
                    bozo_count, low_count, praise_count
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                disp_sum_rows,
            )
        if disp_part_rows:
            cur.executemany(
                """INSERT OR REPLACE INTO dispel_participants (
                    report_code, raid_date, encounter_id, encounter_name, ability_name,
                    school, mode, player_name, class, spec, role,
                    dispels, fast_dispels, self_dispels, eligible, alive_pct, status, detail
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                disp_part_rows,
            )

        # Tank armor shred (per fight + non-tank swap hits)
        ts_obj = mech_res.get("tank_swap") or {}
        nt_hits_json = json.dumps(ts_obj.get("non_tank_hits") or [], ensure_ascii=False)
        shred_rows = []
        for t in pos_res.get("tank_armor_shred") or []:
            tname = t.get("name") or ""
            tmeta = p_by_name.get(tname) or roster_map.get(tname) or {}
            by_fight = t.get("by_fight") or {}
            if by_fight:
                for fid_k, fd in by_fight.items():
                    shred_rows.append((
                        code,
                        rdate,
                        eid,
                        ename,
                        int(fid_k),
                        tname,
                        tmeta.get("class") or "",
                        tmeta.get("spec") or "",
                        int(t.get("baseline_armor") or 0),
                        int(t.get("threshold_armor") or 0),
                        int(fd.get("hits") or 0),
                        int(fd.get("dmg") or 0),
                        int(fd.get("min_armor") or 0),
                        int(t.get("total_melee_hits") or 0),
                        nt_hits_json,
                    ))
            elif int(t.get("total_melee_hits") or 0) > 0:
                shred_rows.append((
                    code,
                    rdate,
                    eid,
                    ename,
                    0,
                    tname,
                    tmeta.get("class") or "",
                    tmeta.get("spec") or "",
                    int(t.get("baseline_armor") or 0),
                    int(t.get("threshold_armor") or 0),
                    0,
                    0,
                    t.get("worst_armor"),
                    int(t.get("total_melee_hits") or 0),
                    nt_hits_json,
                ))
        cur.executemany(
            """INSERT OR REPLACE INTO tank_armor_shred (
                report_code, raid_date, encounter_id, encounter_name, fight_id,
                tank_name, tank_class, tank_spec, baseline_armor, threshold_armor,
                shredded_hits, shredded_dmg, min_armor, total_melee_hits,
                non_tank_hits_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            shred_rows,
        )

        # Add switches
        add_rows = []
        for add in mech_res.get("priority_adds") or []:
            aname = add.get("add_name") or ""
            share = add.get("share_pct")
            active_s = add.get("active_s")
            fid = add.get("fight") or best_meta.get("fight") or 0
            for pl in add.get("players") or []:
                pl_name = pl.get("name") or ""
                pmeta = p_by_name.get(pl_name) or roster_map.get(pl_name) or {}
                add_rows.append((
                    code,
                    rdate,
                    eid,
                    ename,
                    int(fid),
                    aname,
                    share,
                    active_s,
                    pl_name,
                    pmeta.get("class") or "",
                    pl.get("role") or "",
                    pl.get("spec") or "",
                    pl.get("delay_s"),
                    int(pl.get("total_dmg") or 0),
                    int(pl.get("hits") or 0),
                ))
        cur.executemany(
            """INSERT OR REPLACE INTO add_switches (
                report_code, raid_date, encounter_id, encounter_name, fight_id,
                add_name, add_share_pct, add_active_s, player_name, player_class,
                role, spec, delay_s, total_dmg, hits
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            add_rows,
        )

        # Raid debuffs
        debuff_rows = [
            (
                code,
                rdate,
                eid,
                ename,
                rd.get("name") or "",
                rd.get("category") or "utility",
                rd.get("icon_spell_id"),
                rd.get("uptime_pct"),
                rd.get("target_pct"),
                int(rd.get("uses") or 0),
                1 if rd.get("low") else 0,
                rd.get("impact") or "",
                rd.get("boss_casts_total"),
                rd.get("boss_casts_per_pull"),
                rd.get("trash_casts_total"),
                rd.get("trash_casts_per_pull"),
                rd.get("trash_uptime_pct"),
                json.dumps(rd.get("casters") or [], ensure_ascii=False),
            )
            for rd in (perf_res.get("raid_debuffs") or [])
        ]
        cur.executemany(
            """INSERT OR REPLACE INTO raid_debuffs (
                report_code, raid_date, encounter_id, encounter_name, debuff_name,
                category, icon_spell_id, uptime_pct, target_pct, uses, is_low, impact,
                boss_casts_total, boss_casts_per_pull, trash_casts_total,
                trash_casts_per_pull, trash_uptime_pct, casters_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            debuff_rows,
        )

        # Interrupts by player (encounter-scoped)
        int_by_pid: collections.Counter = collections.Counter()
        for entry in eb["tables"].get("interrupts") or []:
            pid = entry.get("id")
            if isinstance(pid, int):
                int_by_pid[pid] += int(entry.get("total") or 0)

        # Player performance
        healer_detail_map = {h["name"]: h for h in (heal_res.get("healers") or [])}
        perf_rows = []
        for group_role, rows_list in (
            ("dps", perf_res.get("dps") or []),
            ("tank", perf_res.get("tanks") or []),
            ("healer", perf_res.get("healers") or []),
        ):
            for r in rows_list:
                pname = r.get("name") or ""
                pmeta = p_by_name.get(pname) or roster_map.get(pname) or {}
                pid = r.get("id") or pmeta.get("id")
                hdet = healer_detail_map.get(pname) or {}
                cpm_val = r.get("cpm") if r.get("cpm") is not None else hdet.get("cpm")
                perf_rows.append((
                    code,
                    rdate,
                    eid,
                    ename,
                    pname,
                    pmeta.get("class") or "",
                    r.get("spec") or pmeta.get("spec") or "",
                    group_role,
                    r.get("ilvl"),
                    r.get("overall_dps"),
                    r.get("best_dps"),
                    r.get("boss_dps"),
                    r.get("add_dps"),
                    r.get("overall_hps"),
                    r.get("best_hps"),
                    r.get("overheal_pct"),
                    r.get("active_pct"),
                    r.get("alive_pct"),
                    r.get("active_while_alive_pct"),
                    cpm_val,
                    int(r.get("dispels") or 0),
                    int(int_by_pid.get(pid, 0)) if pid is not None else 0,
                    r.get("rank_pct"),
                    r.get("bracket_pct"),
                    r.get("bench_pct"),
                    int(deaths_by_player.get(pname, 0)),
                    int(early_by_player.get(pname, 0)),
                    int(avoidable_by_player.get(pname, 0)),
                    "; ".join(r.get("flags") or []),
                ))
        cur.executemany(
            """INSERT OR REPLACE INTO player_performance (
                report_code, raid_date, encounter_id, encounter_name, player_name,
                class, spec, role, ilvl, overall_dps, best_dps, boss_dps, add_dps,
                overall_hps, best_hps, overheal_pct, active_pct, alive_pct,
                active_while_alive_pct, cpm, dispels, interrupts, rank_pct,
                bracket_pct, bench_pct, deaths, early_deaths, avoidable_dmg, flags
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            perf_rows,
        )

        # Tank survivability
        ts_rows = []
        for t in heal_res.get("tank_coverage") or []:
            tname = t.get("name") or ""
            tmeta = p_by_name.get(tname) or roster_map.get(tname) or {}
            ts_rows.append((
                code,
                rdate,
                eid,
                ename,
                tname,
                tmeta.get("class") or "",
                t.get("spec") or "",
                int(t.get("dmg_taken") or 0),
                t.get("heal_received"),
                t.get("coverage_pct"),
                t.get("melee_mit_pct"),
                int(t.get("melee_crits") or 0),
                int(t.get("melee_crushes") or 0),
                int(t.get("early_deaths") or 0),
                int(t.get("shredded_hits") or 0),
                json.dumps(t.get("top_healers") or [], ensure_ascii=False),
                json.dumps(t.get("flags") or [], ensure_ascii=False),
            ))
        cur.executemany(
            """INSERT OR REPLACE INTO tank_survivability (
                report_code, raid_date, encounter_id, encounter_name, tank_name,
                class, spec, dmg_taken, heal_received, coverage_pct, melee_mit_pct,
                melee_crits, melee_crushes, early_deaths, shredded_hits,
                top_healers_json, flags_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            ts_rows,
        )

        # Healer details
        hd_rows = []
        for h in heal_res.get("healers") or []:
            hname = h.get("name") or ""
            hmeta = p_by_name.get(hname) or roster_map.get(hname) or {}
            top_sp = ", ".join(
                f"{sp.get('name', '?')} {sp.get('share_pct', 0):.0f}%"
                for sp in (h.get("top_spells") or [])[:4]
            )
            hd_rows.append((
                code,
                rdate,
                eid,
                ename,
                hname,
                hmeta.get("class") or "",
                h.get("spec") or "",
                h.get("overall_hps"),
                h.get("raw_hps"),
                h.get("best_hps"),
                h.get("overheal_pct"),
                h.get("active_pct"),
                h.get("cpm"),
                int(h.get("dispels") or 0),
                h.get("dispel_schools") or "-",
                h.get("mana_min_pct"),
                h.get("mana_med_pct"),
                h.get("tank_share_pct"),
                int(h.get("triage_attempts") or 0),
                int(h.get("triage_healing") or 0),
                ", ".join(h.get("mana_recovery") or []),
                top_sp,
                json.dumps(h.get("top_spells") or [], ensure_ascii=False),
            ))
        cur.executemany(
            """INSERT OR REPLACE INTO healer_details (
                report_code, raid_date, encounter_id, encounter_name, player_name,
                class, spec, overall_hps, raw_hps, best_hps, overheal_pct, active_pct,
                cpm, dispels, dispel_schools, mana_min_pct, mana_med_pct,
                tank_share_pct, triage_attempts, triage_healing, mana_recovery,
                top_spells, top_spells_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            hd_rows,
        )

        # Encounter-scoped exact best-pull gear
        if eid > 0:
            _insert_gear_rows(cur, code, rdate, eid, ename, enc_out["gear"])

        # Encounter-scoped ability casts
        enc_boss_min = max(1e-6, float(eb.get("total_boss_ms") or 0) / 60_000.0)
        enc_cast_rows = []
        for entry in eb["tables"].get("casts") or []:
            pid = entry.get("id")
            p = eb["players_by_id"].get(pid)
            if not p:
                continue
            merged_c: dict[str, int] = collections.defaultdict(int)
            for ab in entry.get("abilities") or []:
                nm = ab.get("name") or ""
                cnt = int(ab.get("total") or 0)
                if nm and cnt > 0:
                    merged_c[nm] += cnt
            for nm, cnt in merged_c.items():
                enc_cast_rows.append((
                    code, rdate, eid, ename, p["name"], p["role"], p["spec"],
                    nm, cnt, round(cnt / enc_boss_min, 2),
                ))
        cur.executemany(
            """INSERT OR REPLACE INTO ability_casts (
                report_code, raid_date, encounter_id, encounter_name, player_name,
                role, spec, ability_name, casts, cpm
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            enc_cast_rows,
        )


def _update_meta(conn: sqlite3.Connection) -> None:
    cnt = conn.execute("SELECT COUNT(*) FROM reports").fetchone()[0]
    acnt = conn.execute("SELECT COUNT(*) FROM audits").fetchone()[0]
    ncnt = conn.execute("SELECT COUNT(*) FROM report_annotations").fetchone()[0]
    now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    conn.executemany(
        "INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
        [
            ("schema_version", SCHEMA_VERSION),
            ("built_at", now),
            ("report_count", str(cnt)),
            ("audit_count", str(acnt)),
            ("annotation_count", str(ncnt)),
        ],
    )


def build_db(
    data_dir: str = common.DATA_DIR,
    ref_dir: str = common.REF_DIR,
    db_path: str | None = None,
    report_code: str | None = None,
    editorial_dir: str | None = None,
    editorial_only: bool = False,
) -> dict[str, Any]:
    """Build or incrementally update data/raids.sqlite from data/ + reference/ + editorial/."""
    target = db_path or os.path.join(data_dir, "raids.sqlite")
    ed_dir = editorial_dir if editorial_dir is not None else editorial.DEFAULT_EDITORIAL_DIR
    os.makedirs(os.path.dirname(os.path.abspath(target)), exist_ok=True)
    t0 = time.monotonic()

    # Incremental upsert or editorial-only sync if DB exists with matching schema version
    if (report_code or editorial_only) and os.path.isfile(target):
        try:
            conn = sqlite3.connect(target, timeout=5.0)
            row = conn.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
            if row and row[0] == SCHEMA_VERSION:
                tables_present = {
                    r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
                }
                clump_cols = {
                    r[1] for r in conn.execute("PRAGMA table_info(clump_events)").fetchall()
                } if "clump_events" in tables_present else set()
                mech_cols = {
                    r[1] for r in conn.execute("PRAGMA table_info(mechanics)").fetchall()
                } if "mechanics" in tables_present else set()
                off_cols = {
                    r[1] for r in conn.execute("PRAGMA table_info(mechanic_offenders)").fetchall()
                } if "mechanic_offenders" in tables_present else set()
                mrule_cols = {
                    r[1] for r in conn.execute("PRAGMA table_info(mechanic_rules)").fetchall()
                } if "mechanic_rules" in tables_present else set()
                disp_cols = {
                    r[1] for r in conn.execute("PRAGMA table_info(dispel_summary)").fetchall()
                } if "dispel_summary" in tables_present else set()
                has_spell_ids = (
                    "icons" in tables_present
                    and conn.execute("SELECT 1 FROM icons WHERE kind = 'spell_id' LIMIT 1").fetchone() is not None
                )
                has_new_schema = (
                    {"roster_members", "roster_aliases", "player_gear_diff", "mechanic_faults", "mechanic_links", "dispel_summary", "dispel_participants"}.issubset(tables_present)
                    and "actors_json" in clump_cols
                    and "attribution_mode" in mech_cols
                    and "fault_count" in off_cols
                    and {"fault_type", "mechanic_kind", "spell_ids_json", "dispel_school", "dispel_mode"}.issubset(mrule_cols)
                    and "bozo_count" in disp_cols
                    and has_spell_ids
                )
                if has_new_schema:
                    conn.execute("PRAGMA journal_mode = DELETE")
                    with conn:
                        if not editorial_only and report_code:
                            _ingest_reference_rules(conn.cursor(), ref_dir)
                            _ingest_wowsims_reference(conn.cursor(), ref_dir)
                            _ingest_roster(conn.cursor(), ref_dir)
                            _ingest_fallback_icons(conn.cursor())
                            _ingest_consume_reference(conn.cursor(), ref_dir)
                            _ingest_report_conn(conn, report_code, data_dir, ref_dir)
                            _build_player_gear_diff(conn, ref_dir)
                        acnt, ncnt = editorial.ingest_all_editorial_conn(conn, editorial_dir=ed_dir)
                        _update_meta(conn)
                    cnt = conn.execute("SELECT COUNT(*) FROM reports").fetchone()[0]
                    conn.close()
                    return {
                        "db_path": target,
                        "mode": "editorial_sync" if editorial_only else "upsert",
                        "schema_version": SCHEMA_VERSION,
                        "reports_indexed": cnt,
                        "audits_indexed": acnt,
                        "annotations_indexed": ncnt,
                        "upserted": report_code,
                        "size_bytes": os.path.getsize(target),
                        "elapsed_s": round(time.monotonic() - t0, 2),
                    }
            conn.close()
        except sqlite3.Error:
            pass  # Fall through to clean atomic rebuild

    # Full atomic rebuild (write temp file, swap into place)
    codes = _list_report_codes(data_dir)
    if not codes:
        raise SystemExit(f"No archived reports found in {data_dir}")
    tmp_path = f"{target}.tmp.{os.getpid()}"
    if os.path.exists(tmp_path):
        os.unlink(tmp_path)
    conn = sqlite3.connect(tmp_path, timeout=5.0)
    try:
        conn.execute("PRAGMA journal_mode = DELETE")
        conn.executescript(SCHEMA_SQL)
        with conn:
            _ingest_reference_rules(conn.cursor(), ref_dir)
            _ingest_wowsims_reference(conn.cursor(), ref_dir)
            _ingest_roster(conn.cursor(), ref_dir)
            _ingest_fallback_icons(conn.cursor())
            _ingest_consume_reference(conn.cursor(), ref_dir)
            for c in codes:
                _ingest_report_conn(conn, c, data_dir, ref_dir)
            _build_player_gear_diff(conn, ref_dir)
            acnt, ncnt = editorial.ingest_all_editorial_conn(conn, editorial_dir=ed_dir)
            _update_meta(conn)
        conn.close()
        os.replace(tmp_path, target)
    except Exception:
        conn.close()
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)
        raise

    return {
        "db_path": target,
        "mode": "rebuild",
        "schema_version": SCHEMA_VERSION,
        "reports_indexed": len(codes),
        "audits_indexed": acnt,
        "annotations_indexed": ncnt,
        "codes": codes,
        "size_bytes": os.path.getsize(target),
        "elapsed_s": round(time.monotonic() - t0, 2),
    }


# --- Read-only query layer -------------------------------------------------------------------

_ALLOWED_AUTHORIZER_ACTIONS = {
    sqlite3.SQLITE_SELECT,
    sqlite3.SQLITE_READ,
    sqlite3.SQLITE_RECURSIVE,
}


def _ro_authorizer(action: int, arg1: Any, arg2: Any, db_name: Any, source: Any) -> int:
    if action in _ALLOWED_AUTHORIZER_ACTIONS:
        return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_FUNCTION:
        if isinstance(arg2, str) and arg2.lower() == "load_extension":
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY


def _strip_sql_literals_and_comments(sql: str) -> str:
    pattern = re.compile(r"--[^\n]*|/\*[\s\S]*?\*/|'(?:''|[^'])*'|\"(?:\"\"|[^\"])*\"")
    return pattern.sub(" ", sql)


def _validate_select_sql(sql: str) -> str:
    q = (sql or "").strip()
    if not q:
        raise ValueError("SQL query is empty")
    if q.endswith(";"):
        q = q[:-1].strip()
    cleaned = _strip_sql_literals_and_comments(q)
    if ";" in cleaned:
        raise ValueError("Only a single SELECT statement is allowed (no semicolons).")
    first = cleaned.lstrip().split(None, 1)[0].upper() if cleaned.strip() else ""
    if first not in ("SELECT", "WITH"):
        raise ValueError(f"Only SELECT / WITH read-only queries are allowed (got {first or 'empty'}).")
    return q


def _open_ro(db_path: str) -> sqlite3.Connection:
    if not os.path.isfile(db_path):
        raise FileNotFoundError(
            f"SQLite index not found at {db_path}. "
            "Run: python3 scripts/raid_db.py build"
        )
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=3.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only = ON")
    deadline = time.monotonic() + QUERY_TIMEOUT_S

    def _progress() -> int:
        return 1 if time.monotonic() > deadline else 0

    conn.set_progress_handler(_progress, 10_000)
    conn.set_authorizer(_ro_authorizer)
    return conn


def _cell(val: Any) -> str:
    if val is None or val == "":
        return "-"
    if isinstance(val, float):
        if val == int(val):
            return str(int(val))
        return f"{val:.1f}"
    s = str(val).replace("|", "\\|").replace("\n", " ").strip()
    return s if len(s) <= 80 else s[:77] + "..."


def _md_table(headers: list[str], rows: list[list[Any]]) -> str:
    if not rows:
        return "_No matching rows._"
    out = [
        "| " + " | ".join(headers) + " |",
        "|" + "|".join("---" for _ in headers) + "|",
    ]
    for r in rows:
        out.append("| " + " | ".join(_cell(x) for x in r) + " |")
    return "\n".join(out)


def _fmt_parse(rank_pct: Any, bracket_pct: Any) -> str:
    if rank_pct is None:
        return "-"
    if bracket_pct is not None:
        return f"{rank_pct}({bracket_pct})"
    return str(rank_pct)


def _clamp(text: str, max_chars: int = MAX_RESULT_CHARS) -> str:
    if len(text) <= max_chars:
        return text
    suffix = "\n\n... _(truncated at 8,000 chars — narrow your filter/limit)_"
    return text[: max(0, max_chars - len(suffix))].rstrip() + suffix


def _resolve_report(conn: sqlite3.Connection, report: str | None) -> str | None:
    if not report:
        return None
    r = str(report).strip()
    row = conn.execute("SELECT code FROM reports WHERE code = ?", (r,)).fetchone()
    if row:
        return row["code"]
    row = conn.execute(
        "SELECT code FROM reports WHERE label LIKE ? OR raid_date = ? ORDER BY raid_date DESC LIMIT 1",
        (f"%{r}%", r),
    ).fetchone()
    return row["code"] if row else r


def _latest_report_code(conn: sqlite3.Connection) -> str | None:
    row = conn.execute("SELECT code FROM reports ORDER BY raid_date DESC, fetched_at DESC LIMIT 1").fetchone()
    return row["code"] if row else None


def _enc_clause(enc: str | int | None, prefix: str = "") -> tuple[str, list[Any]]:
    if enc is None or str(enc).strip() == "":
        return "", []
    s = str(enc).strip()
    if s.isdigit():
        return f" AND {prefix}encounter_id = ?", [int(s)]
    return f" AND LOWER({prefix}encounter_name) LIKE LOWER(?)", [f"%{s}%"]


def query_raids(conn: sqlite3.Connection) -> str:
    rows = conn.execute(
        """SELECT code, raid_date, zone, label, pulls, kills, wipes, fetched_at
           FROM reports ORDER BY raid_date DESC, fetched_at DESC"""
    ).fetchall()
    enc_counts = {
        r["report_code"]: r["n"]
        for r in conn.execute("SELECT report_code, COUNT(*) AS n FROM encounters GROUP BY report_code").fetchall()
    }
    tbl = [
        [r["code"], r["raid_date"], r["zone"], r["pulls"], r["kills"], r["wipes"], enc_counts.get(r["code"], 0), r["label"]]
        for r in rows
    ]
    return _clamp("### Archived Raids\n\n" + _md_table(
        ["Code", "Date", "Zone", "Pulls", "Kills", "Wipes", "Bosses", "Label"], tbl
    ))


def query_priorities(conn: sqlite3.Connection, report: str | None = None) -> str:
    ecode = _resolve_report(conn, report) or _latest_report_code(conn)
    if not ecode:
        return "No archived raids found."
    rep = conn.execute("SELECT * FROM reports WHERE code = ?", (ecode,)).fetchone()
    if not rep:
        return f"No report matching `{report}`."
    lines = [f"### Top Priorities & Scorecard — {rep['label']} (`{ecode}`)\n"]

    prios = conn.execute(
        """SELECT priority_rank, impact, boss_name, headline, subdetail, owner_text, fix_text
           FROM report_priorities WHERE report_code = ? ORDER BY priority_rank ASC""",
        (ecode,),
    ).fetchall()
    if prios:
        lines.append("#### Top Priorities")
        lines.append(_md_table(
            ["#", "Impact", "Boss", "Finding", "Owners", "Fix"],
            [
                [
                    p["priority_rank"],
                    p["impact"],
                    p["boss_name"],
                    f"{p['headline']}: {p['subdetail']}" if p["subdetail"] else p["headline"],
                    p["owner_text"],
                    p["fix_text"],
                ]
                for p in prios
            ],
        ))
        lines.append("")

    encs = conn.execute(
        """SELECT encounter_name, pulls, kills, wipes, best_kill, best_hp_left_pct,
                  best_duration_s, early_deaths, raid_dps, raid_hps, primary_bottleneck
           FROM encounters WHERE report_code = ? ORDER BY sort_order ASC""",
        (ecode,),
    ).fetchall()
    if encs:
        lines.append("#### Boss Scorecard")
        lines.append(_md_table(
            ["Boss", "Pulls", "Best", "Dur", "EarlyD", "DPS", "HPS", "Bottleneck"],
            [
                [
                    e["encounter_name"],
                    f"{e['pulls']} ({e['kills']}K/{e['wipes']}W)",
                    "KILL" if e["best_kill"] else f"{e['best_hp_left_pct']}%",
                    f"{e['best_duration_s']}s",
                    e["early_deaths"],
                    e["raid_dps"],
                    e["raid_hps"],
                    e["primary_bottleneck"],
                ]
                for e in encs
            ],
        ))
    return _clamp("\n".join(lines))


def query_boss(conn: sqlite3.Connection, encounter: str, report: str | None = None) -> str:
    ecode = _resolve_report(conn, report)
    params: list[Any] = []
    sql = "SELECT * FROM encounters WHERE 1=1"
    if ecode:
        sql += " AND report_code = ?"
        params.append(ecode)
    ec, ep = _enc_clause(encounter)
    sql += ec + " ORDER BY raid_date DESC, is_progression DESC LIMIT 1"
    params.extend(ep)
    enc = conn.execute(sql, params).fetchone()
    if not enc:
        return f"No encounter matching `{encounter}`" + (f" in report `{report}`." if report else ".")

    rc, eid = enc["report_code"], enc["encounter_id"]
    lines = [f"### {enc['encounter_name']} — {enc['raid_date']} (`{rc}`, eid `{eid}`)"]
    res_s = f"{enc['kills']}K / {enc['wipes']}W ({enc['pulls']} pulls)"
    best_outcome = "KILL" if enc["best_kill"] else f"{enc['best_hp_left_pct']}% left"
    best_s = f"#{enc['best_fight_id']} {best_outcome} ({enc['best_duration_s']}s)"
    gap_s = f" | Kill-Gap: **{enc['kill_gap_hp']:,} HP (~{enc['kill_gap_s']}s)**" if enc["kill_gap_hp"] else ""
    hp_s = f" | Boss HP: {enc['boss_max_hp']:,}" if enc["boss_max_hp"] else ""
    lines.append(f"\n{res_s} · Best: {best_s} · Deaths: {enc['deaths']}{hp_s}{gap_s} · Pos: {'yes' if enc['has_positioning'] else 'no'}\n")

    mechs = conn.execute(
        """SELECT ability_name, label, our_nt_dpm, base_nt_dpm, baseline_ratio, clumps_count, closest_yd, pos_note
           FROM mechanics WHERE report_code = ? AND encounter_id = ? AND flagged = 1
           ORDER BY COALESCE(baseline_ratio, 0) DESC, nt_dmg DESC LIMIT 8""",
        (rc, eid),
    ).fetchall()
    if mechs:
        lines.append("#### Flagged Mechanics")
        lines.append(_md_table(
            ["Ability", "Label", "Ours/m", "Clean/m", "Ratio", "Clumps", "Positioning"],
            [[m["ability_name"], m["label"], m["our_nt_dpm"], m["base_nt_dpm"],
              f"{m['baseline_ratio']:.1f}x" if m["baseline_ratio"] is not None else "-",
              m["clumps_count"], m["pos_note"]] for m in mechs],
        ))
        lines.append("")

    shreds = conn.execute(
        """SELECT tank_name, SUM(shredded_hits) AS hits, SUM(shredded_dmg) AS dmg, MIN(min_armor) AS min_ar, MAX(baseline_armor) AS base_ar
           FROM tank_armor_shred WHERE report_code = ? AND encounter_id = ? AND shredded_hits > 0
           GROUP BY tank_name ORDER BY hits DESC""",
        (rc, eid),
    ).fetchall()
    if shreds:
        lines.append("#### Tank Armor-Shred Hits")
        lines.append(_md_table(
            ["Tank", "Shred Hits", "Dmg", "Min Armor", "Baseline"],
            [[s["tank_name"], s["hits"], f"{s['dmg']:,}", s["min_ar"], s["base_ar"]] for s in shreds],
        ))
        lines.append("")

    perfs = conn.execute(
        """SELECT player_name, role, spec, rank_pct, bracket_pct, boss_dps, add_dps, best_hps, active_pct, cpm, early_deaths, flags
           FROM player_performance WHERE report_code = ? AND encounter_id = ?
           ORDER BY CASE role WHEN 'tank' THEN 0 WHEN 'dps' THEN 1 ELSE 2 END, COALESCE(best_dps, 0) DESC, COALESCE(best_hps, 0) DESC""",
        (rc, eid),
    ).fetchall()
    if perfs:
        lines.append("#### Roster Performance")
        lines.append(_md_table(
            ["Player", "Role", "Spec", "Parse", "BossDPS", "AddDPS", "HPS", "Act%", "CPM", "ED", "Flags"],
            [[p["player_name"], p["role"], p["spec"],
              _fmt_parse(p["rank_pct"], p["bracket_pct"]),
              p["boss_dps"], p["add_dps"], p["best_hps"], p["active_pct"], p["cpm"], p["early_deaths"], p["flags"]]
             for p in perfs],
        ))
    return _clamp("\n".join(lines))


def _resolve_player_query(conn: sqlite3.Connection, identifier: str) -> tuple[str | None, list[str]]:
    """Resolve a Discord ID (<@123> / 123), discord_name, main, or alt into (main_name, [chars])."""
    raw = str(identifier or "").strip()
    if not raw:
        return None, []
    # Check Discord mention or numeric ID
    m = re.match(r"^<@!?(\d+)>$", raw)
    discord_id = m.group(1) if m else (raw if raw.isdigit() and len(raw) >= 15 else "")
    has_roster = bool(
        conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='roster_aliases'").fetchone()
    )
    if has_roster:
        hit = None
        if discord_id:
            hit = conn.execute(
                "SELECT main_name FROM roster_aliases WHERE discord_id = ? ORDER BY is_main DESC LIMIT 1",
                (discord_id,),
            ).fetchone()
        if not hit:
            hit = conn.execute(
                """SELECT main_name FROM roster_aliases
                   WHERE LOWER(character_name) = LOWER(?) OR LOWER(main_name) = LOWER(?)
                      OR (discord_name != '' AND LOWER(discord_name) = LOWER(?))
                   ORDER BY is_main DESC LIMIT 1""",
                (raw, raw, raw),
            ).fetchone()
        if hit:
            main_name = str(hit[0])
            chars = [
                str(r[0])
                for r in conn.execute(
                    "SELECT character_name FROM roster_aliases WHERE main_name = ? ORDER BY is_main DESC, character_name ASC",
                    (main_name,),
                ).fetchall()
            ]
            return main_name, chars
    return None, []


def query_attendance(
    conn: sqlite3.Connection,
    zone: str | None = None,
    player: str | None = None,
) -> str:
    has_roster = bool(
        conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='roster_aliases'").fetchone()
    )
    rep_ddl = (conn.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='reports'").fetchone() or [""])[0] or ""
    order_start = "COALESCE(start_ms, 0)" if "start_ms" in rep_ddl.lower() else "0"
    rep_params: list[Any] = []
    rep_sql = f"SELECT code, raid_date, zone, {order_start} AS start_ms FROM reports WHERE 1=1"
    if zone:
        rep_sql += " AND LOWER(zone) LIKE LOWER(?)"
        rep_params.append(f"%{zone.strip()}%")
    rep_sql += " ORDER BY raid_date DESC, start_ms DESC, code DESC"
    reports = conn.execute(rep_sql, rep_params).fetchall()
    if not reports:
        return "No archived raids match that filter."
    total_raids = len(reports)
    rep_codes_chrono = [r["code"] for r in reports]  # newest first
    zone_by_code = {r["code"]: (r["zone"] or "Raid") for r in reports}
    date_by_code = {r["code"]: (r["raid_date"] or "") for r in reports}

    alias_to_main: dict[str, str] = {}
    if has_roster:
        for r in conn.execute("SELECT character_name, main_name FROM roster_aliases").fetchall():
            alias_to_main[str(r[0])] = str(r[1])

    q_codes = ",".join("?" for _ in rep_codes_chrono)
    rp_rows = conn.execute(
        f"""SELECT report_code, player_name, role
            FROM report_players WHERE report_code IN ({q_codes})""",
        rep_codes_chrono,
    ).fetchall()

    members: dict[str, dict[str, Any]] = {}
    for r in rp_rows:
        rc = r["report_code"]
        pname = str(r["player_name"])
        main = alias_to_main.get(pname, pname)
        ent = members.setdefault(main, {
            "main": main,
            "role": str(r["role"] or ""),
            "codes": set(),
            "zones": collections.Counter(),
            "chars": set(),
            "last_date": "",
        })
        if rc not in ent["codes"]:
            ent["codes"].add(rc)
            ent["zones"][zone_by_code[rc]] += 1
        ent["chars"].add(pname)
        d = date_by_code[rc]
        if d > ent["last_date"]:
            ent["last_date"] = d
            ent["role"] = str(r["role"] or ent["role"])

    filter_main, filter_chars = _resolve_player_query(conn, player) if player else (None, [])
    if player:
        needle = player.strip().lower()
        target_set = {c.lower() for c in filter_chars} | ({filter_main.lower()} if filter_main else set())
        members = {
            k: v for k, v in members.items()
            if (target_set and (k.lower() in target_set or any(c.lower() in target_set for c in v["chars"])))
            or needle in k.lower()
            or any(needle in c.lower() for c in v["chars"])
        }

    out_rows = []
    for main, ent in sorted(members.items(), key=lambda kv: (-len(kv[1]["codes"]), kv[0].lower())):
        attended = len(ent["codes"])
        pct = round(attended / total_raids * 100.0) if total_raids else 0
        # Current consecutive streak from newest raid backwards
        streak = 0
        for rc in rep_codes_chrono:
            if rc in ent["codes"]:
                streak += 1
            else:
                break
        zones_s = ", ".join(f"{z}:{cnt}" for z, cnt in sorted(ent["zones"].items()))
        alts = sorted(c for c in ent["chars"] if c.lower() != main.lower())
        disp_name = f"{main} (+{','.join(alts)})" if alts else main
        out_rows.append([
            disp_name, ent["role"] or "-", f"{attended}/{total_raids}", f"{pct}%",
            zones_s, streak, ent["last_date"],
        ])

    scope = f" (zone: `{zone}`)" if zone else ""
    return _clamp(
        f"### Raid Attendance{scope} — {total_raids} raid(s)\n\n"
        + _md_table(["Member", "Role", "Attended", "%", "By Zone", "Streak", "Last Seen"], out_rows)
    )


def query_player(conn: sqlite3.Connection, name: str, report: str | None = None, encounter: str | None = None) -> str:
    ecode = _resolve_report(conn, report)
    resolved_main, linked_chars = _resolve_player_query(conn, name)
    if linked_chars:
        ph = ",".join("?" for _ in linked_chars)
        params: list[Any] = list(linked_chars)
        sql = f"SELECT * FROM player_performance WHERE player_name IN ({ph})"
    else:
        params = [f"%{name.strip()}%"]
        sql = "SELECT * FROM player_performance WHERE LOWER(player_name) LIKE LOWER(?)"
    if ecode:
        sql += " AND report_code = ?"
        params.append(ecode)
    ec, ep = _enc_clause(encounter)
    sql += ec + " ORDER BY raid_date DESC, encounter_name LIMIT 25"
    params.extend(ep)
    rows = conn.execute(sql, params).fetchall()
    if not rows:
        return f"No player records matching `{name}`."

    exact_name = resolved_main or rows[0]["player_name"]
    alts = [c for c in linked_chars if c.lower() != exact_name.lower()]
    alt_note = f" (alts: {', '.join(alts)})" if alts else ""
    lines = [f"### Player Profile: {exact_name}{alt_note}\n"]
    match_names = linked_chars or [rows[0]["player_name"]]
    r_ph = ",".join("?" for _ in match_names)
    r_params: list[Any] = list(match_names)
    r_sql = f"SELECT raid_date, report_code, player_name, spec, ilvl, missing_std_enchants_count, weak_items_count, prebis_pct, consume_score, elixir_uptime_pct, food_uptime_pct, missing_consumes FROM player_readiness WHERE player_name IN ({r_ph})"
    if ecode:
        r_sql += " AND report_code = ?"
        r_params.append(ecode)
    r_sql += " ORDER BY raid_date DESC LIMIT 10"
    rrows = conn.execute(r_sql, r_params).fetchall()
    if rrows:
        lines.append("#### Raid Readiness")
        lines.append(_md_table(
            ["Date", "Code", "Spec", "iLvl", "MissEnch", "Weak", "PreBiS%", "Cons", "Elix%", "Food%", "Missing"],
            [[r["raid_date"], r["report_code"], r["spec"], r["ilvl"], r["missing_std_enchants_count"],
              r["weak_items_count"], r["prebis_pct"], r["consume_score"], r["elixir_uptime_pct"],
              r["food_uptime_pct"], r["missing_consumes"]] for r in rrows],
        ))
        lines.append("")

    lines.append("#### Encounter Performance")
    lines.append(_md_table(
        ["Date", "Boss", "Role", "Parse", "BossDPS", "AddDPS", "HPS", "Act%", "CPM", "D/ED", "AvoidDmg", "Flags"],
        [[r["raid_date"], r["encounter_name"], r["role"],
          _fmt_parse(r["rank_pct"], r["bracket_pct"]),
          r["boss_dps"], r["add_dps"], r["best_hps"], r["active_pct"], r["cpm"],
          f"{r['deaths']}/{r['early_deaths']}", f"{r['avoidable_dmg']:,}", r["flags"]] for r in rows],
    ))
    return _clamp("\n".join(lines))


def query_deaths(
    conn: sqlite3.Connection,
    report: str | None = None,
    encounter: str | None = None,
    player: str | None = None,
    fight_id: int | None = None,
    early_only: bool = True,
    category: str | None = None,
    limit: int = 20,
) -> str:
    lim = max(1, min(int(limit or 20), MAX_SQL_LIMIT))
    ecode = _resolve_report(conn, report)
    params: list[Any] = []
    sql = "SELECT * FROM deaths WHERE 1=1"
    if early_only:
        sql += " AND is_early = 1"
    if ecode:
        sql += " AND report_code = ?"
        params.append(ecode)
    ec, ep = _enc_clause(encounter)
    sql += ec
    params.extend(ep)
    if player:
        sql += " AND LOWER(player_name) LIKE LOWER(?)"
        params.append(f"%{player.strip()}%")
    if fight_id is not None:
        sql += " AND fight_id = ?"
        params.append(int(fight_id))
    if category:
        sql += " AND LOWER(category) = LOWER(?)"
        params.append(category.strip())
    sql += " ORDER BY raid_date DESC, fight_id ASC, death_order ASC LIMIT ?"
    params.append(lim)
    rows = conn.execute(sql, params).fetchall()
    hdr = "### Early Wipe-Trigger Deaths" if early_only else "### Deaths"
    return _clamp(f"{hdr} ({len(rows)} row(s))\n\n" + _md_table(
        ["Date", "Boss", "Pull", "Time", "Player", "Danger", "Fatal Chain", "Heal", "Cat", "Tags"],
        [[r["raid_date"], r["encounter_name"], f"#{r['fight_id']}.{r['death_order']}",
          f"@{r['offset_s']}s", r["player_name"], f"{r['danger_s']}s",
          r["fatal_chain"], f"{r['healing_total']:,}", r["category"], r["tags"]] for r in rows],
    ))


def query_mechanics(
    conn: sqlite3.Connection,
    report: str | None = None,
    encounter: str | None = None,
    player: str | None = None,
    classification: str | None = None,
    flagged_only: bool = True,
    limit: int = 25,
) -> str:
    lim = max(1, min(int(limit or 25), MAX_SQL_LIMIT))
    ecode = _resolve_report(conn, report)
    if player:
        params: list[Any] = [f"%{player.strip()}%"]
        sql = "SELECT * FROM mechanic_offenders WHERE LOWER(player_name) LIKE LOWER(?)"
        if flagged_only:
            sql += " AND flagged = 1"
        if ecode:
            sql += " AND report_code = ?"
            params.append(ecode)
        ec, ep = _enc_clause(encounter)
        sql += ec
        params.extend(ep)
        if classification:
            sql += " AND LOWER(classification) = LOWER(?)"
            params.append(classification.strip())
        sql += " ORDER BY fault_count DESC, total_dmg DESC LIMIT ?"
        params.append(lim)
        rows = conn.execute(sql, params).fetchall()
        return _clamp(f"### Mechanic Hits — Player `{player}` ({len(rows)} row(s))\n\n" + _md_table(
            ["Date", "Boss", "Ability", "Class", "Flag", "Player", "Total", "PerPull", "BestPull"],
            [
                [
                    r["raid_date"], r["encounter_name"], r["ability_name"], r["classification"],
                    "YES" if r["flagged"] else "no", r["player_name"],
                    (r["metric_label"] or f"{r['fault_count']} faults") if r["attribution_mode"] == "fault" else f"{r['total_dmg']:,}",
                    f"{r['per_pull_faults']:.1f}/p" if r["attribution_mode"] == "fault" else f"{r['per_pull_dmg']:,}",
                    f"{r['best_pull_faults']}x" if r["attribution_mode"] == "fault" else f"{r['best_pull_dmg']:,}",
                ]
                for r in rows
            ],
        ))

    params = []
    sql = "SELECT * FROM mechanics WHERE 1=1"
    if flagged_only:
        sql += " AND flagged = 1"
    if ecode:
        sql += " AND report_code = ?"
        params.append(ecode)
    ec, ep = _enc_clause(encounter)
    sql += ec
    params.extend(ep)
    if classification:
        sql += " AND LOWER(classification) = LOWER(?)"
        params.append(classification.strip())
    sql += " ORDER BY raid_date DESC, flagged DESC, COALESCE(baseline_ratio, 0) DESC, nt_dmg DESC LIMIT ?"
    params.append(lim)
    rows = conn.execute(sql, params).fetchall()
    def _pos_or_fault(r: sqlite3.Row) -> str:
        bits = []
        if r["attribution_mode"] == "fault" and r["fault_count_total"]:
            s_lbl = r["fault_label_singular"] or "fault"
            p_lbl = r["fault_label_plural"] or f"{s_lbl}s"
            n = int(r["fault_count_total"])
            lbl = f"{n} {s_lbl if n == 1 else p_lbl}"
            if r["attributed_pulls"] and r["total_pulls"] and r["attributed_pulls"] < r["total_pulls"]:
                lbl = f"{lbl} ({r['attributed_pulls']}/{r['total_pulls']}p)"
            bits.append(lbl)
        if r["pos_note"]:
            bits.append(r["pos_note"])
        return " · ".join(bits)

    return _clamp(f"### Boss Mechanics ({len(rows)} row(s))\n\n" + _md_table(
        ["Date", "Boss", "Ability", "Label", "Ours/m", "Clean/m", "Ratio", "Clumps", "Positioning"],
        [[r["raid_date"], r["encounter_name"], r["ability_name"], r["label"],
          r["our_nt_dpm"], r["base_nt_dpm"],
          f"{r['baseline_ratio']:.1f}x" if r["baseline_ratio"] is not None else "-",
          r["clumps_count"], _pos_or_fault(r)] for r in rows],
    ))


def query_gear(
    conn: sqlite3.Connection,
    report: str | None = None,
    encounter: str | None = None,
    player: str | None = None,
    exceptions_only: bool = False,
    mode: str | None = None,
) -> str:
    ecode = _resolve_report(conn, report)
    if not player:
        params: list[Any] = []
        sql = "SELECT * FROM player_readiness WHERE 1=1"
        if ecode:
            sql += " AND report_code = ?"
            params.append(ecode)
        else:
            sql += " AND report_code = (SELECT code FROM reports ORDER BY raid_date DESC, fetched_at DESC LIMIT 1)"
        if exceptions_only:
            sql += " AND (missing_std_enchants_count > 0 OR weak_items_count > 0)"
        sql += " ORDER BY (missing_std_enchants_count + weak_items_count) DESC, ilvl ASC LIMIT 40"
        rows = conn.execute(sql, params).fetchall()
        return _clamp(f"### Roster Gear & Enchant Exceptions ({len(rows)} player(s))\n\n" + _md_table(
            ["Player", "Spec", "iLvl", "MissStd", "Weak", "PreBiS%", "Cons"],
            [[r["player_name"], r["spec"], r["ilvl"],
              r["missing_std_enchants"] or "0", r["weak_items"] or "0",
              r["prebis_pct"], r["consume_score"]] for r in rows],
        ))

    resolved_main, linked_chars = _resolve_player_query(conn, player)
    target_names = linked_chars or []

    # WoWSims BiS / Pre-BiS diff mode
    if str(mode or "").strip().lower() == "diff":
        has_diff = bool(
            conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='player_gear_diff'").fetchone()
        )
        if not has_diff:
            return "No `player_gear_diff` table found in this DB. Run `python3 scripts/raid_db.py build`."
        if target_names:
            ph = ",".join("?" for _ in target_names)
            drows = conn.execute(
                f"SELECT * FROM player_gear_diff WHERE player_name IN ({ph}) ORDER BY player_name, COALESCE(wcl_slot, 99), slot",
                target_names,
            ).fetchall()
        else:
            drows = conn.execute(
                "SELECT * FROM player_gear_diff WHERE LOWER(player_name) LIKE LOWER(?) ORDER BY player_name, COALESCE(wcl_slot, 99), slot",
                (f"%{player.strip()}%",),
            ).fetchall()
        if not drows:
            return f"No WoWSims gear diff matching player `{player}`."
        chosen_p = resolved_main if (resolved_main and any(r["player_name"] == resolved_main for r in drows)) else drows[0]["player_name"]
        drows = [r for r in drows if r["player_name"] == chosen_p]
        if exceptions_only:
            drows = [r for r in drows if r["status"] == "Upgrade Available" or not r["enchant_ok"]]
        if not drows:
            return f"### Gear vs. WoWSims Diff: {chosen_p}\n\nAll slots match BiS and recommended enchants!"
        hdr = f"### Gear vs. WoWSims BiS / Pre-BiS: {chosen_p} ({drows[0]['spec']}) — {drows[0]['raid_date']}\n\n"
        body = _md_table(
            ["Slot", "Equipped (iLvl)", "Status", "Target Upgrade", "Drop Source", "Enchant (Rec)"],
            [[
                r["slot"],
                f"{r['equipped_item_name']} ({r['equipped_ilvl']})" if r["equipped_item_name"] else "-",
                r["status"],
                f"{r['target_item_name']} ({r['target_ilvl']})" if r["target_item_name"] else "-",
                r["target_source"] or "-",
                (r["equipped_enchant"] or "MISSING") + (f" [rec: {r['recommended_enchant']}]" if (not r["enchant_ok"] and r["recommended_enchant"]) else ""),
            ] for r in drows],
        )
        # Missing consumables reminder from latest player_readiness + consume_recommendations
        notes: list[str] = []
        rrow = conn.execute(
            "SELECT subrole, spec, elixir_uptime_pct, slot_uptimes_json, food_uptime_pct, weapon_enchant_pct, missing_consumes FROM player_readiness WHERE player_name = ? ORDER BY raid_date DESC LIMIT 1",
            (chosen_p,),
        ).fetchone()
        miss_raw = str(rrow["missing_consumes"] or "") if rrow else ""
        if miss_raw:
            notes.append(f"**Missing Consumables (latest raid):** {miss_raw}")
        p_spec = str((rrow["spec"] if rrow else None) or drows[0]["spec"] or "")
        p_sub = str((rrow["subrole"] if rrow else None) or "")
        if not p_sub and p_spec:
            p_sub = common.classify_subrole("", p_spec, p_spec.split("-", 1)[0])
        crecs = get_consume_recommendations(conn, p_sub, p_spec)
        if crecs:
            miss_low = miss_raw.lower()
            latest_slot_ups: dict[str, float] = {}
            if rrow and rrow["slot_uptimes_json"]:
                try:
                    raw_su = json.loads(rrow["slot_uptimes_json"])
                    if isinstance(raw_su, dict):
                        latest_slot_ups = {str(k): float(v) for k, v in raw_su.items() if v is not None}
                except (ValueError, TypeError):
                    pass
            def _slot_flag(sk: str) -> str:
                if sk in latest_slot_ups:
                    pct = latest_slot_ups[sk]
                    if pct < 80.0:
                        return f" [{pct:.0f}% last raid]"
                    return ""
                if sk in ("flask", "elixir_primary", "elixir_secondary", "elixir_crit") and ("flask" in miss_low or "elixir" in miss_low):
                    return " [MISSING]"
                if sk == "food" and "food" in miss_low:
                    return " [MISSING]"
                if sk == "weapon_imbue" and ("weapon" in miss_low or "oil" in miss_low or "stone" in miss_low):
                    return " [MISSING]"
                if sk == "combat_potion" and ("combat" in miss_low or "pot" in miss_low or "rune" in miss_low or "hs" in miss_low):
                    return " [MISSING]"
                return ""
            notes.append(
                f"### Recommended Consumables (BiS vs. Budget) — {p_spec or p_sub}\n\n"
                + _md_table(
                    ["Slot", "BiS / Progression", "Cheap / Budget Version"],
                    [[
                        f"{rc['slot_label']}{_slot_flag(rc['slot_key'])}",
                        f"{rc['bis_name']} ({rc['bis_detail']})" if rc["bis_detail"] else rc["bis_name"],
                        f"{rc['cheap_name']} ({rc['cheap_detail']})" if (rc["cheap_name"] and rc["cheap_detail"]) else (rc["cheap_name"] or ""),
                    ] for rc in crecs],
                )
            )
        return _clamp(hdr + body + ("\n\n" + "\n\n".join(notes) if notes else ""))

    if target_names:
        ph = ",".join("?" for _ in target_names)
        params = list(target_names)
        sql = f"SELECT * FROM player_gear WHERE player_name IN ({ph})"
    else:
        params = [f"%{player.strip()}%"]
        sql = "SELECT * FROM player_gear WHERE LOWER(player_name) LIKE LOWER(?)"
    if ecode:
        sql += " AND report_code = ?"
        params.append(ecode)
    else:
        sql += " AND report_code = (SELECT code FROM reports ORDER BY raid_date DESC, fetched_at DESC LIMIT 1)"
    if encounter:
        if encounter.strip().lower() in ("trash", "__trash__"):
            sql += " AND encounter_id = -1"
        else:
            ec, ep = _enc_clause(encounter)
            sql += ec
            params.extend(ep)
    else:
        sql += " AND encounter_id = 0"
    if exceptions_only:
        sql += " AND (enchant_missing = 1 OR is_weak = 1)"
    sql += " ORDER BY encounter_id DESC, slot ASC LIMIT 40"
    rows = conn.execute(sql, params).fetchall()
    if not rows:
        return f"No gear snapshot matching player `{player}`" + (f" on `{encounter}`." if encounter else ".")
    hdr = f"### Gear: {rows[0]['player_name']} ({rows[0]['spec']}) — {rows[0]['raid_date']} / {rows[0]['encounter_name']}\n\n"
    return _clamp(hdr + _md_table(
        ["Slot", "Item", "iLvl", "Enchant", "Status", "Flag", "Upgrade"],
        [[r["slot"], r["item_name"], r["ilvl"],
          r["enchant_name"] or ("MISSING" if r["enchant_missing"] else "-"),
          r["match_status"], r["weak_reason"] if r["is_weak"] else "-", r["upgrade_target"]]
         for r in rows],
    ))


def query_casts(
    conn: sqlite3.Connection,
    report: str | None = None,
    encounter: str | None = None,
    player: str | None = None,
    ability: str | None = None,
    limit: int = 25,
) -> str:
    lim = max(1, min(int(limit or 25), MAX_SQL_LIMIT))
    ecode = _resolve_report(conn, report)
    params: list[Any] = []
    sql = "SELECT * FROM ability_casts WHERE 1=1"
    if ecode:
        sql += " AND report_code = ?"
        params.append(ecode)
    if encounter:
        if encounter.strip().lower() in ("trash", "__trash__"):
            sql += " AND encounter_id = -1"
        else:
            ec, ep = _enc_clause(encounter)
            sql += ec
            params.extend(ep)
    else:
        sql += " AND encounter_id = 0"
    if player:
        sql += " AND LOWER(player_name) LIKE LOWER(?)"
        params.append(f"%{player.strip()}%")
    if ability:
        sql += " AND LOWER(ability_name) LIKE LOWER(?)"
        params.append(f"%{ability.strip()}%")
    sql += " ORDER BY raid_date DESC, casts DESC LIMIT ?"
    params.append(lim)
    rows = conn.execute(sql, params).fetchall()
    return _clamp(f"### Ability Casts ({len(rows)} row(s))\n\n" + _md_table(
        ["Date", "Scope", "Player", "Spec", "Ability", "Casts", "CPM"],
        [[r["raid_date"], r["encounter_name"], r["player_name"], r["spec"],
          r["ability_name"], r["casts"], r["cpm"]] for r in rows],
    ))


def query_utility(
    conn: sqlite3.Connection,
    report: str | None = None,
    encounter: str | None = None,
) -> str:
    ecode = _resolve_report(conn, report) or _latest_report_code(conn)
    if not ecode:
        return "No archived raids found."
    lines = [f"### Utility, Survivability & MVPs (`{ecode}`)\n"]

    rep_row = conn.execute(
        "SELECT pulls, trash_pulls, has_trash_casts FROM reports WHERE code = ?", (ecode,)
    ).fetchone()
    has_trash = bool(rep_row and rep_row["has_trash_casts"])
    debuffs = conn.execute(
        "SELECT * FROM raid_debuffs WHERE report_code = ? AND encounter_id = 0 ORDER BY debuff_name",
        (ecode,),
    ).fetchall()
    if debuffs:
        dc_by_name: dict[str, list[sqlite3.Row]] = collections.defaultdict(list)
        for c in conn.execute(
            "SELECT * FROM raid_debuff_casters WHERE report_code = ? ORDER BY debuff_name, (boss_casts + COALESCE(trash_casts, 0)) DESC, player_name",
            (ecode,),
        ).fetchall():
            dc_by_name[c["debuff_name"]].append(c)
        lines.append("#### Raid Debuffs & Applicators")
        hdr = ["Debuff", "Uptime", "Target", "Status", "Boss Casts"]
        if has_trash:
            hdr.append("Trash Casts")
        hdr.append("Casters")
        d_rows = []
        for d in debuffs:
            b_str = (
                f"{d['boss_casts_total']} ({d['boss_casts_per_pull']:.1f}/p)"
                if d["boss_casts_total"] is not None
                else f"{d['uses']} uses"
            )
            cs = dc_by_name.get(d["debuff_name"]) or []
            if cs:
                c_parts = []
                for c in cs[:5]:
                    if has_trash and c["trash_casts"] is not None:
                        c_parts.append(f"{c['player_name']} (B:{c['boss_casts']}/T:{c['trash_casts']})")
                    else:
                        c_parts.append(f"{c['player_name']} ({c['boss_casts']})")
                c_str = ", ".join(c_parts)
            else:
                c_str = "-"
            row = [
                d["debuff_name"],
                f"{d['uptime_pct']:.1f}%" if d["uptime_pct"] is not None else "-",
                f"{d['target_pct']:.0f}%" if d["target_pct"] is not None else "-",
                "LOW" if d["is_low"] else "OK",
                b_str,
            ]
            if has_trash:
                row.append(
                    f"{d['trash_casts_total']} ({d['trash_casts_per_pull']:.1f}/p)"
                    if (d["trash_casts_total"] is not None and d["trash_casts_per_pull"] is not None)
                    else (str(d["trash_casts_total"]) if d["trash_casts_total"] is not None else "-")
                )
            row.append(c_str)
            d_rows.append(row)
        lines.append(_md_table(hdr, d_rows))
        lines.append("")

    if encounter:
        ec, ep = _enc_clause(encounter)
        tanks = conn.execute(
            f"SELECT * FROM tank_survivability WHERE report_code = ?{ec} ORDER BY dmg_taken DESC",
            [ecode] + ep,
        ).fetchall()
        if tanks:
            lines.append("#### Tank Survivability")
            lines.append(_md_table(
                ["Boss", "Tank", "Spec", "DmgTaken", "HealRecv", "Cov%", "Mit%", "Crit/Crush", "Flags"],
                [
                    [
                        t["encounter_name"], t["tank_name"], t["spec"],
                        f"{t['dmg_taken']:,}", f"{t['heal_received']:,}" if t["heal_received"] is not None else "-",
                        f"{t['coverage_pct']:.1f}%" if t["coverage_pct"] is not None else "-",
                        f"{t['melee_mit_pct']:.1f}%" if t["melee_mit_pct"] is not None else "-",
                        f"{t['melee_crits']}/{t['melee_crushes']}",
                        "; ".join(json.loads(t["flags_json"] or "[]")) or "OK",
                    ]
                    for t in tanks
                ],
            ))
            lines.append("")

    buffs = conn.execute(
        "SELECT * FROM raid_buffs WHERE report_code = ? ORDER BY buff_name", (ecode,)
    ).fetchall()
    if buffs:
        lines.append("#### Raid Buff Coverage")
        lines.append(_md_table(
            ["Buff", "Coverage", "Missing"],
            [
                [
                    b["buff_name"],
                    f"{b['covered']}/{b['eligible']} ({b['coverage_pct']:.0f}%)" if b["kind"] == "long_buff" else f"{b['avg_uptime_pct']:.0f}% avg",
                    ", ".join(json.loads(b["missing_json"] or "[]")[:6]) or "-",
                ]
                for b in buffs
            ],
        ))
        lines.append("")

    cds = conn.execute(
        "SELECT * FROM cooldown_usage WHERE report_code = ? ORDER BY total_casts DESC LIMIT 20",
        (ecode,),
    ).fetchall()
    if cds:
        lines.append("#### Major Cooldowns")
        lines.append(_md_table(
            ["Cooldown", "Category", "Casts", "Used By", "Unused"],
            [
                [
                    c["cooldown_name"], c["category"], c["total_casts"],
                    c["buff_note"] or ", ".join(f"{u['name']} ({u['count']})" for u in json.loads(c["used_by_json"] or "[]")[:4]) or "NONE",
                    ", ".join(json.loads(c["unused_by_json"] or "[]")[:4]) or "-",
                ]
                for c in cds
            ],
        ))
        lines.append("")

    awards = conn.execute(
        "SELECT award, player_name, detail FROM mvp_awards WHERE report_code = ? ORDER BY sort_order",
        (ecode,),
    ).fetchall()
    if awards:
        lines.append("#### Raid MVPs")
        for a in awards:
            lines.append(f"- **{a['award']}:** {a['player_name']} — {a['detail']}")

    return _clamp("\n".join(lines))


def _fmt_stats(stats_json: str | None) -> str:
    try:
        d = json.loads(stats_json or "{}")
    except (TypeError, ValueError):
        return "-"
    if not isinstance(d, dict) or not d:
        return "-"
    return ", ".join(f"{k}:{v}" for k, v in sorted(d.items()))


def query_sim(
    conn: sqlite3.Connection,
    spec: str | None = None,
    item: str | None = None,
    enchant: str | None = None,
    consumable: str | None = None,
    tier: str | None = None,
    limit: int = 25,
) -> str:
    has_tbl = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='sim_items'"
    ).fetchone()
    if not has_tbl:
        return "No `sim_*` reference tables found in this DB. Run `python3 scripts/import_wowsims.py && python3 scripts/raid_db.py build`."
    lim = max(1, min(int(limit or 25), MAX_SQL_LIMIT))

    if spec and consumable:
        q_spec = str(spec).strip()
        srow = conn.execute(
            "SELECT DISTINCT wcl_spec FROM sim_presets WHERE LOWER(wcl_spec) = LOWER(?) LIMIT 1", (q_spec,)
        ).fetchone()
        if not srow:
            srow = conn.execute(
                "SELECT DISTINCT wcl_spec FROM sim_presets WHERE LOWER(wcl_spec) LIKE LOWER(?) ORDER BY wcl_spec LIMIT 1",
                (f"%{q_spec}%",),
            ).fetchone()
        wspec = srow[0] if srow else q_spec
        subrole = common.classify_subrole("", wspec, wspec.split("-", 1)[0])
        crecs = get_consume_recommendations(conn, subrole, wspec)
        if crecs:
            return _clamp(
                f"### Recommended Consumables (BiS vs. Budget): {wspec}\n\n"
                + _md_table(
                    ["Slot", "BiS / Progression", "Cheap / Budget Version"],
                    [[
                        rc["slot_label"],
                        f"{rc['bis_name']} ({rc['bis_detail']})" if rc["bis_detail"] else rc["bis_name"],
                        f"{rc['cheap_name']} ({rc['cheap_detail']})" if (rc["cheap_name"] and rc["cheap_detail"]) else (rc["cheap_name"] or ""),
                    ] for rc in crecs],
                )
            )

    if spec:
        q = str(spec).strip()
        row = conn.execute(
            "SELECT DISTINCT wcl_spec FROM sim_presets WHERE LOWER(wcl_spec) = LOWER(?) LIMIT 1", (q,)
        ).fetchone()
        if not row:
            row = conn.execute(
                "SELECT DISTINCT wcl_spec FROM sim_presets WHERE LOWER(wcl_spec) LIKE LOWER(?) ORDER BY wcl_spec LIMIT 1",
                (f"%{q}%",),
            ).fetchone()
        if not row:
            return f"No wowsims preset matching spec `{spec}`."
        wspec = row[0]
        params: list[Any] = [wspec]
        where = "p.wcl_spec = ?"
        if tier:
            where += " AND LOWER(p.tier) = LOWER(?)"
            params.append(tier.strip())
        rows = conn.execute(
            f"""SELECT p.tier, p.preset_name, p.slot_name, p.item_name, p.ilvl, p.enchant_name, COALESCE(i.source, '') AS source
                FROM sim_presets p LEFT JOIN sim_items i ON i.item_id = p.item_id
                WHERE {where}
                ORDER BY CASE p.tier WHEN 'bis' THEN 0 ELSE 1 END, p.preset_name, p.wcl_slot""",
            params,
        ).fetchall()
        # Show compact per-slot summary if multiple presets exist
        out_rows = [[r["tier"], r["preset_name"], r["slot_name"], r["item_name"], r["ilvl"], r["enchant_name"] or "-", r["source"] or "-"] for r in rows[:lim]]
        note = f"\n\n_(showing {len(out_rows)}/{len(rows)} rows — pass `tier='bis'` or `'prebis'` or higher `limit`)_" if len(rows) > len(out_rows) else ""
        return _clamp(f"### WoWSims Presets: {wspec}\n\n" + _md_table(["Tier", "Preset", "Slot", "Item", "iLvl", "Enchant", "Source"], out_rows) + note)

    if item:
        q = str(item).strip()
        if q.isdigit():
            rows = conn.execute("SELECT * FROM sim_items WHERE item_id = ?", (int(q),)).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM sim_items WHERE LOWER(name) LIKE LOWER(?) ORDER BY ilvl DESC, quality DESC LIMIT ?",
                (f"%{q}%", lim),
            ).fetchall()
        if not rows:
            return f"No wowsims item matching `{item}`."
        table_rows = []
        for r in rows:
            specs = [x[0] for x in conn.execute(
                "SELECT DISTINCT wcl_spec || '(' || tier || ')' FROM sim_presets WHERE item_id = ? ORDER BY 1 LIMIT 4",
                (r["item_id"],),
            ).fetchall()]
            table_rows.append([
                r["item_id"], r["name"], r["slot_name"] or "-", r["ilvl"],
                _fmt_stats(r["stats_json"]), r["set_name"] or "-", r["source"] or "-",
                ", ".join(specs) or "-",
            ])
        return _clamp(f"### WoWSims Items: `{item}`\n\n" + _md_table(["ID", "Name", "Slot", "iLvl", "Stats", "Set", "Source", "Presets"], table_rows))

    if enchant:
        q = str(enchant).strip()
        rows = conn.execute(
            """SELECT * FROM sim_enchants
               WHERE LOWER(name) LIKE LOWER(?) OR LOWER(slot_name) LIKE LOWER(?)
               ORDER BY phase, slot, name LIMIT ?""",
            (f"%{q}%", f"%{q}%", lim),
        ).fetchall()
        if not rows:
            return f"No wowsims enchant matching `{enchant}`."
        return _clamp(f"### WoWSims Enchants: `{enchant}`\n\n" + _md_table(
            ["EffectID", "Name", "Slot", "Stats", "Source"],
            [[r["effect_id"], r["name"], r["slot_name"] or "-", _fmt_stats(r["stats_json"]), r["source"] or "-"] for r in rows],
        ))

    if consumable:
        q = str(consumable).strip()
        ql = q.lower()
        subrole_aliases = {"caster_dps", "healer", "melee_dps", "ranged_physical", "tank"}
        rec_block = ""
        if _has_table(conn, "consume_recommendations"):
            if ql in subrole_aliases:
                crecs = get_consume_recommendations(conn, ql, "")
                if crecs:
                    rec_block = f"### Recommended Consumables (BiS vs. Budget): {ql}\n\n" + _md_table(
                        ["Slot", "BiS / Progression", "Cheap / Budget Version"],
                        [[
                            rc["slot_label"],
                            f"{rc['bis_name']} ({rc['bis_detail']})" if rc["bis_detail"] else rc["bis_name"],
                            f"{rc['cheap_name']} ({rc['cheap_detail']})" if (rc["cheap_name"] and rc["cheap_detail"]) else (rc["cheap_name"] or ""),
                        ] for rc in crecs],
                    )
            elif "-" in q:
                subrole = common.classify_subrole("", q, q.split("-", 1)[0])
                crecs = get_consume_recommendations(conn, subrole, q)
                if crecs:
                    rec_block = f"### Recommended Consumables (BiS vs. Budget): {q}\n\n" + _md_table(
                        ["Slot", "BiS / Progression", "Cheap / Budget Version"],
                        [[
                            rc["slot_label"],
                            f"{rc['bis_name']} ({rc['bis_detail']})" if rc["bis_detail"] else rc["bis_name"],
                            f"{rc['cheap_name']} ({rc['cheap_detail']})" if (rc["cheap_name"] and rc["cheap_detail"]) else (rc["cheap_name"] or ""),
                        ] for rc in crecs],
                    )
            elif ql in ("budget", "cheap", "recommended"):
                all_r = conn.execute(
                    "SELECT subrole, spec, slot_label, bis_name, bis_detail, cheap_name, cheap_detail FROM consume_recommendations WHERE spec = '' ORDER BY subrole, sort_order"
                ).fetchall()
                if all_r:
                    rec_block = "### Recommended Consumables (BiS vs. Budget by Subrole)\n\n" + _md_table(
                        ["Subrole", "Slot", "BiS / Progression", "Cheap / Budget Version"],
                        [[
                            r["subrole"],
                            r["slot_label"],
                            f"{r['bis_name']} ({r['bis_detail']})" if r["bis_detail"] else r["bis_name"],
                            f"{r['cheap_name']} ({r['cheap_detail']})" if (r["cheap_name"] and r["cheap_detail"]) else (r["cheap_name"] or ""),
                        ] for r in all_r[:lim]],
                    )
        if rec_block:
            return _clamp(rec_block)
        rows = conn.execute(
            """SELECT * FROM sim_consumables
               WHERE LOWER(category) = LOWER(?) OR LOWER(name) LIKE LOWER(?)
               ORDER BY lvl DESC, name LIMIT ?""",
            (q, f"%{q}%", lim),
        ).fetchall()
        if not rows:
            return f"No wowsims consumable matching `{consumable}`."
        return _clamp(f"### WoWSims Consumables: `{consumable}`\n\n" + _md_table(
            ["ItemID", "Name", "Category", "Lvl", "BuffID", "Stats"],
            [[r["item_id"], r["name"], r["category"], r["lvl"], r["buff_id"] or "-", _fmt_stats(r["stats_json"])] for r in rows],
        ))

    # Overview
    meta_rows = {r[0]: r[1] for r in conn.execute("SELECT key, value FROM meta WHERE key IN ('wowsims_tag', 'wowsims_commit')").fetchall()}
    n_items = conn.execute("SELECT COUNT(*) FROM sim_items").fetchone()[0]
    n_ench = conn.execute("SELECT COUNT(*) FROM sim_enchants").fetchone()[0]
    n_cons = conn.execute("SELECT COUNT(*) FROM sim_consumables").fetchone()[0]
    n_pres = conn.execute("SELECT COUNT(DISTINCT wcl_spec || ':' || preset_name) FROM sim_presets").fetchone()[0]
    specs = [r[0] for r in conn.execute("SELECT DISTINCT wcl_spec FROM sim_presets ORDER BY wcl_spec").fetchall()]
    summary_rows: list[list[Any]] = [
        ["sim_items", n_items],
        ["sim_enchants", n_ench],
        ["sim_consumables", n_cons],
    ]
    if _has_table(conn, "sim_zones"):
        summary_rows.append(["sim_zones", conn.execute("SELECT COUNT(*) FROM sim_zones").fetchone()[0]])
    if _has_table(conn, "sim_encounters"):
        summary_rows.append(["sim_encounters", conn.execute("SELECT COUNT(*) FROM sim_encounters").fetchone()[0]])
    if _has_table(conn, "sim_buffs"):
        summary_rows.append(["sim_buffs", conn.execute("SELECT COUNT(*) FROM sim_buffs").fetchone()[0]])
    if _has_table(conn, "sim_debuffs"):
        summary_rows.append(["sim_debuffs", conn.execute("SELECT COUNT(*) FROM sim_debuffs").fetchone()[0]])
    summary_rows.extend([["sim_presets (sets)", n_pres], ["specs", len(specs)]])
    tag_s = meta_rows.get("wowsims_tag") or "-"
    sha_s = meta_rows.get("wowsims_commit") or "-"
    return _clamp(
        f"### WoWSims Forever Reference (`{tag_s}` / `{sha_s}`)\n\n"
        + _md_table(["Table", "Count"], summary_rows)
        + f"\n\n**Available Specs ({len(specs)}):** " + (", ".join(specs) if specs else "-")
    )


def query_rules(conn: sqlite3.Connection, encounter: str | None = None) -> str:
    if not encounter:
        rows = conn.execute(
            "SELECT encounter_id, name, zone, target_kill_duration_s, tank_swap_ability, has_curated, has_baseline FROM encounter_rules ORDER BY zone, name"
        ).fetchall()
        return _clamp("### Encounter Rules & Baselines\n\n" + _md_table(
            ["ID", "Boss", "Zone", "TargetDur", "TankSwap", "Curated", "Baseline"],
            [
                [r["encounter_id"], r["name"], r["zone"], f"{r['target_kill_duration_s']}s" if r["target_kill_duration_s"] else "-",
                 r["tank_swap_ability"] or "-", "yes" if r["has_curated"] else "no", "yes" if r["has_baseline"] else "no"]
                for r in rows
            ],
        ))

    s = str(encounter).strip()
    if s.isdigit():
        enc = conn.execute("SELECT * FROM encounter_rules WHERE encounter_id = ?", (int(s),)).fetchone()
    else:
        enc = conn.execute(
            "SELECT * FROM encounter_rules WHERE LOWER(name) LIKE LOWER(?) LIMIT 1", (f"%{s}%",)
        ).fetchone()
    if not enc:
        return f"No encounter rules matching `{encounter}`."

    eid = enc["encounter_id"]
    lines = [f"### Boss Rules: {enc['name']} (eid `{eid}`, {enc['zone'] or '-'})\n"]
    if enc["summary"]:
        lines.append(enc["summary"] + "\n")
    if enc["tank_swap_ability"]:
        lines.append(f"- **Tank Swap:** {enc['tank_swap_ability']} (max stacks: {enc['tank_swap_max_stacks']}) — {enc['tank_swap_explanation']}")
    for note in json.loads(enc["analysis_notes_json"] or "[]"):
        lines.append(f"- {note}")
    lines.append("")

    mechs = conn.execute(
        "SELECT * FROM mechanic_rules WHERE encounter_id = ? ORDER BY classification, ability_name",
        (eid,),
    ).fetchall()
    if mechs:
        mcols = set(mechs[0].keys())
        table_rows = []
        for m in mechs:
            mkind = (m["mechanic_kind"] if "mechanic_kind" in mcols else "") or "-"
            dsch = (m["dispel_school"] if "dispel_school" in mcols else "") or ""
            dmode = (m["dispel_mode"] if "dispel_mode" in mcols else "") or ""
            if dsch:
                tf = m["dispel_too_fast_s"] if "dispel_too_fast_s" in mcols else None
                ts = m["dispel_too_slow_s"] if "dispel_too_slow_s" in mcols else None
                if tf is not None and tf > 0 and ts is not None:
                    win = f"{tf:g}-{ts:g}s"
                elif ts is not None:
                    win = f"<={ts:g}s"
                else:
                    win = ""
                mode_tag = " [ctrl]" if dmode == "controlled" else (" [all]" if dmode == "all_capable" else "")
                disp_s = (f"{dsch} ({win})" if win else dsch) + mode_tag
            else:
                disp_s = "-"
            table_rows.append([
                m["ability_name"], m["classification"], mkind,
                f"{m['spread_yards']}yd" if m["spread_yards"] else "-",
                disp_s,
                m["fault_type"] or "-",
                m["base_nt_dpm"], m["how_to_fix"],
            ])
        lines.append(_md_table(
            ["Ability", "Class", "Kind", "Spread", "Dispel", "Fault", "Clean NT/m", "How to Fix"],
            table_rows,
        ))
        if "description" in mcols:
            descs = [m for m in mechs if (m["description"] or "").strip()]
            if descs:
                lines.append("\n#### Verified Spell Descriptions")
                for m in descs:
                    dsrc = (m["description_source"] if "description_source" in mcols else "") or "verified"
                    lines.append(f"- **{m['ability_name']}** (_{dsrc}_): {m['description']}")
    if _has_table(conn, "mechanic_links"):
        links = conn.execute(
            """SELECT source_ability, trigger_event, target_ability, target_kind, delay_s, notes
               FROM mechanic_links WHERE encounter_id = ?
               ORDER BY source_ability, trigger_event, target_ability""",
            (eid,),
        ).fetchall()
        if links:
            lines.append("\n#### Causal Links")
            for lk in links:
                tkind = lk["target_kind"] or "spell"
                verb = "spawns " if tkind in ("hazard", "add") else ""
                suf = " (add)" if tkind == "add" else ""
                d_s = f" ({lk['delay_s']:g}s)" if lk["delay_s"] is not None and lk["delay_s"] > 0 else ""
                note_s = f": {lk['notes']}" if lk["notes"] else ""
                lines.append(
                    f"- **{lk['source_ability']}** — _{lk['trigger_event']}_ → {verb}**{lk['target_ability']}**{d_s}{suf}{note_s}"
                )
    sim_prof = get_boss_sim_profile(conn, enc["name"] or "", enc["zone"] or "")
    if sim_prof:
        lines.extend(_format_boss_sim_profile_md(sim_prof))
    return _clamp("\n".join(lines))


def query_audits(
    conn: sqlite3.Connection,
    slug: str | None = None,
    report: str | None = None,
    player: str | None = None,
) -> str:
    if slug:
        a = conn.execute(
            "SELECT * FROM audits WHERE slug = ? OR LOWER(slug) LIKE LOWER(?) LIMIT 1",
            (slug.strip(), f"%{slug.strip()}%"),
        ).fetchone()
        if not a:
            return f"No audit matching `{slug}`."
        lines = [f"### Audit: {a['title']} (`{a['slug']}`)\n"]
        lines.append(f"- Kind: **{a['kind']}** · Date: {a['audit_date']} · Author: {a['author']}")
        if a["report_code"]:
            lines.append(f"- Report: `{a['report_code']}` · Boss: {a['boss_name'] or '-'} · Player: {a['player_name'] or '-'}")
        if a["scope_summary"]:
            lines.append(f"- Scope: {a['scope_summary']}")
        lines.append(f"\n{a['summary']}\n")

        metrics = conn.execute(
            "SELECT group_name, label, value, benchmark, tone FROM audit_metrics WHERE audit_slug = ? ORDER BY sort_order",
            (a["slug"],),
        ).fetchall()
        if metrics:
            lines.append("#### Metrics")
            lines.append(_md_table(
                ["Group", "Metric", "Value", "Benchmark", "Tone"],
                [[m["group_name"], m["label"], m["value"], m["benchmark"], m["tone"]] for m in metrics],
            ))
            lines.append("")

        findings = conn.execute(
            "SELECT impact, category, title, ability_name, fight_id, recommendation FROM audit_findings WHERE audit_slug = ? ORDER BY sort_order",
            (a["slug"],),
        ).fetchall()
        if findings:
            lines.append("#### Findings")
            lines.append(_md_table(
                ["Impact", "Cat", "Title", "Ability", "Pull", "Recommendation"],
                [[f["impact"], f["category"], f["title"], f["ability_name"], f"#{f['fight_id']}" if f["fight_id"] else "-", f["recommendation"]] for f in findings],
            ))
            lines.append("")

        prios = conn.execute(
            "SELECT sort_order, title, detail FROM audit_priorities WHERE audit_slug = ? ORDER BY sort_order",
            (a["slug"],),
        ).fetchall()
        if prios:
            lines.append("#### Priorities")
            for pr in prios:
                lines.append(f"{pr['sort_order']}. **{pr['title']}** — {pr['detail']}")
        return _clamp("\n".join(lines))

    ecode = _resolve_report(conn, report)
    params: list[Any] = []
    sql = "SELECT slug, audit_date, kind, boss_name, player_name, title, author FROM audits WHERE 1=1"
    if ecode:
        sql += " AND report_code = ?"
        params.append(ecode)
    if player:
        sql += " AND LOWER(player_name) LIKE LOWER(?)"
        params.append(f"%{player.strip()}%")
    sql += " ORDER BY audit_date DESC, slug DESC LIMIT 30"
    rows = conn.execute(sql, params).fetchall()
    return _clamp(f"### Structured Audits ({len(rows)} row(s))\n\n" + _md_table(
        ["Date", "Kind", "Boss", "Player", "Title", "Slug"],
        [[r["audit_date"], r["kind"], r["boss_name"], r["player_name"], r["title"], r["slug"]] for r in rows],
    ))


def query_annotations(
    conn: sqlite3.Connection,
    report: str | None = None,
    encounter: str | None = None,
    player: str | None = None,
) -> str:
    ecode = _resolve_report(conn, report)
    params: list[Any] = []
    sql = "SELECT * FROM report_annotations WHERE 1=1"
    if ecode:
        sql += " AND report_code = ?"
        params.append(ecode)
    if encounter:
        s = str(encounter).strip()
        if s.isdigit():
            sql += " AND encounter_id = ?"
            params.append(int(s))
        else:
            sql += " AND LOWER(boss_name) LIKE LOWER(?)"
            params.append(f"%{s}%")
    if player:
        sql += " AND LOWER(player_name) LIKE LOWER(?)"
        params.append(f"%{player.strip()}%")
    sql += " ORDER BY created_at DESC LIMIT 30"
    rows = conn.execute(sql, params).fetchall()
    return _clamp(f"### Report Annotations ({len(rows)} row(s))\n\n" + _md_table(
        ["Report", "ID", "Tag", "Boss", "Player", "Title", "Author"],
        [[r["report_code"], r["id"], r["tag"], r["boss_name"], r["player_name"], r["title"], r["author"]] for r in rows],
    ))


def query_compare(
    conn: sqlite3.Connection,
    encounter: str | None = None,
    player: str | None = None,
) -> str:
    if player:
        params: list[Any] = [f"%{player.strip()}%"]
        sql = """SELECT raid_date, encounter_name, role, rank_pct, boss_dps, best_hps, active_pct, deaths, early_deaths, avoidable_dmg
                 FROM player_performance WHERE LOWER(player_name) LIKE LOWER(?)"""
        ec, ep = _enc_clause(encounter)
        sql += ec + " ORDER BY raid_date DESC, encounter_name LIMIT 30"
        params.extend(ep)
        rows = conn.execute(sql, params).fetchall()
        return _clamp(f"### Multi-Raid Comparison — Player `{player}`\n\n" + _md_table(
            ["Date", "Boss", "Role", "Parse", "BossDPS", "HPS", "Act%", "D/ED", "AvoidDmg"],
            [[r["raid_date"], r["encounter_name"], r["role"], r["rank_pct"], r["boss_dps"],
              r["best_hps"], r["active_pct"], f"{r['deaths']}/{r['early_deaths']}", f"{r['avoidable_dmg']:,}"]
             for r in rows],
        ))

    if encounter:
        ec, ep = _enc_clause(encounter)
        rows = conn.execute(
            f"""SELECT raid_date, report_code, encounter_name, pulls, kills, wipes, deaths, best_kill, best_hp_left_pct, best_duration_s, kill_gap_hp
                FROM encounters WHERE 1=1{ec} ORDER BY raid_date DESC LIMIT 20""",
            ep,
        ).fetchall()
        return _clamp(f"### Multi-Raid Progression — `{encounter}`\n\n" + _md_table(
            ["Date", "Code", "Boss", "Pulls", "K/W", "Deaths", "Best", "Dur", "KillGap"],
            [[r["raid_date"], r["report_code"], r["encounter_name"], r["pulls"],
              f"{r['kills']}/{r['wipes']}", r["deaths"],
              "KILL" if r["best_kill"] else f"{r['best_hp_left_pct']}%",
              f"{r['best_duration_s']}s", f"{r['kill_gap_hp']:,}" if r["kill_gap_hp"] else "-"]
             for r in rows],
        ))

    rows = conn.execute(
        """SELECT r.raid_date, r.code, r.zone, r.pulls, r.kills, r.wipes,
                  (SELECT COUNT(*) FROM deaths d WHERE d.report_code = r.code AND d.is_early = 1) AS early_deaths,
                  (SELECT ROUND(AVG(pr.consume_score), 0) FROM player_readiness pr WHERE pr.report_code = r.code) AS avg_cons
           FROM reports r ORDER BY r.raid_date DESC LIMIT 20"""
    ).fetchall()
    return _clamp("### Multi-Raid Overview\n\n" + _md_table(
        ["Date", "Code", "Zone", "Pulls", "Kills", "Wipes", "EarlyDeaths", "AvgCons"],
        [[r["raid_date"], r["code"], r["zone"], r["pulls"], r["kills"], r["wipes"],
          r["early_deaths"], r["avg_cons"]] for r in rows],
    ))


def query_schema(conn: sqlite3.Connection, table: str | None = None) -> str:
    tables = conn.execute(
        "SELECT name, sql FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
    ).fetchall()
    filt = (table or "").strip().lower()
    if filt:
        tables = [t for t in tables if filt in t["name"].lower()]
        if not tables:
            return f"No tables matching `{table}`."

    header = "### SQLite Schema (`data/raids.sqlite`)\n"
    entries: list[tuple[str, int, list[str]]] = []
    for t in tables:
        name = t["name"]
        cnt = conn.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0]
        raw_sql = t["sql"] or ""
        inner = raw_sql[raw_sql.find("(") + 1 : raw_sql.rfind(")")] if "(" in raw_sql and ")" in raw_sql else ""
        inner = re.split(r",\s*(?:PRIMARY|UNIQUE|FOREIGN|CHECK|CONSTRAINT)\b", inner, maxsplit=1, flags=re.I)[0]
        cols = [
            part.strip().split()[0].strip('"`[]')
            for part in inner.split(",")
            if part.strip()
        ]
        entries.append((name, cnt, cols))

    def _fmt(col_cap: int | None) -> str:
        out = [header]
        abbreviated = False
        for name, cnt, cols in entries:
            if col_cap is not None and len(cols) > col_cap:
                abbreviated = True
                shown = f"{', '.join(cols[:col_cap])}, ... (+{len(cols) - col_cap})"
            else:
                shown = ", ".join(cols)
            out.append(f"- **{name}** ({cnt}): {shown}")
        if abbreviated:
            out.append("\n_Use `schema --table <name>` for full columns on wide tables._")
        return "\n".join(out)

    text = _fmt(None)
    if not filt and len(text) > MAX_RESULT_CHARS - 200:
        for cap in (12, 10, 8, 6):
            cand = _fmt(cap)
            if len(cand) <= MAX_RESULT_CHARS - 20:
                text = cand
                break
    return _clamp(text)


def query_sql(conn: sqlite3.Connection, sql: str, limit: int = DEFAULT_SQL_LIMIT) -> str:
    q = _validate_select_sql(sql)
    lim = max(1, min(int(limit or DEFAULT_SQL_LIMIT), MAX_SQL_LIMIT))
    cur = conn.execute(q)
    headers = [d[0] for d in (cur.description or [])]
    fetched = cur.fetchmany(lim + 1)
    truncated = len(fetched) > lim
    rows = [list(r) for r in fetched[:lim]]
    note = f"\n\n_(showing first {lim} rows — add LIMIT or filter)_" if truncated else ""
    return _clamp(_md_table(headers, rows) + note)


def run_query(args: dict[str, Any], db_path: str = DEFAULT_DB_PATH) -> str:
    action = str(args.get("action") or "").strip().lower()
    if not action:
        return "ERROR: missing required parameter 'action'."
    try:
        conn = _open_ro(db_path)
    except Exception as e:
        return f"ERROR: {e}"
    try:
        if action == "raids":
            return query_raids(conn)
        if action == "priorities":
            return query_priorities(conn, args.get("report"))
        if action == "boss":
            if not args.get("encounter"):
                return "ERROR: action='boss' requires 'encounter'."
            return query_boss(conn, str(args["encounter"]), args.get("report"))
        if action == "player":
            pname = args.get("player") or args.get("name")
            if not pname:
                return "ERROR: action='player' requires 'player'."
            return query_player(conn, str(pname), args.get("report"), args.get("encounter"))
        if action == "deaths":
            return query_deaths(
                conn,
                report=args.get("report"),
                encounter=args.get("encounter"),
                player=args.get("player"),
                fight_id=args.get("fight_id"),
                early_only=bool(args.get("early_only", True)),
                category=args.get("category"),
                limit=int(args.get("limit") or 20),
            )
        if action == "mechanics":
            return query_mechanics(
                conn,
                report=args.get("report"),
                encounter=args.get("encounter"),
                player=args.get("player"),
                classification=args.get("classification"),
                flagged_only=bool(args.get("flagged_only", True)),
                limit=int(args.get("limit") or 25),
            )
        if action == "attendance":
            return query_attendance(conn, zone=args.get("zone"), player=args.get("player"))
        if action == "gear":
            return query_gear(
                conn,
                report=args.get("report"),
                encounter=args.get("encounter"),
                player=args.get("player"),
                exceptions_only=bool(args.get("exceptions_only", False)),
                mode=args.get("mode"),
            )
        if action == "casts":
            return query_casts(
                conn,
                report=args.get("report"),
                encounter=args.get("encounter"),
                player=args.get("player"),
                ability=args.get("ability"),
                limit=int(args.get("limit") or 25),
            )
        if action == "utility":
            return query_utility(conn, args.get("report"), args.get("encounter"))
        if action == "rules":
            return query_rules(conn, args.get("encounter"))
        if action == "sim":
            return query_sim(
                conn,
                spec=args.get("spec"),
                item=args.get("item"),
                enchant=args.get("enchant"),
                consumable=args.get("consumable"),
                tier=args.get("tier"),
                limit=int(args.get("limit") or 25),
            )
        if action == "audits":
            return query_audits(conn, args.get("slug"), args.get("report"), args.get("player"))
        if action == "annotations":
            return query_annotations(conn, args.get("report"), args.get("encounter"), args.get("player"))
        if action == "compare":
            return query_compare(conn, args.get("encounter"), args.get("player"))
        if action == "schema":
            return query_schema(conn, args.get("table"))
        if action == "sql":
            return query_sql(conn, str(args.get("query") or ""), int(args.get("limit") or DEFAULT_SQL_LIMIT))
        return f"ERROR: unknown action {action!r}."
    except Exception as e:
        return f"ERROR: query failed: {e}"
    finally:
        conn.close()


# --- Validated editorial write wrappers (CLI + programmatic) ---------------------------------

def write_audit(
    payload: dict[str, Any],
    db_path: str = DEFAULT_DB_PATH,
    editorial_dir: str = editorial.DEFAULT_EDITORIAL_DIR,
) -> dict[str, Any]:
    conn = sqlite3.connect(db_path, timeout=5.0) if os.path.isfile(db_path) else None
    try:
        clean, path = editorial.save_audit(payload, editorial_dir=editorial_dir, conn=conn)
        if conn is not None:
            with conn:
                editorial.upsert_audit_conn(conn, clean)
                _update_meta(conn)
    finally:
        if conn is not None:
            conn.close()
    return {
        "status": "ok",
        "action": "write_audit",
        "slug": clean["slug"],
        "path": path,
        "page_url": f"https://barf-bot.github.io/rank-one-logs/reports/{clean['slug']}.html",
    }


def remove_audit(
    slug: str,
    db_path: str = DEFAULT_DB_PATH,
    editorial_dir: str = editorial.DEFAULT_EDITORIAL_DIR,
) -> dict[str, Any]:
    deleted = editorial.delete_audit_file(slug, editorial_dir=editorial_dir)
    if os.path.isfile(db_path):
        conn = sqlite3.connect(db_path, timeout=5.0)
        try:
            with conn:
                editorial.delete_audit_conn(conn, slug)
                _update_meta(conn)
        finally:
            conn.close()
    return {"status": "ok", "action": "delete_audit", "slug": slug, "deleted_file": deleted}


def write_annotation(
    payload: dict[str, Any],
    db_path: str = DEFAULT_DB_PATH,
    editorial_dir: str = editorial.DEFAULT_EDITORIAL_DIR,
) -> dict[str, Any]:
    conn = sqlite3.connect(db_path, timeout=5.0) if os.path.isfile(db_path) else None
    try:
        clean, all_anns, path = editorial.save_annotation(payload, editorial_dir=editorial_dir, conn=conn)
        if conn is not None:
            with conn:
                editorial.sync_report_annotations_conn(conn, clean["report_code"], all_anns)
                _update_meta(conn)
    finally:
        if conn is not None:
            conn.close()
    return {
        "status": "ok",
        "action": "add_annotation",
        "report_code": clean["report_code"],
        "id": clean["id"],
        "path": path,
    }


def remove_annotation(
    report_code: str,
    ann_id: str,
    db_path: str = DEFAULT_DB_PATH,
    editorial_dir: str = editorial.DEFAULT_EDITORIAL_DIR,
) -> dict[str, Any]:
    deleted, kept, path = editorial.delete_annotation_entry(report_code, ann_id, editorial_dir=editorial_dir)
    if os.path.isfile(db_path):
        conn = sqlite3.connect(db_path, timeout=5.0)
        try:
            with conn:
                editorial.sync_report_annotations_conn(conn, report_code, kept)
                _update_meta(conn)
        finally:
            conn.close()
    return {"status": "ok", "action": "delete_annotation", "report_code": report_code, "id": ann_id, "deleted": deleted, "path": path}


# --- CLI -------------------------------------------------------------------------------------

def main() -> None:
    p = argparse.ArgumentParser(description="Build, validate, write editorial items, & query the Rank One SQLite DB.")
    p.add_argument("--db", default=DEFAULT_DB_PATH, help="Path to raids.sqlite")
    p.add_argument("--editorial-dir", default=editorial.DEFAULT_EDITORIAL_DIR, help="Path to editorial/ directory")
    sub = p.add_subparsers(dest="cmd", required=True)

    pb = sub.add_parser("build", help="Rebuild or upsert archived reports + rules + editorial into SQLite")
    pb.add_argument("--report", help="Single report code to upsert")
    pb.add_argument("--editorial-only", action="store_true", help="Only re-sync editorial/ into an existing DB")

    sub.add_parser("validate-editorial", help="Validate all editorial JSON files against schema and DB FKs")

    pvr = sub.add_parser("validate-rules", help="Validate all curated encounter rules JSON files under reference/encounters/")
    pvr.add_argument("--ref-dir", default=common.REF_DIR, help="Path to reference/ directory")

    pwa = sub.add_parser("write-audit", help="Validate and save a structured audit JSON (file path or '-' for stdin)")
    pwa.add_argument("--file", required=True, help="JSON file path or '-' for stdin")

    pda = sub.add_parser("delete-audit", help="Delete a structured audit by slug")
    pda.add_argument("slug")

    pwn = sub.add_parser("add-annotation", help="Validate and upsert a raid/boss/player coaching annotation")
    pwn.add_argument("--report", required=True)
    pwn.add_argument("--tag", default="note", choices=list(editorial.ANNOTATION_TAGS))
    pwn.add_argument("--title", required=True)
    pwn.add_argument("--body", required=True)
    pwn.add_argument("--id")
    pwn.add_argument("--encounter")
    pwn.add_argument("--player")
    pwn.add_argument("--author", default="barf-bot")

    pdn = sub.add_parser("delete-annotation", help="Delete an annotation by report code and id")
    pdn.add_argument("--report", required=True)
    pdn.add_argument("--id", required=True)

    sub.add_parser("raids", help="List archived raids")

    ppr = sub.add_parser("priorities", help="Top priorities and boss scorecard")
    ppr.add_argument("--report")

    pbo = sub.add_parser("boss", help="Single-boss scorecard")
    pbo.add_argument("--encounter", required=True)
    pbo.add_argument("--report")

    ppl = sub.add_parser("player", help="Player profile across encounters/raids")
    ppl.add_argument("--name", required=True)
    ppl.add_argument("--report")
    ppl.add_argument("--encounter")

    pd = sub.add_parser("deaths", help="Query death autopsies")
    pd.add_argument("--report")
    pd.add_argument("--encounter")
    pd.add_argument("--player")
    pd.add_argument("--fight", type=int)
    pd.add_argument("--all", action="store_true", help="Include non-early deaths")
    pd.add_argument("--category")
    pd.add_argument("--limit", type=int, default=20)

    pm = sub.add_parser("mechanics", help="Query mechanics or player hits")
    pm.add_argument("--report")
    pm.add_argument("--encounter")
    pm.add_argument("--player")
    pm.add_argument("--classification")
    pm.add_argument("--all", action="store_true", help="Include unflagged abilities")
    pm.add_argument("--limit", type=int, default=25)

    pg = sub.add_parser("gear", help="Query roster exceptions, player gear snapshot, or WoWSims diff")
    pg.add_argument("--report")
    pg.add_argument("--encounter")
    pg.add_argument("--player")
    pg.add_argument("--exceptions-only", action="store_true")
    pg.add_argument("--mode", choices=["snapshot", "diff"], help="Use 'diff' for WoWSims BiS/Pre-BiS upgrade diff")

    pat = sub.add_parser("attendance", help="Consolidated raid attendance, streak & linked alts")
    pat.add_argument("--zone")
    pat.add_argument("--player")

    pc = sub.add_parser("casts", help="Query ability cast counts and CPM")
    pc.add_argument("--report")
    pc.add_argument("--encounter")
    pc.add_argument("--player")
    pc.add_argument("--ability")
    pc.add_argument("--limit", type=int, default=25)

    put = sub.add_parser("utility", help="Query tank survivability, raid buffs, cooldowns, and MVPs")
    put.add_argument("--report")
    put.add_argument("--encounter")

    pru = sub.add_parser("rules", help="Query curated boss rules and clean-kill baselines")
    pru.add_argument("--encounter")

    psi = sub.add_parser("sim", help="Query WoWSims Forever reference items, enchants, consumables, and BiS/Pre-BiS presets")
    psi.add_argument("--spec")
    psi.add_argument("--item")
    psi.add_argument("--enchant")
    psi.add_argument("--consumable")
    psi.add_argument("--tier")
    psi.add_argument("--limit", type=int, default=25)

    pau = sub.add_parser("audits", help="List or display structured audits")
    pau.add_argument("--slug")
    pau.add_argument("--report")
    pau.add_argument("--player")

    pan = sub.add_parser("annotations", help="List report/boss/player annotations")
    pan.add_argument("--report")
    pan.add_argument("--encounter")
    pan.add_argument("--player")

    pco = sub.add_parser("compare", help="Multi-raid comparison")
    pco.add_argument("--encounter")
    pco.add_argument("--player")

    psc = sub.add_parser("schema", help="Show SQLite schema and row counts")
    psc.add_argument("--table", help="Filter schema output by table name substring (shows all columns)")

    psq = sub.add_parser("sql", help="Run a read-only SELECT query")
    psq.add_argument("query")
    psq.add_argument("--limit", type=int, default=DEFAULT_SQL_LIMIT)

    ns = p.parse_args()
    if ns.cmd == "build":
        info = build_db(
            db_path=ns.db,
            report_code=ns.report,
            editorial_dir=ns.editorial_dir,
            editorial_only=ns.editorial_only,
        )
        print(json.dumps(info, indent=2))
        return

    if ns.cmd == "validate-rules":
        errs = validate_encounter_rules(ref_dir=ns.ref_dir)
        if errs:
            for e in errs:
                print(f"ERROR: {e}", file=sys.stderr)
            raise SystemExit(1)
        print("Encounter rules validation passed (0 errors).")
        return

    if ns.cmd == "validate-editorial":
        conn = _open_ro(ns.db) if os.path.isfile(ns.db) else None
        try:
            errs = editorial.validate_all_editorial(editorial_dir=ns.editorial_dir, conn=conn)
        finally:
            if conn is not None:
                conn.close()
        if errs:
            for e in errs:
                print(f"ERROR: {e}", file=sys.stderr)
            raise SystemExit(1)
        print("Editorial validation passed (0 errors).")
        return

    if ns.cmd == "write-audit":
        raw_txt = sys.stdin.read() if ns.file == "-" else open(ns.file, encoding="utf-8").read()
        payload = json.loads(raw_txt)
        res = write_audit(payload, db_path=ns.db, editorial_dir=ns.editorial_dir)
        print(json.dumps(res, indent=2))
        return

    if ns.cmd == "delete-audit":
        res = remove_audit(ns.slug, db_path=ns.db, editorial_dir=ns.editorial_dir)
        print(json.dumps(res, indent=2))
        return

    if ns.cmd == "add-annotation":
        enc_id = int(ns.encounter) if (ns.encounter and str(ns.encounter).isdigit()) else None
        boss_name = "" if enc_id is not None else (ns.encounter or "")
        payload = {
            "id": ns.id or "",
            "report_code": ns.report,
            "encounter_id": enc_id,
            "boss_name": boss_name,
            "player_name": ns.player or "",
            "author": ns.author,
            "tag": ns.tag,
            "title": ns.title,
            "body": ns.body,
        }
        res = write_annotation(payload, db_path=ns.db, editorial_dir=ns.editorial_dir)
        print(json.dumps(res, indent=2))
        return

    if ns.cmd == "delete-annotation":
        res = remove_annotation(ns.report, ns.id, db_path=ns.db, editorial_dir=ns.editorial_dir)
        print(json.dumps(res, indent=2))
        return

    req: dict[str, Any] = {"action": ns.cmd}
    if ns.cmd == "priorities":
        req.update({"report": ns.report})
    elif ns.cmd == "boss":
        req.update({"encounter": ns.encounter, "report": ns.report})
    elif ns.cmd == "player":
        req.update({"player": ns.name, "report": ns.report, "encounter": ns.encounter})
    elif ns.cmd == "deaths":
        req.update({
            "report": ns.report, "encounter": ns.encounter, "player": ns.player,
            "fight_id": ns.fight, "early_only": not ns.all, "category": ns.category, "limit": ns.limit,
        })
    elif ns.cmd == "mechanics":
        req.update({
            "report": ns.report, "encounter": ns.encounter, "player": ns.player,
            "classification": ns.classification, "flagged_only": not ns.all, "limit": ns.limit,
        })
    elif ns.cmd == "gear":
        req.update({
            "report": ns.report, "encounter": ns.encounter, "player": ns.player,
            "exceptions_only": ns.exceptions_only, "mode": ns.mode,
        })
    elif ns.cmd == "attendance":
        req.update({"zone": ns.zone, "player": ns.player})
    elif ns.cmd == "casts":
        req.update({
            "report": ns.report, "encounter": ns.encounter, "player": ns.player,
            "ability": ns.ability, "limit": ns.limit,
        })
    elif ns.cmd == "utility":
        req.update({"report": ns.report, "encounter": ns.encounter})
    elif ns.cmd == "rules":
        req.update({"encounter": ns.encounter})
    elif ns.cmd == "sim":
        req.update({
            "spec": ns.spec, "item": ns.item, "enchant": ns.enchant,
            "consumable": ns.consumable, "tier": ns.tier, "limit": ns.limit,
        })
    elif ns.cmd == "audits":
        req.update({"slug": ns.slug, "report": ns.report, "player": ns.player})
    elif ns.cmd == "annotations":
        req.update({"report": ns.report, "encounter": ns.encounter, "player": ns.player})
    elif ns.cmd == "compare":
        req.update({"encounter": ns.encounter, "player": ns.player})
    elif ns.cmd == "schema":
        req.update({"table": ns.table})
    elif ns.cmd == "sql":
        req.update({"query": ns.query, "limit": ns.limit})

    print(run_query(req, db_path=ns.db))


if __name__ == "__main__":
    main()
