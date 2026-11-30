(() => {
  const button = document.getElementById("ym-entry");
  const panel = document.getElementById("ym-view");
  const frame = document.getElementById("ym-frame");
  function show(open) {
    if (open && !frame.hasAttribute("src")) frame.src = "/studio/";
    document.documentElement.classList.toggle("ym-open", open);
    button.setAttribute("aria-pressed", String(open));
    panel.hidden = !open;
    document.title = open ? "音色设计工作区 · 屿明音频工作台" : "屿明音频工作台";
    if (!open && frame.contentDocument) frame.contentDocument.querySelectorAll("audio").forEach(audio => audio.pause());
  }
  button.addEventListener("click", () => {
    history.replaceState(null, "", "#voice-design");
    show(true);
  });
  document.querySelector(".workspace-nav").addEventListener("click", event => {
    if (event.target.closest("[data-view]")) {
      history.replaceState(null, "", location.pathname + location.search);
      show(false);
    }
  }, true);
  show(location.hash === "#voice-design");
})();
