const addQuestion = document.getElementById('add-question');
function configureQuestion(fieldset) {
  const kind = fieldset.querySelector('select[name$="-kind"]');
  if (!kind) return;
  function update() {
    fieldset.querySelector('[name$="-options"]').closest('.auth-field').hidden = kind.value !== 'choice';
    fieldset.querySelector('[name$="-correct_answer"]').closest('.auth-field').hidden = kind.value === 'text';
  }
  kind.addEventListener('change', update);
  update();
}
document.querySelectorAll('.question-editor').forEach(configureQuestion);
if (addQuestion) {
  addQuestion.hidden = false;
  const total = document.getElementById('id_questions-TOTAL_FORMS');
  addQuestion.addEventListener('click', () => {
    const index = Number(total.value);
    if (index >= 100) return;
    const template = document.getElementById('question-template').innerHTML.replaceAll('__prefix__', String(index));
    document.getElementById('question-list').insertAdjacentHTML('beforeend', template);
    total.value = index + 1;
    addQuestion.disabled = index + 1 >= 100;
    configureQuestion(document.getElementById(`id_questions-${index}-prompt`).closest('fieldset'));
    document.getElementById(`id_questions-${index}-prompt`).focus();
  });
}

const copyInvite = document.getElementById('copy-invite');
if (copyInvite) {
  copyInvite.hidden = false;
  copyInvite.addEventListener('click', async () => {
    const input = document.getElementById('join-url');
    try {
      await navigator.clipboard.writeText(input.value);
      document.getElementById('copy-status').textContent = 'Ссылка скопирована';
    } catch (_) {
      input.focus(); input.select();
      document.getElementById('copy-status').textContent = 'Скопируйте выделенную ссылку';
    }
  });
}

const workForm = document.getElementById('work-form');
if (workForm) {
  const status = document.getElementById('save-status');
  const timer = document.getElementById('work-timer');
  const saveButton = document.getElementById('save-answers');
  let deadline = Date.parse(timer.dataset.deadline);
  let pending = Promise.resolve(), inputTimer, submitting = false, expiring = false;
  let revision = 0;
  function showStatus(text, error = false) {
    status.textContent = text; status.dataset.error = String(error);
  }
  function save() {
    pending = pending.then(async () => {
      if (submitting || expiring) return;
      const savedRevision = revision;
      showStatus('Сохранение…');
      try {
        const response = await fetch(workForm.dataset.saveUrl, {
          method: 'POST', body: new FormData(workForm), credentials: 'same-origin',
          headers: {'X-CSRFToken': workForm.querySelector('[name=csrfmiddlewaretoken]').value}
        });
        if (response.status === 409) { location.reload(); return; }
        if (!response.ok) throw new Error('save failed');
        const result = await response.json();
        deadline = Date.parse(result.deadline);
        showStatus(savedRevision === revision ? 'Все ответы сохранены' : 'Есть несохранённые изменения');
      } catch (_) {
        showStatus('Не удалось сохранить. Проверьте связь и нажмите «Сохранить ответы».', true);
      }
    });
    return pending;
  }
  saveButton.hidden = false;
  saveButton.addEventListener('click', save);
  workForm.addEventListener('input', () => {
    revision++;
    showStatus('Есть несохранённые изменения');
    clearTimeout(inputTimer); inputTimer = setTimeout(save, 700);
  });
  workForm.addEventListener('submit', () => { submitting = true; });
  setInterval(save, 15000);
  window.addEventListener('online', save);
  save();
  function tick() {
    const remaining = Math.max(0, Math.ceil((deadline - Date.now()) / 1000));
    timer.textContent = `${Math.floor(remaining / 60)}:${String(remaining % 60).padStart(2, '0')}`;
    if (remaining === 0 && !submitting && !expiring) {
      expiring = true;
      showStatus('Время вышло. Отправляем сохранённые ответы…');
      workForm.requestSubmit();
    }
  }
  tick(); setInterval(tick, 1000);
}
