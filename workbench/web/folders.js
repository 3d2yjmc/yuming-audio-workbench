"use strict";

(() => {
  const $ = id => document.getElementById(id);
  const node = (tag, className, text) => {
    const element = document.createElement(tag);
    element.className = className;
    if (text !== undefined) element.textContent = text;
    return element;
  };
  const dialog = $("folder-picker");
  const address = $("picker-address");
  const editor = $("picker-create");
  const feedback = $("picker-feedback");
  let target, listing, busy = false, session = 0;

  function message(text, error = false) {
    feedback.textContent = text;
    feedback.classList.toggle("error", error);
  }

  function updateControls() {
    const path = address.value.trim();
    const atFolder = Boolean(listing?.path) && path === listing.path;
    $("picker-new").disabled = busy || !atFolder;
    $("picker-up").disabled = busy || !listing?.path;
    $("picker-go").disabled = busy;
    $("picker-choose").disabled = busy || !editor.hidden || !path;
    $("picker-add").disabled = busy;
    address.disabled = busy;
    dialog.querySelector(".picker-body").setAttribute("aria-busy", String(busy));
  }

  function editName(open) {
    editor.hidden = !open;
    $("picker-toolbar").hidden = open;
    if (open) {
      $("picker-name").value = "";
      $("picker-name").focus();
    }
    updateControls();
  }

  function folderButton(label, path, sidebar = false) {
    const b = node("button", sidebar ? "picker-place" : "picker-row");
    b.type = "button";
    b.title = path || "此电脑";
    if (!sidebar) {
      const icon = node("span","picker-folder-icon");
      icon.setAttribute("aria-hidden","true");
      b.append(icon);
    }
    b.append(node("span", "picker-entry-name", label));
    if (sidebar) {
      const active = path ? listing.path.toLowerCase().startsWith(path.toLowerCase()) : !listing.path;
      if (active) b.classList.add("active");
    } else {
      const arrow = node("span","picker-arrow","›");
      arrow.setAttribute("aria-hidden","true");
      b.append(arrow);
    }
    b.onclick = () => load("list", {path});
    return b;
  }

  function display(data) {
    listing = data;
    address.value = data.path;
    const places = $("picker-places"), list = $("picker-list");
    places.replaceChildren(folderButton("此电脑","",true));
    data.drives.forEach(drive => places.append(folderButton(drive,drive,true)));
    $("picker-list-title").textContent = data.path ? "子文件夹" : "可用磁盘";
    const items = data.path
      ? data.folders.map(name => folderButton(name, data.path.replace(/[\\/]$/, "") + "\\" + name))
      : data.drives.map(drive => folderButton(drive, drive));
    list.replaceChildren(...items);
    if (!items.length) list.append(node("div","picker-empty",data.path ? "此文件夹下没有子文件夹" : "没有可用磁盘，可在上方输入路径。"));
    list.scrollTop = 0;
    editName(false);
  }

  async function load(action, data) {
    if (busy || !dialog.open) return false;
    const token = session;
    busy = true;
    updateControls();
    message(action === "create" ? "正在创建文件夹…" : "正在读取目录…");
    try {
      const response = await fetch("/studio/api/folders/" + action, {
        method: "POST", headers: {"Content-Type":"application/json", "X-Voice-Studio":"1"},
        body: JSON.stringify(data),
      });
      const result = await response.json();
      if (!response.ok) throw Object.assign(new Error(result.error || "读取文件夹失败。"), {status:response.status});
      if (token !== session || !dialog.open) return false;
      display(result);
      message(action === "create" ? "已进入新建文件夹，可直接确认。" : "");
      return true;
    } catch (e) {
      if (token === session && dialog.open) {
        message(e.status === 404 ? "请重新启动配音服务以启用新版文件夹选择器。" : e.message, true);
        if (action === "create") $("picker-name").focus();
      }
      return false;
    } finally {
      if (token === session) { busy = false; updateControls(); }
    }
  }

  async function openPicker(button) {
    const token = ++session;
    target = $(button.dataset.browse);
    listing = null;
    busy = false;
    address.value = target.value.trim();
    $("picker-places").replaceChildren();
    $("picker-list").replaceChildren();
    $("picker-list-title").textContent = "子文件夹";
    $("picker-title").textContent = button.dataset.pickerTitle ||
      (button.dataset.browse === "directory" ? "选择音频储存文件夹" : button.dataset.browse === "output" ? "选择音色储存文件夹" : "选择软件数据目录");
    editName(false);
    dialog.showModal();
    const initial = address.value;
    if (!await load("list",{path:initial}) && initial && token === session && dialog.open) {
      const reason = feedback.textContent;
      if (await load("list",{path:""})) message(reason,true);
    }
  }

  document.querySelectorAll("[data-browse]").forEach(b => b.onclick = () => openPicker(b));
  dialog.querySelectorAll("[data-close]").forEach(b => b.onclick = () => dialog.close());
  $("picker-navigate").onsubmit = e => {
    e.preventDefault();
    load("list",{path:address.value.trim()});
  };
  address.oninput = () => { editName(false); message(""); };
  $("picker-up").onclick = () => load("list",{path:listing.parent});
  $("picker-new").onclick = () => { editName(true); message(""); };
  $("picker-dismiss").onclick = () => { editName(false); message(""); $("picker-new").focus(); };
  $("picker-create").onsubmit = e => {
    e.preventDefault();
    load("create",{path:listing.path, name:$("picker-name").value});
  };
  $("picker-choose").onclick = async () => {
    const token = session;
    if (!await load("list",{path:address.value.trim()}) || token !== session || !listing.path) return;
    target.value = listing.path;
    target.dispatchEvent(new Event("input",{bubbles:true}));
    target.dispatchEvent(new Event("change",{bubbles:true}));
    dialog.close();
  };
  dialog.addEventListener("close", () => { session++; busy = false; });
  dialog.addEventListener("cancel", e => {
    if (!editor.hidden && !busy) {
      e.preventDefault();
      $("picker-dismiss").click();
    }
  });
})();
