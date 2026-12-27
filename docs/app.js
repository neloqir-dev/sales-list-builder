// 一覧画面:data/lists.json と、リストごとのCSVを読み込んで表示する。
// 絞り込みと並べ替えの中身は logic.js にあり、ここは表示と操作だけを受け持つ。
(function () {
  "use strict";
  var Logic = window.ListLogic;

  var state = {
    index: {}, lists: [], list: null, companies: [], latest: "",
    filters: Logic.emptyFilters(), sort: "added", size: 20, page: 1,
    columns: Logic.COLUMNS.filter(function (c) { return c.on; }).map(function (c) { return c.key; }),
    open: null
  };

  function $(id) { return document.getElementById(id); }
  function el(tag, className, text) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }
  function isSafeUrl(url) { return /^https?:\/\//.test(url); }
  function link(text, url) {
    var a = el("a", "", text);
    a.href = url;
    a.target = "_blank";
    a.rel = "noopener noreferrer";
    return a;
  }
  function shortDate(iso) {
    if (!iso) return "—";
    var p = iso.split("-");
    return p.length === 3 ? p[0] + "/" + Number(p[1]) + "/" + Number(p[2]) : iso;
  }
  function isNew(company) { return !!state.latest && company.added === state.latest; }
  function additions() { return Logic.additions(state.companies, state.list.created); }
  function isFirstRun() { return additions().every(function (entry) { return entry.first; }); }

  // ---------- 作り直しても、いた場所(フォーカス)を保つ ----------
  // 条件や表は、選ぶたびに作り直す。キーボードで使う人が場所を見失わないよう、同じ部品に戻す
  function mark(node, key) { node.dataset.focusKey = key; return node; }
  function isGone(node) {
    if (!node.isConnected || node.disabled) return true;
    for (var n = node; n; n = n.parentNode) if (n.hidden) return true;
    return false;
  }
  function keepFocus(render) {
    var before = document.activeElement;
    render();
    if (!before || before === document.body || !isGone(before)) return;
    var key = before.dataset.focusKey;
    var same = Array.prototype.filter.call(document.querySelectorAll("[data-focus-key]"), function (node) {
      return node.dataset.focusKey === key && !isGone(node);
    })[0];
    // 同じ部品がもうないとき(外した条件の札など)は、結果の件数の見出しへ
    (same || $("results-title")).focus({ preventScroll: true });
  }

  // ---------- 条件の欄 ----------
  function toggle(list, id) {
    var i = list.indexOf(id);
    if (i === -1) list.push(id); else list.splice(i, 1);
  }

  function renderFacets() {
    var counts = Logic.facetCounts(state.companies, state.filters, state.latest);
    var box = $("facet-groups");
    var opened = {};
    Array.prototype.forEach.call(box.querySelectorAll("details"), function (d) { opened[d.dataset.key] = d.open; });
    box.textContent = "";

    var groups = Logic.FACETS.map(function (f) {
      return { key: f.key, label: f.label, options: f.options.map(function (o) { return { id: o.id, label: o.label }; }) };
    });
    groups.push({ key: "ind", label: "業種", options: Logic.industries(state.companies).map(function (name) { return { id: name, label: name }; }) });

    groups.forEach(function (group) {
      var details = el("details", "facet");
      details.dataset.key = group.key;
      details.open = opened[group.key] === undefined ? true : opened[group.key];
      var summary = mark(el("summary", "", group.label), "group:" + group.key);
      var chosen = state.filters[group.key].length;
      if (chosen) summary.appendChild(el("span", "chosen", chosen + "件選択"));
      details.appendChild(summary);
      group.options.forEach(function (option) {
        var n = counts[group.key][option.id] || 0;
        var checked = state.filters[group.key].indexOf(option.id) !== -1;
        var label = el("label", "check" + (n === 0 && !checked ? " is-zero" : ""));
        var input = mark(document.createElement("input"), "facet:" + group.key + ":" + option.id);
        input.type = "checkbox";
        input.checked = checked;
        input.addEventListener("change", function () {
          toggle(state.filters[group.key], option.id);
          state.page = 1;
          update();
        });
        label.appendChild(input);
        label.appendChild(el("span", "", option.label));
        label.appendChild(el("span", "n", String(n)));
        details.appendChild(label);
      });
      box.appendChild(details);
    });

    $("only-new").checked = state.filters.onlyNew;
    $("count-new").textContent = String(Logic.filterCompanies(state.companies, state.filters, state.latest, "onlyNew")
      .filter(isNew).length);
    document.querySelector(".only-new").hidden = isFirstRun();
  }

  // ---------- いまの条件を、文と札で見せる ----------
  function renderSentence(total) {
    var parts = [];
    Logic.FACETS.forEach(function (f) {
      var labels = f.options.filter(function (o) { return state.filters[f.key].indexOf(o.id) !== -1; }).map(function (o) { return o.label; });
      if (labels.length) parts.push(f.label + "が " + labels.join("・"));
    });
    if (state.filters.ind.length) parts.push("業種が " + state.filters.ind.join("・"));
    if (state.filters.q.trim()) parts.push("「" + state.filters.q.trim() + "」を含む");
    if (state.filters.onlyNew) parts.push("今回新しく加わった");

    var text = $("sentence-text");
    text.textContent = "";
    text.appendChild(el("span", "sentence-list", state.list.name));
    text.appendChild(document.createTextNode(parts.length ? " のうち、" : " の会社は"));
    parts.forEach(function (part, i) {
      text.appendChild(el("b", "", part));
      text.appendChild(document.createTextNode(i < parts.length - 1 ? "、" : " の会社は"));
    });
    $("count").textContent = total.toLocaleString("ja-JP");
    $("sentence-base").textContent = "リスト全体は " + state.companies.length + "社。" +
      (state.list.conditions ? "集めた条件: " + state.list.conditions : "") +
      Logic.listNotes(state.list).map(function (note) { return "(" + note + ")"; }).join("");
  }

  function renderActive() {
    var chips = Logic.activeChips(state.filters);
    var list = $("active");
    list.textContent = "";
    chips.forEach(function (chip) {
      var li = el("li");
      var button = el("button", "chip");
      button.type = "button";
      button.appendChild(el("span", "", chip.label));
      button.appendChild(el("span", "chip-x", "×"));
      button.setAttribute("aria-label", chip.label + " の条件を外す");
      button.addEventListener("click", function () {
        state.filters = Logic.removeChip(state.filters, chip);
        $("search").value = state.filters.q;
        state.page = 1;
        update();
      });
      li.appendChild(button);
      list.appendChild(li);
    });
    if (chips.length) {
      var li = el("li");
      var clear = el("button", "link", "条件をクリア");
      clear.type = "button";
      clear.addEventListener("click", clearAll);
      li.appendChild(clear);
      list.appendChild(li);
    }
    list.hidden = chips.length === 0;
    $("clear-side").hidden = chips.length === 0;
    $("active-count").textContent = chips.length ? "(" + chips.length + ")" : "";
  }

  function clearAll() {
    state.filters = Logic.emptyFilters();
    $("search").value = "";
    state.page = 1;
    update();
  }

  // ---------- 表 ----------
  var CELLS = {
    location: function (c) { return c.location || "—"; },
    industry: function (c) { return c.industries.join("・") || "—"; },
    employees: function (c) { return c.employees === null ? "—" : c.employees.toLocaleString("ja-JP") + "人"; },
    founded: function (c) { return c.founded ? c.founded.slice(0, 4) + "年" : "—"; },
    capital: function (c) { return Logic.money(c.capital); },
    number: function (c) { return c.number || "—"; },
    added: function (c) { return shortDate(c.added); }
  };
  var NUMERIC = { employees: true, founded: true, capital: true };

  function visibleColumns() {
    return Logic.COLUMNS.filter(function (col) { return !col.fixed && state.columns.indexOf(col.key) !== -1; });
  }

  function buildDetail(company, span) {
    var tr = el("tr", "detail-row");
    var td = el("td");
    td.colSpan = span;
    var dl = el("dl", "detail");
    var source = state.index.mode === "gbizinfo" ? "gBizINFO" : "gBizINFO(見本のため架空の値)";
    var site = el("span", "", "—");
    if (isSafeUrl(company.url)) { site = link(company.url, company.url); }
    [
      ["法人番号", company.number || "—", "国税庁が法人ごとに付ける13桁の番号"],
      ["所在地", company.location || "—", ""],
      ["業種", company.industries.join("・") || "—", ""],
      ["事業の内容", company.summary || "—", ""],
      ["設立", company.founded ? shortDate(company.founded) : "—", ""],
      ["資本金", Logic.money(company.capital), ""],
      ["従業員数", company.employees === null ? "—" : company.employees.toLocaleString("ja-JP") + "人", "取得元に届け出のある人数"],
      ["Webサイト", site, ""],
      ["リストに加わった日", shortDate(company.added), isNew(company) ? "今回の更新で加わりました" : ""]
    ].forEach(function (item) {
      var div = el("div");
      div.appendChild(el("dt", "", item[0]));
      var dd = el("dd");
      if (item[1] && item[1].nodeType) dd.appendChild(item[1]); else dd.textContent = item[1];
      if (item[2]) dd.appendChild(el("small", "", item[2]));
      div.appendChild(dd);
      dl.appendChild(div);
    });
    td.appendChild(dl);
    var note = el("p", "detail-source", "出典: " + source + " / 取得日: " + (state.index.updated_at || "").slice(0, 10) + "。「—」は、取得元に記載のない項目です。");
    if (isSafeUrl(company.detail)) {
      note.appendChild(document.createTextNode(" "));
      note.appendChild(link("gBizINFOでこの会社を見る", company.detail));
    }
    td.appendChild(note);
    tr.appendChild(td);
    return tr;
  }

  function renderTable(pageData) {
    var columns = visibleColumns();
    var head = $("thead");
    head.textContent = "";
    var hr = el("tr");
    hr.appendChild(el("th", "", "法人名")).scope = "col";
    columns.forEach(function (col) {
      var th = el("th", "col-" + col.key + (NUMERIC[col.key] ? " num" : ""), col.label);
      th.scope = "col";
      hr.appendChild(th);
    });
    head.appendChild(hr);

    var body = $("rows");
    body.textContent = "";
    pageData.items.forEach(function (company) {
      var open = state.open === company.number;
      var tr = el("tr", "company" + (open ? " is-open" : ""));
      var th = el("th");
      th.scope = "row";
      var button = mark(el("button", "name"), "company:" + company.number);
      button.type = "button";
      button.setAttribute("aria-expanded", String(open));
      button.appendChild(el("span", "name-text", company.name));
      if (isNew(company)) button.appendChild(el("span", "new", "新着"));
      button.addEventListener("click", function () {
        state.open = open ? null : company.number;
        keepFocus(function () { renderTable(pageData); });
      });
      th.appendChild(button);
      th.appendChild(el("span", "summary", company.summary));
      tr.appendChild(th);
      columns.forEach(function (col) {
        var td = el("td", "col-" + col.key + (NUMERIC[col.key] ? " num" : ""), CELLS[col.key](company));
        td.dataset.label = col.label;
        tr.appendChild(td);
      });
      body.appendChild(tr);
      if (open) body.appendChild(buildDetail(company, columns.length + 1));
    });
    $("table").hidden = pageData.total === 0;
  }

  function renderPager(pageData) {
    var box = $("pager-buttons");
    box.textContent = "";
    $("pager").hidden = pageData.total === 0;
    $("size").value = String(state.size);
    if (pageData.pages <= 1) return;
    var add = function (label, page, current, disabled) {
      var b = mark(el("button", current ? "is-current" : "", label), "page:" + label);
      b.type = "button";
      b.disabled = !!disabled;
      if (current) b.setAttribute("aria-current", "page");
      b.addEventListener("click", function () {
        state.page = page;
        state.open = null;
        update();
        $("results-title").scrollIntoView({ block: "start" });
      });
      box.appendChild(b);
    };
    add("前へ", pageData.page - 1, false, pageData.page === 1);
    for (var p = 1; p <= pageData.pages; p++) add(String(p), p, p === pageData.page);
    add("次へ", pageData.page + 1, false, pageData.page === pageData.pages);
  }

  function renderNone(total) {
    $("none").hidden = total > 0;
    if (total > 0) return;
    var list = $("none-list");
    list.textContent = "";
    var options = Logic.relaxations(state.companies, state.filters, state.latest);
    $("none-lead").hidden = options.length === 0;
    options.slice(0, 5).forEach(function (item) {
      var li = el("li");
      var b = el("button", "link", "「" + item.chip.label + "」を外す");
      b.type = "button";
      b.addEventListener("click", function () {
        state.filters = Logic.removeChip(state.filters, item.chip);
        $("search").value = state.filters.q;
        update();
      });
      li.appendChild(b);
      li.appendChild(document.createTextNode(" → " + item.count + "社"));
      list.appendChild(li);
    });
  }

  function renderColumns() {
    var box = $("columns");
    box.textContent = "";
    Logic.COLUMNS.forEach(function (col) {
      if (col.fixed) return;
      var label = el("label", "check");
      var input = mark(document.createElement("input"), "column:" + col.key);
      input.type = "checkbox";
      input.checked = state.columns.indexOf(col.key) !== -1;
      input.addEventListener("change", function () { toggle(state.columns, col.key); update(); });
      label.appendChild(input);
      label.appendChild(el("span", "", col.label));
      box.appendChild(label);
    });
  }

  function renderLog() {
    var list = $("log-list");
    list.textContent = "";
    additions().slice(0, 6).forEach(function (entry) {
      var li = el("li");
      li.appendChild(el("time", "", shortDate(entry.date)));
      var body = el("div");
      if (entry.first) {
        body.appendChild(el("p", "log-what", "リストを作成(" + entry.companies.length + "社)"));
      } else {
        body.appendChild(el("p", "log-what", entry.companies.length + "社が加わりました"));
        body.appendChild(el("p", "log-names", entry.companies.map(function (c) { return c.name; }).join("、")));
      }
      li.appendChild(body);
      list.appendChild(li);
    });
  }

  function shown() {
    return Logic.sortCompanies(Logic.filterCompanies(state.companies, state.filters, state.latest), state.sort);
  }

  // 条件が変わるたびに、数・札・表・URLをまとめて作り直す(数え上げの演出はしない。数はすぐに一致させる)
  function update() { keepFocus(render); }

  function render() {
    var all = shown();
    var pageData = Logic.paginate(all, state.page, state.size);
    state.page = pageData.page;
    renderSentence(all.length);
    $("total").textContent = all.length.toLocaleString("ja-JP") + "社";
    $("range").textContent = all.length ? "中 " + pageData.from + "〜" + pageData.to + "社を表示" : "";
    renderFacets();
    renderActive();
    renderColumns();
    renderTable(pageData);
    renderPager(pageData);
    renderNone(all.length);
    var query = Logic.toQuery({ list: state.list.id, filters: state.filters, sort: state.sort, size: state.size, page: state.page });
    history.replaceState(null, "", location.pathname + (query ? "?" + query : ""));
  }

  function download(name, text) {
    var url = URL.createObjectURL(new Blob([text], { type: "text/csv;charset=utf-8" }));
    var a = document.createElement("a");
    a.href = url;
    a.download = name;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(function () { URL.revokeObjectURL(url); }, 1000);
  }

  var lastRequest = 0;

  function selectList(list, keep) {
    var request = ++lastRequest;
    if (!state.list) state.list = list;
    return fetch("data/" + list.file, { cache: "no-cache" }).then(function (r) {
      if (!r.ok) throw new Error(list.file + ": " + r.status);
      return r.text();
    }).then(function (text) {
      // 続けて別のリストが選ばれていたら、遅れて届いた方は使わない
      if (request !== lastRequest) return;
      // 名前と中身が食いちがわないよう、読み込めてから切りかえる
      state.list = list;
      Array.prototype.forEach.call($("list-tabs").children, function (tab) {
        tab.setAttribute("aria-pressed", String(tab.dataset.id === list.id));
      });
      state.companies = Logic.toCompanies(text);
      state.latest = Logic.newDate(list, state.companies);
      if (!keep) {
        state.filters = Logic.emptyFilters();
        state.page = 1;
        $("search").value = "";
      }
      // 別のリストの業種が条件に残っていたら外す
      var names = Logic.industries(state.companies);
      state.filters.ind = state.filters.ind.filter(function (name) { return names.indexOf(name) !== -1; });
      state.open = null;
      var link = $("download");
      link.href = "data/" + list.file;
      link.download = list.id + ".csv";
      renderLog();
      update();
    }).catch(function (error) { if (request === lastRequest) showError(error); });
  }

  function showError(error) {
    console.error(error);
    $("content").hidden = true;
    $("load-error").hidden = false;
  }

  function bind() {
    $("search").addEventListener("input", function (event) { state.filters.q = event.target.value; state.page = 1; update(); });
    $("sort").addEventListener("change", function (event) { state.sort = event.target.value; state.page = 1; update(); });
    $("size").addEventListener("change", function (event) { state.size = Number(event.target.value); state.page = 1; update(); });
    $("only-new").addEventListener("change", function (event) { state.filters.onlyNew = event.target.checked; state.page = 1; update(); });
    $("clear-side").addEventListener("click", clearAll);
    $("clear-none").addEventListener("click", clearAll);
    $("facets-open").addEventListener("click", function () { document.body.classList.add("show-facets"); $("facets").scrollIntoView({ block: "start" }); });
    $("facets-close").addEventListener("click", function () { document.body.classList.remove("show-facets"); $("results-title").scrollIntoView({ block: "start" }); });
    $("save-shown").addEventListener("click", function () {
      download(state.list.id + "-filtered.csv", Logic.toCsv(shown(), state.columns));
    });
  }

  function renderCredit(index) {
    if (index.mode !== "gbizinfo") return;
    var credit = $("credit");
    credit.appendChild(document.createTextNode("出典:「"));
    credit.appendChild(link("Gビズインフォ", "https://info.gbiz.go.jp/"));
    credit.appendChild(document.createTextNode("」(経済産業省)(https://info.gbiz.go.jp/)を加工して作成"));
  }

  fetch("data/lists.json", { cache: "no-cache" }).then(function (r) {
    if (r.status === 404) return { lists: [] };
    if (!r.ok) throw new Error("lists.json: " + r.status);
    return r.json();
  }).then(function (index) {
    state.index = index;
    state.lists = index.lists || [];
    if (!state.lists.length) {
      $("updated").textContent = "";
      $("no-data").hidden = false;
      return;
    }
    $("updated").textContent = index.updated_at ? "最終更新 " + index.updated_at + "(毎週1回更新)" : "";
    $("sample-banner").hidden = index.mode !== "sample";
    if (index.failed && index.failed.length) {
      var banner = $("failure-banner");
      banner.textContent = "前回の更新で " + index.failed.length + "件のリストを更新できませんでした:" +
        index.failed.map(function (f) { return f.name; }).join("、");
      banner.hidden = false;
    }
    renderCredit(index);

    var tabs = $("list-tabs");
    state.lists.forEach(function (list) {
      var tab = el("button", "tab");
      tab.type = "button";
      tab.dataset.id = list.id;
      tab.appendChild(el("span", "tab-name", list.name));
      tab.appendChild(el("span", "tab-count", list.count + "社" + (list.new_count ? "・新着 " + list.new_count : "")));
      tab.addEventListener("click", function () { selectList(list, false); });
      tabs.appendChild(tab);
    });

    // URLに条件が載っていれば、そこから始める
    var saved = Logic.fromQuery(location.search);
    var start = state.lists.filter(function (l) { return l.id === saved.list; })[0] || state.lists[0];
    state.filters = saved.filters;
    state.sort = saved.sort;
    state.size = saved.size;
    state.page = saved.page;
    $("content").hidden = false;
    $("search").value = state.filters.q;
    $("sort").value = state.sort;
    bind();
    return selectList(start, true);
  }).catch(showError);
})();
