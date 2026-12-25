# Raid Analysis: Barrow Deeps - 2026-12-19 (`y8P2rhfAYznKqHMk`)

Source: https://forever.warcraftlogs.com/reports/y8P2rhfAYznKqHMk · Zone: **Barrow Deeps** · Uploader: nesh17 · Schema v4  
Summary: **16** pulls (**7** kills / **9** wipes) · **8** encounter(s)

## Top Priorities

| # | Impact | Boss | Verified Finding | Owner(s) | Fix |
|---:|---|---|---|---|---|
| 1 | **HIGH** | Sonya Darkhallow | 2 boss melee hits while armor shredded (<=3,480, 5,891 dmg) | Arthas Lichtschwur | Taunt-swap immediately on Shadow Strike |
| 2 | **HIGH** | Sonya Darkhallow | 4 boss melee hits while armor shredded (<=4,836, 13,368 dmg) | Green Ka | Taunt-swap immediately on Shadow Strike |
| 3 | **HIGH** | Sonya Darkhallow | Shadow Pool 5.9x: 49,180 dmg (5.9x vs clean) | Oldy Jr, Bauern Milch, Hailey Lujan | Move immediately off shadow puddles and kite hazards to outer edges. |
| 4 | **HIGH** | Sonya Darkhallow | Shadow Barrage 4.1x: 5 clump(s), closest 0.4 yd (2p @225.3s) | Sukuna Sama, Hailey Lujan, Snille Blixt | Move out of shadow barrage volley lines and use personal defensives/Healthstones when low. |
| 5 | **HIGH** | Sonya Darkhallow | Shadow Sphere 2.1x: 4 clump(s), closest 0.4 yd (2p @261.4s) | Kenpachi Zaaraki, Oldy Jr, Bauern Milch | Avoid orb paths / soak cleanly away from low-HP raid members; check Shadow Protection. |
| 6 | **HIGH** | Sonya Darkhallow | 7/24 early deaths starved >=3s (4 @0 heal, 19 no HS/pot) | Healers / All | Assign triage/Healthstone usage inside dangerous windows |
| 7 | **HIGH** | Del'lynar Songwood | Inexorable Advance 8.7x: 23,713 dmg (8.7x vs clean) | Hailey Lujan, Sukuna Sama, Mr Loverlover | Move clear of the advancing wave (near-zero hits in top 0-death kills). |
| 8 | **MED** | Sonya Darkhallow | Fan of Knives 1.0x: 2 clump(s), closest 7.4 yd (2p @163.8s) | Sukuna Sama, Mugisan Xii, Hailey Lujan | Ranged and healers spread >=13 yd apart so knife sweeps don't cleave multiple players. |

## Raid Boss Scorecard

| Boss | Pulls | Result / Best | Dur (Med) | Early D | Raid DPS | Raid HPS | Primary Bottleneck |
|---|---:|---|---:|---:|---:|---:|---|
| Chillhowl | 1 (1K/0W) | KILL | 2m20s (1m46s) | 0 | 3,799 | 1,188 | Clean kill |
| Elder Tangleclaw | 1 (1K/0W) | KILL | 3m24s (2m31s) | 0 | 4,034 | 878 | Clean kill |
| Amethrax | 1 (1K/0W) | KILL | 2m58s (2m28s) | 2 | 3,846 | 1,143 | Crystal Breaker (TANK ONLY (NT HIT)) |
| Khalith the Dreadspinner | 1 (1K/0W) | KILL | 3m17s (2m38s) | 0 | 3,911 | 1,106 | Clean kill |
| Well of Sorrow | 1 (1K/0W) | KILL | 3m01s (2m24s) | 0 | 5,262 | 2,007 | Clean kill |
| Del'lynar Songwood | 2 (1K/1W) | KILL | 3m38s (2m51s) | 3 | 2,801 | 988 | Inexorable Advance (8.7x) |
| Ravus and Darlissa | 1 (1K/0W) | KILL | 3m09s (2m32s) | 1 | 3,211 | 1,262 | Ravish (TANK ONLY (NT HIT)) |
| Sonya Darkhallow | 8 (0K/8W) | 20.65% left | 4m38s (4m48s) | 24 | 2,354 | 1,001 | Tank swap (6 shredded hits) |

## Amethrax — 1 Pulls (1K/0W · Best #34 KILL in 2m58s (med 2m28s))

### Mechanics & Positioning

| Mechanic | Type | Clean NT/m | Our NT/m | Ratio | Total Dmg | Top Non-Tank Offenders / Pos |
|---|---|---:|---:|---:|---:|---|
| Crystal Breaker | TANK ONLY (NT HIT) | - | 5,259 | NEW! | 15,633 | Mr Loverlover (8,157), Snille Blixt (7,476) |
| Unstable Amethyst | MITIGATABLE | 4,671 | 5,604 | 1.2x | 25,369 | Kenpachi Zaaraki (7,705), Oldy Jr (5,248), Snille Blixt (3,267) |

*Normal raid-wide unavoidable (within Top-Clean baseline):* Geode Pulse (0.8x)

### Forensic Death Autopsies

Early wipe-trigger deaths (first 3/pull): **2**/2 — Avoidable: **2** · Healing gap: **0** (0 @0 heal) · Aggro: **0** · Burst: **0** · Overwhelmed: **0** · Close (<=10% HP OK): **0** · Slow w/o HS/pot: **0**

#### Best Pull (#34)

| Pull | Time | Player | Danger | Fatal Chain | Healed | Context | Root Cause |
|---:|---:|---|---:|---|---|---|---|
| #34 | @1m42s | Snille Blixt (dps) | 0.0s | Crystal Breaker 7,476 | **0** | mana: Bauern 38%/Mr 0% | AVOIDABLE (Crystal Breaker) |
| #34 | @1m42s | Mr Loverlover (healer) | 0.0s | Crystal Breaker 8,157 | **0** | mana: Bauern 38%/Mr 0% | AVOIDABLE (Crystal Breaker) |

### Performance (Best Pull #34)

- Kill pace: **178s** vs clean median **148s**.

| Player | Spec | iLvl | Parse (iLvl%) | Boss DPS | Add DPS | Active (Alive) | CPM | Notes |
|---|---|---:|---:|---:|---:|---:|---:|---|
| Kenpachi Zaaraki | Rogue-Subtlety | 60 | 75 | 845 | 0 | 98% (100%) | 37.0 | - |
| Hailey Lujan | Hunter-BeastMastery | 61 | 91 | 717 | 0 | 98% (100%) | 48.4 | - |
| Oldy Jr | Warrior-Fury | 61 | 61 | 568 | 0 | 97% (100%) | 35.0 | - |
| Sukuna Sama | Warlock-Affliction | 61 | 20 | 511 | 0 | 96% (100%) | 20.5 | parse 20 |
| Snille Blixt | Shaman-Enhancement | 62 | 35 | 474 | 0 | 91% (57%) | 24.9 | 55% of Top-50 |
| Mugisan Xii | Mage-Arcane | 57 | 14 | 384 | 0 | 91% (100%) | 39.0 | parse 14 |

| Tank | Spec | iLvl | Parse | Best DPS | Avg DPS | Active% |
|---|---|---:|---:|---:|---:|---:|
| Green Ka | Druid-Guardian | 58 | 10 | 197 | 197 | 89% |
| Arthas Lichtschwur | Paladin-Protection | 59 | 18 | 148 | 148 | 93% |

| Healer | Spec | iLvl | Parse (iLvl%) | Best HPS | Avg HPS | OH% | Dispels | Notes |
|---|---|---:|---:|---:|---:|---:|---:|---|
| Bauern Milch | Priest-Holy | 60 | 40 | 717 | 717 | 26% | 0 | - |
| Mr Loverlover | Druid-Restoration | 61 | 40 | 427 | 427 | 41% | 0 | - |

| Raid Debuff | Uptime | Target | Status | Impact |
|---|---:|---:|---|---|
| Sunder / Expose Armor | 97% | 85% | OK | Major armor shred (~2250 armor) for all physical DPS |
| Faerie Fire | 100% | 85% | OK | Armor shred (-505 armor) for all physical DPS |
| Demo Shout / Roar | 41% | 80% | LOW | Reduces boss melee attack power on tanks |
| Curse of Recklessness | 98% | 80% | OK | Armor shred (-640 armor) for physical DPS (or CoE depending on comp) |
| Curse of the Elements | 0% | 80% | OK | Boosts Fire/Frost/Nature/Arcane caster DPS |
| Judgement of Wisdom | 94% | 80% | OK | Mana sustain for healers and casters |
| Judgement of the Crusader | 0% | 75% | LOW | Holy damage buff (only expected with Ret/Prot Paladin) |
| Hunter's Mark | 100% | 85% | OK | Boosts ranged attack power for all Hunters |

### Tank Survivability

| Tank | Spec | Dmg Taken | Heal Recv | Cov% | Mit% | Crits/Crush | Flags |
|---|---|---:|---:|---:|---:|---:|---|
| Green Ka | Druid-Guardian | 55,561 | 50,238 | 90.4% | - | 0/0 | OK |
| Arthas Lichtschwur | Paladin-Protection | 54,010 | 54,010 | 100.0% | - | 0/0 | OK |

### Healer Profile

| Healer | Spec | Best HPS | Avg HPS | OH% | Tank% | CPM | Dispels (Schools) | Triage | Mana (Min/Med) |
|---|---|---:|---:|---:|---:|---:|---|---|---|
| Bauern Milch | Priest-Holy | 717 | 717 | 26.5% | 44% | 23.5 | 0 (Mag/Dis) | 0 | 3%/38% |
| Mr Loverlover | Druid-Restoration | 427 | 427 | 41.4% | 58% | 16.8 | 0 (Cur/Poi) | 0 | 4%/59% |

## Del'lynar Songwood — 2 Pulls (1K/1W · Best #73 KILL in 3m38s (med 2m51s))

| Pull | Result | HP Left | Dur | First Deaths |
|---:|---|---:|---:|---|
| #72 | wipe | 56.18% | 2m20s | Hailey Lujan (Inexorable Advance @1m01s); Mr Loverlover (Inexorable Advance @1m04s) |
| #73 | KILL | 0% | 3m38s | - |

### Mechanics & Positioning

- WCL may report kill=true alongside fightPercentage > 0% on Del'lynar (RP end-of-fight transition). Trust WCL's kill boolean.

| Mechanic | Type | Clean NT/m | Our NT/m | Ratio | Total Dmg | Top Non-Tank Offenders / Pos |
|---|---|---:|---:|---:|---:|---|
| Inexorable Advance | AVOIDABLE | 248 | 2,152 | 8.7x | 23,713 | Hailey Lujan (6,194), Sukuna Sama (3,354), Mr Loverlover (3,273) |
| Arcane Cascade | SPREAD / POS | 5,165 | 8,074 | 1.6x | 67,529 | 4 clump(s), closest 1.1 yd (4p @6.6s) · Kenpachi Zaaraki (14,293), Mr Loverlover (12,374), Sukuna Sama (11,326) |
| Runic Tempest | SPREAD / POS | 885 | 818 | 0.9x | 5,681 | 2 clump(s), closest 0.2 yd (4p @155.6s) · Bauern Milch (1,211), Hailey Lujan (1,191), Sukuna Sama (905) |
| Overflowing Mana | MITIGATABLE | 1,525 | 340 | 0.2x | 9,153 | Hailey Lujan (1,421), Kenpachi Zaaraki (603) |

*Normal raid-wide unavoidable (within Top-Clean baseline):* Arcane Orb (1.1x)

### Forensic Death Autopsies

Early wipe-trigger deaths (first 3/pull): **3**/10 — Avoidable: **2** · Healing gap: **0** (0 @0 heal) · Aggro: **0** · Burst: **0** · Overwhelmed: **1** · Close (<=10% HP OK): **1** · Slow w/o HS/pot: **2**

### Performance (Best Pull #73)

- Kill pace: **218s** vs clean median **171s**.

| Player | Spec | iLvl | Parse (iLvl%) | Boss DPS | Add DPS | Active (Alive) | CPM | Notes |
|---|---|---:|---:|---:|---:|---:|---:|---|
| Kenpachi Zaaraki | Rogue-Subtlety | 60 | 69 | 650 | 0 | 92% (92%) | 28.2 | - |
| Hailey Lujan | Hunter-BeastMastery | 61 | 80 | 536 | 0 | 75% (78%) | 27.0 | - |
| Snille Blixt | Shaman-Enhancement | 62 | 77 | 491 | 0 | 81% (92%) | 21.5 | - |
| Sukuna Sama | Warlock-Affliction | 61 | 17 | 372 | 0 | 93% (94%) | 18.3 | parse 17 |
| Oldy Jr | Warrior-Fury | 61 | 25 | 318 | 0 | 86% (92%) | 20.8 | 50% of Top-50 |
| Mugisan Xii | Mage-Arcane | 57 | 9 | 231 | 0 | 70% (92%) | 24.0 | parse 9; idle while alive (76%) |

| Tank | Spec | iLvl | Parse | Best DPS | Avg DPS | Active% |
|---|---|---:|---:|---:|---:|---:|
| Green Ka | Druid-Guardian | 58 | 9 | 131 | 134 | 87% |
| Arthas Lichtschwur | Paladin-Protection | 59 | 7 | 74 | 69 | 47% |

| Healer | Spec | iLvl | Parse (iLvl%) | Best HPS | Avg HPS | OH% | Dispels | Notes |
|---|---|---:|---:|---:|---:|---:|---:|---|
| Mr Loverlover | Druid-Restoration | 61 | 40 | 663 | 553 | 35% | 0 | - |
| Bauern Milch | Priest-Holy | 61 | 82 | 325 | 342 | 36% | 0 | - |

| Raid Debuff | Uptime | Target | Status | Impact |
|---|---:|---:|---|---|
| Sunder / Expose Armor | 94% | 85% | OK | Major armor shred (~2250 armor) for all physical DPS |
| Faerie Fire | 50% | 85% | LOW | Armor shred (-505 armor) for all physical DPS |
| Demo Shout / Roar | 54% | 80% | LOW | Reduces boss melee attack power on tanks |
| Curse of Recklessness | 81% | 80% | OK | Armor shred (-640 armor) for physical DPS (or CoE depending on comp) |
| Curse of the Elements | 0% | 80% | OK | Boosts Fire/Frost/Nature/Arcane caster DPS |
| Judgement of Wisdom | 94% | 80% | OK | Mana sustain for healers and casters |
| Judgement of the Crusader | 0% | 75% | LOW | Holy damage buff (only expected with Ret/Prot Paladin) |
| Hunter's Mark | 72% | 85% | LOW | Boosts ranged attack power for all Hunters |

### Tank Survivability

| Tank | Spec | Dmg Taken | Heal Recv | Cov% | Mit% | Crits/Crush | Flags |
|---|---|---:|---:|---:|---:|---:|---|
| Green Ka | Druid-Guardian | 85,975 | 72,917 | 84.8% | 54.3% | 0/2 | OK |
| Arthas Lichtschwur | Paladin-Protection | 75,909 | 67,498 | 88.9% | 65.4% | 0/0 | OK |

### Healer Profile

| Healer | Spec | Best HPS | Avg HPS | OH% | Tank% | CPM | Dispels (Schools) | Triage | Mana (Min/Med) |
|---|---|---:|---:|---:|---:|---:|---|---|---|
| Mr Loverlover | Druid-Restoration | 663 | 553 | 34.7% | 42% | 18.1 | 0 (Cur/Poi) | 2x (2,343) | 17%/61% |
| Bauern Milch | Priest-Holy | 325 | 342 | 36.3% | 37% | 14.6 | 0 (Mag/Dis) | 1x (2,240) | 22%/65% |

## Sonya Darkhallow — 8 Pulls (0K/8W · Best #99 20.65% left in 4m38s (med 4m48s))

| Pull | Result | HP Left | Dur | First Deaths |
|---:|---|---:|---:|---|
| #82 | wipe | 47.56% | 2m59s | Mugisan Xii (Shadow Barrage @1m01s); Hailey Lujan (Shadow Pool @1m10s) |
| #83 | wipe | 20.88% | 4m43s | Sukuna Sama (Fan of Knives @59s); Sukuna Sama (Shadow Barrage @3m52s) |
| #84 | wipe | 41.41% | 3m06s | Arthas Lichtschwur (Shadow Barrage @1m00s); Mr Loverlover (Deepening Shadows @2m27s) |
| #85 | wipe | 21.69% | 4m41s | Bauern Milch (Deepening Shadows @3m26s); Bauern Milch (Unknown @3m41s) |
| #86 | wipe | 68.96% | 1m44s | Arthas Lichtschwur (Shadow Barrage @1m00s); Hailey Lujan (Shadow Barrage @1m00s) |
| #87 | wipe | 21.10% | 4m38s | Arthas Lichtschwur (Mark of the Raven @3m05s); Oldy Jr (Shadow Strike @4m02s) |
| #98 | wipe | 21.21% | 4m41s | Arthas Lichtschwur (Melee @4m22s); Snille Blixt (Shadow Sphere @4m27s) |
| #99 | wipe | 20.65% | 4m38s | Hailey Lujan (Deepening Shadows @2m22s); Snille Blixt (Shadow Barrage @3m44s) |

### Mechanics & Positioning

- Deepening Shadows is unavoidable raid-wide damage during the 75/50/25% darkness phases — only flag if damage/min exceeds 1.65x top clean kills.
- Shadow Strike must trigger an immediate taunt swap; tanks taking melee hits while armor-shredded is an objective missed swap.
- Avatar of Vengeance takes ~23% of total fight damage in top clean kills; check switch delays and cooldown saving.

| Mechanic | Type | Clean NT/m | Our NT/m | Ratio | Total Dmg | Top Non-Tank Offenders / Pos |
|---|---|---:|---:|---:|---:|---|
| Shadow Pool | AVOIDABLE | 266 | 1,577 | 5.9x | 49,180 | Oldy Jr (19,825), Bauern Milch (15,965), Hailey Lujan (7,725) |
| Shadow Barrage | ELEVATED (4.1x) | 1,386 | 5,726 | 4.1x | 178,520 | 5 clump(s), closest 0.4 yd (2p @225.3s) · Sukuna Sama (31,869), Hailey Lujan (31,743), Snille Blixt (28,080) |
| Shadow Sphere | ELEVATED (2.1x) | 2,761 | 5,688 | 2.1x | 210,322 | 4 clump(s), closest 0.4 yd (2p @261.4s) · Kenpachi Zaaraki (36,142), Oldy Jr (27,988), Bauern Milch (27,404) |
| Fan of Knives | SPREAD / POS | 10,430 | 10,515 | 1.0x | 327,837 | 2 clump(s), closest 7.4 yd (2p @163.8s) · Sukuna Sama (90,148), Mugisan Xii (74,574), Hailey Lujan (62,860) |
| Mark of the Raven | SPREAD / POS | 2,475 | 1,158 | 0.5x | 75,058 | 3 clump(s), closest 1.0 yd (2p @90.5s) · Oldy Jr (19,039), Kenpachi Zaaraki (17,062) |
| Shadow Strike | TANK ONLY | - | 0 | - | 0 | - |

*Normal raid-wide unavoidable (within Top-Clean baseline):* Deepening Shadows (0.7x)

#### Tank Swap & Armor Shred: Shadow Strike

| Tank | Base Armor | Shredded Melee Hits | Shredded Dmg | Min Armor | Fights |
|---|---:|---:|---:|---:|---|
| Arthas Lichtschwur | 7,734 | **2/101** | 5,891 | 1,230 | #87(2x) |
| Green Ka | 10,747 | **4/131** | 13,368 | 1,299 | #87(3x), #99(1x) |

- **Non-tanks hit:** Snille Blixt (1 pulls), Oldy Jr (1 pulls)

### Forensic Death Autopsies

Early wipe-trigger deaths (first 3/pull): **24**/80 — Avoidable: **6** · Healing gap: **7** (4 @0 heal) · Aggro: **0** · Burst: **0** · Overwhelmed: **8** · Close (<=10% HP OK): **14** · Slow w/o HS/pot: **19**

#### Best Pull (#99)

| Pull | Time | Player | Danger | Fatal Chain | Healed | Context | Root Cause |
|---:|---:|---|---:|---|---|---|---|
| #99 | @2m22s | Hailey Lujan (dps) | 2.0s | Shadow Barrage 3,482 + Deepening Shadows 2,257 | **0** | mana: Bauern 59%/Mr 88% | ZERO HEALS, CLOSE (67 OK) |
| #99 | @3m44s | Snille Blixt (dps) | 1.8s | Shadow Barrage 7,045 + Deepening Shadows 1,700 + Shadow Pool 1,545 | 2,325 (Bauern Milch 1,348, Snille Blixt 977) | mana: Bauern 67%/Mr 27% · Healing Potion | LOW HEALS (23%), used Healing Potion |
| #99 | @4m01s | Bauern Milch (healer) | 0.0s | - | **0** | mana: Bauern 100%/Mr 34% | FAST SPIKE |
| #99 | @4m12s | Oldy Jr (dps) | 1.0s | Mark of the Raven 5,748 + Deepening Shadows 3,114 + Shadow Sphere 596 | 2,534 (Mr Loverlover 2,534) | mana: Mr 72% | AVOIDABLE (Mark of the Raven), CLOSE (540 OK) |
| #99 | @4m16s | Green Ka (tank) | 43.9s | Melee 8,835 + Shadow Strike 5,634 + Deepening Shadows 3,129 | 6,780 (Mr Loverlover 6,671, Green Ka 109) | mana: Mr 74% · no HS/pot | OVERWHELMED, CLOSE (829 OK) |
| #99 | @4m25s | Arthas Lichtschwur (tank) | 0.8s | Melee 11,357 + Shadow Sphere 9,799 + Melee 8,707 | 24,112 (Mr Loverlover 15,242, Arthas Lichtschwur 7,595) | mana: Mr 52% | OVERWHELMED, CRUSH x1 |
| #99 | @4m27s | Mugisan Xii (dps) | 54.4s | Fan of Knives 6,254 + Deepening Shadows 3,111 + Shadow Sphere 785 | 4,681 (Mr Loverlover 2,682, Bauern Milch 1,884) | mana: Mr 59% · no HS/pot | AVOIDABLE (Fan of Knives), CLOSE (4 OK) |
| #99 | @4m31s | Sukuna Sama (dps) | 14.1s | Melee 3,288 + Shadow Strike 2,063 + Forceful Kick 1,127 | 571 (Sukuna Sama 571) | mana: Mr 60% · no HS/pot | AVOIDABLE (Shadow Strike, Forceful Kick), NO HS/POT |

#### Other Pulls — Healing-Gap Early Deaths

| Pull | Time | Player | Danger | Fatal Chain | Healed | Context | Tags |
|---:|---:|---|---:|---|---|---|---|
| #86 | @1m00s | Arthas Lichtschwur (tank) | 0.7s | Shadow Strike 7,000 + Shadow Barrage 3,202 + Deepening Shadows 754 | 2,295 (Mr Loverlover 1,590, Bauern Milch 637) | - | LOW HEALS (20%) |
| #84 | @2m27s | Mr Loverlover (healer) | 15.0s | Shadow Barrage 3,492 + Deepening Shadows 2,268 | **0** | no HS/pot | ZERO HEALS, CLOSE (28 OK) |
| #85 | @3m26s | Bauern Milch (healer) | 1.2s | Shadow Barrage 3,604 + Shadow Pool 1,030 + Deepening Shadows 566 | **0** | - | ZERO HEALS, CLOSE (3 OK) |
| #83 | @3m58s | Mr Loverlover (healer) | 1.0s | Shadow Barrage 3,521 + Deepening Shadows 2,688 | 397 (Mr Loverlover 397) | mana: Bauern 87%/Mr 0% | LOW HEALS (6%), CLOSE (70 OK) |
| #98 | @4m27s | Snille Blixt (dps) | 1.0s | Shadow Sphere 5,883 | **0** | Healing Potion | ZERO HEALS, CLOSE (158 OK) |

### Performance (Best Pull #99)

- Kill pace: **278s** vs clean median **288s**.

| Player | Spec | iLvl | vs Top-50 | Boss DPS | Add DPS | Active (Alive) | CPM | Notes |
|---|---|---:|---:|---:|---:|---:|---:|---|
| Kenpachi Zaaraki | Rogue-Subtlety | 60 | 72% T50 | 536 | 10 | 86% (98%) | 28.1 | - |
| Snille Blixt | Shaman-Enhancement | 62 | 67% T50 | 437 | 0 | 78% (92%) | 20.5 | - |
| Hailey Lujan | Hunter-BeastMastery | 61 | 70% T50 | 356 | 14 | 80% (81%) | 29.0 | - |
| Sukuna Sama | Warlock-Affliction | 61 | 49% T50 | 284 | 31 | 84% (86%) | 15.8 | 49% of Top-50 |
| Oldy Jr | Warrior-Fury | 61 | 43% T50 | 257 | 3 | 73% (94%) | 23.5 | 43% of Top-50; idle while alive (77%) |
| Mugisan Xii | Mage-Arcane | 57 | 40% T50 | 199 | 30 | 61% (92%) | 27.9 | 40% of Top-50; idle while alive (66%) |

| Tank | Spec | iLvl | Parse | Best DPS | Avg DPS | Active% |
|---|---|---:|---:|---:|---:|---:|
| Green Ka | Druid-Guardian | 58 | 35% T50 | 110 | 128 | 80% |
| Arthas Lichtschwur | Paladin-Protection | 60 | 38% T50 | 88 | 74 | 53% |

| Healer | Spec | iLvl | vs Top-50 | Best HPS | Avg HPS | OH% | Dispels | Notes |
|---|---|---:|---:|---:|---:|---:|---:|---|
| Mr Loverlover | Druid-Restoration | 61 | 73% T50 | 568 | 596 | 26% | 0 | - |
| Bauern Milch | Priest-Holy | 61 | 58% T50 | 434 | 497 | 23% | 0 | - |

| Raid Debuff | Uptime | Target | Status | Impact |
|---|---:|---:|---|---|
| Sunder / Expose Armor | 90% | 85% | OK | Major armor shred (~2250 armor) for all physical DPS |
| Faerie Fire | 70% | 85% | LOW | Armor shred (-505 armor) for all physical DPS |
| Demo Shout / Roar | 58% | 80% | LOW | Reduces boss melee attack power on tanks |
| Curse of Recklessness | 87% | 80% | OK | Armor shred (-640 armor) for physical DPS (or CoE depending on comp) |
| Curse of the Elements | 0% | 80% | OK | Boosts Fire/Frost/Nature/Arcane caster DPS |
| Judgement of Wisdom | 74% | 80% | LOW | Mana sustain for healers and casters |
| Judgement of the Crusader | 0% | 75% | LOW | Holy damage buff (only expected with Ret/Prot Paladin) |
| Hunter's Mark | 71% | 85% | LOW | Boosts ranged attack power for all Hunters |

### Tank Survivability

| Tank | Spec | Dmg Taken | Heal Recv | Cov% | Mit% | Crits/Crush | Flags |
|---|---|---:|---:|---:|---:|---:|---|
| Green Ka | Druid-Guardian | 819,096 | 717,805 | 87.6% | 24.4% | 0/1 | ARMOR SHRED (4 melee hits <= 4,836 armor) |
| Arthas Lichtschwur | Paladin-Protection | 530,041 | 463,512 | 87.4% | 49.2% | 0/3 | ARMOR SHRED (2 melee hits <= 3,480 armor) |

### Healer Profile

| Healer | Spec | Best HPS | Avg HPS | OH% | Tank% | CPM | Dispels (Schools) | Triage | Mana (Min/Med) |
|---|---|---:|---:|---:|---:|---:|---|---|---|
| Mr Loverlover | Druid-Restoration | 568 | 596 | 25.8% | 56% | 17.1 | 0 (Cur/Poi) | 12x (44,147) | 21%/70% |
| Bauern Milch | Priest-Holy | 434 | 497 | 23.1% | 48% | 17.0 | 0 (Mag/Dis) | 11x (31,390) | 45%/76% |

## Farm Bosses Summary

| Boss | Dur | Top 3 DPS (Parse%) | Healers (HPS) | Deaths |
|---|---:|---|---|---:|
| Chillhowl | 2m20s | Kenpachi Zaaraki 840 (83%), Snille Blixt 764 (94%), Hailey Lujan 680 (88%) | Mr Loverlover 658, Bauern Milch 530 | 0 |
| Elder Tangleclaw | 3m24s | Snille Blixt 794 (90%), Hailey Lujan 753 (98%), Kenpachi Zaaraki 697 (88%) | Mr Loverlover 497, Bauern Milch 381 | 0 |
| Khalith the Dreadspinner | 3m17s | Kenpachi Zaaraki 830 (87%), Snille Blixt 711 (87%), Hailey Lujan 648 (90%) | Bauern Milch 613, Mr Loverlover 494 | 0 |
| Well of Sorrow | 3m01s | Kenpachi Zaaraki 1410 (97%), Hailey Lujan 854 (85%), Oldy Jr 778 (61%) | Bauern Milch 1208, Mr Loverlover 799 | 0 |
| Ravus and Darlissa | 3m09s | Sukuna Sama 571 (63%), Kenpachi Zaaraki 538 (52%), Hailey Lujan 525 (83%) | Mr Loverlover 754, Bauern Milch 508 | 1 |

## Master Raid Readiness Matrix

| Player | Spec | iLvl | Ench | Flask/Elix | Food | Oil/Stone | Pots/HS | Active | Early D | Avoid/Pull |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Arthas Lichtschwur | Paladin-Protection | 59 | 6/6 | 77% | 73%! | 75% | 4 | 66% | 4 | - |
| Bauern Milch | Priest-Holy | 60 | 6/6 | 97% | 74% | 31% | 14 | 91% | 4 | - |
| Green Ka | Druid-Guardian | 58 | 6/6 | 97% | 95% | 62% | 4 | 86% | 3 | - |
| Hailey Lujan | Hunter-BeastMastery | 61 | 5/6 | 90% | 100% | 100% | 40 | 85% (87%) | 5 | - |
| Kenpachi Zaaraki | Rogue-Subtlety | 60 | 6/6 | 98% | 100% | 100% | 53 | 89% (98%) | 1 | - |
| Mr Loverlover | Druid-Restoration | 61 | 6/6 | 91% | 96% | 88% | 18 | 94% | 4 | - |
| Mugisan Xii | Mage-Arcane | 57 | 1/6 | 75% | 100% | 94% | 15 | 70% (95%) | 1 | - |
| Oldy Jr | Warrior-Fury | 61 | 6/6 | 96% | 100% | 94% | 2 | 82% (96%) | 2 | - |
| Snille Blixt | Shaman-Enhancement | 62 | 6/6 | 100% | 100% | 75% | 31 | 83% (87%) | 4 | - |
| Sukuna Sama | Warlock-Affliction | 61 | 4/6 | 100% | 100% | 100% | 21 | 89% (91%) | 2 | - |

## Gear & Enchant Exceptions

Showing **6/10** players with missing standard enchants (Chest/Wrist/Hands/Feet/Back/MH) or weak/green non-BiS slots (**4** clean). Known low-ilvl BiS/Top-Forever items are excluded.

| Player | Spec | iLvl | Std Ench | Rep Missing | Weak/Green Slots | Pre-BiS / Top Match |
|---|---|---:|---:|---|---|---:|
| Mugisan Xii | Mage-Arcane | 57/62 | 1/6 (Chest, Feet, Wrist, Hands, Main Hand) | Head, Shoulder, Legs | Neck: Arcane Crystal Pendant (ilvl 52 < 55), Finger 2: Philanthropist's Ring (ilvl 35 < 55), Back: Runecloth Cloak (Uncommon (Green)) | 0/17 (0%) |
| Arthas Lichtschwur | Paladin-Protection | 59/63 | 6/6 | Head, Shoulder, Legs | Finger 2: Archaedic Stone (ilvl 47 < 55), Main Hand: Battlefell Sabre (Uncommon (Green)) | 7/17 (41%) |
| Sukuna Sama | Warlock-Affliction | 61/64 | 4/6 (Feet, Back) | Head, Shoulder, Legs | - | 4/17 (24%) |
| Kenpachi Zaaraki | Rogue-Subtlety | 60/62 | 6/6 | Head, Shoulder, Legs | Head: Ebon Mask (ilvl 52 < 55) | 7/17 (41%) |
| Green Ka | Druid-Guardian | 58/62 | 6/6 | Head, Shoulder | Shoulder: Adventurer's Shoulders (Uncommon (Green)) | 3/16 (19%) |
| Hailey Lujan | Hunter-BeastMastery | 61/63 | 5/6 (Chest) | Shoulder | - | 10/16 (62%) |

## 8. Raid Buffs, Cooldowns & Raid MVPs

### Raid Buff Coverage (Boss Pulls)

| Raid Buff | Coverage | Eligible | Missing (0 logged) | Low Combat Uptime (<65%) |
|---|---:|---:|---|---|
| Arcane Intellect | 7/7 (100%) | 7 | - | - |
| Divine Spirit | 7/7 (100%) | 7 | - | - |
| Blessing of Kings | 5/10 (50%) | 10 | Bauern Milch, Mr Loverlover, Mugisan Xii, Oldy Jr, Snille Blixt | - |
| Battle Shout | 0% avg uptime | 5 | Arthas Lichtschwur, Green Ka, Kenpachi Zaaraki, Oldy Jr, Snille Blixt | - |
| Shadow Protection | 10/10 (100%) | 10 | - | - |

### Major Cooldowns, Battle Rezzes & Defensives

| Cooldown | Category | Total Casts | Used By | Unused By (Eligible) |
|---|---|---:|---|---|
| Rebirth | battle_rez | 6 | Green Ka (3), Mr Loverlover (3) | - |
| Soulstone Resurrection | battle_rez | 5 | pre-pull buff: on Bauern Milch (5) | - |
| Innervate | mana_utility | 13 | Mr Loverlover (11), Green Ka (2) | - |
| Evocation | mana_utility | 5 | Mugisan Xii (5) | - |
| Nature's Swiftness | healer_cd | 10 | Mr Loverlover (10) | - |
| Barkskin | defensive | 13 | Green Ka (10), Mr Loverlover (3) | - |
| Frenzied Regeneration | tank_defensive | 8 | Green Ka (8) | - |
| Lay on Hands | raid_defensive | 3 | Arthas Lichtschwur (3) | - |
| Blessing of Protection | raid_defensive | 0 | **NONE** | Arthas Lichtschwur |
| Divine Shield | defensive | 2 | Arthas Lichtschwur (2) | - |
| Ice Block | defensive | 0 | **NONE** | Mugisan Xii |
| Evasion | defensive | 6 | Kenpachi Zaaraki (6) | - |
| Vanish | defensive | 27 | Kenpachi Zaaraki (27) | - |
| Death Wish | dps_cd | 9 | Oldy Jr (9) | - |
| Recklessness | dps_cd | 3 | Oldy Jr (3) | - |
| Rapid Fire | dps_cd | 25 | Hailey Lujan (25) | - |
| Bestial Wrath | dps_cd | 30 | Hailey Lujan (30) | - |
| Arcane Power | dps_cd | 20 | Mugisan Xii (20) | - |

**High-Impact Cooldowns Left Unused:**
- **Blessing of Protection** (raid_defensive): 0 casts by Arthas Lichtschwur
- **Ice Block** (defensive): 0 casts by Mugisan Xii

### Raid MVPs & Shoutouts

- **Cleanest Mechanics:** **Kenpachi Zaaraki** — 0 avoidable dmg across 16 pulls, 1 early deaths
- **Top Boss DPS (Best Pull):** **Kenpachi Zaaraki** — 840 DPS (Rogue-Subtlety)
- **Triage & Healing MVP:** **Mr Loverlover** — 593 avg HPS, 14x heals on dying teammates (46,490)
- **Preparedness / Consumes MVP:** **Kenpachi Zaaraki** — score 100/100, 53 combat consumes used
- **Dispel Workhorse:** **Mr Loverlover** — 40 dispels (Druid-Restoration)

**Top 5 Overall Reliability (Survival + Clean Mechanics + Consumes + Output):** **Kenpachi Zaaraki** (91/100), **Mugisan Xii** (84/100), **Oldy Jr** (76/100), **Sukuna Sama** (75/100), **Green Ka** (65/100)


## Player Action Table

| Player | Role | Verified Gap | #1 Fix Next Raid |
|---|---|---|---|
| Arthas Lichtschwur | Paladin-Protection | 2 shredded tank melee hits; 4 early deaths | Taunt-swap immediately on shred |
| Bauern Milch | Priest-Holy | Shadow Sphere (27,404 dmg); 4 early deaths | Avoid/spread for Shadow Sphere |
| Green Ka | Druid-Guardian | 4 shredded tank melee hits; 3 early deaths | Taunt-swap immediately on shred |
| Hailey Lujan | Hunter-BeastMastery | Fan of Knives (62,860 dmg); 5 early deaths | Avoid/spread for Fan of Knives |
| Kenpachi Zaaraki | Rogue-Subtlety | Shadow Sphere (36,142 dmg) | Avoid/spread for Shadow Sphere |
| Mr Loverlover | Druid-Restoration | Arcane Cascade (12,374 dmg); 3 early deaths | Avoid/spread for Arcane Cascade |
| Mugisan Xii | Mage-Arcane | Fan of Knives (74,574 dmg); 1/6 std enchants | Avoid/spread for Fan of Knives |
| Oldy Jr | Warrior-Fury | Shadow Sphere (27,988 dmg); 2 early deaths | Avoid/spread for Shadow Sphere |
| Snille Blixt | Shaman-Enhancement | Shadow Barrage (28,080 dmg); 2 early deaths | Avoid/spread for Shadow Barrage |
| Sukuna Sama | Warlock-Affliction | Fan of Knives (90,148 dmg); 2 early deaths | Avoid/spread for Fan of Knives |