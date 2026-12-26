(function () {
  const box = document.querySelector('.rk-pair');
  if (!box) return;
  const products = JSON.parse(box.dataset.products);
  const choices = Array.from(box.querySelectorAll('select'));
  const keys = Array.from(choices[0].options, option => option.value);
  const jump = document.querySelector('.rk-pair-jump');
  const fallback = box.querySelector('input');
  const feedback = box.querySelector('.rk-pair-share [role=status]');
  const modes = document.querySelector('.rk-toggle');
  const valid = ids => ids.length === 2 && ids[0] !== ids[1] && ids.every(id => keys.includes(id));
  const params = new URLSearchParams(location.search);
  const shared = params.getAll('product');
  const requested = params.getAll('mode');
  let fixed = valid(shared) ? shared : null;
  let pair;

  // 글의 탭을 그대로 사용해 순위, 설명, 세부 점수를 함께 맞춘다.
  if (fixed && requested.length === 1) {
    const tab = Array.from(modes.querySelectorAll('button')).find(b => b.dataset.mode === requested[0]);
    if (tab) tab.click();
  }

  function showPrices(items) {
    const same = items[0].price_from === items[1].price_from;
    const groups = same ? [items] : items.map(item => [item]);
    const prices = box.querySelector('.rk-pair-prices');
    prices.replaceChildren();
    for (const group of groups) {
      const line = document.createElement('p');
      for (const item of group) {
        const name = document.createElement('b');
        name.textContent = item.name;
        line.append(name);
      }
      line.append(group[0].price_from);
      prices.append(line);
    }
  }

  function draw() {
    pair = fixed ? fixed.slice() : Array.from(document.querySelectorAll('.rk-card'), card => card.id).slice(0, 2);
    const items = pair.map(id => products[id]);
    const mode = modes.querySelector('[aria-pressed=true]').textContent;
    const names = items.map(item => item.brand).join(' · ');
    jump.textContent = names + ' 비교하기 ↓';
    box.querySelector('.rk-pair-status').textContent = names + ' 비교 · ' + mode;
    choices.forEach((select, i) => {
      select.value = pair[i];
      for (const option of select.options) option.disabled = option.value === pair[1 - i];
      const item = items[i];
      const head = box.querySelector('thead tr').cells[i + 1];
      head.textContent = item.brand;
      const size = document.createElement('small');
      size.textContent = item.size;
      head.append(size);
      const link = box.querySelectorAll('.rk-pair-links a')[i];
      link.href = '#' + pair[i] + '-details';
      link.textContent = item.brand + ' 장단점';
    });
    showPrices(items);
    box.querySelector('.rk-units').hidden = items[0].measure === items[1].measure;
    box.querySelectorAll('tr[data-field]').forEach(row => {
      const field = row.dataset.field;
      const values = items.map((item, i) => {
        if (field !== 'score') return item[field];
        const card = document.getElementById(pair[i]);
        return card.querySelector('[data-rank]').textContent + '위 · ' +
          card.querySelector('[data-score]').textContent + '점';
      });
      values.forEach((value, i) => { row.cells[i + 1].textContent = value; });
      row.querySelector('.rk-same').hidden = field === 'price' || values[0] !== values[1];
    });
    feedback.textContent = '';
    fallback.hidden = true;
    fallback.value = '';
  }

  choices.forEach(select => select.addEventListener('change', () => {
    const ids = choices.map(choice => choice.value);
    if (valid(ids)) fixed = ids;
    draw();
  }));
  modes.addEventListener('click', draw);
  box.querySelector('.rk-pair-choices button').addEventListener('click', () => {
    fixed = [pair[1], pair[0]];
    draw();
  });
  box.querySelector('.rk-pair-share button').addEventListener('click', async () => {
    const url = new URL(document.querySelector('link[rel=canonical]').href);
    url.search = '?utm_source=share';
    url.hash = '';
    const selected = pair;
    selected.forEach(id => url.searchParams.append('product', id));
    const mode = modes.querySelector('[aria-pressed=true]').dataset.mode;
    if (mode !== 'base') url.searchParams.set('mode', mode);
    try {
      await navigator.clipboard.writeText(url.href);
      if (selected !== pair) return;
      fallback.hidden = true;
      feedback.textContent = '비교 링크를 복사했습니다.';
    } catch {
      if (selected !== pair) return;
      fallback.value = url.href;
      fallback.hidden = false;
      fallback.focus();
      fallback.select();
      feedback.textContent = '선택된 주소를 직접 복사해 주세요.';
    }
  });
  draw();
  box.hidden = jump.hidden = false;
})();
