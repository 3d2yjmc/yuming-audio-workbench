"use strict";

class TakeWave {
  constructor(card) {
    this.card = card;
    this.box = q(card.el,".wave-editor");
    this.audio = q(card.el,"audio");
    this.track = q(this.box,".wave-track");
    this.message = q(this.box,".wave-message");
    this.take = 0;
    this.observer = new IntersectionObserver(entries => {
      this.visible = entries[0].isIntersecting;
      if (this.visible) this.load();
    }, {rootMargin:"250px"});
    this.observer.observe(card.el);
    this.resize = new ResizeObserver(() => this.draw());
    this.resize.observe(this.track);
    this.track.onpointerdown = e => this.pointer(e);
    this.track.onpointermove = e => {
      if (this.drag && this.track.hasPointerCapture(e.pointerId)) this.bound(this.drag,this.frameAt(e));
    };
    this.track.onlostpointercapture = () => { this.drag = ""; };
    this.box.querySelectorAll(".wave-handle").forEach(b => b.onkeydown = e => {
      if (!this.meta || this.working || !["ArrowLeft","ArrowRight"].includes(e.key)) return;
      e.preventDefault();
      const side = b.classList.contains("start") ? "first" : "last";
      this.bound(side,this[side] + (e.key === "ArrowLeft" ? -1 : 1)*Math.max(1,Math.round(this.meta.rate*(e.shiftKey ? 1 : .05))));
    });
    q(this.box,".wave-play").onclick = () => this.play();
    q(this.box,".wave-speed").onclick = e => {
      const speeds = [1,1.25,1.5,2,.75];
      this.audio.playbackRate = speeds[(speeds.indexOf(this.audio.playbackRate)+1)%speeds.length];
      e.target.textContent = this.audio.playbackRate + "×";
    };
    q(this.box,".wave-trim").onclick = () => this.trim();
    q(this.box,".wave-cancel").onclick = () => {
      this.audio.pause(); this.first=0; this.last=this.meta.frames; this.audio.currentTime=0;
      this.message.textContent=""; this.render(); validateNames();
    };
    this.audio.addEventListener("play", () => { this.tick(); this.render(); });
    this.audio.onpause = () => { cancelAnimationFrame(this.raf); this.render(); };
    this.audio.ontimeupdate = () => {
      if (!this.audio.paused && this.meta && this.audio.currentTime*this.meta.rate >= this.last) {
        this.audio.pause();
        this.audio.currentTime=this.last/this.meta.rate;
      }
      this.position();
    };
  }

  get changed() { return Boolean(this.meta && (this.first || this.last !== this.meta.frames)); }

  select(take) {
    if (take === this.take) return;
    this.audio.pause(); this.take=take; this.meta=null; this.pending=null; this.drag="";
    this.first=0; this.last=0; this.working=false; this.box.hidden=!take;
    this.audio.playbackRate=1; q(this.box,".wave-speed").textContent="1×";
    this.route=roleURL(this.card)+"audio/"+take;
    if (take) this.audio.src="/studio/api/"+this.route;
    this.message.textContent=take ? "正在读取波形…" : "";
    this.draw(); this.render();
    if (this.visible) this.load();
  }

  async load() {
    if (!this.take || this.meta || this.pending) return;
    const key=this.take;
    this.pending=key;
    try {
      const data=await api(this.route+"/wave");
      if (this.take!==key) return;
      if (!data.frames) throw Error("音频为空。");
      this.meta=data; this.first=0; this.last=data.frames; this.message.textContent="";
      this.draw(); this.render();
    } catch(e) { if(this.take===key) this.message.textContent=e.message+" 点播放可重试。"; }
    finally { if(this.pending===key) this.pending=null; }
  }

  draw() {
    const canvas=q(this.box,"canvas"), width=this.track.clientWidth;
    if (!width) return;
    const height=this.track.clientHeight, scale=devicePixelRatio || 1;
    canvas.width=Math.round(width*scale); canvas.height=Math.round(height*scale);
    const ctx=canvas.getContext("2d"); ctx.scale(scale,scale);
    if (!this.meta) return;
    const peaks=this.meta.peaks, step=width/peaks.length, max=Math.max(.002,...peaks);
    ctx.fillStyle="#6a788c";
    peaks.forEach((p,i) => {
      const h=Math.max(1,p/max*(height-10));
      ctx.fillRect(i*step,(height-h)/2,Math.max(1,step*.7),h);
    });
  }

  render() {
    const data=this.meta;
    const pct=frame => (data ? 100*frame/data.frames : 0)+"%";
    const selection=q(this.box,".wave-selection");
    selection.style.left=pct(this.first); selection.style.right=pct(data ? data.frames-this.last : 0);
    for (const [selector,value] of [[".start",this.first],[".end",this.last]]) {
      const handle=q(this.box,selector);
      handle.style.left=pct(value); handle.disabled=!data || this.working;
      handle.setAttribute("aria-valuemin","0");
      handle.setAttribute("aria-valuemax",String(data?.frames || 0));
      handle.setAttribute("aria-valuenow",String(value));
      handle.setAttribute("aria-valuetext",(data ? value/data.rate : 0).toFixed(2)+" 秒");
    }
    q(this.box,".wave-trim").disabled=!this.changed || this.working;
    q(this.box,".wave-cancel").disabled=!this.changed || this.working;
    q(this.box,".wave-play").textContent=this.audio.paused ? "播放" : "暂停";
    q(this.box,".wave-length").textContent=data ? "选中 "+((this.last-this.first)/data.rate).toFixed(2)+" 秒" : "";
    this.position();
  }

  position() {
    const data=this.meta;
    if (!data) { q(this.box,".wave-position").textContent=""; return; }
    const time=this.audio.currentTime || 0;
    q(this.box,".wave-cursor").style.left=Math.min(100,time*data.rate/data.frames*100)+"%";
    q(this.box,".wave-position").textContent=(this.first/data.rate).toFixed(2)+" – "+(this.last/data.rate).toFixed(2)+" 秒";
  }

  frameAt(e) {
    const rect=this.track.getBoundingClientRect();
    return Math.max(0,Math.min(this.meta.frames,Math.round((e.clientX-rect.left)/rect.width*this.meta.frames)));
  }
  pointer(e) {
    if (!this.meta || this.working || e.button!==0) return;
    const handle=e.target.closest(".wave-handle");
    if (!handle) {
      this.audio.currentTime=Math.min(this.last,Math.max(this.first,this.frameAt(e)))/this.meta.rate;
      return;
    }
    e.preventDefault(); handle.focus(); this.audio.pause();
    this.drag=handle.classList.contains("start") ? "first" : "last";
    this.track.setPointerCapture(e.pointerId);
  }
  bound(side,frame) {
    this.audio.pause();
    if(side==="first") this.first=Math.max(0,Math.min(this.last-1,frame));
    else this.last=Math.min(this.meta.frames,Math.max(this.first+1,frame));
    this.audio.currentTime=this.first/this.meta.rate;
    this.message.textContent=""; this.render(); validateNames();
  }

  tick() {
    cancelAnimationFrame(this.raf);
    if(this.audio.paused || !this.meta) return;
    if(this.audio.currentTime*this.meta.rate>=this.last) { this.audio.pause(); return; }
    this.position(); this.raf=requestAnimationFrame(() => this.tick());
  }
  async play() {
    if(!this.meta) await this.load();
    if(!this.meta) return;
    if(!this.audio.paused) { this.audio.pause(); return; }
    const frame=this.audio.currentTime*this.meta.rate;
    if(frame<this.first || frame>=this.last-1) this.audio.currentTime=this.first/this.meta.rate;
    try { await this.audio.play(); } catch(e) { this.message.textContent="播放失败："+e.message; }
  }
  async trim() {
    if(!this.changed || this.working) return;
    const source=this.take;
    this.working=true; this.audio.pause(); this.render();
    try {
      const result=await api(this.route+"/trim",{first:this.first,last:this.last});
      if (!this.box.isConnected || this.take!==source) return;
      this.card.take=result.take;
      await refresh();
      if(this.card.row.takes.some(t=>t.id===result.take)){
        this.card.take=result.take; updateCard(this.card,this.card.row,false); validateNames();
      }
      toast("已生成裁剪版，可试听并保存音频");
    } catch(e) { this.message.textContent=e.message; }
    finally { this.working=false; this.render(); }
  }
  dispose() {
    this.take=0; this.audio.pause(); this.observer.disconnect(); this.resize.disconnect();
    cancelAnimationFrame(this.raf);
  }
}
