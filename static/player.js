(() => {
  const shell = document.getElementById('player');
  if (!shell) return;
  const questions = [...shell.querySelectorAll('.journey-question')];
  if (!questions.length) return;
  const navigation = document.getElementById('step-navigation');
  const next = document.getElementById('next-step'), previous = document.getElementById('previous-step');
  const finishActions = shell.querySelector('.player-finish-actions'), review = document.getElementById('player-review');
  const motion = document.getElementById('player-motion'), large = document.getElementById('player-large');
  const focusMode = document.getElementById('player-focus');
  const systemMotion = window.matchMedia('(prefers-reduced-motion: reduce)');
  let current = 0, reviewing = false, preferences = {};
  try { preferences = JSON.parse(localStorage.getItem('orbita-player-settings') || '{}') || {}; } catch (_) {}
  motion.checked = systemMotion.matches || preferences.motionOff === true;
  motion.disabled = systemMotion.matches;
  large.checked = preferences.largeType === true;
  focusMode.checked = preferences.focus === true;
  function settings(save = false) {
    shell.classList.toggle('motion-off', motion.checked || systemMotion.matches);
    shell.classList.toggle('large-type', large.checked);
    document.body.classList.toggle('player-focus-mode', focusMode.checked);
    motion.title = systemMotion.matches ? 'Анимация отключена в настройках устройства' : '';
    if (motion.checked || systemMotion.matches) window.OrbitaWidgets.stopMotion();
    if (save) {
      preferences = {motionOff: systemMotion.matches ? preferences.motionOff === true : motion.checked, largeType: large.checked, focus: focusMode.checked};
      try { localStorage.setItem('orbita-player-settings', JSON.stringify(preferences)); } catch (_) {}
    }
  }
  [motion, large, focusMode].forEach(control => control.addEventListener('change', () => settings(true)));
  systemMotion.addEventListener('change', () => { motion.checked = systemMotion.matches || preferences.motionOff === true; motion.disabled = systemMotion.matches; settings(); });
  settings(); shell.querySelector('.player-settings').hidden = false;
  shell.querySelector('.player-progress').hidden = false;
  shell.querySelector('.player-navigation').hidden = false;
  shell.querySelectorAll('.demo-check').forEach(button => button.hidden = false);
  const form = shell.querySelector('form');
  const token = form.querySelector('[name=csrfmiddlewaretoken]').value;
  function answer(question) {
    const checked = question.querySelector('input[type=radio]:checked');
    if (question.querySelector('input[type=radio]')) return checked?.value || '';
    return question.querySelector('textarea, input:not([type=hidden]), select')?.value.trim() || '';
  }
  const buttons = questions.map((question, index) => {
    const button = document.createElement('button'); button.type = 'button'; button.textContent = String(index + 1); button.addEventListener('click', () => show(index)); navigation.append(button); return button;
  });
  function updateProgress() {
    const count = questions.filter(question => answer(question)).length;
    document.getElementById('answered-label').textContent = `Ответов: ${count} из ${questions.length}`;
    document.getElementById('progress-fill').style.width = `${count / questions.length * 100}%`;
    buttons.forEach((button, index) => {
      const filled = Boolean(answer(questions[index])); button.classList.toggle('is-answered', filled);
      button.setAttribute('aria-label', `Задание ${index + 1}${filled ? ', ответ выбран' : ', пока без ответа'}`);
    });
  }
  let readingSequence = 0;
  function stopReading() {
    readingSequence++;
    if ('speechSynthesis' in window) speechSynthesis.cancel();
    const reader = document.getElementById('read-task'); reader.setAttribute('aria-pressed', 'false');
    reader.querySelector('.read-label').textContent = 'Прочитать задание';
  }
  function rememberStep(value) {
    if (form.id === 'work-form') try { sessionStorage.setItem('orbita-step:' + location.pathname, String(value)); } catch (_) {}
  }
  function show(index, focus = true) {
    stopReading(); current = index; reviewing = false; rememberStep(index);
    questions.forEach((question, position) => question.hidden = position !== index);
    review.hidden = true; finishActions.hidden = true; shell.querySelector('.player-navigation').hidden = false;
    buttons.forEach((button, position) => { if (position === index) button.setAttribute('aria-current', 'step'); else button.removeAttribute('aria-current'); });
    document.getElementById('step-label').textContent = `Шаг ${index + 1} из ${questions.length}`;
    previous.disabled = index === 0; next.textContent = index === questions.length - 1 ? 'Закончить маршрут' : 'Дальше';
    if (focus) questions[index].querySelector('h2').focus({preventScroll: false});
    window.OrbitaWidgets.animate(questions[index], [{opacity: .2, transform: 'translateY(12px)'}, {opacity: 1, transform: 'translateY(0)'}], {duration: 380, easing: 'ease-out'});
    updateProgress();
  }
  function showReview() {
    stopReading(); reviewing = true; rememberStep('review'); questions.forEach(question => question.hidden = true); review.hidden = false; finishActions.hidden = false; shell.querySelector('.player-navigation').hidden = true;
    const count = questions.filter(question => answer(question)).length;
    document.getElementById('review-summary').textContent = `Есть ответы на ${count} из ${questions.length} заданий.${count < questions.length ? ' Можно вернуться к пропущенным или закончить так.' : ' Можно вернуться к любому шагу.'}`;
    const links = document.getElementById('review-links'); links.replaceChildren();
    questions.forEach((question, index) => {
      const button = document.createElement('button'); button.type = 'button'; button.className = 'review-step';
      const number = document.createElement('span'); number.className = 'review-number'; number.textContent = String(index + 1).padStart(2, '0');
      const title = document.createElement('span'); title.className = 'review-title'; title.textContent = question.querySelector('h2').textContent;
      const status = document.createElement('span'); status.className = 'review-state'; status.textContent = answer(question) ? 'Ответ есть' : 'Нет ответа';
      button.dataset.answered = String(Boolean(answer(question))); button.append(number, title, status); button.addEventListener('click', () => show(index)); links.append(button);
    });
    const previewFinish = document.getElementById('finish-preview'); if (previewFinish) previewFinish.hidden = false;
    review.querySelector('h2').tabIndex = -1; review.querySelector('h2').focus();
  }
  previous.addEventListener('click', () => show(Math.max(0, current - 1)));
  next.addEventListener('click', () => current < questions.length - 1 ? show(current + 1) : showReview());
  document.getElementById('back-to-steps').addEventListener('click', () => show(current));
  form.addEventListener('submit', event => {
    // Implicit Enter submission must also pass through the final review screen.
    if (form.id === 'preview-form' || (!reviewing && form.dataset.expiring !== 'true')) {
      event.preventDefault(); showReview();
    }
  }, true);
  document.getElementById('finish-preview')?.addEventListener('click', () => { document.getElementById('review-summary').textContent = 'Просмотр завершён. В настоящей работе ответы отправятся учителю. Здесь можно попробовать шаги ещё раз.'; });
  form.addEventListener('input', updateProgress);
  form.addEventListener('invalid', event => {
    const panel = event.target.closest('.journey-question'); if (panel) show(questions.indexOf(panel));
  }, true);
  questions.forEach(question => {
    question.querySelector('.demo-check')?.addEventListener('click', async event => {
      const button = event.currentTarget, feedback = question.querySelector('.demo-feedback');
      if (!answer(question)) { feedback.textContent = 'Сначала выбери или запиши ответ.'; return; }
      button.disabled = true;
      try {
        const response = await fetch(shell.dataset.demoUrl, {method: 'POST', credentials: 'same-origin', headers: {'Content-Type': 'application/json', 'X-CSRFToken': token}, body: JSON.stringify({id: question.dataset.demoId, answer: answer(question)})});
        const data = await response.json(); if (!response.ok) throw new Error(data.error || 'Не удалось проверить ответ.');
        feedback.textContent = data.message; feedback.dataset.correct = String(data.correct);
        if (data.correct) window.OrbitaWidgets.animate(feedback, [{opacity: .3, transform: 'translateY(5px)'}, {opacity: 1, transform: 'translateY(0)'}], {duration: 350});
      } catch (error) { feedback.textContent = error.message || 'Проверь подключение и попробуй ещё раз.'; }
      finally { button.disabled = false; }
    });
  });
  const readButton = document.getElementById('read-task');
  if ('speechSynthesis' in window && 'SpeechSynthesisUtterance' in window) {
    readButton.hidden = false;
    readButton.addEventListener('click', () => {
      if (speechSynthesis.speaking) { stopReading(); return; }
      stopReading();
      const sequence = readingSequence;
      const question = questions[current];
      const choices = [...question.querySelectorAll('.journey-answer label, .order-list li > span')].map(label => label.textContent.trim());
      const text = reviewing ? document.getElementById('review-summary').textContent : question.querySelector('h2').textContent
        + (choices.length ? '. Варианты: ' + choices.join('. ') : '');
      const utterance = new SpeechSynthesisUtterance(text); utterance.lang = 'ru-RU'; utterance.rate = .85;
      const voices = speechSynthesis.getVoices().filter(voice => /^ru([-_]|$)/i.test(voice.lang));
      utterance.voice = voices.find(voice => voice.localService) || voices[0] || null;
      utterance.onend = () => { if (sequence === readingSequence) stopReading(); };
      utterance.onerror = event => {
        if (sequence !== readingSequence) return;
        stopReading();
        if (!['canceled', 'interrupted'].includes(event.error)) readButton.querySelector('.read-label').textContent = 'Озвучивание недоступно';
      };
      readButton.setAttribute('aria-pressed', 'true'); readButton.querySelector('.read-label').textContent = 'Остановить чтение';
      speechSynthesis.speak(utterance);
    });
    window.addEventListener('pagehide', stopReading);
  }
  const firstError = questions.findIndex(question => question.querySelector('.form-errors')?.textContent.trim());
  let previousStep;
  if (form.id === 'work-form') try { previousStep = sessionStorage.getItem('orbita-step:' + location.pathname); } catch (_) {}
  const step = Number(previousStep);
  if (firstError >= 0) show(firstError, false);
  else if (previousStep === 'review') showReview();
  else {
    const unanswered = questions.findIndex(question => !answer(question));
    show(previousStep !== null && previousStep !== undefined && Number.isInteger(step) && step >= 0 && step < questions.length
      ? step : unanswered >= 0 ? unanswered : 0, false);
  }
})();
