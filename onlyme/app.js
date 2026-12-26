(function () {
'use strict';
// 투표 서비스 주소는 여기 한 곳에만 적는다.
var API = 'https://vote.129-225-128-108.sslip.io';
var PAGE = 'https://toolnow.github.io/onlyme/';
var MIN = 10; // 이보다 적게 답한 질문은 비율을 보여 주지 않는다.
var KEY = 'onlyme_v1';
var LINES = window.ONLYME_LINES || {};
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
function img(face, cls, w, h) {
  var n = el('img', cls);
  n.src = '/onlyme/gomnek-' + face + '.webp';
  n.alt = ''; n.width = w; n.height = h; n.draggable = false;
  return n;
}
function calm() { return matchMedia('(prefers-reduced-motion: reduce)').matches; }
function hasNew(q) { return !me.answers[q.id]; }
var cards = [], editing = {}, fresh = null; // fresh: 방금 고른 질문. 숫자가 차오르는 움직임은 이때만 보여 준다.
var ORDER = ['첫 번째', '두 번째', '마지막'];
var HINTS = ['솔직하게,\n하나만 골라요', '남들은\n어떨까요?', '이제\n마지막이에요'];

function say(q, a) { var l = LINES[q.id]; return (l && l.say && l.say[a]) || '그럴 수 있죠'; }
function ratioOf(q) {
  var ans = me.answers[q.id];
  return ans && !editing[q.id] && ans.sent && !failed ? ratio(q.id) : null;
}
// 내 답이 얼마나 흔한지에 따라 곰넥의 몸짓이 달라진다.
function pose(q, r) {
  var ans = me.answers[q.id];
  if (!ans || editing[q.id]) return 'chin';
  if (!r) return failed ? 'shrug' : 'nod';
  if (counts[q.id][ans.a] === r.top) return 'proud';
  return r.pct[ans.a] >= 20 ? 'confident' : 'shrug';
}
// 새 그림이 다 온 뒤에 바꿔 끼워 빈자리가 보이지 않게 한다.
function setFace(node, face) {
  if (node.dataset.face === face) return;
  node.dataset.face = face;
  var next = new Image();
  next.onload = function () {
    if (node.dataset.face !== face) return;
    node.src = next.src;
    node.classList.toggle('chin', face === 'chin');
    node.classList.remove('hop'); void node.offsetWidth; node.classList.add('hop');
  };
  next.src = '/onlyme/gomnek-' + face + '.webp';
}
// 0에서 차오르는 숫자. 화면 읽기 도구에는 끝난 값만 들려준다.
function percent(value, rise) {
  var box = el('strong', 'pct'), show = el('span', '', value + '%');
  show.setAttribute('aria-hidden', 'true');
  box.append(show, el('span', 'sr', value + '%'));
  if (rise && !calm()) {
    var t0 = performance.now();
    show.textContent = '0%';
    (function step(now) {
      var k = Math.min(1, Math.max(0, now - t0) / 800);
      show.textContent = Math.round(value * (1 - Math.pow(1 - k, 3))) + '%';
      if (k < 1) requestAnimationFrame(step);
    })(t0);
  }
  return box;
}
// 아직 적을 때는 실제로 온 사람 수만큼만 자리를 채운다.
function seats(n) {
  var box = el('span', 'seats');
  box.setAttribute('aria-hidden', 'true');
  for (var i = 0; i < MIN; i++) box.append(el('i', i < n ? 'on' : ''));
  return box;
}

// 질문 하나. 고르기 전에는 버튼, 고른 뒤에는 같은 자리에서 막대가 된다. stage는 곰넥과 말풍선 자리(지난 질문에는 없다).
function card(q, onNext, stage) {
  var box = el('div', 'card'), list = el('div', 'opts'), after = el('div', 'after'), sig = '';
  var talk = stage ? stage.querySelector('.bubble') : el('div', 'talk');
  talk.setAttribute('aria-live', 'polite');
  list.setAttribute('role', 'group');
  list.setAttribute('aria-label', q.q);
  var opts = q.a.map(function (label, i) {
    var b = button('opt', undefined, function () { if (!me.answers[q.id] || editing[q.id]) choose(q, i); });
    var bar = el('i'), stamp = el('em', '', '나');
    bar.append(el('u'));
    stamp.setAttribute('aria-hidden', 'true');
    b.append(bar, el('span', '', label), stamp, el('b'));
    list.append(b);
    return b;
  });
  box.append(list);
  if (!stage) box.append(talk);
  box.append(after);

  function draw() {
    var ans = me.answers[q.id], open = !ans || editing[q.id], r = ratioOf(q), n = total(q.id);
    opts.forEach(function (b, i) {
      var mine = !!ans && ans.a === i;
      // disabled를 쓰면 키보드 자리가 사라지므로 aria-disabled로 알린다.
      if (open) b.removeAttribute('aria-disabled'); else b.setAttribute('aria-disabled', 'true');
      b.setAttribute('aria-pressed', String(mine));
      b.classList.toggle('me', mine);
      b.querySelector('u').style.transform = 'scaleX(' + (r ? r.pct[i] / 100 : 0) + ')';
      b.lastChild.textContent = r ? r.pct[i] + '%' : '';
    });
    list.classList.toggle('picked', !open);
    if (stage) setFace(stage.querySelector('img'), pose(q, r));

    var wait = !open && !r && !failed && !(ans.sent && counts);
    var now = [open, ans && ans.a, failed, wait, r ? r.pct.join() : '', open ? '' : n, ans && ans.sent, ans && ans.p].join('|');
    if (now === sig) return;
    sig = now;
    var held = after.contains(document.activeElement);
    talk.textContent = ''; after.textContent = '';
    if (open) {
      if (stage) {
        talk.append(el('p', 'hint', HINTS[today.indexOf(q)]));
        var info = el('p', 'note', '이 질문에 ' + MIN + '명이 답하면 비율이 보여요');
        info.append(el('br'), '가입 없이 세 문제 풀면 내 결과가 나와요');
        after.append(info);
      }
      return;
    }
    if (r) {
      var same = el('p', 'same');
      same.append(percent(r.pct[ans.a], fresh === q.id), el('span', '', '나와 같은 사람'));
      talk.append(same);
      if (fresh === q.id) fresh = null;
    }
    talk.append(el('p', 'say', say(q, ans.a)));

    var note;
    if (r) {
      note = r.total.toLocaleString('ko-KR') + '명이 골랐어요';
      if (ans.p !== undefined && ans.p !== r.pct[ans.a]) note += ' · 처음엔 ' + ans.p + '%';
    } else if (failed) {
      note = ans.sent ? '지금은 결과를 못 불러왔어요' : '연결이 잠깐 끊겼어요. 답은 담아 뒀어요';
    } else if (!wait) {
      var seat = el('p', 'early');
      seat.append(seats(n), el('span', '', n === 1 ? '첫 번째로 골랐어요!' : '지금까지 ' + n + '명'));
      talk.append(seat);
      note = MIN + '명이 모이면 비율이 열려요';
    } else {
      note = '다른 사람들 답을 불러오고 있어요';
    }
    var line = el('div', 'line');
    line.append(el('p', wait ? 'note wait' : 'note', note));
    if (failed) line.append(button('small', '다시 불러오기', sync));
    else line.append(button('small', '바꿀래요', function () {
      editing[q.id] = true; draw(); opts[ans.a].focus({ preventScroll: true });
    }));
    after.append(line);
    if (onNext) after.append(button('big', onNext.label, onNext.go));
    if (held) (after.querySelector('.big') || after.querySelector('button')).focus({ preventScroll: true });
  }
  cards.push(draw);
  draw();
  return box;
}

function choose(q, i) {
  var old = me.answers[q.id];
  editing[q.id] = false;
  fresh = q.id;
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

// 결과 한 장. 이름은 내가 고른 답으로만 짓고, 많이 고른 답인지는 셋 다 비율이 나왔을 때만 말한다.
function nickname() {
  var a = LINES[today[0].id], b = LINES[today[2].id];
  a = a && a.tag && a.tag[me.answers[today[0].id].a];
  b = b && b.tag && b.tag[me.answers[today[2].id].a];
  return a && b ? [a, b] : null;
}
function dateText() {
  var d = new Date(Date.now() + 9 * 3600e3);
  return (d.getUTCMonth() + 1) + '월 ' + d.getUTCDate() + '일';
}
var resultSig = '';
function result() {
  var box = $('result'), ok = done(), name = ok && title();
  var now = JSON.stringify([today.map(function (q) { var r = ratioOf(q), a = me.answers[q.id]; return [a && a.a, r && r.pct, total(q.id)]; }),
    name, failed, !counts, pastQuestions().some(hasNew)]);
  if (now === resultSig) return;
  resultSig = now;
  var held = box.contains(document.activeElement);
  box.textContent = '';
  var poster = el('div', 'poster'), h = el('h2'), side = el('div', 'side'), acts = el('div', 'acts');
  h.tabIndex = -1;
  var top = el('p', 'when');
  top.append(el('span', '', dateText() + '의 나'), el('span', '', '나만 그래?'));
  poster.append(top, h);
  box.append(poster, acts);

  if (!ok) {
    var left = today.filter(hasNew);
    h.textContent = '나는 어느 쪽일까요?';
    side.append(el('p', 'verdict', left.length + '문제만 더 고르면 알려 드려요'));
    poster.classList.add('locked');
    poster.append(side, img('nod', 'bear', 360, 360));
    acts.append(button('big', '질문으로 가기', function () { go(today.indexOf(left[0])); }));
  } else {
    var nick = nickname();
    if (nick) h.append(el('span', '', nick[0] + ' '), el('span', '', nick[1]));
    else h.textContent = name ? NAMES[name.n] : '세 문제 끝!';
    if (name) {
      if (nick) side.append(el('p', 'stamp', NAMES[name.n]));
      side.append(el('p', 'verdict', name.n === 3 ? '셋 다 가장 많이 고른 답' : name.n ? '셋 중 ' + name.n + '개가 가장 많이 고른 답' : '셋 다 드문 답'));
    } else {
      side.append(el('p', 'verdict', failed || !counts
        ? '비율은 연결 후 질문당 ' + MIN + '명부터 보여요'
        : MIN + '명씩 모이면 많은 쪽인지 알려 드려요'));
    }
    var ul = el('ul');
    today.forEach(function (q) {
      var li = el('li'), t = el('div'), a = me.answers[q.id].a, r = ratioOf(q);
      t.append(el('span', '', q.q.replace(/,$/, '')), el('b', '', q.a[a]));
      li.append(t);
      if (r) {
        var p = el('strong', '', r.pct[a] + '%');
        p.setAttribute('aria-label', '같은 답 ' + r.pct[a] + '%');
        li.append(p);
      } else if (!failed && counts && me.answers[q.id].sent) li.append(el('small', '', total(q.id) + '명 답했어요'));
      ul.append(li);
    });
    poster.append(side, img(name ? FACES[name.n] : 'confident', 'bear', 360, 360), ul, el('p', 'url', 'toolnow.github.io/onlyme'));
    acts.append(button('big', '친구는 어떤지 물어보기', share), el('p', 'next', nextLine()));
    if (pastQuestions().some(hasNew)) {
      acts.append(button('small', '지난 질문 더 풀기', function () {
        var d = document.querySelector('#pastList details[data-new]') || $('past');
        if (d.tagName === 'DETAILS') d.open = true;
        d.scrollIntoView({ behavior: calm() ? 'auto' : 'smooth', block: 'start' });
      }));
    }
  }
  if (held) acts.querySelector('button').focus({ preventScroll: true });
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
  var name = title(), nick = nickname();
  var mine = nick ? nick.join(' ') : name && NAMES[name.n];
  var text = (mine ? '나는 "' + mine + '"래요. ' : '') + today[0].q + ' 나만 그래?';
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
var slides = [], at = 0, goal = null; // goal: 버튼으로 가는 중인 화면. 닿으면 그 제목으로 초점을 옮긴다.
function go(i, jump) {
  var t = $('track');
  if (!jump) goal = i;
  t.scrollTo({ left: slides[i].offsetLeft - slides[0].offsetLeft, behavior: jump || calm() ? 'auto' : 'smooth' });
  if (!jump) scrollTo({ top: 0, behavior: calm() ? 'auto' : 'smooth' });
  if (i === at) arrive();
}
function arrive() {
  slides.forEach(function (s, i) { s.inert = i !== at; });
  if (goal !== at) return;
  goal = null;
  slides[at].querySelector('h2').focus({ preventScroll: true });
}
function dots() {
  Array.prototype.forEach.call($('dots').children, function (b, i) {
    b.classList.toggle('done', i < today.length ? !!me.answers[today[i].id] : done());
    if (i === at) b.setAttribute('aria-current', 'step'); else b.removeAttribute('aria-current');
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
    var s = el('section', 'slide'), ask = el('div', 'ask'), h = el('h2', 'q', q.q), stage = el('div', 'stage');
    h.tabIndex = -1;
    ask.append(el('p', 'eyebrow', '하루 세 문제 · ' + ORDER[i]), h);
    var bear = img('chin', 'bear chin', 572, 572);
    bear.dataset.face = 'chin';
    stage.append(el('div', 'bubble'), bear);
    s.append(ask, stage, card(q, {
      label: i < today.length - 1 ? '다음 질문' : '내 결과 보기',
      go: function () { go(i + 1); }
    }, stage));
    slides.push(s);
  });
  var r = el('section', 'slide result');
  r.id = 'result';
  slides.push(r);
  slides.forEach(function (s, i) {
    t.append(s);
    var b = button('', undefined, function () { go(i); });
    b.append(el('i', '', i < today.length ? String(i + 1) : '나'));
    b.setAttribute('aria-label', i < today.length ? (i + 1) + '번 질문' : '내 결과');
    $('dots').append(b);
  });
  t.addEventListener('scroll', function () {
    var end = t.scrollLeft + t.clientWidth >= t.scrollWidth - 4;
    var i = end ? slides.length - 1 : Math.round(t.scrollLeft / (slides[1].offsetLeft - slides[0].offsetLeft));
    if (i !== at) { at = i; dots(); arrive(); }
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
  arrive();
  if (Object.keys(me.answers).length) sync();
}
start();
setTimeout(countOpen, 0);
// 고르는 순간 바로 바뀌도록 다른 몸짓을 미리 받아 둔다.
addEventListener('load', function () {
  FACES.forEach(function (f) { new Image().src = '/onlyme/gomnek-' + f + '.webp'; });
});

// 열어 둔 채 날이 바뀌면 새 질문으로 바꾼다.
document.addEventListener('visibilitychange', function () {
  if (!document.hidden && kstDay() !== day) location.reload();
});
})();
