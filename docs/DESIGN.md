# DESIGN.md — rank-one-logs UI & Layout Rules

Canonical design guide for the static GitHub Pages site (`site/`, `scripts/build_site.py`, `scripts/site_player_pages.py`, `scripts/site_boss_pages.py`). Read this **before** building or changing cards, tables, banners, navigation, or styling so pages stay compact and scannable on the first pass instead of needing cleanup in review.

`rank-one-ui-review` audits rendered pages directly against this document.

---

## 1. Signal Over Noise (Anti-Slop)

- **No filler prose or fluff.** Skip generic advice, AI-sounding summaries, and decorative text that adds vertical height without helping a raider or officer make a decision.
- **No redundant numbers or micro-subtitles:**
  - Do not repeat a visual bar threshold as grey `/target%` text next to the percentage — put a crisp tick on the progress bar and `title="Target: X%"` on the non-link metric span.
  - Do not clutter cast-count cells with grey per-pull sub-numbers (e.g., `5.5/p`) or aggregate totals lines (e.g., `Boss 163 (6.5/p) Trash 19 (0.5/p)`) when the raw integer counts already tell the story.
  - Do not repeat raid metadata as card/panel subtitles (e.g., `25 boss pulls · 39 trash pulls`) when hero chips already show it.
  - Do not invent placeholder tiles when a conditional metric does not apply — e.g., on full clears, drop **Progression Focus** cleanly with `.tiles-3` instead of adding a filler **Fastest Kill** tile.
- **No format sprawl.** Reuse existing dark panel/card/pill patterns instead of inventing new card styles or badge shapes for small metrics.
- **No notes in empty cells.** Intentionally empty cells stay blank (`<td></td>`, no dash, no helper text).
- **Important facts first.** Surface concrete WoW-specific signals (boss, spell, slot, item, count, %) above the fold; tuck deep forensics into collapsed `<details class="report-section">`.

---

## 2. Card Geometry & Row Separation

- **Never mix tall cards and short cards in the same CSS Grid row.** A card with a breakdown table beside a header+bar card stretches the short card into an empty dark box.
- **Separate detailed cards from compact cards into stacked rows:**
  - Top row (`.debuff-grid-detailed`): cards that carry an applicator/breakdown table or active issues.
  - Bottom row (`.debuff-grid-compact`): uniform single-height cards with icon + name + `%` + progress bar only.
- **Exception-only breakdowns:** For routine debuffs (*Demo Shout / Roar*, *Thunder Clap / Thunderfury*, *Warlock Curses*), only render the applicator table when uptime is below target. Once a debuff meets its target, omit its caster table so it naturally moves into the compact bottom row.

---

## 3. Database vs. UI Curation & Role/Peer Fairness

- **Store broadly, display selectively.** Keep comprehensive data in `data/raids.sqlite` for `barf-bot` and ad-hoc SQL, but curate top-of-report cards to only the high-signal items raid leaders actually triage every night.
  - Currently hidden from the Raid Debuffs card grid (still stored in SQLite): *Insect Swarm*, *Judgement of Light*, *Judgement of the Crusader*, *Gift of Arthas*, *Hunter's Mark*, *Fire Vulnerability*.
- **Comp-aware omission:** Do not display class-gated debuffs when the class is absent (e.g., 0 Warlocks → no Warlock curses). For single-Warlock / single-Paladin comps, drop unused siblings and do not falsely flag an occasionally swapped secondary curse as `LOW`.
- **Role-aware filtering:** Exclude healer / `Druid-Restoration` Druids from *Faerie Fire* applicators whenever any non-healer Druid is present in the raid.
- **Peer-fair discrepancy flagging (Sunder / Expose Armor):**
  - Exclude a clear **Main Tank** (`role=tank`, top Warrior by boss sunders, `>= 50` casts and `>= 1.8x` #2) from DPS/off-tank peer comparison and tag them with a muted `MT` badge.
  - Flag remaining Warriors against the peer leader separately for **Boss** and **Trash**:
    - **Amber** (`.debuff-cast-warn`): `>= 22%` fewer casts than peer leader.
    - **Red** (`.debuff-cast-bad`): `0` casts or `>= 50%` fewer casts than peer leader.
    - Put the exact `%` delta vs. peer leader in a hover `title=` on the metric span.
- **Independent Readiness thresholds:** On the Raid Summary **Readiness** chip strip, color `Ench` and consumes avg independently:
  - `Ench`: red (`.summary-chip-bad`) if `< 90%` of raiders have full standard enchants, green otherwise.
  - Consumes avg: red (`.summary-chip-bad`) if `< 80%`, green otherwise.
  - Tile top border turns red (`.tone-bad`) whenever either check fails.

---

## 4. Official WoW Icon-First Visual Language & Wowhead Links

- **Official WoW icons everywhere** (`IconCatalog`, WCL `assets.rpglogs.com/img/warcraft/abilities/<icon>.jpg`) for items, consumes, specs, roles, classes, and spells so raiders scan instantly instead of reading walls of text.
- **Spec icons on player chips:** Player chips default to official WoW **spec icons** (with `"<Spec> <Class>"` hover tooltips, falling back to class → role icon), omit the duplicate spec icon in an adjacent `Spec` column (`show_icon=False`), and reserve Tank/Healer/DPS role icons for abstract role indicators (Guild Roster role counts, role filter pills, and the Player Career hero Role chip).
- **Wowhead Forever links:** Link items (`https://www.wowhead.com/forever/item=<id>`) and spells (`https://www.wowhead.com/forever/spell=<id>`) with `target="_blank" rel="noopener noreferrer"` and official Wowhead `power.js` hover tooltips.
- **No competing `title=` on Wowhead links.** Omit native `title=` attributes on Wowhead `<a>` links and their child `<img>` tags so tooltips never overlap. Native `title=` is fine on non-Wowhead metric spans (e.g., uptime target, Sunder delta, `MT` tag).

---

## 5. Visual System & Desktop-First Layout

- **Palette & surfaces:** Dark panel `#141a27`, dark card `#171e2d`, thin top accent borders for tone (`--kill` / `--warn` / `--wipe`).
- **Numbers:** Right-aligned with `font-variant-numeric: tabular-nums` for vertical comparison.
- **Icon craft:** Square aspect ratio, crisp scaling, consistent inline alignment, zero broken thumbnails.
- **Desktop-first target:** Primary target is desktop (`1280px–1440px+`), staying clean down to narrow/half-screen desktop windows (`~980px`, e.g. side-by-side with WoW or Discord) via `<=1239px` / `<=980px` / `<=820px` breakpoints. Zero horizontal overflow at desktop (`1440px`).
- **Mobile out of scope:** Phone viewports (`390×844` / `<=720px`) are intentionally not a target — do not add `<=720px` media queries, `mobile-cards` table transforms, `data-label` cell attributes, or touch swipe badges, and never trade away desktop density/columns for phones.

---

## 6. Intentional Site Conventions (Do NOT Flag in Reviews)

- **All `<details class="report-section">` are collapsed by default** on initial load of Player Career and Raid Report pages. Evaluate collapsed overview and expanded captures separately.
- **Flask Cheap/Budget cell is intentionally empty** (`<td></td>`, no note, no dash, no "skip on farm").
- **No `Delta vs. Last Raid` banner card** on raid reports (comparisons live in the Scorecard and the header `Prev:` chip).
- **No `Fastest Kill` tile** on full-clear raid reports (the summary strip collapses cleanly to `.tiles-3`).
- **Curated debuff card panel only** — omitted niche debuffs intentionally remain in `data/raids.sqlite` for `barf-bot`.
- **Native `title=` intentionally omitted** on Wowhead Forever `<a>` links and their child icons.
- **Desktop-first / no phone layout target** — mobile (`390×844` / `<=720px`) layout, phone wrapping, and touch tap targets are intentionally out of scope.
