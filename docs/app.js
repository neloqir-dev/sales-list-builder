// 一覧画面:data/lists.json と、リストごとのCSVを読み込んで表示する
(function () {
  "use strict";

  var state = { index: null, list: null, companies: [], query: "", industry: "", sort: "added", onlyNew: false,
    minEmployees: 0, foundedFrom: 0 };

  function parseCsv(text) {
    var rows = [];
    var row = [];
    var field = "";
    var quoted = false;
    for (var i = 0; i < text.length; i++) {
      var c = text[i];
      if (quoted) {
        if (c === '"' && text[i + 1] === '"') { field += '"'; i++; }
        else if (c === '"') { quoted = false; }
        else { field += c; }
      } else if (c === '"') {
        quoted = true;
      } else if (c === ",") {
        row.push(field); field = "";
      } else if (c === "\n" || c === "\r") {
        if (c === "\r" && text[i + 1] === "\n") i++;
        row.push(field); field = "";
        if (row.length > 1 || row[0] !== "") rows.push(row);
        row = [];
      } else {
        field += c;
      }
    }
    if (field !== "" || row.length) { row.push(field); rows.push(row); }
    return rows;
  }

  function toCompanies(text, list) {
    var rows = parseCsv(text.replace(/^﻿/, ""));
    var head = rows.shift() || [];
    return rows.map(function (r) {
      var item = {};
      head.forEach(function (name, i) { item[name] = r[i] || ""; });
      return {
        number: item["法人番号"],
        name: item["法人名"],
        location: item["所在地"],
        industry: item["業種"],
        summary: item["事業概要"],
        founded: item["設立"],
        capital: item["資本金"] === "" ? null : Number(item["資本金"]),
        employees: item["従業員数"] === "" ? null : Number(item["従業員数"]),
        url: item["Webサイト"],
        added: item["追加日"],
        detail: item["詳細ページ"],
        isNew: list.new_count > 0 && item["追加日"] === state.index.today
      };
    });
  }

  function el(tag, className, text) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function isSafeUrl(url) { return /^https?:\/\//.test(url); }

  function money(value) {
    if (value === null) return "";
    if (value >= 100000000) return (Math.round(value / 10000000) / 10).toLocaleString("ja-JP") + "億円";
    if (value >= 10000) return Math.round(value / 10000).toLocaleString("ja-JP") + "万円";
    return value.toLocaleString("ja-JP") + "円";
  }

  function shortDate(iso) {
    var p = iso.split("-");
    return p.length === 3 ? Number(p[1]) + "/" + Number(p[2]) : iso;
  }

  function link(text, url) {
    var a = el("a", "", text);
    a.href = url;
    a.target = "_blank";
    a.rel = "noopener noreferrer";
    return a;
  }

  function cell(text, label, className) {
    var td = el("td", className || "", text);
    if (!text) td.classList.add("is-empty");
    td.setAttribute("data-label", label);
    return td;
  }

  function buildRow(company) {
    var tr = document.createElement("tr");

    var main = document.createElement("td");
    var name = el("div", "company-name", company.name);
    if (company.isNew) name.appendChild(el("span", "badge badge-new", "新着"));
    main.appendChild(name);
    if (company.summary) main.appendChild(el("div", "summary", company.summary));
    var links = el("div", "company-links");
    if (isSafeUrl(company.url)) links.appendChild(link("Webサイト", company.url));
    if (isSafeUrl(company.detail)) links.appendChild(link("Gビズインフォで見る", company.detail));
    if (links.children.length) main.appendChild(links);
    tr.appendChild(main);

    tr.appendChild(cell(company.location, "所在地"));
    tr.appendChild(cell(company.industry, "業種"));
    tr.appendChild(cell(company.founded ? company.founded.slice(0, 4) + "年" : "", "設立", "num"));
    tr.appendChild(cell(money(company.capital), "資本金", "num"));
    tr.appendChild(cell(company.employees === null ? "" : company.employees.toLocaleString("ja-JP") + "人", "従業員数", "num"));
    tr.appendChild(cell(shortDate(company.added), "追加日", "num"));
    return tr;
  }

  var sorters = {
    added: function (a, b) { return b.added.localeCompare(a.added) || a.name.localeCompare(b.name, "ja"); },
    founded: function (a, b) { return b.founded.localeCompare(a.founded); },
    employees: function (a, b) { return (b.employees === null ? -1 : b.employees) - (a.employees === null ? -1 : a.employees); },
    capital: function (a, b) { return (b.capital === null ? -1 : b.capital) - (a.capital === null ? -1 : a.capital); },
    name: function (a, b) { return a.name.localeCompare(b.name, "ja"); }
  };

  function visibleCompanies() {
    var query = state.query.trim().toLowerCase();
    return state.companies.filter(function (c) {
      if (state.onlyNew && !c.isNew) return false;
      if (state.minEmployees && (c.employees === null || c.employees < state.minEmployees)) return false;
      if (state.foundedFrom && (!c.founded || Number(c.founded.slice(0, 4)) < state.foundedFrom)) return false;
      if (state.industry && c.industry.split("・").indexOf(state.industry) === -1) return false;
      if (!query) return true;
      return (c.name + " " + c.location + " " + c.summary).toLowerCase().indexOf(query) !== -1;
    }).sort(sorters[state.sort]);
  }

  function render() {
    var body = document.getElementById("rows");
    body.textContent = "";
    var shown = visibleCompanies();
    shown.forEach(function (company) { body.appendChild(buildRow(company)); });
    document.getElementById("shown").textContent =
      shown.length.toLocaleString("ja-JP") + "社を表示中(全 " + state.companies.length.toLocaleString("ja-JP") + "社)";
    document.getElementById("empty").hidden = shown.length > 0;
    document.dispatchEvent(new CustomEvent("list:changed", { detail: { shown: shown.length, total: state.companies.length } }));
    document.querySelector(".table-wrap").hidden = shown.length === 0;
  }

  function setTile(id, count, unit) {
    var node = document.getElementById(id);
    node.textContent = String(count);
    node.appendChild(el("small", "", unit));
  }

  function fillIndustries() {
    var select = document.getElementById("industry");
    var names = {};
    state.companies.forEach(function (c) {
      c.industry.split("・").forEach(function (name) { if (name) names[name] = true; });
    });
    select.textContent = "";
    select.appendChild(new Option("すべて", ""));
    Object.keys(names).sort().forEach(function (name) { select.appendChild(new Option(name, name)); });
    state.industry = "";
  }

  function selectList(list) {
    state.list = list;
    document.querySelectorAll("#list-tabs .chip").forEach(function (chip) {
      chip.setAttribute("aria-pressed", String(chip.dataset.id === list.id));
    });
    document.getElementById("conditions").textContent = "条件: " + list.conditions;
    var download = document.getElementById("download");
    download.href = "data/" + list.file;
    download.setAttribute("download", list.id + ".csv");

    return fetch("data/" + list.file, { cache: "no-cache" }).then(function (r) {
      if (!r.ok) throw new Error(list.file + ": " + r.status);
      return r.text();
    }).then(function (text) {
      state.companies = toCompanies(text, list);
      setTile("tile-total", state.companies.length, "社");
      setTile("tile-new", state.companies.filter(function (c) { return c.isNew; }).length, "社");
      setTile("tile-pending", list.pending || 0, "社");
      fillIndustries();
      render();
    });
  }

  function showError(error) {
    console.error(error);
    document.getElementById("updated").textContent = "";
    document.getElementById("content").hidden = true;
    document.getElementById("load-error").hidden = false;
  }

  function bindControls() {
    document.getElementById("search").addEventListener("input", function (event) {
      state.query = event.target.value;
      render();
    });
    document.getElementById("industry").addEventListener("change", function (event) {
      state.industry = event.target.value;
      render();
    });
    document.getElementById("sort").addEventListener("change", function (event) {
      state.sort = event.target.value;
      render();
    });
    document.getElementById("only-new").addEventListener("click", function (event) {
      state.onlyNew = !state.onlyNew;
      event.currentTarget.setAttribute("aria-pressed", String(state.onlyNew));
      render();
    });
  }

  function renderCredit(index) {
    if (index.mode !== "gbizinfo") return;
    var credit = document.getElementById("credit");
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
    var lists = index.lists || [];
    if (!lists.length) {
      document.getElementById("updated").textContent = "";
      document.getElementById("no-data").hidden = false;
      return;
    }
    document.getElementById("updated").textContent = index.updated_at ? "最終更新 " + index.updated_at + "(毎週1回更新)" : "";
    document.getElementById("sample-banner").hidden = index.mode !== "sample";
    if (index.failed && index.failed.length) {
      var banner = document.getElementById("failure-banner");
      banner.textContent = "前回の更新で " + index.failed.length + "件のリストを更新できませんでした:" +
        index.failed.map(function (f) { return f.name; }).join("、");
      banner.hidden = false;
    }
    renderCredit(index);

    var tabs = document.getElementById("list-tabs");
    lists.forEach(function (list) {
      var chip = el("button", "chip", list.name);
      chip.type = "button";
      chip.dataset.id = list.id;
      chip.setAttribute("aria-pressed", "false");
      chip.addEventListener("click", function () { selectList(list).catch(showError); });
      tabs.appendChild(chip);
    });
    tabs.hidden = lists.length < 2;
    document.getElementById("content").hidden = false;
    bindControls();
    // 条件を変えるデモ用の入口
    window.ListApp = {
      setFilter: function (key, value) { state[key] = value; render(); }
    };
    return selectList(lists[0]).then(function () {
      document.dispatchEvent(new CustomEvent("app:ready"));
    });
  }).catch(showError);
})();
