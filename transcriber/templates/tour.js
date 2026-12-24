
/* ---------- знакомство ---------- */
const Tour = (() => {
  const box = $('tour'), track = $('track'), slides = [...track.children], rail = $('rail');
  let at = -1;
  rail.innerHTML = slides.map((s, i) => `<button type="button" data-i="${i}" style="${s.getAttribute('style')}"><i></i><span>${s.getAttribute('aria-label')}</span></button>`).join('');
  const steps = [...rail.children];
  const middle = (s) => s.offsetLeft - (track.clientWidth - s.offsetWidth) / 2;
  function mark(i) {
    if (i === at) return;
    at = i;
    slides.forEach((s, n) => { s.classList.toggle('on', n === i); s.querySelector('.say-it').inert = n !== i; });
    steps.forEach((b, n) => { b.className = n < i ? 'past' : ''; n === i ? b.setAttribute('aria-current', 'step') : b.removeAttribute('aria-current'); });
    $('tour-prev').disabled = i === 0;
    $('tour-next').textContent = i === slides.length - 1 ? 'Готово' : 'Дальше';
  }
  let aim = -1, aimTimer;                          // пока едем к слайду, промежуточные не включаем
  function go(i, jump) {
    i = Math.max(0, Math.min(slides.length - 1, i));
    aim = i; mark(i);
    clearTimeout(aimTimer); aimTimer = setTimeout(() => { aim = -1; track.onscroll(); }, 700);
    track.scrollTo({ left: middle(slides[i]), behavior: jump || calm.matches ? 'instant' : 'smooth' });
  }
  track.onscroll = () => {
    if (aim >= 0) return;
    const gaps = slides.map(s => Math.abs(middle(s) - track.scrollLeft));
    mark(gaps.indexOf(Math.min(...gaps)));
  };
  addEventListener('resize', () => { if (box.open) go(at, true); });
  slides.forEach((s, i) => s.onclick = () => { if (i !== at) go(i); });
  steps.forEach((b, i) => b.onclick = () => go(i));
  $('tour-prev').onclick = () => go(at - 1);
  $('tour-next').onclick = () => at === slides.length - 1 ? box.close() : go(at + 1);
  $('tour-again').onclick = () => { const s = slides[at]; s.classList.remove('on'); void s.offsetWidth; s.classList.add('on'); };
  $('tour-x').onclick = () => box.close();
  box.onkeydown = (e) => {
    const step = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
    if (step) { e.preventDefault(); go(at + step); }
  };
  const PLACES = {
    record: () => settingsAt('record'), translate: () => settingsAt('translate'), dictation: () => settingsAt('dictation'),
    last: () => entries.length ? openEntry(entries[0].rel) : home(), brief: () => openBrief(), ask: () => { document.body.classList.remove('reading'); $('search').focus(); },
  };
  box.querySelectorAll('[data-go]').forEach(b => b.onclick = () => { box.close(); PLACES[b.dataset.go](); });
  return {
    async open() {
      if (box.open) return;
      box.querySelector('[data-go=last]').hidden = !entries.length;
      box.showModal(); at = -1; go(0, true); $('tour-next').focus({ preventScroll: true });
      const s = await api('settings', null, 'GET').catch(() => null);
      if (!s) return;
      $('tour-keys').innerHTML = s.hotkey_label.split('+').map(k => `<kbd>${esc(k.trim())}</kbd>`).join('');
      box.querySelector('[data-hotkey-name]').textContent = s.hotkey_label;
      saw('tour');
    },
  };
})();
$('tour-btn').onclick = () => Tour.open();
// один раз после обновления: когда заставка ушла, программа ничем не занята, а человек ещё ничего не начал
if ('tour' in document.body.dataset) (async () => {
  let touched = false;
  // клик по самой заставке — ещё не дело, а мимо неё, когда она тает, — уже да
  const touch = (e) => { if (e.type === 'keydown' ? !document.querySelector('.intro') : !e.target.closest?.('.intro')) touched = true; };
  addEventListener('pointerdown', touch, true); addEventListener('keydown', touch, true);
  while (document.querySelector('.intro')) await wait(300);
  await wait(900);
  const s = await api('settings', null, 'GET').catch(() => null);
  const now = await api('state?full=false', null, 'GET').catch(() => null);      // последним: запись могла начаться только что
  removeEventListener('pointerdown', touch, true); removeEventListener('keydown', touch, true);
  if (!s || !now || touched || document.querySelector('dialog[open]')) return;
  const ready = s.privacy_mode || s.keys.deepgram_api_key.set || s.keys.groq_api_key.set;      // сначала ключи
  if (ready && now.recorder?.state === 'idle' && (now.dictation?.phase ?? 'idle') === 'idle') Tour.open();
})();
