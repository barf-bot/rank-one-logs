# Raid Analysis: Barrow Deeps - 2026-12-23 (`ZwGK8Ba6CNmJxYWv`)

Source: https://forever.warcraftlogs.com/reports/ZwGK8Ba6CNmJxYWv · Zone: **Barrow Deeps** · Uploader: nesh17 · Schema v4  
Summary: **15** pulls (**7** kills / **8** wipes) · **8** encounter(s)

## Top Priorities

| # | Impact | Boss | Verified Finding | Owner(s) | Fix |
|---:|---|---|---|---|---|
| 1 | **KILL** | Sonya Darkhallow | Best #60 left 2.66% (~21,279 HP, 10.9s) | Raid | Clean up 1-2 early deaths & finish execute cleanly |
| 2 | **HIGH** | Sonya Darkhallow | 4 boss melee hits while armor shredded (<=4,567, 11,866 dmg) | Green Ka | Taunt-swap immediately on Shadow Strike |
| 3 | **HIGH** | Sonya Darkhallow | 5 boss melee hits while armor shredded (<=3,200, 10,342 dmg) | Firedust Asheborn | Taunt-swap immediately on Shadow Strike |
| 4 | **HIGH** | Sonya Darkhallow | Mark of the Raven 2.8x: 15 clump(s), closest 0.2 yd (5p @112.5s) | Bauern Milch, Oldy Jr, Evo Godslayer | Do NOT clump with Mark of the Raven — top clean kills take ~7x less Mark damage. |
| 5 | **HIGH** | Sonya Darkhallow | Shadow Sphere 2.7x: 19 clump(s), closest 1.1 yd (2p @274.5s) | Mr Loverlover, Bauern Milch, Evo Godslayer | Avoid orb paths / soak cleanly away from low-HP raid members; check Shadow Protection. |
| 6 | **HIGH** | Sonya Darkhallow | 4/24 early deaths starved >=3s (6 @0 heal, 20 no HS/pot) | Healers / All | Assign triage/Healthstone usage inside dangerous windows |
| 7 | **MED** | Sonya Darkhallow | Fan of Knives 0.9x: 2 clump(s), closest 6.9 yd (2p @281.5s) | Illinari Moonshadow, Ziz Questionable, Evo Godslayer | Ranged and healers spread >=13 yd apart so knife sweeps don't cleave multiple players. |
| 8 | **MED** | Del'lynar Songwood | Runic Tempest 1.5x: 3 clump(s), closest 0.1 yd (2p @26.8s) | Bauern Milch, Moon Magic, Illinari Moonshadow | Watch floor runes and keep health topped. |

## Raid Boss Scorecard

| Boss | Pulls | Result / Best | Dur (Med) | Early D | Raid DPS | Raid HPS | Primary Bottleneck |
|---|---:|---|---:|---:|---:|---:|---|
| Chillhowl | 1 (1K/0W) | KILL | 2m46s (1m46s) | 0 | 3,212 | 1,326 | Clean kill |
| Elder Tangleclaw | 1 (1K/0W) | KILL | 3m18s (2m31s) | 0 | 3,857 | 912 | Clean kill |
| Amethrax | 1 (1K/0W) | KILL | 2m53s (2m28s) | 0 | 3,951 | 1,218 | Clean kill |
| Khalith the Dreadspinner | 1 (1K/0W) | KILL | 3m42s (2m38s) | 0 | 3,521 | 1,144 | Clean kill |
| Well of Sorrow | 1 (1K/0W) | KILL | 2m52s (2m24s) | 0 | 5,451 | 2,223 | Clean kill |
| Del'lynar Songwood | 1 (1K/0W) | KILL | 3m46s (2m51s) | 1 | 2,746 | 882 | Runic Tempest (1.5x) |
| Ravus and Darlissa | 1 (1K/0W) | KILL | 3m42s (2m32s) | 1 | 2,843 | 1,266 | Starfire (Rank 6) (7.6x) |
| Sonya Darkhallow | 8 (0K/8W) | 2.66% left | 6m32s (4m48s) | 24 | 2,527 | 1,147 | Tank swap (9 shredded hits) |

## Sonya Darkhallow — 8 Pulls (0K/8W · Best #60 2.66% left in 6m32s (med 4m48s))

> **Kill-Gap (#60):** 2.66% left · exact **21,279 HP** remaining (~**10.9s** at 1,954 boss DPS)

| Pull | Result | HP Left | Dur | First Deaths |
|---:|---|---:|---:|---|
| #53 | wipe | 20.76% | 4m48s | Firedust Asheborn (Melee @4m30s); Bauern Milch (Unknown @4m36s) |
| #54 | wipe | 22.11% | 4m44s | Mr Loverlover (Fan of Knives @4m21s); Oldy Jr (Fan of Knives @4m27s) |
| #55 | wipe | 21.43% | 5m03s | Firedust Asheborn (Unknown @4m36s); Bauern Milch (Shadow Sphere @4m38s) |
| #56 | wipe | 21.51% | 4m44s | Firedust Asheborn (Melee @4m22s); Green Ka (Shadow Sphere @4m24s) |
| #57 | wipe | 22.39% | 5m10s | Evo Godslayer (Deepening Shadows @3m38s); Moon Magic (Shadow Sphere @4m41s) |
| #58 | wipe | 21.67% | 4m48s | Moon Magic (Shadow Barrage @59s); Moon Magic (Mark of the Raven @3m14s) |
| #59 | wipe | 21.34% | 5m01s | Bauern Milch (Shadow Sphere @4m40s); Illinari Moonshadow (Fan of Knives @4m43s) |
| #60 | wipe | 2.66% | 6m32s | Mr Loverlover (Shadow Sphere @4m33s); Oldy Jr (Shadow Sphere @4m53s) |

### Mechanics & Positioning

- Deepening Shadows is unavoidable raid-wide damage during the 75/50/25% darkness phases — only flag if damage/min exceeds 1.65x top clean kills.
- Shadow Strike must trigger an immediate taunt swap; tanks taking melee hits while armor-shredded is an objective missed swap.
- Avatar of Vengeance takes ~23% of total fight damage in top clean kills; check switch delays and cooldown saving.

| Mechanic | Type | Clean NT/m | Our NT/m | Ratio | Total Dmg | Top Non-Tank Offenders / Pos |
|---|---|---:|---:|---:|---:|---|
| Mark of the Raven | SPREAD / POS | 2,475 | 6,956 | 2.8x | 284,124 | 15 clump(s), closest 0.2 yd (5p @112.5s) · Bauern Milch (53,179), Oldy Jr (48,326), Evo Godslayer (47,926) |
| Shadow Sphere | ELEVATED (2.7x) | 2,761 | 7,561 | 2.7x | 499,966 | 19 clump(s), closest 1.1 yd (2p @274.5s) · Mr Loverlover (84,355), Bauern Milch (78,649), Evo Godslayer (38,409) |
| Fan of Knives | SPREAD / POS | 10,430 | 9,787 | 0.9x | 399,797 | 2 clump(s), closest 6.9 yd (2p @281.5s) · Illinari Moonshadow (106,510), Ziz Questionable (78,468), Evo Godslayer (55,702) |
| Shadow Pool | AVOIDABLE | 266 | 50 | 0.2x | 2,060 | Mr Loverlover (2,060) |
| Shadow Barrage | MITIGATABLE | 1,386 | 609 | 0.4x | 24,895 | Illinari Moonshadow (14,131), Bauern Milch (7,187), Moon Magic (3,577) |
| Shadow Strike | TANK ONLY | - | 0 | - | 0 | - |

*Normal raid-wide unavoidable (within Top-Clean baseline):* Deepening Shadows (0.7x)

#### Priority Add Switch: Avatar of Vengeance (Fight #60 · 23.0% dmg · 59.3s active)

| Player | Spec | Switch Delay | Damage | Hits |
|---|---|---:|---:|---:|
| Evo Godslayer | Rogue-Subtlety | 0.6s | 45,724 | 181 |
| Oldy Jr | Warrior-Fury | 1.9s | 36,642 | 84 |
| Ziz Questionable | Shaman-Elemental | 2.5s | 36,616 | 51 |
| Moon Magic | Druid-Balance | 0.9s | 29,082 | 59 |
| Nyuki One | Paladin-Retribution | 6.4s | 23,951 | 63 |
| Illinari Moonshadow | Hunter-BeastMastery | 2.9s | 15,178 | 44 |
| Firedust Asheborn | Warrior-Protection | 0.0s | 14,046 | 34 |
| Green Ka | Druid-Guardian | 1.8s | 10,886 | 48 |
| Mr Loverlover | Druid-Restoration | 6.3s | 53 | 2 |

#### Tank Swap & Armor Shred: Shadow Strike

| Tank | Base Armor | Shredded Melee Hits | Shredded Dmg | Min Armor | Fights |
|---|---:|---:|---:|---:|---|
| Green Ka | 10,148 | **4/149** | 11,866 | 1,348 | #59(2x), #60(2x) |
| Firedust Asheborn | 7,111 | **5/105** | 10,342 | 1,196 | #53(1x), #59(3x), #60(1x) |

- **Non-tanks hit:** Moon Magic (1 pulls)

### Forensic Death Autopsies

Early wipe-trigger deaths (first 3/pull): **24**/78 — Avoidable: **13** · Healing gap: **4** (6 @0 heal) · Aggro: **0** · Burst: **0** · Overwhelmed: **6** · Close (<=10% HP OK): **14** · Slow w/o HS/pot: **20**

#### Best Pull (#60)

| Pull | Time | Player | Danger | Fatal Chain | Healed | Context | Root Cause |
|---:|---:|---|---:|---|---|---|---|
| #60 | @4m33s | Mr Loverlover (healer) | 1.6s | Shadow Sphere 5,774 + Mark of the Raven 1,709 | 1,372 (Bauern Milch 1,372) | mana: Bauern 16%/Mr 0% | LOW HEALS (18%), CLOSE (384 OK) |
| #60 | @4m53s | Oldy Jr (dps) | 12.0s | Shadow Sphere 6,081 | **0** | mana: Bauern 61% · no HS/pot | ZERO HEALS, CLOSE (269 OK) |
| #60 | @5m23s | Moon Magic (dps) | 1.0s | Mark of the Raven 5,100 | **0** | mana: Bauern 19% | AVOIDABLE (Mark of the Raven) |
| #60 | @5m23s | Nyuki One (dps) | 1.0s | Mark of the Raven 8,623 | 1,208 (Bauern Milch 909, Nyuki One 299) | mana: Bauern 19% | AVOIDABLE (Mark of the Raven), CLOSE (434 OK) |
| #60 | @5m24s | Illinari Moonshadow (dps) | 15.0s | Fan of Knives 8,384 | 2,546 (Bauern Milch 2,546) | mana: Bauern 19% · no HS/pot | AVOIDABLE (Fan of Knives), NO HS/POT |
| #60 | @5m37s | Green Ka (tank) | 94.7s | Melee 24,232 + Shadow Sphere 18,790 + Shadow Strike 18,572 | 53,572 (Bauern Milch 38,882, Mr Loverlover 11,775) | mana: Bauern 40% · no HS/pot | OVERWHELMED, CLOSE (439 OK) |
| #60 | @5m45s | Ziz Questionable (dps) | 48.9s | Fan of Knives 4,132 + Mark of the Raven 1,800 | **0** | mana: Bauern 40% · no HS/pot | AVOIDABLE (Fan of Knives, Mark of the Raven), CLOSE (327 OK) |
| #60 | @5m54s | Firedust Asheborn (tank) | 104.9s | Shadow Strike 20,072 + Melee 15,429 + Shadow Sphere 14,394 | 49,369 (Bauern Milch 40,392, Mr Loverlover 8,220) | mana: Bauern 67% · no HS/pot | OVERWHELMED, CLOSE (1018 OK) |

#### Other Pulls — Healing-Gap Early Deaths

| Pull | Time | Player | Danger | Fatal Chain | Healed | Context | Tags |
|---:|---:|---|---:|---|---|---|---|
| #56 | @4m29s | Mr Loverlover (healer) | 0.6s | Shadow Sphere 6,103 | **0** | - | ZERO HEALS, CLOSE (371 OK) |
| #58 | @59s | Moon Magic (dps) | 1.7s | Shadow Barrage 3,577 + Deepening Shadows 1,701 | 795 (Mr Loverlover 795) | - | LOW HEALS (15%), CLOSE (10 OK) |

### Performance (Best Pull #60)

- Kill pace: **392s** vs clean median **288s**.

| Player | Spec | iLvl | vs Top-50 | Boss DPS | Add DPS | Active (Alive) | CPM | Notes |
|---|---|---:|---:|---:|---:|---:|---:|---|
| Evo Godslayer | Rogue-Subtlety | 58 | 77% T50 | 466 | 116 | 89% (94%) | 25.9 | - |
| Ziz Questionable | Shaman-Elemental | 63 | - | 273 | 95 | 84% (96%) | 21.9 | - |
| Illinari Moonshadow | Hunter-BeastMastery | 60 | 65% T50 | 267 | 79 | 78% (96%) | 28.1 | - |
| Moon Magic | Druid-Balance | 61 | - | 253 | 74 | 69% (85%) | 18.5 | idle while alive (82%) |
| Oldy Jr | Warrior-Fury | 62 | 53% T50 | 226 | 93 | 76% (93%) | 26.3 | 53% of Top-50 |
| Nyuki One | Paladin-Retribution | 58 | - | 198 | 61 | 61% (96%) | 14.7 | idle while alive (63%) |

| Tank | Spec | iLvl | Parse | Best DPS | Avg DPS | Active% |
|---|---|---:|---:|---:|---:|---:|
| Firedust Asheborn | Warrior-Protection | 61 | - | 174 | 163 | 68% |
| Green Ka | Druid-Guardian | 62 | 48% T50 | 152 | 159 | 78% |

| Healer | Spec | iLvl | vs Top-50 | Best HPS | Avg HPS | OH% | Dispels | Notes |
|---|---|---:|---:|---:|---:|---:|---:|---|
| Bauern Milch | Priest-Holy | 63 | 91% T50 | 682 | 578 | 24% | 0 | - |
| Mr Loverlover | Druid-Restoration | 61 | 60% T50 | 465 | 585 | 32% | 0 | - |

| Raid Debuff | Uptime | Target | Status | Impact |
|---|---:|---:|---|---|
| Sunder / Expose Armor | 96% | 85% | OK | Major armor shred (~2250 armor) for all physical DPS |
| Faerie Fire | 77% | 85% | LOW | Armor shred (-505 armor) for all physical DPS |
| Demo Shout / Roar | 76% | 80% | LOW | Reduces boss melee attack power on tanks |
| Judgement of Wisdom | 0% | 80% | LOW | Mana sustain for healers and casters |
| Judgement of the Crusader | 87% | 75% | OK | Holy damage buff (only expected with Ret/Prot Paladin) |
| Hunter's Mark | 79% | 85% | LOW | Boosts ranged attack power for all Hunters |

### Tank Survivability

| Tank | Spec | Dmg Taken | Heal Recv | Cov% | Mit% | Crits/Crush | Flags |
|---|---|---:|---:|---:|---:|---:|---|
| Green Ka | Druid-Guardian | 972,224 | 868,256 | 89.3% | 8.3% | 0/3 | ARMOR SHRED (4 melee hits <= 4,567 armor) |
| Firedust Asheborn | Warrior-Protection | 816,921 | 718,958 | 88.0% | 40.6% | 0/3 | ARMOR SHRED (5 melee hits <= 3,200 armor) |

### Healer Profile

| Healer | Spec | Best HPS | Avg HPS | OH% | Tank% | CPM | Dispels (Schools) | Triage | Mana (Min/Med) |
|---|---|---:|---:|---:|---:|---:|---|---|---|
| Mr Loverlover | Druid-Restoration | 465 | 585 | 32.5% | 54% | 18.2 | 0 (Cur/Poi) | 10x (48,560) | 6%/62% |
| Bauern Milch | Priest-Holy | 682 | 578 | 24.4% | 48% | 19.7 | 0 (Mag/Dis) | 10x (45,460) | 7%/52% |

## Farm Bosses Summary

| Boss | Dur | Top 3 DPS (Parse%) | Healers (HPS) | Deaths |
|---|---:|---|---|---:|
| Chillhowl | 2m46s | Evo Godslayer 599 (23%), Oldy Jr 491 (50%), Illinari Moonshadow 479 (31%) | Mr Loverlover 738, Bauern Milch 588 | 0 |
| Elder Tangleclaw | 3m18s | Oldy Jr 674 (80%), Evo Godslayer 582 (37%), Ziz Questionable 539 (55%) | Mr Loverlover 486, Bauern Milch 426 | 0 |
| Amethrax | 2m53s | Evo Godslayer 774 (56%), Oldy Jr 659 (81%), Illinari Moonshadow 567 (51%) | Mr Loverlover 643, Bauern Milch 574 | 0 |
| Khalith the Dreadspinner | 3m42s | Evo Godslayer 693 (60%), Ziz Questionable 594 (57%), Oldy Jr 527 (60%) | Bauern Milch 652, Mr Loverlover 491 | 0 |
| Well of Sorrow | 2m52s | Oldy Jr 941 (83%), Evo Godslayer 867 (32%), Moon Magic 812 (77%) | Mr Loverlover 1185, Bauern Milch 1038 | 0 |
| Del'lynar Songwood | 3m46s | Evo Godslayer 580 (46%), Illinari Moonshadow 466 (56%), Oldy Jr 433 (66%) | Mr Loverlover 480, Bauern Milch 402 | 1 |
| Ravus and Darlissa | 3m42s | Evo Godslayer 458 (29%), Illinari Moonshadow 456 (64%), Ziz Questionable 413 (49%) | Mr Loverlover 715, Bauern Milch 551 | 1 |

## Master Raid Readiness Matrix

| Player | Spec | iLvl | Ench | Flask/Elix | Food | Oil/Stone | Pots/HS | Active | Early D | Avoid/Pull |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Bauern Milch | Priest-Holy | 61 | 6/6 | 100% | 92% | 80% | 15 | 96% | 4 | - |
| Evo Godslayer | Rogue-Subtlety | 57 | 6/6 | 90% | 100% | 93% | 24 | 92% (96%) | 1 | - |
| Firedust Asheborn | Warrior-Protection | 61 | 6/6 | 100% | 90% | 100% | 11 | 76% | 3 | - |
| Green Ka | Druid-Guardian | 62 | 6/6 | 97% | 63%! | 73% | 5 | 84% | 1 | - |
| Illinari Moonshadow | Hunter-BeastMastery | 59 | 4/6 | 89% | 96%! | 0% | 13 | 84% (98%) | 1 | - |
| Moon Magic | Druid-Balance | 61 | 6/6 | 86% | 96% | 100% | 0 | 77% (86%) | 6 | - |
| Mr Loverlover | Druid-Restoration | 61 | 6/6 | 100% | 84% | 93% | 24 | 95% | 7 | - |
| Nyuki One | Paladin-Retribution | 58 | 3/6 | 90% | 100% | 100% | 4 | 68% (97%) | 0 | - |
| Oldy Jr | Warrior-Fury | 62 | 6/6 | 95% | 100% | 80% | 0 | 83% (95%) | 3 | - |
| Ziz Questionable | Shaman-Elemental | 62 | 4/6 | 88%! | 93% | 93% | 2 | 89% (98%) | 0 | - |

## Gear & Enchant Exceptions

Showing **5/10** players with missing standard enchants (Chest/Wrist/Hands/Feet/Back/MH) or weak/green non-BiS slots (**5** clean). Known low-ilvl BiS/Top-Forever items are excluded.

| Player | Spec | iLvl | Std Ench | Rep Missing | Weak/Green Slots | Pre-BiS / Top Match |
|---|---|---:|---:|---|---|---:|
| Evo Godslayer | Rogue-Subtlety | 57/62 | 6/6 | Head, Shoulder | Head: Defias Enforcer's Mask (ilvl 53 < 55), Neck: Sentimental Locket (ilvl 54 < 55), Shoulder: Defias Enforcer's Shoulderpads (ilvl 53 < 55) +3 | 1/17 (6%) |
| Nyuki One | Paladin-Retribution | 58/62 | 3/6 (Chest, Feet, Back) | Head, Shoulder | Head: Raging Berserker's Helm (ilvl 42 < 55), Legs: Scarlet Leggings (ilvl 44 < 55) | 2/16 (12%) |
| Illinari Moonshadow | Hunter-BeastMastery | 59/63 | 4/6 (Chest, Hands) | Head, Shoulder, Legs | Legs: Infernal Trickster Leggings (ilvl 50 < 55), Feet: Albino Crocscale Boots (ilvl 53 < 55) | 5/16 (31%) |
| Ziz Questionable | Shaman-Elemental | 62/62 | 4/6 (Chest, Back) | Shoulder | - | 7/17 (41%) |
| Green Ka | Druid-Guardian | 62/62 | 6/6 | Shoulder | Shoulder: Adventurer's Shoulders (Uncommon (Green)) | 2/16 (12%) |

## 8. Raid Buffs, Cooldowns & Raid MVPs

### Raid Buff Coverage (Boss Pulls)

| Raid Buff | Coverage | Eligible | Missing (0 logged) | Low Combat Uptime (<65%) |
|---|---:|---:|---|---|
| Divine Spirit | 6/6 (100%) | 6 | - | - |
| Blessing of Kings | 6/10 (60%) | 10 | Bauern Milch, Evo Godslayer, Illinari Moonshadow, Ziz Questionable | - |
| Battle Shout | 0% avg uptime | 5 | Evo Godslayer, Firedust Asheborn, Green Ka, Nyuki One, Oldy Jr | - |
| Shadow Protection | 10/10 (100%) | 10 | - | - |

### Major Cooldowns, Battle Rezzes & Defensives

| Cooldown | Category | Total Casts | Used By | Unused By (Eligible) |
|---|---|---:|---|---|
| Rebirth | battle_rez | 7 | Moon Magic (3), Mr Loverlover (3), Green Ka (1) | - |
| Innervate | mana_utility | 29 | Moon Magic (12), Mr Loverlover (11), Green Ka (6) | - |
| Nature's Swiftness | healer_cd | 14 | Mr Loverlover (14) | - |
| Shield Wall | tank_defensive | 12 | Firedust Asheborn (12) | - |
| Last Stand | tank_defensive | 12 | Firedust Asheborn (12) | - |
| Barkskin | defensive | 28 | Moon Magic (15), Green Ka (10), Mr Loverlover (3) | - |
| Frenzied Regeneration | tank_defensive | 5 | Green Ka (5) | - |
| Lay on Hands | raid_defensive | 3 | Nyuki One (3) | - |
| Blessing of Protection | raid_defensive | 1 | Nyuki One (1) | - |
| Divine Shield | defensive | 3 | Nyuki One (3) | - |
| Evasion | defensive | 11 | Evo Godslayer (11) | - |
| Vanish | defensive | 14 | Evo Godslayer (14) | - |
| Fade | defensive | 3 | Bauern Milch (3) | - |
| Death Wish | dps_cd | 23 | Oldy Jr (23) | - |
| Recklessness | dps_cd | 4 | Oldy Jr (4) | - |
| Rapid Fire | dps_cd | 15 | Illinari Moonshadow (15) | - |
| Bestial Wrath | dps_cd | 30 | Illinari Moonshadow (30) | - |

### Raid MVPs & Shoutouts

- **Cleanest Mechanics:** **Ziz Questionable** — 0 avoidable dmg across 15 pulls, 0 early deaths
- **Top Boss DPS (Best Pull):** **Evo Godslayer** — 599 DPS (Rogue-Subtlety)
- **Triage & Healing MVP:** **Mr Loverlover** — 612 avg HPS, 10x heals on dying teammates (48,560)
- **Preparedness / Consumes MVP:** **Evo Godslayer** — score 100/100, 24 combat consumes used
- **Dispel Workhorse:** **Mr Loverlover** — 32 dispels (Druid-Restoration)

**Top 5 Overall Reliability (Survival + Clean Mechanics + Consumes + Output):** **Ziz Questionable** (94/100), **Nyuki One** (91/100), **Evo Godslayer** (86/100), **Illinari Moonshadow** (85/100), **Green Ka** (82/100)


## Player Action Table

| Player | Role | Verified Gap | #1 Fix Next Raid |
|---|---|---|---|
| Bauern Milch | Priest-Holy | Shadow Sphere (78,649 dmg); 3 early deaths | Avoid/spread for Shadow Sphere |
| Evo Godslayer | Rogue-Subtlety | Fan of Knives (55,702 dmg) | Avoid/spread for Fan of Knives |
| Firedust Asheborn | Warrior-Protection | 5 shredded tank melee hits; 3 early deaths | Taunt-swap immediately on shred |
| Green Ka | Druid-Guardian | 4 shredded tank melee hits; no food on best pull | Taunt-swap immediately on shred |
| Illinari Moonshadow | Hunter-BeastMastery | Fan of Knives (106,510 dmg); 4/6 std enchants | Avoid/spread for Fan of Knives |
| Moon Magic | Druid-Balance | 5 early deaths; 0 combat pots/runes/HS | Use defensive/Healthstone earlier |
| Mr Loverlover | Druid-Restoration | Shadow Sphere (84,355 dmg); 7 early deaths | Avoid/spread for Shadow Sphere |
| Nyuki One | Paladin-Retribution | 3/6 std enchants | Enchant Chest, Feet, Back |
| Oldy Jr | Warrior-Fury | Mark of the Raven (48,326 dmg); 3 early deaths | Avoid/spread for Mark of the Raven |
| Ziz Questionable | Shaman-Elemental | Fan of Knives (78,468 dmg); 4/6 std enchants | Avoid/spread for Fan of Knives |