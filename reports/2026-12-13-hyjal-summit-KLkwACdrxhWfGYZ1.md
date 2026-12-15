# Raid Analysis: Hyjal Summit - 2026-12-13 (`KLkwACdrxhWfGYZ1`)

- **Source:** https://forever.warcraftlogs.com/reports/KLkwACdrxhWfGYZ1 · **Zone:** Hyjal Summit · **Uploader:** Døgx · **Fetched:** 2026-12-15T18:35:18+00:00
- **Summary:** 20 boss pulls · 0 kills · 20 wipes · Best pull: Fight #25 (4.87% left, 5m26s)

## Executive Action Plan (What Will Kill the Boss)

1. **You are within kill range:** Best pull (Fight #25) left only **4.87%** (~77,006 HP, ~16.7s of raid DPS).
2. **Tank survivability — Iron Mîke:** TAKING MELEE CRITS (1x in death windows — check crit cap!).
3. **Tank survivability — Barf Yznarf:** UNDER-HEALED (71.0% coverage, 178,320 deficit); TAKING MELEE CRITS (3x in death windows — check crit cap!).
4. **Healing gaps on wipe-trigger deaths:** 10/57 early deaths lasted >=3s with <25% healed (3 received **0 healing**; 41 early deaths were <1,000 overkill — literally one heal away).
5. **Cut avoidable Spore Explosion** (749,126 total): biggest hits on Jahaa Jahaa (127,219), Sukuna Sama (78,092), Bauern Milch (72,870).
6. **Cut avoidable Rotting Breath** (220,457 total): biggest hits on Firedust Asheborn (32,853), Kenpachi Zaaraki (31,630), Oldy Jr (28,532).
7. **Missing flask/elixirs on best pull (8 players):** Holy Bapa, Sukuna Sama, Illinari Moonshadow, Eir Natt, Zazza Jr, Jahaa Jahaa (+2 more).
8. **Unused Healthstones on slow deaths:** only 1 Healthstones used across 20 pulls while 34 slow early deaths (>=3s) had no HS/pot.
9. **Free stats left on the table (standard enchants):** Evo Godslayer (4/6 missing), Eir Natt (5/6 missing), Expansia Forlife (6/6 missing), Erzdruide Ranni (6/6 missing), Holy Bapa (5/6 missing).
10. **Low boss raid-debuff uptime:** Faerie Fire (50% vs 85%), Demoralizing Shout (43% vs 80%), Curse of Recklessness (62% vs 80%).
11. **Mycosis dispel discipline:** 44/711 dispels happened in <2.0s while 74 deaths were directly to Mycosis.

## 1. Pull Progression, Pacing & Wipe Causes

> **Kill-Gap Math (Fight #25, 4.87% left):** The boss survived with an estimated **~77,006 HP** left — only **~16.7s** of raid boss DPS (4,614 DPS).

- **Raid Pacing:** 61m00s active boss combat out of 140m09s (**44%** combat uptime) · Avg reset between wipes: **4m10s** · Longest break: 12m39s (between #13 and #14)
- **Session Trend (improving):** 1st half avg **55.4%** left (2m28s) -> 2nd half avg **36.1%** left (3m38s)
- **First-Death Cascade Impact:** dps dies 1st (8 pulls -> wipe in avg 2m29s) · healer dies 1st (4 pulls -> wipe in avg 2m08s) · tank dies 1st (7 pulls -> wipe in avg 1m51s)

Separating the **first 3 deaths per pull** (actual wipe triggers) from post-wipe cleanup deaths.

| Pull | Result | Boss HP Left | Duration | First Deaths (Wipe Triggers) |
|---:|---|---:|---:|---|
| #9 | wipe | 84.04% | 1m05s | Jahaa Jahaa (Melee @8s); Erzdruide Ranni (Spore Explosion @32s) |
| #10 | wipe | 62.54% | 1m49s | Illinari Moonshadow (Spore Explosion @36s); Bauern Milch (Spore Explosion @36s) |
| #11 | wipe | 78.80% | 1m00s | - |
| #12 | wipe | 55.70% | 2m37s | Kenpachi Zaaraki (Melee @3s); Sukuna Sama (Mycosis @1m02s) |
| #13 | wipe | 41.86% | 3m29s | Illinari Moonshadow (Mycosis @1m13s); Green Ka (Melee @2m03s) |
| #14 | wipe | 67.98% | 1m51s | Iron Mîke (Melee @1m33s); Zazza Jr (Unknown @1m38s) |
| #15 | wipe | 23.62% | 4m00s | Iron Mîke (Melee @2m44s); Firedust Asheborn (Mycosis @2m47s) |
| #16 | wipe | 86.33% | 53s | Erzdruide Ranni (Spore Explosion @29s); Sukuna Sama (Spore Explosion @29s) |
| #17 | wipe | 11.75% | 4m43s | Green Ka (Melee @1m58s); Sukuna Sama (Mycosis @3m11s) |
| #18 | wipe | 41.78% | 3m10s | Sukuna Sama (Mycosis @1m26s); Iron Mîke (Melee @1m30s) |
| #19 | wipe | 15.09% | 5m19s | Apollinari Arrowsong (Spore Explosion @34s); Firedust Asheborn (Mycosis @2m21s) |
| #20 | wipe | 52.69% | 2m18s | Iron Mîke (Mycosis @1m49s); Green Ka (Melee @1m52s) |
| #21 | wipe | 30.95% | 4m05s | Erzdruide Ranni (Spore Explosion @35s); Evo Godslayer (Spore Explosion @2m17s) |
| #22 | wipe | 34.18% | 3m57s | Iron Mîke (Melee @1m04s); Jahaa Jahaa (Spore Explosion @2m11s) |
| #23 | wipe | 50.18% | 2m38s | Iron Mîke (Melee @1m43s); Illinari Moonshadow (Spore Explosion @2m14s) |
| #24 | wipe | 23.73% | 4m26s | Evo Godslayer (Spore Explosion @37s); Iron Mîke (Putrid Strike @2m31s) |
| #25 | wipe | 4.87% | 5m26s | Barf Yznarf (Putrid Strike @1m04s); Evo Godslayer (Mycosis @1m11s) |
| #29 | wipe | 16.09% | 4m37s | Erzdruide Ranni (Spore Explosion @34s); Iron Mîke (Putrid Strike @48s) |
| #30 | wipe | 83.04% | 55s | Erzdruide Ranni (Melee @21s); Sukuna Sama (Spore Explosion @33s) |
| #31 | wipe | 49.70% | 2m42s | Evo Godslayer (Putrid Strike @8s); Erzdruide Ranni (Spore Explosion @1m24s) |

**Wipe-trigger deaths (first 3/pull) by ability:** Spore Explosion (20), Mycosis (14), Melee (13), Putrid Strike (7), Unknown (3)

**Most frequent first-3 deaths:** Sukuna Sama (9), Iron Mîke (9), Erzdruide Ranni (8), Green Ka (7), Firedust Asheborn (4), Evo Godslayer (4), Illinari Moonshadow (3), Jahaa Jahaa (2), Bauern Milch (2), Kenpachi Zaaraki (2)

**First to die on a pull:** Iron Mîke (5), Erzdruide Ranni (4), Illinari Moonshadow (2), Evo Godslayer (2), Jahaa Jahaa (1), Kenpachi Zaaraki (1), Green Ka (1), Sukuna Sama (1)

**Early role losses:** 18 tank deaths, 13 healer deaths inside first 3 deaths.

## 2. Performance & Underperformers

- **Kill pace:** Best pull (Fight #25) ran **326s** vs WoW: Forever median kill duration **223s**.

### DPS (sorted by Best Pull #25 DPS)

| Player | Spec | iLvl | Best DPS | Avg DPS | Active% (Alive%) | CPM | vs Top-50 Forever | Flags |
|---|---|---:|---:|---:|---:|---:|---:|---|
| Kenpachi Zaaraki | Rogue-Subtlety | 58 | 589 | 584 | 92% (93%) | 28.3 | 63% (940) | - |
| Apollinari Arrowsong | Hunter-Marksmanship | 61 | 432 | 388 | 87% (92%) | 32.7 | 57% (758) | - |
| Left Boost | Warrior-Fury | 61 | 422 | 363 | 88% (94%) | 22.0 | 58% (732) | - |
| Holy Bapa | Paladin-Retribution | 61 | 390 | 270 | 65% (98%) | 21.6 | 52% (744) | 52% of Forever top-50 Paladin-Retribution; low uptime (65% total, 67% while alive) |
| Illinari Moonshadow | Hunter-BeastMastery | 56 | 369 | 345 | 84% (88%) | 29.6 | 52% (717) | 52% of Forever top-50 Hunter-BeastMastery |
| Oldy Jr | Warrior-Fury | 61 | 337 | 291 | 81% (95%) | 20.4 | 46% (732) | 46% of Forever top-50 Warrior-Fury |
| Ziz Questionable | Shaman-Elemental | 62 | 326 | 259 | 88% (96%) | 20.4 | 51% (639) | 51% of Forever top-50 Shaman-Elemental |
| Firedust Asheborn | Warrior-Fury | 60 | 306 | 277 | 82% (88%) | 24.0 | 42% (732) | 42% of Forever top-50 Warrior-Fury |
| Jahaa Jahaa | Shaman-Enhancement | 62 | 301 | 330 | 82% (90%) | 20.0 | 39% (779) | 39% of Forever top-50 Shaman-Enhancement |
| Expansia Forlife | Mage-Frost | 61 | 296 | 240 | 58% (93%) | 22.9 | 54% (544) | 54% of Forever top-50 Mage-Frost; low uptime (58% total, 62% while alive) |
| Sukuna Sama | Warlock-Demonology | 60 | 285 | 248 | 81% (80%) | 20.5 | 41% (701) | 41% of Forever top-50 Warlock-Demonology |
| Evo Godslayer | Rogue-Subtlety | 49 | 136 | 365 | 75% (78%) | 19.2 | 14% (940) | 14% of Forever top-50 Rogue-Subtlety; low gear (ilvl 49) |
| Eir Natt | Priest-Shadow | 59 | 16 | 118 | 54% (97%) | 16.5 | 2% (724) | healed/dispelled on best pull (87 HPS, 223 dispels) |

### Tanks

| Player | Spec | iLvl | Best DPS | Avg DPS | Active% |
|---|---|---:|---:|---:|---:|
| Barf Yznarf | Druid-Guardian | 60 | 187 | 330 | 73% |
| Green Ka | Druid-Guardian | 58 | 103 | 154 | 81% |
| Iron Mîke | Paladin-Protection | 61 | 115 | 117 | 62% |

### Healers (Best Pull #25 & Overall)

| Player | Spec | iLvl | Best HPS | Avg HPS | Overheal% | Dispels | vs Top-50 | Flags |
|---|---|---:|---:|---:|---:|---:|---:|---|
| Mr Loverlover | Druid-Restoration | 61 | 493 | 611 | 38% | 0 | 69% (712) | - |
| Bauern Milch | Priest-Holy | 60 | 348 | 402 | 14% | 102 | 59% (589) | - |
| Erzdruide Ranni | Druid-Restoration | 62 | 281 | 250 | 51% | 0 | 40% (712) | high overheal (51%) |
| Zazza Jr | Priest-Holy | 60 | 269 | 274 | 28% | 130 | 46% (589) | - |

### Raid Debuff Uptime on Boss

| Debuff | Uptime | Target | Status | Impact |
|---|---:|---:|---|---|
| Sunder Armor | 91% | 85% | OK | Major armor shred (~2250 armor) for all physical DPS |
| Faerie Fire | 50% | 85% | LOW | Armor shred (-505 armor) for all physical DPS |
| Demoralizing Shout | 43% | 80% | LOW | Reduces boss melee attack power on tanks |
| Curse of Recklessness | 62% | 80% | LOW | Major armor shred (-640 armor) for physical DPS (or Curse of Elements/Shadow depending on comp) |
| Curse of the Elements | 24% | 80% | OK | Boosts Fire/Frost/Nature/Arcane caster DPS |
| Judgement of Wisdom | 98% | 85% | OK | Mana sustain for healers and casters |
| Judgement of the Crusader | 98% | 80% | OK | Holy damage / Paladin raid buff |
| Hunter's Mark | 91% | 85% | OK | Boosts ranged attack power for all Hunters |

## 3. Gear, Enchants & Pre-BiS Audit

Standard enchants = Chest, Wrist, Hands, Feet, Back, Main Hand (cheap/mandatory). Rep enchants = Head, Shoulder, Legs.

| Player | Spec | iLvl | Missing Standard Enchants | Missing Rep | Weak/Green Slots | Pre-BiS/Top Match |
|---|---|---:|---|---|---|---:|
| Evo Godslayer | Rogue-Subtlety | 49/61 | Chest, Feet, Hands, Back | Head, Shoulder, Legs | Head: Defias Enforcer's Mask (ilvl 53 < 55), Neck: Sentimental Locket (ilvl 54 < 55), Shoulder: Defias Enforcer's Shoulderpads (ilvl 53 < 55) +8 | 1/17 (6% obs) |
| Illinari Moonshadow | Hunter-BeastMastery | 56/60 | Chest | Head, Shoulder, Legs | Shoulder: Wyrmhide Spaulders (Uncommon (Green)), Chest: Blazewind Breastplate (Uncommon (Green)), Waist: Sagebrush Girdle (Uncommon (Green)) +5 | 3/16 (19% obs) |
| Eir Natt | Priest-Shadow | 59/62 | Feet, Wrist, Hands, Back, Main Hand | Head, Shoulder, Legs | Neck: Gemshard Heart (ilvl 54 < 55), Chest: Dreamweave Vest (ilvl 45 < 55) | 1/16 (6% obs) |
| Expansia Forlife | Mage-Frost | 61/61 | Chest, Feet, Wrist, Hands, Back, Main Hand | Head, Shoulder, Legs | OK | 7/17 (41% obs) |
| Erzdruide Ranni | Druid-Restoration | 62/61 | Chest, Feet, Wrist, Hands, Back, Main Hand | Head, Shoulder, Legs | OK | 6/16 (38% obs) |
| Holy Bapa | Paladin-Retribution | 61/62 | Chest, Feet, Wrist, Hands, Back | Head, Shoulder, Legs | OK | 8/16 (50% obs) |
| Iron Mîke | Paladin-Protection | 61/61 | Chest, Feet, Hands, Back, Main Hand | Head, Shoulder, Legs | OK | 8/17 (47% obs) |
| Kenpachi Zaaraki | Rogue-Subtlety | 58/61 | OK | Head, Shoulder, Legs | Head: Ebon Mask (ilvl 52 < 55), Finger 1: Blackstone Ring (ilvl 54 < 55), Finger 2: Archaedic Stone (ilvl 47 < 55) | 8/17 (47% obs) |
| Zazza Jr | Priest-Holy | 60/62 | Feet, Back | Head, Shoulder, Legs | Chest: Singed Cloth Robe (Uncommon (Green)) | 7/17 (41% obs) |
| Jahaa Jahaa | Shaman-Enhancement | 62/61 | Hands, Back | Head, Shoulder, Legs | Neck: Sentimental Locket (ilvl 54 < 55) | 4/16 (25% obs) |
| Green Ka | Druid-Guardian | 58/61 | OK | Head, Shoulder | Head: Shapeshifter's Helm (ilvl 54 < 55), Shoulder: Adventurer's Shoulders (Uncommon (Green)), Main Hand: Warden Staff (ilvl 48 < 55) | 0/16 (0% obs) |
| Sukuna Sama | Warlock-Demonology | 60/61 | Feet | Head, Shoulder, Legs | Back: Spritecaster Cape (ilvl 52 < 55) | 3/17 (18% obs) |
| Apollinari Arrowsong | Hunter-Marksmanship | 61/61 | Chest, Back | Head, Shoulder, Legs | OK | 8/16 (50% obs) |
| Firedust Asheborn | Warrior-Fury | 60/61 | Feet | Shoulder | Head: Fury Visor (ilvl 52 < 55) | 6/17 (35% obs) |
| Bauern Milch | Priest-Holy | 60/62 | OK | Head, Shoulder | Shoulder: Mantle of Lost Hope (ilvl 53 < 55) | 5/17 (29% obs) |
| Left Boost | Warrior-Fury | 61/61 | OK | Head, Shoulder | Head: Fury Visor (ilvl 52 < 55) | 12/17 (71% obs) |
| Mr Loverlover | Druid-Restoration | 61/61 | OK | Head, Shoulder | Main Hand: Glowing Brightwood Staff (ilvl 54 < 55) | 11/16 (69% obs) |
| Ziz Questionable | Shaman-Elemental | 62/62 | Back | Head, Shoulder | OK | 9/17 (53% obs) |
| Barf Yznarf | Druid-Guardian | 60/61 | OK | Head, Shoulder | OK | 4/16 (25% obs) |
| Oldy Jr | Warrior-Fury | 61/61 | OK | Shoulder | OK | 13/17 (76% obs) |

**Highest-priority gear/enchant fixes:**
- **Evo Godslayer** (Rogue-Subtlety, ilvl 49): missing 4/6 standard enchants (Chest, Feet, Hands, Back); weak slots: Head=Defias Enforcer's Mask (ilvl 53 < 55), Neck=Sentimental Locket (ilvl 54 < 55), Shoulder=Defias Enforcer's Shoulderpads (ilvl 53 < 55), Waist=Deviate Scale Belt (ilvl 23 < 55)
- **Illinari Moonshadow** (Hunter-BeastMastery, ilvl 56): missing 1/6 standard enchants (Chest); weak slots: Shoulder=Wyrmhide Spaulders (Uncommon (Green)), Chest=Blazewind Breastplate (Uncommon (Green)), Waist=Sagebrush Girdle (Uncommon (Green)), Legs=Infernal Trickster Leggings (ilvl 50 < 55)
- **Eir Natt** (Priest-Shadow, ilvl 59): missing 5/6 standard enchants (Feet, Wrist, Hands, Back, Main Hand); weak slots: Neck=Gemshard Heart (ilvl 54 < 55), Chest=Dreamweave Vest (ilvl 45 < 55)
- **Expansia Forlife** (Mage-Frost, ilvl 61): missing 6/6 standard enchants (Chest, Feet, Wrist, Hands, Back, Main Hand)
- **Erzdruide Ranni** (Druid-Restoration, ilvl 62): missing 6/6 standard enchants (Chest, Feet, Wrist, Hands, Back, Main Hand)
- **Holy Bapa** (Paladin-Retribution, ilvl 61): missing 5/6 standard enchants (Chest, Feet, Wrist, Hands, Back)
- **Iron Mîke** (Paladin-Protection, ilvl 61): missing 5/6 standard enchants (Chest, Feet, Hands, Back, Main Hand)
- **Kenpachi Zaaraki** (Rogue-Subtlety, ilvl 58): weak slots: Head=Ebon Mask (ilvl 52 < 55), Finger 1=Blackstone Ring (ilvl 54 < 55), Finger 2=Archaedic Stone (ilvl 47 < 55)
- **Green Ka** (Druid-Guardian, ilvl 58): weak slots: Head=Shapeshifter's Helm (ilvl 54 < 55), Shoulder=Adventurer's Shoulders (Uncommon (Green)), Main Hand=Warden Staff (ilvl 48 < 55)

## 4. Consumables Audit

**Raid-wide in-combat uses across all boss pulls:** mana_potion=66, dps_potion=46, healing_potion=27, rune=17, explosive=9, protection_potion=1, healthstone=1

| Player | Spec | Flask / Elixirs (uptime) | Food% | Weapon Oil/Stone | Combat Pots/Runes/HS | Best Pull #25 | Missing |
|---|---|---|---:|---|---|---|---|
| Holy Bapa | Paladin-Retribution | NONE | 6% | NONE | 0 | NO ELIX/NO FOOD | NO flask/elixirs all raid; no food on best pull; no weapon oil/stone; 0 combat pots/runes/HS |
| Sukuna Sama | Warlock-Demonology | NONE | 85% | NONE | healing_potion:1 | NO ELIX/NO FOOD | NO flask/elixirs all raid; no food on best pull; no weapon oil/stone |
| Illinari Moonshadow | Hunter-BeastMastery | Elixir of the Mongoose, Greater Agility, Greater Mageblood Elixir (7%) | 91% | NONE | 0 | NO ELIX/food | dropped flask/elixirs on best pull; 0 combat pots/runes/HS |
| Firedust Asheborn | Warrior-Fury | Elixir of the Grizzly, Greater Strength, Juju Power +2 (50%) | 100% | NONE | healing_potion:1 | OK/food | low elixir uptime (50%); no weapon oil/stone |
| Eir Natt | Priest-Shadow | Dark Inspiration (60%) | 91% | Lesser Mana Oil, Wizard Oil (95%) | healing_potion:3, mana_potion:2 | NO ELIX/NO FOOD | dropped flask/elixirs on best pull; no food on best pull |
| Zazza Jr | Priest-Holy | Distilled Wisdom, Elixir of the Whale (70%) | 24% | Lesser Mana Oil, Temp#2626 (95%) | mana_potion:10, rune:4 | NO ELIX/NO FOOD | dropped flask/elixirs on best pull; no food on best pull |
| Expansia Forlife | Mage-Frost | Supreme Power, Arcane Elixir (70%) | 40% | Wizard Oil (60%) | 0 | OK/NO FOOD | no food on best pull; 0 combat pots/runes/HS |
| Ziz Questionable | Shaman-Elemental | Supreme Power, Elixir of Nature Power, Lesser Arcane Elixir +1 (100%) | 74% | Wizard Oil (95%) | 0 | OK/NO FOOD | no food on best pull; 0 combat pots/runes/HS |
| Jahaa Jahaa | Shaman-Enhancement | Elixir of the Mongoose, Strength (52%) | 100% | Frost Oil (95%) | mana_potion:3 | NO ELIX/food | dropped flask/elixirs on best pull |
| Erzdruide Ranni | Druid-Restoration | Distilled Wisdom, Elixir of the Mongoose, Elixir of the Phalanx +3 (69%) | 52% | Lesser Mana Oil (90%) | mana_potion:9 | NO ELIX/food | dropped flask/elixirs on best pull |
| Apollinari Arrowsong | Hunter-Marksmanship | Distilled Wisdom, Elixir of Ferocity, Elixir of the Mongoose +1 (70%) | 82% | Lesser Mana Oil (90%) | healing_potion:3, mana_potion:13, rune:2 | NO ELIX/food | dropped flask/elixirs on best pull |
| Evo Godslayer | Rogue-Subtlety | Flask of the Titans, Elixir of the Mongoose, Greater Strength +1 (74%) | 100% | Sharpened +8 (100%) | 0 | OK/food | 0 combat pots/runes/HS |
| Green Ka | Druid-Guardian | Flask of the Titans, Elixir of the Mongoose, Elixir of the Phalanx +1 (93%) | 89% | NONE | 0 | OK/food | 0 combat pots/runes/HS |
| Mr Loverlover | Druid-Restoration | Distilled Wisdom, Greater Cleric's Elixir, Greater Mageblood Elixir +1 (70%) | 85% | Lesser Mana Oil (60%) | mana_potion:15, rune:4 | OK/NO FOOD | no food on best pull |
| Iron Mîke | Paladin-Protection | Arcane Elixir, Armor, Gift of Arthas (67%) | 100% | Wizard Oil (70%) | healing_potion:1, mana_potion:2 | OK/food | OK |
| Barf Yznarf | Druid-Guardian | Flask of the Titans, Elixir of the Mongoose, Elixir of the Phalanx +3 (70%) | 100% | Weighted +8 (95%) | healing_potion:10, mana_potion:1 | OK/food | OK |
| Bauern Milch | Priest-Holy | Distilled Wisdom, Greater Mageblood Elixir (70%) | 86% | Lesser Mana Oil (55%) | mana_potion:11, rune:7 | OK/food | OK |
| Oldy Jr | Warrior-Fury | Elixir of Greater Fortitude, Elixir of the Mongoose, Greater Strength +1 (85%) | 92% | Sharpened +8, Weighted +8 (85%) | healing_potion:4 | OK/food | OK |
| Left Boost | Warrior-Fury | Arcane Elixir, Elixir of the Grizzly, Elixir of the Phalanx +4 (94%) | 100% | Sharpened +8 (100%) | dps_potion:2, healing_potion:2, protection_potion:1 | OK/food | OK |
| Kenpachi Zaaraki | Rogue-Subtlety | Elixir of the Mongoose, Greater Strength (95%) | 100% | Sharpened +8 (100%) | dps_potion:44, explosive:9, healing_potion:2, healthstone:1 | OK/food | OK |

**Players missing major consumables:**
- **Holy Bapa** (Paladin-Retribution): NO flask/elixirs all raid, no food on best pull, no weapon oil/stone, 0 combat pots/runes/HS
- **Sukuna Sama** (Warlock-Demonology): NO flask/elixirs all raid, no food on best pull, no weapon oil/stone
- **Illinari Moonshadow** (Hunter-BeastMastery): dropped flask/elixirs on best pull, 0 combat pots/runes/HS

## 5. Avoidable Damage & Boss Mechanics

**Encounter-specific interpretation notes:**
- Do NOT treat faster Mycosis dispels as always better: instant dispels (<2s) drop permanent mushroom puddles inside the raid before the player can run out, while slow dispels (>8s) cause lethal ticks.
- Tanks (including off-tanks) taking Rotting Breath is expected; only flag tank over-stacks (>2 stacks) or non-tanks getting hit by the frontal cone.
- Floor space is the soft enrage: long pulls (well past the ~3.5 min Forever median kill) fill the room with mushrooms, so DPS uptime, enchants, and consumes directly buy survivability.

### Spore Explosion (applies to: all · raid total: 749,126)

> 5-second cast AoE burst from floor mushrooms spawned during Putrefaction. 100% avoidable by moving out before detonation.

| Player | Spec | Total Damage | Avg / Pull | Best Pull |
|---|---|---:|---:|---:|
| Jahaa Jahaa | Shaman-Enhancement | 127,219 | 6,361 | 13,309 |
| Sukuna Sama | Warlock-Demonology | 78,092 | 3,905 | 12,917 |
| Bauern Milch | Priest-Holy | 72,870 | 3,644 | 8,220 |
| Zazza Jr | Priest-Holy | 66,872 | 3,344 | 2,936 |
| Erzdruide Ranni | Druid-Restoration | 57,086 | 2,854 | 14,614 |
| Expansia Forlife | Mage-Frost | 44,560 | 2,228 | 2,609 |
| Evo Godslayer | Rogue-Subtlety | 41,428 | 2,071 | 0 |
| Mr Loverlover | Druid-Restoration | 37,058 | 1,853 | 0 |
| Illinari Moonshadow | Hunter-BeastMastery | 31,317 | 1,566 | 0 |
| Left Boost | Warrior-Fury | 29,493 | 1,475 | 0 |
| Oldy Jr | Warrior-Fury | 28,867 | 1,443 | 3,875 |
| Firedust Asheborn | Warrior-Fury | 25,732 | 1,287 | 0 |

### Rotting Breath (applies to: non_tanks · raid total: 220,457)

> Frontal Nature cone aimed at the active tank (-25% healing received per stack). Non-tanks should never be in front of the boss.

| Player | Spec | Total Damage | Avg / Pull | Best Pull |
|---|---|---:|---:|---:|
| Firedust Asheborn | Warrior-Fury | 32,853 | 1,643 | 4,782 |
| Kenpachi Zaaraki | Rogue-Subtlety | 31,630 | 1,582 | 0 |
| Oldy Jr | Warrior-Fury | 28,532 | 1,427 | 0 |
| Evo Godslayer | Rogue-Subtlety | 22,141 | 1,107 | 3,163 |
| Holy Bapa | Paladin-Retribution | 20,875 | 1,044 | 0 |
| Left Boost | Warrior-Fury | 19,902 | 995 | 0 |
| Jahaa Jahaa | Shaman-Enhancement | 15,182 | 759 | 0 |
| Erzdruide Ranni | Druid-Restoration | 14,549 | 727 | 0 |
| Expansia Forlife | Mage-Frost | 10,754 | 538 | 0 |
| Eir Natt | Priest-Shadow | 6,326 | 316 | 0 |
| Apollinari Arrowsong | Hunter-Marksmanship | 6,326 | 316 | 0 |
| Ziz Questionable | Shaman-Elemental | 4,428 | 221 | 0 |

### Tank Swap Discipline: Rotting Breath (safe <= 2 stacks)

- **Tank over-stacks (>2):** 5 instances: Pull #10 Green Ka (3 stacks), Pull #14 Green Ka (3 stacks), Pull #18 Green Ka (3 stacks), Pull #20 Green Ka (3 stacks), Pull #21 Green Ka (3 stacks)
- **Non-tanks hit by frontal (pulls):** Firedust Asheborn (5), Kenpachi Zaaraki (4), Left Boost (3), Holy Bapa (3), Oldy Jr (2), Expansia Forlife (2), Evo Godslayer (2), Erzdruide Ranni (2), Jahaa Jahaa (1)

### Dispel Discipline: Mycosis

> Dispelling Mycosis drops a mushroom puddle at the player's feet. Instant dispels (<2s) risk dropping mushrooms inside the raid before the player runs out; slow dispels (>8s) cause lethal Nature ticks.

- Applications: **924** · Dispels: **711** (self-dispels: 184) · Deaths: **74**
- Timing: median **7.5s** · too fast (<2.0s, risks raid puddle): **44** · ideal (2.0-8.0s): **360** · slow (>8.0s): **307**
- Top dispellers: Eir Natt (223), Zazza Jr (130), Ziz Questionable (130), Bauern Milch (102), Holy Bapa (87), Jahaa Jahaa (23), Iron Mîke (16)
- Instant (<2.0s) dispellers: Zazza Jr (13), Bauern Milch (13), Eir Natt (11), Ziz Questionable (3), Holy Bapa (2), Jahaa Jahaa (2)

### Floor Awareness: Spore-Scarred (718 total applications)

> Stacking Nature damage taken debuff from stepping on mushroom patches left on the floor. High applications indicate poor floor awareness or mushrooms dropped in raid movement lanes.

Top offenders: Left Boost (47x, max 6 stacks), Sukuna Sama (46x, max 6 stacks), Bauern Milch (45x, max 9 stacks), Erzdruide Ranni (43x, max 8 stacks), Oldy Jr (41x, max 6 stacks), Eir Natt (41x, max 8 stacks), Ziz Questionable (39x, max 5 stacks), Mr Loverlover (39x, max 4 stacks), Jahaa Jahaa (39x, max 7 stacks), Kenpachi Zaaraki (38x, max 6 stacks)

## 6. Forensic Death Autopsies (Why Players Died & Healing Received)

Analyzed **57 wipe-trigger deaths** (first 3/pull across 196 total deaths):
- **Avoidable-triggered:** 26 (46%) — took avoidable mechanic damage inside their death window (even if finished by another spell)
- **Starved / Healing Gap (>=3s, <25% healed):** 10 (18%) — **3** died slowly (>=3s) with **ZERO healing received**
- **Burst / One-Shot (<1.5s):** 3 (5%)
- **Healed but Overwhelmed (>=3s, >=25% healed):** 15 (26%)
- **Close Calls ("One Heal Away", <1,000 overkill):** **41** / 57 early deaths
- **Slow Deaths (>=3s) Without Healthstone / Healing Pot:** **34**

### Best Pull (Fight #25) Death Play-by-Play

| # | Time | Player (Role) | Window | Damage Taken | Healing Received | Diagnosis |
|---:|---:|---|---:|---|---|---|
| 1 | @1m04s | Barf Yznarf (tank) | 5.7s | Melee 7,260 + Putrid Strike 3,768 | **0** | ZERO HEALS, ONE HEAL AWAY (910 OK), CRUSH x1 |
| 2 | @1m11s | Evo Godslayer (dps) | 9.0s | Mycosis 4,120 + Rotting Breath 3,163 | 1,330 (Bauern Milch 1,330) | AVOIDABLE (Rotting Breath), ONE HEAL AWAY (165 OK), NO HS/POT |
| 3 | @2m41s | Green Ka (tank) | 20.7s | Mycosis 13,444 + Putrid Strike 7,696 + Rotting Breath 5,060 | 18,697 (Erzdruide Ranni 6,405, Mr Loverlover 6,347) | HEALED BUT OVERWHELMED, ONE HEAL AWAY (531 OK), NO HS/POT |
| 4 | @3m15s | Barf Yznarf (tank) | 4.7s | Putrid Strike 5,604 + Melee 5,291 + Mycosis 1,632 | 3,667 (Mr Loverlover 2,888, Bauern Milch 779) | HEALED BUT OVERWHELMED, ONE HEAL AWAY (927 OK), CRIT x1 |
| 5 | @4m10s | Iron Mîke (tank) | 19.5s | Melee 7,261 + Putrid Strike 3,938 | 1,117 (Mr Loverlover 957, Shahram 100) | LOW HEALS (10%), NO HS/POT |
| 6 | @4m11s | Illinari Moonshadow (dps) | 6.0s | Mycosis 4,706 | **0** | ZERO HEALS, ONE HEAL AWAY (144 OK), NO HS/POT |
| 7 | @4m17s | Green Ka (tank) | 10.3s | Mycosis 4,622 + Melee 4,174 + Putrid Strike 4,028 | 2,793 (Erzdruide Ranni 1,484, Mr Loverlover 1,309) | LOW HEALS (22%), NO HS/POT |
| 8 | @4m19s | Oldy Jr (dps) | 0.0s | Melee 6,810 | **0** | BURST / ONE-SHOT |

### Healing-Gap / Starved Early Deaths (Died >=3s With <25% Healed, Non-Avoidable)

| Pull | Time | Player (Role) | Window | Damage Taken | Healing Received | Overkill | Tags |
|---:|---:|---|---:|---|---|---:|---|
| #25 | @1m04s | Barf Yznarf (tank) | 5.7s | Melee 7,260 + Putrid Strike 3,768 | **0** | 910 | ZERO HEALS, ONE HEAL AWAY (910 OK) |
| #31 | @2m26s | Green Ka (tank) | 4.8s | Putrid Strike 4,299 + Rotting Breath 3,795 + Melee 3,333 | **0** | 97 | ZERO HEALS, ONE HEAL AWAY (97 OK) |
| #18 | @1m30s | Iron Mîke (tank) | 4.4s | Melee 3,250 + Rotting Breath 3,163 + Mycosis 2,060 | 61 (Iron Mîke 61) | 276 | LOW HEALS (1%), ONE HEAL AWAY (276 OK) |
| #24 | @2m31s | Iron Mîke (tank) | 5.3s | Melee 4,814 + Putrid Strike 3,591 | 190 (Iron Mîke 190) | 79 | LOW HEALS (2%), ONE HEAL AWAY (79 OK) |
| #14 | @1m33s | Iron Mîke (tank) | 3.1s | Melee 5,538 + Rotting Breath 3,897 | 990 (Bauern Milch 990) | 534 | LOW HEALS (10%), ONE HEAL AWAY (534 OK) |
| #29 | @48s | Iron Mîke (tank) | 4.3s | Melee 4,851 + Putrid Strike 3,546 + Mycosis 1,704 | 1,522 (Mr Loverlover 1,343, Iron Mîke 179) | 443 | LOW HEALS (15%), ONE HEAL AWAY (443 OK) |
| #24 | @3m46s | Barf Yznarf (tank) | 3.6s | Melee 4,152 + Putrid Strike 3,814 + Rotting Breath 3,796 | 1,558 (Erzdruide Ranni 864, Mr Loverlover 694) | 86 | LOW HEALS (13%), ONE HEAL AWAY (86 OK) |
| #15 | @2m44s | Iron Mîke (tank) | 10.9s | Melee 7,701 + Rotting Breath 3,139 | 1,964 (Bauern Milch 1,687, Iron Mîke 277) | 965 | LOW HEALS (18%), ONE HEAL AWAY (965 OK) |
| #15 | @2m57s | Erzdruide Ranni (healer) | 9.8s | Mycosis 6,977 | 339 (Erzdruide Ranni 339) | 815 | LOW HEALS (5%), ONE HEAL AWAY (815 OK) |
| #17 | @3m11s | Sukuna Sama (dps) | 7.0s | Mycosis 9,064 | 2,147 (Erzdruide Ranni 1,907, Sukuna Sama 240) | 450 | LOW HEALS (24%), ONE HEAL AWAY (450 OK) |

### Notable Self-Damage Deaths

- Pull #9 @35s: **Kenpachi Zaaraki** — Mycosis 10,300 + Rotting Breath 3,163 + Goblin Sapper Charge 375 (SELF-DMG (Goblin Sapper Charge), NO HS/POT)
- Pull #17 @4m32s: **Mr Loverlover** — Mycosis 23,839 + Dark Rune 1,086 (SELF-DMG (Dark Rune), ONE HEAL AWAY (276 OK), NO HS/POT)
- Pull #19 @5m07s: **Mr Loverlover** — Mycosis 18,852 + Dark Rune 921 (SELF-DMG (Dark Rune), ONE HEAL AWAY (24 OK), NO HS/POT)


## 7. Healing, Triage & Tank Survivability

- **Raid Healing Output:** 6,256,919 effective (1709 raid HPS) · **Raid Overheal:** 34.7%

### Healer Breakdown, Triage & Spell Profile

| Healer | Spec | Best HPS | Avg HPS | Overheal% | Tank% | CPM | Dispels | Triage (Dying) | Top Spells |
|---|---|---:|---:|---:|---:|---:|---:|---|---|
| Mr Loverlover | Druid-Restoration | 493 | 611 | 37.8% | 41% | 22.7 | 0 | 22x (118,934) | Rejuvenation 49%/38%OH, Regrowth 30%/28%OH, Swiftmend 10%/2%OH |
| Bauern Milch | Priest-Holy | 348 | 402 | 13.8% | 38% | 18.6 | 102 | 22x (87,988) | Prayer of Mending 32%/19%OH, Flash Heal 31%/6%OH, Greater Heal 24%/6%OH |
| Zazza Jr | Priest-Holy | 269 | 274 | 27.9% | 32% | 16.1 | 130 | 17x (40,839) | Prayer of Mending 42%/20%OH, Flash Heal 15%/12%OH, Renew 12%/48%OH |
| Erzdruide Ranni | Druid-Restoration | 281 | 250 | 50.6% | 59% | 11.8 | 0 | 18x (62,940) | Regrowth 44%/42%OH, Rejuvenation 23%/56%OH, Wild Growth 12%/68%OH |
| Eir Natt | Priest-Shadow | 87 | 54 | 47.7% | 23% | 16.5 | 223 | 7x (13,810) | Prayer of Mending 39%/29%OH, Renew 19%/51%OH, Greater Heal 15%/27%OH |

- **Healer Mana Recovery Used:** **Mr Loverlover**: Restore Mana x15, Innervate x14, Dark Rune x3, Demonic Rune x1 · **Bauern Milch**: Restore Mana x11, Demonic Rune x7 · **Zazza Jr**: Restore Mana x10, Dark Rune x4 · **Erzdruide Ranni**: Restore Mana x9, Innervate x6 · **Eir Natt**: Restore Mana x2

### Tank Healing Coverage & Physical Survivability

| Tank | Spec | Dmg Taken | Heal Recv | Coverage% | Melee Mit% | Crits / Crush | Top Healers | Flags |
|---|---|---:|---:|---:|---:|---:|---|---|
| Green Ka | Druid-Guardian | 1,801,509 | 1,581,476 | 87.8% | 58.7% | 0 / 6 | Mr Loverlover (557,234), Erzdruide Ranni (397,151), Bauern Milch (360,462) | OK |
| Iron Mîke | Paladin-Protection | 761,751 | 606,647 | 79.6% | 62.2% | 1 / 3 | Mr Loverlover (204,649), Bauern Milch (109,806), Erzdruide Ranni (92,934) | TAKING MELEE CRITS (1x in death windows — check crit cap!) |
| Barf Yznarf | Druid-Guardian | 613,952 | 435,632 | 71.0% | 48.7% | 3 / 2 | Mr Loverlover (150,987), Bauern Milch (89,552), Barf Yznarf (69,579) | UNDER-HEALED (71.0% coverage, 178,320 deficit); TAKING MELEE CRITS (3x in death windows — check crit cap!) |

### Non-Tanks With Low Healing Coverage (<70% of Damage Taken)

- **Evo Godslayer** (Rogue-Subtlety): took 262,410, received 166,814 (**63.6%** coverage)
- **Jahaa Jahaa** (Shaman-Enhancement): took 347,713, received 227,976 (**65.6%** coverage)
- **Erzdruide Ranni** (Druid-Restoration): took 361,143, received 242,992 (**67.3%** coverage)

### Self-Sustain & Off-Healing (Non-Healers)

- **Iron Mîke** (90,838: Templar's Bulwark, Lay on Hands) · **Barf Yznarf** (72,137: Frenzied Regeneration, Healing Potion) · **Ziz Questionable** (61,589: Chain Heal, Lesser Healing Wave) · **Sukuna Sama** (47,705: Demonic Energies, Death Coil) · **Expansia Forlife** (41,606: Ice Barrier, First Aid) · **Green Ka** (37,624: Frenzied Regeneration, Holy Strength) · **Jahaa Jahaa** (16,399: Lesser Healing Wave, Holy Strength) · **Holy Bapa** (14,424: Lay on Hands, Blessing of Shahram)


## 8. Raid Buffs, Cooldowns & Raid MVPs

### Raid Buff Coverage (Boss Pulls)

| Raid Buff | Coverage | Eligible | Missing (0 logged) | Low Combat Uptime (<65%) |
|---|---:|---:|---|---|
| Fortitude | 20/20 (100%) | 20 | - | - |
| Mark of the Wild | 20/20 (100%) | 20 | - | - |
| Arcane Intellect | 13/13 (100%) | 13 | - | - |
| Divine Spirit | 13/13 (100%) | 13 | - | - |
| Blessing of Kings | 20/20 (100%) | 20 | - | - |
| Blessing of Wisdom | 13/13 (100%) | 13 | - | - |
| Blessing of Might | 7/12 (58%) | 12 | Apollinari Arrowsong, Holy Bapa, Illinari Moonshadow, Iron Mîke, Jahaa Jahaa | - |
| Battle Shout | 73% avg uptime | 10 | - | Evo Godslayer (58%), Green Ka (65%), Iron Mîke (63%) |
| Aspect of the Wild | 45% avg uptime | 20 | - | Apollinari Arrowsong (48%), Barf Yznarf (35%), Bauern Milch (51%), Eir Natt (54%), Erzdruide Ranni (47%) (+15) |

### Major Cooldowns, Battle Rezzes & Defensives

| Cooldown | Category | Total Casts | Used By | Unused By (Eligible) |
|---|---|---:|---|---|
| Rebirth | battle_rez | 14 | Barf Yznarf (4), Erzdruide Ranni (4), Mr Loverlover (4), Green Ka (2) | - |
| Soulstone Resurrection | battle_rez | 4 | pre-pull buff: on Bauern Milch (4) | - |
| Innervate | mana_utility | 26 | Mr Loverlover (14), Erzdruide Ranni (6), Barf Yznarf (4), Green Ka (2) | - |
| Evocation | mana_utility | 1 | Expansia Forlife (1) | - |
| Nature's Swiftness | healer_cd | 21 | Erzdruide Ranni (14), Mr Loverlover (7) | - |
| Barkskin | defensive | 39 | Barf Yznarf (19), Green Ka (18), Mr Loverlover (2) | Erzdruide Ranni |
| Frenzied Regeneration | tank_defensive | 15 | Barf Yznarf (9), Green Ka (6) | - |
| Lay on Hands | raid_defensive | 5 | Iron Mîke (4), Holy Bapa (1) | - |
| Blessing of Protection | raid_defensive | 1 | Holy Bapa (1) | Iron Mîke |
| Divine Shield | defensive | 7 | Holy Bapa (4), Iron Mîke (3) | - |
| Ice Block | defensive | 4 | Expansia Forlife (4) | - |
| Ice Barrier | defensive | 62 | Expansia Forlife (62) | - |
| Evasion | defensive | 4 | Evo Godslayer (3), Kenpachi Zaaraki (1) | - |
| Vanish | defensive | 32 | Kenpachi Zaaraki (25), Evo Godslayer (7) | - |
| Fade | defensive | 13 | Eir Natt (12), Bauern Milch (1) | Zazza Jr |
| Death Wish | dps_cd | 37 | Firedust Asheborn (17), Left Boost (17), Oldy Jr (3) | - |
| Recklessness | dps_cd | 5 | Left Boost (2), Oldy Jr (2), Firedust Asheborn (1) | - |
| Rapid Fire | dps_cd | 35 | Apollinari Arrowsong (21), Illinari Moonshadow (14) | - |
| Bestial Wrath | dps_cd | 24 | Illinari Moonshadow (24) | - |

**High-Impact Cooldowns Left Unused:**
- **Barkskin** (defensive): 0 casts by Erzdruide Ranni
- **Blessing of Protection** (raid_defensive): 0 casts by Iron Mîke

### Raid MVPs & Shoutouts

- **Cleanest Mechanics:** **Apollinari Arrowsong** — 18,982 avoidable dmg across 20 pulls, 1 early deaths
- **Top Boss DPS (Best Pull):** **Kenpachi Zaaraki** — 589 DPS (Rogue-Subtlety)
- **Triage & Healing MVP:** **Mr Loverlover** — 611 avg HPS, 22x heals on dying teammates (118,934)
- **Preparedness / Consumes MVP:** **Kenpachi Zaaraki** — score 100/100, 56 combat consumes used
- **Dispel Workhorse:** **Eir Natt** — 223 dispels (Priest-Shadow)

**Top 5 Overall Reliability (Survival + Clean Mechanics + Consumes + Output):** **Ziz Questionable** (79/100), **Left Boost** (75/100), **Apollinari Arrowsong** (75/100), **Mr Loverlover** (72/100), **Oldy Jr** (70/100)

