/* LinkPod Extension Popup Controller */

const connPill = document.getElementById('connPill');
const qualitySel = document.getElementById('qualitySel');
const subsChk = document.getElementById('subsChk');
const pageHost = document.getElementById('pageHost');
const pageTitle = document.getElementById('pageTitle');
const btnDownloadPage = document.getElementById('btnDownloadPage');
const btnOpenWeb = document.getElementById('btnOpenWeb');
const mediaCount = document.getElementById('mediaCount');
const mediaList = document.getElementById('mediaList');
const overlayChk = document.getElementById('overlayChk');
const serverUrlInp = document.getElementById('serverUrlInp');
const apiKeyInp = document.getElementById('apiKeyInp');
const btnSaveCfg = document.getElementById('btnSaveCfg');
const statusBar = document.getElementById('statusBar');

let currentTabUrl = '';

function setStatus(msg) {
  statusBar.textContent = msg;
}

function formatBytes(n) {
  if (!n || n <= 0) return '';
  if (n >= 1024 * 1024) return `${(n / (1024 * 1024)).toFixed(1)} MB`;
  return `${Math.round(n / 1024)} KB`;
}

function sendMsg(payload) {
  return new Promise((resolve) => chrome.runtime.sendMessage(payload, resolve));
}

function renderConnection(backend) {
  connPill.className = 'pill';
  if (backend && backend.mode === 'local') {
    connPill.classList.add('local');
    connPill.textContent = `🟢 LinkPod App v${(backend.info && backend.info.version) || ''}`;
  } else if (backend && backend.mode === 'server') {
    connPill.classList.add('server');
    connPill.textContent = '☁ Server VPS sẵn sàng';
  } else {
    connPill.textContent = '⚡ Chế độ Trình duyệt';
  }
}

async function triggerDownload(url, directOnly = false) {
  setStatus('Đang gửi yêu cầu tải…');
  if (directOnly) {
    const r = await sendMsg({ type: 'DIRECT_DOWNLOAD', url });
    setStatus(r && r.ok ? '✓ Đang tải trực tiếp bằng trình duyệt.' : `Lỗi: ${(r && r.error) || 'Không tải được'}`);
    return;
  }
  const resp = await sendMsg({
    type: 'DOWNLOAD_URL',
    url,
    options: { quality: qualitySel.value, subtitles: subsChk.checked }
  });
  if (!resp || !resp.ok) {
    setStatus(`Lỗi: ${(resp && resp.error) || 'Không gửi được yêu cầu'}`);
    return;
  }
  if (resp.mode === 'local') {
    setStatus('✓ Đã đẩy sang ứng dụng LinkPod trên máy!');
  } else if (resp.mode === 'server') {
    setStatus('☁ Server VPS đang xử lý & tải file…');
    pollServerTask(resp.baseUrl, resp.apiKey, resp.task_id);
  } else if (resp.mode === 'browser') {
    setStatus('✓ Đang tải file trực tiếp bằng trình duyệt.');
  } else {
    setStatus('Đã mở LinkPod Web kèm đường dẫn này.');
  }
}

function pollServerTask(baseUrl, apiKey, taskId) {
  let tries = 0;
  const iv = setInterval(async () => {
    tries += 1;
    if (tries > 120) { clearInterval(iv); return; }
    const r = await sendMsg({ type: 'POLL_SERVER_FILE', baseUrl, apiKey, taskId });
    const t = r && r.task;
    if (!t) return;
    if (t.status === 'downloading') {
      setStatus(`☁ VPS đang tải ${Math.round((t.progress || 0) * 100)}% ${t.speed || ''}`);
    } else if (t.status === 'merging') {
      setStatus('☁ VPS đang gộp hình + âm thanh (ffmpeg)…');
    } else if (t.status === 'done') {
      clearInterval(iv);
      setStatus('✓ Hoàn tất! Đang lưu tệp về máy của bạn.');
    } else if (t.status === 'failed') {
      clearInterval(iv);
      setStatus(`Lỗi VPS: ${t.error || 'Thất bại'}`);
    }
  }, 1500);
}

function renderMediaList(items) {
  mediaCount.textContent = String(items.length);
  if (!items.length) return;
  mediaList.innerHTML = '';
  for (const item of items) {
    const el = document.createElement('div');
    el.className = 'media-item';

    const top = document.createElement('div');
    top.className = 'media-top';
    const kind = document.createElement('span');
    kind.className = 'media-kind';
    kind.textContent = item.kind + (item.sizeBytes ? ` · ${formatBytes(item.sizeBytes)}` : '');
    top.appendChild(kind);

    const urlDiv = document.createElement('div');
    urlDiv.className = 'media-url';
    urlDiv.textContent = item.url;
    urlDiv.title = item.url;

    const acts = document.createElement('div');
    acts.className = 'actions';

    const bLp = document.createElement('button');
    bLp.type = 'button';
    bLp.className = 'btn primary sm';
    bLp.textContent = '⬇ Tải LinkPod';
    bLp.addEventListener('click', () => triggerDownload(item.url, false));
    acts.appendChild(bLp);

    if (item.direct) {
      const bDir = document.createElement('button');
      bDir.type = 'button';
      bDir.className = 'btn ghost sm';
      bDir.textContent = '⬇ Trình duyệt';
      bDir.addEventListener('click', () => triggerDownload(item.url, true));
      acts.appendChild(bDir);
    }

    const bCp = document.createElement('button');
    bCp.type = 'button';
    bCp.className = 'btn ghost sm';
    bCp.textContent = '📋';
    bCp.title = 'Sao chép link luồng';
    bCp.addEventListener('click', async () => {
      try {
        await navigator.clipboard.writeText(item.url);
        setStatus('Đã sao chép link luồng media.');
      } catch (e) {}
    });
    acts.appendChild(bCp);

    el.appendChild(top);
    el.appendChild(urlDiv);
    el.appendChild(acts);
    mediaList.appendChild(el);
  }
}

async function init() {
  const st = await sendMsg({ type: 'GET_STATUS' });
  if (st && st.ok) {
    renderConnection(st.backend);
    const s = st.settings || {};
    qualitySel.value = s.quality || 'best_mp4';
    subsChk.checked = !!s.subtitles;
    overlayChk.checked = s.showOverlayBtn !== false;
    serverUrlInp.value = s.serverUrl || '';
    apiKeyInp.value = s.apiKey || '';
  }

  const tabs = await chrome.tabs.query({ active: true, currentWindow: true });
  const tab = tabs && tabs[0];
  if (tab && tab.id >= 0) {
    const res = await sendMsg({ type: 'GET_TAB_MEDIA', tabId: tab.id });
    if (res && res.ok) {
      currentTabUrl = res.tabUrl || '';
      pageTitle.textContent = res.tabTitle || currentTabUrl || 'Trang trống';
      try {
        pageHost.textContent = currentTabUrl ? new URL(currentTabUrl).hostname.replace(/^www\./, '') : 'Web';
      } catch (e) {}
      if (!currentTabUrl.startsWith('http')) {
        btnDownloadPage.disabled = true;
      }
      renderMediaList(res.media || []);
    }
  }
}

qualitySel.addEventListener('change', () => sendMsg({ type: 'SAVE_SETTINGS', settings: { quality: qualitySel.value } }));
subsChk.addEventListener('change', () => sendMsg({ type: 'SAVE_SETTINGS', settings: { subtitles: subsChk.checked } }));
overlayChk.addEventListener('change', () => sendMsg({ type: 'SAVE_SETTINGS', settings: { showOverlayBtn: overlayChk.checked } }));

btnDownloadPage.addEventListener('click', () => {
  if (currentTabUrl) triggerDownload(currentTabUrl, false);
});

btnOpenWeb.addEventListener('click', () => {
  const u = currentTabUrl
    ? `https://linkpod.pages.dev/?url=${encodeURIComponent(currentTabUrl)}#web-downloader`
    : 'https://linkpod.pages.dev/#web-downloader';
  chrome.tabs.create({ url: u });
});

btnSaveCfg.addEventListener('click', async () => {
  setStatus('Đang kiểm tra kết nối…');
  await sendMsg({
    type: 'SAVE_SETTINGS',
    settings: {
      serverUrl: serverUrlInp.value.trim().replace(/\/+$/, ''),
      apiKey: apiKeyInp.value.trim(),
      showOverlayBtn: overlayChk.checked
    }
  });
  const st = await sendMsg({ type: 'GET_STATUS' });
  if (st && st.ok) {
    renderConnection(st.backend);
    setStatus(st.backend.connected ? `✓ Đã kết nối (${st.backend.mode === 'local' ? 'LinkPod App' : 'Server VPS'}).` : 'Chưa tìm thấy App cục bộ hay Server VPS.');
  }
});

init();
