(() => {
  const classroom = document.getElementById('classroom');
  if (!classroom) return;
  const tbody = document.getElementById('room-attempts');
  const status = document.getElementById('room-live-status');
  const refresh = document.getElementById('room-refresh');
  const insights = document.getElementById('question-insights');
  const element = (tag, value = '', className = '') => {
    const node = document.createElement(tag); node.textContent = value; node.className = className; return node;
  };
  let timer, loading = false, nextDelay = 10000;
  function render(data) {
    document.getElementById('room-active').textContent = data.active;
    document.getElementById('room-submitted').textContent = data.submitted;
    document.getElementById('room-pending').textContent = data.pending;
    document.getElementById('room-mean').textContent = data.mean_percent === null ? '—' : data.mean_percent + '%';
    document.getElementById('room-submitted-caption').textContent = data.submitted + ' / ' + data.total + ' сдано';
    const known = new Map([...tbody.querySelectorAll('[data-attempt]')].map(row => [row.dataset.attempt, row]));
    if (data.attempts.length) tbody.querySelector('tr:not([data-attempt])')?.remove();
    data.attempts.forEach(attempt => {
      let row = known.get(attempt.id);
      if (!row) {
        row = element('tr'); row.dataset.attempt = attempt.id;
        const name = element('th'); name.scope = 'row';
        row.append(name, element('td'), element('td'), element('td')); tbody.append(row);
      }
      row.children[0].textContent = attempt.participant;
      const state = row.children[1]; state.replaceChildren(element('span', attempt.status));
      if (!attempt.submitted) state.append(element('span', 'Ответов: ' + attempt.answered + ' из ' + attempt.total, 'answer-progress'));
      row.children[2].textContent = attempt.score === null ? '—' : attempt.score + ' / ' + attempt.max_score + (attempt.needs_review ? ' · предварительно' : '');
      const action = row.children[3];
      if (attempt.review_url) {
        let link = action.querySelector('a');
        if (!link) { link = element('a', 'Проверить →'); action.replaceChildren(link); }
        link.href = attempt.review_url;
      } else {
        action.textContent = attempt.deadline ? 'до ' + new Date(attempt.deadline).toLocaleTimeString('ru-RU', {hour: '2-digit', minute: '2-digit'}) : 'В своём темпе';
      }
      known.delete(attempt.id);
    });
    known.forEach(row => row.remove());
    if (!data.attempts.length && !tbody.children.length) {
      const row = element('tr'), cell = element('td', 'Пока никто не присоединился. Передайте классу код или ссылку.');
      cell.colSpan = 4; row.append(cell); tbody.append(row);
    }
    insights.replaceChildren(...data.questions.map(question => {
      const item = element('article');
      item.append(element('h3', question.number + '. ' + question.title),
        element('p', question.graded ? 'Полный балл: ' + question.full + ' из ' + question.graded : 'Пока нет проверенных ответов'));
      if (question.graded) {
        const bar = element('progress'); bar.max = question.graded; bar.value = question.full;
        bar.setAttribute('aria-label', 'Полный балл за задание ' + question.number); item.append(bar);
      }
      return item;
    }));
    nextDelay = data.is_open ? 10000 : data.pending ? 20000 : null;
  }
  function schedule() { clearTimeout(timer); if (!document.hidden && nextDelay !== null) timer = setTimeout(update, nextDelay); }
  async function update(event) {
    event?.preventDefault();
    if (loading) return;
    loading = true; refresh.setAttribute('aria-busy', 'true');
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 15000);
    try {
      const response = await fetch(classroom.dataset.stateUrl, {credentials: 'same-origin', signal: controller.signal, cache: 'no-store'});
      if (response.redirected || response.status === 403 || response.status === 404) {
        status.textContent = 'Откройте ведомость ещё раз: нужен вход владельца.';
        status.dataset.error = 'true'; nextDelay = null;
        refresh.removeEventListener('click', update);
        return;
      }
      if (!response.ok) throw new Error('state unavailable');
      render(await response.json());
      status.textContent = 'Ведомость обновлена в ' + new Date().toLocaleTimeString('ru-RU', {hour: '2-digit', minute: '2-digit'});
      status.dataset.error = 'false';
    } catch (_) {
      status.textContent = 'Автообновление недоступно. Проверьте связь или обновите страницу.';
      status.dataset.error = 'true'; nextDelay = 30000;
    } finally {
      clearTimeout(timeout); loading = false; refresh.removeAttribute('aria-busy'); schedule();
    }
  }
  render(JSON.parse(document.getElementById('classroom-initial').textContent));
  status.hidden = false; status.textContent = nextDelay === null ? 'Проведение завершено · данные сохранены' : 'Ведомость обновляется автоматически';
  refresh.addEventListener('click', update);
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) { clearTimeout(timer); status.textContent = 'Автообновление приостановлено, пока вкладка скрыта'; }
    else update();
  });
  window.addEventListener('online', () => update());
  schedule();
})();
