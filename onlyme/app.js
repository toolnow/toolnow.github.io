(function () {
'use strict';
// 투표 서비스 주소는 여기 한 곳에만 적는다.
var API = 'https://vote.129-225-128-108.sslip.io';
var PAGE = 'https://toolnow.github.io/onlyme/';
var MIN = 10; // 이보다 적게 답한 질문은 비율을 보여 주지 않는다.
var KEY = 'onlyme_v1';
var D = window.ONLYME, QS = D.questions, SETS = Math.floor(QS.length / D.perDay);
var NAMES = ['나만의 길', '내 방식이 좋은 사람', '거의 보통 사람', '표준 살림러'];
var FACES = ['confident', 'shrug', 'nod', 'proud'];

// ── 날짜(한국) ──
var day = kstDay();
function kstDay() {
  return Math.floor((Date.now() + 9 * 3600e3) / 864e5) - Date.parse(D.start) / 864e5;
}
var shown = Math.max(0, day);            // 첫날 전에 온 사람은 첫 세트를 본다.
var today = setOf(shown);
function setOf(n) {
  var i = (n % SETS) * D.perDay;
  return QS.slice(i, i + D.perDay);
}
function pastQuestions() {
  var out = [];
  for (var n = shown - 1; n >= 0 && n > shown - SETS; n--) out = out.concat(setOf(n));
  return out;
}

// ── 이 기기에 남기는 것 ──
var me = load();
function load() {
  var s = null;
  try { s = JSON.parse(localStorage.getItem(KEY)); } catch (e) {}
  if (!s || typeof s !== 'object' || !s.device) s = { device: newDevice() };
  s.answers = s.answers || {}; // {질문: {a: 답, sent: 보냄, p: 골랐을 때 비율}}
  return s;
}
function save() { try { localStorage.setItem(KEY, JSON.stringify(me)); } catch (e) {} }
function newDevice() {
  var b = crypto.getRandomValues(new Uint8Array(16));
  return Array.prototype.map.call(b, function (x) { return ('0' + x.toString(16)).slice(-2); }).join('');
}

// ── 재기 ──
function track(name) { try { gtag('event', 'onlyme_' + name); } catch (e) {} }
function trackDaily(name) {
  if (me['t_' + name] === day) return;
  me['t_' + name] = day; save(); track(name);
}

function visit() {
  track('open');
  if (me.last === day) return;
  if (me.last !== undefined) {
    track('return');
    if (me.last === day - 1) track('next_day');
  }
  me.streak = me.last === day - 1 ? (me.streak || 1) + 1 : 1;
  me.last = day;
  save();
}

// ── 투표 서비스. 요청은 한 줄로 세워 늦게 온 옛 답이 새 답을 덮지 않게 한다. ──
var counts = null, failed = false, queue = Promise.resolve();
function call(path, body) {
  var ctl = new AbortController(), t = setTimeout(function () { ctl.abort(); }, 7000);
  // Content-Type을 따로 적지 않아 사전 요청(preflight) 없이 바로 간다.
  return fetch(API + path, { method: body ? 'POST' : 'GET', body: body, signal: ctl.signal, credentials: 'omit' })
    .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
    .then(function (j) { clearTimeout(t); counts = j.counts; failed = false; },
          function (e) { clearTimeout(t); throw e; });
}
function send(id) {
  var ans = me.answers[id], a = ans.a;
  return call('/vote', JSON.stringify({ d: me.device, q: id, a: a })).then(function () {
    if (ans.a !== a) return;
    ans.sent = true;
    var r = ratio(id);
    if (r && ans.p === undefined) ans.p = r.pct[a];
    save();
  });
}
// 아직 못 보낸 답을 모두 보낸다. 보낼 것이 없으면 답 수만 받아 온다.
function sync() {
  queue = queue.then(function () {
    var ids = Object.keys(me.answers).map(Number).filter(function (id) { return !me.answers[id].sent; });
    if (!ids.length) return call('/counts');
    return ids.reduce(function (p, id) { return p.then(function () { return send(id); }); }, Promise.resolve());
  }).catch(function () { failed = true; }).then(refresh);
  return queue;
}

// 열어 본 기기를 하루 한 번 센다. 온 곳은 정해 둔 이름 하나로만 보낸다. 실패해도 화면은 그대로다.
function countOpen() {
  if (me.opened === day || /bot|crawl|spider/i.test(navigator.userAgent)) return;
  var m = /[?&]utm_source=([^&]*)/i.exec(location.search), u = m ? m[1].toLowerCase() : '';
  var from = /^threads/.test(u) ? 'threads' : /^(instagram|ig$)/.test(u) ? 'instagram' : u === 'share' ? 'share' : 'other';
  fetch(API + '/open', { method: 'POST', body: JSON.stringify({ d: me.device, s: from }), keepalive: true, credentials: 'omit' })
    .then(function (r) { if (r.ok) { me.opened = day; save(); } })
    .catch(function () {});
}

function total(id) {
  return ((counts && counts[id]) || []).reduce(function (s, n) { return s + n; }, 0);
}
function ratio(id) {
  var t = total(id);
  if (t < MIN) return null;
  return {
    total: t,
    pct: counts[id].map(function (n) { return Math.round(n / t * 100); }),
    top: Math.max.apply(null, counts[id])
  };
}

// ── 화면 ──
var $ = function (id) { return document.getElementById(id); };
function el(tag, cls, text) {
  var n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text !== undefined) n.textContent = text;
  return n;
}
function button(cls, text, fn) {
  var b = el('button', cls, text);
  b.type = 'button';
  b.onclick = fn;
  return b;
}
var cards = [], editing = {};

// 질문 하나. 고르기 전에는 버튼, 고른 뒤에는 같은 자리에서 막대가 된다.
function card(q, onNext) {
  var box = el('div'), after = el('div', 'after');
  after.setAttribute('aria-live', 'polite');
  var opts = q.a.map(function (label, i) {
    var b = button('opt', undefined, function () { choose(q, i); });
    b.append(el('i'), el('span', '', label), el('b'));
    box.append(b);
    return b;
  });
  box.append(after);
  function draw() {
    var ans = me.answers[q.id], open = !ans || editing[q.id];
    var r = !open && ans.sent && !failed ? ratio(q.id) : null;
    opts.forEach(function (b, i) {
      b.disabled = !open;
      b.classList.toggle('me', !!ans && ans.a === i);
      b.setAttribute('aria-pressed', String(!!ans && ans.a === i));
      b.children[0].style.width = r ? r.pct[i] + '%' : '0';
      b.children[2].textContent = r ? r.pct[i] + '%' : '';
    });
    after.textContent = '';
    if (open) return;
    if (r) {
      var same = el('p', 'same', '나와 같은 사람 ');
      same.append(el('strong', '', r.pct[ans.a] + '%'));
      var note = r.total.toLocaleString('ko-KR') + '명이 골랐어요';
      if (ans.p !== undefined && ans.p !== r.pct[ans.a]) note += ' · 처음엔 ' + ans.p + '%였어요';
      after.append(same, el('p', 'note', note));
    } else if (failed) {
      after.append(el('p', 'same', '지금은 결과를 못 불러왔어요'),
                   el('p', 'note', ans.sent ? '조금 뒤에 다시 볼 수 있어요.' : '고른 답은 이 기기에 담아 뒀어요.'));
    } else if (ans.sent && counts) {
      after.append(el('p', 'same', '지금까지 ' + total(q.id) + '명이 골랐어요'),
                   el('p', 'note', MIN + '명이 모이면 비율을 보여 드려요.'));
    } else {
      after.append(el('p', 'note', '다른 사람들 답을 불러오고 있어요'));
    }
    var row = el('div', 'row');
    if (onNext) row.append(button('big', onNext.label, onNext.go));
    if (failed) row.append(button('small', '다시 불러오기', sync));
    else row.append(button('small', '바꿀래요', function () { editing[q.id] = true; draw(); }));
    after.append(row);
  }
  cards.push(draw);
  draw();
  return box;
}

function choose(q, i) {
  var old = me.answers[q.id];
  editing[q.id] = false;
  if (!old || old.a !== i) {
    me.answers[q.id] = { a: i, sent: false };
    save();
    if (!old) trackDaily('first_answer');
    if (!old && today.indexOf(q) >= 0 && done()) trackDaily('finish');
  }
  failed = false;
  refresh();
  sync();
}
function done() { return today.every(function (q) { return me.answers[q.id]; }); }

function result() {
  var box = $('result');
  box.textContent = '';
  var name = done() && title(), face = el('img');
  face.src = '/onlyme/gomnek-' + (name ? FACES[name.n] : 'nod') + '.webp';
  face.alt = ''; face.width = face.height = 150;
  box.append(face);
  if (!done()) {
    var left = today.filter(function (q) { return !me.answers[q.id]; });
    box.append(el('h2', '', '나는 어느 쪽일까요?'), el('p', '', left.length + '문제만 더 고르면 알려 드려요.'));
    var r0 = el('div', 'row');
    r0.append(button('big', '질문으로 가기', function () { go(today.indexOf(left[0])); }));
    box.append(r0);
    return;
  }
  if (name) {
    box.append(el('h2', '', NAMES[name.n]), el('p', '', name.n === 3 ? '세 문제 모두 많이 고른 답이에요.' : name.n ? '세 문제 중 ' + name.n + '개가 많이 고른 답이에요.' : '세 문제 모두 드문 답을 골랐어요.'));
  } else {
    box.append(el('h2', '', '세 문제 끝!'), el('p', '', failed || !counts
      ? '지금은 결과를 못 불러왔어요. 조금 뒤에 이름을 붙여 드릴게요.'
      : '질문마다 ' + MIN + '명이 모이면 내 이름을 붙여 드려요.'));
  }
  var ul = el('ul');
  today.forEach(function (q) {
    var li = el('li');
    li.append(el('span', '', q.q.replace(/,$/, '')), el('b', '', q.a[me.answers[q.id].a]));
    ul.append(li);
  });
  var row = el('div', 'row');
  row.append(button('big', '친구는 어떤지 물어보기', share));
  box.append(ul, row, el('p', 'next', nextLine()));
  if (pastQuestions().some(function (q) { return !me.answers[q.id]; })) {
    box.append(button('small', '지난 질문 더 풀기', function () {
      var d = document.querySelector('#pastList details[data-new]') || $('past');
      if (d.tagName === 'DETAILS') d.open = true;
      d.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }));
  }
}
// 셋 모두 비율이 나와야 이름을 붙인다. 가장 많은 답(공동 1위 포함)이면 다수로 센다.
function title() {
  if (failed) return null;
  var n = 0;
  for (var i = 0; i < today.length; i++) {
    var id = today[i].id, ans = me.answers[id], r = ans.sent && ratio(id);
    if (!r) return null;
    if (counts[id][ans.a] === r.top) n++;
  }
  return { n: n };
}
function nextLine() {
  if (day < 0) return '12월 27일에 새 질문 세 개가 와요';
  if (day + 1 < SETS) return '내일 새 질문 세 개가 와요';
  return '내일은 다른 질문 세 개로 만나요';
}

function share() {
  track('share');
  var name = title();
  var text = (name ? '나는 "' + NAMES[name.n] + '"래요. ' : '') + today[0].q + ' 나만 그래?';
  var url = PAGE + '?utm_source=share&utm_medium=onlyme';
  if (navigator.share) {
    navigator.share({ title: '나만 그래?', text: text, url: url }).catch(function (e) {
      if (e.name !== 'AbortError') copy(text + '\n' + url);
    });
  } else copy(text + '\n' + url);
}
function copy(s) {
  function old() {
    var t = el('textarea');
    t.value = s; t.style.position = 'fixed'; t.style.opacity = '0';
    document.body.append(t); t.select();
    var ok = false;
    try { ok = document.execCommand('copy'); } catch (e) {}
    t.remove();
    if (ok) toast('복사했어요. 붙여넣기만 하면 돼요'); else window.prompt('길게 눌러 복사해 주세요', s);
  }
  if (navigator.clipboard) navigator.clipboard.writeText(s).then(function () { toast('복사했어요. 붙여넣기만 하면 돼요'); }, old);
  else old();
}
var toastTimer;
function toast(s) {
  $('toast').textContent = s; $('toast').classList.add('on');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(function () { $('toast').classList.remove('on'); }, 2200);
}

// ── 옆으로 넘기기 ──
var slides = [], at = 0;
function go(i, jump) {
  var t = $('track');
  var calm = jump || matchMedia('(prefers-reduced-motion: reduce)').matches;
  t.scrollTo({ left: slides[i].offsetLeft - slides[0].offsetLeft, behavior: calm ? 'auto' : 'smooth' });
}
function dots() {
  Array.prototype.forEach.call($('dots').children, function (b, i) {
    b.classList.toggle('done', i < today.length ? !!me.answers[today[i].id] : done());
    if (i === at) b.setAttribute('aria-current', 'true'); else b.removeAttribute('aria-current');
  });
}
function refresh() {
  cards.forEach(function (draw) { draw(); });
  result();
  dots();
  document.querySelectorAll('#pastList details').forEach(function (d) {
    var ans = me.answers[d.dataset.id], s = d.querySelector('small');
    s.textContent = ans ? '골랐어요' : '골라 볼래요';
    s.className = ans ? 'did' : '';
    if (ans) d.removeAttribute('data-new'); else d.setAttribute('data-new', '');
  });
}

function start() {
  visit();
  if (me.streak > 1) { $('streak').textContent = me.streak + '일째 이어서'; $('streak').hidden = false; }
  var t = $('track');
  today.forEach(function (q, i) {
    var s = el('section', 'slide');
    s.append(el('h2', 'q', q.q), card(q, {
      label: i < today.length - 1 ? '다음 질문' : '내 결과 보기',
      go: function () { go(i + 1); }
    }));
    slides.push(s);
  });
  var r = el('section', 'slide result');
  r.id = 'result';
  slides.push(r);
  slides.forEach(function (s, i) {
    t.append(s);
    var b = button('', undefined, function () { go(i); });
    b.append(el('i'));
    b.setAttribute('aria-label', i < today.length ? (i + 1) + '번 질문' : '내 결과');
    $('dots').append(b);
  });
  t.addEventListener('scroll', function () {
    var end = t.scrollLeft + t.clientWidth >= t.scrollWidth - 4;
    var i = end ? slides.length - 1 : Math.round(t.scrollLeft / (slides[1].offsetLeft - slides[0].offsetLeft));
    if (i !== at) { at = i; dots(); }
  }, { passive: true });

  pastQuestions().forEach(function (q) {
    var d = el('details'), s = el('summary'), b = el('div', 'body');
    d.dataset.id = q.id;
    s.append(el('span', '', q.q.replace(/,$/, '')), el('small'));
    b.append(card(q));
    d.append(s, b);
    $('pastList').append(d);
    $('past').hidden = false;
  });

  refresh();
  var first = today.findIndex(function (q) { return !me.answers[q.id]; });
  if (first !== 0) go(first < 0 ? today.length : first, true);
  if (Object.keys(me.answers).length) sync();
}
start();
setTimeout(countOpen, 0);

// 열어 둔 채 날이 바뀌면 새 질문으로 바꾼다.
document.addEventListener('visibilitychange', function () {
  if (!document.hidden && kstDay() !== day) location.reload();
});
})();
