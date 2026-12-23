// Keeps the reading position when switching between the Portuguese and English pages.
// Both pages share the same section ids. A click stores the section being read and how far into
// it the reader was; the other page restores that point after its charts are drawn.
// The address stays clean, with no #section. Without storage, the other page opens at the top.
(function () {
  const KEY = "reading-position";
  const offset = () => (document.querySelector(".topo")?.offsetHeight || 0) + 16;

  document.querySelectorAll("a.idioma").forEach((link) => {
    link.addEventListener("click", () => {
      const line = offset();
      let current = null;
      for (const s of document.querySelectorAll("main section[id]")) {
        if (s.getBoundingClientRect().top <= line) current = s;
      }
      if (!current) return;
      const r = current.getBoundingClientRect();
      const frac = Math.min(1, Math.max(0, (line - r.top) / r.height));
      try { sessionStorage.setItem(KEY, JSON.stringify({ id: current.id, frac, page: link.pathname })); } catch (e) {}
    });
  });

  window.addEventListener("load", () => {
    let saved = null;
    try { saved = JSON.parse(sessionStorage.getItem(KEY)); sessionStorage.removeItem(KEY); } catch (e) {}
    if (!saved || saved.page !== location.pathname) return;
    const s = document.getElementById(saved.id);
    if (!s) return;
    requestAnimationFrame(() => {
      const top = s.getBoundingClientRect().top + window.scrollY + saved.frac * s.offsetHeight - offset();
      window.scrollTo({ top: Math.max(0, top), behavior: "instant" });
    });
  });
})();
