document.querySelectorAll('[data-submit]').forEach(el => {
  el.onchange = () => { if (el.value) el.form.requestSubmit(); };
});
document.querySelector('[data-import]')?.addEventListener('change', e => {
  const f = e.target.form;
  location.href = '/import?doctor=' + e.target.value + '&since=' + f.elements.since.value + '&until=' + f.elements.until.value;
});
document.querySelectorAll('.picker input[type=date]').forEach(el => {
  el.onclick = () => { if (el.showPicker) el.showPicker(); };
});
document.querySelectorAll('[data-href]').forEach(el => {
  el.onclick = e => {
    if (!e.target.closest('a') && !getSelection().toString()) location.href = el.dataset.href;
  };
});
document.querySelectorAll('[data-confirm]').forEach(el => {
  el.addEventListener(el.tagName === 'FORM' ? 'submit' : 'click', e => {
    if (!confirm(el.dataset.confirm)) e.preventDefault();
  });
});
document.querySelectorAll('[data-close]').forEach(el => el.onclick = () => el.parentElement.remove());
document.addEventListener('click', e => {
  if (!e.target.closest('.filter')) document.querySelector('.filter[open]')?.removeAttribute('open');
});
document.querySelector('input[type=search]')?.addEventListener('search', e => {
  if (!e.target.value) e.target.form.requestSubmit();
});
const form = document.getElementById('booking');
if (form) {
  const list = document.getElementById('times');
  const submit = form.querySelector('button[type=submit]');
  let sequence = 0;
  async function refresh(selected) {
    const id = ++sequence;
    const params = new URLSearchParams();
    for (const key of ['doctor','patient','service','key','date']) {
      if (form.elements[key]) params.set(key, form.elements[key].value);
    }
    submit.disabled = true;
    list.textContent = 'Проверяем время…';
    try {
      const result = await fetch('/slots?' + params);
      if (!result.ok) throw new Error();
      const slots = await result.json();
      if (id !== sequence) return;
      list.textContent = slots.length ? '' : 'Нет свободного времени. Проверьте рабочие интервалы или выберите другую дату.';
      for (const t of slots) {
        const label = document.createElement('label');
        const radio = document.createElement('input');
        Object.assign(radio, {type:'radio', name:'start', value:t, required:true, checked:t===selected});
        const text = document.createElement('span');
        text.textContent = t;
        label.append(radio, text);
        list.append(label);
      }
      submit.disabled = !slots.length;
    } catch {
      if (id === sequence) list.textContent = 'Не удалось проверить время. Проверьте дату и повторите выбор.';
    }
  }
  form.querySelectorAll('select,input[type=date]').forEach(el => {
    el.onchange = () => refresh(form.elements.start?.value);
  });
  form.querySelectorAll('[data-offer]').forEach(button => {
    button.onclick = () => {
      form.elements.date.value = button.dataset.offer;
      refresh(button.dataset.time);
      list.scrollIntoView({block:'nearest'});
    };
  });
}
