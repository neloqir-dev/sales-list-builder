// 画面の演出とデモ:条件を選ぶと、該当する会社の数がその場で変わる。
// サンプルのリストの中から絞り込むだけで、どこにも通信しない。
(function () {
  "use strict";

  var COUNT_MS = 350;
  var reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  var shownNumber = 0;
  var frame = 0;

  // 数字を、前の値から新しい値まで数え上げる
  function countTo(target) {
    var node = document.getElementById("b-count");
    cancelAnimationFrame(frame);
    if (reduceMotion) { shownNumber = target; node.textContent = String(target); return; }
    var from = shownNumber;
    var start = performance.now();
    (function tick(now) {
      var progress = Math.min((now - start) / COUNT_MS, 1);
      shownNumber = Math.round(from + (target - from) * progress);
      node.textContent = String(shownNumber);
      if (progress < 1) frame = requestAnimationFrame(tick);
    })(start);
  }

  document.addEventListener("list:changed", function (event) { countTo(event.detail.shown); });

  document.addEventListener("app:ready", function () {
    document.getElementById("b-employees").addEventListener("change", function (event) {
      window.ListApp.setFilter("minEmployees", Number(event.target.value));
    });
    document.getElementById("b-founded").addEventListener("change", function (event) {
      window.ListApp.setFilter("foundedFrom", Number(event.target.value));
    });
  });
})();
