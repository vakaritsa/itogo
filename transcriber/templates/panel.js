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
    $('live-what').textContent = (held ? 'Пауза: ' : 'Идёт запись: ') + (r.source_app || (r.kind === 'mic' ? 'микрофон' : 'встреча'));
    $('pause').textContent = held ? 'Продолжить' : 'Пауза';
    $('pause').dataset.act = held ? 'record/resume' : 'record/pause';
    $('live-clock').textContent = clock(r.elapsed || 0);
    $('lv-mic').style.scale = `${r.level_mic || 0} 1`;
    $('lv-sys').style.scale = `${r.level_sys || 0} 1`;
    $('lv-sys-l').hidden = $('lv-sys-b').hidden = r.kind === 'mic';
  }
  $('notice').hidden = !r.device_error;
  if (r.device_error) $('notice').textContent = 'Нет звука: ' + r.device_error;
}
document.querySelectorAll('[data-kind]').forEach(b => b.onclick = async () => {
  try {
    const r = await api('record/start', { kind: b.dataset.kind });
    if (!r.ok) toast('Звук ещё не готов, попробуйте через пару секунд', true);
    tick();
  } catch (e) { fail(e); }
});
$('pause').onclick = () => api($('pause').dataset.act || 'record/pause').then(tick, fail);
$('stop').onclick = () => api('record/stop').then(() => { toast('Запись остановлена, расшифровываю'); tick(); }, fail);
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
  const key = JSON.stringify(items);
  if (key === lastQueue) return;
  lastQueue = key;
  const LABEL = { failed: 'Не получилось расшифровать', waiting: 'Отложено', processing: 'Расшифровываю' };
  $('queue').innerHTML = items.length ? '<div class="day">В работе</div>' + items.map(i => {
    const t = i.name.match(/_(\d\d)-(\d\d)/);
    const info = [i.source_app, t && `${t[1]}:${t[2]}`, clock(i.duration_sec || 0)].filter(Boolean).join(', ');
    const stuck = i.state === 'failed' || i.state === 'waiting';
    return `<div class="job ${i.state === 'failed' ? 'bad' : ''}"><b>${LABEL[i.state] || 'В очереди'}</b>${esc(info)}
      ${stuck ? `<div>${esc(i.error || 'Неизвестная ошибка')}</div><div class="row">
        <button class="btn" data-retry="${esc(i.name)}">Повторить</button>
        <button class="btn" data-drop="${esc(i.name)}">Удалить</button></div>` : ''}</div>`;
  }).join('') : '';
  $('queue').querySelectorAll('[data-retry]').forEach(b => b.onclick = () =>
    api('intake/retry', { name: b.dataset.retry }).then(tick, fail));
  $('queue').querySelectorAll('[data-drop]').forEach(b => b.onclick = () => armed(b, 'Точно удалить?', () =>
    api('intake/delete', { name: b.dataset.drop }).then(() => { toast('Запись в Корзине'); tick(); }, fail)));
}

/* ---------- список встреч ---------- */
let entries = [], selected = null, lastEntries = null;
const nameOf = (e) => e.title || (e.preview ? `«${e.preview}»` : 'Без речи');
function renderEntries() {
  const q = $('search').value.trim().toLowerCase();
  const shown = entries.filter(e => !q ||
    [e.title, e.topic, e.preview, e.source_app, e.date, ...(e.participants || [])].join(' ').toLowerCase().includes(q));
  let day = '';
  $('entries').innerHTML = shown.map(e => {
    const d = dayText(e.date), head = d !== day ? `<div class="day">${d}</div>` : '';
    day = d;
    return `${head}<button class="entry ${e.title ? '' : 'plain'}" data-rel="${esc(e.rel)}" aria-current="${e.rel === selected}">
      <b>${esc(nameOf(e))}</b>${e.topic ? `<small>${esc(e.topic)}</small>` : ''}<small>${esc([e.source_app, e.date.slice(11), durText(e.duration)].filter(Boolean).join(', '))}</small></button>`;
  }).join('') || `<div class="none">${entries.length ? 'Ничего не нашлось' : 'Здесь появятся ваши встречи'}</div>`;
  $('entries').querySelectorAll('.entry').forEach(b => b.onclick = () => openEntry(b.dataset.rel));
}
$('search').oninput = renderEntries;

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
    <div class="scale">${marks}<span style="left:100%">${clock(total)}</span></div></div></div>`;
}

/* ---------- встреча ---------- */
const rawRel = (rel) => rel.replace(/([^/]+)$/, '_raw/$1');
const inline = (t) => esc(t).replace(/\*\*(.+?)\*\*/g, '<b>$1</b>');
let showRaw = false, aiState = { working: [], errors: {} }, ask = 0;

async function openEntry(rel, opts = {}) {
  const fresh = rel !== selected || opts.auto, top = fresh ? 0 : $('sheet').scrollTop;
  if (fresh) showRaw = false;
  if (opts.raw !== undefined) showRaw = opts.raw;
  selected = rel;
  $('gear').setAttribute('aria-pressed', false); $('dict-btn').setAttribute('aria-pressed', false);
  if (!opts.auto) document.body.classList.add('reading');
  renderEntries();
  const mine = ++ask, entry = entries.find(e => e.rel === rel) || {};
  const r = await fetch('/api/transcript?rel=' + encodeURIComponent(showRaw ? rawRel(rel) : rel)).catch(() => null);
  const text = r && r.ok ? await r.text() : null;
  if (mine !== ask) return;                         // уже открыли другую встречу
  if (text === null) { blank('Файл не найден', 'Возможно, его удалили или переименовали в папке.'); return; }
  const { fm, turns, digest } = parseMd(text);
  const people = [...new Set(turns.map(t => t.who))], last = turns[turns.length - 1];
  const total = Math.max(durSec(fm.duration), last ? last.at + 2 : 0, 1);
  const working = aiState.working.includes(rel), err = aiState.errors[rel];
  const sum = showRaw ? [] : digest.filter(d => d.items.length);
  const note = working ? '<div class="say">ИИ приводит текст в порядок и пишет итоги. Обычно до пары минут.</div>'
    : err ? `<div class="say bad">${esc(err)}</div>`
    : fm.ai_todo ? '<div class="say bad">ИИ разобрал не всё: кончился дневной лимит бесплатного Groq. Доделаю сам, как только лимит восстановится.</div>'
    : showRaw ? '<div class="say">Исходный текст, как его услышал распознаватель.</div>' : '';
  const known = Object.values((aiState.auto_named || {})[rel] || {}).join(', ');
  const item = (i) => i.task === undefined ? `<li>${inline(i.text)}</li>`
    : `<li><label><input type="checkbox" data-task="${i.task}" ${i.done ? 'checked' : ''}><span>${inline(i.text)}</span></label></li>`;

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
    ${note}${known ? `<div class="say">Узнал по голосу: ${esc(known)}. Если ошибся, нажмите на имя в ленте.</div>` : ''}<div id="series"></div><div id="ppl"></div>${turns.length ? logHtml(turns, people, total) : ''}
    <div class="cols ${sum.length ? 'two' : ''}">
      ${sum.length ? `<section class="sum">${sum.map(d => `<h2>${esc(d.title)}</h2><ul>${d.items.map(item).join('')}</ul>`).join('')}</section>` : ''}
      <section class="talk"><h2>Разговор</h2>${turns.map(t => `<div class="turn">
        <div class="who" style="--c:${lane(people.indexOf(t.who))}"><i></i>${esc(t.who)} <time>${esc(t.ts)}</time></div><p>${esc(t.text)}</p></div>`).join('')
        || '<p>Речь не распознана: на записи тишина или неразборчивый шум.</p>'}</section></div></div>`;
  $('sheet').onscroll = null;
  if (turns.length) wireLog(turns, total, fresh);
  $('sheet').scrollTop = top;
  if (!showRaw && !working && people.some(p => /^Спикер \d+$/.test(p))) whoSpoke(rel, people, mine);
  if (!showRaw) seriesAsk(rel, mine);

  $('back').onclick = () => document.body.classList.remove('reading');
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
  document.querySelectorAll('[data-task]').forEach(c => c.onchange = () =>
    api('transcript/task', { rel, index: +c.dataset.task, done: c.checked }).catch(e => { c.checked = !c.checked; fail(e); }));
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
  if ($('log')) $('sheet').style.setProperty('--stick', $('log').offsetHeight + 'px');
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

/* ---------- кто говорил ---------- */
const later = new Set();
let player = null;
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
  if ($('log')) $('sheet').style.setProperty('--stick', $('log').offsetHeight + 'px');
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
      if (player) player.pause();
      player = new Audio(`/api/transcript/sample?rel=${encodeURIComponent(rel)}&who=${encodeURIComponent(old)}`);
      player.play().catch(() => toast('Аудио этой встречи уже удалено', true));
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
function wireLog(turns, total, fresh) {
  const sheet = $('sheet'), plot = $('plot'), els = [...document.querySelectorAll('.turn')];
  sheet.style.setProperty('--stick', $('log').offsetHeight + 'px');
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
  selected = null; renderEntries();
  $('gear').setAttribute('aria-pressed', true); $('dict-btn').setAttribute('aria-pressed', false);
  document.body.classList.add('reading'); $('sheet').onscroll = null;
  const control = (k, type, ch) => type === 'switch' ? `<input type="checkbox" role="switch" data-k="${k}" ${s[k] ? 'checked' : ''}>`
    : type === 'number' ? `<input class="field" type="number" min="${k === 'silence_ask_min' ? 0 : 1}" max="240" data-k="${k}" value="${s[k]}">`
    : `<select data-k="${k}">${ch.map(([v, l]) => `<option value="${v}" ${s[k] === v ? 'selected' : ''}>${l}</option>`).join('')}</select>`;
  $('sheet').innerHTML = `<div class="wrap set"><button class="btn back" id="back">К списку</button><h1>Настройки</h1>
    <h2>Ключи</h2>${keyHtml(s.keys, KEYS.filter(k => s.local || k[0] !== 'hf_token'))}
    ${OPTS.filter(o => s.local || !['voice_names', 'privacy_mode'].includes(o[0])).map(([k, type, t, d, ch]) => type ? `<label class="opt"><span>${t}</span><span class="d">${d}</span>${control(k, type, ch)}</label>` : `<h2>${k}</h2>`).join('')}
    ${s.local ? `<div class="opt"><span>Знакомые голоса</span><span class="d">${s.voices.length ? esc(s.voices.join(', ')) : 'Пока никого. Подпишите спикера во встрече, и голос запомнится.'}</span>
      ${s.voices.length ? '<button class="btn" id="s-forget">Забыть всех</button>' : ''}</div>` : ''}
    <div class="opt"><span>Папка с записями</span><span class="d">${esc(s.output_dir)}</span><button class="btn" id="s-folder">Открыть</button></div>
    <h2>О названии</h2><div class="about">${MARK}<p>I <s>need</s> to go. Протокол больше не держит: встреча кончилась, можно идти, итог уже записан.</p>
      <button class="btn" id="s-intro">Показать</button></div></div>`;
  $('sheet').scrollTop = keep;
  $('back').onclick = home;
  $('s-intro').onclick = intro;
  if ($('s-forget')) $('s-forget').onclick = () => armed($('s-forget'), 'Точно?', () => api('voices/forget').then(openSettings, fail));
  $('s-folder').onclick = () => api('open_folder').catch(fail);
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
  selected = null; renderEntries();
  $('gear').setAttribute('aria-pressed', false); $('dict-btn').setAttribute('aria-pressed', true);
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
  $('gear').setAttribute('aria-pressed', false); $('dict-btn').setAttribute('aria-pressed', false);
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
    if (force || key !== lastEntries) { lastEntries = key; entries = list; renderEntries(); }
    if (first) home();
  } catch (e) { /* программа перезапускается — спросим снова */ }
}
async function tick() {
  try {
    const s = await api('state?full=false', null, 'GET'), before = aiState;
    renderStatus(s); renderQueue(s.intake || []);
    aiState = s.ai || { working: [], errors: {} };
    if (s.focus) { const f = await api('focus'); if (f.rel) { await loadEntries(true); openEntry(f.rel); return; } }
    const typing = ['ppl', 'series'].some(id => $(id) && $(id).contains(document.activeElement));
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
