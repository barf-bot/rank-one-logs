/* Rank One Raid Reports — lightweight progressive enhancement */
(function () {
  "use strict";

  const STORAGE_PLAYER_KEY = "rankOneHighlightPlayer";

  function openWithAncestors(el) {
    let node = el;
    while (node && node !== document.body) {
      if (node.tagName === "DETAILS") {
        node.open = true;
      }
      node = node.parentElement;
    }
  }

  function collapseAllDetails() {
    document.querySelectorAll("main details").forEach((d) => {
      d.open = false;
    });
  }

  function clearBossRowFocus() {
    document.querySelectorAll("tr.boss-focus-row").forEach((tr) => {
      tr.classList.remove("boss-focus-row");
    });
  }

  function jumpToId(id, updateHash, options) {
    if (!id) return;
    const target = document.getElementById(id);
    if (!target) return;
    const opts = options || {};
    if (opts.collapseOthers) {
      collapseAllDetails();
    }
    openWithAncestors(target);
    clearBossRowFocus();
    if (target.tagName === "TR") {
      target.classList.add("boss-focus-row");
    }
    if (updateHash && window.history && window.history.replaceState) {
      window.history.replaceState(null, "", "#" + id);
    }
    const scrollTarget =
      target.tagName === "TR" ? target.closest("details.report-section") || target : target;
    const behavior = opts.smooth === false ? "auto" : "smooth";
    scrollTarget.scrollIntoView({ behavior, block: "start" });
    if (opts.smooth === false && typeof window.requestAnimationFrame === "function") {
      window.requestAnimationFrame(() => {
        scrollTarget.scrollIntoView({ behavior: "auto", block: "start" });
      });
    }
  }

  // Expand / Collapse / Reset toolbar controls
  function initReportControls() {
    const expandBtn = document.getElementById("btn-expand-all");
    const collapseBtn = document.getElementById("btn-collapse-all");
    const resetBtn = document.getElementById("btn-reset-default");

    if (expandBtn) {
      expandBtn.addEventListener("click", () => {
        document.querySelectorAll("main details").forEach((d) => { d.open = true; });
      });
    }
    if (collapseBtn) {
      collapseBtn.addEventListener("click", () => {
        collapseAllDetails();
      });
    }
    if (resetBtn) {
      resetBtn.addEventListener("click", () => {
        clearBossRowFocus();
        document.querySelectorAll("main details").forEach((d) => {
          d.open = d.dataset.defaultOpen === "true";
        });
      });
    }

    // Scorecard boss jump links
    document.querySelectorAll("a.boss-jump[data-jump-target]").forEach((link) => {
      link.addEventListener("click", (ev) => {
        ev.preventDefault();
        jumpToId(link.dataset.jumpTarget, true, { collapseOthers: false, smooth: true });
      });
    });

    // Deep-link hash support on load & hashchange (focus target exclusively)
    if (window.location.hash && window.location.hash.length > 1) {
      jumpToId(decodeURIComponent(window.location.hash.slice(1)), false, {
        collapseOthers: true,
        smooth: false,
      });
    }
    window.addEventListener("hashchange", () => {
      if (window.location.hash && window.location.hash.length > 1) {
        jumpToId(decodeURIComponent(window.location.hash.slice(1)), false, {
          collapseOthers: true,
          smooth: true,
        });
      }
    });
  }

  // Local timezone formatting for raid timeline start/end times
  function initLocalTimes() {
    document.querySelectorAll("time[data-epoch-ms]").forEach((el) => {
      const ms = Number(el.dataset.epochMs);
      if (!Number.isFinite(ms) || ms <= 0) return;
      const d = new Date(ms);
      el.textContent = d.toLocaleTimeString([], {
        hour: "2-digit",
        minute: "2-digit",
        hour12: false,
      });
      el.title = d.toLocaleString();
    });
  }

  // Hide broken WoW icons cleanly without inline handlers
  function initIconFallback() {
    document.addEventListener(
      "error",
      (ev) => {
        const tgt = ev.target;
        if (tgt && tgt.tagName === "IMG" && tgt.classList && tgt.classList.contains("wow-icon")) {
          tgt.style.display = "none";
        }
      },
      true
    );
  }

  // Player highlighter + optional Filter-Only mode (persisted across reports via localStorage)
  let currentHighlightPlayer = "";
  let activeSpecFilter = "";
  let filterOnlyMode = false;
  const STORAGE_FILTER_KEY = "rankOneFilterOnly";

  function clearSpecFilterUI() {
    activeSpecFilter = "";
    const bar = document.getElementById("spec-filter-bar");
    if (bar) {
      bar.classList.remove("has-active");
      bar.querySelectorAll(".spec-filter-btn").forEach((b) => {
        b.classList.remove("is-active");
        b.setAttribute("aria-pressed", "false");
      });
    }
    document.querySelectorAll(".player-name.is-spec-highlighted").forEach((sp) => {
      sp.classList.remove("is-spec-highlighted");
    });
    document.querySelectorAll("tr.spec-highlight").forEach((tr) => tr.classList.remove("spec-highlight"));
    document.querySelectorAll(".filterable-card.spec-highlight").forEach((c) => c.classList.remove("spec-highlight"));
    document.querySelectorAll("details.has-spec-match").forEach((d) => d.classList.remove("has-spec-match"));
  }

  function applySpecFilter(spec) {
    if (!spec) {
      clearSpecFilterUI();
      document.querySelectorAll("tr.is-filtered-out").forEach((tr) => tr.classList.remove("is-filtered-out"));
      document.querySelectorAll(".filterable-card.is-filtered-out").forEach((c) => c.classList.remove("is-filtered-out"));
      document.querySelectorAll("details.is-filtered-out").forEach((d) => d.classList.remove("is-filtered-out"));
      document.body.classList.remove("is-player-filtered");
      updatePlayerFocusUI(currentHighlightPlayer);
      return;
    }

    // Clear single-player highlight cleanly when filtering by spec
    if (currentHighlightPlayer) {
      currentHighlightPlayer = "";
      const select = document.getElementById("player-select");
      if (select) select.value = "";
      document.querySelectorAll("tr.player-highlight").forEach((tr) => tr.classList.remove("player-highlight"));
      document.querySelectorAll(".player-name.is-highlighted").forEach((sp) => sp.classList.remove("is-highlighted"));
      document.querySelectorAll("details.has-player-match").forEach((d) => d.classList.remove("has-player-match"));
      document.querySelectorAll(".filterable-card.player-highlight, .debuff-card.player-highlight").forEach((c) => c.classList.remove("player-highlight"));
    }

    clearSpecFilterUI();
    document.querySelectorAll("tr.is-filtered-out").forEach((tr) => tr.classList.remove("is-filtered-out"));
    document.querySelectorAll(".filterable-card.is-filtered-out, .debuff-card.is-filtered-out").forEach((c) => c.classList.remove("is-filtered-out"));
    document.querySelectorAll("details.is-filtered-out").forEach((d) => d.classList.remove("is-filtered-out"));

    activeSpecFilter = spec;
    const bar = document.getElementById("spec-filter-bar");
    let specLabel = spec;
    if (bar) {
      bar.classList.add("has-active");
      bar.querySelectorAll(".spec-filter-btn").forEach((b) => {
        const match = b.dataset.specFilter === spec;
        b.classList.toggle("is-active", match);
        b.setAttribute("aria-pressed", match ? "true" : "false");
        if (match && b.dataset.specLabel) specLabel = b.dataset.specLabel;
      });
    }

    const token = "|" + spec + "|";
    let matches = 0;
    document.querySelectorAll("tr[data-specs]").forEach((tr) => {
      if (tr.dataset.specs.includes(token)) {
        tr.classList.add("spec-highlight");
        matches += 1;
      } else {
        tr.classList.add("is-filtered-out");
      }
    });
    document.querySelectorAll(".filterable-card[data-specs]").forEach((c) => {
      if (c.dataset.specs.includes(token)) {
        c.classList.add("spec-highlight");
        matches += 1;
      } else {
        c.classList.add("is-filtered-out");
      }
    });
    document.querySelectorAll(".player-name[data-spec]").forEach((sp) => {
      if (sp.dataset.spec === spec) {
        sp.classList.add("is-spec-highlighted");
      }
    });
    document.querySelectorAll("details[data-specs]").forEach((d) => {
      if (d.dataset.specs.includes(token)) {
        d.classList.add("has-spec-match");
      }
    });

    const filterBtn = document.getElementById("btn-filter-player");
    const focusBar = document.getElementById("player-focus-bar");
    if (filterBtn) filterBtn.hidden = true;
    if (focusBar) {
      focusBar.textContent = "";
      const left = document.createElement("div");
      left.className = "player-focus-info";
      const lbl = document.createElement("span");
      lbl.className = "muted";
      lbl.textContent = "Filtered by spec:";
      left.appendChild(lbl);
      const nm = document.createElement("strong");
      nm.textContent = specLabel;
      left.appendChild(nm);
      const stats = document.createElement("span");
      stats.className = "meta-chip";
      stats.textContent = `${matches} ${matches === 1 ? "match" : "matches"}`;
      left.appendChild(stats);
      const right = document.createElement("div");
      right.className = "player-focus-actions";
      const clearBtn = document.createElement("button");
      clearBtn.type = "button";
      clearBtn.className = "btn btn-sm";
      clearBtn.textContent = "Clear";
      clearBtn.addEventListener("click", () => applySpecFilter(""));
      right.appendChild(clearBtn);
      focusBar.appendChild(left);
      focusBar.appendChild(right);
      focusBar.hidden = false;
    }
    document.body.classList.add("is-player-filtered");
  }

  function initSpecFilter() {
    const bar = document.getElementById("spec-filter-bar");
    if (!bar) return;
    bar.querySelectorAll(".spec-filter-btn[data-spec-filter]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const sp = btn.dataset.specFilter || "";
        applySpecFilter(activeSpecFilter === sp ? "" : sp);
      });
    });
  }

  function initBossCardDrawers() {
    const cards = Array.from(document.querySelectorAll(".boss-card[data-boss-toggle]"));
    const drawers = Array.from(document.querySelectorAll("details.boss-drawer[data-boss-drawer]"));
    if (!cards.length || !drawers.length) return;

    const cardBySlug = new Map();
    cards.forEach((c) => cardBySlug.set(c.dataset.bossToggle, c));

    function syncCard(slug, isOpen) {
      const card = cardBySlug.get(slug);
      if (!card) return;
      card.classList.toggle("is-expanded", isOpen);
      card.setAttribute("aria-expanded", isOpen ? "true" : "false");
    }

    drawers.forEach((d) => {
      syncCard(d.dataset.bossDrawer, d.open);
      d.addEventListener("toggle", () => {
        syncCard(d.dataset.bossDrawer, d.open);
      });
    });

    function toggleSlug(slug, keepOthers) {
      const target = document.getElementById(slug);
      if (!target || target.tagName !== "DETAILS") return;
      const willOpen = !target.open;
      if (willOpen && !keepOthers) {
        drawers.forEach((d) => {
          if (d !== target && d.open) d.open = false;
        });
      }
      target.open = willOpen;
      if (willOpen) {
        target.scrollIntoView({ behavior: "smooth", block: "nearest" });
      }
    }

    cards.forEach((card) => {
      card.addEventListener("click", (ev) => {
        if (ev.target.closest("a, button, summary, details")) return;
        toggleSlug(card.dataset.bossToggle, ev.shiftKey);
      });
      card.addEventListener("keydown", (ev) => {
        if (ev.target !== card) return;
        if (ev.key === "Enter" || ev.key === " ") {
          ev.preventDefault();
          toggleSlug(card.dataset.bossToggle, ev.shiftKey);
        }
      });
    });
  }

  function updatePlayerFocusUI(name) {
    const select = document.getElementById("player-select");
    const filterBtn = document.getElementById("btn-filter-player");
    const focusBar = document.getElementById("player-focus-bar");
    if (!filterBtn || !focusBar) return;

    if (!name) {
      filterBtn.hidden = true;
      filterBtn.setAttribute("aria-pressed", "false");
      filterBtn.classList.remove("btn-gold");
      focusBar.hidden = true;
      focusBar.textContent = "";
      return;
    }

    filterBtn.hidden = false;
    filterBtn.setAttribute("aria-pressed", filterOnlyMode ? "true" : "false");
    filterBtn.classList.toggle("btn-gold", filterOnlyMode);

    const opt = select ? Array.from(select.options).find((o) => o.value === name) : null;
    const cls = opt ? opt.dataset.cls || "" : "";
    const href = opt ? opt.dataset.href || "" : "";
    const itemMatches = document.querySelectorAll("tr.player-highlight, .filterable-card.player-highlight").length;
    const secMatches = document.querySelectorAll("details.has-player-match").length;

    focusBar.textContent = "";
    const left = document.createElement("div");
    left.className = "player-focus-info";

    const lbl = document.createElement("span");
    lbl.className = "muted";
    lbl.textContent = filterOnlyMode ? "Filtered to:" : "Highlighting:";
    left.appendChild(lbl);

    const nm = document.createElement("strong");
    nm.className = cls ? `player-name cls-${cls}` : "player-name";
    nm.textContent = name;
    left.appendChild(nm);

    const stats = document.createElement("span");
    stats.className = "meta-chip";
    stats.textContent = `${itemMatches} ${itemMatches === 1 ? "match" : "matches"} · ${secMatches} ${secMatches === 1 ? "section" : "sections"}`;
    left.appendChild(stats);

    const right = document.createElement("div");
    right.className = "player-focus-actions";
    if (href) {
      const link = document.createElement("a");
      link.className = "btn btn-sm";
      link.href = href;
      link.textContent = "Career Page →";
      right.appendChild(link);
    }
    const clearBtn = document.createElement("button");
    clearBtn.type = "button";
    clearBtn.className = "btn btn-sm";
    clearBtn.textContent = "Clear";
    clearBtn.addEventListener("click", () => {
      if (select) {
        select.value = "";
        select.dispatchEvent(new Event("change"));
      }
    });
    right.appendChild(clearBtn);

    focusBar.appendChild(left);
    focusBar.appendChild(right);
    focusBar.hidden = false;
  }

  function applyPlayerHighlight(name) {
    if (name && activeSpecFilter) {
      clearSpecFilterUI();
    }
    currentHighlightPlayer = name || "";
    document.querySelectorAll("tr.player-highlight").forEach((tr) => tr.classList.remove("player-highlight"));
    document.querySelectorAll("tr.is-filtered-out").forEach((tr) => tr.classList.remove("is-filtered-out"));
    document.querySelectorAll(".player-name.is-highlighted").forEach((sp) => sp.classList.remove("is-highlighted"));
    document.querySelectorAll("details.has-player-match").forEach((d) => d.classList.remove("has-player-match"));
    document.querySelectorAll("details.is-filtered-out").forEach((d) => d.classList.remove("is-filtered-out"));
    document.querySelectorAll(".debuff-card.player-highlight, .filterable-card.player-highlight").forEach((c) => c.classList.remove("player-highlight"));
    document.querySelectorAll(".debuff-card.is-filtered-out, .filterable-card.is-filtered-out").forEach((c) => c.classList.remove("is-filtered-out"));

    if (!name) {
      filterOnlyMode = false;
      document.body.classList.remove("is-player-filtered");
      updatePlayerFocusUI("");
      return;
    }

    const token = "|" + name + "|";
    document.querySelectorAll("tr[data-players]").forEach((tr) => {
      if (tr.dataset.players.includes(token)) {
        tr.classList.add("player-highlight");
      } else if (filterOnlyMode) {
        tr.classList.add("is-filtered-out");
      }
    });
    document.querySelectorAll(".player-name[data-player]").forEach((sp) => {
      if (sp.dataset.player === name) {
        sp.classList.add("is-highlighted");
      }
    });
    document.querySelectorAll("details[data-players]").forEach((d) => {
      if (d.dataset.players.includes(token)) {
        d.classList.add("has-player-match");
        if (filterOnlyMode) {
          d.open = true;
        }
      } else if (filterOnlyMode) {
        d.open = false;
        d.classList.add("is-filtered-out");
      }
    });
    document.querySelectorAll(".debuff-card[data-players], .filterable-card[data-players]").forEach((c) => {
      if (c.dataset.players.includes(token)) {
        c.classList.add("player-highlight");
      } else if (filterOnlyMode) {
        c.classList.add("is-filtered-out");
      }
    });
    document.body.classList.toggle("is-player-filtered", filterOnlyMode);
    updatePlayerFocusUI(name);
  }

  function initPlayerPicker() {
    const select = document.getElementById("player-select");
    const filterBtn = document.getElementById("btn-filter-player");
    if (!select) return;

    let saved = "";
    try {
      saved = window.localStorage.getItem(STORAGE_PLAYER_KEY) || "";
      filterOnlyMode = window.sessionStorage.getItem(STORAGE_FILTER_KEY) === "1";
    } catch (_err) {
      saved = "";
      filterOnlyMode = false;
    }

    if (saved && Array.from(select.options).some((o) => o.value === saved)) {
      select.value = saved;
      applyPlayerHighlight(saved);
    } else {
      filterOnlyMode = false;
      updatePlayerFocusUI("");
    }

    select.addEventListener("change", () => {
      const val = select.value;
      try {
        if (val) window.localStorage.setItem(STORAGE_PLAYER_KEY, val);
        else {
          window.localStorage.removeItem(STORAGE_PLAYER_KEY);
          window.sessionStorage.removeItem(STORAGE_FILTER_KEY);
        }
      } catch (_err) {
        /* ignore storage errors */
      }
      applyPlayerHighlight(val);
    });

    if (filterBtn) {
      filterBtn.addEventListener("click", () => {
        if (!currentHighlightPlayer) return;
        filterOnlyMode = !filterOnlyMode;
        try {
          if (filterOnlyMode) window.sessionStorage.setItem(STORAGE_FILTER_KEY, "1");
          else window.sessionStorage.removeItem(STORAGE_FILTER_KEY);
        } catch (_err) {
          /* ignore storage errors */
        }
        if (!filterOnlyMode) {
          document.querySelectorAll("main details").forEach((d) => {
            d.open = d.dataset.defaultOpen === "true";
          });
        }
        applyPlayerHighlight(currentHighlightPlayer);
      });
    }
  }

  // Click-to-sort tables (numeric, %, multiplier, duration, ratio, text)
  function parseSortValue(raw) {
    const s = (raw || "").trim();
    if (!s || s === "-") return { empty: true, num: NaN, str: "" };

    const durM = s.match(/^@?(?:(\d+)m)?(\d+(?:\.\d+)?)s\b/i);
    if (durM) {
      const mins = durM[1] ? parseFloat(durM[1]) : 0;
      const secs = parseFloat(durM[2]);
      return { empty: false, num: mins * 60 + secs, str: s };
    }

    const fracM = s.match(/^(\d+)\s*\/\s*(\d+)\b/);
    if (fracM) {
      const den = parseFloat(fracM[2]);
      return { empty: false, num: den ? parseFloat(fracM[1]) / den : 0, str: s };
    }

    const multM = s.match(/^(\d+(?:\.\d+)?)x\b/i);
    if (multM) {
      return { empty: false, num: parseFloat(multM[1]), str: s };
    }

    const numM = s.match(/^(-?\d[\d,]*(?:\.\d+)?)\s*%?!?/);
    if (numM) {
      return { empty: false, num: parseFloat(numM[1].replace(/,/g, "")), str: s };
    }

    return { empty: false, num: NaN, str: s.toLowerCase() };
  }

  function initSortableTables() {
    document.querySelectorAll("table.data-table").forEach((table) => {
      const thead = table.querySelector("thead");
      const tbody = table.querySelector("tbody");
      if (!thead || !tbody) return;

      const ths = Array.from(thead.querySelectorAll("th"));
      ths.forEach((th, colIdx) => {
        th.addEventListener("click", () => {
          const isAsc = th.classList.contains("sort-asc");
          const dir = isAsc ? -1 : 1;
          ths.forEach((other) => other.classList.remove("sort-asc", "sort-desc"));
          th.classList.add(dir === 1 ? "sort-asc" : "sort-desc");

          const rows = Array.from(tbody.querySelectorAll("tr"));
          rows.sort((ra, rb) => {
            const ca = ra.children[colIdx];
            const cb = rb.children[colIdx];
            const sa = ca && ca.dataset && ca.dataset.sort !== undefined ? ca.dataset.sort : null;
            const sb = cb && cb.dataset && cb.dataset.sort !== undefined ? cb.dataset.sort : null;
            if (sa !== null && sb !== null) {
              const na = Number(sa);
              const nb = Number(sb);
              if (!Number.isNaN(na) && !Number.isNaN(nb)) {
                if (na !== nb) return (na - nb) * dir;
              } else {
                const cmp = sa.localeCompare(sb);
                if (cmp !== 0) return cmp * dir;
              }
            }
            const va = parseSortValue(ca ? ca.textContent : "");
            const vb = parseSortValue(cb ? cb.textContent : "");

            if (va.empty && vb.empty) return 0;
            if (va.empty) return 1;
            if (vb.empty) return -1;

            if (!Number.isNaN(va.num) && !Number.isNaN(vb.num)) {
              if (va.num !== vb.num) return (va.num - vb.num) * dir;
            }
            return va.str.localeCompare(vb.str) * dir;
          });
          rows.forEach((r) => tbody.appendChild(r));
        });
      });
    });
  }

  // Index & Bosses directory zone filter pills
  function initIndexFilters() {
    const pills = Array.from(document.querySelectorAll(".filter-pill[data-zone-filter]"));
    if (!pills.length) return;

    const cards = Array.from(document.querySelectorAll(".raid-card[data-zone], .boss-zone-group[data-zone]"));
    const audits = Array.from(document.querySelectorAll(".audit-row[data-zone]"));
    const auditSection = document.querySelector('.index-section[data-zone-group="audit"]');

    pills.forEach((pill) => {
      pill.addEventListener("click", () => {
        const z = pill.dataset.zoneFilter;
        pills.forEach((p) => p.classList.toggle("is-active", p === pill));

        cards.forEach((c) => {
          c.classList.toggle("is-hidden", z !== "all" && c.dataset.zone !== z);
        });
        audits.forEach((a) => {
          a.classList.toggle("is-hidden", z !== "all" && z !== "audit");
        });
        if (auditSection) {
          auditSection.classList.toggle("is-hidden", z !== "all" && z !== "audit");
        }
      });
    });
  }

  // Guild Roster role filter pills + live search
  function initRosterFilters() {
    const pills = Array.from(document.querySelectorAll(".filter-pill[data-role-filter]"));
    const input = document.getElementById("roster-search-input");
    const rows = Array.from(document.querySelectorAll("tbody tr[data-roles]"));
    if (!rows.length) return;

    let activeRole = "all";
    function applyFilters() {
      const q = (input ? input.value : "").trim().toLowerCase();
      rows.forEach((tr) => {
        const roles = tr.dataset.roles || "";
        const search = tr.dataset.search || "";
        const roleOk = activeRole === "all" || roles.includes("|" + activeRole + "|");
        const queryOk = !q || search.includes(q);
        tr.classList.toggle("is-hidden", !(roleOk && queryOk));
      });
    }

    pills.forEach((pill) => {
      pill.addEventListener("click", () => {
        activeRole = pill.dataset.roleFilter || "all";
        pills.forEach((p) => p.classList.toggle("is-active", p === pill));
        applyFilters();
      });
    });
    if (input) {
      input.addEventListener("input", applyFilters);
    }
  }

  // Interactive floating tooltips for inline SVG boss progression & clump mini-map charts
  function initSvgTooltips() {
    document.querySelectorAll(".prog-chart-card, .clump-map-card").forEach((card) => {
      const markers = card.querySelectorAll("circle[data-tip], polygon[data-tip]");
      if (!markers.length) return;

      const tip = document.createElement("div");
      tip.className = "svg-tooltip";
      tip.setAttribute("role", "tooltip");
      tip.hidden = true;
      card.appendChild(tip);

      function positionTip(el) {
        const cardRect = card.getBoundingClientRect();
        const elRect = el.getBoundingClientRect();
        const cx = elRect.left - cardRect.left + elRect.width / 2;
        const cy = elRect.top - cardRect.top;
        tip.style.left = `${cx}px`;
        tip.style.top = `${Math.max(8, cy - 10)}px`;
        tip.classList.toggle("is-left", cx < 130);
        tip.classList.toggle("is-right", cx > cardRect.width - 130);
      }

      function show(ev) {
        const el = ev.currentTarget;
        const text = el.getAttribute("data-tip") || "";
        if (!text) return;
        tip.textContent = text;
        tip.hidden = false;
        positionTip(el);
      }

      function hide() {
        tip.hidden = true;
      }

      markers.forEach((c) => {
        c.addEventListener("mouseenter", show);
        c.addEventListener("mousemove", show);
        c.addEventListener("mouseleave", hide);
        c.addEventListener("focus", show);
        c.addEventListener("blur", hide);
      });
    });
  }

  // Copy-to-clipboard button for enchant & consumable shopping lists
  function initCopyChecklists() {
    document.querySelectorAll(".btn-copy-checklist").forEach((btn) => {
      btn.addEventListener("click", () => {
        const card = btn.closest(".checklist-card");
        const pre = card ? card.querySelector(".checklist-pre") : null;
        if (!pre) return;
        const txt = pre.textContent || "";
        const done = () => {
          const orig = btn.textContent;
          btn.textContent = "Copied!";
          btn.classList.add("btn-gold");
          window.setTimeout(() => {
            btn.textContent = orig;
            btn.classList.remove("btn-gold");
          }, 1500);
        };
        if (navigator.clipboard && navigator.clipboard.writeText) {
          navigator.clipboard.writeText(txt).then(done).catch(() => {});
        } else {
          const ta = document.createElement("textarea");
          ta.value = txt;
          ta.style.position = "fixed";
          ta.style.opacity = "0";
          document.body.appendChild(ta);
          ta.select();
          try {
            document.execCommand("copy");
            done();
          } catch (_err) {
            /* ignore */
          }
          document.body.removeChild(ta);
        }
      });
    });
  }

  function init() {
    initLocalTimes();
    initReportControls();
    initBossCardDrawers();
    initPlayerPicker();
    initSpecFilter();
    initSortableTables();
    initIndexFilters();
    initRosterFilters();
    initSvgTooltips();
    initCopyChecklists();
  }

  initIconFallback();
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
