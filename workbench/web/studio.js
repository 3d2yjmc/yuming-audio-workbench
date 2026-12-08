"use strict";
const $ = id => document.getElementById(id);
const q = (el, selector) => el.querySelector(selector);
const field = (el, key) => q(el, '[data-field="' + key + '"]');
let catalog, project, current = "", pageEpoch = 0, pollSerial = 0, selected = 0;
let cards = new Map(), toastTimer, previewTimer, previewSeq = 0, replaceAction;
const fields = ["control", "target", "name"];

async function api(route, data) {
  const options = data === undefined ? {} : {method:"POST", headers:{"Content-Type":"application/json","X-Voice-Studio":"1"},body:JSON.stringify(data)};
  const response = await fetch("/studio/api/" + route, {...options, cache:"no-store"});
  if (!response.ok) {
    const msg = await response.json().catch(() => ({}));
    const error = new Error(msg.error || "操作失败（" + response.status + "）");
    error.status = response.status;
    throw error;
  }
  return response.json();
}
function toast(message) {
  $("toast").textContent = message;
  $("toast").hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => $("toast").hidden = true, 4200);
}
function node(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text !== undefined) e.textContent = text;
  return e;
}
function applyCatalog(data) {
  catalog = data;
  $("studio-version").textContent = data.version || "";
  $("first-location").hidden = Boolean(data.root);
  $("first-root").value = data.root || data.suggested;
  $("projects").replaceChildren();
  if (!data.projects.length) $("projects").append(node("p","empty","暂无项目。创建后，可在这里重新打开。"));
  for (const p of data.projects) {
    const b = node("button","project-row");
    b.append(node("b","",p.name),node("span","",p.count + " 个角色　→"));
    b.onclick = () => navigate(p.id);
    $("projects").append(b);
  }
  if (data.warning) toast(data.warning);
}
async function refreshLibrary() { applyCatalog(await api("library")); }

document.querySelectorAll("[data-close]").forEach(b => b.onclick = () => b.closest("dialog").close());
$("new").onclick = () => { $("project-name").focus(); $("new-panel").scrollIntoView({block:"nearest"}); };
$("import").onclick = () => $("upload").click();
$("upload").onchange = async () => {
  try {
    const file = $("upload").files[0];
    if (!file) return;
    const bytes = await file.arrayBuffer();
    const bom = new Uint8Array(bytes,0,Math.min(2,bytes.byteLength));
    let encoding = bom[0] === 255 && bom[1] === 254 ? "utf-16le" : bom[0] === 254 && bom[1] === 255 ? "utf-16be" : "utf-8";
    try { $("raw").value = new TextDecoder(encoding,{fatal:true}).decode(bytes); }
    catch { $("raw").value = new TextDecoder("gb18030").decode(bytes); }
    $("raw").dispatchEvent(new Event("input"));
  } catch (e) { toast(e.message); }
  finally { $("upload").value = ""; }
};
$("raw").oninput = () => {
  const seq = ++previewSeq;
  clearTimeout(previewTimer);
  $("create-error").textContent = "";
  $("preview").textContent = $("raw").value.trim() ? "正在识别角色…" : "支持粘贴文本，或导入 UTF-8、GBK 编码的 TXT。";
  if (!$("raw").value.trim()) return;
  previewTimer = setTimeout(async () => {
    try {
      const data = await api("preview",{text:$("raw").value});
      if (seq === previewSeq) $("preview").textContent = "已识别 " + data.count + " 个角色 · " + data.first.split(/[-—]/)[0] + (data.count > 1 ? " 至 " + data.last.split(/[-—]/)[0] : "");
    } catch (e) { if (seq === previewSeq) $("preview").textContent = e.message; }
  },280);
};
$("create-form").onsubmit = async event => {
  event.preventDefault();
  $("create").disabled = true;
  try {
    const result = await api("projects",{name:$("project-name").value,output:$("output").value,
      text:$("raw").value,root:catalog.root || $("first-root").value});
    $("create-form").reset();
    $("raw").dispatchEvent(new Event("input"));
    await refreshLibrary();
    await navigate(result.id);
  } catch (e) { $("create-error").textContent = e.message; }
  finally { $("create").disabled = false; }
};
$("settings").onclick = () => {
  if (!catalog) return;
  $("location").value = catalog.root || catalog.suggested;
  $("location-error").textContent = "";
  $("location-dialog").showModal();
};
$("location-form").onsubmit = async event => {
  event.preventDefault();
  try {
    await flushAll();
    const data = await api("library",{path:$("location").value});
    applyCatalog(data); $("location-dialog").close();
    await navigate(""); toast("已打开数据目录");
  } catch (e) { $("location-error").textContent = e.message; }
};
const roleURL = c => "projects/" + c.pid + "/roles/" + c.id + "/";
function values(c) { return Object.fromEntries(fields.map(k => [k,field(c.el,k).value])); }
function dirty(c) { return fields.some(k => field(c.el,k).value !== c.base[k]); }
async function flush(c) {
  clearTimeout(c.timer);
  if (c.saving) {
    await c.saving;
    return flush(c);
  }
  if (!dirty(c)) return;
  const data = values(c);
  q(c.el,".draft").textContent = "正在保存修改…";
  c.saving = api(roleURL(c) + "edit",{...data,revision:c.revision}).then(result => {
    c.revision = result.revision;
    c.base = data;
    q(c.el,".draft").textContent = "修改已保存";
  }).catch(e => {
    q(c.el,".draft").textContent = e.message;
    throw e;
  }).finally(() => { c.saving = null; });
  await c.saving;
  if (dirty(c)) return flush(c);
}
async function flushAll() {
  await Promise.all([...cards.values()].filter(c => dirty(c) || c.saving).map(flush));
}
async function navigate(id) {
  try {
    await flushAll();
    location.hash = id ? "p=" + id : "";
    if (current !== id) await loadPage(id);
  } catch(e) { toast(e.message); }
}
$("back").onclick = () => navigate("");
function hashProject() { return new URLSearchParams(location.hash.slice(1)).get("p") || ""; }
window.addEventListener("hashchange",async () => {
  const id = hashProject();
  if (id === current) return;
  try { await flushAll(); await loadPage(id); }
  catch(e) { history.replaceState(null,"",location.pathname + (current ? "#p=" + current : "")); toast(e.message); }
});
window.addEventListener("beforeunload",e => {
  if ([...cards.values()].some(c => c.saving || dirty(c))) { e.preventDefault(); e.returnValue = ""; }
});
async function loadPage(id) {
  pageEpoch++; pollSerial++;
  for (const c of cards.values()) { clearTimeout(c.timer); c.wave.dispose(); }
  cards = new Map(); current = id; project = null; selected = 0;
  $("role-list").replaceChildren(); $("cards").replaceChildren(); $("search").value = "";
  $("home").hidden = Boolean(id); $("work").hidden = !id; window.scrollTo(0,0);
  if (id) {
    try { await refresh(); }
    catch(e) {
      current = ""; history.replaceState(null,"",location.pathname); await loadPage(""); toast(e.message);
    }
  } else await refreshLibrary();
}
function showRole(c) {
  selected = c.id;
  for (const item of cards.values()) item.link.classList.toggle("selected",item.id === selected);
  c.el.scrollIntoView({block:"start",behavior:"instant"});
}
function addCard(r) {
  const el = $("card-template").content.firstElementChild.cloneNode(true);
  const link = node("button","role-link");
  const name = r.identity.split(/\s*[-—–－]\s*/,1)[0];
  const desc = r.identity.slice(name.length).replace(/^\s*[-—–－]\s*/,"");
  const seq = String(r.seq).padStart(2,"0");
  link.append(node("span","seq",seq),node("span","",name),node("span","dot"));
  const c = {el,link,pid:current,id:r.id,base:{},revision:r.revision,take:0,latest:0,versionKey:""};
  c.wave = new TakeWave(c);
  fields.forEach(k => { c.base[k] = r[k]; field(el,k).value = r[k]; });
  q(el,".role-title").textContent = name;
  q(el,".identity").textContent = desc;
  q(el,".number").textContent = seq;
  link.onclick = () => showRole(c);
  fields.forEach(k => field(el,k).oninput = () => {
    q(el,".draft").textContent = "有待保存的修改";
    clearTimeout(c.timer); c.timer = setTimeout(() => flush(c).catch(e => toast(e.message)),450);
    if (k === "name") { updateAudioStatus(c); validateNames(); }
  });
  el.querySelectorAll("[data-action]").forEach(b => b.onclick = () => action(c,b.dataset.action));
  q(el,".versions").onchange = e => { c.take = Number(e.target.value); updateCard(c,c.row,false); validateNames(); };
  q(el,"audio").onplay = () => { for (const other of cards.values()) if (other !== c) q(other.el,"audio").pause(); };
  $("cards").append(el); $("role-list").append(link); cards.set(r.id,c);
  return c;
}
function updateAudioStatus(c) {
  const r = c.row;
  const saved = c.take > 0 && c.take === r.saved_take && field(c.el,"name").value === r.saved_name;
  const state = saved ? "saved" : c.take ? "pending" : "empty";
  const label = {empty:"未生成", pending:"待保存", saved:"已保存"}[state];
  const activity = r.running ? "正在生成" : r.position ? "排队第 " + r.position + " 位" : r.error ? "生成失败" : "";
  const badge = q(c.el,".status");
  badge.textContent = activity ? label + " · " + activity : label;
  badge.dataset.audioState = state;
  c.link.dataset.audioState = state;
  c.link.title = r.identity + " · " + badge.textContent;
  c.link.setAttribute("aria-label", r.seq + " " + c.link.title);
  q(c.el,".save").textContent = saved ? "已保存音频" : "保存音频";
}
function updateCard(c,r,fromServer=true) {
  const opening = !c.row;
  c.row = r;
  const el = c.el, takes = r.takes, busy = r.position > 0 || r.running;
  if (fromServer && !dirty(c) && !c.saving && r.revision > c.revision) {
    fields.forEach(k => { c.base[k] = r[k]; field(el,k).value = r[k]; });
    c.revision = r.revision;
  }
  const latest = takes[0]?.id || 0;
  if (latest !== c.latest) {
    c.latest = latest;
    if (!c.wave.changed && !c.wave.working) {
      const openSaved = opening && r.saved_name === r.name && takes.some(t => t.id === r.saved_take);
      c.take = openSaved ? r.saved_take : latest;
    }
  }
  const versionKey = takes.map(t => t.id).join(",");
  const versions = q(el,".versions");
  if (versionKey !== c.versionKey) {
    versions.replaceChildren(...takes.map((t,i) => new Option("试音 " + (takes.length-i) + (t.trimmed_from ? " · 裁剪" : ""),t.id)));
    c.versionKey = versionKey;
  }
  versions.hidden = takes.length < 2; versions.value = c.take;
  c.wave.select(c.take);
  q(el,".no-audio").hidden = Boolean(c.take);
  const chosen = takes.find(t => t.id === c.take);
  const differs = chosen && (chosen.control !== field(el,"control").value || chosen.target !== field(el,"target").value);
  q(el,".take-note").textContent = differs ? "此试音使用较早的描述或台词。" : "";
  updateAudioStatus(c);
  const generate = q(el,".queue");
  generate.disabled = busy || Boolean(c.acting);
  generate.textContent = r.running ? "正在生成…" : r.position ? "排队生成中" : c.take ? "重新生成" : "生成音色";
  for (const k of ["priority","cancel"]) { q(el,"." + k).hidden = !r.position || r.running; }
  q(el,".failure").textContent = r.error ? "本次生成失败：" + r.error : "";
}
function validateNames() {
  const names = new Map();
  for (const c of cards.values()) {
    const name = field(c.el,"name").value.normalize("NFKC").trim().toLowerCase();
    names.set(name,(names.get(name) || 0) + 1);
  }
  for (const c of cards.values()) {
    const input = field(c.el,"name"), name = input.value.normalize("NFKC").trim().toLowerCase();
    let msg = "";
    if (!name) msg = "请填写导出文件名。";
    else if (names.get(name) > 1) msg = "导出名重复，请添加后缀再保存。";
    else if (/[<>:"/\\|?*\u0000-\u001f]/.test(input.value) || /[. ]$/.test(input.value) || /^\s/.test(input.value) || input.value.length > 100 || /^(con|prn|aux|nul|com[1-9]|lpt[1-9])(\.|$)/i.test(name)) msg = "请使用有效的 Windows 文件名。";
    q(c.el,".filename").classList.toggle("invalid",Boolean(msg));
    input.setAttribute("aria-invalid",String(Boolean(msg)));
    q(c.el,".name-note").textContent = msg;
    q(c.el,".save").disabled = Boolean(msg) || !c.take || Boolean(c.acting) || c.wave.changed;
  }
}
async function refresh() {
  if (!current) return;
  const serial = ++pollSerial, epoch = pageEpoch;
  const data = await api("projects/" + current);
  if (epoch !== pageEpoch || serial !== pollSerial) return;
  project = data;
  $("title").textContent = data.name;
  const count = data.roles.length, ready = data.roles.filter(r => r.takes.length).length;
  const busy = data.roles.filter(r => r.running || r.position).length;
  const saved = data.roles.filter(r => r.saved_take && r.saved_name === r.name).length;
  $("summary").textContent = count + " 个角色　·　已生成 " + ready + "　·　队列 " + busy + "　·　已保存 " + saved;
  $("progress-bar").style.width = (ready/count*100) + "%";
  $("batch").disabled = data.roles.every(r => r.takes.length || r.running || r.position);
  $("batch").title = "按导入顺序加入所有尚无试音的角色";
  data.roles.forEach(r => { const c = cards.get(r.id) || addCard(r); updateCard(c,r); });
  validateNames(); filterRoles();
}
function filterRoles() {
  const term = $("search").value.trim().toLowerCase();
  for (const c of cards.values()) c.link.hidden = ![c.row?.identity,field(c.el,"name").value,c.row?.seq].join(" ").toLowerCase().includes(term);
}
$("search").oninput = filterRoles;
async function exportTake(c,take,replace) {
  const data = await api(roleURL(c) + "save",{take,replace});
  if (data.confirm) {
    $("replace-path").textContent = data.file;
    replaceAction = () => exportTake(c,take,true);
    $("replace-dialog").showModal();
  } else toast("已保存到 " + data.file);
}
$("replace-yes").onclick = async () => {
  $("replace-dialog").close();
  try { await replaceAction(); await refresh(); } catch(e) { toast(e.message); }
};
async function action(c,what) {
  if (c.acting) return;
  c.acting = true; updateCard(c,c.row,false); validateNames();
  try {
    if (what === "save") { await flushAll(); await exportTake(c,c.take,false); }
    else {
      await flush(c);
      await api(roleURL(c) + what,{});
      toast({queue:"已加入生成队列",priority:"已移到等待队列首位",cancel:"已取消这条排队任务"}[what]);
    }
  } catch(e) { toast(e.message); }
  finally { c.acting = false; await refresh().catch(e => toast(e.message)); }
}
$("batch").onclick = async () => {
  $("batch").disabled = true;
  try {
    await flushAll();
    const data = await api("projects/" + current + "/batch",{});
    toast("已按顺序加入 " + data.count + " 个角色");
  } catch(e) { toast(e.message); }
  finally { await refresh().catch(e => toast(e.message)); }
};
async function poll() {
  try { if (current && !document.hidden) await refresh(); }
  catch(e) { $("summary").textContent = "暂时无法连接本地服务，正在重试…"; }
  finally { setTimeout(poll,1600); }
}
(async () => {
  try { await refreshLibrary(); if (hashProject()) await loadPage(hashProject()); }
  catch(e) { toast(e.message); }
  poll();
})();
