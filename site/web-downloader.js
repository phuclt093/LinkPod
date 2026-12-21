/* LinkPod Hybrid Web Studio — Tải trực tiếp trên linkpod.pages.dev (Local Bridge 127.0.0.1:17890 / VPS API / Direct Media) */

(function () {
  const LOCAL_BRIDGE = 'http://127.0.0.1:17890';
  const LS_SERVER = 'linkpod_server_url';
  const LS_KEY = 'linkpod_server_key';
  const DIRECT_MEDIA_RE = /\.(mp4|webm|mkv|mp3|m4a)(\?|#|$)/i;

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

  let backend = { connected: false, mode: 'browser', baseUrl: '', apiKey: '', info: null };
  let pollTimer = null;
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

  async function refreshConnection() {
    if (badgeEl) {
      badgeEl.className = 'lp-conn-badge';
      badgeEl.textContent = 'Đang dò LinkPod…';
    }
    const local = await ping(LOCAL_BRIDGE, '', 900);
    if (local) {
      backend = { connected: true, mode: 'local', baseUrl: LOCAL_BRIDGE, apiKey: '', info: local };
      if (badgeEl) {
        badgeEl.className = 'lp-conn-badge ok';
        badgeEl.textContent = `🟢 LinkPod trên máy (v${local.version || '1.1'})`;
      }
      setMsg('Đã kết nối LinkPod Desktop cục bộ — tải 4K/MP3 trực tiếp về máy tốc độ tối đa.');
      startPolling();
      return;
    }

    const srvUrl = (localStorage.getItem(LS_SERVER) || '').trim();
    const srvKey = (localStorage.getItem(LS_KEY) || '').trim();
    if (srvUrl) {
      const remote = await ping(srvUrl, srvKey, 2800);
      if (remote) {
        backend = { connected: true, mode: 'server', baseUrl: remote.baseUrl, apiKey: srvKey, info: remote };
        if (badgeEl) {
          badgeEl.className = 'lp-conn-badge srv';
          badgeEl.textContent = '☁ Server VPS đã kết nối';
        }
        setMsg('Đã kết nối Server VPS của bạn — video sẽ xử lý trên VPS và tự tải về trình duyệt.');
        startPolling();
        return;
      }
    }

    backend = { connected: false, mode: 'browser', baseUrl: '', apiKey: '', info: null };
    if (badgeEl) {
      badgeEl.className = 'lp-conn-badge';
      badgeEl.textContent = '⚡ Chưa nối App / VPS';
    }
    setMsg('Mở LinkPod trên máy, cài Extension, hoặc gắn Server VPS bên dưới để tải YouTube/TikTok/Facebook (link .mp4/.mp3 trực tiếp tải được ngay).');
  }

  async function apiFetch(path, opts) {
    const headers = Object.assign({ 'Content-Type': 'application/json' }, (opts && opts.headers) || {});
    if (backend.apiKey) headers['X-LinkPod-Key'] = backend.apiKey;
    const resp = await fetch(`${backend.baseUrl}${path}`, Object.assign({}, opts, { headers }));
    const data = await resp.json();
    if (!resp.ok || !data.ok) {
      throw new Error((data && data.error) || `HTTP ${resp.status}`);
    }
    return data;
  }

  function renderTasks(tasks) {
    if (!taskListEl) return;
    if (!tasks || !tasks.length) {
      taskListEl.innerHTML = '';
      return;
    }
    taskListEl.innerHTML = '';
    for (const t of tasks.slice(0, 6)) {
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
          btn.addEventListener('click', () => apiFetch(`/api/open-folder/${encodeURIComponent(t.task_id)}`, { method: 'POST', body: '{}' }).catch(() => {}));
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

  async function pollOnce() {
    if (!backend.connected) return;
    try {
      const d = await apiFetch('/api/tasks', { method: 'GET' });
      renderTasks(d.tasks || []);
    } catch (e) {}
  }

  function startPolling() {
    if (pollTimer) clearInterval(pollTimer);
    pollOnce();
    pollTimer = setInterval(pollOnce, 1500);
  }

  if (probeBtn) {
    probeBtn.addEventListener('click', async () => {
      const urls = extractUrls(urlInp.value);
      if (!urls.length) { setMsg('Hãy dán một đường dẫn video hợp lệ trước.', true); return; }
      if (!backend.connected) {
        setMsg('Cần mở ứng dụng LinkPod trên máy hoặc kết nối Server VPS để phân tích link YouTube/TikTok/Facebook.', true);
        return;
      }
      probeBtn.disabled = true;
      setMsg('Đang phân tích thông tin video…');
      try {
        const info = await apiFetch('/api/probe', { method: 'POST', body: JSON.stringify({ url: urls[0] }) });
        if (previewBox) {
          const hs = (info.heights || []).map((h) => `${h}p`).join(', ');
          previewBox.style.display = 'block';
          previewBox.textContent = `✓ ${info.platform || 'Web'} · ${info.title || urls[0]}${info.duration ? ' (' + info.duration + ')' : ''}${hs ? ' · Có sẵn: ' + hs : ''}`;
        }
        setMsg('Phân tích thành công! Chọn chất lượng rồi bấm Tải ngay.');
      } catch (err) {
        setMsg(`Không phân tích được: ${err.message}`, true);
      } finally {
        probeBtn.disabled = false;
      }
    });
  }

  dlBtn.addEventListener('click', async () => {
    const urls = extractUrls(urlInp.value);
    if (!urls.length) { setMsg('Chưa có đường dẫn video hợp lệ (http/https).', true); return; }

    if (!backend.connected) {
      // Cho phép tải ngay nếu là file media trực tiếp (.mp4/.webm/.mp3/.m4a)
      const directUrls = urls.filter((u) => DIRECT_MEDIA_RE.test(u));
      if (directUrls.length === urls.length) {
        for (const u of directUrls) {
          const a = document.createElement('a');
          a.href = u;
          a.target = '_blank';
          a.rel = 'noopener';
          a.download = '';
          document.body.appendChild(a);
          a.click();
          a.remove();
        }
        setMsg(`✓ Đã mở tải trực tiếp ${directUrls.length} tệp media bằng trình duyệt.`);
        return;
      }
      setMsg('Link YouTube/TikTok/Facebook cần mở LinkPod Desktop trên máy (hoặc kết nối VPS ở mục ⚙ bên dưới).', true);
      return;
    }

    dlBtn.disabled = true;
    try {
      for (const u of urls) {
        await apiFetch('/api/download', {
          method: 'POST',
          body: JSON.stringify({
            url: u,
            quality: (qualitySel && qualitySel.value) || 'best_mp4',
            subtitles: !!(subsChk && subsChk.checked),
            playlist: false
          })
        });
      }
      urlInp.value = '';
      if (previewBox) previewBox.style.display = 'none';
      setMsg(`✓ Đã đưa ${urls.length} liên kết vào hàng đợi tải (${backend.mode === 'local' ? 'LinkPod Desktop' : 'Server VPS'}).`);
      pollOnce();
    } catch (err) {
      setMsg(`Lỗi gửi tải: ${err.message}`, true);
    } finally {
      dlBtn.disabled = false;
    }
  });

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

  refreshConnection();
})();
