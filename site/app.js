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

  // Player highlighter (persisted across reports via localStorage)
  function applyPlayerHighlight(name) {
    document.querySelectorAll("tr.player-highlight").forEach((tr) => tr.classList.remove("player-highlight"));
    document.querySelectorAll(".player-name.is-highlighted").forEach((sp) => sp.classList.remove("is-highlighted"));
    document.querySelectorAll("details.has-player-match").forEach((d) => d.classList.remove("has-player-match"));

    if (!name) return;
    const token = "|" + name + "|";
    document.querySelectorAll("tr[data-players]").forEach((tr) => {
      if (tr.dataset.players.includes(token)) {
        tr.classList.add("player-highlight");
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
      }
    });
  }

  function initPlayerPicker() {
    const select = document.getElementById("player-select");
    if (!select) return;

    let saved = "";
    try {
      saved = window.localStorage.getItem(STORAGE_PLAYER_KEY) || "";
    } catch (_err) {
      saved = "";
    }

    if (saved && Array.from(select.options).some((o) => o.value === saved)) {
      select.value = saved;
      applyPlayerHighlight(saved);
    }

    select.addEventListener("change", () => {
      const val = select.value;
      try {
        if (val) window.localStorage.setItem(STORAGE_PLAYER_KEY, val);
        else window.localStorage.removeItem(STORAGE_PLAYER_KEY);
      } catch (_err) {
        /* ignore storage errors */
      }
      applyPlayerHighlight(val);
    });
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

  function init() {
    initLocalTimes();
    initReportControls();
    initPlayerPicker();
    initSortableTables();
    initIndexFilters();
    initRosterFilters();
  }

  initIconFallback();
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
