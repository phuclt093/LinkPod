/* LinkPod Hybrid Web Studio — Tải trực tiếp trên linkpod.pages.dev (Local Bridge 127.0.0.1:17890 / VPS API / Direct Media) */

(function () {
  const LOCAL_BRIDGE = 'http://127.0.0.1:17890';
  const LS_SERVER = 'linkpod_server_url';
  const LS_KEY = 'linkpod_server_key';
  const DIRECT_MEDIA_RE = /\.(mp4|webm|mkv|mp3|m4a|mov|ogg|wav|flac|aac|m4v)(\?|#|$)/i;

  const badgeEl = document.getElementById('webConnBadge');
  const urlInp = document.getElementById('webUrlInput');
  document.getElementById('clearLinks')?.addEventListener('click', () => {
    urlInp.value = '';
    urlInp.dispatchEvent(new Event('input', { bubbles: true }));
    urlInp.focus();
  });
  const qualitySel = document.getElementById('webQuality');
  const subsChk = document.getElementById('webSubs');
  const probeBtn = document.getElementById('webProbeBtn');
  const dlBtn = document.getElementById('webDownloadBtn');
  const previewBox = document.getElementById('webPreviewBox');
  const taskListEl = document.getElementById('webTaskList');
  const msgEl = document.getElementById('webMsg');
  const serverInp = document.getElementById('webServerUrl');
  const keyInp = document.getElementById('webServerKey');
  const saveSrvBtn = document.getElementById('webSaveServerBtn');
  const retryBtn = document.getElementById('webRetryConnBtn');

  if (!urlInp || !dlBtn) return;

  const autoSavedIds = new Set();

  function setMsg(text, isErr) {
    if (!msgEl) return;
    msgEl.textContent = text;
    msgEl.style.color = isErr ? '#fca5a5' : '#94a3b8';
  }

  function extractUrls(raw) {
    const matches = (raw || '').match(/https?:\/\/[^\s<>'"`]+/gi) || [];
    const seen = new Set();
    const out = [];
    for (const m of matches) {
      const u = m.replace(/[.,);\]]+$/, '');
      if (u && !seen.has(u)) { seen.add(u); out.push(u); }
    }
    return out;
  }

  async function ping(baseUrl, apiKey, timeoutMs) {
    const clean = (baseUrl || '').replace(/\/+$/, '');
    if (!clean) return null;
    const ctrl = new AbortController();
    const t = setTimeout(() => ctrl.abort(), timeoutMs || 1500);
    try {
      const headers = {};
      if (apiKey) headers['X-LinkPod-Key'] = apiKey;
      const resp = await fetch(`${clean}/api/ping`, { headers, signal: ctrl.signal });
      if (!resp.ok) return null;
      const d = await resp.json();
      if (d && d.ok) return Object.assign({ baseUrl: clean }, d);
    } catch (e) {} finally {
      clearTimeout(t);
    }
    return null;
  }

  async function apiFetch(backend, path, opts) {
    const headers = Object.assign({ 'Content-Type': 'application/json' }, (opts && opts.headers) || {});
    if (backend.apiKey) headers['X-LinkPod-Key'] = backend.apiKey;
    const resp = await fetch(`${backend.baseUrl}${path}`, { ...opts, headers, signal: AbortSignal.timeout(path === "/api/probe" ? 45000 : 12000) });
    if ([429, 503].includes(resp.status)) throw new Error('Máy chủ đang bận. Mở Desktop hoặc thử lại sau.');
    const data = await resp.json();
    if (!resp.ok || !data.ok) {
      throw new Error((data && data.error) || `HTTP ${resp.status}`);
    }
    return data;
  }

  function renderTasks(tasks, backend, taskListEl) {
    if (!taskListEl) return;
    if (!tasks || !tasks.length) {
      taskListEl.innerHTML = '';
      return;
    }
    taskListEl.innerHTML = '';
    for (const t of tasks) {
      const pct = Math.round((t.progress || 0) * 100);
      const card = document.createElement('div');
      card.className = 'lp-task-card';

      const top = document.createElement('div');
      top.className = 'lp-task-top';
      const title = document.createElement('strong');
      title.textContent = t.title || t.url;
      title.style.overflow = 'hidden';
      title.style.textOverflow = 'ellipsis';
      title.style.whiteSpace = 'nowrap';

      const badge = document.createElement('span');
      badge.className = 'lp-badge';
      if (t.status === 'done') badge.textContent = '✓ Hoàn tất';
      else if (t.status === 'failed') badge.textContent = '✕ Lỗi';
      else if (t.status === 'merging') badge.textContent = '⚙ Gộp ffmpeg';
      else if (t.status === 'downloading') badge.textContent = `${pct}%`;
      else if (t.status === 'cancelled') badge.textContent = 'Đã hủy';
      else badge.textContent = 'Đang chờ…';

      top.appendChild(title);
      top.appendChild(badge);
      card.appendChild(top);

      const bar = document.createElement('div');
      bar.className = 'lp-bar';
      const fill = document.createElement('div');
      fill.className = 'lp-bar-fill';
      fill.style.width = `${t.status === 'done' ? 100 : pct}%`;
      bar.appendChild(fill);
      card.appendChild(bar);

      const meta = document.createElement('div');
      meta.className = 'lp-task-meta';
      const left = document.createElement('span');
      if (t.status === 'failed') left.textContent = t.error || 'Tải thất bại';
      else if (t.status === 'done') left.textContent = `${t.platform || 'Web'} · ${t.size_text || 'Sẵn sàng'}`;
      else left.textContent = `${t.platform || 'Web'}${t.speed ? ' · ' + t.speed : ''}${t.eta ? ' · còn ' + t.eta : ''}`;
      meta.appendChild(left);

      if (t.status === 'done') {
        if (backend.mode === 'local') {
          const btn = document.createElement('button');
          btn.type = 'button';
          btn.className = 'lp-mini-btn';
          btn.textContent = '📂 Mở thư mục';
          btn.addEventListener('click', () => apiFetch(backend, `/api/open-folder/${encodeURIComponent(t.task_id)}`, { method: 'POST', body: '{}' }).catch(() => {}));
          meta.appendChild(btn);
        } else if (backend.mode === 'server' && t.download_url) {
          const dlUrl = `${backend.baseUrl}${t.download_url}${backend.apiKey ? `?key=${encodeURIComponent(backend.apiKey)}` : ''}`;
          const a = document.createElement('a');
          a.className = 'lp-mini-btn';
          a.href = dlUrl;
          a.textContent = '⬇ Lưu tệp về máy';
          meta.appendChild(a);
          if (!autoSavedIds.has(t.task_id)) {
            autoSavedIds.add(t.task_id);
            const tmp = document.createElement('a');
            tmp.href = dlUrl;
            tmp.download = t.filename || '';
            document.body.appendChild(tmp);
            tmp.click();
            tmp.remove();
          }
        }
      }
      card.appendChild(meta);
      taskListEl.appendChild(card);
    }
  }

  const mode = document.getElementById('webMode');
  const directBox = document.getElementById('webDirect');
  const browser = { mode: 'browser', name: 'Trình duyệt' };
  const groups = new Map();

  function isMedia(url) {
    try { return DIRECT_MEDIA_RE.test(new URL(url).pathname); }
    catch { return false; }
  }

  async function choose(urls) {
    const routes = new Map();
    const selected = mode.value;
    if (['auto', 'local'].includes(selected) && await ping(LOCAL_BRIDGE, '', 1200)) {
      const local = { mode: 'local', name: 'Desktop', baseUrl: LOCAL_BRIDGE };
      for (const url of urls) routes.set(url, local);
      return routes;
    }
    if (selected === 'browser' || (selected === 'auto' && !subsChk.checked && qualitySel.value === 'best_mp4')) {
      for (const url of urls) if (isMedia(url)) routes.set(url, browser);
    }
    const baseUrl = localStorage.getItem(LS_SERVER);
    const apiKey = localStorage.getItem(LS_KEY);
    if (routes.size < urls.length && ['auto', 'server'].includes(selected) && baseUrl &&
        await ping(baseUrl, apiKey, 2800)) {
      const server = { mode: 'server', name: 'VPS', baseUrl, apiKey };
      for (const url of urls) if (!routes.has(url)) routes.set(url, server);
    }
    return routes;
  }

  function watch(backend, id) {
    const key = JSON.stringify(backend);
    let group = groups.get(key);
    if (!group) {
      const box = document.createElement('div');
      taskListEl.appendChild(box);
      group = { box, ids: new Set(), running: false };
      groups.set(key, group);
    }
    group.ids.add(id);
    if (group.running) return;
    group.running = true;
    let failures = 0;
    let missing = 0;
    async function poll() {
      try {
        const data = await apiFetch(backend, '/api/tasks', { method: 'GET' });
        const tasks = data.tasks.filter(t => group.ids.has(t.task_id));
        renderTasks(tasks, backend, group.box);
        if (failures) setMsg('Đã kết nối lại ' + backend.name);
        failures = 0;
        missing = tasks.length < group.ids.size ? missing + 1 : 0;
        if ((!missing || missing >= 10) && tasks.every(t => ['done','failed','cancelled'].includes(t.status))) {
          groups.delete(key);
          if (missing) setMsg('Một số lượt tải không còn trong danh sách của ' + backend.name, true);
          return;
        }
      } catch {
        failures++;
        setMsg('Mất kết nối ' + backend.name + '. Đang thử lại, không gửi lại lượt tải.', true);
      }
      setTimeout(poll, Math.min(30000, 1800 * 2 ** failures));
    }
    poll();
  }

  function direct(url, download) {
    const link = document.createElement('a');
    link.href = url;
    link.target = '_blank';
    link.rel = 'noopener noreferrer';
    link.download = '';
    link.className = 'lp-mini-btn';
    link.textContent = 'Mở tệp gốc · ' + new URL(url).pathname.split('/').pop();
    directBox.appendChild(link);
    if (download) link.click();
  }

  function lock(value) {
    for (const el of [mode, urlInp, dlBtn, probeBtn, retryBtn, saveSrvBtn, document.getElementById('clearLinks')]) el.disabled = value;
    qualitySel.disabled = subsChk.disabled = value || mode.value === 'browser';
  }

  async function run(action) {
    const urls = extractUrls(urlInp.value);
    const check = action === 'check';
    const download = action === 'download';
    if (check && !urls.length) urls.push('');
    if (!urls.length) return setMsg('Hãy dán liên kết HTTP hoặc HTTPS.', true);
    if (!download) urls.splice(1);
    lock(true);
    previewBox.style.display = 'none';
    if (!check) directBox.replaceChildren();
    setMsg('Đang chọn phương thức tải…');
    const pending = new Set(urls);
    try {
      const routes = await choose(urls);
      const names = new Set([...routes.values()].map(r => r.name));
      badgeEl.textContent = [...names].join(' + ') || 'Chưa kết nối';
      badgeEl.className = 'lp-conn-badge' + (names.size ? ' ok' : '');
      const hint = mode.value === 'browser' ? 'Dán link tệp gốc như .mp4 hoặc .mp3.' :
        mode.value === 'local' ? 'Hãy mở LinkPod Desktop.' :
        mode.value === 'server' ? 'Kiểm tra kết nối VPS.' : 'Tệp gốc có thể tải trực tiếp. Link trang video cần Desktop hoặc VPS.';
      if (check) return setMsg(names.size ? 'Sẵn sàng sử dụng ' + badgeEl.textContent : hint);
      for (const [url, route] of routes) {
        if (route === browser) {
          direct(url, download);
        } else if (!download) {
          const info = await apiFetch(route, '/api/probe', { method: 'POST', body: JSON.stringify({ url }) });
          previewBox.style.display = 'block';
          previewBox.textContent = [info.platform, info.title || url, info.duration,
            (info.heights || []).map(h => h + 'p').join(', ')].filter(Boolean).join(' · ');
        } else {
          const data = await apiFetch(route, '/api/download', { method: 'POST',
            body: JSON.stringify({ url, quality: qualitySel.value, subtitles: subsChk.checked, playlist: false }) });
          if (!data.task_id) throw new Error('Chưa nhận được mã lượt tải.');
          watch(route, data.task_id);
        }
        pending.delete(url);
      }
      setMsg(pending.size ? pending.size + ' liên kết chưa xử lý. ' + hint :
        !download ? 'Đã nhận diện liên kết.' : 'Đã chuyển ' + urls.length + ' liên kết tới ' + badgeEl.textContent +
        (names.has(browser.name) ? '. Nếu trình duyệt chặn tải, chọn từng tệp bên dưới.' : ''), !!pending.size);
    } catch (err) {
      setMsg(err.message + (download ? ' Kiểm tra hàng đợi trước khi gửi lại các link còn trong ô.' : ''), true);
    } finally {
      if (download) urlInp.value = [...pending].join('\n');
      lock(false);
    }
  }

  const refreshConnection = () => run('check');
  mode.addEventListener('change', refreshConnection);
  dlBtn.addEventListener('click', () => run('download'));
  probeBtn.addEventListener('click', () => run('probe'));

  if (serverInp) serverInp.value = localStorage.getItem(LS_SERVER) || '';
  if (keyInp) keyInp.value = localStorage.getItem(LS_KEY) || '';

  if (saveSrvBtn) {
    saveSrvBtn.addEventListener('click', async () => {
      localStorage.setItem(LS_SERVER, (serverInp && serverInp.value || '').trim().replace(/\/+$/, ''));
      localStorage.setItem(LS_KEY, (keyInp && keyInp.value || '').trim());
      await refreshConnection();
    });
  }
  if (retryBtn) {
    retryBtn.addEventListener('click', () => refreshConnection());
  }

  // Tự điền link nếu mở từ Extension (?url=...)
  try {
    const params = new URLSearchParams(window.location.search);
    const initUrl = params.get('url');
    if (initUrl) urlInp.value = initUrl;
  } catch (e) {}

  badgeEl.textContent = 'Tự động khi tải';
  setMsg('Dán link để tải. Link trang video cần Desktop hoặc VPS đã kết nối.');
})();
