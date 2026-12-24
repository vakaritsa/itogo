const $ = (id) => document.getElementById(id);
const esc = (s) => String(s ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const MARK = $('mark-tpl').innerHTML;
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
  if (on) {
    $('skip-stt').dataset.session = r.session || '';
    $('live-what').textContent = (held ? 'Пауза: ' : 'Идёт запись: ') + (r.source_app || (r.kind === 'mic' ? 'микрофон' : 'встреча'));
    $('pause').textContent = held ? 'Продолжить' : 'Пауза';
    $('pause').dataset.act = held ? 'record/resume' : 'record/pause';
    $('live-clock').textContent = clock(r.elapsed || 0);
    $('lv-mic').style.scale = `${r.level_mic || 0} 1`;
    $('lv-sys').style.scale = `${r.level_sys || 0} 1`;
    $('lv-sys-l').hidden = $('lv-sys-b').hidden = r.kind === 'mic';
  }
  const warning = r.audio_warning || (r.device_error ? 'Нет звука: ' + r.device_error : '');
  if ($('notice').textContent !== warning) $('notice').textContent = warning;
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
function ways(on) { $('ways-menu').hidden = !on; $('ways').setAttribute('aria-expanded', on); }
$('ways').onclick = (e) => { e.stopPropagation(); ways($('ways-menu').hidden); };
$('folder').onclick = () => api('open_folder').catch(fail);
$('import').onclick = () => $('import-file').click();
$('import-file').onchange = async () => {
  const input = $('import-file'), file = input.files[0];
  if (!file) return;
  $('import').disabled = true; toast('Загружаю «' + file.name + '»…');
  try {
    const form = new FormData();
    form.append('private', (await api('settings', null, 'GET')).privacy_mode); form.append('file', file);
    const r = await fetch('/api/import', { method: 'POST', body: form });
    const data = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(data.detail || ('Ошибка ' + r.status));
    toast('«' + file.name + '» в очереди на расшифровку'); tick();
  } catch (e) { fail(e); } finally { $('import').disabled = false; input.value = ''; }
};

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
      <small>${esc([e.source_app, (e.date || '').slice(11), durText(e.duration), e.project].filter(Boolean).join(', '))}</small>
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
    else if (h && !cur) { sec = h[1] === 'Разговор' ? null : { title: h[1], items: [] }; if (sec) digest.push(sec); }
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
      title="${esc(p)}: нажмите, чтобы подписать">${esc(p)}</button>`).join('')}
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
const inline = (t) => esc(t).replace(/\*\*(.+?)\*\*/g, '<b>$1</b>');
let showRaw = false, aiState = { working: [], errors: {} }, ask = 0;
function setPressedView(id) {
  ['gear', 'dict-btn', 'overview-btn', 'brief-btn', 'ask-btn'].forEach(btn => $(btn).setAttribute('aria-pressed', btn === id));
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

async function openEntry(rel, opts = {}) {
  const fresh = rel !== selected || opts.auto, top = fresh ? 0 : $('sheet').scrollTop;
  if (fresh) showRaw = false;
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
  const projects = [...new Set(entries.map(e => e.project).filter(Boolean))].sort((a, b) => a.localeCompare(b, 'ru'));
  const timestamp = (t) => entry.audio === false ? `<time>${esc(t.ts)}</time>`
    : `<button class="turn-play" type="button" data-listen="${t.at}" aria-label="Послушать с ${esc(t.ts)}">${icon('play')}<time>${esc(t.ts)}</time></button>`;

  $('sheet').innerHTML = `<div class="wrap"><button class="btn back" id="back">К списку</button>
    <div class="head"><div><h1><button id="title" title="Переименовать">${esc(nameOf(entry.rel ? entry : fm))}</button></h1>
      ${fm.topic ? `<div class="meta">${esc(fm.topic)}</div>` : ''}<div class="meta">${esc([fm.source_app, `${dayText(fm.date)} ${(fm.date || '').slice(11)}`, durText(fm.duration)].filter(Boolean).join(', '))}</div>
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
    ${note}${known ? `<div class="say">Узнал по голосу: ${esc(known)}. Если ошибся, нажмите на имя в ленте.</div>` : ''}
    <div id="doubts"></div><div class="clarify"><div id="ppl"></div><div id="series"></div></div>${turns.length ? logHtml(turns, people, total) : ''}
    <div class="cols ${sum.length ? 'two' : ''}">
      ${sum.length ? `<section class="sum">${sum.map(d => `<h2>${esc(d.title)}</h2><ul>${d.items.map(item).join('')}</ul>`).join('')}<div class="more"><div id="figures"></div><div id="series-comparison"></div></div></section>` : ''}
      <section class="talk"><div class="talk-top"><h2>Разговор</h2>${turns.some(t => /[A-Za-z]{2,}[^А-Яа-яЁё]{20,}/.test(t.text)) ? `<button class="quiet" id="a-tr">${icon('lang')}<span>Перевести английские реплики</span></button>` : ''}</div>${sum.length ? '' : '<div class="more"><div id="figures"></div><div id="series-comparison"></div></div>'}${turns.length && entry.audio === false ? '<p class="d audio-missing">Аудио недоступно</p>' : ''}
      ${turns.map(t => `<div class="turn">
        <div class="who" style="--c:${lane(people.indexOf(t.who))}"><i></i>${esc(t.who)} ${timestamp(t)}</div><p>${esc(t.text)}</p></div>`).join('')
        || '<p>Речь не распознана: на записи тишина или неразборчивый шум.</p>'}</section></div>
    ${turns.length && !showRaw && fm.private !== 'true' ? `<div class="ask-here" id="ask-here"><div id="here-out" aria-live="polite"></div>
      <form><input class="field" id="here-q" maxlength="300" autocomplete="off" aria-label="Вопрос об этой встрече" placeholder="Спросить об этой встрече"><button class="btn" id="here-go">Спросить</button></form></div>` : ''}</div>`;
  $('sheet').onscroll = null;
  if (turns.length) {
    wireLog(turns, total, fresh);
    wirePlayback(rel);
  }
  $('sheet').scrollTop = top;
  wireAskHere(rel, turns);
  if (!showRaw && !working && people.some(p => /^Спикер \d+$/.test(p))) whoSpoke(rel, people, mine);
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
        selected = null; document.body.classList.remove('reading');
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
    edit(b, /^(Вы|Спикер \d+)$/.test(old) ? '' : old, old, async (v) => {
      await api('transcript/rename_speaker', { rel, old, new: v });
      toast(`«${old}» теперь «${v}»`); await loadEntries(true);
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
      <ul>${r.sources.slice(0, 4).map((s, i) => `<li><button class="text-btn" type="button" data-i="${i}">${esc([s.who, s.at].filter(Boolean).join(', '))}</button> ${esc(s.text.length > 160 ? s.text.slice(0, 160) + '…' : s.text)}</li>`).join('')}</ul>
      ${r.answer ? '<p class="d">Ответ написал ИИ. Сверьте его с цитатами.</p>' : ''}`;
    out.querySelector('.here-x').onclick = () => { state.r = null; draw(); $('here-q').focus(); };
    out.querySelectorAll('[data-i]').forEach(b => b.onclick = () => {
      const s = r.sources[+b.dataset.i], n = s.at ? turns.findIndex(t => t.ts === s.at && t.who === s.who) : -1;
      const place = n >= 0 ? $('sheet').querySelectorAll('.talk .turn')[n] : $('sheet').querySelector('.sum');
      if (!place) return;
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
    <p>Вы созваниваетесь ${esc(s.days)} около ${esc(s.time)}: ${esc(who)}. Уже ${s.count} раз${s.count % 10 >= 2 && s.count % 10 <= 4 && (s.count < 10 || s.count > 20) ? 'а' : ''}.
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
      toast(`«${name}»: ${res.count} встреч${res.count === 1 ? 'а' : res.count < 5 ? 'и' : ''}`);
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
    ${r.people.map(p => `<form data-who="${esc(p.who)}"><span class="who" style="--c:${lane(people.indexOf(p.who))}"><i></i>${esc(p.who)}</span>
      ${p.sample ? `<button class="btn square" type="button" data-play aria-label="Послушать: ${esc(p.who)}" title="Послушать голос">${icon('play')}</button>` : ''}
      ${p.guess ? `<button class="btn main" type="button" data-guess="${esc(p.guess)}" title="${p.how === 'voice' ? 'Узнал по голосу' : 'Так к нему обращались в разговоре'}">Это ${esc(p.guess)}</button>` : ''}
      <input class="field" list="known" placeholder="${p.guess ? 'Другое имя' : 'Имя'}" aria-label="Имя: ${esc(p.who)}"><button class="btn">Подписать</button></form>`).join('')}
    <datalist id="known">${r.known.map(n => `<option value="${esc(n)}">`).join('')}</datalist>
    ${r.voice ? '<p class="d">Подпишите один раз, и на следующих встречах я предложу имя по голосу.</p>' : ''}</details>`;
  updateLogHeight();
  const fold = $('ppl').firstChild;
  fold.open = !later.has(rel);                       // свёрнутое остаётся свёрнутым
  fold.ontoggle = () => { fold.open ? later.delete(rel) : later.add(rel); updateLogHeight(); };
  $('ppl').querySelectorAll('form').forEach(f => {
    const old = f.dataset.who, name = async (v) => {
      if (!v) return;
      try { await api('transcript/rename_speaker', { rel, old, new: v }); toast(`«${old}» теперь «${v}»`); await loadEntries(true); if (selected === rel) openEntry(rel); }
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
    if (Date.now() < hold) return;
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
let shareRel = null;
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
    <details ${open ? 'open' : ''}><summary>Показать: ${list.length}</summary><ul>${list.map(w => `<li><b>${esc(w.word)}</b> · ${esc(w.section)}: ${esc(w.line)}</li>`).join('')}</ul></details></div>`;
  if ($('share-hide')) $('share-hide').onchange = preview;
}
// берём свежий текст: галочку могли поменять за миг до копирования
const copyText = () => shareDo('text').then(r => navigator.clipboard.writeText(r.text));
const shared = (msg) => { if (msg) toast(msg); $('share').close(); };
function openShare(rel, have) {
  shareRel = rel;
  $('parts').innerHTML = [...have, 'Разговор'].map(p => `<label><input type="checkbox" value="${esc(p)}"
    ${p !== 'Разговор' || !have.length ? 'checked' : ''}>${p === 'Разговор' ? 'Весь разговор' : esc(p)}</label>`).join('');
  $('parts').onchange = preview; $('share-warn').innerHTML = ''; $('share-text').value = '';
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
  return '<h2>Остаток лимитов API</h2><p class="d">По последним ответам в этом сеансе. Лимит может быть общим для нескольких ключей.</p>' + groups.join('');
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
  const kinds = (t) => { const mine = t.who === 'Вы'; return [mine && 'mine', mine && t.date.startsWith(today) && 'today', (!t.who || !t.due) && 'vague'].filter(Boolean).join(' '); };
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
$('overview-btn').onclick = () => $('overview-btn').getAttribute('aria-pressed') === 'true' ? home() : openOverview();

async function showFigures(rel, mine) {
  let f;
  try { f = await api('transcript/figures?rel=' + encodeURIComponent(rel), null, 'GET'); } catch (e) { return; }
  const box = $('figures');
  if (mine !== ask || !box) return;
  const names = { money: 'Деньги', percent: 'Проценты', count: 'Количество', time: 'Сроки', size: 'Размеры' };
  const rows = (kind) => f.figures.filter(x => x.kind === kind).map(x =>
    `<li><button class="text-btn" data-turn="${x.turn}">${esc(x.at)}</button> <b>${esc(x.who)}</b>: ${esc(x.before)}<mark>${esc(x.figure)}</mark>${esc(x.after)}</li>`).join('');
  if ($('doubts') && f.doubts.length) $('doubts').innerHTML = `<details class="say bad"><summary><b>Проверьте числа в итогах: ${f.doubts.length}</b> <span>В разговоре их не нашлось</span></summary>
      <ul>${f.doubts.map(d => `<li>${d.numbers.map(esc).join(', ')} — «${esc(d.line)}»</li>`).join('')}</ul></details>`;
  box.innerHTML = (f.figures.length ? `<details class="figures"><summary>Цифры разговора: ${f.figures.length}</summary>${Object.keys(names).map(k => {
      const list = rows(k); return list ? `<h3>${names[k]}</h3><ul>${list}</ul>` : ''; }).join('')}</details>` : '');
  box.querySelectorAll('[data-turn]').forEach(b => b.onclick = () => {
    const turn = $('sheet').querySelectorAll('.talk .turn')[+b.dataset.turn];
    if (turn) { turn.scrollIntoView({ block: 'center', behavior: 'smooth' }); turn.querySelector('.turn-play')?.focus({ preventScroll: true }); }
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
    `<li>${t.who && t.who !== 'Вы' ? `<b>${esc(t.who)}</b> — ` : ''}${esc(t.what)}${t.due ? ` <span class="d">(до: ${esc(t.due)})</span>` : ''} ${place(t)}</li>`).join('')}</ul>` : '';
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
      <h2>Последние встречи</h2>${b.meetings.map(m => `<section>${place(m)}${points('Решения', m.decisions)}${points('Кратко', m.summary)}</section>`).join('')}`}</div>`;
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
      <div><b>${esc(s.who)}:</b> ${esc(s.text)}</div></li>`).join('')}</ul>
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
$('ask-btn').onclick = () => {
  const q = query();
  if (q.length > 300) return toast('Вопрос длиннее 300 знаков. Сократите его', true);
  if (q === asked.q && (asked.r || asked.busy)) return openAsk();     // тот же вопрос второй раз не отправляем
  asked = { q, r: null, busy: 0 }; openAsk(); $('ask-form').requestSubmit();
};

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
  const change = (c) => `<li>${esc(c.name)}: ${c.old ? `<s>${esc(c.old)}</s>` : 'не было'} → <b>${esc(c.new || 'не указано')}</b></li>`;
  const step = (s, prev) => `<li class="step">
    <div class="d"><button class="text-btn" data-meeting="${esc(s.rel)}" data-index="${s.index}">${esc(s.title || 'Встреча без названия')}</button> · ${esc(dayText(s.date))}${s.done ? ' · выполнено' : ''}</div>
    ${s.link === 'maybe' || s.link === 'likely' ? `<div class="maybe"><span>${s.link === 'likely' ? 'ИИ считает, что это та же договорённость. Верно?' : 'Возможно, это та же договорённость.'}</span>
      <button class="btn" data-a="${esc(prev.id)}" data-b="${esc(s.id)}" data-same="1">Та же</button><button class="btn" data-a="${esc(prev.id)}" data-b="${esc(s.id)}">Другая</button></div>` : ''}
    <div>${s.who ? `<b>${esc(s.who)}</b> — ` : ''}${esc(s.what)}${s.due ? ` <span class="d">(до: ${esc(s.due)})</span>` : ''}</div>
    ${prev && s.changes.some(c => c.field !== 'what') ? `<ul class="changes">${s.changes.filter(c => c.field !== 'what').map(change).join('')}</ul>` : ''}
    <div class="d quote">${s.source ? `${esc(s.source.who)}, ${esc(s.source.at)}: «${esc(s.source.text)}»` : 'Точную реплику в разговоре найти не удалось.'}</div></li>`;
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
$('live-btn').onclick = async () => {
  try { await api('live/open'); } catch (e) { fail(e); }
};

/* ---------- настройки ---------- */
const KEYS = [
  ['deepgram_api_key', 'Deepgram', 'Лучше всех разбирает речь и собеседников. На старте дают $200, дальше около $0.26 за час записи.', 'https://console.deepgram.com'],
  ['groq_api_key', 'Groq', 'Бесплатно. Это ИИ: модель gpt-oss-120b пишет итоги, названия и приводит текст в порядок. Она же подстраховывает распознавание. Отдельный ключ для ИИ не нужен.', 'https://console.groq.com/keys'],
  ['hf_token', 'Hugging Face', 'Необязательно. Делит голоса прямо на компьютере, когда Deepgram недоступен.', 'https://huggingface.co/settings/tokens'],
];
// вкладка → что в ней; длинное пояснение после || спрятано под «Подробнее»
const SET_TABS = [['record', 'Запись'], ['text', 'Расшифровка'], ['dictation', 'Диктовка'], ['translate', 'Перевод'], ['cloud', 'Подключения'], ['app', 'Программа']];
let setTab = 'record';
const settingsAt = (tab) => { setTab = tab; setPressedView(); openSettings(); };
const OPTS = [
  ['Созвоны', null, 'record'],
  ['detect_meetings', 'switch', 'Предлагать запись, когда идёт созвон', 'Zoom, Teams, Телемост, Битрикс24, Telegram и другие.'],
  ['auto_record_calls', 'switch', 'Записывать созвон сам, без вопроса', 'Когда идёт созвон и звучат и ваш микрофон, и собеседники. «Остановить» посреди созвона — больше его не пишет.'],
  ['toolbar_mode', 'select', 'Панелька в углу экрана', 'Нажмите на кружок, чтобы раскрыть, потяните, чтобы передвинуть. Наведите мышь, чтобы убрать совсем.', [['always', 'Всегда'], ['auto', 'Во время созвона и записи']]],
  ['toolbar_fold', 'select', 'Сворачивать панельку в кружок', 'Отсчёт идёт, когда мышь ушла. Новый созвон или готовый итог, которых вы не заметили, ждут 12 секунд.', [['fast', 'Через 3 секунды'], ['slow', 'Через 12 секунд'], ['never', 'Только стрелкой']]],
  ['Тишина', null, 'record'],
  ['silence_ask_min', 'number', 'Спросить «остановить?», минут тишины', '0 — не спрашивать.'],
  ['manual_silence_stop_min', 'number', 'Остановить забытую запись, минут тишины', 'Запись сохранится и уйдёт в расшифровку.'],
  ['auto_record', 'switch', 'Записывать любую речь', 'Не советуем: включается почти от любого звука.'],
  ['Распознавание', null, 'text'],
  ['diarization_engine', 'select', 'Главный распознаватель', 'Если он недоступен, работает следующий.', [['deepgram', 'Deepgram, затем Groq'], ['pyannote', 'Groq (бесплатно)']]],
  ['language', 'select', 'Язык созвонов', 'Английский и русский вместе: язык определяется сам.||Если на созвоне включён живой перевод, это происходит и без настройки.', [['ru', 'Русский'], ['multi', 'Русский и английский']]],
  ['voice_names', 'switch', 'Узнавать собеседников по голосу', 'Голоса сравниваются на этом компьютере и никуда не отправляются.'],
  ['Текст и итоги', null, 'text'],
  ['ai_enabled', 'switch', 'Приводить текст в порядок', 'Без «ну», «вот» и повторов. Исходный текст сохраняется.'],
  ['ai_summary', 'switch', 'Писать итоги и название', 'Кратко, решения и задачи. Работает вместе с предыдущим пунктом.'],
  ['Что уходит наружу', null, 'text'],
  ['privacy_mode', 'switch', 'Ничего не отправлять в интернет', 'Расшифровка только на этом компьютере: медленнее и хуже, без итогов.'],
  ['share_words', 'terms', 'Предупреждать о словах', 'По одному на строку: названия поставщиков, внутренние проекты. О закупке, марже, конфиденциальности и паролях «Поделиться» предупреждает и так.'],
  ['Как диктовать', null, 'dictation'],
  ['dictation_hotkey', 'hotkey', 'Клавиша диктовки', 'Держите, пока говорите, или нажмите коротко, чтобы начать и закончить.||Нажмите кнопку справа, затем своё сочетание, например Ctrl+Win. Ctrl+Alt+F10 — отменить диктовку.'],
  ['dictation_auto_insert', 'switch', 'Вводить в активное поле', 'До двух минут. Оставайтесь в том же поле.||Если выключено, скопируйте текст из меню Itogo в трее в течение пяти минут.'],
  ['Что делать с текстом', null, 'dictation'],
  ['dictation_format', 'switch', 'Понимать абзацы, списки и оговорки', '«Новый абзац», «новая строка», «Первое… Второе…», «в среду, нет, в четверг».||Работает на этом компьютере. Переносы строк вводятся в Блокнот, Word, Outlook, Obsidian, Telegram, WhatsApp, Slack, Teams и Discord, а в браузере — в многострочные поля вроде письма. В остальных местах текст идёт одной строкой. В терминалах не действует.'],
  ['dictation_cleanup', 'switch', 'Редактировать диктовку через ИИ', 'Пунктуация и оговорки.||При включённой ИИ-обработке текст передаётся Groq. Приватный режим отключает облако.'],
  ['dictation_phrases', 'terms', 'Быстрые фразы', 'По одной на строку: моя подпись = С уважением,\\nАнна. Скажите только «моя подпись», и введётся весь текст.||\\n означает новую строку. Текст фразы в облако не уходит.'],
  ['dictation_history', 'switch', 'Помнить последние диктовки', 'Двадцать последних, только в памяти до выхода из программы. Ctrl+Alt+F10 их стирает.'],
  ['Другие команды', null, 'dictation'],
  ['dictation_edit_hotkey', 'hotkey', 'Правка выделенного голосом', 'Выделите текст, держите клавишу и скажите, что сделать: «короче», «вежливее», «переведи на английский». Выделенное и команда уходят в Groq, один запрос на правку.||Отменить правку — Ctrl+Z. Работает не во всех программах.'],
  ['dictation_english_hotkey', 'hotkey', 'Диктовка сразу на английском', 'Говорите по-русски, в поле введётся английский текст. Перевод идёт через Groq.||Если числа не сошлись, текст не вставляется, его можно скопировать из меню. Delete выключает.'],
  ['Живой перевод с английского', null, 'translate'],
  ['live_terms', 'terms', 'Свои переводы сокращений', 'По одному на строку: ESP = УЭЦН. Меняются сокращения и марки, которые остались в переводе латиницей.'],
  ['Запуск', null, 'app'],
  ['autostart', 'switch', 'Запускать вместе с Windows', 'Значок сразу появится в трее.'],
];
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
      err.hidden = true; b.disabled = true; b.textContent = 'Проверяю…';
      try {
        const r = await api('keys', { name: f.dataset.key, value });
        toast(!value ? 'Ключ удалён' : r.checked ? 'Ключ работает' : 'Ключ сохранён, но проверить его не удалось: нет связи');
        after();
      } catch (e) { err.textContent = e.message; err.hidden = false; b.disabled = false; b.textContent = 'Сохранить'; }
    };
    f.onsubmit = (e) => { e.preventDefault(); const v = f.querySelector('input').value.trim(); if (v) send(v); };
    const forget = f.querySelector('[data-forget]');
    if (forget) forget.onclick = () => armed(forget, 'Точно?', () => send(''));
  });
}
async function drawTranslator(mine) {
  let m;
  try { m = await api('translator', null, 'GET'); } catch (e) { return; }
  const box = $('mt');
  if (!box || mine !== ask) return;
  box.innerHTML = `<span>Перевод на этом компьютере</span><span class="d${m.error ? ' err' : ''}">${m.installed ? 'Модель установлена. Перевод сразу по ходу речи, без интернета и лимитов.'
    : m.state === 'loading' ? `Скачиваю модель: ${m.percent} %` : esc(m.error) || `Без модели перевод идёт через Groq, и бесплатного лимита хватает примерно на 20 минут в сутки. Файл ${m.megabytes} МБ с argos-net.com.`}</span>
    ${m.installed || m.state === 'loading' ? '' : '<button class="btn" id="mt-get">Скачать</button>'}`;
  if ($('mt-get')) $('mt-get').onclick = async () => { try { await api('translator/download'); } catch (e) { fail(e); } drawTranslator(mine); };
  if (m.state === 'loading') setTimeout(() => drawTranslator(mine), 1000);
}
const KEY_NAMES = { Space: 'space', Pause: 'pause', ScrollLock: 'scrolllock', Insert: 'insert', Home: 'home', End: 'end', PageUp: 'pageup', PageDown: 'pagedown', Backquote: 'backquote' };
async function drawHistory(s, mine) {
  if (!s.dictation_history) return;
  let items;
  try { ({ items } = await api('dictation/history', null, 'GET')); } catch (e) { return; }
  const row = $('sheet').querySelector('[data-k="dictation_history"]');
  if (!row || mine !== ask || !items.length) return;
  row.closest('.opt').insertAdjacentHTML('afterend', `<ul class="said">${items.map((x, i) =>
    `<li><time>${esc(x.at)}</time><span>${esc(x.text)}</span><button class="btn small" data-said="${i}">Скопировать</button></li>`).join('')}</ul>`);
  $('sheet').querySelectorAll('[data-said]').forEach(b => b.onclick = () =>
    navigator.clipboard.writeText(items[+b.dataset.said].text).then(() => toast('Скопировано'), fail));
}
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
  let s;
  try { s = await api('settings', null, 'GET'); } catch (e) { fail(e); return; }
  if (mine !== ask) return;
  const keep = $('gear').getAttribute('aria-pressed') === 'true' ? $('sheet').scrollTop : 0;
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
  const panes = Object.fromEntries(SET_TABS.map(([id]) => [id, '']));
  let pane = '';
  for (const [k, type, t, d, ch] of OPTS) {
    if (!type) { pane = t; panes[pane] += `<h2>${k}</h2>`; continue; }
    if (!s.local && ['voice_names', 'privacy_mode'].includes(k)) continue;
    panes[pane] += type === 'terms' ? `<div class="opt"><label for="s-${k}">${t}</label>${about(d)}${control(k, type, ch)}</div>` : `<label class="opt"><span>${t}</span>${about(d)}${control(k, type, ch)}</label>`;
  }
  panes.record += `<h2>Где лежат записи</h2><div class="opt"><span>Папка с записями</span><span class="d">${esc(s.output_dir)}</span><button class="btn" id="s-folder">Открыть</button></div>`;
  if (s.local) panes.text += `<h2>Знакомые голоса</h2><div class="opt"><span>${s.voices.length ? esc(s.voices.join(', ')) : 'Пока никого'}</span><span class="d">Подпишите собеседника во встрече, и голос запомнится.</span>
      ${s.voices.length ? '<button class="btn" id="s-forget">Забыть всех</button>' : ''}</div>`;
  panes.cloud = `<h2>Ключи</h2>${keyHtml(s.keys, KEYS.filter(k => s.local || k[0] !== 'hf_token'))}<div id="quota-box"></div>
    <h2>Прокси</h2><form id="cloud-form"><label class="d" for="cloud-proxy">Для Groq, Deepgram и проверки ключей. Пустое поле — системные настройки. Адрес без логина и пароля.</label>
      <div class="line"><input class="field" id="cloud-proxy" autocomplete="off" placeholder="http://proxy.local:18080" value="${esc(s.cloud_proxy || '')}">
      <button class="btn" type="submit">Сохранить</button></div></form>`;
  panes.app += `<div class="opt"><span>Что умеет программа</span><span class="d">Короткий показ главных функций.</span><button class="btn" id="s-tour">Посмотреть</button></div>
    <h2>О приложении</h2><div class="about">${MARK}<div><b>Itogo</b> · Версия ${esc(s.version)}
      <div class="d">Запись встреч и голосовой ввод для Windows</div>
      <div class="d">Диктовка · ${esc(s.hotkey_label)} &nbsp; Отмена · Ctrl+Alt+F10</div></div></div>`;
  $('sheet').innerHTML = `<div class="wrap set"><button class="btn back" id="back">К списку</button><h1>Настройки</h1>
    ${tabs('Раздел настроек', SET_TABS, setTab)}
    ${SET_TABS.map(([id]) => `<div data-pane="${id}" ${id === setTab ? '' : 'hidden'}>${panes[id]}</div>`).join('')}</div>`;
  $('sheet').scrollTop = keep;
  $('back').onclick = home;
  nextQuotaUpdate = 0; refreshQuotas();
  $('s-tour').onclick = () => Tour.open();
  $('sheet').querySelectorAll('.tabs [data-tab]').forEach(b => b.onclick = () => {
    setTab = b.dataset.tab; $('sheet').scrollTop = 0;
    $('sheet').querySelectorAll('.tabs [data-tab]').forEach(x => x.setAttribute('aria-pressed', x === b));
    $('sheet').querySelectorAll('[data-pane]').forEach(p => p.hidden = p.dataset.pane !== setTab);
  });
  if ($('s-forget')) $('s-forget').onclick = () => armed($('s-forget'), 'Точно?', () => api('voices/forget').then(openSettings, fail));
  $('s-folder').onclick = () => api('open_folder').catch(fail);
  $('cloud-form').onsubmit = async event => {
    event.preventDefault();
    try {
      const cloud_proxy = $('cloud-proxy').value.trim();
      await api('settings', { cloud_proxy });
      toast(cloud_proxy ? 'Прокси сохранён' : 'Восстановлены системные настройки сети');
    } catch (e) { fail(e); }
  };
  wireKeys(openSettings);
  $('sheet').querySelectorAll('.terms').forEach(x => x.closest('.opt').classList.add('wide'));
  const terms = $('sheet').querySelector('[data-k="live_terms"]').closest('.opt');
  drawHistory(s, mine);
  terms.insertAdjacentHTML('beforebegin', '<div class="opt" id="mt"></div>');
  drawTranslator(mine);
  $('sheet').querySelectorAll('[data-hotkey]').forEach(b => wireHotkey(b, b.textContent, b.dataset.hotkey));
  $('sheet').querySelectorAll('[data-k]').forEach(el => el.onchange = async () => {
    const v = el.type === 'checkbox' ? el.checked : el.type === 'number' ? parseInt(el.value, 10) : el.value;
    try { await api('settings', { [el.dataset.k]: v }); toast('Сохранено'); } catch (e) { fail(e); openSettings(); }
  });
}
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

async function home() {
  setPressedView();
  document.body.classList.remove('reading');
  if (entries.length) { openEntry(entries[0].rel, { auto: true }); return; }
  const mine = ++ask, s = await api('settings', null, 'GET').catch(() => null);
  if (mine !== ask) return;
  if (s && !s.privacy_mode && !s.keys.deepgram_api_key.set && !s.keys.groq_api_key.set) {
    blank('Подключите распознавание', 'Нужен хотя бы один ключ. Он хранится только на этом компьютере.', keyHtml(s.keys, KEYS.slice(0, 2)));
    document.body.classList.add('reading'); wireKeys(home);
  } else blank('Запишите первую встречу', 'Начните созвон, и программа сама предложит запись. Или нажмите «Записать встречу».',
    '<div><button class="btn" id="blank-tour">Что умеет программа</button></div>');
  if ($('blank-tour')) $('blank-tour').onclick = () => Tour.open();
}

/* ---------- опрос ---------- */
async function loadEntries(force) {
  try {
    const list = await api('journal', null, 'GET'), key = JSON.stringify(list), first = lastEntries === null;
    if (force || key !== lastEntries) {
      lastEntries = key; entries = list; renderEntries(); scheduleSearch(0);
    }
    if (first && !ask) home();
  } catch (e) { /* программа перезапускается — спросим снова */ }
}
async function tick() {
  try {
    const s = await api('state?full=false', null, 'GET'), before = aiState;
    refreshQuotas();
    renderStatus(s); renderQueue(s.intake || []);
    aiState = s.ai || { working: [], errors: {} };
    if (s.focus) { const f = await api('focus'); if (f.rel) { await loadEntries(true); openEntry(f.rel); return; } }
    const typing = ['ppl', 'series', 'project-form', 'ask-here'].some(id => $(id)?.contains(document.activeElement));
    if (!selected || editing || typing) return;
    const moved = (aiState.renamed || {})[selected];
    if (moved) selected = moved;
    if (moved || before.working.includes(selected) !== aiState.working.includes(selected) || before.errors[selected] !== aiState.errors[selected]) {
      await loadEntries(true); openEntry(selected);
    }
  } catch (e) { /* то же */ }
}
let n = 0;
(function loop() {
  tick().finally(() => { if (n++ % 3 === 0) loadEntries(); setTimeout(loop, mode === 'recording' ? 400 : 1500); });
})();
