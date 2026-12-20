const toggle = document.querySelector('.mobile-filter');
toggle?.addEventListener('click', () => {
  const open = toggle.getAttribute('aria-expanded') !== 'true';
  toggle.setAttribute('aria-expanded', String(open));
  document.getElementById('filter-fields').classList.toggle('is-open', open);
});

const themeButton = document.querySelector('.theme-toggle');
const systemTheme = window.matchMedia('(prefers-color-scheme: dark)');
let themeTimer;
function syncThemeButton() {
  const dark = document.documentElement.dataset.theme === 'dark';
  themeButton?.setAttribute('aria-pressed', String(dark));
  themeButton?.setAttribute('aria-label', dark ? 'Включить светлую тему' : 'Включить тёмную тему');
  if (themeButton) themeButton.title = dark ? 'Светлая тема' : 'Тёмная тема';
  document.getElementById('theme-color')?.setAttribute('content', dark ? '#12282a' : '#f7faf8');
}
function setTheme(theme, animate = true) {
  if (animate) document.documentElement.classList.add('theme-changing');
  document.documentElement.dataset.theme = theme;
  syncThemeButton();
  clearTimeout(themeTimer);
  themeTimer = setTimeout(() => document.documentElement.classList.remove('theme-changing'), 300);
}
if (themeButton) {
  themeButton.hidden = false;
  syncThemeButton();
  themeButton.addEventListener('click', () => {
    const theme = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
    setTheme(theme);
    try { localStorage.setItem('shag-theme', theme); } catch (_) { /* Current-page toggle still works. */ }
  });
}
systemTheme.addEventListener('change', event => {
  let preference;
  try { preference = localStorage.getItem('shag-theme'); } catch (_) {}
  if (!['light', 'dark'].includes(preference)) setTheme(event.matches ? 'dark' : 'light');
});
window.addEventListener('storage', event => {
  if (event.key === 'shag-theme') setTheme(['light', 'dark'].includes(event.newValue)
    ? event.newValue : (systemTheme.matches ? 'dark' : 'light'));
});

document.querySelector('#id_sort')?.addEventListener('change', (event) => event.target.form.requestSubmit());
document.querySelectorAll('.print-button').forEach(button => button.addEventListener('click', () => window.print()));
document.querySelectorAll('form').forEach(form => form.addEventListener('submit', event => {
  if (event.defaultPrevented) return;
  form.setAttribute('aria-busy', 'true');
  const button = event.submitter || form.querySelector('button[type="submit"]');
  if (button) {
    button.dataset.label = button.textContent;
    button.textContent = 'Подождите…';
    button.disabled = true;
  }
}));

// Animate once when a block enters the viewport. Content never depends on JS to be visible.
const motionPreference = window.matchMedia('(prefers-reduced-motion: reduce)');
const runningAnimations = new Set();
if ('IntersectionObserver' in window && Element.prototype.animate) {
  const observer = new IntersectionObserver(entries => {
    entries.forEach(entry => {
      if (!entry.isIntersecting) return;
      observer.unobserve(entry.target);
      if (motionPreference.matches) return;
      const animation = entry.target.animate([
        {opacity: 0, transform: 'translateY(16px)'},
        {opacity: 1, transform: 'translateY(0)'}
      ], {duration: 580, easing: 'cubic-bezier(.2,.7,.2,1)'});
      runningAnimations.add(animation);
      animation.finished.catch(() => {}).finally(() => runningAnimations.delete(animation));
    });
  }, {threshold: 0.06});
  document.querySelectorAll('.home-copy, .home-art, .subject-tile, .home-tools, .home-media, .library-callout, .dashboard-stats, .works-heading, .work-card, .material-card, .about .content-panel').forEach(el => observer.observe(el));
  motionPreference.addEventListener('change', event => {
    if (event.matches) runningAnimations.forEach(animation => animation.cancel());
  });
}

// Keep native keyboard-accessible file selection, with drop and validation feedback.
document.querySelectorAll('.assessment-editor input[type="file"]').forEach(input => {
  const feedback = document.createElement('span');
  feedback.className = 'file-feedback';
  feedback.id = `${input.id}-feedback`;
  feedback.setAttribute('role', 'status');
  input.insertAdjacentElement('afterend', feedback);
  input.setAttribute('aria-describedby', [input.getAttribute('aria-describedby'), feedback.id].filter(Boolean).join(' '));
  function updateFile() {
    const file = input.files[0];
    input.setCustomValidity('');
    feedback.dataset.error = 'false';
    if (!file) { feedback.textContent = ''; return; }
    const allowed = /\.(pdf|docx|pptx|png|jpe?g)$/i.test(file.name);
    const validSize = file.size > 0 && file.size <= 20 * 1024 * 1024;
    if (!allowed || !validSize) {
      const error = !allowed ? 'Выберите PDF, DOCX, PPTX, PNG или JPEG.' : 'Файл должен быть непустым и не больше 20 МБ.';
      input.setCustomValidity(error);
      feedback.textContent = error;
      feedback.dataset.error = 'true';
    } else {
      feedback.textContent = `${file.name} · ${(file.size / 1024 / 1024).toLocaleString('ru-RU', {maximumFractionDigits: 2})} МБ · загрузится при сохранении`;
    }
  }
  input.addEventListener('change', updateFile);
  input.addEventListener('dragover', event => { event.preventDefault(); input.classList.add('drag-over'); });
  input.addEventListener('dragleave', () => input.classList.remove('drag-over'));
  input.addEventListener('drop', event => {
    event.preventDefault();
    input.classList.remove('drag-over');
    if (event.dataTransfer?.files.length) {
      const transfer = new DataTransfer();
      transfer.items.add(event.dataTransfer.files[0]);
      input.files = transfer.files;
      input.dispatchEvent(new Event('change', {bubbles: true}));
    }
  });
});
window.addEventListener('pageshow', () => document.querySelectorAll('form[aria-busy]').forEach(form => {
  form.removeAttribute('aria-busy');
  form.querySelectorAll('button[data-label]').forEach(button => { button.disabled = false; button.textContent = button.dataset.label; });
}));
