// Shows another language on the proof sheet. The page is complete without this.
const words = JSON.parse(document.getElementById('words').textContent);
const at = (id) => document.getElementById(id);
const picker = document.querySelector('.picker');
picker.hidden = false;

function show(name) {
  const w = words[name];
  at('language').textContent = w.language;
  for (const side of ['broken', 'right']) {
    at(side).src = w[side].picture;
    at(side).alt = w[side].alt;
  }
  at('broken').parentElement.classList.toggle('blank', w.blank);
  at('sheet').style.cssText = w.style;
  at('says').textContent = w.says;
  at('typed').textContent = `"${w.text}"`;
  at('typed').lang = w.lang;
  at('typed').className = `w-${name}`;
  at('passes').textContent = w.test;
  at('passes').className = w.test === 'passes' ? '' : 'fails';
  at('why').textContent = w.why;
  for (const b of picker.children) b.setAttribute('aria-pressed', String(b.value === name));
}
picker.addEventListener('click', (e) => {
  const button = e.target.closest('button');
  if (button) show(button.value);
});
