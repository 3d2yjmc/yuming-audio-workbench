"use strict";
const $ = id => document.getElementById(id);
const targetField = $("target");
const targetEditor = ScriptEditor.mount(targetField);
targetEditor.view.contentDOM.setAttribute("aria-labelledby","target-label");
function resetTarget() {
  targetField.value = "";
  targetEditor.reset();
}
window.addEventListener("storage", event => {
  if (event.key === "drama3.ui.language") I18n.setLocale(event.newValue, false);
});
document.addEventListener("drama:languagechange", () => ScriptEditor.translate());
const node = (tag, cls, text) => {
  const element = document.createElement(tag);
  if (cls) element.className = cls;
  if (text !== undefined) element.textContent = text;
  return element;
};
async function api(route, data) {
  const options = data === undefined ? {} : {method:"POST",headers:{"Content-Type":"application/json","X-Voice-Studio":"1"},body:JSON.stringify(data)};
  const response=await fetch("/studio/api/"+route,{...options,cache:"no-store"});
  const value=await response.json();
  if (!response.ok) throw Error(value.error || "操作失败");
  return value;
}
let state={}, first=0, last=0, importing=false, sequence=0, waveKey="", resultKey="", actionBusy=false;
const chosen=new Set();
const voice=$("voice");
const notice=text=>{$("notice").textContent=text;};
function pathFor(type,item) {
  return "/studio/api/film/"+type+"/"+state.id+"/"+item+"?v="+state.revision;
}
function chosenControls() {
  $("chosen").textContent=chosen.size ? "已选 "+chosen.size+" 个版本" : "勾选版本后保存";
  for(const id of ["save","send"]) $(id).disabled=!chosen.size || actionBusy;
}
StudioAudio.enhance($("wave"));
function syncSelection() {
  const range = StudioAudio.selection(voice);
  const {rate, frames} = state;
  if (!rate || !frames) return;
  first = range ? Math.min(frames, Math.round(range.start * rate)) : 0;
  last = range ? Math.min(frames, Math.round(range.end * rate)) : frames;
  for (const [id, frame] of [["first", first], ["last", last]]) {
    const field = $(id);
    field.max = frames / rate;
    if (document.activeElement !== field) field.value = (frame / rate).toFixed(2);
  }
  $("length").textContent = range ? "选中 " + ((last-first)/rate).toFixed(2) + " 秒" : "尚未框选";
  $("crop").disabled = actionBusy || !!state.busy || !range || first >= last || (first === 0 && last === frames);
}
voice.addEventListener("drama:selectionchange", syncSelection);
for (const id of ["first","last"]) $(id).onchange = () => {
  const value = $(id).valueAsNumber;
  if (!state.rate || !Number.isFinite(value)) return;
  voice.pause();
  const frame = Math.round(value * state.rate);
  const a = id === "first" ? Math.max(0, Math.min(last-1, frame)) : first;
  const b = id === "last" ? Math.min(state.frames, Math.max(a+1, frame)) : last;
  StudioAudio.setSelection(voice, a/state.rate, b/state.rate, {emit:true});
  $(id).value = ((id==="first" ? first : last)/state.rate).toFixed(2);
};
function displayResults() {
  const rows=state.results||[];
  const key=state.id+"|"+JSON.stringify(rows);
  if(key!==resultKey) {
    resultKey=key;
    const pane=$("results");pane.replaceChildren();
    if(!rows.length) pane.append(node("p","empty-results","生成的修改版会按最新顺序显示在这里。"));
    for(const r of rows) {
      const box=node("article","result"),label=node("label"),check=node("input");check.type="checkbox";check.checked=chosen.has(r.id);
      check.onchange=()=>{if(check.checked)chosen.add(r.id);else chosen.delete(r.id);chosenControls();};
      label.append(check,node("b","","修改版 "+r.number),node("small","",r.duration.toFixed(2)+" 秒"));
      const audio=node("audio");audio.controls=true;audio.preload="none";audio.src=pathFor("audio",r.id);
      box.append(label,node("p","",r.text),audio);
      if(r.saved)box.append(node("p","saved",r.saved+(r.imported?" · 已导入剪映（+20 dB）":" · 已保存")));
      if(r.uncertain)box.append(node("p","saved","请核对剪映时间线，此版本的上次导入尚未确认。"));
      pane.append(box);
    }
    $("count").textContent=rows.length+" 个版本";
  }
  chosenControls();
}
async function refresh() {
  const serial=++sequence;
  const visible=!document.hidden && (!window.frameElement || !window.frameElement.hidden) && !importing;
  const incoming=await api("film/"+(visible?"view":"state"));
  if(serial!==sequence)return;
  if(incoming.id!==state.id) {
    chosen.clear();voice.pause();waveKey="";
    for(const id of ["original","direction"])$(id).value="";
    resetTarget();
    $("area").value="whole";scopeChanged();importing=false;notice("");
  }
  state=incoming;
  $("desk").hidden=!state.id||importing;$("setup").hidden=!!state.id&&!importing;
  $("switch").hidden=!state.id||importing;$("dismiss").hidden=!state.id;
  if(!state.id)return;
  $("file-title").textContent=state.name;
  $("location").textContent="项目储存位置　"+state.output;
  $("stage").textContent=state.busy||state.message||"";
  $("retry").hidden=state.stage!=="error";$("controls").hidden=$("edit-panes").hidden=state.stage!=="ready";
  for(const id of ["generate","restore","crop","asr"])$(id).disabled=actionBusy||!!state.busy;
  displayResults();
  const key=state.id+":"+state.revision;
  if(state.stage==="ready"&&waveKey!==key) {
    waveKey=key;
    voice.pause();
    StudioAudio.clearSelection(voice);
    voice.dataset.waveUrl=pathFor("wave","source");
    voice.src=pathFor("audio","source");
  }
  syncSelection();
}
const payload=()=>({id:state.id,revision:state.revision});
async function run(operation) {
  if(actionBusy)return;
  actionBusy=true;chosenControls();notice("");
  const which=state.id;
  try{const message=await operation();if(which===state.id&&message)notice(message);}
  catch(e){if(which===state.id)notice(e.message);}
  finally{actionBusy=false;await refresh().catch(e=>notice(e.message));}
}
for(const action of ["crop","restore","retry"]) $(action).onclick=()=>run(async()=>{
  await api("film/"+action,{...payload(),first,last});
  if(action!=="retry"){$("original").value="";resetTarget();}
});
function scopeChanged(){
  const segment=$("area").value==="segment";
  $("direction").hidden=$("direction-label").hidden=segment;
  $("target").placeholder=segment?"输入波形选区内的新台词":"输入整段修改后的台词";
  targetEditor.sync();
}
$("area").onchange=scopeChanged;
$("generate").onclick=()=>run(async()=>{
  if(!$("original").value.trim()||!$("target").value.trim())throw Error("请填写原人声台词和修改后的台词。");
  if($("area").value==="segment" && (!StudioAudio.selection(voice) || first>=last)) throw Error("请先在波形上拖出要修改的选区。");
  await api("film/generate",{...payload(),original:$("original").value,text:$("target").value,
    direction:$("direction").value,segment:$("area").value==="segment",first,last});
});
$("asr").onclick=()=>run(async()=>{
  const key=waveKey,previous=$("original").value;
  let task=await api("film/transcribe",payload());notice("正在识别人声台词…");
  while(["queued","running"].includes(task.status)&&waveKey===key) {
    await new Promise(r=>setTimeout(r,550));const response=await fetch("/api/transcriptions/"+task.id);
    if(!response.ok)throw Error("识别任务中断，请重试。");task=await response.json();
  }
  if(waveKey!==key)return;
  if(task.status!=="complete")throw Error(task.error||"语音识别暂不可用，可以手动填写原台词。");
  if($("original").value===previous){
    $("original").value=task.result.text;
    if(!targetField.value){targetField.value=task.result.text;targetEditor.sync();}
  }
  return "台词识别完成。";
});
for(const [id,action] of [["save","save"],["send","import"]])$(id).onclick=()=>run(async()=>{
  const retry=action==="import" && state.results.some(r=>chosen.has(r.id)&&r.uncertain);
  if(retry && !confirm("上次导入可能已经加入音轨。确认已检查剪映时间线，仍要重新导入吗？"))return "";
  const res=await api("film/"+action,{...payload(),items:[...chosen],allow_retry:retry});
  return (action==="save"?"已保存　":"已保存并导入剪映　")+res.files.join("、");
});
$("switch").onclick=()=>{importing=true;voice.pause();refresh().catch(e=>notice(e.message));};
$("dismiss").onclick=()=>{importing=false;refresh().catch(e=>notice(e.message));};
$("import-form").onsubmit=async e=>{
  e.preventDefault();const file=$("media").files[0];if(!file)return;
  $("upload").disabled=true;notice("正在导入素材…");
  try {
    const out=$("directory").value.trim();const response=await fetch("/studio/api/film/upload",{method:"POST",body:file,
      headers:{"X-Voice-Studio":"1","X-Film-Name":encodeURIComponent(file.name),"X-Film-Output":encodeURIComponent(out)}});
    const value=await response.json();if(!response.ok)throw Error(value.error||"导入失败");
    localStorage.setItem("ym.film.directory",out);importing=false;await refresh();
  }catch(error){notice(error.message);}finally{$("upload").disabled=false;}
};
$("directory").value=localStorage.getItem("ym.film.directory")||"";
document.querySelectorAll("[data-close]").forEach(b=>b.onclick=()=>b.closest("dialog").close());
refresh().catch(e=>notice(e.message));
setInterval(()=>refresh().catch(e=>notice(e.message)),1000);
