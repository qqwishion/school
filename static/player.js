(() => {
  const shell = document.getElementById('player');
  if (!shell) return;
  const questions = [...shell.querySelectorAll('.journey-question')];
  if (!questions.length) return;
  const navigation = document.getElementById('step-navigation');
  const next = document.getElementById('next-step'), previous = document.getElementById('previous-step');
  const finishActions = shell.querySelector('.player-finish-actions'), review = document.getElementById('player-review');
  const motion = document.getElementById('player-motion'), large = document.getElementById('player-large');
  const systemMotion = window.matchMedia('(prefers-reduced-motion: reduce)');
  let current = 0, reviewing = false;
  motion.checked = systemMotion.matches;
  function settings() {
    shell.classList.toggle('motion-off', motion.checked || systemMotion.matches);
    shell.classList.toggle('large-type', large.checked);
    if (motion.checked || systemMotion.matches) window.OrbitaWidgets.stopMotion();
  }
  motion.addEventListener('change', settings); large.addEventListener('change', settings); systemMotion.addEventListener('change', settings); settings();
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
  function stopReading() { if ('speechSynthesis' in window) speechSynthesis.cancel(); }
  function show(index, focus = true) {
    stopReading(); current = index; reviewing = false;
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
    stopReading(); reviewing = true; questions.forEach(question => question.hidden = true); review.hidden = false; finishActions.hidden = false; shell.querySelector('.player-navigation').hidden = true;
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
      stopReading();
      const text = reviewing ? document.getElementById('review-summary').textContent : questions[current].querySelector('h2').textContent;
      const utterance = new SpeechSynthesisUtterance(text); utterance.lang = 'ru-RU'; utterance.rate = .85;
      utterance.onerror = () => { readButton.textContent = 'Озвучивание недоступно'; };
      speechSynthesis.speak(utterance);
    });
    window.addEventListener('pagehide', stopReading);
  }
  const firstError = questions.findIndex(question => question.querySelector('.form-errors')?.textContent.trim());
  show(firstError >= 0 ? firstError : 0, false);
})();
