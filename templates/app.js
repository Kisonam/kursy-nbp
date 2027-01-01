(() => {
  /* ------------------------------------------------------------ 1. Overview Chart Tabs */
  function initOverviewTabs() {
    const tabs = document.querySelectorAll("[data-overview-tab]");
    const panes = document.querySelectorAll("[data-overview-pane]");
    if (!tabs.length || !panes.length) return;

    tabs.forEach((tab) => {
      tab.addEventListener("click", () => {
        const target = tab.dataset.overviewTab;
        tabs.forEach((t) => {
          const active = t === tab;
          t.classList.toggle("is-active", active);
          t.setAttribute("aria-selected", String(active));
        });
        panes.forEach((pane) => {
          pane.hidden = pane.dataset.overviewPane !== target;
        });
      });
    });
  }

  /* ------------------------------------------------------------ 2. Currency Grid Filter */
  function initCurrencyFilter() {
    const buttons = document.querySelectorAll("[data-filter-currency]");
    const cards = document.querySelectorAll("[data-currency-card]");
    const grid = document.getElementById("currency-grid");
    if (!buttons.length || !cards.length) return;

    function selectCurrency(code) {
      buttons.forEach((b) => {
        const active = b.dataset.filterCurrency === code;
        b.classList.toggle("is-active", active);
        b.setAttribute("aria-pressed", String(active));
      });
      cards.forEach((card) => {
        card.hidden = code !== "all" && card.dataset.currencyCard !== code;
      });
      if (grid) {
        grid.classList.toggle("is-single", code !== "all");
      }
    }

    buttons.forEach((btn) => {
      btn.addEventListener("click", () => selectCurrency(btn.dataset.filterCurrency || "all"));
    });

    // Clicking a ticker cell jumps smoothly to its chart & highlights it briefly
    document.querySelectorAll("[data-jump-series]").forEach((ticker) => {
      ticker.addEventListener("click", (e) => {
        const key = ticker.dataset.jumpSeries;
        if (!key) return;
        const targetCard = document.getElementById(`chart-${key}`);
        if (!targetCard) return;

        e.preventDefault();
        if (key !== "zloto") {
          selectCurrency("all");
        }
        targetCard.scrollIntoView({ behavior: "smooth", block: "center" });
        targetCard.classList.add("is-highlighted");
        window.setTimeout(() => targetCard.classList.remove("is-highlighted"), 1400);
      });
    });
  }

  /* ------------------------------------------------------------ 3. Sortable Ledger Table */
  function initTableSort() {
    const table = document.getElementById("rates-table");
    if (!table) return;
    const tbody = table.querySelector("tbody");
    const headers = table.querySelectorAll("th.sortable");
    if (!tbody || !headers.length) return;

    headers.forEach((th) => {
      th.addEventListener("click", () => {
        const colIdx = Number.parseInt(th.dataset.sortCol || "0", 10);
        const current = th.getAttribute("aria-sort");
        const nextDir = current === "descending" ? "ascending" : "descending";

        headers.forEach((h) => h.removeAttribute("aria-sort"));
        th.setAttribute("aria-sort", nextDir);

        const rows = Array.from(tbody.querySelectorAll("tr"));
        rows.sort((a, b) => {
          const valA = Number.parseFloat(a.children[colIdx]?.dataset.sortVal ?? "0");
          const valB = Number.parseFloat(b.children[colIdx]?.dataset.sortVal ?? "0");
          return nextDir === "ascending" ? valA - valB : valB - valA;
        });
        rows.forEach((r) => tbody.appendChild(r));
      });
    });
  }

  /* ------------------------------------------------------------ 4. Copy Rate Micro-Action */
  function initCopyRate() {
    const toast = document.getElementById("copy-toast");
    let timer = null;

    function showToast(msg) {
      if (!toast) return;
      toast.textContent = msg;
      toast.classList.add("is-visible");
      if (timer) window.clearTimeout(timer);
      timer = window.setTimeout(() => toast.classList.remove("is-visible"), 1500);
    }

    document.querySelectorAll("[data-copy-value]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const val = btn.dataset.copyValue || "";
        const label = btn.dataset.copyLabel || val;
        if (!val) return;
        try {
          await navigator.clipboard.writeText(val);
          showToast(`Skopiowano ${label}`);
        } catch {
          showToast(label);
        }
      });
    });
  }

  /* ------------------------------------------------------------ 5. Fullscreen Chart Lightbox */
  function initLightbox() {
    const modal = document.getElementById("lightbox");
    const img = document.getElementById("lightbox-img");
    const title = document.getElementById("lightbox-title");
    const closeBtn = document.getElementById("lightbox-close");
    if (!modal || !img || !title) return;

    function open(src, caption) {
      img.src = src;
      img.alt = caption;
      title.textContent = caption;
      modal.classList.add("is-open");
      modal.setAttribute("aria-hidden", "false");
      document.body.style.overflow = "hidden";
    }

    function close() {
      modal.classList.remove("is-open");
      modal.setAttribute("aria-hidden", "true");
      document.body.style.overflow = "";
    }

    document.querySelectorAll("[data-zoom-src]").forEach((el) => {
      el.addEventListener("click", () => {
        open(el.dataset.zoomSrc || "", el.dataset.zoomTitle || "Wykres");
      });
    });

    if (closeBtn) closeBtn.addEventListener("click", close);
    modal.addEventListener("click", (e) => {
      if (e.target === modal) close();
    });
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && modal.classList.contains("is-open")) close();
    });
  }

  /* ------------------------------------------------------------ 6. Topnav Scroll Spy */
  function initScrollSpy() {
    const links = Array.from(document.querySelectorAll(".topnav-link[href^='#']"));
    const targets = links.map((l) => document.querySelector(l.getAttribute("href"))).filter(Boolean);
    if (!links.length || !targets.length || !("IntersectionObserver" in window)) return;

    const observer = new IntersectionObserver(
      (entries) => {
        const hit = entries
          .filter((e) => e.isIntersecting)
          .sort((a, b) => b.intersectionRatio - a.intersectionRatio)[0];
        if (!hit) return;
        links.forEach((l) => {
          l.classList.toggle("is-active", l.getAttribute("href") === `#${hit.target.id}`);
        });
      },
      { rootMargin: "-15% 0px -65% 0px", threshold: [0.05, 0.3] }
    );
    targets.forEach((el) => observer.observe(el));
  }

  document.addEventListener("DOMContentLoaded", () => {
    initOverviewTabs();
    initCurrencyFilter();
    initTableSort();
    initCopyRate();
    initLightbox();
    initScrollSpy();
  });
})();
