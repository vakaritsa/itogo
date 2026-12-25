const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const MARK = $('mark-tpl').innerHTML;
// Имена частей в файле встречи одни при любом языке окна, поэтому записаны кодами: переводчик их не тронет.
const YOU = '\u0412\u044b', TALK = '\u0420\u0430\u0437\u0433\u043e\u0432\u043e\u0440', SUMMARY = '\u041a\u0440\u0430\u0442\u043a\u043e', DECISIONS = '\u0420\u0435\u0448\u0435\u043d\u0438\u044f', UNNAMED = /^\u0421\u043f\u0438\u043a\u0435\u0440 \d+$/;
const EN = document.documentElement.lang === 'en';
const LABELS = { [YOU]: 'You', [TALK]: 'Conversation', [SUMMARY]: 'Summary', [DECISIONS]: 'Decisions', '\u041d\u0430\u0437\u0432\u0430\u043d\u0438\u0435': 'Title', '\u0417\u0430\u0434\u0430\u0447\u0438': 'Tasks', '\u0423\u0447\u0430\u0441\u0442\u043d\u0438\u043a\u0438': 'Participants',
  '\u0421\u043e\u0431\u0435\u0441\u0435\u0434\u043d\u0438\u043a': 'Other side', '\u0422\u0435\u043b\u0435\u043c\u043e\u0441\u0442': 'Yandex Telemost', '\u0411\u0438\u0442\u0440\u0438\u043a\u044124': 'Bitrix24', '\u041a\u043e\u043d\u0442\u0443\u0440.\u0422\u043e\u043b\u043a': 'Kontur.Talk' };
const label = (t) => !EN || t == null ? t : LABELS[t] || String(t).replace(/^(\*\*)?\u0412\u044b(\*\*)? — /, '$1You$2 — ').replace(/\u0421\u043f\u0438\u043a\u0435\u0440 (\d+)/g, 'Speaker $1').replace(/\(\u0434\u043e: /g, '(due: ');
const say = (t) => esc(label(t));
const dot = (n) => EN ? String(n) : String(n).replace('.', ',');
const icon = (n) => `<svg class="i"><use href="#i-${n}"/></svg>`;
const calm = matchMedia('(prefers-reduced-motion:reduce)');
const clock = (sec) => {
  sec = Math.max(0, Math.floor(sec));
  const h = Math.floor(sec / 3600), m = Math.floor(sec % 3600 / 60), s = String(sec % 60).padStart(2, '0');
  return h ? `${h}:${String(m).padStart(2, '0')}:${s}` : `${m}:${s}`;
};
const toSec = (ts) => ts.split(':').reduce((a, x) => a * 60 + +x, 0);
const durText = (d) => (d || '').replace(/(\d+)h 00m/, '$1 ч').replace(/(\d+)h 0?(\d+)m/, '$1 ч $2 мин').replace(/(\d+)m$/, '$1 мин').replace(/(\d+)s$/, '$1 с');
const durSec = (d) => [...(d || '').matchAll(/(\d+)([hms])/g)].reduce((a, m) => a + m[1] * { h: 3600, m: 60, s: 1 }[m[2]], 0);
const MONTHS = 'января февраля марта апреля мая июня июля августа сентября октября ноября декабря'.split(' ');
function dayText(date) {
  const [y, m, d] = (date || '').slice(0, 10).split('-').map(Number);
  if (!d) return 'Без даты';
  const now = new Date(), today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const days = Math.round((today - new Date(y, m - 1, d)) / 864e5);
  return days === 0 ? 'Сегодня' : days === 1 ? 'Вчера' : `${d} ${MONTHS[m - 1]}${y === now.getFullYear() ? '' : ' ' + y}`;
}
let toastTimer;
function toast(msg, err) {
  const t = $('toast');
  t.textContent = msg; t.className = 'toast on' + (err ? ' err' : '');
  clearTimeout(toastTimer); toastTimer = setTimeout(() => t.className = 'toast', err ? 5000 : 2800);
}
const fail = (e) => toast(e.message, true);
async function api(path, body, method) {
  const r = await fetch('/api/' + path, { method: method || 'POST', headers: { 'Content-Type': 'application/json' },
    body: method === 'GET' ? undefined : JSON.stringify(body || {}) });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.detail || data.error || ('Ошибка ' + r.status));
  return data;
}
// удаление срабатывает со второго нажатия
function armed(btn, label, fn) {
  if (btn.dataset.armed) { fn(); return; }
  const was = btn.textContent;
  btn.dataset.armed = 1; btn.textContent = label;
  setTimeout(() => { delete btn.dataset.armed; btn.textContent = was; }, 3000);
}

/* ---------- заставка ---------- */
const wait = (ms) => new Promise(r => setTimeout(r, ms));
async function intro() {
  if (calm.matches || document.querySelector('.intro')) return;
  document.body.append($('intro-tpl').content.cloneNode(true));
  const box = document.querySelector('.intro'), q = (s) => box.querySelector(s), pen = q('.pen'), brand = document.querySelector('.brand b');
  // все движения ставятся сразу на одну шкалу времени: таймеры в неактивном окне
  // Windows тормозит, и заставка растянулась бы на полминуты
  let at = 120;
  const go = (el, frames, duration, o = {}) =>
    el.animate(frames, { duration, easing: 'cubic-bezier(.16,1,.3,1)', fill: 'forwards', ...o }).finished;
  // перо ведёт линию: чем длиннее росчерк, тем дольше, с разгоном и торможением
  const draw = (path, speed, easing = 'cubic-bezier(.45,.1,.5,.95)') => {
    const n = path.getTotalLength(), ms = Math.max(70, n / speed);
    path.style.strokeDasharray = `${n} ${n + 20}`;
    go(path, { opacity: [1, 1], strokeDashoffset: [n, 0] }, ms, { easing, delay: at });
    at += ms;
  };
  const shift = (x, ms) => Promise.all(['.to', '.go', '.line'].map((s, i) =>
    go(q(s), { transform: `translateX(${x[i]}px)` }, ms, { delay: at })));
  let skip = false;
  const leave = () => {
    if (skip) return;
    skip = true; removeEventListener('keydown', leave);
    go(box, { opacity: [1, 0] }, 200).finally(() => box.remove());
  };
  box.onclick = leave; addEventListener('keydown', leave);
  setTimeout(() => box.remove(), 12000);            // что бы ни случилось, журнал откроется
  try {
    for (const word of ['.i', '.need', '.to', '.go']) {
      q(word).querySelectorAll('path:not(.strike)').forEach(p => { draw(p, 2.1); at += 12; });
      at += 25;
    }
    at += 140; draw(q('.strike'), 2, 'cubic-bezier(.5,0,.2,1)'); at += 160;
    // зачёркнутое уходит, остальное сдвигается: I to go
    go(q('.need'), { opacity: [1, 0], transform: ['none', 'translateY(16px)'], filter: ['blur(0)', 'blur(5px)'] }, 300, { delay: at });
    at += 60; shift([-221, -221, 113], 400); at += 400 + 120;
    // слова сливаются в одно: Itogo
    await shift([-276, -319, 162], 360);
    if (skip || !box.isConnected) return;
    // подпись уменьшается и становится именем рядом со знаком
    box.style.pointerEvents = 'none'; removeEventListener('keydown', leave);
    const b = brand.getBoundingClientRect();
    if (b.width) {
      const letters = ['.i', '.to', '.go'].map(s => q(s).getBoundingClientRect()), a = pen.getBoundingClientRect();
      const left = Math.min(...letters.map(r => r.left)), right = Math.max(...letters.map(r => r.right)), top = letters[0].top, k = b.width / (right - left);
      pen.style.transformOrigin = `${left - a.left}px ${top - a.top}px`;
      go(pen, { transform: ['none', `translate(${b.left - left}px,${b.top - top}px) scale(${k})`] }, 500, { delay: 200 });
      go(pen, { opacity: [1, 0] }, 220, { delay: 520, easing: 'linear' });
      brand.animate({ opacity: [0, 0, 1] }, { duration: 720 });
    }
    await go(box, { backgroundColor: [getComputedStyle(box).backgroundColor, 'transparent'] }, 500, { delay: 200 });
    box.remove();
  } catch (e) { box.remove(); }
}
if ('intro' in document.body.dataset) intro();

/* ---------- запись и состояние ---------- */
let mode = 'idle';
function renderStatus(s) {
  const r = s.recorder || {}, intake = s.intake || [];
  const held = r.state === 'paused' && !!r.session, on = r.state === 'recording' || held;
  const busy = intake.some(i => i.state === 'ready' || i.state === 'processing') || (s.ai && s.ai.working.length);
  mode = on ? 'recording' : busy ? 'work' : 'idle';
  document.body.dataset.s = mode;
  $('rec').hidden = on; $('live').hidden = !on;
  $('rail-rec').hidden = on; $('rail-live').hidden = !on;
  if (on) {
    $('skip-stt').dataset.session = r.session || '';
    $('live-what').textContent = (held ? 'Пауза: ' : 'Идёт запись: ') + (label(r.source_app) || (r.kind === 'mic' ? 'микрофон' : 'встреча'));
    $('pause').textContent = held ? 'Продолжить' : 'Пауза';
    $('pause').dataset.act = held ? 'record/resume' : 'record/pause';
    $('live-clock').textContent = $('rail-clock').textContent = clock(r.elapsed || 0);
    $('rail-pause').textContent = held ? '▶' : '❚❚';
    $('rail-pause').title = $('rail-pause').ariaLabel = held ? 'Продолжить' : 'Пауза';
    $('lv-mic').style.scale = `${r.level_mic || 0} 1`;
    $('lv-sys').style.scale = `${r.level_sys || 0} 1`;
    $('lv-sys-l').hidden = $('lv-sys-b').hidden = r.kind === 'mic';
  }
  const warning = r.audio_warning || (r.device_error ? 'Нет звука: ' + r.device_error : '');
  if ($('notice').textContent !== warning) $('notice').textContent = warning;
  // список свёрнут: беда со звуком и очередь с отменой остаются на виду
  $('rail-note').hidden = !warning && !intake.length;
  $('rail-note').textContent = warning ? '!' : intake.length;
  $('rail-note').title = $('rail-note').ariaLabel = warning || 'Очередь: развернуть список';
  $('rail-note').classList.toggle('bad', !!warning);
}
document.querySelectorAll('[data-kind]').forEach(b => b.onclick = async () => {
  try {
    const r = await api('record/start', { kind: b.dataset.kind });
    if (!r.ok) toast('Звук ещё не готов, попробуйте через пару секунд', true);
    tick();
  } catch (e) { fail(e); }
});
$('pause').onclick = () => api($('pause').dataset.act || 'record/pause').then(tick, fail);
$('skip-stt').onclick = () => api('record/cancel', { name: $('skip-stt').dataset.session })
  .then(() => { toast('Аудио оставлено в очереди без расшифровки'); tick(); }, fail);
$('stop').onclick = () => api('record/stop').then(() => { toast('Запись в очереди. До отправки есть 15 секунд для отмены'); tick(); }, fail);
$('rail-pause').onclick = () => $('pause').click();
$('rail-stop').onclick = () => $('stop').click();

/* ширина левого блока: мышью, стрелками, двойной щелчок — обычная */
const SIDE = { min: 270, max: 640, usual: 306 };
let sideW = parseInt(document.body.style.getPropertyValue('--side-w')) || SIDE.usual, sideTimer;
function setSide(w, keep = true) {
  sideW = Math.round(Math.min(SIDE.max, Math.max(SIDE.min, w)));
  // странице справа всегда остаётся место, даже если окно сузили
  document.body.style.setProperty('--side-w', `min(${sideW}px, max(${SIDE.min}px, 100vw - 420px))`);
  $('grip').setAttribute('aria-valuenow', sideW);
  if (!keep) return;
  clearTimeout(sideTimer); sideTimer = setTimeout(() => api('settings', { side_width: sideW }).catch(() => {}), 400);
}
setSide(sideW, false);
const folded = () => document.body.classList.contains('folded');
const OPEN_AT = 190;                                // полоску вытянули правее — список раскрылся
function setFold(on, keep = true) {
  document.body.classList.toggle('folded', on); railMenu(false); updateLogHeight();
  if (keep) api('settings', { side_folded: on }).catch(() => {});
}
function railMenu(on) { $('rail-menu').hidden = !on; $('rail-rec').setAttribute('aria-expanded', on); }
$('rail-rec').onclick = (e) => { e.stopPropagation(); railMenu($('rail-menu').hidden); };
document.addEventListener('click', () => railMenu(false));
document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && !$('rail-menu').hidden) { railMenu(false); $('rail-rec').focus(); } });
const shownSide = () => $('grip').getBoundingClientRect().left + 1;     // в узком окне уже, чем выбрано
$('grip').onpointerdown = (e) => {
  if (e.button) return;
  const from = e.clientX, was = shownSide(), before = folded(), width = sideW;
  let moved = false;
  $('grip').setPointerCapture(e.pointerId); document.body.classList.add('sizing');
  $('grip').onpointermove = (m) => {
    if (!(moved ||= Math.abs(m.clientX - from) > 2)) return;
    const w = was + m.clientX - from;
    if (before && folded() !== w < OPEN_AT) setFold(w < OPEN_AT, false);      // открытый список сворачивает только кнопка
    if (!folded()) setSide(w, false);
  };
  $('grip').onlostpointercapture = () => {
    $('grip').onpointermove = $('grip').onlostpointercapture = null; document.body.classList.remove('sizing');
    if (!moved) return;
    if (folded()) setSide(width, false); else setSide(sideW);      // не дотянули — прежняя ширина ждёт
    if (folded() !== before) setFold(folded());
  };
};
$('grip').ondblclick = () => folded() ? setFold(false) : setSide(SIDE.usual);
$('grip').onkeydown = (e) => {
  const step = { ArrowLeft: -16, ArrowRight: 16 }[e.key];
  if (!step && e.key !== 'Home') return;
  e.preventDefault();
  if (folded()) { if (step !== -16) setFold(false); }
  else setSide(step ? shownSide() + step : SIDE.usual);
};
function fold(on) { setFold(on); $(on ? 'unfold' : 'fold').focus({ preventScroll: true }); }
$('fold').onclick = () => fold(true);
$('unfold').onclick = $('rail-note').onclick = () => fold(false);
function ways(on) { $('ways-menu').hidden = !on; $('ways').setAttribute('aria-expanded', on); }
$('ways').onclick = (e) => { e.stopPropagation(); ways($('ways-menu').hidden); };
$('folder').onclick = () => api('open_folder').catch(fail);
const pickFile = () => $('import-file').click();
$('import').onclick = pickFile;
$('import-file').onchange = () => {
  const files = [...$('import-file').files];
  $('import-file').value = ''; importFiles(files);
};
let importing = false;
async function importFiles(files) {
  if (!files.length) return;
  if (importing) { toast('Подождите, ещё загружаются прошлые файлы', true); return; }
  importing = true;
  const bad = [];
  let good = 0;
  try {
    const { privacy_mode } = await api('settings', null, 'GET');
    for (const [i, file] of files.entries()) {
      toast(files.length > 1 ? `Загружаю ${i + 1} из ${files.length}: «${file.name}»…` : `Загружаю «${file.name}»…`);
      try {
        const form = new FormData();
        form.append('private', privacy_mode); form.append('file', file);
        const r = await fetch('/api/import', { method: 'POST', body: form });
        const data = await r.json().catch(() => ({}));
        if (!r.ok) throw new Error(data.detail || ('Ошибка ' + r.status));
        good++; tick();
      } catch (e) { bad.push(e.message); }
    }
    if (bad.length) toast(bad.length === 1 ? bad[0] : `Не загрузилось файлов: ${bad.length}. ${bad[0]}`, true);
    else toast(good === 1 ? `«${files[0].name}» в очереди на расшифровку` : `В очереди на расшифровку файлов: ${good}`);
  } catch (e) { fail(e); } finally { importing = false; }
}
// файл можно бросить в любое место окна
const hasFiles = (e) => [...e.dataTransfer?.types || []].includes('Files');
const dropOn = (on) => { $('drop-here').hidden = !on; };
addEventListener('dragenter', (e) => { if (hasFiles(e)) { e.preventDefault(); dropOn(true); } });
addEventListener('dragover', (e) => { if (hasFiles(e)) { e.preventDefault(); e.dataTransfer.dropEffect = 'copy'; } });
addEventListener('dragleave', (e) => { if (!e.relatedTarget) dropOn(false); });
addEventListener('drop', (e) => { if (hasFiles(e)) { e.preventDefault(); dropOn(false); importFiles([...e.dataTransfer.files]); } });

/* ---------- очередь ---------- */
let lastQueue = '';
function renderQueue(items) {
  const delayed = i => i.state === 'ready' && Date.parse(i.retry_at) > Date.now();
  const key = JSON.stringify([items, items.map(delayed)]);
  if (key === lastQueue) return;
  lastQueue = key;
  const labels = { failed: 'Сбой расшифровки', waiting: 'Отложено', processing: 'Расшифровываю',
    cancelled: 'Без расшифровки', cancelling: 'Завершаю отмену…' };
  const button = (action, i, title) => `<button class="btn" data-${action}="${esc(i.name)}">${title}</button>`;
  $('queue').innerHTML = items.length ? '<div class="day">Очередь</div>' + items.map(i => {
    const t = i.name.match(/_(\d\d)-(\d\d)/);
    const info = [i.source_app, t && `${t[1]}:${t[2]}`, clock(i.duration_sec || 0)].filter(Boolean).join(', ');
    const stuck = i.state === 'failed' || i.state === 'waiting', held = i.state === 'cancelled';
    const note = held ? 'Аудио сохранено до ручного запуска или удаления.' :
      delayed(i) ? 'Можно отменить до отправки.' : i.state === 'processing' ? 'Уже отправленное аудио может быть учтено в лимите.' : i.error;
    return `<div class="job ${i.state === 'failed' ? 'bad' : ''}"><b>${labels[i.state] || 'В очереди'}</b>${esc(info)}
      ${note ? `<div>${esc(note)}</div>` : ''}${i.private ? '<div>Приватная запись: расшифровывается только на этом компьютере.</div>' : ''}<div class="row">
      ${!held && i.state !== 'cancelling' ? button('cancel', i, 'Отменить') : ''}
      ${i.private && (stuck || held) ? button('cloud', i, 'Разрешить облако') : ''}
      ${held || stuck ? button('retry', i, held ? 'Расшифровать' : 'Повторить') + button('drop', i, 'Удалить') : ''}</div></div>`;
  }).join('') : '';
  $('queue').querySelectorAll('[data-cloud]').forEach(b => b.onclick = () => armed(b, 'Точно отправить?', () =>
    api('intake/allow_cloud', { name: b.dataset.cloud }).then(() => { toast('Запись уйдёт в облако'); tick(); }, fail)));
  $('queue').querySelectorAll('[data-cancel]').forEach(b => b.onclick = () =>
    api('intake/cancel', { name: b.dataset.cancel }).then(() => { toast('Отмена принята. Новых отправок не будет'); tick(); }, fail));
  $('queue').querySelectorAll('[data-retry]').forEach(b => b.onclick = () =>
    api('intake/retry', { name: b.dataset.retry }).then(r => { if (!r.ok) toast('Запись пока недоступна', true); tick(); }, fail));
  $('queue').querySelectorAll('[data-drop]').forEach(b => b.onclick = () => armed(b, 'Точно удалить?', () =>
    api('intake/delete', { name: b.dataset.drop }).then(() => { toast('Запись в Корзине'); tick(); }, fail)));
}

/* ---------- список встреч ---------- */
let entries = [], selected = null, lastEntries = null;
let searchTimer, searchRequest = 0, searchResult = null;
const nameOf = (e) => e.title || (e.preview ? `«${e.preview}»` : 'Без речи');
const query = () => $('search').value.trim();
function renderEntries() {
  const q = query(), matches = searchResult?.q === q ? searchResult : null;
  const shown = q ? matches?.entries || [] : entries;
  const empty = !q ? 'Здесь появятся ваши встречи' : !matches ? 'Ищу по тексту встреч…'
    : matches.error ? 'Поиск недоступен. <button class="text-btn" id="search-retry">Повторить</button>' : 'Ничего не нашлось';
  let day = '';
  $('entries').innerHTML = shown.map(e => {
    const d = dayText(e.date), head = d !== day ? `<div class="day">${d}</div>` : '';
    day = d;
    return `${head}<button class="entry ${e.title ? '' : 'plain'}" data-rel="${esc(e.rel)}" aria-current="${e.rel === selected}">
      <b>${esc(nameOf(e))}</b>${e.topic ? `<small>${esc(e.topic)}</small>` : ''}
      <small>${esc([label(e.source_app), (e.date || '').slice(11), durText(e.duration), e.project].filter(Boolean).join(', '))}</small>
      ${q && e.match ? `<small class="match">${esc(e.match)}</small>` : ''}</button>`;
  }).join('') || `<div class="none">${empty}</div>`;
  $('entries').querySelectorAll('.entry').forEach(b => b.onclick = () => openEntry(b.dataset.rel));
  if ($('search-retry')) $('search-retry').onclick = () => scheduleSearch(0);
}
async function findEntries(q, mine) {
  try {
    const list = await api('journal?q=' + encodeURIComponent(q), null, 'GET');
    if (mine === searchRequest) searchResult = { q, entries: list };
  } catch (e) {
    if (mine === searchRequest && searchResult?.q !== q) searchResult = { q, error: true };
  }
  if (mine === searchRequest) renderEntries();
}
function scheduleSearch(delay) {
  clearTimeout(searchTimer);
  const q = query(), mine = ++searchRequest;
  if (q) searchTimer = setTimeout(() => findEntries(q, mine), delay);
}
const askable = () => query().split(/\s+/).length > 1;     // одно слово ищут, фразу могут и спросить
function askRow() {
  $('ask-btn').hidden = !askable();
  $('ask-label').textContent = 'Спросить ИИ: «' + query() + '»';
}
$('search').oninput = () => {
  searchResult = null; askRow();
  renderEntries(); scheduleSearch(220);
};
$('search').onkeydown = (e) => { if (e.key === 'ArrowDown' && askable()) { e.preventDefault(); $('ask-btn').focus(); } };

/* ---------- разбор файла ---------- */
function parseMd(text) {
  const fm = {};
  let body = text;
  if (text.startsWith('---')) {
    const end = text.indexOf('\n---', 3);
    text.slice(3, end).split('\n').forEach(l => {
      const i = l.indexOf(':');
      if (i > 0) fm[l.slice(0, i).trim()] = l.slice(i + 1).trim().replace(/^"|"$/g, '');
    });
    body = text.slice(end + 4);
  }
  const turns = [], digest = [];
  let cur = null, sec = null, task = 0;
  body.split('\n').forEach(l => {
    const m = l.match(/^\*\*(.+?)\*\* \(([\d:]+)\)\s*$/), h = l.match(/^## (.+)$/);
    if (m) { cur = { who: m[1], ts: m[2], at: toSec(m[2]), text: '' }; turns.push(cur); }
    else if (h && !cur) { sec = h[1] === TALK ? null : { title: h[1], items: [] }; if (sec) digest.push(sec); }
    else if (sec && !cur && l.startsWith('- ')) {
      const t = l.match(/^- \[([ x])\] (.*)$/);
      sec.items.push(t ? { text: t[2], done: t[1] === 'x', task: task++ } : { text: l.slice(2) });
    } else if (l.trim() && cur) cur.text += (cur.text ? ' ' : '') + l.trim();
  });
  return { fm, turns, digest };
}

/* ---------- лента ---------- */
const lane = (i) => `var(--l${i % 8})`;
function logHtml(turns, people, total) {
  const H = 22, W = 1000, x = (t) => +(t / total * W).toFixed(2);
  const step = [10, 30, 60, 120, 300, 600, 900, 1800, 3600].find(s => total / s <= 9) || 7200;
  let grid = '', marks = '<span style="left:0">0:00</span>';
  for (let t = step; t < total; t += step) {
    grid += `<path class="grid" d="M${x(t)} 0V${people.length * H}"/>`;
    if (t < total - step * .6) marks += `<span style="left:${x(t) / 10}%">${clock(t)}</span>`;
  }
  for (let i = 0; i <= people.length; i++) grid += `<path class="grid" d="M0 ${i * H}H${W}"/>`;
  const ink = turns.map((t, i) => {
    // речь заканчивается раньше, чем начинает следующий, если сказано мало
    const next = turns[i + 1] ? turns[i + 1].at : total;
    const end = Math.min(Math.max(next, t.at + 1), t.at + t.text.length / 13 + 1, total), n = people.indexOf(t.who);
    return `<rect x="${x(t.at)}" y="${n * H + 4}" width="${Math.max(2, x(end) - x(t.at))}" height="${H - 8}" fill="${lane(n)}"/>`;
  }).join('');
  return `<div class="log" id="log"><div class="lanes" style="--n:${people.length}">
    ${people.map((p, i) => `<button class="lane-name" data-who="${esc(p)}" style="grid-row:${i + 1}"
      title="${say(p)}: нажмите, чтобы подписать">${say(p)}</button>`).join('')}
    <div class="plot" id="plot" title="Перейти к этому месту разговора">
      <svg viewBox="0 0 ${W} ${people.length * H}" preserveAspectRatio="none" aria-hidden="true"><g>${grid}</g><g class="ink">${ink}</g></svg>
      <i class="cursor" id="cursor" style="left:0"></i></div>
    <div class="scale">${marks}<span style="left:100%">${clock(total)}</span></div></div>
    <div class="listen" id="listen" hidden><span id="listen-title"></span>
      <select class="field" id="listen-side" aria-label="Чей звук"><option value="">Все</option><option value="sys">Собеседники</option><option value="mic">Мой микрофон</option></select>
      <button class="btn square" id="listen-close" type="button" aria-label="Закрыть аудио">${icon('close')}</button>
      <audio id="listen-audio" controls preload="none" aria-labelledby="listen-title"></audio>
      <div class="listen-error" id="listen-error" role="status" hidden></div></div></div>`;
}

/* ---------- встреча ---------- */
const rawRel = (rel) => rel.replace(/([^/]+)$/, '_raw/$1');
const inline = (t) => say(t).replace(/\*\*(.+?)\*\*/g, '<b>$1</b>');
let showRaw = false, aiState = { working: [], errors: {} }, ask = 0;
function setPressedView(id) {
  ['home-btn', 'gear', 'dict-btn', 'overview-btn', 'brief-btn', 'ask-btn', 'history-btn'].forEach(btn => $(btn).setAttribute('aria-pressed', btn === id));
}
const taskIdentity = (key, text) => key ? ` data-task-key="${esc(key)}"` : ` data-task-text="${esc(text)}"`;
function wireTasks(container, rel, saved) {
  container.querySelectorAll('[data-task]').forEach(c => c.onchange = async () => {
    const done = c.checked, { task, taskKey, taskText } = c.dataset;
    c.disabled = true;
    try { await api('transcript/task', { rel: rel || c.dataset.rel, index: +task, key: taskKey, expected_text: taskText, done }); saved?.(); }
    catch (e) { c.checked = !done; fail(e); }
    finally { c.disabled = false; }
  });
}

const PARTS = [['sum', 'Итоги'], ['talk', 'Разговор']];
let part = 'sum';                                   // открытая вкладка встречи
function showPart(id) {
  if (!$('sheet').querySelector('section.sum')) return;       // итогов нет — виден только разговор
  part = id;
  $('sheet').querySelector('section.sum').hidden = id !== 'sum';
  $('sheet').querySelector('.talk').hidden = id !== 'talk';
  $('sheet').querySelectorAll('.tabs [data-tab]').forEach(b => b.setAttribute('aria-pressed', b.dataset.tab === id));
  if (id === 'sum') stopPlayback();
  updateLogHeight();
}
async function openEntry(rel, opts = {}) {
  const fresh = rel !== selected || opts.auto, top = fresh ? 0 : $('sheet').scrollTop;
  if (fresh) { showRaw = false; part = 'sum'; }
  if (opts.at) part = 'talk';
  if (opts.task !== undefined) part = 'sum';
  if (opts.raw !== undefined) showRaw = opts.raw;
  if (opts.task !== undefined) showRaw = false;
  selected = rel;
  setPressedView();
  if (!opts.auto) document.body.classList.add('reading');
  renderEntries();
  const mine = ++ask, entry = entries.find(e => e.rel === rel) || searchResult?.entries?.find(e => e.rel === rel) || {};
  const r = await fetch('/api/transcript?rel=' + encodeURIComponent(showRaw ? rawRel(rel) : rel)).catch(() => null);
  const text = r && r.ok ? await r.text() : null;
  if (mine !== ask) return;                         // уже открыли другую встречу
  stopPlayback();
  if (text === null) { blank('Файл не найден', 'Возможно, его удалили или переименовали в папке.'); return; }
  const { fm, turns, digest } = parseMd(text);
  const people = [...new Set(turns.map(t => t.who))], last = turns[turns.length - 1];
  const total = Math.max(durSec(fm.duration), last ? last.at + 2 : 0, 1);
  const working = aiState.working.includes(rel), err = aiState.errors[rel];
  const sum = showRaw ? [] : digest.filter(d => d.items.length);
  const note = working ? '<div class="say">ИИ приводит текст в порядок и пишет итоги. Обычно до пары минут.</div>'
    : err ? `<div class="say bad">${esc(err)}</div>`
    : fm.private === 'true' ? '<div class="say">Записано в приватном режиме: текст и звук не отправляются. <button class="btn" id="a-cloud">Разрешить облако для этой встречи</button></div>'
    : fm.ai_todo ? '<div class="say bad">ИИ обработал часть записи. Программа повторит попытку автоматически.</div>'
    : showRaw ? '<div class="say">Исходный текст, как его услышал распознаватель.</div>' : '';
  const known = Object.values((aiState.auto_named || {})[rel] || {}).join(', ');
  const item = (i) => {
    if (i.task === undefined) return `<li>${inline(i.text)}</li>`;
    const key = entry.task_texts?.[i.task] === i.text ? entry.task_keys?.[i.task] : undefined;
    return `<li class="task-place"><label><input type="checkbox" data-task="${i.task}"${taskIdentity(key, i.text)}
      ${i.done ? 'checked' : ''}><span>${inline(i.text)}</span></label></li>`;
  };
  // «Кратко» во всю ширину, остальные блоки парами; оставшийся без пары тоже во всю ширину
  const lead = sum[0]?.title === SUMMARY ? 1 : 0;
  const wide = (d, i) => i < lead || (i === sum.length - 1 && (sum.length - lead) % 2 === 1);
  const projects = [...new Set(entries.map(e => e.project).filter(Boolean))].sort((a, b) => a.localeCompare(b, 'ru'));
  const timestamp = (t) => entry.audio === false ? `<time>${esc(t.ts)}</time>`
    : `<button class="turn-play" type="button" data-listen="${t.at}" aria-label="Послушать с ${esc(t.ts)}">${icon('play')}<time>${esc(t.ts)}</time></button>`;

  $('sheet').innerHTML = `<div class="wrap"><button class="btn back" id="back">К списку</button>
    <div class="head"><div><h1><button id="title" title="Переименовать">${esc(nameOf(entry.rel ? entry : fm))}</button></h1>
      ${fm.topic ? `<div class="meta">${esc(fm.topic)}</div>` : ''}<div class="meta">${esc([label(fm.source_app), `${dayText(fm.date)} ${(fm.date || '').slice(11)}`, durText(fm.duration)].filter(Boolean).join(', '))}</div>
      <button class="chip-btn" id="project-chip" type="button" aria-expanded="false">${icon('folder')}<span>${esc(entry.project ?? fm.project ?? '') || 'Добавить в проект'}</span></button>
      <form class="project" id="project-form" hidden><input class="field" id="project-name" aria-label="Проект" list="project-list" value="${esc(entry.project ?? fm.project)}" placeholder="Название проекта" autocomplete="off">
      <datalist id="project-list">${projects.map(project => `<option value="${esc(project)}">`).join('')}</datalist>
      <button class="btn" id="project-save" disabled>Сохранить</button></form><span class="hints" id="project-hints"></span></div>
      <div class="acts"><button class="btn main" id="a-share">${icon('share')}Поделиться</button>
        <button class="btn square" id="a-more" aria-label="Ещё" aria-expanded="false">${icon('more')}</button>
        <div class="menu" id="menu" hidden>
          <button id="a-ai" ${working ? 'disabled' : ''}>${entry.ai ? 'Обработать ИИ заново' : 'Обработать ИИ'}</button>
          ${entry.raw ? `<button id="a-raw">${showRaw ? 'Показать обработанный текст' : 'Показать исходный текст'}</button>` : ''}
          <button id="a-open">Открыть файл</button><button id="a-reveal">Показать в папке</button>
          <button class="del" id="a-del">Удалить</button></div></div></div>
    ${note}${known ? `<div class="say">Узнал по голосу: ${esc(known)}. Если ошибся, нажмите на имя вверху «Разговора».</div>` : ''}
    <div id="doubts"></div><div class="clarify"><div id="ppl"></div><div id="series"></div></div>
    ${sum.length ? tabs('Часть встречи', PARTS, part) : ''}
    <div class="cols">
      ${sum.length ? `<section class="sum"><div class="digest">${sum.map((d, i) => `<div class="${wide(d, i) ? 'wide' : ''}"><h2>${say(d.title)}</h2><ul>${d.items.map(item).join('')}</ul></div>`).join('')}</div><div class="more"><div id="figures"></div><div id="series-comparison"></div></div></section>` : ''}
      <section class="talk">${turns.length ? logHtml(turns, people, total) : ''}<div class="talk-top"><h2 ${sum.length ? 'hidden' : ''}>Разговор</h2>${turns.some(t => !EN && /[A-Za-z]{2,}[^\u0400-\u04ff]{20,}/.test(t.text)) ? `<button class="quiet" id="a-tr">${icon('lang')}<span>Перевести английские реплики</span></button>` : ''}</div>${sum.length ? '' : '<div class="more"><div id="figures"></div><div id="series-comparison"></div></div>'}${turns.length && entry.audio === false ? '<p class="d audio-missing">Аудио недоступно</p>' : ''}
      ${turns.map(t => `<div class="turn">
        <div class="who" style="--c:${lane(people.indexOf(t.who))}"><i></i>${say(t.who)} ${timestamp(t)}</div><p>${esc(t.text)}</p></div>`).join('')
        || '<p>Речь не распознана: на записи тишина или неразборчивый шум.</p>'}</section></div>
    ${turns.length && !showRaw && fm.private !== 'true' ? `<div class="ask-here" id="ask-here"><div id="here-out" aria-live="polite"></div>
      <form><input class="field" id="here-q" maxlength="300" autocomplete="off" aria-label="Вопрос об этой встрече" placeholder="Спросить об этой встрече"><button class="btn" id="here-go">Спросить</button></form></div>` : ''}</div>`;
  $('sheet').onscroll = null;
  if (turns.length) {
    wireLog(turns, total, fresh);
    wirePlayback(rel);
  }
  showPart(part);
  $('sheet').querySelectorAll('.tabs [data-tab]').forEach(b => b.onclick = () => {
    const bar = b.parentNode, above = bar.getBoundingClientRect().top - $('sheet').getBoundingClientRect().top;
    showPart(b.dataset.tab);
    if (above < 0) bar.scrollIntoView({ block: 'start' });
  });
  $('sheet').scrollTop = top;
  wireAskHere(rel, turns);
  if (!showRaw && !working && people.some(p => UNNAMED.test(p))) whoSpoke(rel, people, mine);
  if (!showRaw && turns.length) showFigures(rel, mine);
  if (!showRaw) {
    seriesAsk(rel, mine);
    seriesCompare(rel, mine);
  }

  $('back').onclick = () => { stopPlayback(); document.body.classList.remove('reading'); };
  if ($('a-tr')) $('a-tr').onclick = async () => {
    const b = $('a-tr'); b.disabled = true; b.lastChild.textContent = 'Перевожу на этом компьютере…';
    try {
      const { turns: ru } = await api('transcript/translation?rel=' + encodeURIComponent(showRaw ? rawRel(rel) : rel), null, 'GET');
      if (mine !== ask) return;
      const rows = $('sheet').querySelectorAll('.talk .turn');
      for (const [i, text] of Object.entries(ru)) rows[i]?.append(Object.assign(document.createElement('p'), { className: 'tr', textContent: text }));
      b.remove();
    } catch (e) { fail(e); b.disabled = false; b.lastChild.textContent = 'Перевести английские реплики'; }
  };
  if ($('a-cloud')) $('a-cloud').onclick = () => armed($('a-cloud'), 'Точно отправить?', async () => {
    try { await api('transcript/allow_cloud', { rel, session: fm.session || '' }); toast('Разрешено только для этой встречи'); openEntry(rel); } catch (e) { fail(e); }
  });
  wireProject(rel);
  if (!(entry.project ?? fm.project)) api('transcript/projects?rel=' + encodeURIComponent(rel), null, 'GET').then(({ projects }) => {
    if (mine !== ask || !$('project-hints') || !projects.length) return;
    $('project-hints').innerHTML = 'Похоже на: ' + projects.map(p => `<button class="text-btn" type="button">${esc(p)}</button>`).join(' ');
    $('project-hints').querySelectorAll('button').forEach(b => b.onclick = () => {
      $('project-name').value = b.textContent; $('project-save').disabled = false; $('project-form').requestSubmit($('project-save'));
    });
  }, () => {});
  $('a-share').onclick = () => openShare(rel, sum.map(d => d.title));
  $('a-more').onclick = (e) => { e.stopPropagation(); menu($('menu').hidden); };
  $('a-ai').onclick = async () => {
    menu(false);
    try { await api('transcript/enhance', { rel }); aiState.working.push(rel); openEntry(rel, { raw: false }); } catch (e) { fail(e); }
  };
  if ($('a-raw')) $('a-raw').onclick = () => openEntry(rel, { raw: !showRaw });
  $('a-open').onclick = () => { menu(false); api('transcript/open', { rel }).catch(fail); };
  $('a-reveal').onclick = () => { menu(false); api('transcript/reveal', { rel }).catch(fail); };
  $('a-del').onclick = (e) => {
    e.stopPropagation();
    armed(e.currentTarget, 'Точно? Уйдёт в Корзину', async () => {
      try {
        await api('transcript/delete', { rel });
        selected = null; document.body.classList.remove('reading'); setPressedView();
        blank('Запись в Корзине', 'Её можно восстановить оттуда, если передумаете.'); loadEntries(true);
      } catch (err) { fail(err); }
    });
  };
  $('title').onclick = () => edit($('title'), entry.title || '', 'Название встречи', async (v) => {
    const res = await api('transcript/title', { rel, title: v });
    selected = res.rel; await loadEntries(true);
  });
  document.querySelectorAll('.lane-name').forEach(b => b.onclick = () => {
    const old = b.dataset.who;
    if (showRaw) { toast('Имена меняются в обработанном тексте'); return; }
    edit(b, old === YOU || UNNAMED.test(old) ? '' : old, label(old), async (v) => {
      await api('transcript/rename_speaker', { rel, old, new: v });
      toast(`«${label(old)}» теперь «${v}»`); await loadEntries(true);
    });
  });
  wireTasks($('sheet'), rel);
  if (opts.at) {
    const turn = [...$('sheet').querySelectorAll('.talk .turn')][turns.findIndex(t => t.ts === opts.at && (!opts.who || t.who === opts.who))];
    if (turn) { turn.scrollIntoView({ block: 'center' }); turn.querySelector('.turn-play')?.focus({ preventScroll: true }); }
  }
  if (opts.task !== undefined) {
    const task = $('sheet').querySelector(`[data-task="${+opts.task}"]`);
    if (task) { task.focus({ preventScroll: true }); task.closest('li').scrollIntoView({ block: 'center' }); }
  }
}
/* вопрос об открытой встрече: ответ помнится, пока программа открыта */
const askedHere = new Map();
let drawHere = () => {};                             // только открытая сейчас встреча
function wireAskHere(rel, turns) {
  const box = $('ask-here');
  if (!box) return;
  const out = $('here-out'), form = box.querySelector('form');
  const before = Object.entries(aiState.renamed || {}).find(([, now]) => now === rel)?.[0];      // ИИ переименовал файл
  const state = askedHere.get(rel) || askedHere.get(before) || {};
  const draw = () => {
    if (!box.isConnected) return;
    $('here-go').disabled = !!state.busy;
    const r = state.r;
    if (state.busy || !r) { out.innerHTML = state.busy ? '<p class="d">Ищу ответ…</p>' : ''; return; }
    const lead = r.answer ? `<p class="answer">${esc(r.answer)}</p>${r.check ? '<p class="err">В ответе есть число, которого нет в отрывках. Проверьте по разговору.</p>' : ''}`
      : `<p class="d">${r.failed ? 'Groq не ответил или лимит на сегодня исчерпан.' : r.cloud ? 'Прямого ответа в этой встрече нет.' : 'ИИ-обработка выключена или нет ключа Groq.'} ${r.sources.length ? 'Ближе всего к вопросу:' : 'Похожих мест тоже не нашлось.'}</p>`;
    out.innerHTML = `<button class="nav square here-x" type="button" aria-label="Убрать ответ">${icon('close')}</button>${lead}
      <ul>${r.sources.slice(0, 4).map((s, i) => `<li><button class="text-btn" type="button" data-i="${i}">${esc([label(s.who), s.at].filter(Boolean).join(', '))}</button> ${esc(s.text.length > 160 ? s.text.slice(0, 160) + '…' : s.text)}</li>`).join('')}</ul>
      ${r.answer ? '<p class="d">Ответ написал ИИ. Сверьте его с цитатами.</p>' : ''}`;
    out.querySelector('.here-x').onclick = () => { state.r = null; draw(); $('here-q').focus(); };
    out.querySelectorAll('[data-i]').forEach(b => b.onclick = () => {
      const s = r.sources[+b.dataset.i], n = s.at ? turns.findIndex(t => t.ts === s.at && t.who === s.who) : -1;
      const place = n >= 0 ? $('sheet').querySelectorAll('.talk .turn')[n] : $('sheet').querySelector('.sum');
      if (!place) return;
      showPart(n >= 0 ? 'talk' : 'sum');
      place.scrollIntoView({ block: n >= 0 ? 'center' : 'start', behavior: calm.matches ? 'auto' : 'smooth' });
      place.classList.remove('hit'); void place.offsetWidth; place.classList.add('hit');
    });
  };
  $('here-q').value = state.q || '';
  form.onsubmit = async (e) => {
    e.preventDefault();
    const q = $('here-q').value.trim();
    if (!q || state.busy) return;
    Object.assign(state, { q, r: null, busy: true }); askedHere.set(rel, state); draw();
    try { state.r = await api('ask', { question: q, rel: (aiState.renamed || {})[rel] || rel }); } catch (err) { fail(err); }
    state.busy = false;
    drawHere();
  };
  drawHere = draw; draw();
}
function wireProject(rel) {
  const input = $('project-name'), save = $('project-save');
  let project = input.value;
  const chip = $('project-chip'), form = $('project-form'), hints = $('project-hints');
  const show = (on) => { form.hidden = !on; chip.hidden = on; chip.setAttribute('aria-expanded', on); };
  chip.onclick = () => { show(true); input.focus(); input.select(); };
  form.onkeydown = (e) => { if (e.key === 'Escape') { e.stopPropagation(); input.value = project; input.oninput(); show(false); chip.focus(); } };
  input.oninput = () => { save.disabled = input.value.trim() === project; };
  $('project-form').onsubmit = async (e) => {
    e.preventDefault();
    const value = input.value.trim();
    if (value === project || input.readOnly) return;
    input.readOnly = true; save.disabled = true;
    try {
      const result = await api('transcript/project', { rel, project: value });
      project = result.project ?? value;
      input.value = project; chip.querySelector('span').textContent = project || 'Добавить в проект';
      hints.replaceChildren(); show(false);
      await loadEntries(true);
      toast('Проект сохранён');
    } catch (err) { fail(err); }
    finally { input.readOnly = false; input.oninput(); }
  };
}
/* ---------- регулярный созвон ---------- */
async function seriesAsk(rel, mine) {
  const r = await api('series/suggest?rel=' + encodeURIComponent(rel), null, 'GET').catch(() => null);
  const s = r && r.series;
  if (mine !== ask || !s || !$('series')) return;
  const who = s.people.length > 1 ? s.people.slice(0, -1).join(', ') + ' и ' + s.people.slice(-1) : s.people[0];
  $('series').innerHTML = `<details class="ppl"><summary><b>Это регулярный созвон?</b> <span class="d">${esc(who)}, уже ${s.count}-й раз</span></summary>
    <p>Вы созваниваетесь ${esc(s.days)} около ${esc(s.time)}: ${esc(who)}. Уже ${s.count} раз${!EN && s.count % 10 >= 2 && s.count % 10 <= 4 && (s.count < 10 || s.count > 20) ? '\u0430' : ''}.
      Как назвать эти встречи? Название получат и прошлые, и следующие.</p>
    <form><input class="field" value="Планёрка" aria-label="Название регулярного созвона"><button class="btn main">Назвать</button>
      <button class="btn" type="button" id="series-no">Не повторяется</button></form></details>`;
  updateLogHeight();
  $('series').querySelector('form').onsubmit = async (e) => {
    e.preventDefault();
    const name = e.target.querySelector('input').value.trim();
    if (!name) return;
    try {
      const res = await api('series', { rel, name });
      toast(`«${name}»: ${res.count} встреч${EN ? '' : res.count === 1 ? '\u0430' : res.count < 5 ? '\u0438' : ''}`);
      selected = res.rel; await loadEntries(true); openEntry(res.rel);
    } catch (err) { fail(err); }
  };
  $('series-no').onclick = () => api('series', { ignore: s.key }).then(() => { $('series').innerHTML = ''; }, fail);
}
async function seriesCompare(rel, mine) {
  const result = await api('series/compare?rel=' + encodeURIComponent(rel), null, 'GET').catch(() => null);
  const previous = result?.previous;
  if (mine !== ask || !previous) return;
  const sections = [
    ['Новые пункты', result.added], ['Пункты прошлой встречи', result.removed], ['Открытые задачи с прошлой встречи', result.open_tasks],
  ].filter(([, items]) => items.length);
  $('series-comparison').innerHTML = `<details class="series-compare"><summary>Сравнение с прошлой встречей</summary>
    <div class="meta"><button class="text-btn" id="previous-meeting">${esc(previous.title || 'Прошлая встреча')}</button>
      <span>${esc(dayText(previous.date))}</span></div>
    ${sections.map(([title, items]) => `<h3>${title}</h3><ul>${items.map(item => `<li>${inline(item)}</li>`).join('')}</ul>`).join('') ||
      '<p class="d">Итоги и решения совпадают. Открытых задач с прошлой встречи нет.</p>'}</details>`;
  $('previous-meeting').onclick = () => openEntry(previous.rel);
}

/* ---------- аудио ---------- */
let listenSide = '';                                // чью дорожку слушаем, до закрытия программы
let player = null, playerButton = null, playbackRequest = 0;
function stopPlayback() {
  playbackRequest++;
  if (player) {
    player.pause(); player.onerror = null; player.removeAttribute('src'); player.load(); player = null;
  }
  if (playerButton) { playerButton.removeAttribute('aria-current'); playerButton = null; }
  if ($('listen')) { $('listen').hidden = true; updateLogHeight(); }
}
function wirePlayback(rel) {
  const audio = $('listen-audio'), error = $('listen-error');
  $('listen-close').onclick = () => {
    const button = playerButton;
    stopPlayback(); button?.focus({ preventScroll: true });
  };
  $('listen-side').value = listenSide;
  $('listen-side').onchange = () => { listenSide = $('listen-side').value; playerButton?.click(); };
  $('sheet').querySelectorAll('[data-listen]').forEach(button => button.onclick = () => {
    stopPlayback();
    const mine = playbackRequest, start = +button.dataset.listen;
    player = audio; playerButton = button;
    button.setAttribute('aria-current', true);
    $('listen-title').textContent = `Аудио с ${clock(start)}`;
    $('listen').hidden = false; error.hidden = true; audio.hidden = false;
    const unavailable = () => {
      if (mine !== playbackRequest) return;
      error.textContent = 'Не удалось воспроизвести этот фрагмент.';
      error.hidden = false; audio.hidden = true;
      button.removeAttribute('aria-current');
      updateLogHeight();
    };
    audio.onerror = unavailable;
    audio.src = `/api/transcript/audio?rel=${encodeURIComponent(rel)}&start=${start}&side=${listenSide}`;
    audio.play().catch(unavailable);
    updateLogHeight(); $('log').scrollTop = $('log').scrollHeight;
  });
}

/* ---------- кто говорил ---------- */
const later = new Set();
async function whoSpoke(rel, people, mine) {
  const r = await api('transcript/people?rel=' + encodeURIComponent(rel), null, 'GET').catch(() => null);
  if (mine !== ask || !r || !r.people.length || !$('ppl')) return;
  $('ppl').innerHTML = `<details class="ppl" open><summary><b>Кто говорил?</b> <span class="d">Подпишите голоса, и имена появятся во всей встрече</span></summary>
    ${r.people.map(p => `<form data-who="${esc(p.who)}"><span class="who" style="--c:${lane(people.indexOf(p.who))}"><i></i>${say(p.who)}</span>
      ${p.sample ? `<button class="btn square" type="button" data-play aria-label="Послушать: ${say(p.who)}" title="Послушать голос">${icon('play')}</button>` : ''}
      ${p.guess ? `<button class="btn main" type="button" data-guess="${esc(p.guess)}" title="${p.how === 'voice' ? 'Узнал по голосу' : 'Так к нему обращались в разговоре'}">Это ${esc(p.guess)}</button>` : ''}
      <input class="field" list="known" placeholder="${p.guess ? 'Другое имя' : 'Имя'}" aria-label="Имя: ${say(p.who)}"><button class="btn">Подписать</button></form>`).join('')}
    <datalist id="known">${r.known.map(n => `<option value="${esc(n)}">`).join('')}</datalist>
    ${r.voice ? '<p class="d">Подпишите один раз, и на следующих встречах я предложу имя по голосу.</p>' : ''}</details>`;
  updateLogHeight();
  const fold = $('ppl').firstChild;
  fold.open = !later.has(rel);                       // свёрнутое остаётся свёрнутым
  fold.ontoggle = () => { fold.open ? later.delete(rel) : later.add(rel); updateLogHeight(); };
  $('ppl').querySelectorAll('form').forEach(f => {
    const old = f.dataset.who, name = async (v) => {
      if (!v) return;
      try { await api('transcript/rename_speaker', { rel, old, new: v }); toast(`«${label(old)}» теперь «${v}»`); await loadEntries(true); if (selected === rel) openEntry(rel); }
      catch (e) { fail(e); }
    };
    f.onsubmit = (e) => { e.preventDefault(); name(f.querySelector('input').value.trim()); };
    const g = f.querySelector('[data-guess]'), play = f.querySelector('[data-play]');
    if (g) g.onclick = () => name(g.dataset.guess);
    if (play) play.onclick = () => {
      stopPlayback();
      const mine = playbackRequest;
      player = new Audio(`/api/transcript/sample?rel=${encodeURIComponent(rel)}&who=${encodeURIComponent(old)}`);
      player.play().catch(() => { if (mine === playbackRequest) toast('Аудио этой встречи уже удалено', true); });
    };
  });
}

function menu(on) {
  const m = $('menu');
  if (m) { m.hidden = !on; $('a-more').setAttribute('aria-expanded', on); }
}
document.addEventListener('click', () => { menu(false); ways(false); });
document.addEventListener('keydown', (e) => {
  if (e.key !== 'Escape') return;
  const back = !$('ways-menu').hidden ? $('ways') : $('menu')?.hidden === false ? $('a-more') : null;
  menu(false); ways(false); back?.focus();
});

// правка на месте: Enter или уход с поля сохраняет, Esc отменяет
let editing = false;
function edit(btn, value, hint, save) {
  const input = document.createElement('input'), was = selected;
  input.value = value; input.placeholder = hint; input.setAttribute('aria-label', hint);
  input.style.gridRow = btn.style.gridRow;
  editing = true; btn.replaceWith(input); input.focus(); input.select();
  const finish = async (ok) => {
    if (!editing) return;
    editing = false;
    const v = input.value.trim();
    let moved = false;
    if (ok && v && v !== value) {
      try { await save(v); moved = true; } catch (e) { fail(e); }
    }
    if (selected === was || moved && input.isConnected) openEntry(selected);
  };
  input.onkeydown = (e) => { if (e.key === 'Enter') finish(true); if (e.key === 'Escape') finish(false); };
  input.onblur = () => finish(true);
}

// лента и текст связаны: клик ведёт к реплике, прокрутка двигает черту
function updateLogHeight() {
  $('sheet').style.setProperty('--stick', ($('log')?.offsetHeight || 0) + 'px');
}
function wireLog(turns, total, fresh) {
  const sheet = $('sheet'), plot = $('plot'), els = [...document.querySelectorAll('.turn')];
  updateLogHeight();
  if (fresh) plot.classList.add('enter');
  let hold = 0;
  const put = (t) => $('cursor').style.left = t / total * 100 + '%';
  plot.onclick = (e) => {
    const b = plot.getBoundingClientRect(), t = (e.clientX - b.left) / b.width * total;
    let i = turns.findIndex(x => x.at > t);
    i = i < 0 ? turns.length - 1 : Math.max(0, i - 1);
    hold = Date.now() + 900; put(turns[i].at);
    els[i].scrollIntoView({ behavior: calm.matches ? 'auto' : 'smooth', block: 'start' });
    els[i].classList.remove('hit'); void els[i].offsetWidth; els[i].classList.add('hit');
  };
  sheet.onscroll = () => {
    if (Date.now() < hold || !$('log')?.offsetHeight) return;
    const line = $('log').getBoundingClientRect().bottom + 20;
    put(turns[Math.max(0, els.findIndex(el => el.getBoundingClientRect().bottom > line))].at);
  };
}
function blank(title, text, extra = '') {
  stopPlayback();
  $('sheet').onscroll = null;
  $('sheet').innerHTML = `<div class="blank">${MARK}<h1>${esc(title)}</h1><p>${esc(text)}</p>${extra}</div>`;
}

/* ---------- поделиться ---------- */
let shareRel = null, shareTalk = true;            // сняли «Весь разговор» — до закрытия окна так и останется
const chosen = () => [...$('parts').querySelectorAll('input:checked')].map(i => i.value);
const shareDo = (action) => api('transcript/share', { rel: shareRel, parts: chosen(), action, hide: !!$('share-hide')?.checked });
let previewing = 0;
const preview = () => {
  const mine = ++previewing;
  $('share-text').value = '';                       // прежний текст мог быть полнее
  return shareDo('text').then(r => {
    if (mine !== previewing) return;
    $('share-text').value = r.text; $('share-text').scrollTop = 0; shareWarn(r.warnings);
  }, fail);
};
function shareWarn(list) {
  const box = $('share-warn'), hide = !!$('share-hide')?.checked, open = !!box.querySelector('details')?.open;
  if (!list.length) { box.innerHTML = ''; return; }
  const title = list.some(w => w.section === 'Название'), lines = list.filter(w => w.section !== 'Название').length;
  box.innerHTML = `<div class="say${hide && !title ? '' : ' bad'}"><b>${hide && lines ? `Убрано строк: ${lines}.` : 'Проверьте перед отправкой наружу.'}</b>
    ${title ? 'Внутреннее слово есть в названии встречи, оно останется.' : hide ? 'Остальное всё равно просмотрите.' : 'Похоже на внутреннее: закупка, маржа, пароли или ваши слова.'}
    ${lines ? `<label><input type="checkbox" id="share-hide" ${hide ? 'checked' : ''}> Убрать эти строки</label>` : ''}
    <details ${open ? 'open' : ''}><summary>Показать: ${list.length}</summary><ul>${list.map(w => `<li><b>${esc(w.word)}</b> · ${say(w.section)}: ${esc(w.line)}</li>`).join('')}</ul></details></div>`;
  if ($('share-hide')) $('share-hide').onchange = preview;
}
// берём свежий текст: галочку могли поменять за миг до копирования
const copyText = () => shareDo('text').then(r => navigator.clipboard.writeText(r.text));
const shared = (msg) => { if (msg) toast(msg); $('share').close(); };
function openShare(rel, have) {
  shareRel = rel;
  $('parts').innerHTML = [...have, TALK].map(p => `<label><input type="checkbox" value="${esc(p)}"
    ${p !== TALK || !have.length || shareTalk ? 'checked' : ''}>${p === TALK ? 'Весь разговор' : say(p)}</label>`).join('');
  $('parts').onchange = () => { if (have.length) shareTalk = chosen().includes(TALK); preview(); }; $('share-warn').innerHTML = ''; $('share-text').value = '';
  preview(); $('share').showModal();
}
$('share-x').onclick = () => $('share').close();
$('share').onclick = (e) => { if (e.target === $('share')) $('share').close(); };
$('sh-copy').onclick = () => copyText().then(() => shared('Текст скопирован'), fail);
$('sh-file').onclick = () => shareDo('file').then(() => shared('Файл Word скопирован, вставьте его через Ctrl+V'), fail);
$('sh-txt').onclick = () => shareDo('txt').then(() => shared('Файл .txt скопирован, вставьте его через Ctrl+V'), fail);
$('sh-reveal').onclick = () => shareDo('reveal').then(() => shared(), fail);
$('sh-mail').onclick = () => copyText().then(() => shareDo('mail'))
  .then(() => shared('Текст скопирован, вставьте его в письмо через Ctrl+V'), fail);

const tabs = (label, list, now) => `<div class="tabs" role="group" aria-label="${label}">${list.map(([id, name]) =>
  `<button type="button" data-tab="${id}" aria-pressed="${id === now}">${name}</button>`).join('')}</div>`;
const TASK_TABS = [['tasks', 'Задачи'], ['agree', 'Что менялось']];
function wireTaskTabs() {
  $('sheet').querySelectorAll('.tabs [data-tab]').forEach(b => b.onclick = async () => {
    if (b.getAttribute('aria-pressed') === 'true') return;
    b.parentNode.querySelectorAll('button').forEach(x => x.setAttribute('aria-pressed', x === b));
    const done = b.dataset.tab === 'agree' ? openAgreements() : openOverview(), mine = ask;
    await done;
    if (mine === ask && [b, document.body].includes(document.activeElement)) $('sheet').querySelector('.tabs [aria-pressed="true"]')?.focus();
  });
}
/* ---------- задачи и статистика ---------- */
/* Лимиты из последнего ответа сервиса. Опрос идёт только к локальному API. */
const quotaTime = seconds => new Date(seconds * 1000).toLocaleString('ru-RU', {
  day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit'
});
function quotaLine(q) {
  const expired = q.reset_at != null && q.reset_at * 1000 <= Date.now();
  const when = q.reset_at == null ? '' : quotaTime(q.reset_at);
  if (q.retry) return expired ? '' : `<div class="d">Повтор запроса ${when ? 'после ' + when : esc(q.value)}</div>`;
  const pct = q.percent;
  const amount = pct === null ? '' : pct > 0 && pct < 1 ? '&lt;1%' : Math.floor(pct) + '%';
  const reset = expired ? 'Срок сброса прошёл. Ждём новый ответ.' : when ? 'Сброс ' + when : '';
  return `<div class="meter-row${expired ? ' old' : ''}">
    <div class="meter-top"><span>${esc(q.label)}</span><span>${esc(q.value)}${amount ? ' · <b>' + amount + '</b>' : ''}</span></div>
    ${pct === null ? '' : `<div class="meter${pct <= 10 ? ' low' : pct <= 25 ? ' warn' : ''}" role="meter"
      aria-label="Осталось · ${esc(q.label)}" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${pct}">
      <div style="width:${pct}%"></div></div>`}
    ${reset ? `<div class="d">${reset}</div>` : ''}</div>`;
}
function quotaHtml(data) {
  if (!data.providers.length) return '';
  const groups = data.providers.map(provider => {
    const models = new Map();
    for (const q of data.quotas.filter(q => q.provider === provider)) {
      const title = (q.operation === 'stt' ? 'Распознавание' : 'Обработка текста') + ' · ' + q.model;
      if (!models.has(title)) models.set(title, []);
      models.get(title).push(q);
    }
    const parts = [...models].map(([title, rows]) => {
      const lines = rows.map(quotaLine).join('');
      return lines ? `<div class="meter-group"><div class="meter-top d"><span>${esc(title)}</span>
        <span>На ${quotaTime(rows[0].observed_at)}</span></div>${lines}</div>` : '';
    }).join('');
    const groq = provider === 'groq';
    return `<section class="provider"><b>${groq ? 'Groq' : 'Deepgram'}</b>
      ${parts || `<p class="d">${groq ? 'Пока нет данных. Лимиты появятся после ответа модели с данными об остатке.' :
        'Лимиты общие для проекта. Данных об остатке нет.'}</p>`}</section>`;
  });
  return '<p class="d">По последним ответам в этом сеансе. Лимит может быть общим для нескольких ключей.</p>' + groups.join('');
}
let nextQuotaUpdate = 0;
async function refreshQuotas() {
  const box = $('quota-box');
  if (!box || Date.now() < nextQuotaUpdate) return;
  nextQuotaUpdate = Date.now() + 5000;
  try {
    const data = await api('quotas', null, 'GET');
    if (box !== $('quota-box')) return;
    const html = quotaHtml(data);
    if (box._rendered !== html) { box.innerHTML = html; box._rendered = html; }
  } catch (e) { if (!box.hasChildNodes()) box.textContent = 'Не удалось прочитать лимиты'; }
}

async function openOverview() {
  const mine = ++ask;
  stopPlayback(); selected = null; renderEntries(); setPressedView('overview-btn');
  document.body.classList.add('reading');
  $('sheet').onscroll = null;
  $('sheet').innerHTML = `<div class="wrap set overview"><button class="btn back" id="back">К списку</button>
    <h1>Задачи и договорённости</h1>${tabs('Раздел', TASK_TABS, 'tasks')}<div id="overview-content"><p class="meta" role="status">Загружаю…</p></div></div>`;
  $('sheet').scrollTop = 0;
  $('back').onclick = home; wireTaskTabs();
  let data;
  try { data = await api('overview', null, 'GET'); }
  catch (e) {
    if (mine !== ask) return;
    $('overview-content').innerHTML = `<p class="meta err" role="alert">${esc(e.message)}</p><button class="btn" id="overview-retry">Повторить</button>`;
    $('overview-retry').onclick = openOverview;
    return;
  }
  if (mine !== ask) return;
  const seconds = Math.max(0, Math.floor(data.duration_sec || 0));
  const duration = [[Math.floor(seconds / 3600), 'ч'], [Math.floor(seconds % 3600 / 60), 'мин'], [seconds % 60, 'с']]
    .filter(([n]) => n).map(([n, unit]) => `${n} ${unit}`).join(' ') || '0 с';
  const projects = [...new Set(data.tasks.map(t => t.project).filter(Boolean))].sort((a,b) => a.localeCompare(b, 'ru'));
  const archived = data.tasks.filter(t => t.archived).length;
  const stale = data.tasks.filter(t => t.stale).length;
  const tidy = stale || archived ? `<div class="maybe"><span class="d">${stale ? `Открытых задач старше двух недель: ${stale}. Их можно убрать из списков, галочка не ставится.` : 'Старые задачи убраны из списков.'}</span>
      ${stale ? '<button class="btn" id="tasks-tidy">Убрать старые</button>' : ''}${archived ? '<button class="btn" id="tasks-restore">Вернуть убранные</button>' : ''}</div>` : '';
  const filters = `${tidy}<div class="task-filters">
      <select class="field" id="task-project" aria-label="Проект"><option value="">Все проекты</option>
      ${projects.map(p => `<option value="${esc(p)}">${esc(p)}</option>`).join('')}</select>
      <select class="field" id="task-kind" aria-label="Какие задачи"><option value="">Все задачи</option>
      <option value="today">Мои за сегодня</option><option value="mine">Мои</option><option value="vague">Уточнить: нет срока или исполнителя</option></select>
      <label><input id="task-open" type="checkbox"> Только открытые</label>
      ${archived ? `<label><input id="task-archived" type="checkbox"> Показать убранные: ${archived}</label>` : ''}
      <small id="task-count" role="status"></small></div>`;
  const now = new Date(), today = [now.getFullYear(), now.getMonth() + 1, now.getDate()].map(n => String(n).padStart(2, '0')).join('-');
  const kinds = (t) => { const mine = t.who === YOU; return [mine && 'mine', mine && t.date.startsWith(today) && 'today', (!t.who || !t.due) && 'vague'].filter(Boolean).join(' '); };
  const tasks = data.tasks.map(t => `<li data-project="${esc(t.project)}" ${t.archived ? 'data-archived' : ''} data-kind="${kinds(t)}"><label><input type="checkbox" data-task="${t.index}"${taskIdentity(t.key, t.text)} data-rel="${esc(t.rel)}"
    ${t.done ? 'checked' : ''}><span>${inline(t.text)}</span></label>
    <small><button class="text-btn" data-meeting="${esc(t.rel)}" data-index="${t.index}">${esc(t.title || 'Встреча без названия')}</button>
      · ${esc([dayText(t.date), t.project].filter(Boolean).join(' · '))}${t.done || t.archived ? '' : ` · <button class="text-btn" data-put="${esc(t.text)}" data-rel="${esc(t.rel)}">Убрать</button>`}</small></li>`).join('');
  $('overview-content').innerHTML = `${tasks ? `${filters}<ul class="sum overview-tasks">${tasks}</ul>` : '<p class="d">В итогах встреч пока нет задач.</p>'}
    <p class="d total">Встреч в архиве: ${Number(data.count).toLocaleString('ru-RU')}, вместе ${duration}.</p>
    ${data.recovery_count ? `<h2>Восстановление записей</h2><div class="opt"><span>Незавершённых записей</span>
      <span class="d">${Number(data.recovery_count).toLocaleString('ru-RU')}</span><button class="btn" id="recovery-open">Открыть папку</button></div>` : ''}`;
  const content = $('overview-content');
  function filterTasks() {
    const kind = $('task-kind').value, project = $('task-project').value, open = $('task-open').checked;
    let count = 0;
    for (const row of content.querySelectorAll('li[data-project]')) {
      row.hidden = !!(('archived' in row.dataset && !$('task-archived')?.checked) || (kind && !row.dataset.kind.split(' ').includes(kind)) || (project && row.dataset.project !== project) || (open && row.querySelector('input').checked));
      if (!row.hidden) count++;
    }
    $('task-count').textContent = count ? count + ' из ' + data.tasks.length : 'Нет подходящих задач';
  }
  if (tasks) {
    $('task-kind').onchange = $('task-project').onchange = $('task-open').onchange = filterTasks;
    wireTasks(content, null, filterTasks);
    if ($('task-archived')) $('task-archived').onchange = filterTasks;
    const archive = (body, done) => api('tasks/archive', body).then(r => { toast(done(r.changed)); if (mine === ask) openOverview(); }, fail);
    if ($('tasks-tidy')) $('tasks-tidy').onclick = () => archive({ stale: true }, n => `Убрано задач: ${n}`);
    if ($('tasks-restore')) $('tasks-restore').onclick = () => archive({ restore: true }, n => `Возвращено задач: ${n}`);
    content.querySelectorAll('[data-put]').forEach(b => b.onclick = async () => {
      const top = $('sheet').scrollTop, was = [$('task-project').value, $('task-kind').value, $('task-open').checked];
      try {
        await api('tasks/archive', { task: { rel: b.dataset.rel, text: b.dataset.put } });
        toast('Убрано из списков');
        if (mine !== ask) return;
        await openOverview();
        if (!$('task-project')) return;
        [$('task-project').value, $('task-kind').value, $('task-open').checked] = was;
        $('task-open').onchange(); $('sheet').scrollTop = top;
      } catch (e) { fail(e); }
    });
    filterTasks();
  }
  content.querySelectorAll('[data-meeting]').forEach(b => b.onclick = () => openEntry(b.dataset.meeting, { task: +b.dataset.index }));
  if ($('recovery-open')) $('recovery-open').onclick = () => api('recovery/open').catch(fail);
}
/* ---------- история: живой перевод и диктовки ---------- */
let pastTab = 'live';
const PAST_TABS = [['live', 'Живой перевод'], ['said', 'Диктовки']];
const copyIt = (text) => navigator.clipboard.writeText(text).then(() => toast('Скопировано'), fail);
const mmss = (t) => `${Math.floor(t / 60)}:${String(Math.floor(t % 60)).padStart(2, '0')}`;
const pastOff = (key, what) => `<div class="maybe"><span class="d">${what} сейчас не сохраняется.</span><button class="btn" data-past-on="${key}">Сохранять</button></div>`;
function pastPage(title, inner) {
  stopPlayback(); selected = null; renderEntries(); setPressedView('history-btn');
  document.body.classList.add('reading'); $('sheet').onscroll = null;
  $('sheet').innerHTML = `<div class="wrap set past"><button class="btn back" id="back">К списку</button>${title}${inner}</div>`;
  $('sheet').scrollTop = 0; $('back').onclick = home;
}
async function openPast() {
  const mine = ++ask, live = pastTab === 'live';
  let d;
  try { d = await api(live ? 'live/history' : 'dictation/history', null, 'GET'); } catch (e) { return fail(e); }
  if (mine !== ask) return;
  const items = d.items;
  pastPage('<h1>История</h1>', tabs('Что показать', PAST_TABS, pastTab) + (live
    ? `${d.on ? '' : pastOff('live_history', 'Живой перевод')}
      <p class="d">${items.length ? 'Здесь то, что говорили собеседники. Полный разговор с вашими словами появляется в списке встреч, если его записывали.' : 'Пока пусто. Включите «Живой перевод», и текст сам появится здесь. Переводы до версии 1.13 не сохранялись.'}</p>
      <ul class="past-list">${items.map(x => `<li><button data-past="${esc(x.id)}"><b>${esc(dayText(x.date))}, ${esc(x.date.slice(11))}</b>
        <span>${esc(x.preview)}</span><small>Реплик: ${x.count}, ${Math.max(1, Math.round(x.seconds / 60))} мин</small></button></li>`).join('')}</ul>`
    : `${d.on ? '' : pastOff('dictation_history', 'История диктовок')}
      ${items.length ? '<input class="field" id="said-find" type="search" placeholder="Найти в диктовках" aria-label="Найти в диктовках">' : '<p class="d">Пока пусто. Продиктованный текст появится здесь, даже если он не вставился в поле.</p>'}
      <ul class="said">${items.map((x, i) => `<li data-row="${i}"><time>${esc(dayText(x.at))}, ${esc(x.at.slice(11))}${x.inserted ? '' : '<b>Не вставлено</b>'}</time><span>${esc(x.text)}</span>
        <span class="do"><button class="btn small" data-said="${i}">Скопировать</button><button class="nav square" data-drop="${i}" title="Удалить" aria-label="Удалить диктовку">${icon('close')}</button></span></li>`).join('')}</ul>
      <p class="d" id="said-none" hidden>Ничего не найдено.</p>
      ${items.length ? '<button class="btn" id="said-clear">Удалить все диктовки</button>' : ''}`));
  const sheet = $('sheet');
  sheet.querySelectorAll('.tabs [data-tab]').forEach(b => b.onclick = () => { pastTab = b.dataset.tab; openPast(); });
  sheet.querySelectorAll('[data-past-on]').forEach(b => b.onclick = () => api('settings', { [b.dataset.pastOn]: true }).then(openPast, fail));
  sheet.querySelectorAll('[data-past]').forEach(b => b.onclick = () => openPastLive(b.dataset.past));
  sheet.querySelectorAll('[data-said]').forEach(b => b.onclick = () => copyIt(items[+b.dataset.said].text));
  sheet.querySelectorAll('[data-drop]').forEach(b => b.onclick = async () => {
    try { await api('dictation/history/delete', { id: items[+b.dataset.drop].id }); b.closest('li').remove(); toast('Удалено'); } catch (e) { fail(e); }
  });
  if ($('said-find')) $('said-find').oninput = () => {
    const q = $('said-find').value.trim().toLowerCase(); let shown = 0;
    sheet.querySelectorAll('[data-row]').forEach(li => { li.hidden = !items[+li.dataset.row].text.toLowerCase().includes(q); shown += !li.hidden; });
    $('said-none').hidden = shown > 0;
  };
  if ($('said-clear')) $('said-clear').onclick = () => armed($('said-clear'), 'Точно удалить все?', () => api('dictation/history/clear').then(openPast, fail));
}
async function openPastLive(id) {
  const mine = ++ask;
  let d;
  try { d = await api('live/history/' + encodeURIComponent(id), null, 'GET'); } catch (e) { return fail(e); }
  if (mine !== ask) return;
  const act = (name) => api(`live/history/${encodeURIComponent(id)}/${name}`);
  pastPage(`<button class="btn" id="past-back">Вся история</button><h1>Живой перевод</h1><p class="meta">${esc(dayText(d.date))}, ${esc(d.date.slice(11))}</p>`,
    `<div class="acts"><button class="btn main" id="past-copy">Скопировать текст</button><button class="btn" id="past-word">Файл Word</button><button class="btn" id="past-del">Удалить</button></div>
    <ol class="past-lines">${d.lines.map(x => `<li><time>${mmss(x.at)}</time><p>${x.ru ? esc(x.ru) : '<i>Не переведено</i>'}</p><p lang="en">${esc(x.text)}</p></li>`).join('')}</ol>`);
  $('past-back').onclick = openPast;
  $('past-copy').onclick = () => act('text').then(r => copyIt(r.text), fail);
  $('past-word').onclick = () => act('word').then(() => toast('Файл Word скопирован. Вставьте его в чат или письмо: Ctrl+V'), fail);
  $('past-del').onclick = () => armed($('past-del'), 'Точно удалить?', () => act('delete').then(openPast, fail));
}
$('history-btn').onclick = () => $('history-btn').getAttribute('aria-pressed') === 'true' ? home() : openPast();
$('overview-btn').onclick = () => $('overview-btn').getAttribute('aria-pressed') === 'true' ? home() : openOverview();

async function showFigures(rel, mine) {
  let f;
  try { f = await api('transcript/figures?rel=' + encodeURIComponent(rel), null, 'GET'); } catch (e) { return; }
  const box = $('figures');
  if (mine !== ask || !box) return;
  const names = { money: 'Деньги', percent: 'Проценты', count: 'Количество', time: 'Сроки', size: 'Размеры' };
  const rows = (kind) => f.figures.filter(x => x.kind === kind).map(x =>
    `<li><button class="text-btn" data-turn="${x.turn}">${esc(x.at)}</button> <b>${say(x.who)}</b>: ${esc(x.before)}<mark>${esc(x.figure)}</mark>${esc(x.after)}</li>`).join('');
  if ($('doubts') && f.doubts.length) $('doubts').innerHTML = `<details class="say bad"><summary><b>Проверьте числа в итогах: ${f.doubts.length}</b> <span>В разговоре их не нашлось</span></summary>
      <ul>${f.doubts.map(d => `<li>${d.numbers.map(esc).join(', ')} — «${esc(d.line)}»</li>`).join('')}</ul></details>`;
  box.innerHTML = (f.figures.length ? `<details class="figures"><summary>Цифры разговора: ${f.figures.length}</summary>${Object.keys(names).map(k => {
      const list = rows(k); return list ? `<h3>${names[k]}</h3><ul>${list}</ul>` : ''; }).join('')}</details>` : '');
  box.querySelectorAll('[data-turn]').forEach(b => b.onclick = () => {
    const turn = $('sheet').querySelectorAll('.talk .turn')[+b.dataset.turn];
    if (turn) { showPart('talk'); turn.scrollIntoView({ block: 'center', behavior: 'smooth' }); turn.querySelector('.turn-play')?.focus({ preventScroll: true }); }
  });
}
function markFigures(line, figures) {
  let out = '', from = 0;
  for (const f of figures) {
    const at = line.indexOf(f, from);
    if (at < 0) continue;
    out += esc(line.slice(from, at)) + `<mark>${esc(f)}</mark>`; from = at + f.length;
  }
  return out + esc(line.slice(from));
}
async function openBrief(project = '', person = '') {
  const mine = ++ask;
  stopPlayback(); selected = null; renderEntries(); setPressedView('brief-btn');
  document.body.classList.add('reading'); $('sheet').onscroll = null;
  let b;
  try { b = await api(`brief?project=${encodeURIComponent(project)}&person=${encodeURIComponent(person)}`, null, 'GET'); } catch (e) { fail(e); return; }
  if (mine !== ask) return;
  const pick = (id, name, list, now) => `<label>${name}<select class="field" id="${id}"><option value="">Не важно</option>
    ${list.map(x => `<option value="${esc(x)}" ${x === now ? 'selected' : ''}>${esc(x)}</option>`).join('')}</select></label>`;
  const place = (t) => `<small><button class="text-btn" data-meeting="${esc(t.rel)}" ${t.index === undefined ? '' : `data-index="${t.index}"`}>${esc(t.title || 'Встреча без названия')}</button> · ${esc(dayText(t.date))}</small>`;
  const tasks = (title, list) => list.length ? `<h2>${title}</h2><ul class="sum">${list.map(t =>
    `<li>${t.who && t.who !== YOU ? `<b>${say(t.who)}</b> — ` : ''}${esc(t.what)}${t.due ? ` <span class="d">(до: ${esc(t.due)})</span>` : ''} ${place(t)}</li>`).join('')}</ul>` : '';
  const points = (title, list) => list.length ? `<h3>${title}</h3><ul class="sum">${list.map(x => `<li>${inline(x)}</li>`).join('')}</ul>` : '';
  $('sheet').innerHTML = `<div class="wrap set brief"><button class="btn back" id="back">К списку</button><h1>Подготовка к созвону</h1>
    <p class="d">Последние решения и открытые поручения. Собирается на этом компьютере.</p>
    <div class="pick">${pick('b-person', 'С кем', b.people, person)}${pick('b-project', 'Проект', b.projects, project)}</div>
    ${!project && !person ? '<p class="meta">Выберите человека или проект.</p>' : !b.count ? '<p class="meta">Таких встреч пока не было.</p>' : `
      ${tasks('Вы обещали', b.mine)}${tasks('Обещали вам', b.theirs)}${tasks('Без исполнителя', b.nobody)}
      ${b.more ? `<p class="d">Ещё ${b.more} открытых поручений за две недели есть в «Задачах и договорённостях». Отмечайте выполненные, и список станет короче.</p>` : ''}
      ${b.terms.length ? `<details class="figures"><summary>Цены и условия: ${b.terms.length + b.terms_more}</summary>
        <p class="d">Из итогов, свежие сверху. Комплектации могут отличаться, сверяйте по встрече.</p>
        <ul>${b.terms.map(t => `<li>${markFigures(t.line, t.figures)} ${place(t)}</li>`).join('')}</ul>
        ${b.terms_more ? `<p class="d">Показаны последние ${b.terms.length}.</p>` : ''}</details>` : ''}
      <h2>Последние встречи</h2>${b.meetings.map(m => `<section>${place(m)}${points(label(DECISIONS), m.decisions)}${points(label(SUMMARY), m.summary)}</section>`).join('')}`}</div>`;
  $('back').onclick = home;
  $('b-person').onchange = $('b-project').onchange = () => openBrief($('b-project').value, $('b-person').value);
  $('sheet').querySelectorAll('[data-meeting]').forEach(x => x.onclick = () => openEntry(x.dataset.meeting, x.dataset.index === undefined ? {} : { task: +x.dataset.index }));
}
$('brief-btn').onclick = () => $('brief-btn').getAttribute('aria-pressed') === 'true' ? home() : openBrief();
/* ---------- вопрос по всем встречам ---------- */
let asked = { q: '', r: null, busy: 0 };             // ответ не пропадает, если сходить по ссылке и вернуться
function openAsk() {
  ++ask; stopPlayback(); selected = null; renderEntries(); setPressedView('ask-btn');
  document.body.classList.add('reading'); $('sheet').onscroll = null;
  $('sheet').innerHTML = `<div class="wrap set ask"><button class="btn back" id="back">К списку</button><h1>Спросить по встречам</h1>
    <p class="d">Места ищутся на этом компьютере. В Groq уходят вопрос и найденные отрывки, один запрос. Приватные встречи не участвуют.</p>
    <form id="ask-form"><input class="field" id="ask-q" maxlength="300" aria-label="Вопрос" placeholder="На какой цене мы остановились с поставщиком?" value="${esc(asked.q)}">
      <button class="btn main" id="ask-go">Спросить</button></form><div id="ask-out" aria-live="polite"></div></div>`;
  $('back').onclick = home;
  $('ask-form').onsubmit = sendAsk;
  drawAsk(); $('ask-q').focus();
}
function drawAsk() {
  const box = $('ask-out');
  if (!box) return;
  $('ask-go').disabled = !!asked.busy;
  if (asked.busy) { box.innerHTML = '<p class="meta">Ищу по встречам…</p>'; return; }
  const r = asked.r;
  if (!r) { box.innerHTML = ''; return; }
  const note = r.failed ? 'Groq не ответил или лимит на сегодня исчерпан. Вот места, которые подходят к вопросу.'
    : !r.cloud ? 'ИИ-обработка выключена, нет ключа Groq или включён приватный режим. Вот места, которые подходят к вопросу.'
    : 'Прямого ответа во встречах нет. Ближе всего к вопросу вот это.';
  box.innerHTML = !r.sources.length ? `<p class="meta">Ничего похожего не нашлось. Попробуйте другие слова.${r.private ? ` Приватных встреч пропущено: ${r.private}.` : ''}</p>` : `
    ${r.answer ? `<p class="answer">${esc(r.answer)}</p><p class="d">Ответ написал ИИ. Сверьте его с цитатами, особенно «да» и «нет».</p>${r.check ? '<p class="err">В ответе есть число, которого нет в отрывках. Проверьте по встрече.</p>' : ''}` : `<p class="meta">${note}</p>`}
    <h2>${r.answer ? 'На чём основан ответ' : 'Подходящие места'}</h2>
    <ul class="found">${r.sources.map((s, i) => `<li><button class="text-btn" data-i="${i}">${esc(s.title || 'Встреча без названия')}</button> <span class="d">· ${esc(dayText(s.date))}${s.at ? ' · ' + esc(s.at) : ''}</span>
      <div><b>${say(s.who)}:</b> ${esc(s.text)}</div></li>`).join('')}</ul>
    ${r.private ? `<p class="d">Приватных встреч пропущено: ${r.private}.</p>` : ''}`;
  box.querySelectorAll('[data-i]').forEach(b => b.onclick = () => {
    const s = r.sources[+b.dataset.i];
    openEntry(s.rel, s.at ? { at: s.at, who: s.who } : {});
  });
}
let askRun = 0;
async function sendAsk(e) {
  e.preventDefault();
  const q = $('ask-q').value.trim(), run = ++askRun;
  if (!q) return $('ask-q').focus();
  asked = { q, r: null, busy: run }; drawAsk();
  let r = null;
  try { r = await api('ask', { question: q }); } catch (err) { fail(err); }
  if (run !== askRun) return;
  asked = { q, r, busy: 0 }; drawAsk();
}
$('ask-btn').onclick = () => askNow(query());
function askNow(q) {
  if (q.length > 300) return toast('Вопрос длиннее 300 знаков. Сократите его', true);
  if (q === asked.q && (asked.r || asked.busy)) return openAsk();     // тот же вопрос второй раз не отправляем
  asked = { q, r: null, busy: 0 }; openAsk(); $('ask-form').requestSubmit();
}

async function openAgreements(keep = 0) {
  const mine = ++ask;
  stopPlayback(); selected = null; renderEntries(); setPressedView('overview-btn');
  document.body.classList.add('reading'); $('sheet').onscroll = null;
  let data;
  try { data = await api('agreements', null, 'GET'); }
  catch (e) {
    fail(e);                                         // на экране остались задачи — и вкладка должна быть их
    if (mine === ask) $('sheet').querySelectorAll('.tabs [data-tab]').forEach(x => x.setAttribute('aria-pressed', x.dataset.tab === 'tasks'));
    return;
  }
  if (mine !== ask) return;
  const change = (c) => `<li>${esc(c.name)}: ${c.old ? `<s>${say(c.old)}</s>` : 'не было'} → <b>${say(c.new || 'не указано')}</b></li>`;
  const step = (s, prev) => `<li class="step">
    <div class="d"><button class="text-btn" data-meeting="${esc(s.rel)}" data-index="${s.index}">${esc(s.title || 'Встреча без названия')}</button> · ${esc(dayText(s.date))}${s.done ? ' · выполнено' : ''}</div>
    ${s.link === 'maybe' || s.link === 'likely' ? `<div class="maybe"><span>${s.link === 'likely' ? 'ИИ считает, что это та же договорённость. Верно?' : 'Возможно, это та же договорённость.'}</span>
      <button class="btn" data-a="${esc(prev.id)}" data-b="${esc(s.id)}" data-same="1">Та же</button><button class="btn" data-a="${esc(prev.id)}" data-b="${esc(s.id)}">Другая</button></div>` : ''}
    <div>${s.who ? `<b>${say(s.who)}</b> — ` : ''}${say(s.what)}${s.due ? ` <span class="d">(до: ${esc(s.due)})</span>` : ''}</div>
    ${prev && s.changes.some(c => c.field !== 'what') ? `<ul class="changes">${s.changes.filter(c => c.field !== 'what').map(change).join('')}</ul>` : ''}
    <div class="d quote">${s.source ? `${say(s.source.who)}, ${esc(s.source.at)}: «${esc(s.source.text)}»` : 'Точную реплику в разговоре найти не удалось.'}</div></li>`;
  $('sheet').innerHTML = `<div class="wrap set agree"><button class="btn back" id="back">К списку</button><h1>Задачи и договорённости</h1>${tabs('Раздел', TASK_TABS, 'agree')}
    <p class="d lead">Задачи, к которым возвращались на разных встречах. Сравнение идёт на этом компьютере. Выполненной задачу делает только ваша галочка.</p>
    ${data.rejected ? `<div class="maybe"><span class="d">ИИ отсеял: ${data.rejected}</span><button class="btn" id="agree-restore">Вернуть</button></div>` : ''}
    ${data.chains.some(c => c.steps.some(s => s.link === 'maybe')) ? '<div class="maybe"><button class="btn" id="agree-check">Отсеять лишнее через ИИ</button><span class="d">Один запрос к Groq. Уходят только тексты задач, без разговоров.</span></div>' : ''}
    ${data.chains.map(c => `<section><h2>${esc(c.what)}</h2><ol>${c.steps.map((s, i) => step(s, c.steps[i - 1])).join('')}</ol></section>`).join('')
      || '<p class="meta">Пока ни одна задача не повторялась.</p>'}</div>`;
  $('sheet').scrollTop = keep;
  $('back').onclick = home; wireTaskTabs();
  $('sheet').querySelectorAll('[data-meeting]').forEach(b => b.onclick = () => openEntry(b.dataset.meeting, { task: +b.dataset.index }));
  if ($('agree-restore')) $('agree-restore').onclick = () => api('agreements/restore').then(() => { if (mine === ask) openAgreements(); }, fail);
  if ($('agree-check')) $('agree-check').onclick = async () => {
    const b = $('agree-check'); b.disabled = true; b.textContent = 'Проверяю…';
    try { const r = await api('agreements/check'); toast(r.checked ? 'Проверено догадок: ' + r.checked : 'ИИ не дал уверенных ответов'); if (mine === ask) openAgreements(); }
    catch (e) { fail(e); b.disabled = false; b.textContent = 'Отсеять лишнее через ИИ'; }
  };
  $('sheet').querySelectorAll('[data-a]').forEach(b => b.onclick = async () => {
    b.disabled = true;
    try { await api('agreements/link', { a: b.dataset.a, b: b.dataset.b, same: !!b.dataset.same }); if (mine === ask) openAgreements($('sheet').scrollTop); }
    catch (e) { fail(e); b.disabled = false; }
  });
}
const openLive = () => api('live/open').catch(fail);
$('live-btn').onclick = openLive;

/* ---------- настройки ---------- */
const KEYS = [
  ['groq_api_key', 'Groq', 'Бесплатно. Диктовка, итоги и названия встреч, запасная расшифровка.', 'https://console.groq.com/keys'],
  ['deepgram_api_key', 'Deepgram', 'Расшифровка с разделением собеседников и живой перевод. На старте дают $200, дальше около $0.26 за час записи.', 'https://console.deepgram.com'],
  ['hf_token', 'Hugging Face', 'Необязательно. Делит голоса прямо на компьютере, когда Deepgram недоступен.', 'https://huggingface.co/settings/tokens'],
];
// раздел: [id, название, подпись, цвет, значок]. Сначала доступы, потом функции по названиям
const SET_TABS = [
  ['access', 'Доступы', 'Ключи, связь и модели. Настройте один раз, остальное заработает само.', '--l2', 'key'],
  ['record', 'Запись созвонов', 'Когда начинать, когда останавливать и куда складывать.', '--l1', 'mic'],
  ['text', 'Расшифровка и итоги', 'Как разговор превращается в текст, решения и задачи.', '--l3', 'file'],
  ['dictation', 'Диктовка', 'Говорите, а текст печатается в любой программе.', '--l0', 'keys'],
  ['translate', 'Живой перевод', 'Английский созвон сразу по-русски.', '--l4', 'lang'],
  ['app', 'Программа', 'Запуск, знакомство и версия.', '--l6', 'gear'],
];
// короткие имена мест, на которые ссылаются проверка и подсказки: [раздел, блок]
const SPOTS = { keys: ['access', 'acc-keys'], cloud: ['access', 'acc-keys'], net: ['access', 'acc-net'], local: ['access', 'acc-local'], privacy: ['access', 'acc-privacy'] };
let setTab = 'access';
try { const was = localStorage.getItem('itogo-settings'); if (SET_TABS.some(t => t[0] === was)) setTab = was; } catch (e) { /* хранилище закрыто */ }
function showTab(id) {
  setTab = id;
  try { localStorage.setItem('itogo-settings', id); } catch (e) { /* хранилище закрыто */ }
  $('sheet').querySelectorAll('.set-nav [data-tab]').forEach(x => x.dataset.tab === id ? x.setAttribute('aria-current', 'page') : x.removeAttribute('aria-current'));
  $('sheet').querySelectorAll('[data-pane]').forEach(p => p.hidden = p.dataset.pane !== id);
  $('sheet').scrollTop = 0;
}
function goSpot(name) {
  const [tab, card] = SPOTS[name] || [name], el = card && $(card);
  showTab(tab);
  if (!el) return;
  el.scrollIntoView({ block: 'start', behavior: calm.matches ? 'instant' : 'smooth' });
  el.classList.remove('flash'); void el.offsetWidth; el.classList.add('flash');
  (el.querySelector('input:not([type=checkbox]), button') || el).focus({ preventScroll: true });
}
const settingsAt = (tab) => { setTab = tab; $('sheet').scrollTop = 0; setPressedView(); openSettings(); };
// настройка: [имя, вид, название, пояснение || подробности, варианты]; блок: [название, null, раздел]; #… — свой блок
const OPTS = [
  ['Когда начинать', null, 'record'],
  ['detect_meetings', 'switch', 'Предлагать запись, когда идёт созвон', 'Zoom, Teams, Телемост, Битрикс24, Telegram и другие.'],
  ['auto_record_calls', 'switch', 'Записывать созвон сам, без вопроса', 'Когда звучат и ваш микрофон, и собеседники.||«Остановить» посреди созвона — больше его не пишет.'],
  ['Когда останавливать', null, 'record'],
  ['silence_ask_min', 'number', 'Спросить «остановить?», минут тишины', '0 — не спрашивать.'],
  ['manual_silence_stop_min', 'number', 'Остановить забытую запись, минут тишины', 'Запись сохранится и уйдёт в расшифровку.'],
  ['Кружок на экране', null, 'record'],
  ['toolbar_mode', 'select', 'Показывать кружок', 'Нажмите, чтобы раскрыть, потяните, чтобы передвинуть.', [['always', 'Всегда'], ['auto', 'Во время созвона и записи']]],
  ['toolbar_fold', 'select', 'Сворачивать панельку в кружок', 'Отсчёт идёт, когда мышь ушла.||Новый созвон или готовый итог, которых вы не заметили, ждут 12 секунд.', [['fast', 'Через 3 секунды'], ['slow', 'Через 12 секунд'], ['never', 'Только стрелкой']]],
  ['#folder'],
  ['Дополнительно', null, 'record'],
  ['auto_record', 'switch', 'Записывать любую речь', 'Не советуем: включается почти от любого звука.'],
  ['Распознавание речи', null, 'text'],
  ['language', 'select', 'Язык созвонов', 'Английский и русский вместе: язык определяется сам.||Если на созвоне включён живой перевод, это происходит и без настройки.', [['ru', 'Русский'], ['en', 'Английский'], ['multi', 'Русский и английский']]],
  ['diarization_engine', 'select', 'Чем распознавать', 'Если первый недоступен, работает следующий.', [['deepgram', 'Deepgram, затем Groq'], ['pyannote', 'Groq (бесплатно)']]],
  ['offline_fallback', 'switch', 'Нет интернета — расшифровывать здесь', 'Быстрее, но грубее.||Если выключить, запись дождётся связи: текст будет точнее и с собеседниками по отдельности.'],
  ['Текст и итоги', null, 'text'],
  ['ai_enabled', 'switch', 'Приводить текст в порядок', 'Без «ну», «вот» и повторов. Исходный текст сохраняется.'],
  ['ai_summary', 'switch', 'Писать итоги и название', 'Кратко, решения и задачи. Работает вместе с предыдущим пунктом.'],
  ['Собеседники', null, 'text'],
  ['voice_names', 'switch', 'Узнавать собеседников по голосу', 'Голоса сравниваются на этом компьютере и никуда не отправляются.'],
  ['#voices'],
  ['Когда делитесь встречей', null, 'text'],
  ['share_words', 'terms', 'Предупреждать о словах', 'По одному на строку: названия поставщиков, внутренние проекты.||О закупке, марже, конфиденциальности и паролях «Поделиться» предупреждает и так.'],
  ['Как диктовать', null, 'dictation'],
  ['dictation_hotkey', 'hotkey', 'Клавиша диктовки', 'Держите, пока говорите, или нажмите коротко, чтобы начать и закончить.||Нажмите кнопку справа, затем своё сочетание, например Ctrl+Win. Ctrl+Alt+F10 — отменить диктовку.'],
  ['dictation_auto_insert', 'switch', 'Вводить в активное поле', 'До двух минут. Оставайтесь в том же поле.||Если выключено, скопируйте текст из меню Itogo в трее в течение пяти минут.'],
  ['Что делать с текстом', null, 'dictation'],
  ['dictation_format', 'switch', 'Понимать абзацы, списки и оговорки', '«Новый абзац», «новая строка», «Первое… Второе…», «в среду, нет, в четверг».||Работает на этом компьютере. Переносы строк вводятся в Блокнот, Word, Outlook, Obsidian, Telegram, WhatsApp, Slack, Teams и Discord, а в браузере — в многострочные поля вроде письма. В остальных местах текст идёт одной строкой. В терминалах не действует.'],
  ['dictation_cleanup', 'switch', 'Редактировать диктовку через ИИ', 'Пунктуация и оговорки.||При включённой ИИ-обработке текст передаётся Groq. Приватный режим отключает облако.'],
  ['dictation_phrases', 'terms', 'Быстрые фразы', 'По одной на строку: моя подпись = С уважением,\\nАнна. Скажите только «моя подпись», и введётся весь текст.||\\n означает новую строку. Текст фразы в облако не уходит.'],
  ['Другие команды голосом', null, 'dictation'],
  ['dictation_edit_hotkey', 'hotkey', 'Правка выделенного', 'Выделите текст, держите клавишу и скажите: «короче», «вежливее», «переведи на английский».||Выделенное и команда уходят в Groq, один запрос на правку. Отменить правку — Ctrl+Z. Работает не во всех программах. Delete выключает.'],
  ['dictation_english_hotkey', 'hotkey', 'Диктовка сразу на английском', 'Говорите по-русски, в поле введётся английский текст.||Перевод идёт через Groq. Если числа не сошлись, текст не вставляется, его можно скопировать из меню. Delete выключает.'],
  ['История диктовок', null, 'dictation'],
  ['dictation_history', 'switch', 'Хранить историю', 'Двести последних, только на этом компьютере. Смотрите в разделе «История».||Сказанное в приватном режиме не хранится.'],
  ['Кто переводит', null, 'translate'],
  ['#mt'],
  ['Термины', null, 'translate'],
  ['live_terms', 'terms', 'Свои переводы сокращений', 'По одному на строку: ESP = УЭЦН. Меняются сокращения и марки, которые остались в переводе латиницей.'],
  ['История перевода', null, 'translate'],
  ['live_history', 'switch', 'Хранить историю', 'Только текст, на этом компьютере. Смотрите в разделе «История».||Действует со следующего включения перевода.'],
  ['Обновления', null, 'app'],
  ['#update'],
  ['check_updates', 'switch', 'Сообщать о новых версиях', 'Раз в сутки программа спрашивает GitHub.||Сама ничего не скачивает и не ставит. В приватном режиме не спрашивает.'],
  ['Язык', null, 'app'],
  ['ui_language', 'select', 'Язык программы', 'Меню, сообщения и новые итоги встреч.', [['ru', 'Русский'], ['en', 'English']]],
  ['Запуск', null, 'app'],
  ['autostart', 'switch', 'Запускать вместе с Windows', 'Значок сразу появится в трее.'],
];
/* Что нужно функции и всё ли есть: [состояние ok|warn|bad, текст, куда вести, кнопка]. Ключ «подключён», а работает ли он, знает «Проверить всё». */
function readiness(s, tools) {
  const groq = s.keys.groq_api_key.set, dg = s.keys.deepgram_api_key.set, priv = s.privacy_mode, here = s.can_transcribe;
  const main = dg && s.diarization_engine === 'deepgram', sums = s.ai_enabled && s.ai_summary;     // Deepgram распознаёт, только если выбран
  const mt = (tools?.tools || []).some(t => t.id === 'mt' && t.installed);
  const model = ['bad', 'Облако отключено, нужна модель на этом компьютере.', 'local', 'Скачать модель'];
  const text = priv ? (here ? ['ok', 'Расшифровка идёт на этом компьютере. Итоги без облака не пишутся.'] : model)
    : !groq && !main ? (here ? ['warn', 'Расшифровка идёт на этом компьютере. С ключами будет точнее и с итогами.', 'keys', 'Добавить ключ'] : dg ? ['bad', 'Распознавать выбран Groq, а его ключа нет.', 'keys', 'Подключить Groq'] : ['bad', 'Нужен ключ Groq или Deepgram.', 'keys', 'Добавить ключ'])
    : !groq ? !sums ? ['ok', 'Deepgram подключён. Итоги выключены ниже.'] : ['warn', 'Расшифровка работает. Для итогов и названий нужен Groq.', 'keys', 'Подключить Groq']
    : !dg ? ['warn', `Расшифровка через Groq${sums ? ', итоги тоже' : '. Итоги выключены ниже'}. Делить собеседников умеет Deepgram.`, 'keys', 'Подключить Deepgram']
    : ['ok', (main ? 'Deepgram и Groq подключены.' : 'Распознаёт Groq, собеседники не делятся: так выбрано ниже.') + (sums ? '' : ' Итоги выключены.')];
  const dictation = priv ? (here ? ['ok', 'Речь распознаётся на этом компьютере.'] : model)
    : groq ? ['ok', 'Groq подключён.']
    : main ? ['warn', 'Речь распознаёт Deepgram. Правка голосом и английский работают через Groq.', 'keys', 'Подключить Groq']
    : here ? ['warn', 'Речь распознаётся на этом компьютере. Команды голосом работают через Groq.', 'keys', 'Подключить Groq']
    : ['bad', 'Нужен бесплатный ключ Groq.', 'keys', 'Подключить Groq'];
  const translate = priv ? ['bad', 'Перевод слушает созвон через облако, а оно отключено.', 'privacy', 'Открыть']
    : !dg ? ['bad', 'Нужен ключ Deepgram: он слышит английскую речь.', 'keys', 'Подключить Deepgram']
    : mt ? ['ok', 'Deepgram подключён, модель перевода установлена.']
    : groq ? ['warn', 'Работает через Groq, лимита хватает минут на 20 в сутки. Своя модель переводит без лимита.', 'local', 'Скачать модель']
    : ['bad', 'Нужна модель перевода или ключ Groq.', 'local', 'Скачать модель'];
  return { record: ['ok', 'Ключи не нужны: запись идёт на этом компьютере.'], text, dictation, translate };
}
const keyHtml = (keys, list) => list.map(([k, name, d, url]) => `<div class="key">
  <div class="top"><b>${name}</b>${keys[k].set ? `<span class="ok">Подключён${keys[k].tail ? ', ключ …' + esc(keys[k].tail) : ''}</span>` : '<span>Не подключён</span>'}</div>
  <div class="d">${d} <a href="${url}" target="_blank" rel="noopener">Получить ключ</a></div>
  <form data-key="${k}"><input class="field" type="password" autocomplete="off" spellcheck="false" aria-label="Ключ ${name}"
    placeholder="${keys[k].set ? 'Вставьте новый ключ, чтобы заменить' : 'Вставьте ключ'}"><button class="btn">Сохранить</button>
    ${keys[k].set ? '<button class="btn" type="button" data-forget>Отключить</button>' : ''}</form><div class="err" role="alert" hidden></div></div>`).join('');
function wireKeys(after) {
  document.querySelectorAll('form[data-key]').forEach(f => {
    const err = f.nextElementSibling, b = f.querySelector('.btn');
    const send = async (value) => {
      err.hidden = true; b.disabled = true; b.textContent = 'Проверяю…'; f.dataset.sent = 1;      // отправленный ключ в новую форму не переносим
      try {
        const r = await api('keys', { name: f.dataset.key, value });
        toast(!value ? 'Ключ удалён' : r.checked ? 'Ключ работает' : 'Ключ сохранён, но проверить его не удалось: нет связи');
        f.querySelector('input').value = ''; after();
      } catch (e) { err.textContent = e.message; err.hidden = false; b.disabled = false; b.textContent = 'Сохранить'; delete f.dataset.sent; }
    };
    f.onsubmit = (e) => { e.preventDefault(); const v = f.querySelector('input').value.trim(); if (v) send(v); };
    const forget = f.querySelector('[data-forget]');
    if (forget) forget.onclick = () => armed(forget, 'Точно?', () => send(''));
  });
}
const gb = (n) => n >= 2 ** 30 ? (n / 2 ** 30).toFixed(1).replace('.', EN ? '.' : ',') + ' ГБ' : Math.round(n / 2 ** 20) + ' МБ';
/* инструменты, которые работают без облака: что дают, сколько весят, скачать или удалить */
function toolHtml(t) {
  const busy = t.state === 'loading';
  const note = busy ? (t.found ? `Проверяю файлы: ${t.percent} %` : `Скачиваю: ${t.percent} %. Окно можно закрыть, загрузка продолжится.`) : t.error ? esc(t.error)
    : t.installed ? `Занимает ${gb(t.size)}.`
    : t.found ? 'Модель уже есть на этом компьютере, скачивать не нужно.'
    : `Скачать ${gb(t.size)} с ${esc(t.source)}. В работе займёт около ${dot(t.ram)} ГБ памяти.${t.tight ? ' Для этого компьютера тяжеловато, лучше модель поменьше.' : ''}`;
  return `<div class="tool" data-tool="${t.id}"><div class="top"><b>${esc(t.title)}</b>${t.installed ? '<span class="ok">Установлено</span>' : ''}</div>
    <div class="d">${esc(t.about)}</div>
    <div class="d note${t.error ? ' err' : ''}" role="status">${note}</div>${busy ? `<progress max="100" value="${t.percent}" aria-label="Загрузка"></progress>` : ''}
    ${busy ? (t.id === 'mt' ? '' : '<button class="btn" data-do="cancel">Отменить</button>')
      : t.installed ? '<button class="btn" data-do="remove">Удалить</button>'
      : `<button class="btn" data-do="get">${t.found ? 'Подключить' : t.error ? 'Повторить' : 'Скачать'}</button>`}</div>`;
}
async function drawTools(mine, was = '') {
  let r;
  try { r = await api('tools', null, 'GET'); } catch (e) { return; }
  const box = $('tools');
  if (!box || mine !== ask) return;
  const group = (title, list) => `<section class="sub"><h3>${title}</h3><details><summary>Что это даёт</summary><ul class="gives">${list[0].gives.map(x => `<li>${esc(x)}</li>`).join('')}</ul>
    <p class="d">${esc(list[0].limits)}</p></details>${list.map(toolHtml).join('')}</section>`;
  const mt = r.tools.filter(t => t.id === 'mt'), voice = r.tools.filter(t => t.id === 'voice'), speech = r.tools.filter(t => !['mt', 'voice'].includes(t.id)), have = speech.filter(t => t.installed);
  const now = JSON.stringify(r.tools.map(t => [t.id, t.installed, t.state, t.percent, t.error]));
  if (now !== was) {                                  // без перемен не перерисовываем: фокус остаётся на кнопке
    const opened = [...box.querySelectorAll('details')].map(d => d.open);
    box.innerHTML = `<p class="d">Нужное скачивается один раз и дальше работает на вашем компьютере. Свободно на диске ${esc(r.disk)} ${gb(r.free)}.</p>
      ${group('Распознавание речи', speech)}
      ${have.length > 1 ? `<label class="opt"><span>Какой моделью распознавать</span><select id="tool-model">${have.map(t => `<option value="${t.id}" ${t.id === r.active ? 'selected' : ''}>${esc(t.title)}</option>`).join('')}</select></label>` : ''}
      ${group('Знакомые голоса', voice)}
      ${group('Перевод', mt)}`;
    box.querySelectorAll('details').forEach((d, i) => { d.open = !!opened[i]; });
    $('mt').innerHTML = `<span>Перевод на этом компьютере</span><span class="d">${mt[0].installed ? 'Модель установлена. Перевод сразу по ходу речи, без лимитов.'
      : mt[0].state === 'loading' ? `Скачиваю модель: ${mt[0].percent} %` : 'Без модели перевод идёт через Groq, и бесплатного лимита хватает примерно на 20 минут в сутки.'}</span>
      <button class="btn">${mt[0].installed ? 'Открыть' : 'Скачать'}</button>`;
    $('mt').querySelector('button').onclick = () => goSpot('local');
    if ($('tool-model')) $('tool-model').onchange = (e) => api('settings', { offline_model: e.target.value }).then(() => toast('Сохранено'), fail);
    box.querySelectorAll('[data-do]').forEach(b => b.onclick = () => {
      const id = b.closest('[data-tool]').dataset.tool;
      const go = async () => {
        b.disabled = true;
        try { await api('tools/' + b.dataset.do, { id }); if (b.dataset.do === 'remove') return openSettings(); } catch (e) { fail(e); b.disabled = false; }
        if (mine === ask) drawTools(mine);
      };
      b.dataset.do === 'remove' ? armed(b, 'Точно?', go) : go();
    });
  }
  const loading = (x) => x.some(t => t.state === 'loading');
  if (loading(r.tools)) return setTimeout(() => mine === ask && drawTools(mine, now), 1000);
  if (was.includes('"loading"') && mine === ask) openSettings();      // скачалось: открылись новые настройки
}
/* новая версия: проверить → скачать → перезапустить */
async function drawUpdate(mine, was = '', got = null) {
  let u = got;
  try { u = u || await api('update', null, 'GET'); } catch (e) { return; }
  const box = $('update');
  if (!box || mine !== ask) return;
  const now = JSON.stringify(u);
  if (now !== was) {
    const line = u.state === 'loading' ? `Скачиваю: ${u.percent} %. Работать можно как обычно.`
      : u.state === 'installing' ? 'Перезапускаю. Новая версия откроется сама.'
      : u.state === 'ready' ? 'Скачано и проверено. Itogo закроется на минуту и откроется уже новой. Настройки и встречи останутся.'
      : u.newer ? (u.can_install ? `Скачать ${gb(u.size)}. Потом останется нажать «Обновить».` : 'Эту копию обновляют вручную: скачайте файл со страницы на GitHub.')
      : u.latest ? 'Это последняя версия.' : 'Проверить, вышла ли новая.';
    const acts = u.state === 'loading' ? [['cancel', 'Отменить']] : u.state === 'installing' ? [] : u.state === 'ready' ? [['install', 'Обновить']] : u.newer ? [u.can_install ? ['get', 'Скачать'] : ['page', 'Открыть страницу']] : [['check', 'Проверить']];
    const open = box.querySelector('details')?.open, focus = box.contains(document.activeElement) && document.activeElement.matches('[data-up]');
    box.innerHTML = `<span>${u.newer ? 'Вышла версия ' + esc(u.latest) : 'Версия ' + esc(u.current)}</span>
      <span class="d"><span role="status">${line}</span>${u.error ? `<span class="err"> ${esc(u.error)}</span>` : ''}${u.newer && u.notes ? `<details ${open ? 'open' : ''}><summary>Что нового</summary><div class="notes">${esc(u.notes.split(/\n#+ *\u041a\u0430\u043a \u043e\u0431\u043d\u043e\u0432\u0438\u0442\u044c\u0441\u044f/)[0].replace(/^#+ */gm, '').replace(/\*\*/g, '').replace(/\[([^\]]+)\]\([^)]*\)/g, '$1'))}</div></details>` : ''}</span>
      ${acts.map(([a, t]) => `<button class="btn${a === 'install' ? ' main' : ''}" type="button" data-up="${a}">${t}</button>`).join('')}`;
    box.querySelectorAll('[data-up]').forEach(b => b.onclick = async () => {
      b.disabled = true;
      try {
        drawUpdate(mine, '', await api('update/' + b.dataset.up));
      } catch (e) { fail(e); drawUpdate(mine); }
    });
    if (focus) box.querySelector('[data-up]')?.focus({ preventScroll: true });
  }
  if (['loading', 'installing'].includes(u.state)) setTimeout(() => drawUpdate(mine, now), 1000);
}
async function selfCheck() {
  const b = $('check-go'), out = $('check'), mine = ask;
  b.disabled = true; out.innerHTML = '<p class="d">Проверяю звук, ключи и модели. Это займёт до минуты.</p>';
  try {
    const { rows } = await api('selfcheck');
    if (mine !== ask) return;
    const say = { ok: 'Работает', warn: 'Обратите внимание', bad: 'Не работает', off: 'Не используется' }, bad = rows.filter(r => r.state === 'bad').length;
    out.innerHTML = `<p><b>${bad ? 'Есть что исправить' : 'Поломок не нашлось'}</b></p>` + rows.map(r => `<div class="opt"><span>${esc(r.name)} <span class="st ${r.state}">${say[r.state]}</span></span><span class="d">${esc(r.text)}</span>
      ${r.tab && r.state !== 'ok' ? `<button class="btn" data-go="${r.tab}">Открыть</button>` : ''}</div>`).join('');
    out.querySelectorAll('[data-go]').forEach(x => x.onclick = () => goSpot(x.dataset.go));
  } catch (e) { out.innerHTML = `<p class="d err">${esc(e.message)}</p>`; }
  b.disabled = false; b.textContent = 'Проверить ещё раз';
}
const KEY_NAMES = { Space: 'space', Pause: 'pause', ScrollLock: 'scrolllock', Insert: 'insert', Home: 'home', End: 'end', PageUp: 'pageup', PageDown: 'pagedown', Backquote: 'backquote' };
function wireHotkey(b, label, name) {
  let mods = null;                                   // null — не слушаем
  const stop = (text) => { mods = null; b.textContent = text; b.classList.remove('main'); };
  const save = async (value) => {
    stop('Сохраняю…');
    try { await api('settings', { [name]: value }); toast('Сохранено'); openSettings(); }
    catch (e) { fail(e); stop(label); }
  };
  b.onclick = () => { if (mods) return stop(label); mods = new Set(); b.textContent = name !== 'dictation_hotkey' ? 'Сочетание или Delete' : 'Нажмите сочетание…'; b.classList.add('main'); b.focus(); };
  b.onblur = () => { if (mods) stop(label); };
  b.onkeydown = (e) => {
    if (!mods) return;
    e.preventDefault(); e.stopPropagation();
    if (e.repeat) return;
    if (e.code === 'Escape') return stop(label);
    if (name !== 'dictation_hotkey' && ['Backspace', 'Delete'].includes(e.code)) return save('');
    const mod = { Control: 'ctrl', Alt: 'alt', Shift: 'shift', Meta: 'win', OS: 'win' }[e.key];
    if (mod) { mods.add(mod); return; }
    const held = [['ctrl', e.ctrlKey], ['alt', e.altKey], ['shift', e.shiftKey], ['win', e.metaKey]].filter(m => m[1]).map(m => m[0]);
    const key = KEY_NAMES[e.code] || (/^(Key|Digit)(.)$/.exec(e.code) || [])[2] || (/^F\d+$/.test(e.code) ? e.code : '?');
    save([...held, key.toLowerCase()].join('+'));
  };
  b.onkeyup = (e) => { if (!mods) return; e.preventDefault(); if (mods.size > 1) save([...mods].join('+')); else mods.clear(); };
}
async function openSettings() {
  const mine = ++ask;
  let s, have;
  try { [s, have] = await Promise.all([api('settings', null, 'GET'), api('tools', null, 'GET').catch(() => null)]); } catch (e) { fail(e); return; }
  if (mine !== ask) return;
  // страница рисуется заново: место, раскрытое, недописанное и фокус остаются
  const again = !!$('sheet').querySelector('.set-page'), keep = again ? $('sheet').scrollTop : 0;
  const DRAFT = 'form[data-key]:not([data-sent]) input, #relay-code, #cloud-proxy, textarea[data-k], input[type=number][data-k]', spot = (x) => x.id ? '#' + x.id : x.dataset.k ? `[data-k="${x.dataset.k}"]` : x.dataset.hotkey ? `[data-hotkey="${x.dataset.hotkey}"]`
    : x.dataset.tab ? `.set-nav [data-tab="${x.dataset.tab}"]` : x.form?.dataset.key ? `form[data-key="${x.form.dataset.key}"] ${x.tagName.toLowerCase()}${'forget' in x.dataset ? '[data-forget]' : ''}` : '';
  const drafts = again ? [...$('sheet').querySelectorAll(DRAFT)].filter(x => x.value !== x.defaultValue).map(x => [spot(x), x.value]) : [];
  const opened = again ? [...$('sheet').querySelectorAll('details[id][open]')].map(d => d.id) : [];
  const focus = again && $('sheet').contains(document.activeElement) ? spot(document.activeElement) : '';
  const was = document.activeElement, caret = focus && (was.tagName === 'TEXTAREA' || ['text', 'password'].includes(was.type)) ? [was.selectionStart, was.selectionEnd] : null;
  stopPlayback();
  selected = null; renderEntries();
  setPressedView('gear');
  document.body.classList.add('reading'); $('sheet').onscroll = null;
  const control = (k, type, ch) => type === 'switch' ? `<input type="checkbox" role="switch" data-k="${k}" ${s[k] ? 'checked' : ''}>`
    : type === 'hotkey' ? `<button class="btn" data-hotkey="${k}" aria-live="polite">${esc(s[k.replace('dictation_', '') + '_label'])}</button>`
    : type === 'terms' ? `<textarea class="field terms" id="s-${k}" data-k="${k}" spellcheck="false" placeholder="${k === 'live_terms' ? 'ESP = УЭЦН&#10;VSD = частотный преобразователь' : k === 'share_words' ? 'Завод Пример' : 'моя подпись = С уважением,\\nАнна'}">${esc(s[k] || '')}</textarea>`
    : type === 'number' ? `<input class="field" type="number" min="${k === 'silence_ask_min' ? 0 : 1}" max="240" data-k="${k}" value="${s[k]}">`
    : `<select data-k="${k}">${ch.map(([v, l]) => `<option value="${v}" ${s[k] === v ? 'selected' : ''}>${l}</option>`).join('')}</select>`;
  const about = (d) => { const [short, long] = d.split('||'); return `<span class="d">${short}${long ? `<details><summary>Подробнее</summary>${long}</details>` : ''}</span>`; };
  const ready = readiness(s, have);
  const card = (title, body, id = '') => `<section class="card"${id ? ` id="${id}" tabindex="-1"` : ''}><h2>${title}</h2><div class="in">${body}</div></section>`;
  const more = (id, title, body, open) => `<details class="card" id="${id}" ${open ? 'open' : ''}><summary>${title}</summary><div class="in">${body}</div></details>`;
  const own = {
    '#folder': ['Где лежат записи', `<div class="opt"><span>Папка с записями</span><span class="d">${esc(s.output_dir)}</span><button class="btn" id="s-folder">Открыть</button></div>`],
    '#voices': [null, s.can_voice || s.voices.length ? `<div class="opt"><span>Знакомые голоса</span><span class="d">${s.voices.length ? esc(s.voices.join(', ')) : 'Пока никого. Подпишите собеседника во встрече, и голос запомнится.'}</span>
      ${s.voices.length ? '<button class="btn" id="s-forget">Забыть всех</button>' : ''}</div>` : ''],
    '#update': [null, '<div class="opt" id="update"></div>'],
    '#mt': [null, '<div class="opt" id="mt"></div>'],
  };
  const cards = Object.fromEntries(SET_TABS.map(([id]) => [id, []]));
  let pane = '';
  for (const [k, type, t, d, ch] of OPTS) {
    if (type === null) { pane = t; cards[pane].push([k, '']); continue; }
    if (own[k]) { own[k][0] ? cards[pane].push([...own[k]]) : cards[pane].at(-1)[1] += own[k][1]; continue; }
    cards[pane].at(-1)[1] += type === 'terms' ? `<div class="opt wide"><label for="s-${k}">${t}</label>${about(d)}${control(k, type, ch)}</div>` : `<label class="opt"><span>${t}</span>${about(d)}${control(k, type, ch)}</label>`;
  }
  const panes = Object.fromEntries(Object.entries(cards).map(([id, list]) => [id, list.map(([t, b]) => t === 'Дополнительно' ? more('more-' + id, t, b) : card(t, b)).join('')]));
  const SAY = { ok: 'Всё готово', warn: 'Работает не всё', bad: 'Нужно настроить' };
  panes.access = card('Что уже работает', SET_TABS.filter(t => ready[t[0]]).map(([id, name, , tone, icon]) => { const [st, text, to, act] = ready[id];
      return `<div class="opt fn" style="--tone:var(${tone})"><i class="tile"><svg class="i"><use href="#i-${icon}"/></svg></i><span>${name} <span class="st ${st}">${SAY[st]}</span></span><span class="d">${text}</span>${to ? `<button class="btn" type="button" data-spot="${to}">${act}</button>` : ''}</div>`; }).join('')
      + '<div class="opt"><span>Проверить всё</span><span class="d">Звук, ключи, лимит и модели. В облако уходит только проверка ключей.</span><button class="btn" id="check-go">Проверить</button></div><div id="check" aria-live="polite"></div>')
    + card('Ключи', keyHtml(s.keys, KEYS.filter(k => s.local || k[0] !== 'hf_token')), 'acc-keys')
    + card('Если сервисы не открываются', `<div class="opt"><span>Открываются ли Groq и Deepgram из вашей сети</span><span class="d" id="reach" role="status">Ключи для проверки не нужны.</span><button class="btn" id="reach-go">Проверить</button></div>
    <label class="opt"><span>Использовать системный прокси</span><span class="d">Включите, если сеть их закрывает: запросы пойдут через сервер Itogo. Ключи и разговоры серверу не видны. Нужен код доступа, его выдаёт владелец сервера.</span>${control('use_relay', 'switch')}</label>
    <details class="own-proxy" ${s.relay_ready ? '' : 'open'}><summary>Ввести личный код доступа</summary><form id="relay-form" class="line"><input class="field" id="relay-code" type="password" autocomplete="off" spellcheck="false" aria-label="Код доступа к системному прокси" placeholder="${s.relay_code ? 'Код сохранён. Вставьте новый, чтобы заменить' : 'Код доступа, начинается с itogo-'}"><button class="btn" type="submit">Сохранить</button>${s.relay_code ? '<button class="btn" type="button" id="relay-drop">Убрать код</button>' : ''}</form></details>
    <details class="own-proxy" id="own-proxy" ${s.cloud_proxy ? 'open' : ''}><summary>Указать прокси вручную</summary><form id="cloud-form"><label class="d" for="cloud-proxy">Если адрес дал ваш администратор. Обычно поле остаётся пустым: программа сама берёт настройки сети из Windows. Адрес без логина и пароля.</label>
      <div class="line"><input class="field" id="cloud-proxy" autocomplete="off" placeholder="http://proxy.local:18080" value="${esc(s.cloud_proxy || '')}">
      <button class="btn" type="submit">Сохранить</button></div></form></details>`, 'acc-net')
    + card('Работа без облака', '<div id="tools"></div>', 'acc-local')
    + card('Приватность', `<label class="opt"><span>Ничего не отправлять в интернет</span><span class="d">Расшифровка только на этом компьютере: медленнее и хуже, без итогов. Живой перевод остановится.</span>${control('privacy_mode', 'switch')}</label>`, 'acc-privacy')
    + card('Остаток лимитов', '<div id="quota-box"></div>');
  panes.app += card('Знакомство', '<div class="opt"><span>Что умеет программа</span><span class="d">Короткий показ главных функций.</span><button class="btn" id="s-tour">Посмотреть</button></div>')
    + card('О программе', `<div class="about">${MARK}<div><b>Itogo</b> · Версия ${esc(s.version)}
      <div class="d">Запись встреч и голосовой ввод для Windows</div></div></div>${s.support ? `<div class="opt"><span>Поддержать проект</span><span class="d">Itogo бесплатная. Если она экономит вам время, можно отблагодарить автора любой суммой.</span><button class="btn" id="s-support">Поддержать</button></div>` : ''}`);
  const missing = KEYS.slice(0, 2).filter(k => !s.keys[k[0]].set).map(k => k[1]);
  const nav = ([id, name, , tone, icon]) => { const bad = id === 'access' ? !s.privacy_mode && missing.length === 2 && !s.can_transcribe : ready[id]?.[0] === 'bad';
    return `<button type="button" data-tab="${id}" style="--tone:var(${tone})"><i class="tile"><svg class="i"><use href="#i-${icon}"/></svg></i><span>${name}${bad ? '<small>Нужно настроить</small>' : ''}</span></button>`; };
  const head = ([id, name, sub, tone, icon]) => { const r = ready[id];
    return `<header class="pane-head"><i class="tile"><svg class="i"><use href="#i-${icon}"/></svg></i><div><h1>${name}</h1><p>${sub}</p></div>
      ${r ? `<div class="need ${r[0]}"><span><b>${SAY[r[0]]}.</b> ${r[1]}</span>${r[2] ? `<button class="btn" type="button" data-spot="${r[2]}">${r[3]}</button>` : ''}</div>` : ''}</header>`; };
  $('sheet').innerHTML = `<div class="wrap set set-page"><button class="btn back" id="back">К списку</button>
    <nav class="set-nav" aria-label="Разделы настроек">${nav(SET_TABS[0])}<b>Функции</b>${SET_TABS.slice(1, 5).map(nav).join('')}<hr>${nav(SET_TABS[5])}</nav>
    <div class="set-body">${SET_TABS.map(t => `<div data-pane="${t[0]}" style="--tone:var(${t[3]})">${head(t)}${panes[t[0]]}</div>`).join('')}</div></div>`;
  showTab(setTab);
  for (const id of opened) if ($(id)) $(id).open = true;
  for (const [where, value] of drafts) { const x = $('sheet').querySelector(where); if (x) x.value = value; }
  $('sheet').scrollTop = keep;
  if (focus) {
    const x = $('sheet').querySelector(focus); x?.focus({ preventScroll: true });
    if (caret && x?.setSelectionRange) x.setSelectionRange(...caret);
  }
  $('back').onclick = home;
  nextQuotaUpdate = 0; refreshQuotas();
  $('s-tour').onclick = () => Tour.open();
  if ($('s-support')) $('s-support').onclick = () => api('support').catch(fail);
  $('sheet').querySelectorAll('.set-nav [data-tab]').forEach(b => b.onclick = () => showTab(b.dataset.tab));
  $('sheet').querySelectorAll('[data-spot]').forEach(b => b.onclick = () => goSpot(b.dataset.spot));
  if ($('s-forget')) $('s-forget').onclick = () => armed($('s-forget'), 'Точно?', () => api('voices/forget').then(openSettings, fail));
  $('s-folder').onclick = () => api('open_folder').catch(fail);
  $('reach-go').onclick = async () => {
    const out = $('reach'), b = $('reach-go'); b.disabled = true; out.className = 'd'; out.textContent = 'Проверяю…';
    try {
      const { services, proxy, relay } = await api('cloud/check'), bad = services.filter(x => x.state !== 'ok');
      const say = { ok: 'открывается', denied: 'отказывает этой сети или стране', closed: 'не открывается, похоже, закрыт в сети', trouble: 'сейчас отвечает с ошибкой, повторите позже', code: 'недоступен: код доступа не принят', busy: 'недоступен: прокси занят или исчерпан лимит на сегодня' };
      out.textContent = services.map(x => `${x.name} ${say[x.state]}`).join('. ') + '.' + (!bad.length ? (relay ? ' Через системный прокси.' : '') : relay ? (bad.some(x => x.state === 'busy') ? ' Попробуйте позже.' : bad.some(x => x.state === 'code') ? ' Обновите программу или попросите новый код.' : ' Системный прокси не отвечает или закрыт в вашей сети.') : proxy ? ' Проверьте указанный прокси.'
        : bad.some(x => x.state !== 'trouble') ? ' Включите «Использовать системный прокси». Или покажите это администратору: программе нужны api.groq.com и api.deepgram.com, порт 443.' : '');
      out.classList.toggle('err', !!bad.length);
    } catch (e) { out.textContent = e.message; out.classList.add('err'); }
    b.disabled = false;
  };
  const relay = $('sheet').querySelector('[data-k="use_relay"]');
  $('relay-form').onsubmit = async (e) => {
    e.preventDefault();
    const input = $('relay-code'), code = input.value.trim();
    if (!code) return $('relay-code').focus();
    try { await api('settings', { relay_code: code, use_relay: true }); toast('Системный прокси включён'); input.value = ''; if (mine === ask) openSettings(); } catch (err) { fail(err); }
  };
  if ($('relay-drop')) $('relay-drop').onclick = () => api('settings', { relay_code: '' }).then(() => { toast('Личный код убран'); if (mine === ask) openSettings(); }, fail);
  $('cloud-form').onsubmit = async event => {
    event.preventDefault();
    try {
      const cloud_proxy = $('cloud-proxy').value.trim();
      await api('settings', { cloud_proxy });
      toast(cloud_proxy ? 'Прокси сохранён' : 'Восстановлены системные настройки сети');
    } catch (e) { fail(e); }
  };
  wireKeys(openSettings);
  drawTools(mine); drawUpdate(mine);
  $('check-go').onclick = selfCheck;
  const need = [...(s.can_transcribe ? [] : ['privacy_mode', 'offline_fallback']), ...(s.can_voice ? [] : ['voice_names'])];
  for (const k of need) {                              // инструмент для этого ещё не скачан
    const el = $('sheet').querySelector(`[data-k="${k}"]`), d = el.closest('.opt').querySelector('.d');
    if (k !== 'privacy_mode') el.checked = false;
    if (!el.checked) el.disabled = true;
    d.innerHTML = (k === 'voice_names' ? 'Нужна модель голосов, 25 МБ.' : 'Нужно распознавание на этом компьютере.') + ' <button class="linkish" type="button">Скачать</button>';
    d.querySelector('button').onclick = (e) => { e.preventDefault(); goSpot('local'); };
  }
  const ai = $('sheet').querySelector('[data-k="ai_enabled"]'), sum = $('sheet').querySelector('[data-k="ai_summary"]');
  const follow = () => { sum.disabled = !ai.checked; };
  follow();
  $('sheet').querySelectorAll('[data-hotkey]').forEach(b => wireHotkey(b, b.textContent, b.dataset.hotkey));
  $('sheet').querySelectorAll('[data-k]').forEach(el => el.onchange = async () => {
    if (el === relay && el.checked && !s.relay_ready) { el.checked = false; $('relay-code').focus(); return toast('Вставьте код доступа, его выдаёт владелец сервера'); }
    const v = el.type === 'checkbox' ? el.checked : el.type === 'number' ? parseInt(el.value, 10) : el.value;
    try { await api('settings', { [el.dataset.k]: v }); if (el.dataset.k === 'ui_language') return location.reload(); toast('Сохранено'); el.defaultValue = el.value; follow(); if (['privacy_mode', 'diarization_engine', 'ai_enabled', 'ai_summary'].includes(el.dataset.k) && mine === ask) openSettings(); } catch (e) { fail(e); openSettings(); }
  });
}
$('update-row').onclick = () => settingsAt('app');
$('gear').onclick = () => $('gear').getAttribute('aria-pressed') === 'true' ? home() : openSettings();

const saw = (name) => api('settings', { seen_hints: name }).catch(() => {});     // программа добавит к уже показанным

/* ---------- словарь ---------- */
let dict = null, dictEdit = null;
const splitHeard = (v) => v.split(',').map(x => x.trim()).filter(Boolean);
function chipHtml(e, i) {
  const chain = dict.chains[e.term];
  const body = e.heard.length
    ? `<span class="from">${esc(e.heard.join(', '))}</span><span class="arrow">→</span><span class="to">${esc(e.term)}</span>`
    : `<span class="to">${esc(e.term)}</span>`;
  const warn = chain ? `<span class="warn" title="«${esc(e.term)}» само исправляется на «${esc(chain)}». Замены идут одним проходом, поэтому до «${esc(chain)}» дело не дойдёт — но проверьте, так ли задумано.">цепочка</span>` : '';
  return `<button class="chip${chain ? ' bad' : ''}" data-i="${i}" title="Изменить">${body}${warn}</button>`;
}
function renderDict() {
  const q = ($('dict-q') ? $('dict-q').value : '').trim().toLowerCase();
  const list = dict.entries.map((e, i) => [e, i])
    .filter(([e]) => !q || (e.term + ' ' + e.heard.join(' ')).toLowerCase().includes(q));
  $('dict-grid').innerHTML = list.length ? list.map(([e, i]) => chipHtml(e, i)).join('')
    : `<p class="empty">${dict.entries.length ? 'Ничего не нашлось.' : 'Пока пусто. Добавьте имена коллег, компании и аббревиатуры, которые распознавание пишет неверно.'}</p>`;
  $('dict-grid').querySelectorAll('.chip').forEach(b => b.onclick = () => editTerm(+b.dataset.i));
  const dg = dict.deepgram;
  $('dict-count').textContent = `Deepgram: ${dg.used} из ${dg.limit}${dg.all > dg.used ? ` (ещё ${dg.all - dg.used} не влезли)` : ''} · подсказка Groq: ${dict.groq}`;
}
async function openDictionary() {
  const mine = ++ask;
  let s;
  try { [dict, s] = await Promise.all([api('dictionary', null, 'GET'), api('settings', null, 'GET')]); } catch (e) { fail(e); return; }
  if (mine !== ask) return;
  stopPlayback();
  selected = null; renderEntries();
  setPressedView('dict-btn');
  document.body.classList.add('reading'); $('sheet').onscroll = null;
  const how = !(s.seen_hints || '').split(',').includes('dict');
  $('sheet').innerHTML = `<div class="wrap set dict"><button class="btn back" id="back">К списку</button><h1>Словарь</h1>
    <p class="lead">Научите {{ name }} словам, которые важны вам: имена коллег, компании, аббревиатуры.</p>
    ${how ? `<div class="how"><div><h2>Как это работает</h2>
      <p><b>Слово</b> — как правильно пишется. Его подсказываем распознаванию и ИИ, и они реже ошибаются.</p>
      <p><b>Замена</b> — как слово обычно слышится неправильно. Такое написание исправляется в каждой новой встрече. Старые встречи не меняются.</p></div>
      <div class="demo" aria-hidden="true"><span class="chip"><span class="from">Айгирим</span><span class="arrow">→</span><span class="to">Айгерим</span></span>
      <span class="chip"><span class="from">а бэ ка</span><span class="arrow">→</span><span class="to">АБК</span></span></div>
      <button class="btn square x" id="dict-how-x" aria-label="Скрыть подсказку"><svg class="i"><use href="#i-close"/></svg></button></div>` : ''}
    <div class="tools"><div class="search"><svg class="i"><use href="#i-search"/></svg><input id="dict-q" type="search" placeholder="Поиск" aria-label="Поиск по словарю"></div>
      <button class="btn" id="dict-import">Импорт списком</button><button class="btn main" id="dict-add">+ Добавить</button>
      <span class="count" id="dict-count"></span></div>
    <div id="dict-fix"></div>
    <div class="grid" id="dict-grid"></div>
    <p class="note">Слова уходят в Deepgram и Groq вместе со звуком: так они работают как подсказка. Сам словарь хранится только на этом компьютере.</p></div>`;
  $('back').onclick = home;
  $('dict-q').oninput = renderDict;
  $('dict-add').onclick = () => editTerm(null);
  $('dict-import').onclick = () => { $('vimport-err').hidden = true; $('vimport-text').value = ''; $('vimport').showModal(); };
  if ($('dict-how-x')) $('dict-how-x').onclick = async () => { await saw('dict'); if (mine === ask) openDictionary(); };
  renderDict(); drawFix(mine);
}
/* поправили слово в последней диктовке — предлагаем запомнить */
async function drawFix(mine) {
  let d;
  try { d = await api('dictation/history', null, 'GET'); } catch (e) { return; }
  const box = $('dict-fix'), old = d.last || d.items[0]?.text;
  if (!box || mine !== ask || !old) return;
  box.innerHTML = `<h2>Последняя диктовка</h2><p class="d">Исправьте неверно услышанные слова, и программа предложит их запомнить.</p>
    <textarea class="field" id="fix-text" rows="3" maxlength="5000" aria-label="Последняя диктовка">${esc(old)}</textarea>
    <div class="tools"><button class="btn" id="fix-find">Найти исправления</button><button class="btn" id="fix-copy">Скопировать</button></div><div id="fix-pairs" aria-live="polite"></div>`;
  $('fix-copy').onclick = () => navigator.clipboard.writeText($('fix-text').value).then(() => toast('Скопировано'), fail);
  let look = 0, learning = Promise.resolve();        // словарь сохраняется целиком: два сохранения сразу затёрли бы друг друга
  $('fix-text').oninput = () => { look++; $('fix-pairs').innerHTML = ''; };
  $('fix-find').onclick = async () => {
    const run = ++look;
    let pairs;
    try { ({ pairs } = await api('dictionary/corrections', { old, new: $('fix-text').value })); } catch (e) { return fail(e); }
    if (run !== look || mine !== ask || !$('fix-pairs')) return;
    $('fix-pairs').innerHTML = pairs.length ? `<p class="d">Замена сработает в каждой новой встрече и диктовке. Обычные слова лучше не запоминать.</p>` + pairs.map((p, i) =>
      `<div class="pair"><span>${p.heard.length ? esc(p.heard[0]) + ' → ' : ''}<b>${esc(p.term)}</b></span><button class="btn" data-learn="${i}">Запомнить</button></div>`).join('')
      : '<p class="d">Исправленных слов не видно. Числа и короткие слова программа не запоминает.</p>';
    $('fix-pairs').querySelectorAll('[data-learn]').forEach(b => b.onclick = () => {
      b.disabled = true;
      learning = learning.then(async () => {
        try { await saveDict([...dict.entries, pairs[+b.dataset.learn]], 'Запомнил'); b.textContent = 'В словаре'; }
        catch (e) { fail(e); b.disabled = false; }
      });
    });
  };
}
function editTerm(i) {
  dictEdit = i;
  const e = i === null ? { term: '', heard: [] } : dict.entries[i];
  $('term-t').textContent = i === null ? 'Новое слово' : 'Изменить слово';
  $('term-to').value = e.term; $('term-from').value = e.heard.join(', ');
  $('term-del').hidden = i === null; $('term-err').hidden = true;
  $('term').showModal(); $('term-to').focus();
}
async function saveDict(entries, msg) {
  dict = await api('dictionary', { entries });
  renderDict(); if (msg) toast(msg);
}
$('term-form').onsubmit = async (ev) => {
  ev.preventDefault();
  const item = { term: $('term-to').value.trim(), heard: splitHeard($('term-from').value) };
  if (!item.term) return;
  const entries = dict.entries.slice();
  if (dictEdit === null) entries.push(item); else entries[dictEdit] = item;
  try { await saveDict(entries, 'Сохранено'); $('term').close(); }
  catch (e) { $('term-err').textContent = e.message; $('term-err').hidden = false; }
};
$('term-del').onclick = () => armed($('term-del'), 'Точно удалить?', async () => {
  try { await saveDict(dict.entries.filter((_, j) => j !== dictEdit), 'Удалено'); $('term').close(); } catch (e) { fail(e); }
});
$('term-x').onclick = $('term-cancel').onclick = () => $('term').close();
$('vimport-form').onsubmit = async (ev) => {
  ev.preventDefault();
  try {
    dict = await api('dictionary/import', { text: $('vimport-text').value });
    renderDict(); $('vimport').close();
    toast(dict.added ? `Добавлено: ${dict.added}` : 'Новых слов нет, варианты объединены');
  } catch (e) { $('vimport-err').textContent = e.message; $('vimport-err').hidden = false; }
};
$('vimport-x').onclick = $('vimport-cancel').onclick = () => $('vimport').close();
$('dict-btn').onclick = () => $('dict-btn').getAttribute('aria-pressed') === 'true' ? home() : openDictionary();

let homeStale = false;                              // журнал изменился, а главная ещё старая
const atHome = () => $('home-btn').getAttribute('aria-pressed') === 'true';
async function home({ quiet } = {}) {               // quiet — обновление само, без нажатия
  const again = atHome(), top = again ? $('sheet').scrollTop : 0;
  homeStale = false; selected = null; renderEntries(); setPressedView('home-btn');
  if (!again) document.body.classList.remove('reading');
  if (entries.length) { await homePage(top, quiet); return; }
  const mine = ++ask, s = await api('settings', null, 'GET').catch(() => null);
  if (mine !== ask) return;
  if (s && !s.privacy_mode && !s.keys.deepgram_api_key.set && !s.keys.groq_api_key.set) {
    blank('Подключите распознавание', 'Нужен хотя бы один ключ. Он хранится только на этом компьютере.', keyHtml(s.keys, KEYS.slice(0, 2)));
    document.body.classList.add('reading'); wireKeys(home);
  } else blank('Запишите первую встречу', 'Начните созвон, и программа сама предложит запись. Или нажмите «Записать встречу».',
    '<div class="go"><button class="btn" id="blank-file">Расшифровать свой файл</button> <button class="btn" id="blank-tour">Что умеет программа</button></div>');
  if ($('blank-tour')) $('blank-tour').onclick = () => Tour.open();
  if ($('blank-file')) $('blank-file').onclick = () => $('import-file').click();
}
// человек печатает вопрос или ходит по блокам с клавиатуры: само не перерисовываем
const homeBusy = () => !!$('sheet').querySelector(':focus-visible') || !!$('home-q')?.value.trim();
async function homePage(top, quiet) {
  const mine = ++ask, get = (path) => api(path, null, 'GET').catch(() => null);
  const [data, s, tools, said] = await Promise.all([get('home'), get('settings'), get('tools'), get('dictation/history')]);
  if (mine !== ask) return;
  if (quiet && homeBusy()) { homeStale = true; return; }
  stopPlayback(); $('sheet').onscroll = null;
  const ready = s ? readiness(s, tools) : {}, agreed = data?.agreed || [], project = data?.project;
  const asks = [project && `Что решили по проекту «${project}»?`, 'Какую цену называли последней?', 'Какие сроки поставки обсуждали?'].filter(Boolean);
  const tile = (id, ic, tone, title, text, need) => `<button type="button" class="fn-tile" data-do="${id}" style="--tone:var(${tone})">
    <i class="tile">${icon(ic)}</i><span><b>${title}</b><small ${need ? 'class="need-it"' : ''}>${need ? esc(need[3]) : text}</small></span></button>`;
  const bad = (id) => ready[id]?.[0] === 'bad' ? ready[id] : null;
  const words = said?.on ? said.items.slice(0, 5) : [];
  $('sheet').innerHTML = `<div class="wrap home"><button class="btn back" id="back">К списку</button>
    <form class="home-ask" id="home-ask"><h1>Спросите о прошлых созвонах</h1>
      <div class="ask-line">${icon('spark')}<input id="home-q" maxlength="300" autocomplete="off" aria-label="Вопрос по всем созвонам" placeholder="Например, на чём остановились с поставщиком"><button class="btn main">Спросить</button></div>
      <div class="tries">${asks.map(q => `<button type="button" data-try="${esc(q)}">${esc(q)}</button>`).join('')}</div></form>
    <div class="tiles">
      ${tile('live', 'lang', '--l4', 'Живой перевод', 'Английский созвон по-русски', bad('translate'))}
      ${tile('dictation', 'keys', '--l0', 'Диктовка', s ? `${esc(s.hotkey_label)} в любой программе` : 'Говорите, а текст печатается', bad('dictation'))}
      ${tile('file', 'file', '--l3', 'Расшифровать файл', 'Аудио или видео, можно перетащить', bad('text'))}
      ${tile('brief', 'prep', '--l2', 'Подготовка к созвону', 'Вспомнить решения и обещания')}</div>
    <div class="blocks">
      <section class="block"><h2>О чём договорились</h2>${agreed.length ? `<div class="last">${agreed.map(x =>
        `<button type="button" data-open="${esc(x.rel)}"><span>${markFigures(x.line, x.figures)}</span><small>${esc([x.title || 'Встреча без названия', dayText(x.date)].join(' · '))}</small></button>`).join('')}</div>`
        : `<p class="d">${data ? 'Здесь появятся решения из созвонов: цены, сроки, условия.' : 'Не удалось загрузить решения.'}</p>`}</section>
      <section class="block"><h2>Последние диктовки</h2>
        ${words.length ? `<ul class="words">${words.map((x, i) => `<li><span>${esc(x.text)}</span><small>${esc(dayText(x.at))}, ${esc(x.at.slice(11))}${x.inserted ? '' : ' · <b>Не вставлено</b>'}</small>
          <button class="btn" type="button" data-copy="${i}">Скопировать</button></li>`).join('')}</ul><button class="quiet" type="button" id="words-all">Все диктовки</button>`
        : said && !said.on ? '<p class="d">История диктовок выключена. Её можно включить в настройках.</p>'
        : `<p class="d">${s ? `Нажмите ${esc(s.hotkey_label)} в любой программе и говорите. ` : ''}Текст появится и здесь, даже если не вставился в поле.</p>`}</section></div></div>`;
  $('sheet').scrollTop = top;
  $('back').onclick = () => document.body.classList.remove('reading');
  $('home-ask').onsubmit = (e) => { e.preventDefault(); const q = $('home-q').value.trim(); q ? askNow(q) : $('home-q').focus(); };
  const DO = { live: openLive, dictation: () => settingsAt('dictation'), file: pickFile, brief: () => openBrief() };
  const NEED = { live: 'translate', dictation: 'dictation', file: 'text' };
  $('sheet').querySelectorAll('[data-try]').forEach(b => b.onclick = () => { $('home-q').value = b.dataset.try; $('home-q').focus(); });      // отправляет сам человек: запрос тратит лимит
  $('sheet').querySelectorAll('[data-do]').forEach(b => b.onclick = async () => {
    const need = bad(NEED[b.dataset.do]);
    if (!need) return DO[b.dataset.do]();
    setPressedView(); await openSettings();
    if ($('sheet').querySelector('.set-nav')) goSpot(need[2]);
  });
  $('sheet').querySelectorAll('[data-open]').forEach(b => b.onclick = () => openEntry(b.dataset.open));
  $('sheet').querySelectorAll('[data-copy]').forEach(b => b.onclick = () => copyIt(words[+b.dataset.copy].text));
  if ($('words-all')) $('words-all').onclick = () => { pastTab = 'said'; openPast(); };
}
// вернулись в окно: диктовки могли добавиться, а журнал встреч при этом не менялся
addEventListener('focus', () => { if (atHome() && entries.length && !homeBusy()) home({ quiet: true }); });
$('rail-home').onclick = () => $('home-btn').click();
$('home-btn').onclick = async () => { await home(); if (entries.length && atHome()) document.body.classList.add('reading'); };

/* ---------- опрос ---------- */
async function loadEntries(force) {
  try {
    const list = await api('journal', null, 'GET'), key = JSON.stringify(list), first = lastEntries === null, changed = key !== lastEntries;
    if (force || changed) {
      homeStale ||= changed; lastEntries = key; entries = list; renderEntries(); scheduleSearch(0);
    }
    if (first ? !ask : homeStale && atHome() && !homeBusy()) home({ quiet: !first });
  } catch (e) { /* программа перезапускается — спросим снова */ }
}
async function tick() {
  try {
    const s = await api('state?full=false', null, 'GET'), before = aiState;
    refreshQuotas();
    renderStatus(s); renderQueue(s.intake || []);
    $('update-row').hidden = !s.update; if (s.update) $('update-row').querySelector('span').textContent = `Вышла версия ${s.update}`;
    aiState = s.ai || { working: [], errors: {} };
    if (s.focus) { const f = await api('focus'); if (f.rel) { await loadEntries(true); openEntry(f.rel); return; } }
    const typing = ['ppl', 'series', 'project-form', 'ask-here'].some(id => $(id)?.contains(document.activeElement));
    if (!selected || editing || typing) return;
    const moved = (aiState.renamed || {})[selected];
    if (moved) selected = moved;
    if (moved || before.working.includes(selected) !== aiState.working.includes(selected) || before.errors[selected] !== aiState.errors[selected]) {
      const was = selected;
      await loadEntries(true); if (selected === was) openEntry(was);
    }
  } catch (e) { /* то же */ }
}
let n = 0;
(function loop() {
  tick().finally(() => { if (n++ % 3 === 0) loadEntries(); setTimeout(loop, mode === 'recording' ? 400 : 1500); });
})();
