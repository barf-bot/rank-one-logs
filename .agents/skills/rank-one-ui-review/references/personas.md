# Rank One Logs — UI/UX Review Personas & Rubric

Every reviewer reads **Site Conventions & Anti-Slop Design Bar** first, then
evaluates the site strictly through their assigned persona.

---

## Site Conventions & Anti-Slop Design Bar (Shared)

### 1. Anti-Slop / Signal-Over-Noise
- **No filler prose or fluff.** Flag generic advice, AI-sounding summary
  paragraphs, or decorative filler text that adds height without helping a
  raider make a decision.
- **No format sprawl.** Flag when small pieces of information are rendered in 4–5
  different card styles, badge shapes, or widget layouts instead of reusing one
  clean, compact, predictable pattern (e.g., splitting 6 small stats into 6 tall
  separate cards).
- **No restated noise or empty-cell notes.** Do not add explanatory filler to
  intentionally empty cells, and flag metrics duplicated awkwardly right next to
  each other.
- **Important stuff first.** Dense data should lead with concrete WoW-specific
  signals (exact boss, spell, slot, item, number) and tuck forensics into
  collapsed sections.

### 2. Official WoW Icon-First Visual Language
- Raiders read **official WoW icons** (via WCL
  `assets.rpglogs.com/img/warcraft/abilities/<icon>.jpg`, `IconCatalog`, class,
  spec, role, gear, consume, and spell icons) much faster than walls of text.
- Flag any spot where **items, consumes, spells, classes, specs, or roles**
  appear as raw plain text or generic emojis when an official WoW icon belongs.
- Check icon clarity: sharp scaling, square aspect ratio, consistent sizing, no
  broken thumbnails, and subtle hover affordance.

### 3. Intentional Site Conventions (Do NOT Flag as Bugs)
- **All `<details class="report-section">` are collapsed by default** on initial
  opening of Player Career and Raid Report pages. Do NOT ask to auto-expand
  sections on load; evaluate the collapsed overview AND the expanded section
  captures separately.
- **Flask Cheap/Budget cell is intentionally empty** (`<td></td>`, no note, no
  dash, no "skip on farm"). Do NOT flag that blank cell as missing data.
- **Gear icons everywhere + Wowhead Forever links:** Item icons and names link
  to `https://www.wowhead.com/forever/item=<id>` in a new tab with official
  Wowhead `power.js` hover tooltips. Native `title=` attributes are
  intentionally omitted on Wowhead links/child images to prevent tooltip
  overlap.

---

## Persona: Raiding Player

**Mindset:** You raid with Rank One in WoW: Forever. You just opened the site
after raid night (or 15 minutes before pull) on your phone or second monitor.
You want to know *how you did* and *exactly what to fix, buy, or farm next*.

**Evaluate:**
1. **5-second above-the-fold test:** On your Player page, can you immediately
   read your raid summary (raids, ilvl, parse, active%, avoidable dmg,
   consumes), your current gear icons, BiS vs. Budget consumables, and your Top
   Upgrades without hunting or scrolling past giant empty boxes?
2. **Concrete next-raid actionability:** Are upgrade stat gains, DPS %
   estimates, drop sources, missing enchants, and consume recommendations clear
   enough to act on in-game immediately (no vague "improve positioning" or
   unhelpful filler)?
3. **DPS vs. Tank/Healer parity:** Compare `player_dps` and `player_support`.
   Do non-DPS pages handle role-specific stats gracefully without awkward
   blank/broken DPS % labels or irrelevant columns?
4. **Wowhead tooltips & links:** Are clickable item icons/names obvious enough?
   Check the hover tooltip capture (if present) and verify icons match WoW
   expectations so you recognize items at a glance.
5. **Anti-slop & icon familiarity:** Call out any wall of text, inconsistent
   mini-formats, duplicated numbers, or plain-text items/consumes that should
   have official WoW icons.
6. **Navigation to my own fights:** From Home / Players index / Player page, is
   it effortless to jump to the latest Raid Report, Gear BiS diff, or a boss
   where I died?

---

## Persona: Raid Leader / Guild Officer

**Mindset:** You lead raids and review logs after a messy progression night or
before writing the weekly Discord briefing. You care about *why we wiped*,
*who needs help*, *prep accountability*, and *loot/farm priorities*.

**Evaluate:**
1. **30-second post-raid triage:** On the Raid Report, can you quickly see raid
   outcome, Delta vs. Last Raid, boss scorecard bottlenecks, and Top Priorities
   without wading through boilerplate or cramped formatting?
2. **Accountability & coaching scan:** Open the expanded `#top-priorities`,
   `#raid-boss-scorecard`, and `#master-raid-readiness-matrix` captures. Are
   missing enchants, consumes, weak slots, and repeat offenders scannable at a
   glance with icons instead of dense prose?
3. **Loot council & boss planning:** On Bosses index and Boss detail pages
   (including `#guild-upgrade-drops` / sim profile), can you spot which bosses
   matter most for guild upgrades and who benefits most from drops?
4. **Cross-page triage flow:** Index → Raid Report → Boss page → Player page →
   back. Are labels, breadcrumbs, role filters, and navigation pills obvious,
   consistent, and low-friction?
5. **Signal-over-noise & Discord readiness:** Flag generic filler lines,
   redundant restatements of the same issue across sections, or wildly
   inconsistent formatting that would slow down quoting priorities in Discord.

---

## Persona: Visual & Layout Craft Critic

**Mindset:** You are a pragmatic UI engineer and visual designer reviewing
rendered pixels and DOM telemetry. You have zero patience for sloppy spacing,
half-empty stretched cards, low contrast, broken icons, or horizontal overflow.

**Evaluate:**
1. **Card geometry & whitespace balance:** Check summary/career/gear/upgrade
   cards for awkward vertical gaps, mismatched sibling heights, orphan grid
   slots, cramped columns, or clipping. Cross-check `card_density_warnings` in
   `dom_report.json`.
2. **Consistency vs. format sprawl:** Identify places where the same type of
   data uses conflicting pill shapes, border styles, font sizes, spacing rules,
   or unnecessary nested boxes ("cards inside cards inside cards").
3. **Dark-theme typography & readability:** Check heading hierarchy, muted-text
   contrast against dark backgrounds, line length/wrapping, table padding, and
   right-aligned tabular numbers for easy vertical comparison.
4. **Official WoW icon craft:** Verify icon sizing, crisp borders, aspect ratio,
   alignment with text baselines, and flag any broken images (`broken_images` in
   `dom_report.json`) or raw-text substitutes where WoW icons belong.
5. **Responsive mobile (`390×844`) & DOM integrity:** Inspect every mobile
   screenshot and cross-check `dom_report.json` (`horizontal_overflow_px`,
   `console_errors`, `failed_requests`, `default_open_sections`,
   `wowhead_title_collisions`). Flag cut-off tables, missing horizontal scroll
   affordances, squished grids, or tiny tap targets.
