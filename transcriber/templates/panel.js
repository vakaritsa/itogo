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
$('folder').onclick = () => api('open_folder').catch(fail);
$('import').onclick = () => $('import-file').click();
$('import-file').onchange = async () => {
  const input = $('import-file'), file = input.files[0];
  if (!file) return;
  $('import').disabled = true; toast('Загружаю «' + file.name + '»…');
  try {
    const form = new FormData(); form.append('file', file);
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
      ${note ? `<div>${esc(note)}</div>` : ''}<div class="row">
      ${!held && i.state !== 'cancelling' ? button('cancel', i, 'Отменить') : ''}
      ${held || stuck ? button('retry', i, held ? 'Расшифровать' : 'Повторить') + button('drop', i, 'Удалить') : ''}</div></div>`;
  }).join('') : '';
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
$('search').oninput = () => {
  searchResult = null;
  renderEntries(); scheduleSearch(220);
};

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
      <button class="btn square" id="listen-close" type="button" aria-label="Закрыть аудио">${icon('close')}</button>
      <audio id="listen-audio" controls preload="none" aria-labelledby="listen-title"></audio>
      <div class="listen-error" id="listen-error" role="status" hidden></div></div></div>`;
}

/* ---------- встреча ---------- */
const rawRel = (rel) => rel.replace(/([^/]+)$/, '_raw/$1');
const inline = (t) => esc(t).replace(/\*\*(.+?)\*\*/g, '<b>$1</b>');
let showRaw = false, aiState = { working: [], errors: {} }, ask = 0;
function setPressedView(id) {
  ['gear', 'dict-btn', 'overview-btn'].forEach(btn => $(btn).setAttribute('aria-pressed', btn === id));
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
      ${fm.topic ? `<div class="meta">${esc(fm.topic)}</div>` : ''}<div class="meta">${esc([fm.source_app, `${dayText(fm.date)} ${(fm.date || '').slice(11)}`, durText(fm.duration)].filter(Boolean).join(', '))}</div></div>
      <div class="acts"><button class="btn main" id="a-share">${icon('share')}Поделиться</button>
        <button class="btn square" id="a-more" aria-label="Ещё" aria-expanded="false">${icon('more')}</button>
        <div class="menu" id="menu" hidden>
          <button id="a-ai" ${working ? 'disabled' : ''}>${entry.ai ? 'Обработать ИИ заново' : 'Обработать ИИ'}</button>
          ${entry.raw ? `<button id="a-raw">${showRaw ? 'Показать обработанный текст' : 'Показать исходный текст'}</button>` : ''}
          <button id="a-open">Открыть файл</button><button id="a-reveal">Показать в папке</button>
          <button class="del" id="a-del">Удалить</button></div></div></div>
    <form class="project" id="project-form"><label for="project-name">Проект</label>
      <input class="field" id="project-name" list="project-list" value="${esc(entry.project ?? fm.project)}" placeholder="Без проекта" autocomplete="off">
      <datalist id="project-list">${projects.map(project => `<option value="${esc(project)}">`).join('')}</datalist>
      <button class="btn" id="project-save" disabled>Сохранить</button></form>
    ${note}${known ? `<div class="say">Узнал по голосу: ${esc(known)}. Если ошибся, нажмите на имя в ленте.</div>` : ''}
    <div id="series"></div><div id="series-comparison"></div><div id="ppl"></div>${turns.length ? logHtml(turns, people, total) : ''}
    <div class="cols ${sum.length ? 'two' : ''}">
      ${sum.length ? `<section class="sum">${sum.map(d => `<h2>${esc(d.title)}</h2><ul>${d.items.map(item).join('')}</ul>`).join('')}</section>` : ''}
      <section class="talk"><h2>Разговор</h2>${turns.length && entry.audio === false ? '<p class="d audio-missing">Аудио недоступно</p>' : ''}
      ${turns.map(t => `<div class="turn">
        <div class="who" style="--c:${lane(people.indexOf(t.who))}"><i></i>${esc(t.who)} ${timestamp(t)}</div><p>${esc(t.text)}</p></div>`).join('')
        || '<p>Речь не распознана: на записи тишина или неразборчивый шум.</p>'}</section></div></div>`;
  $('sheet').onscroll = null;
  if (turns.length) {
    wireLog(turns, total, fresh);
    wirePlayback(rel);
  }
  $('sheet').scrollTop = top;
  if (!showRaw && !working && people.some(p => /^Спикер \d+$/.test(p))) whoSpoke(rel, people, mine);
  if (!showRaw) {
    seriesAsk(rel, mine);
    seriesCompare(rel, mine);
  }

  $('back').onclick = () => { stopPlayback(); document.body.classList.remove('reading'); };
  wireProject(rel);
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
  if (opts.task !== undefined) {
    const task = $('sheet').querySelector(`[data-task="${+opts.task}"]`);
    if (task) { task.focus({ preventScroll: true }); task.closest('li').scrollIntoView({ block: 'center' }); }
  }
}
function wireProject(rel) {
  const input = $('project-name'), save = $('project-save');
  let project = input.value;
  input.oninput = () => { save.disabled = input.value.trim() === project; };
  $('project-form').onsubmit = async (e) => {
    e.preventDefault();
    const value = input.value.trim();
    if (value === project || input.readOnly) return;
    input.readOnly = true; save.disabled = true;
    try {
      const result = await api('transcript/project', { rel, project: value });
      project = result.project ?? value;
      input.value = project;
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
  $('series').innerHTML = `<section class="ppl"><div class="top"><h2>Это регулярный созвон?</h2></div>
    <p>Вы созваниваетесь ${esc(s.days)} около ${esc(s.time)}: ${esc(who)}. Уже ${s.count} раз${s.count % 10 >= 2 && s.count % 10 <= 4 && (s.count < 10 || s.count > 20) ? 'а' : ''}.
      Как назвать эти встречи? Название получат и прошлые, и следующие.</p>
    <form><input class="field" value="Планёрка" aria-label="Название регулярного созвона"><button class="btn main">Назвать</button>
      <button class="btn" type="button" id="series-no">Не повторяется</button></form></section>`;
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
    audio.src = `/api/transcript/audio?rel=${encodeURIComponent(rel)}&start=${start}`;
    audio.play().catch(unavailable);
    updateLogHeight(); $('log').scrollTop = $('log').scrollHeight;
  });
}

/* ---------- кто говорил ---------- */
const later = new Set();
async function whoSpoke(rel, people, mine) {
  if (later.has(rel)) return;
  const r = await api('transcript/people?rel=' + encodeURIComponent(rel), null, 'GET').catch(() => null);
  if (mine !== ask || !r || !r.people.length || !$('ppl')) return;
  $('ppl').innerHTML = `<section class="ppl"><div class="top"><h2>Кто говорил?</h2><button class="btn" id="ppl-later">Позже</button></div>
    ${r.people.map(p => `<form data-who="${esc(p.who)}"><span class="who" style="--c:${lane(people.indexOf(p.who))}"><i></i>${esc(p.who)}</span>
      ${p.sample ? `<button class="btn square" type="button" data-play aria-label="Послушать: ${esc(p.who)}" title="Послушать голос">${icon('play')}</button>` : ''}
      ${p.guess ? `<button class="btn main" type="button" data-guess="${esc(p.guess)}" title="${p.how === 'voice' ? 'Узнал по голосу' : 'Так к нему обращались в разговоре'}">Это ${esc(p.guess)}</button>` : ''}
      <input class="field" list="known" placeholder="${p.guess ? 'Другое имя' : 'Имя'}" aria-label="Имя: ${esc(p.who)}"><button class="btn">Подписать</button></form>`).join('')}
    <datalist id="known">${r.known.map(n => `<option value="${esc(n)}">`).join('')}</datalist>
    ${r.voice ? '<p class="d">Подпишите один раз, и на следующих встречах я предложу имя по голосу.</p>' : ''}</section>`;
  updateLogHeight();
  $('ppl-later').onclick = () => { later.add(rel); $('ppl').innerHTML = ''; };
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
document.addEventListener('click', () => menu(false));
document.addEventListener('keydown', (e) => { if (e.key === 'Escape') menu(false); });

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
const shareDo = (action) => api('transcript/share', { rel: shareRel, parts: chosen(), action });
const preview = () => shareDo('text').then(r => { $('share-text').value = r.text; $('share-text').scrollTop = 0; }, fail);
const copyText = () => navigator.clipboard.writeText($('share-text').value);
const shared = (msg) => { if (msg) toast(msg); $('share').close(); };
function openShare(rel, have) {
  shareRel = rel;
  $('parts').innerHTML = [...have, 'Разговор'].map(p => `<label><input type="checkbox" value="${esc(p)}"
    ${p !== 'Разговор' || !have.length ? 'checked' : ''}>${p === 'Разговор' ? 'Весь разговор' : esc(p)}</label>`).join('');
  $('parts').onchange = preview;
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
    <h1>Задачи и статистика</h1><div id="overview-content"><p class="meta" role="status">Загружаю…</p></div></div>`;
  $('sheet').scrollTop = 0;
  $('back').onclick = home;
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
  const filters = `<div class="task-filters">
      <select class="field" id="task-project" aria-label="Проект"><option value="">Все проекты</option>
      ${projects.map(p => `<option value="${esc(p)}">${esc(p)}</option>`).join('')}</select>
      <label><input id="task-open" type="checkbox"> Только открытые</label>
      <small id="task-count" role="status"></small></div>`;
  const tasks = data.tasks.map(t => `<li data-project="${esc(t.project)}"><label><input type="checkbox" data-task="${t.index}"${taskIdentity(t.key, t.text)} data-rel="${esc(t.rel)}"
    ${t.done ? 'checked' : ''}><span>${inline(t.text)}</span></label>
    <small><button class="text-btn" data-meeting="${esc(t.rel)}" data-index="${t.index}">${esc(t.title || 'Встреча без названия')}</button>
      · ${esc([dayText(t.date), t.project].filter(Boolean).join(' · '))}</small></li>`).join('');
  $('overview-content').innerHTML = `<dl class="overview-stats"><div><dt>Встреч в архиве</dt><dd>${Number(data.count).toLocaleString('ru-RU')}</dd></div>
    <div><dt>Общая длительность</dt><dd>${duration}</dd></div></dl>
    <h2>Задачи</h2>${tasks ? `${filters}<ul class="sum overview-tasks">${tasks}</ul>` : '<p class="d">В итогах встреч пока нет задач.</p>'}
    <div id="quota-box">${quotaHtml(data)}</div>
    ${data.recovery_count ? `<h2>Восстановление записей</h2><div class="opt"><span>Незавершённых записей</span>
      <span class="d">${Number(data.recovery_count).toLocaleString('ru-RU')}</span><button class="btn" id="recovery-open">Открыть папку</button></div>` : ''}`;
  const content = $('overview-content');
  function filterTasks() {
    const project = $('task-project').value, open = $('task-open').checked;
    let count = 0;
    for (const row of content.querySelectorAll('li[data-project]')) {
      row.hidden = !!((project && row.dataset.project !== project) || (open && row.querySelector('input').checked));
      if (!row.hidden) count++;
    }
    $('task-count').textContent = count ? count + ' из ' + data.tasks.length : 'Нет подходящих задач';
  }
  if (tasks) {
    $('task-project').onchange = $('task-open').onchange = filterTasks;
    wireTasks(content, null, filterTasks);
    filterTasks();
  }
  content.querySelectorAll('[data-meeting]').forEach(b => b.onclick = () => openEntry(b.dataset.meeting, { task: +b.dataset.index }));
  if ($('recovery-open')) $('recovery-open').onclick = () => api('recovery/open').catch(fail);
}
$('overview-btn').onclick = () => $('overview-btn').getAttribute('aria-pressed') === 'true' ? home() : openOverview();

/* ---------- настройки ---------- */
const KEYS = [
  ['deepgram_api_key', 'Deepgram', 'Лучше всех разбирает речь и собеседников. На старте дают $200, дальше около $0.26 за час записи.', 'https://console.deepgram.com'],
  ['groq_api_key', 'Groq', 'Бесплатно. Это ИИ: модель gpt-oss-120b пишет итоги, названия и приводит текст в порядок. Она же подстраховывает распознавание. Отдельный ключ для ИИ не нужен.', 'https://console.groq.com/keys'],
  ['hf_token', 'Hugging Face', 'Необязательно. Делит голоса прямо на компьютере, когда Deepgram недоступен.', 'https://huggingface.co/settings/tokens'],
];
const OPTS = [
  ['Запись'],
  ['detect_meetings', 'switch', 'Предлагать запись, когда идёт созвон', 'Zoom, Teams, Телемост, Битрикс24, Telegram и другие.'],
  ['auto_record_calls', 'switch', 'Записывать созвон сам, без вопроса', 'Когда идёт созвон и звучат и ваш микрофон, и собеседники. «Остановить» посреди созвона — больше его не пишет.'],
  ['toolbar_mode', 'select', 'Панелька в углу экрана', 'Через 12 секунд сворачивается в точку, от мыши раскрывается.', [['auto', 'Во время созвона и записи'], ['always', 'Всегда']]],
  ['silence_ask_min', 'number', 'Спросить «остановить?», минут тишины', '0 — не спрашивать.'],
  ['manual_silence_stop_min', 'number', 'Остановить забытую запись, минут тишины', 'Запись сохранится и уйдёт в расшифровку.'],
  ['auto_record', 'switch', 'Записывать любую речь', 'Не советуем: включается почти от любого звука.'],
  ['Расшифровка'],
  ['diarization_engine', 'select', 'Главный распознаватель', 'Если он недоступен, работает следующий.', [['deepgram', 'Deepgram, затем Groq'], ['pyannote', 'Groq (бесплатно)']]],
  ['ai_enabled', 'switch', 'Приводить текст в порядок', 'Без «ну», «вот» и повторов. Исходный текст сохраняется.'],
  ['ai_summary', 'switch', 'Писать итоги и название', 'Кратко, решения и задачи. Работает вместе с предыдущим пунктом.'],
  ['privacy_mode', 'switch', 'Ничего не отправлять в интернет', 'Расшифровка только на этом компьютере: медленнее и хуже, без итогов.'],
  ['voice_names', 'switch', 'Узнавать собеседников по голосу', 'Голоса сравниваются на этом компьютере и никуда не отправляются.'],
  ['Диктовка в другие приложения'],
  ['dictation_auto_insert', 'switch', 'Вводить в активное поле', 'Ctrl+Alt+F9 — начать и закончить, Ctrl+Alt+F10 — отменить. До двух минут. Оставайтесь в том же поле. Если выключено, скопируйте текст из меню Itogo в трее в течение пяти минут.'],
  ['dictation_cleanup', 'switch', 'Редактировать диктовку через ИИ', 'Пунктуация и оговорки. При включённой ИИ-обработке текст передаётся Groq. Приватный режим отключает облако.'],
  ['Программа'],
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
    : type === 'number' ? `<input class="field" type="number" min="${k === 'silence_ask_min' ? 0 : 1}" max="240" data-k="${k}" value="${s[k]}">`
    : `<select data-k="${k}">${ch.map(([v, l]) => `<option value="${v}" ${s[k] === v ? 'selected' : ''}>${l}</option>`).join('')}</select>`;
  $('sheet').innerHTML = `<div class="wrap set"><button class="btn back" id="back">К списку</button><h1>Настройки</h1>
    <div id="quota-box"></div>
    <h2>Подключение</h2>
    <form id="cloud-form"><label for="cloud-proxy">Прокси для облачных сервисов</label>
      <p>Groq, Deepgram и проверка ключей. Оставьте поле пустым для системных настроек. Укажите адрес без логина и пароля.</p>
      <input class="field" id="cloud-proxy" autocomplete="off" placeholder="http://proxy.local:18080" value="${esc(s.cloud_proxy || '')}">
      <button class="btn" type="submit">Сохранить прокси</button></form>
    <h2>Ключи</h2>${keyHtml(s.keys, KEYS.filter(k => s.local || k[0] !== 'hf_token'))}
    ${OPTS.filter(o => s.local || !['voice_names', 'privacy_mode'].includes(o[0])).map(([k, type, t, d, ch]) => type ? `<label class="opt"><span>${t}</span><span class="d">${d}</span>${control(k, type, ch)}</label>` : `<h2>${k}</h2>`).join('')}
    ${s.local ? `<div class="opt"><span>Знакомые голоса</span><span class="d">${s.voices.length ? esc(s.voices.join(', ')) : 'Пока никого. Подпишите спикера во встрече, и голос запомнится.'}</span>
      ${s.voices.length ? '<button class="btn" id="s-forget">Забыть всех</button>' : ''}</div>` : ''}
    <div class="opt"><span>Папка с записями</span><span class="d">${esc(s.output_dir)}</span><button class="btn" id="s-folder">Открыть</button></div>
    <h2>О приложении</h2><div class="about">${MARK}<div><b>Itogo</b> · Версия ${esc(s.version)}
      <div class="d">Запись встреч и голосовой ввод для Windows</div>
      <div class="d">Диктовка · Ctrl+Alt+F9 &nbsp; Отмена · Ctrl+Alt+F10</div></div></div></div>`;
  $('sheet').scrollTop = keep;
  $('back').onclick = home;
  nextQuotaUpdate = 0; refreshQuotas();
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
  $('sheet').querySelectorAll('[data-k]').forEach(el => el.onchange = async () => {
    const v = el.type === 'checkbox' ? el.checked : el.type === 'number' ? parseInt(el.value, 10) : el.value;
    try { await api('settings', { [el.dataset.k]: v }); toast('Сохранено'); } catch (e) { fail(e); openSettings(); }
  });
}
$('gear').onclick = () => $('gear').getAttribute('aria-pressed') === 'true' ? home() : openSettings();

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
  try { dict = await api('dictionary', null, 'GET'); } catch (e) { fail(e); return; }
  if (mine !== ask) return;
  stopPlayback();
  selected = null; renderEntries();
  setPressedView('dict-btn');
  document.body.classList.add('reading'); $('sheet').onscroll = null;
  const how = localStorage.getItem('dict-how') !== 'hidden';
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
    <div class="grid" id="dict-grid"></div>
    <p class="note">Слова уходят в Deepgram и Groq вместе со звуком: так они работают как подсказка. Сам словарь хранится только на этом компьютере.</p></div>`;
  $('back').onclick = home;
  $('dict-q').oninput = renderDict;
  $('dict-add').onclick = () => editTerm(null);
  $('dict-import').onclick = () => { $('vimport-err').hidden = true; $('vimport-text').value = ''; $('vimport').showModal(); };
  if ($('dict-how-x')) $('dict-how-x').onclick = () => { localStorage.setItem('dict-how', 'hidden'); openDictionary(); };
  renderDict();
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
  } else blank('Запишите первую встречу', 'Начните созвон, и программа сама предложит запись. Или нажмите «Записать встречу».');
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
    const typing = ['ppl', 'series', 'project-form'].some(id => $(id)?.contains(document.activeElement));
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
