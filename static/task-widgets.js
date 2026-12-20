(() => {
  const reduced = window.matchMedia('(prefers-reduced-motion: reduce)');
  const active = new Set();
  const noMotion = () => reduced.matches || Boolean(document.getElementById('player-motion')?.checked);
  function animate(element, frames, options) {
    if (noMotion() || !element.animate) return;
    const animation = element.animate(frames, options);
    active.add(animation);
    animation.finished.catch(() => {}).finally(() => active.delete(animation));
  }
  function stopMotion() { active.forEach(animation => animation.cancel()); }
  reduced.addEventListener('change', event => { if (event.matches) stopMotion(); });
  function initScene(scene) {
    if (scene.dataset.ready) return;
    scene.dataset.ready = 'true';
    const objects = [...scene.querySelectorAll('.scene-object')];
    const replay = scene.querySelector('.scene-replay');
    const counter = scene.querySelector('.scene-counter');
    let playSequence = 0;
    objects.forEach(object => {
      object.disabled = false;
      object.addEventListener('click', () => {
        const selected = object.getAttribute('aria-pressed') !== 'true';
        object.setAttribute('aria-pressed', String(selected));
        const count = objects.filter(item => item.getAttribute('aria-pressed') === 'true').length;
        if (counter) counter.textContent = count ? `Отмечено предметов: ${count}` : 'Можно начать считать заново';
        animate(object, [{transform: 'scale(1)'}, {transform: 'scale(1.13)'}, {transform: 'scale(1)'}], {duration: 260});
      });
    });
    if (replay) {
      replay.hidden = false;
      replay.addEventListener('click', () => {
        const sequence = ++playSequence;
        objects.forEach(object => object.setAttribute('aria-pressed', 'false'));
        scene.classList.remove('scene-played');
        if (counter) counter.textContent = '';
        // Reset the layout, then animate actual objects between their positions.
        requestAnimationFrame(() => {
          if (sequence !== playSequence) return;
          const positions = objects.map(object => object.getBoundingClientRect());
          scene.classList.add('scene-played');
          if (scene.dataset.kind === 'addition') {
            objects.forEach((object, index) => {
              const next = object.getBoundingClientRect();
              animate(object, [{transform: `translate(${positions[index].left - next.left}px, ${positions[index].top - next.top}px)`}, {transform: 'translate(0,0)'}], {duration: 650, easing: 'cubic-bezier(.2,.7,.2,1)'});
            });
          } else if (scene.dataset.kind === 'takeaway') {
            objects.filter(object => object.classList.contains('can-remove')).forEach((object, index) => {
              animate(object, [{opacity: 1, transform: 'translateY(0)'}, {opacity: .18, transform: 'translateY(7px)'}], {duration: 500, delay: index * 75, fill: 'backwards'});
            });
          } else {
            objects.forEach((object, index) => animate(object,
              [{opacity: .25, transform: 'translateY(6px)'}, {opacity: 1, transform: 'translateY(0)'}],
              {duration: 350, delay: Math.min(index * 70, 800), fill: 'backwards'}));
          }
          replay.textContent = '↻ Повторить показ';
        });
      });
    }
  }
  function createScene(data) {
    const scene = document.createElement('div');
    scene.className = 'visual-scene';
    scene.dataset.kind = data.kind;
    scene.dataset.symbol = data.symbol;
    const caption = document.createElement('div'); caption.className = 'scene-caption';
    const label = document.createElement('span'); label.textContent = 'Посмотри, как устроено задание';
    const replay = document.createElement('button'); replay.type = 'button'; replay.className = 'scene-replay'; replay.textContent = '▶ Показать';
    caption.append(label, replay); scene.append(caption);
    const groups = document.createElement('div'); groups.className = 'scene-groups';
    const counts = data.kind === 'addition' || data.kind === 'compare' ? [data.left, data.right] : [data.left];
    counts.forEach((count, groupIndex) => {
      if (groupIndex) { const operator = document.createElement('span'); operator.className = 'scene-operator'; operator.textContent = data.kind === 'addition' ? '+' : '↔'; operator.setAttribute('aria-hidden', 'true'); groups.append(operator); }
      const group = document.createElement('div'); group.className = 'scene-group';
      const groupLabel = document.createElement('span'); groupLabel.className = 'group-label'; groupLabel.textContent = groupIndex ? 'Вторая группа' : 'Первая группа';
      const tokens = document.createElement('div'); tokens.className = 'scene-objects';
      for (let index = 0; index < Math.min(12, Math.max(0, Number(count) || 0)); index++) {
        const object = document.createElement('button'); object.type = 'button'; object.className = 'scene-object';
        object.setAttribute('aria-label', `Предмет ${index + 1} в группе ${groupIndex + 1}`); object.setAttribute('aria-pressed', 'false');
        if (data.kind === 'takeaway' && index >= data.left - data.right) object.classList.add('can-remove');
        const shape = document.createElement('span'); shape.className = 'object-shape'; shape.setAttribute('aria-hidden', 'true'); object.append(shape); tokens.append(object);
      }
      group.append(groupLabel, tokens); groups.append(group);
    });
    const counter = document.createElement('span'); counter.className = 'scene-counter'; counter.setAttribute('role', 'status');
    scene.append(groups, counter); initScene(scene); return scene;
  }
  function initOrder(textarea) {
    if (textarea.dataset.enhanced) return;
    let options;
    try { options = JSON.parse(textarea.dataset.orderOptions); } catch (_) { return; }
    if (!Array.isArray(options) || options.length < 2) return;
    const initial = textarea.value.split('\n').map(value => value.trim()).filter(Boolean);
    if (initial.length === options.length && initial.every(value => options.includes(value)) && new Set(initial).size === options.length) options = initial;
    textarea.dataset.enhanced = 'true';
    const container = document.createElement('div'); container.className = 'order-control';
    const info = document.createElement('p'); info.className = 'order-help'; info.textContent = 'Меняй порядок стрелками. Когда готово, подтверди его.';
    const list = document.createElement('ol'); list.className = 'order-list';
    const status = document.createElement('p'); status.className = 'help'; status.setAttribute('role', 'status');
    const confirm = document.createElement('button'); confirm.type = 'button'; confirm.className = 'secondary order-confirm'; confirm.textContent = 'Подтвердить порядок';
    function sync() { textarea.value = options.join('\n'); textarea.dispatchEvent(new Event('input', {bubbles: true})); status.textContent = 'Порядок выбран. Можно изменить его ещё раз.'; }
    function draw(focusIndex = null, direction = null) {
      list.replaceChildren();
      options.forEach((value, index) => {
        const row = document.createElement('li');
        const text = document.createElement('span'); text.textContent = value; row.append(text);
        [-1, 1].forEach(delta => {
          const button = document.createElement('button'); button.type = 'button'; button.className = 'order-move'; button.textContent = delta === -1 ? '↑' : '↓';
          button.disabled = index + delta < 0 || index + delta >= options.length;
          button.setAttribute('aria-label', `${delta === -1 ? 'Выше' : 'Ниже'}: ${value}`);
          button.addEventListener('click', () => {
            [options[index], options[index + delta]] = [options[index + delta], options[index]];
            sync(); draw(index + delta, delta);
          }); row.append(button);
        });
        list.append(row);
        if (focusIndex === index) {
          const buttons = row.querySelectorAll('button');
          const preferred = buttons[direction === -1 ? 0 : 1];
          const target = preferred.disabled ? [...buttons].find(button => !button.disabled) : preferred;
          target?.focus({preventScroll: true});
          animate(row, [{transform: `translateY(${direction * -12}px)`, opacity: .6}, {transform: 'translateY(0)', opacity: 1}], {duration: 280});
        }
      });
    }
    confirm.addEventListener('click', sync); draw();
    container.append(info, list, confirm, status); textarea.insertAdjacentElement('afterend', container); textarea.hidden = true;
  }
  document.querySelectorAll('.visual-scene').forEach(initScene);
  document.querySelectorAll('textarea[data-order-options]').forEach(initOrder);
  window.OrbitaWidgets = {createScene, initScene, initOrder, animate, noMotion, stopMotion};
})();
