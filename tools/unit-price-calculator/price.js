'use strict';

const $ = selector => document.querySelector(selector);
const form = $('form');
const items = ['A', 'B'];
const modes = {
  volume: ['mL', 'L'],
  weight: ['g', 'kg'],
  count: ['개']
};
let mode, sample, summary;
const field = (id, key) => document.getElementById(id + key);

function addField(group, id, key, title, suffix) {
  const name = id + key;
  const amount = key === 'amount';
  group.insertAdjacentHTML('beforeend', `
    <div>
      <label for="${name}">${title}</label>
      <div class="field">
        <input id="${name}" inputmode="${amount ? 'decimal' : 'numeric'}"
          aria-label="${id} ${title}${amount ? '' : ' (' + suffix + ')'}"
          enterkeyhint="next" placeholder="${key === 'count' ? '1' : '0'}">
        ${amount ? `<select id="${id}unit" aria-label="${id} 단위"></select>` : suffix}
      </div>
    </div>`);
}

for (const id of items) {
  const product = document.createElement('fieldset');
  product.innerHTML = `<legend><b>${id}</b> 상품</legend>`;
  addField(product, id, 'price', '묶음 전체 가격', '원');
  addField(product, id, 'amount', '한 개 용량', '');
  addField(product, id, 'count', '묶음 개수', '개');
  $('#products').append(product);

  const extra = document.createElement('fieldset');
  extra.innerHTML = `<legend>${id} 상품</legend>`;
  addField(extra, id, 'shipping', '배송비', '원');
  addField(extra, id, 'coupon', '쿠폰 할인액', '원');
  $('#extras').append(extra);
}

function setMode(next) {
  mode = next;
  form.elements.mode.value = mode;
  for (const id of items) {
    const amount = field(id, 'amount');
    amount.parentElement.parentElement.hidden = mode === 'count';
    amount.labels[0].textContent = mode === 'weight' ? '한 개 무게' : '한 개 용량';
    amount.setAttribute('aria-label', id + ' ' + amount.labels[0].textContent);
    const select = field(id, 'unit');
    select.replaceChildren(...modes[mode].map(unit => new Option(unit, unit)));
    amount.value = '';
  }
  $('#basis').textContent = (mode === 'count' ? '1' : '100') + modes[mode][0] + '당 가격';
}

function reset(example) {
  form.reset();
  $('details').open = false;
  sample = example;
  setMode(example ? 'volume' : mode);
  for (const id of items) field(id, 'count').value = '1';
  if (example) {
    field('A', 'price').value = '3,000';
    field('A', 'amount').value = '500';
    field('B', 'price').value = '9,600';
    field('B', 'amount').value = '1';
    field('B', 'unit').value = 'L';
    field('B', 'count').value = '2';
  }
  update();
}

const number = value => value.toLocaleString('ko-KR');
const won = value => number(value) + '원';
// 용량은 g 또는 mL의 1/1000 단위다. 표시할 때만 나눗셈 결과를 반올림한다.
function decimal(n, d, digits = 2) {
  const scale = 10n ** BigInt(digits);
  const rounded = (2n * n * scale + d) / (2n * d);
  const fraction = String(rounded % scale).padStart(digits, '0').replace(/0+$/, '');
  return number(rounded / scale) + (fraction ? '.' + fraction : '');
}

function read(id, key) {
  const input = field(id, key);
  const title = id + ' ' + input.labels[0].textContent;
  const raw = input.value.trim();
  const optional = key === 'coupon' || key === 'shipping';
  function invalid(message) { throw {input, message: title + ' — ' + message}; }
  if (!raw) {
    if (optional) return 0n;
    invalid('값을 입력하세요.');
  }
  const amount = key === 'amount';
  if (!/^(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d{1,3})?$/.test(raw) || (!amount && raw.includes('.'))) {
    invalid(amount ? '소수 셋째 자리까지 입력하세요. 예) 0.125' : '정수로 입력하세요.');
  }
  const [whole, fraction = ''] = raw.replaceAll(',', '').split('.');
  if (whole.length > 12) invalid('정수 부분은 12자리까지 입력하세요.');
  const value = BigInt(amount ? whole + fraction.padEnd(3, '0') : whole);
  if (!optional && !value) invalid('0보다 크게 입력하세요.');
  return value;
}

function product(id) {
  const price = read(id, 'price');
  const amount = mode === 'count' ? 1n : read(id, 'amount');
  const count = read(id, 'count');
  const shipping = read(id, 'shipping');
  const coupon = read(id, 'coupon');
  if (coupon > price) {
    throw {input: field(id, 'coupon'), message: id + ' 쿠폰은 상품 가격까지만 적용할 수 있어요.'};
  }
  const qty = amount * count * (field(id, 'unit').selectedIndex === 1 ? 1000n : 1n);
  return {id, qty, total: price + shipping - coupon};
}

function render(a, b) {
  // 두 단가에 공통 분모를 곱해 동점과 비율을 정확히 판정한다.
  const left = a.total * b.qty;
  const right = b.total * a.qty;
  const [low, high, min, max] = left < right ? [a,b,left,right] : [b,a,right,left];
  const tie = min === max;
  const pct = decimal((max - min) * 100n, max || 1n);
  let rate = pct + '%';
  if (pct === '0') rate = '0.01% 미만';
  if (pct === '100' && min) rate = '99.99% 넘게';
  const title = tie ? '두 상품의 단가가 같아요' : low.id + '가 ' + high.id + '보다 ' + rate + ' 저렴해요';
  $('h2').textContent = title;
  const lines = [sample ? '예시 · 실판매가 아님' : '단가 비교', $('#basis').textContent, title];
  const result = $('#result');
  for (const p of [a,b]) {
    const win = !tie && p === low;
    const n = p.total * (mode === 'count' ? 1n : 100000n);
    const price = decimal(n, p.qty);
    const unitPrice = (price === '0' && n ? '0.01원 미만' : price + '원');
    const qty = mode === 'count' ? number(p.qty) : decimal(p.qty, 1000n, 3);
    const detail = '총 ' + qty + modes[mode][0] + ' · 결제액 ' + won(p.total);
    const width = max === 0n ? 0 : win ? Number(min * 10000n / max) / 100 : 100;
    result.insertAdjacentHTML('beforeend', `
      <div class="row${win ? ' win' : ''}">
        <div class="line"><b>${p.id}</b><strong>${unitPrice}</strong></div>
        <div class="track" aria-hidden="true"><span style="width:${width}%"></span></div>
        <p>${detail}</p>
      </div>`);
    lines.push(p.id + ' ' + unitPrice + ' · ' + detail);
  }
  let note = '두 상품의 결제액도 같아요.';
  if (a.total !== b.total) {
    const [less, more] = a.total < b.total ? [a,b] : [b,a];
    note = '결제액은 ' + less.id + '가 ' + won(more.total - less.total) + ' 더 낮아요.';
    if (!tie && less === high) note += ' 단가는 ' + low.id + '가 더 낮아요.';
  }
  result.insertAdjacentHTML('beforeend', `<p class="note">${note}</p>`);
  lines.push(note);
  if (!tie) {
    const target = low.total * high.qty;
    const floor = target / low.qty;
    const exact = target % low.qty === 0n;
    const message = exact
      ? high.id + '의 최종 결제액이 ' + won(floor) + '이면 단가가 같아요.'
      : high.id + '의 최종 결제액이 ' + won(floor) + '과 ' + won(floor + 1n)
        + ' 사이일 때 단가가 같아요. ' + won(floor) + ' 이하면 더 저렴해요.';
    result.insertAdjacentHTML('beforeend', `<p class="target">${message}</p>`);
    lines.push(message);
  }
  lines.push('https://toolnow.github.io/tools/unit-price-calculator/?utm_source=share');
  summary = lines.join('\n');
  $('#copy').hidden = false;
}

function update(submit = false) {
  $('#sample').hidden = !sample;
  $('#hint').textContent = sample ? '상품을 입력하면 예시 값이 지워져요.' : '낱개라면 묶음 개수를 1로 두세요.';
  $('#example').textContent = sample ? '예시 금액 · 실판매가 아님' : '예시 불러오기';
  $('#example').disabled = sample;
  $('#clear').textContent = sample ? '새로 입력' : '↺ 초기화';
  $('summary small').textContent = [...$('#extras').querySelectorAll('input')].some(el => el.value) ? '적용 중' : '선택';
  $('#error').textContent = '';
  $('#result').replaceChildren();
  $('#copy').hidden = true;
  $('[role=status]').textContent = '';
  $('textarea').hidden = true;
  $('textarea').value = '';
  summary = '';
  form.querySelectorAll('[aria-invalid]').forEach(el => {
    el.removeAttribute('aria-invalid');
    el.removeAttribute('aria-describedby');
  });
  try {
    render(product('A'), product('B'));
    return true;
  } catch (err) {
    if (!err.input) throw err;
    $('h2').textContent = '두 상품의 값을 입력하세요';
    if (submit || err.input.value.trim()) {
      $('#error').textContent = err.message;
      err.input.setAttribute('aria-invalid', 'true');
      err.input.setAttribute('aria-describedby', 'error');
      if (submit) {
        if (err.input.closest('details')) $('details').open = true;
        err.input.focus();
      }
    }
    return false;
  }
}

form.oninput = ({target}) => {
  // 예시 상품에 배송비나 쿠폰만 적용해 볼 때는 예시 표시를 유지한다.
  if (sample && !target.closest('#extras')) {
    sample = false;
    for (const id of items) {
      for (const key of ['price', 'amount', 'unit', 'count', 'shipping', 'coupon']) {
        const input = field(id, key);
        if (input === target) continue;
        if (key === 'unit') input.selectedIndex = 0;
        else input.value = key === 'count' ? '1' : '';
      }
    }
  }
  if (target.name === 'mode') setMode(target.value);
  update();
};
form.onfocusin = ({target}) => {
  if (target.type !== 'text') return;
  if (/^\d{1,3}(,\d{3})+$/.test(target.value)) target.value = target.value.replaceAll(',', '');
  target.select();
};
form.onfocusout = ({target}) => {
  if (target.inputMode === 'numeric' && /^\d{1,12}$/.test(target.value)) target.value = number(BigInt(target.value));
};
form.onsubmit = event => {
  event.preventDefault();
  if (update(true)) {
    $('.receipt').focus({preventScroll:true});
    $('.receipt').scrollIntoView({block:'start'});
  }
};
$('#clear').onclick = () => {
  reset(false);
  field('A','price').focus();
};
$('#edit').onclick = () => {
  field('A', 'price').focus({preventScroll:true});
  form.scrollIntoView({block:'start'});
};
$('#example').onclick = () => reset(true);
$('#copy').onclick = async () => {
  const status = $('[role=status]');
  const text = summary;
  try {
    await navigator.clipboard.writeText(text);
    if (text !== summary) return;
    status.textContent = '결과를 복사했어요.';
  } catch {
    if (text !== summary) return;
    const area = $('textarea');
    area.hidden = false;
    area.value = summary;
    area.select();
    status.textContent = '아래 내용을 선택해 복사하세요.';
  }
};
reset(true);
