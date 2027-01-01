/**
 * Interactive UI & motion primitives inspired by React Bits (DavidHDev/react-bits):
 * - Squares (interactive animated grid background)
 * - SpotlightCard (cursor-tracking radial glow)
 * - CountUp (easeOutExpo numeric animation)
 * - BlurText (staggered blur-to-focus headline reveal)
 * - ClickSpark (subtle radial spark burst on click)
 * - PillNav (sliding glassmorphic indicator + scroll spy)
 * - Chart tabs + fullscreen PNG lightbox
 */

(() => {
  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  /* ------------------------------------------------------------------ 1. Squares Canvas Background */
  function initSquaresBackground() {
    const canvas = document.getElementById("bg-squares");
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const squareSize = 48;
    const speed = 0.28;
    const borderColor = "rgba(148, 163, 184, 0.085)";
    const hoverFill = "rgba(56, 189, 248, 0.09)";
    const hoverBorder = "rgba(56, 189, 248, 0.32)";

    let offsetX = 0;
    let offsetY = 0;
    let width = 0;
    let height = 0;
    let dpr = 1;
    let hoveredCell = null;

    function resize() {
      dpr = Math.min(window.devicePixelRatio || 1, 2);
      width = window.innerWidth;
      height = window.innerHeight;
      canvas.width = Math.floor(width * dpr);
      canvas.height = Math.floor(height * dpr);
      canvas.style.width = `${width}px`;
      canvas.style.height = `${height}px`;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    }

    function draw() {
      ctx.clearRect(0, 0, width, height);

      const startX = -((offsetX % squareSize) + squareSize) % squareSize;
      const startY = -((offsetY % squareSize) + squareSize) % squareSize;

      for (let x = startX; x < width + squareSize; x += squareSize) {
        for (let y = startY; y < height + squareSize; y += squareSize) {
          const col = Math.floor((x - startX) / squareSize);
          const row = Math.floor((y - startY) / squareSize);

          if (hoveredCell && hoveredCell.col === col && hoveredCell.row === row) {
            ctx.fillStyle = hoverFill;
            ctx.fillRect(x, y, squareSize, squareSize);
            ctx.strokeStyle = hoverBorder;
          } else {
            ctx.strokeStyle = borderColor;
          }
          ctx.lineWidth = 1;
          ctx.strokeRect(x + 0.5, y + 0.5, squareSize, squareSize);
        }
      }

      // Soft radial vignette fading into deep obsidian canvas
      const grad = ctx.createRadialGradient(
        width * 0.5,
        height * 0.25,
        Math.min(width, height) * 0.12,
        width * 0.5,
        height * 0.45,
        Math.max(width, height) * 0.85
      );
      grad.addColorStop(0, "rgba(6, 7, 10, 0.05)");
      grad.addColorStop(0.65, "rgba(6, 7, 10, 0.65)");
      grad.addColorStop(1, "rgba(6, 7, 10, 0.98)");
      ctx.fillStyle = grad;
      ctx.fillRect(0, 0, width, height);

      if (!reducedMotion) {
        offsetX = (offsetX + speed) % squareSize;
        offsetY = (offsetY + speed * 0.55) % squareSize;
        requestAnimationFrame(draw);
      }
    }

    window.addEventListener("resize", resize, { passive: true });
    window.addEventListener(
      "mousemove",
      (e) => {
        const startX = -((offsetX % squareSize) + squareSize) % squareSize;
        const startY = -((offsetY % squareSize) + squareSize) % squareSize;
        hoveredCell = {
          col: Math.floor((e.clientX - startX) / squareSize),
          row: Math.floor((e.clientY - startY) / squareSize),
        };
      },
      { passive: true }
    );
    window.addEventListener("mouseleave", () => {
      hoveredCell = null;
    });

    resize();
    draw();
  }

  /* ------------------------------------------------------------------ 2. BlurText */
  function initBlurText() {
    document.querySelectorAll("[data-blur-text]").forEach((el) => {
      const text = (el.textContent || "").trim();
      if (!text) return;
      const words = text.split(/\s+/);
      el.textContent = "";
      words.forEach((word, index) => {
        const span = document.createElement("span");
        span.className = "blur-word";
        span.textContent = word;
        span.style.animationDelay = `${index * 65}ms`;
        el.appendChild(span);
        if (index < words.length - 1) {
          el.appendChild(document.createTextNode(" "));
        }
      });
    });
  }

  /* ------------------------------------------------------------------ 3. SpotlightCard */
  function initSpotlightCards() {
    const cards = document.querySelectorAll(".spotlight-card");
    cards.forEach((card) => {
      card.addEventListener(
        "mousemove",
        (e) => {
          const rect = card.getBoundingClientRect();
          card.style.setProperty("--mouse-x", `${e.clientX - rect.left}px`);
          card.style.setProperty("--mouse-y", `${e.clientY - rect.top}px`);
        },
        { passive: true }
      );
    });
  }

  /* ------------------------------------------------------------------ 4. CountUp */
  function formatPolishNumber(value, decimals) {
    const fixed = value.toFixed(decimals);
    const [intPart, decPart] = fixed.split(".");
    const grouped = intPart.replace(/\B(?=(\d{3})+(?!\d))/g, "\u00a0");
    return decPart !== undefined ? `${grouped},${decPart}` : grouped;
  }

  function animateCountUp(el) {
    const target = Number.parseFloat(el.dataset.target || "");
    const decimals = Number.parseInt(el.dataset.decimals || "4", 10);
    if (!Number.isFinite(target)) return;
    if (reducedMotion) {
      el.textContent = formatPolishNumber(target, decimals);
      return;
    }

    const startVal = target * 0.92;
    const duration = 900;
    const startTime = performance.now();

    function step(now) {
      const progress = Math.min((now - startTime) / duration, 1);
      const eased = progress === 1 ? 1 : 1 - Math.pow(2, -10 * progress);
      const current = startVal + (target - startVal) * eased;
      el.textContent = formatPolishNumber(current, decimals);
      if (progress < 1) {
        requestAnimationFrame(step);
      } else {
        el.textContent = formatPolishNumber(target, decimals);
      }
    }

    requestAnimationFrame(step);
  }

  function initCountUps() {
    const nodes = document.querySelectorAll("[data-count-up]");
    if (!nodes.length) return;

    if (!("IntersectionObserver" in window)) {
      nodes.forEach(animateCountUp);
      return;
    }

    const observer = new IntersectionObserver(
      (entries) => {
        entries.forEach((entry) => {
          if (entry.isIntersecting) {
            animateCountUp(entry.target);
            observer.unobserve(entry.target);
          }
        });
      },
      { threshold: 0.2 }
    );

    nodes.forEach((node) => observer.observe(node));
  }

  /* ------------------------------------------------------------------ 5. Scroll Reveal */
  function initRevealAnimations() {
    const items = document.querySelectorAll("[data-reveal]");
    if (!items.length) return;

    if (reducedMotion || !("IntersectionObserver" in window)) {
      items.forEach((el) => el.classList.add("is-visible"));
      return;
    }

    const observer = new IntersectionObserver(
      (entries) => {
        entries.forEach((entry) => {
          if (entry.isIntersecting) {
            entry.target.classList.add("is-visible");
            observer.unobserve(entry.target);
          }
        });
      },
      { threshold: 0.08, rootMargin: "0px 0px -30px 0px" }
    );

    items.forEach((el) => observer.observe(el));
  }

  /* ------------------------------------------------------------------ 6. ClickSpark */
  function initClickSpark() {
    if (reducedMotion) return;
    const canvas = document.getElementById("click-spark");
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    let sparks = [];
    let rafId = null;

    function resize() {
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      canvas.width = Math.floor(window.innerWidth * dpr);
      canvas.height = Math.floor(window.innerHeight * dpr);
      canvas.style.width = `${window.innerWidth}px`;
      canvas.style.height = `${window.innerHeight}px`;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    }

    function render(now) {
      ctx.clearRect(0, 0, window.innerWidth, window.innerHeight);
      const duration = 420;
      const radius = 20;
      const size = 8;

      sparks = sparks.filter((s) => {
        const elapsed = now - s.start;
        if (elapsed >= duration) return false;
        const t = elapsed / duration;
        const ease = t * (2 - t);
        const dist = ease * radius;
        const len = size * (1 - ease);
        const x1 = s.x + dist * Math.cos(s.angle);
        const y1 = s.y + dist * Math.sin(s.angle);
        const x2 = s.x + (dist + len) * Math.cos(s.angle);
        const y2 = s.y + (dist + len) * Math.sin(s.angle);

        ctx.strokeStyle = `rgba(56, 189, 248, ${(1 - t) * 0.85})`;
        ctx.lineWidth = 1.6;
        ctx.lineCap = "round";
        ctx.beginPath();
        ctx.moveTo(x1, y1);
        ctx.lineTo(x2, y2);
        ctx.stroke();
        return true;
      });

      if (sparks.length > 0) {
        rafId = requestAnimationFrame(render);
      } else {
        rafId = null;
      }
    }

    window.addEventListener("resize", resize, { passive: true });
    document.addEventListener("click", (e) => {
      const now = performance.now();
      const count = 8;
      for (let i = 0; i < count; i++) {
        sparks.push({
          x: e.clientX,
          y: e.clientY,
          angle: (2 * Math.PI * i) / count,
          start: now,
        });
      }
      if (!rafId) {
        rafId = requestAnimationFrame(render);
      }
    });

    resize();
  }

  /* ------------------------------------------------------------------ 7. PillNav Active Indicator */
  function initPillNav() {
    const navLinks = Array.from(document.querySelectorAll(".pill-nav-link[href^='#']"));
    const indicator = document.querySelector(".pill-nav-indicator");
    const navGroup = document.querySelector(".pill-nav-group");
    if (!navLinks.length || !indicator || !navGroup) return;

    function moveIndicator(targetLink) {
      if (!targetLink) return;
      navLinks.forEach((l) => l.classList.toggle("is-active", l === targetLink));
      const groupRect = navGroup.getBoundingClientRect();
      const linkRect = targetLink.getBoundingClientRect();
      indicator.style.width = `${linkRect.width}px`;
      indicator.style.transform = `translateX(${linkRect.left - groupRect.left}px)`;
      indicator.style.opacity = "1";
    }

    navLinks.forEach((link) => {
      link.addEventListener("click", () => moveIndicator(link));
    });

    const sections = navLinks
      .map((l) => document.querySelector(l.getAttribute("href")))
      .filter(Boolean);

    if ("IntersectionObserver" in window && sections.length) {
      const observer = new IntersectionObserver(
        (entries) => {
          const visible = entries
            .filter((e) => e.isIntersecting)
            .sort((a, b) => b.intersectionRatio - a.intersectionRatio)[0];
          if (visible) {
            const active = navLinks.find((l) => l.getAttribute("href") === `#${visible.target.id}`);
            if (active) moveIndicator(active);
          }
        },
        { rootMargin: "-20% 0px -55% 0px", threshold: [0.1, 0.4] }
      );
      sections.forEach((sec) => observer.observe(sec));
    }

    window.addEventListener(
      "resize",
      () => {
        const active = document.querySelector(".pill-nav-link.is-active") || navLinks[0];
        moveIndicator(active);
      },
      { passive: true }
    );

    requestAnimationFrame(() => moveIndicator(navLinks[0]));
  }

  /* ------------------------------------------------------------------ 8. Segmented Filter Tabs */
  function initChartFilters() {
    const filterButtons = document.querySelectorAll("[data-filter-currency]");
    const chartCards = document.querySelectorAll("[data-currency-card]");
    if (!filterButtons.length || !chartCards.length) return;

    filterButtons.forEach((btn) => {
      btn.addEventListener("click", () => {
        const selected = btn.dataset.filterCurrency;
        filterButtons.forEach((b) => {
          const active = b === btn;
          b.classList.toggle("is-active", active);
          b.setAttribute("aria-pressed", String(active));
        });

        chartCards.forEach((card) => {
          const match = selected === "all" || card.dataset.currencyCard === selected;
          card.hidden = !match;
        });

        const grid = document.getElementById("currency-charts-grid");
        if (grid) {
          grid.classList.toggle("is-single", selected !== "all");
        }
      });
    });

    // Overview switcher (all vs levels vs percent)
    const overviewTabs = document.querySelectorAll("[data-overview-tab]");
    const overviewCards = document.querySelectorAll("[data-overview-card]");
    overviewTabs.forEach((btn) => {
      btn.addEventListener("click", () => {
        const target = btn.dataset.overviewTab;
        overviewTabs.forEach((b) => {
          const active = b === btn;
          b.classList.toggle("is-active", active);
          b.setAttribute("aria-pressed", String(active));
        });
        overviewCards.forEach((card) => {
          card.hidden = target !== "both" && card.dataset.overviewCard !== target;
        });
      });
    });
  }

  /* ------------------------------------------------------------------ 9. Chart Lightbox */
  function initLightbox() {
    const dialog = document.getElementById("chart-lightbox");
    const imgEl = document.getElementById("lightbox-img");
    const captionEl = document.getElementById("lightbox-caption");
    const closeBtn = document.getElementById("lightbox-close");
    if (!dialog || !imgEl || !captionEl) return;

    function openLightbox(src, title) {
      imgEl.src = src;
      imgEl.alt = title;
      captionEl.textContent = title;
      dialog.classList.add("is-open");
      dialog.setAttribute("aria-hidden", "false");
      document.body.style.overflow = "hidden";
    }

    function closeLightbox() {
      dialog.classList.remove("is-open");
      dialog.setAttribute("aria-hidden", "true");
      document.body.style.overflow = "";
    }

    document.querySelectorAll("[data-zoom-chart]").forEach((trigger) => {
      trigger.addEventListener("click", () => {
        openLightbox(trigger.dataset.zoomSrc || "", trigger.dataset.zoomTitle || "");
      });
    });

    if (closeBtn) closeBtn.addEventListener("click", closeLightbox);
    dialog.addEventListener("click", (e) => {
      if (e.target === dialog) closeLightbox();
    });
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && dialog.classList.contains("is-open")) {
        closeLightbox();
      }
    });
  }

  /* ------------------------------------------------------------------ Boot */
  document.addEventListener("DOMContentLoaded", () => {
    initSquaresBackground();
    initBlurText();
    initSpotlightCards();
    initCountUps();
    initRevealAnimations();
    initClickSpark();
    initPillNav();
    initChartFilters();
    initLightbox();
  });
})();
