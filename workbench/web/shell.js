(() => {
  const views = [
    {hash:"#film-edit",button:"ym-film",frame:"ym-film-frame",src:"/studio/film/"},
    {hash:"#voice-design",button:"ym-entry",frame:"ym-frame",src:"/studio/"}
  ];
  function show(hash) {
    const selected = views.find(view => view.hash === hash);
    const panel = document.getElementById("ym-view");
    panel.hidden = !selected;
    document.documentElement.classList.toggle("ym-open", Boolean(selected));
    for (const view of views) {
      const open = selected === view;
      const frame = document.getElementById(view.frame);
      document.getElementById(view.button).setAttribute("aria-pressed", String(open));
      if (open && !frame.hasAttribute("src")) frame.src = view.src;
      if (!open) frame.contentDocument?.querySelectorAll("audio").forEach(audio => audio.pause());
      frame.hidden = !open;
    }
    document.title = (selected ? document.getElementById(selected.button).textContent.trim()+" · " : "") + "屿明音频工作台";
  }
  for (const view of views) document.getElementById(view.button).onclick=()=>{
    history.replaceState(null,"",view.hash);
    show(view.hash);
  };
  document.querySelector(".workspace-nav").addEventListener("click", event => {
    if (event.target.closest("[data-view]")) {
      history.replaceState(null,"",location.pathname + location.search);
      show("");
    }
  }, true);
  window.addEventListener("hashchange",()=>show(location.hash));
  show(location.hash);
})();
