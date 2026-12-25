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

  function jumpToId(id, updateHash) {
    if (!id) return;
    const target = document.getElementById(id);
    if (!target) return;
    openWithAncestors(target);
    if (updateHash && window.history && window.history.replaceState) {
      window.history.replaceState(null, "", "#" + id);
    }
    target.scrollIntoView({ behavior: "smooth", block: "start" });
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
        document.querySelectorAll("main details").forEach((d) => { d.open = false; });
      });
    }
    if (resetBtn) {
      resetBtn.addEventListener("click", () => {
        document.querySelectorAll("main details").forEach((d) => {
          d.open = d.dataset.defaultOpen === "true";
        });
      });
    }

    // Per-boss subsection toggles
    document.querySelectorAll("[data-toggle-subs]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const mode = btn.dataset.toggleSubs;
        const section = btn.closest("details.report-section");
        if (!section) return;
        section.querySelectorAll("details.sub-section").forEach((sub) => {
          sub.open = mode === "expand";
        });
      });
    });

    // Scorecard boss jump links
    document.querySelectorAll("a.boss-jump[data-jump-target]").forEach((link) => {
      link.addEventListener("click", (ev) => {
        ev.preventDefault();
        jumpToId(link.dataset.jumpTarget, true);
      });
    });

    // Deep-link hash support on load & hashchange
    if (window.location.hash && window.location.hash.length > 1) {
      jumpToId(decodeURIComponent(window.location.hash.slice(1)), false);
    }
    window.addEventListener("hashchange", () => {
      if (window.location.hash && window.location.hash.length > 1) {
        jumpToId(decodeURIComponent(window.location.hash.slice(1)), false);
      }
    });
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

    // Duration like "@1m41s", "2m43s", "59.3s"
    const durM = s.match(/^@?(?:(\d+)m)?(\d+(?:\.\d+)?)s\b/i);
    if (durM) {
      const mins = durM[1] ? parseFloat(durM[1]) : 0;
      const secs = parseFloat(durM[2]);
      return { empty: false, num: mins * 60 + secs, str: s };
    }

    // Fraction like "6/6" or "12/16"
    const fracM = s.match(/^(\d+)\s*\/\s*(\d+)\b/);
    if (fracM) {
      const den = parseFloat(fracM[2]);
      return { empty: false, num: den ? parseFloat(fracM[1]) / den : 0, str: s };
    }

    // Multiplier like "15.0x"
    const multM = s.match(/^(\d+(?:\.\d+)?)x\b/i);
    if (multM) {
      return { empty: false, num: parseFloat(multM[1]), str: s };
    }

    // Leading number / comma-number / percentage like "7,075", "89.4%", "63%!", "77% T50"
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

  // Index page zone filter pills
  function initIndexFilters() {
    const pills = Array.from(document.querySelectorAll(".filter-pill[data-zone-filter]"));
    if (!pills.length) return;

    const cards = Array.from(document.querySelectorAll(".raid-card[data-zone]"));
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

  document.addEventListener("DOMContentLoaded", () => {
    initReportControls();
    initPlayerPicker();
    initSortableTables();
    initIndexFilters();
  });
})();
