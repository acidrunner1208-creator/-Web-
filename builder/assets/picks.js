// 発走前オッズで判定した注目レースを /data/picks.json から表示する
(function () {
  var box = document.getElementById("picks");
  if (!box) return;
  var base = box.getAttribute("data-base") || "";
  function el(tag, text, cls) {
    var e = document.createElement(tag);
    if (text != null) e.textContent = text;
    if (cls) e.className = cls;
    return e;
  }
  function show(data) {
    var only = box.getAttribute("data-race");
    var today = new Date(Date.now() + 9 * 3600e3).toISOString().slice(0, 10);
    var races = data.races.filter(function (r) {
      return only ? r.race_id === only : r.kaisai_date >= today;
    });
    box.textContent = "";
    if (!races.length) {
      box.appendChild(el("p", "現在、期待値の条件を満たす注目レースはありません。", "muted"));
      return;
    }
    races.forEach(function (r) {
      var card = el("div", null, "pick-card");
      var title = el("a", r.kaisai_date + " " + r.venue + r.race_number + "R " + (r.race_name || "") +
        "（" + (r.start_time || "") + "発走）", "pick-title");
      title.href = base + "/races/" + r.race_id + ".html";
      card.appendChild(title);
      var table = el("table", null, "pick-stats");
      r.bets.forEach(function (b) {
        b.tickets.forEach(function (t) {
          var tr = el("tr");
          tr.appendChild(el("th", b.type));
          tr.appendChild(el("td", t.combo.join("-") + "　" + t.odds + "倍　推定" +
            (t.prob * 100).toFixed(1) + "%　期待値+" + Math.round(t.ev * 100) + "%"));
          table.appendChild(tr);
        });
      });
      card.appendChild(table);
      card.appendChild(el("p", "判定時刻 " + r.checked_at.slice(11, 16) + "（オッズはその後変動します）", "muted"));
      box.appendChild(card);
    });
  }
  function load() {
    fetch(base + "/data/picks.json", { cache: "no-store" })
      .then(function (r) { return r.ok ? r.json() : { races: [] }; })
      .then(show)
      .catch(function () { box.textContent = "注目レースを読み込めませんでした。"; });
  }
  load();
  setInterval(load, 60000);
})();
