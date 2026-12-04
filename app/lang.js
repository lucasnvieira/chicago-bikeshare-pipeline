// Keeps the reading position when switching between the Portuguese and English pages.
// Both pages share the same section ids. On click, the link points to the section being
// read (#id) and stores how far into it the reader was; the other page restores that point
// after its charts are drawn. Without storage, the #id alone still lands on the section.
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
      const base = link.href.split("#")[0];
      if (!current) { link.href = base; return; }
      const r = current.getBoundingClientRect();
      const frac = Math.min(1, Math.max(0, (line - r.top) / r.height));
      try { sessionStorage.setItem(KEY, JSON.stringify({ id: current.id, frac })); } catch (e) {}
      link.href = base + "#" + current.id;
    });
  });

  window.addEventListener("load", () => {
    let saved = null;
    try { saved = JSON.parse(sessionStorage.getItem(KEY)); sessionStorage.removeItem(KEY); } catch (e) {}
    const id = decodeURIComponent(location.hash.slice(1));
    if (!saved || saved.id !== id) return;
    const s = document.getElementById(id);
    if (!s) return;
    requestAnimationFrame(() => {
      const top = s.getBoundingClientRect().top + window.scrollY + saved.frac * s.offsetHeight - offset();
      window.scrollTo({ top: Math.max(0, top), behavior: "instant" });
    });
  });
})();
