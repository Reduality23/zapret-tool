let currentState = {};
let lastReportTable = [];

window.addEventListener('pywebviewready', async () => {
  const state = await pywebview.api.get_init_state();
  applyState(state);
});

function applyState(state) {
  currentState = state;
  document.getElementById('dirText').textContent = state.zapret_dir || 'Папка не выбрана';
  document.getElementById('activeStratText').textContent = state.current_strategy || 'Не выбрана';
  document.getElementById('autoApplyChk').checked = state.auto_apply;
  updateAutostartBtn(state.autostart);
  window.onStatusUpdate(state.running);
  renderStrategies(state.strategies, state.current_strategy);

  const logBox = document.getElementById('logBox');
  logBox.innerHTML = '';
  (state.logs || []).forEach(window.onNewLog);
}

function renderStrategies(list, active) {
  const box = document.getElementById('stratList');
  box.innerHTML = '';
  if (!list || !list.length) {
    box.innerHTML = '<div style="color:var(--muted); font-size:13px; padding:10px;">Стратегии не найдены. Выберите папку Zapret.</div>';
    return;
  }
  list.forEach(s => {
    const el = document.createElement('div');
    el.className = 'strat-item' + (s === active ? ' selected' : '');
    el.innerHTML = `<div style="display:flex; align-items:center; gap:10px;"><span class="strat-dot"></span><span>${s}</span></div><span style="font-size:11px; color:var(--muted);">${s === active ? 'Активна' : 'Запустить'}</span>`;
    el.onclick = () => {
      document.getElementById('activeStratText').textContent = s;
      renderStrategies(list, s);
      pywebview.api.select_strategy(s);
    };
    box.appendChild(el);
  });
}

async function switchTab(name, btn) {
  document.querySelectorAll('.tab').forEach(t => t.classList.remove('active'));
  document.querySelectorAll('.nav-btn').forEach(b => b.classList.remove('active'));
  document.getElementById('tab-' + name).classList.add('active');
  btn.classList.add('active');

  if (name === 'lists') {
    const txt = await pywebview.api.get_user_domains();
    document.getElementById('domainsEditor').value = txt;
  }
}

function openModal(id) {
  document.getElementById(id).classList.add('open');
}

function closeModal(id) {
  document.getElementById(id).classList.remove('open');
}

// Растягивание окна мышкой за правый/нижний край
function startResize(e, dir) {
  e.preventDefault();
  const startX = e.screenX;
  const startY = e.screenY;
  const startW = window.outerWidth;
  const startH = window.outerHeight;

  function onMove(ev) {
    const newW = dir.includes('r') ? Math.max(820, startW + (ev.screenX - startX)) : startW;
    const newH = dir.includes('b') ? Math.max(580, startH + (ev.screenY - startY)) : startH;
    pywebview.api.resize_win(newW, newH);
  }
  function onUp() {
    window.removeEventListener('mousemove', onMove);
    window.removeEventListener('mouseup', onUp);
  }
  window.addEventListener('mousemove', onMove);
  window.addEventListener('mouseup', onUp);
}

async function chooseFolder() {
  const state = await pywebview.api.select_folder();
  applyState(state);
}

async function toggleAutostart() {
  const enabled = await pywebview.api.toggle_autostart();
  updateAutostartBtn(enabled);
}

function updateAutostartBtn(enabled) {
  const btn = document.getElementById('autostartBtn');
  btn.textContent = enabled ? 'Автозапуск: ВКЛ' : 'Автозапуск: ВЫКЛ';
  btn.className = enabled ? 'btn btn-ok' : 'btn';
}

async function quickAddDomain() {
  const inp = document.getElementById('quickDomainInput');
  const val = inp.value.trim();
  if (!val) return;
  const ok = await pywebview.api.add_domain(val);
  if (ok) inp.value = '';
}

async function saveDomainsFile() {
  const txt = document.getElementById('domainsEditor').value;
  await pywebview.api.save_user_domains(txt);
}

function clearLogsUI() {
  document.getElementById('logBox').innerHTML = '';
  pywebview.api.clear_logs();
}

window.onStatusUpdate = function(running) {
  const b = document.getElementById('statusBadge');
  b.textContent = running ? '● winws.exe активен' : '● winws.exe остановлен';
  b.className = 'badge ' + (running ? 'active' : 'stopped');
};

window.onTestState = function(testing, pct, label) {
  document.getElementById('checkBtn').disabled = testing;
  document.getElementById('fullBtn').disabled = testing;
  document.getElementById('stopBtn').disabled = !testing;
  document.getElementById('progressBar').style.width = pct + '%';
  document.getElementById('testStatusText').textContent = testing ? (label || 'Выполняется проверка...') : 'Кликните по стратегии для запуска';
};

window.onNewLog = function(entry) {
  const box = document.getElementById('logBox');
  const color = entry.tag === 'ok' ? 'var(--ok)' : (entry.tag === 'err' ? 'var(--err)' : 'var(--accent)');
  const line = document.createElement('div');
  line.innerHTML = `<span style="color:var(--muted)">[${entry.time}]</span> <span style="color:${color}">${entry.text}</span>`;
  box.appendChild(line);
  box.scrollTop = box.scrollHeight;
};

window.onReportReady = function(data) {
  lastReportTable = data.table;
  document.getElementById('activeStratText').textContent = data.current;
  renderStrategies(currentState.strategies, data.current);

  document.getElementById('repTitle').textContent = 'Лучшая: ' + data.best.strategy;
  document.getElementById('repSub').textContent = `Работоспособность: ${data.best.passed}/${data.best.total} • Средний пинг: ${data.best.avg_ping} мс`;

  const list = document.getElementById('repList');
  list.innerHTML = '';
  data.table.forEach((item, idx) => {
    const color = item.passed === item.total ? 'var(--ok)' : (item.passed > 0 ? 'var(--warn)' : 'var(--err)');
    const row = document.createElement('div');
    row.className = 'strat-item';
    row.style.cursor = 'default';
    row.innerHTML = `
      <span>${item.strategy}</span>
      <div style="display:flex; align-items:center; gap:10px;">
        <span style="color:${color}; font-family:Consolas, monospace; font-weight:bold;">[${item.passed}/${item.total}] ${item.avg_ping} мс</span>
        <button class="btn" style="padding:4px 10px;" onclick="openDetail(${idx})">Подробнее</button>
      </div>`;
    list.appendChild(row);
  });

  openModal('reportModal');
};

function openDetail(idx) {
  const item = lastReportTable[idx];
  document.getElementById('detTitle').textContent = item.strategy;
  document.getElementById('detSub').textContent = `Итог: ${item.passed}/${item.total} • Пинг: ${item.avg_ping} мс`;

  const box = document.getElementById('detList');
  box.innerHTML = '';
  if (!item.results || !item.results.length) {
    box.innerHTML = '<div style="color:var(--err); padding:8px;">Движок winws.exe не запустился для этой стратегии.</div>';
  } else {
    const sorted = [...item.results].sort((a, b) => Number(a.ok) - Number(b.ok));
    sorted.forEach(r => {
      const div = document.createElement('div');
      div.style.padding = '5px 8px';
      div.style.color = r.ok ? 'var(--ok)' : 'var(--err)';
      div.textContent = r.ok ? `[ OK ]  ${r.name} — ${r.ping} мс` : `[FAIL]  ${r.name} — не отвечает`;
      box.appendChild(div);
    });
  }
  openModal('detailModal');
}
