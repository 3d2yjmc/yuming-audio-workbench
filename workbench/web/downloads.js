(() => {
  'use strict';
  const input = document.getElementById('ym-download-directory');
  const browse = document.getElementById('ym-download-browse');
  const status = document.getElementById('ym-download-status');
  const resultLinks = '.result-box a[download]';
  let folder = '', ready = false, revision = 0, rejected = false;
  const activeButtons = new WeakSet();

  async function request(route, data) {
    const options = data === undefined ? {} : {
      method: 'POST', headers: {'Content-Type': 'application/json', 'X-Voice-Studio': '1'},
      body: JSON.stringify(data),
    };
    const response = await fetch('/studio/api/downloads/' + route, {...options, cache:'no-store'});
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || '音频下载失败。');
    return result;
  }
  function syncButton(button) {
    button.disabled = !ready || activeButtons.has(button);
    if (!ready) button.title = '请先选择有效的音频下载位置';
    else button.title = '下载到 ' + folder;
  }
  function syncButtons() {
    document.querySelectorAll('.ym-audio-save').forEach(syncButton);
  }
  function applyLocation(result) {
    folder = result.path;
    input.value = folder;
    input.title = folder;
    ready = result.valid;
    status.textContent = folder && !ready ? '下载文件夹已失效，请重新选择。' : '';
    syncButtons();
  }
  async function refresh() {
    if (browse.disabled || rejected) return;
    const token = ++revision;
    try {
      const result = await request('location');
      if (token === revision) applyLocation(result);
    } catch (error) {
      if (token !== revision) return;
      ready = false; syncButtons(); status.textContent = error.message;
    }
  }
  input.addEventListener('change', async () => {
    ++revision;
    ready = false; rejected = false; browse.disabled = true;
    status.textContent = '正在检查下载位置…';
    syncButtons();
    try { applyLocation(await request('location', {path:input.value})); }
    catch (error) { rejected = true; status.textContent = error.message; }
    finally { browse.disabled = false; }
  });

  async function save(button, source, filename) {
    if (!ready || activeButtons.has(button)) return;
    const path = folder;
    activeButtons.add(button); syncButton(button);
    let notice = button.parentElement.querySelector(':scope > .ym-save-notice');
    if (!notice) {
      notice = document.createElement('span');
      notice.className = 'ym-save-notice'; notice.setAttribute('role','status');
      button.parentElement.append(notice);
    }
    notice.textContent = '正在保存音频…';
    try {
      const result = await request('save', {path, source, filename});
      notice.textContent = '已保存到 ' + result.file;
    } catch (error) {
      notice.textContent = error.message;
      await refresh();
    } finally { activeButtons.delete(button); syncButton(button); }
  }

  // The base application updates these anchors on every job poll and also moves
  // its result panel into Dialogue. Keep those anchors for the native renderer.
  function addButton(link) {
    if (link.nextElementSibling?.classList.contains('ym-audio-save')) return;
    const button = document.createElement('button');
    button.type = 'button'; button.className = link.className + ' ym-audio-save';
    for (const child of link.childNodes) button.append(child.cloneNode(true));
    if (link.hasAttribute('aria-label')) button.setAttribute('aria-label',link.getAttribute('aria-label'));
    button.onclick = () => save(button, link.getAttribute('href'), link.download);
    syncButton(button); link.after(button);
  }
  for (const id of ['result-box','audio-import-result-box','view-audio-edit']) {
    const container = document.getElementById(id);
    container.querySelectorAll(resultLinks).forEach(addButton);
    new MutationObserver(records => {
      for (const record of records) for (const item of record.addedNodes) {
        if (item.nodeType !== Node.ELEMENT_NODE) continue;
        if (item.matches(resultLinks)) addButton(item);
        else item.querySelectorAll(resultLinks).forEach(addButton);
      }
    }).observe(container, {childList:true, subtree:true});
  }
  const cropped = document.getElementById('audio-import-download');
  cropped.onclick = () => save(cropped, cropped.dataset.source, cropped.dataset.filename);
  refresh();
  window.addEventListener('focus', refresh);
  document.addEventListener('drama:viewchange', refresh);
})();
