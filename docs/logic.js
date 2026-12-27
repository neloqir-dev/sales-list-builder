// 画面とテストの両方から使う、絞り込みと並べ替えの部分。
// ブラウザでは window.ListLogic、Node.js では require で読み込む。
(function (root, factory) {
  if (typeof module === "object" && module.exports) module.exports = factory();
  else root.ListLogic = factory();
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";

  function parseCsv(text) {
    var rows = [], row = [], field = "", quoted = false;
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

  // CSVでは、記号で始まる文字に「'」を付けてある(表計算ソフトで式として動かないように)。画面では外す
  function plain(value) { return value.replace(/^'(?=[=+\-@\t\r\n])/, ""); }

  function toCompanies(text) {
    var rows = parseCsv(text.replace(/^﻿/, ""));
    var head = rows.shift() || [];
    return rows.map(function (r) {
      var item = {};
      head.forEach(function (name, i) { item[name] = plain(r[i] || ""); });
      return {
        number: item["法人番号"],
        name: item["法人名"],
        location: item["所在地"],
        industries: splitIndustries(item["業種"]),
        summary: item["事業概要"],
        founded: item["設立"],
        capital: item["資本金"] === "" ? null : Number(item["資本金"]),
        employees: item["従業員数"] === "" ? null : Number(item["従業員数"]),
        url: item["Webサイト"],
        added: item["追加日"],
        detail: item["詳細ページ"]
      };
    });
  }

  function year(company) { return company.founded ? Number(company.founded.slice(0, 4)) : null; }

  // 条件の選択肢。数で選ぶものは「幅」で持つ(下限以上、上限未満。null は制限なし)
  var FACETS = [
    {
      key: "emp", label: "従業員数", value: function (c) { return c.employees; },
      options: [
        { id: "1", label: "9人以下", min: null, max: 10 },
        { id: "10", label: "10〜29人", min: 10, max: 30 },
        { id: "30", label: "30〜49人", min: 30, max: 50 },
        { id: "50", label: "50〜99人", min: 50, max: 100 },
        { id: "100", label: "100人以上", min: 100, max: null }
      ]
    },
    {
      key: "founded", label: "設立", value: year,
      options: [
        { id: "1999", label: "1999年以前", min: null, max: 2000 },
        { id: "2000", label: "2000〜2009年", min: 2000, max: 2010 },
        { id: "2010", label: "2010〜2019年", min: 2010, max: 2020 },
        { id: "2020", label: "2020年以降", min: 2020, max: null }
      ]
    },
    {
      key: "cap", label: "資本金", value: function (c) { return c.capital; },
      options: [
        { id: "0", label: "500万円未満", min: null, max: 5000000 },
        { id: "500", label: "500万〜1,000万円未満", min: 5000000, max: 10000000 },
        { id: "1000", label: "1,000万〜5,000万円未満", min: 10000000, max: 50000000 },
        { id: "5000", label: "5,000万円以上", min: 50000000, max: null }
      ]
    }
  ];

  function facet(key) { return FACETS.filter(function (f) { return f.key === key; })[0]; }

  function inRange(value, option) {
    if (value === null || value === undefined) return false;
    return (option.min === null || value >= option.min) && (option.max === null || value < option.max);
  }

  function emptyFilters() { return { emp: [], founded: [], cap: [], ind: [], q: "", onlyNew: false }; }

  function normalize(text) { return String(text || "").toLowerCase().replace(/[\s　]+/g, ""); }

  // 1つの条件に当てはまるか。同じ条件の中で複数選んだときは「どれか」に当てはまればよい
  function passes(company, filters, key, latest) {
    if (key === "ind") {
      return !filters.ind.length || company.industries.some(function (name) { return filters.ind.indexOf(name) !== -1; });
    }
    if (key === "q") {
      var q = normalize(filters.q);
      return !q || normalize(company.name + company.location + company.summary + company.number).indexOf(q) !== -1;
    }
    if (key === "onlyNew") return !filters.onlyNew || (!!latest && company.added === latest);
    var selected = filters[key];
    if (!selected.length) return true;
    var f = facet(key), value = f.value(company);
    return f.options.some(function (option) { return selected.indexOf(option.id) !== -1 && inRange(value, option); });
  }

  var KEYS = ["emp", "founded", "cap", "ind", "q", "onlyNew"];

  // latest は、今回の更新で会社が加わった日(newDate の値。「新しく加わった会社だけ」の条件に使う)
  function filterCompanies(companies, filters, latest, skip) {
    return companies.filter(function (company) {
      return KEYS.every(function (key) { return key === skip || passes(company, filters, key, latest); });
    });
  }

  // 選択肢ごとの件数。その条件だけを外した状態で数えるので、「これを選ぶと何社になるか」が分かる
  function facetCounts(companies, filters, latest) {
    var out = {};
    FACETS.forEach(function (f) {
      var base = filterCompanies(companies, filters, latest, f.key);
      out[f.key] = {};
      f.options.forEach(function (option) {
        out[f.key][option.id] = base.filter(function (c) { return inRange(f.value(c), option); }).length;
      });
    });
    var baseInd = filterCompanies(companies, filters, latest, "ind");
    out.ind = {};
    industries(companies).forEach(function (name) {
      out.ind[name] = baseInd.filter(function (c) { return c.industries.indexOf(name) !== -1; }).length;
    });
    return out;
  }

  // 業種の欄は「・」でつないである。名前そのものに「・」が入る業種は、切らずに1つとして扱う
  var DOTTED_INDUSTRIES = ["電気・ガス・熱供給・水道業", "学術研究、専門・技術サービス業"];
  function splitIndustries(text) {
    if (!text) return [];
    var kept = String(text);
    DOTTED_INDUSTRIES.forEach(function (name, i) { kept = kept.split(name).join("\u0000" + i + "\u0000"); });
    return kept.split("・").map(function (part) {
      return part.replace(/\u0000(\d+)\u0000/g, function (_, i) { return DOTTED_INDUSTRIES[Number(i)]; });
    }).filter(function (part) { return part !== ""; });
  }

  function industries(companies) {
    var seen = {};
    companies.forEach(function (c) { c.industries.forEach(function (name) { seen[name] = true; }); });
    return Object.keys(seen).sort(function (a, b) { return a.localeCompare(b, "ja"); });
  }

  // 選んでいる条件を、札にして並べるための一覧
  function activeChips(filters) {
    var chips = [];
    FACETS.forEach(function (f) {
      f.options.forEach(function (option) {
        if (filters[f.key].indexOf(option.id) !== -1) chips.push({ key: f.key, id: option.id, label: f.label + " " + option.label });
      });
    });
    filters.ind.forEach(function (name) { chips.push({ key: "ind", id: name, label: "業種 " + name }); });
    if (filters.q.trim()) chips.push({ key: "q", id: "", label: "「" + filters.q.trim() + "」を含む" });
    if (filters.onlyNew) chips.push({ key: "onlyNew", id: "", label: "新しく加わった会社だけ" });
    return chips;
  }

  function removeChip(filters, chip) {
    var next = JSON.parse(JSON.stringify(filters));
    if (chip.key === "q") next.q = "";
    else if (chip.key === "onlyNew") next.onlyNew = false;
    else next[chip.key] = next[chip.key].filter(function (id) { return id !== chip.id; });
    return next;
  }

  // 0社になったときに、「この条件を外すと何社」を出す
  function relaxations(companies, filters, latest) {
    return activeChips(filters).map(function (chip) {
      return { chip: chip, count: filterCompanies(companies, removeChip(filters, chip), latest).length };
    }).filter(function (item) { return item.count > 0; }).sort(function (a, b) { return b.count - a.count; });
  }

  // 数が分からない会社は、数で並べるときは最後に回す
  function numberDesc(get) {
    return function (a, b) {
      var x = get(a), y = get(b);
      if (x === null && y === null) return 0;
      if (x === null) return 1;
      if (y === null) return -1;
      return y - x;
    };
  }

  var SORTS = {
    added: function (a, b) { return (a.added < b.added ? 1 : a.added > b.added ? -1 : 0) || a.name.localeCompare(b.name, "ja"); },
    founded: function (a, b) { return a.founded < b.founded ? 1 : a.founded > b.founded ? -1 : 0; },
    employees: numberDesc(function (c) { return c.employees; }),
    capital: numberDesc(function (c) { return c.capital; }),
    name: function (a, b) { return a.name.localeCompare(b.name, "ja"); }
  };

  function sortCompanies(companies, key) { return companies.slice().sort(SORTS[key] || SORTS.added); }

  function paginate(items, page, size) {
    var pages = Math.max(1, Math.ceil(items.length / size));
    var current = Math.min(Math.max(1, page), pages);
    var start = (current - 1) * size;
    return {
      items: items.slice(start, start + size), page: current, pages: pages,
      from: items.length ? start + 1 : 0, to: Math.min(start + size, items.length), total: items.length
    };
  }

  // いつ、どの会社がリストに加わったか(新しい順)。created はリストを作った日。分からなければ最初の日とみなす
  function additions(companies, created) {
    var byDate = {};
    companies.forEach(function (c) { if (c.added) (byDate[c.added] = byDate[c.added] || []).push(c); });
    var dates = Object.keys(byDate).sort();
    return dates.map(function (date, index) {
      return { date: date, first: created ? date === created : index === 0, companies: byDate[date].sort(SORTS.name) };
    }).reverse();
  }

  function latestDate(companies) {
    return companies.reduce(function (max, c) { return c.added > max ? c.added : max; }, "");
  }

  // 今回の更新で加わった会社の追加日。今回の新着がなければ空(前の回に加わった会社を「新しい」と言わない)
  function newDate(list, companies) { return list.new_count > 0 ? latestDate(companies) : ""; }

  // 載せていない会社があるときの、リストごとの断り書き
  function listNotes(list) {
    var n = function (value) { return Number(value).toLocaleString("ja-JP"); };
    var notes = [];
    if (list.pending) notes.push("詳しい情報を取得中の会社が、ほかに " + n(list.pending) + "社あります");
    if (list.unavailable) notes.push("取得元から情報を取れなかった会社が " + n(list.unavailable) + "社あります");
    if (list.searched) notes.push("検索結果が多いため、先頭の " + n(list.searched) + "社だけを調べています");
    if (list.over_limit) notes.push("載せる数の上限をこえた " + n(list.over_limit) + "社は、載せていません");
    return notes;
  }

  function money(value) {
    if (value === null || value === undefined) return "—";
    if (value >= 100000000) return (value / 100000000).toLocaleString("ja-JP", { maximumFractionDigits: 1 }) + "億円";
    if (value >= 10000) return (value / 10000).toLocaleString("ja-JP") + "万円";
    return value.toLocaleString("ja-JP") + "円";
  }

  var COLUMNS = [
    { key: "name", label: "法人名", fixed: true, csv: function (c) { return c.name; } },
    { key: "location", label: "所在地", on: true, csv: function (c) { return c.location; } },
    { key: "industry", label: "業種", on: true, csv: function (c) { return c.industries.join("・"); } },
    { key: "employees", label: "従業員数", on: true, csv: function (c) { return c.employees === null ? "" : String(c.employees); } },
    { key: "founded", label: "設立", on: true, csv: function (c) { return c.founded; } },
    { key: "capital", label: "資本金", on: false, csv: function (c) { return c.capital === null ? "" : String(c.capital); } },
    { key: "number", label: "法人番号", on: false, csv: function (c) { return c.number; } },
    { key: "added", label: "加わった日", on: false, csv: function (c) { return c.added; } }
  ];

  function toCsv(companies, keys) {
    var columns = COLUMNS.filter(function (col) { return col.fixed || keys.indexOf(col.key) !== -1; });
    var cell = function (value) {
      var s = String(value == null ? "" : value);
      // 表計算ソフトで式として動かないよう、記号で始まる文字には ' を付ける
      if (/^[=+\-@\t\r\n]/.test(s) && !/^-\d+(\.\d+)?$/.test(s)) s = "'" + s;
      return /[",\n\r]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
    };
    var lines = [columns.map(function (col) { return cell(col.label); }).join(",")];
    companies.forEach(function (c) { lines.push(columns.map(function (col) { return cell(col.csv(c)); }).join(",")); });
    return "﻿" + lines.join("\n") + "\n";
  }

  // 条件をURLに載せる・URLから戻す(同じURLを開けば、同じ結果になる)
  function toQuery(state) {
    var parts = [];
    var add = function (key, value) { if (value !== "" && value !== null && value !== undefined) parts.push(key + "=" + encodeURIComponent(value)); };
    add("list", state.list);
    ["emp", "founded", "cap"].forEach(function (key) { add(key, state.filters[key].join(".")); });
    add("ind", state.filters.ind.join("|"));
    add("q", state.filters.q.trim());
    if (state.filters.onlyNew) add("new", "1");
    if (state.sort && state.sort !== "added") add("sort", state.sort);
    if (state.size && state.size !== 20) add("size", state.size);
    if (state.page && state.page > 1) add("page", state.page);
    return parts.join("&");
  }

  function fromQuery(query) {
    var params = {};
    String(query || "").replace(/^\?/, "").split("&").forEach(function (pair) {
      if (!pair) return;
      var i = pair.indexOf("=");
      try { params[pair.slice(0, i)] = decodeURIComponent(pair.slice(i + 1)); } catch (error) { /* 壊れた値は無視する */ }
    });
    var filters = emptyFilters();
    ["emp", "founded", "cap"].forEach(function (key) {
      var allowed = facet(key).options.map(function (o) { return o.id; });
      filters[key] = (params[key] || "").split(".").filter(function (id) { return allowed.indexOf(id) !== -1; });
    });
    filters.ind = (params.ind || "").split("|").filter(Boolean);
    filters.q = params.q || "";
    filters.onlyNew = params["new"] === "1";
    var size = Number(params.size);
    return {
      list: params.list || "",
      filters: filters,
      sort: SORTS[params.sort] ? params.sort : "added",
      size: [20, 50, 100].indexOf(size) !== -1 ? size : 20,
      page: Math.max(1, parseInt(params.page, 10) || 1)
    };
  }

  return {
    FACETS: FACETS, COLUMNS: COLUMNS,
    toCompanies: toCompanies, emptyFilters: emptyFilters, filterCompanies: filterCompanies,
    facetCounts: facetCounts, industries: industries, splitIndustries: splitIndustries, activeChips: activeChips, removeChip: removeChip,
    relaxations: relaxations, sortCompanies: sortCompanies, paginate: paginate,
    additions: additions, latestDate: latestDate, newDate: newDate, listNotes: listNotes, money: money, toCsv: toCsv,
    toQuery: toQuery, fromQuery: fromQuery
  };
});
