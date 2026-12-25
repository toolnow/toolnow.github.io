// 쪽별 방문 수와 쿠팡 링크 누름을 우리 서버에 알린다. 쿠키와 저장소를 쓰지 않고, 링크의 주소와 이동은 건드리지 않는다.
// 서버가 꺼져 있어도 쪽은 그대로 열린다. scripts/sync_site.py --build가 모든 쪽에 붙인다.
(function () {
  if (location.hostname !== 'toolnow.github.io' || navigator.webdriver) return;
  var to = 'https://vote.129-225-128-108.sslip.io/page';

  // 온 곳: utm_source, 없으면 앞 사이트의 도메인만
  var from = '';
  try {
    from = new URLSearchParams(location.search).get('utm_source') || (document.referrer ? new URL(document.referrer).hostname : '');
  } catch (e) {}

  function send(item) {
    try {
      var body = JSON.stringify({ p: location.pathname, s: from.slice(0, 60), i: item });
      if (navigator.sendBeacon && navigator.sendBeacon(to, body)) return;
      fetch(to, { method: 'POST', mode: 'no-cors', credentials: 'omit', keepalive: true, body: body }).catch(function () {});
    } catch (e) {}
  }

  function pressed(e) {
    try {
      if (e.type === 'auxclick' && e.button !== 1) return;
      var a = e.target.closest && e.target.closest('a[href]');
      if (!a || !/(^|\.)coupang\.com$/.test(a.hostname)) return;
      var box = a.closest('section[id]');
      send(((box && box.id) || a.pathname.split('/').pop() || 'link').replace(/[^A-Za-z0-9_-]/g, '-').slice(0, 40));
    } catch (e) {}
  }

  document.addEventListener('click', pressed, true);
  document.addEventListener('auxclick', pressed, true);
  if (document.prerendering) document.addEventListener('prerenderingchange', function () { send(); }, { once: true });
  else send();
})();
