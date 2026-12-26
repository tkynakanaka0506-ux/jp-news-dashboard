// ページ全体の動き。「灯りの並ぶ回廊を、奥へ歩いていく」という1つの見立てでそろえる。
//   進む … 最初の画面で奥へ近づき、左右の壁の灯りが通り過ぎ、ニュースの石板が手前で起き上がる
//   灯る … 石板の縁、重要度の灯り、影響銘柄が、差しかかったときに1回だけ点く
//   応える … カーソルの光が石板を照らし、分類やタブの灯りが選んだ所へ移る
// 守ること:
//   ・ブラウザの標準機能だけで動かす(外部の部品は入れない)
//   ・このスクリプトが動かなくても、動きを減らす設定でも、完成した状態がそのまま見える
//   ・指数や騰落率の数字は動かさない(途中の値を本当の値と見間違えるため)。数え上がるのは件数だけ

// 石板の起き上がり具合(0=寝ている、1=起き上がった)。時間ではなくスクロール位置だけで決まる。
// ページの一番下まで来たら必ず1になる(暗いまま残って読めなくなるのを防ぐ)
function motionRise(scroll, top, late, height, maxScroll){
  var start = top + late - height, end = Math.min(start + height * 0.24, maxScroll);
  return end <= start ? 1 : Math.max(0, Math.min(1, (scroll - start) / (end - start)));
}

if(typeof document !== 'undefined'){ (function(){
  if(!window.matchMedia || matchMedia('(prefers-reduced-motion: reduce)').matches
     || !window.IntersectionObserver || !window.ResizeObserver || !document.body.animate){ return; }
  var root = document.documentElement;
  var T = {fast: 200, base: 450, slow: 900, step: 50, ease: 'cubic-bezier(.2,.7,.2,1)'};   // 速さはここだけで決める
  var quiet = true, playing = root.classList.contains('lights-off');
  function all(sel, el){ return Array.prototype.slice.call((el || document).querySelectorAll(sel)); }
  function shown(el){ return !!el.offsetParent; }
  function pageTop(el){ var y = 0; while(el){ y += el.offsetTop; el = el.offsetParent; } return y; }   // 起き上がりの傾きに左右されない位置
  function run(el, frames, ms, delay, ease){ return el.animate(frames, {duration: ms, delay: delay || 0, easing: ease || T.ease, fill: 'backwards'}); }

  // ---- 進む ----
  var heroes = all('.hero'), slabs = all('.news-card, .m-row').map(function(el){ return {el: el, sp: el.classList.contains('m-row'), still: false, at: 1}; });
  var eye = {walk: 0, px: 0, py: 0, near: 0}, goal = {walk: 0, px: 0, py: 0, near: 0}, busy = false, last = 0;
  var aisle = document.createElement('div');
  aisle.className = 'aisle'; aisle.setAttribute('aria-hidden', 'true'); aisle.innerHTML = '<i></i><i></i><i></i><i></i>';   // 奥の左右、手前の左右
  document.getElementById('desktop-view').prepend(aisle);

  function raise(){
    var y = window.scrollY, h = window.innerHeight, max = root.scrollHeight - h;
    slabs.map(function(s){
      if(s.still || !shown(s.el)){ return 1; }
      return motionRise(y, pageTop(s.el), s.sp ? 60 : 0, h, max);
    }).forEach(function(p, i){                              // 測り終えてから、変わった物だけ書き込む
      var s = slabs[i];
      if(p === s.at){ return; }
      s.at = p;
      var e = 1 - (1 - p) * (1 - p);
      s.el.style.opacity = p === 1 ? '' : (0.2 + 0.8 * e).toFixed(3);
      s.el.style.transform = p === 1 ? '' : 'perspective(1100px) translateY(' + ((1 - e) * (s.sp ? 36 : 70)).toFixed(1) + 'px) rotateX(' + ((e - 1) * 26).toFixed(2) + 'deg)';
    });
  }
  // 今の画面(絞り込みの直後は一覧の先頭の1画面)にある石板は、起き上がった姿にしておく
  function settle(from){
    var limit = Math.max(window.scrollY, from || 0) + window.innerHeight;
    var seen = slabs.filter(function(s){ return shown(s.el) && pageTop(s.el) < limit; });
    seen.forEach(function(s){ s.still = true; });
    raise();
    return seen.map(function(s){ return s.el; }).filter(function(el){ return el.getBoundingClientRect().bottom > 0; });
  }
  function frame(now){
    var k = 1 - Math.exp(-Math.min(50, now - last || 16) / 130), moving = false; last = now;
    Object.keys(eye).forEach(function(key){
      eye[key] += (goal[key] - eye[key]) * k;
      if(Math.abs(goal[key] - eye[key]) < 0.0005){ eye[key] = goal[key]; }else{ moving = true; }
    });
    heroes.forEach(function(hero){
      var stage = hero.querySelector('.hero-stage'), lead = hero.querySelector('.hero-lead');
      if(!shown(hero)){ return; }
      ['walk', 'px', 'py', 'near'].forEach(function(key){ stage.style.setProperty('--' + key, eye[key].toFixed(4)); });
      lead.style.opacity = eye.walk > 0.6 ? Math.max(0, 1 - (eye.walk - 0.6) / 0.3).toFixed(3) : '';
    });
    if(moving){ requestAnimationFrame(frame); }else{ busy = false; }
  }
  function look(){ if(!busy){ busy = true; last = 0; requestAnimationFrame(frame); } }
  var queued = false;
  function onScroll(){
    if(queued){ return; }
    queued = true;
    requestAnimationFrame(function(){
      queued = false;
      var hero = heroes.filter(shown)[0], y = window.scrollY;
      goal.walk = hero ? Math.max(0, Math.min(1, y / hero.offsetHeight)) : 0;
      if(goal.walk !== eye.walk){ look(); }
      all('i', aisle).forEach(function(el, i){ el.style.transform = 'translateY(' + -(y * (i < 2 ? 0.45 : 1.15) % 640).toFixed(1) + 'px)'; });
      raise();
    });
  }
  window.addEventListener('scroll', onScroll, {passive: true});
  new ResizeObserver(function(){ onScroll(); lamps.forEach(function(l){ l.again(); }); }).observe(document.body);

  // ---- 灯る ----
  // 画面に入ったときに1回だけ。同時に入った物はまとめて渡す
  function once(sel, play){
    var seer = new IntersectionObserver(function(entries){
      var els = entries.filter(function(e){ return e.isIntersecting; }).map(function(e){ seer.unobserve(e.target); return e.target; });
      if(els.length && !quiet){ play(els); }
    });
    all(sel).forEach(function(el){ seer.observe(el); });
  }
  function each(play){ return function(els){ els.forEach(function(el){ play(el); }); }; }
  // 右から出すと、スマホで画面の幅が一瞬広がって全体が縮む。左から出す
  function cascade(els, far){
    var step = Math.min(T.step, 400 / Math.max(els.length, 1));
    els.forEach(function(el, i){ run(el, [{transform: 'translateX(-' + (far || 22) + 'px)', opacity: 0}, {transform: 'none', opacity: 1}], T.base, i * step); });
  }
  function light(lamp){
    all('i', lamp).slice(0, Number(lamp.dataset.n)).forEach(function(seg, i){ run(seg, [{opacity: 0}, {opacity: 1}], T.fast, 250 + i * 110); });
  }
  function edge(card){
    card.classList.add('is-passing');
    card.addEventListener('animationend', function done(e){ if(e.animationName === 'pass'){ card.classList.remove('is-passing'); card.removeEventListener('animationend', done); } });
  }
  function countUp(el, delay){
    var text = el.textContent, end = Number(text), from = performance.now() + (delay || 0);
    if(!(end > 0)){ return; }
    el.style.display = 'inline-block'; el.style.minWidth = el.offsetWidth + 'px'; el.textContent = 0;
    requestAnimationFrame(function tick(now){
      var x = Math.max(0, Math.min(1, (now - from) / T.slow));
      if(x < 1){ el.textContent = Math.round(end * (1 - (1 - x) * (1 - x))); requestAnimationFrame(tick); return; }
      el.textContent = text; el.style.display = el.style.minWidth = '';
    });
  }
  once('.news-card', each(edge));
  once('.lamp', each(light));
  once('.chips', each(function(box){ cascade(all('.chip', box), 12); }));
  once('.panel h2, .side .rank-row, .m-cat-h3', cascade);
  once('.m-stat-n', each(function(el){ countUp(el, 200); }));
  if(playing){                                             // 奥の面の灯りが点くのに合わせる
    all('.hero-counts').forEach(function(el){ run(el, [{opacity: 0}, {opacity: 1}], T.base, 1600); });
    all('.hero-counts b').forEach(function(el, i){ if(shown(el)){ countUp(el, 1700 + i * 120); } });
  }

  // ---- 応える ----
  // 選んでいる項目の灯り。1つの灯りが、前の項目から次の項目へ移る
  var lamps = [];
  function movingLamp(box, active, place){
    var lamp = document.createElement('i'), at = null;
    if(!box){ return; }
    lamp.className = 'lamp-mark'; lamp.setAttribute('aria-hidden', 'true');
    box.appendChild(lamp); box.classList.add('has-lamp');
    function put(now){
      var el = box.querySelector(active), ok = el && shown(el);
      lamp.style.transition = now || quiet || !at ? 'none' : '';
      lamp.style.opacity = ok ? 1 : 0;
      if(ok){ var p = place(el); lamp.style.transform = 'translate(' + p[0] + 'px,' + p[1] + 'px)'; lamp.style.width = p[2] + 'px'; }
      at = ok ? el : null;
    }
    new MutationObserver(function(){ var el = box.querySelector(active); if(el !== at){ put(false); } }).observe(box, {subtree: true, attributes: true, attributeFilter: ['class']});
    lamps.push({again: function(){ put(true); }});
    put(true);
  }
  movingLamp(document.querySelector('.filter-row'), '.filter-chip.is-active', function(el){ return [el.offsetLeft, el.offsetTop + el.offsetHeight - 2, el.offsetWidth]; });
  movingLamp(document.querySelector('.m-tabbar'), '.m-tab.is-active', function(el){ return [el.offsetLeft + el.offsetWidth / 2 - 22, 0, 44]; });

  if(matchMedia('(hover: hover)').matches){
    all('.news-card').forEach(function(card){
      card.addEventListener('pointermove', function(e){
        var r = card.getBoundingClientRect();
        card.style.setProperty('--mx', (e.clientX - r.left).toFixed(0) + 'px'); card.style.setProperty('--my', (e.clientY - r.top).toFixed(0) + 'px');
      });
    });
    all('.hero-pc').forEach(function(hero){
      hero.addEventListener('pointermove', function(e){ goal.px = e.clientX / window.innerWidth * 2 - 1; goal.py = e.clientY / hero.offsetHeight * 2 - 1; goal.near = 1; look(); });
      hero.addEventListener('pointerleave', function(){ goal.px = goal.py = goal.near = 0; look(); });
    });
  }

  // 絞り込みと並べ替えは、もとの処理が終わった結果を見て動かす。文字を打つ間は動かさない
  function relist(move){
    var bar = all('.controls, .m-search-row').filter(shown)[0], list = bar && bar.nextElementSibling;
    var els = settle(list ? pageTop(list) : 0);
    if(move){ cascade(els.slice(0, 8)); }
  }
  document.addEventListener('click', function(e){
    if(e.target.closest && e.target.closest('.filter-chip:not(.filter-more), [data-filter-code], [data-filter-ids], #clearCode, #mClearFilter')){ relist(true); }
  });
  document.addEventListener('change', function(e){ if(e.target.closest('#minStars, #sortSelect')){ relist(true); } });
  document.addEventListener('input', function(e){ if(e.target.closest('#searchInput, #mSearchInput')){ relist(false); } });
  document.addEventListener('keydown', function(e){ if(e.key === 'Escape'){ relist(false); } });

  var app = document.getElementById('mobile-app'), screen = app.querySelector('.m-screen.is-active');
  new MutationObserver(function(){
    var next = app.querySelector('.m-screen.is-active');
    if(next === screen){ return; }
    screen = next; settle();
    if(!quiet){ cascade(all('.m-h2, .m-cat-h3, .m-row, .m-stat-row, .m-settings-row, .m-cta, .m-note, .verify-status-panel', next).filter(function(el){ var r = el.getBoundingClientRect(); return shown(el) && r.bottom > 0 && r.top < window.innerHeight; }).slice(0, 14)); }
  }).observe(app, {subtree: true, attributes: true, attributeFilter: ['class']});

  settle(); onScroll();
  // 前に読んでいた位置へ戻るとき、通り過ぎた分の動きをまとめて再生しない
  function ready(){ setTimeout(function(){ settle(); quiet = false; root.classList.add('motion-ready'); }, 400); }
  if(document.readyState === 'complete'){ ready(); }else{ window.addEventListener('load', ready); }
})(); }
