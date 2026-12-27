const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const Logic = require("../../docs/logic.js");

const csv = "﻿法人番号,法人名,所在地,業種,事業概要,設立,資本金,従業員数,Webサイト,追加日,詳細ページ\n" + [
  "1,A社,東京都見本区,情報通信業,ウェブ制作,1998-04-01,3000000,8,,2026-01-05,",
  "2,B社,東京都見本区,情報通信業,アプリ開発,2012-06-01,10000000,25,,2026-01-05,",
  "3,C社,東京都架空区,卸売業・小売業,食材の卸,2021-01-15,50000000,120,,2026-01-12,",
  "4,D社,東京都架空区,情報通信業,データ分析,2005-09-09,,,,2026-01-12,",
].join("\n") + "\n";
const list = () => Logic.toCompanies(csv);
const F = (over) => Object.assign(Logic.emptyFilters(), over);
const ids = (items) => items.map((c) => c.number);
const LATEST = "2026-01-12";

test("CSVを会社の一覧に直す。業種は複数に分け、空の数は「分からない」として扱う", () => {
  const [a, , c, d] = list();
  assert.deepEqual([a.name, a.employees, a.capital], ["A社", 8, 3000000]);
  assert.deepEqual(c.industries, ["卸売業", "小売業"]);
  assert.deepEqual([d.employees, d.capital], [null, null]);
  assert.equal(Logic.latestDate(list()), LATEST);
});

test("同じ項目の中は「どれか」、項目どうしは「すべて」でしぼる", () => {
  assert.deepEqual(ids(Logic.filterCompanies(list(), F({ emp: ["1", "10"] }), LATEST)), ["1", "2"]);
  assert.deepEqual(ids(Logic.filterCompanies(list(), F({ emp: ["1", "10"], founded: ["2010"] }), LATEST)), ["2"]);
  assert.deepEqual(ids(Logic.filterCompanies(list(), F({ ind: ["小売業"] }), LATEST)), ["3"]);
  assert.deepEqual(ids(Logic.filterCompanies(list(), F({ cap: ["5000"] }), LATEST)), ["3"]);
});

test("数が分からない会社は、その項目でしぼると外れる", () => {
  assert.deepEqual(ids(Logic.filterCompanies(list(), F({ emp: ["1", "10", "30", "50", "100"] }), LATEST)), ["1", "2", "3"]);
});

test("言葉でさがす(法人名・所在地・事業内容・法人番号)と、新しく加わった会社だけ", () => {
  assert.deepEqual(ids(Logic.filterCompanies(list(), F({ q: "架空 区" }), LATEST)), ["3", "4"]);
  assert.deepEqual(ids(Logic.filterCompanies(list(), F({ q: "アプリ" }), LATEST)), ["2"]);
  assert.deepEqual(ids(Logic.filterCompanies(list(), F({ onlyNew: true }), LATEST)), ["3", "4"]);
});

test("選択肢ごとの件数は、その項目だけを外した状態で数える", () => {
  const counts = Logic.facetCounts(list(), F({ emp: ["10"], ind: ["情報通信業"] }), LATEST);
  assert.deepEqual(counts.emp, { "1": 1, "10": 1, "30": 0, "50": 0, "100": 0 }); // 業種の条件だけが効いている
  assert.deepEqual(counts.ind, { "卸売業": 0, "小売業": 0, "情報通信業": 1 }); // 従業員数の条件だけが効いている
  assert.deepEqual(counts.founded, { "1999": 0, "2000": 0, "2010": 1, "2020": 0 }); // 両方が効いている
});

test("選んだ条件を札にして、1つずつ外せる", () => {
  const filters = F({ emp: ["10"], ind: ["情報通信業"], q: "東京", onlyNew: true });
  const chips = Logic.activeChips(filters);
  assert.deepEqual(chips.map((c) => c.label), ["従業員数 10〜29人", "業種 情報通信業", "「東京」を含む", "新しく加わった会社だけ"]);
  const next = Logic.removeChip(filters, chips[0]);
  assert.deepEqual(next.emp, []);
  assert.deepEqual(filters.emp, ["10"]); // 元の条件は書きかえない
  assert.equal(Logic.removeChip(filters, chips[2]).q, "");
});

test("0社のとき、外すと当てはまる条件を、多い順に出す", () => {
  const filters = F({ emp: ["100"], ind: ["情報通信業"] });
  assert.equal(Logic.filterCompanies(list(), filters, LATEST).length, 0);
  assert.deepEqual(Logic.relaxations(list(), filters, LATEST).map((r) => [r.chip.label, r.count]), [
    ["従業員数 100人以上", 3], ["業種 情報通信業", 1],
  ]);
});

test("並べ方。数が分からない会社は、数で並べるときは最後", () => {
  assert.deepEqual(ids(Logic.sortCompanies(list(), "employees")), ["3", "2", "1", "4"]);
  assert.deepEqual(ids(Logic.sortCompanies(list(), "capital")), ["3", "2", "1", "4"]);
  assert.deepEqual(ids(Logic.sortCompanies(list(), "added")), ["3", "4", "1", "2"]);
  assert.deepEqual(ids(Logic.sortCompanies(list(), "founded")), ["3", "2", "4", "1"]);
});

test("ページ送り。はみ出したページは、最後のページに直す", () => {
  const items = Array.from({ length: 45 }, (_, i) => i);
  assert.deepEqual([Logic.paginate(items, 1, 20).from, Logic.paginate(items, 1, 20).to, Logic.paginate(items, 1, 20).pages], [1, 20, 3]);
  const last = Logic.paginate(items, 9, 20);
  assert.deepEqual([last.page, last.from, last.to, last.items.length], [3, 41, 45, 5]);
  assert.deepEqual([Logic.paginate([], 1, 20).from, Logic.paginate([], 1, 20).pages], [0, 1]);
});

test("リストに加わった記録は、新しい順。最初の日は「作成」として区別する", () => {
  const log = Logic.additions(list());
  assert.deepEqual(log.map((e) => [e.date, e.first, e.companies.length]), [["2026-01-12", false, 2], ["2026-01-05", true, 2]]);
});

test("金額は、万円・億円で読みやすくする。分からなければ —", () => {
  assert.equal(Logic.money(3000000), "300万円");
  assert.equal(Logic.money(150000000), "1.5億円");
  assert.equal(Logic.money(null), "—");
});

test("しぼった結果のCSVには、表示している項目だけが入る", () => {
  const text = Logic.toCsv(list().slice(0, 1), ["location", "employees"]);
  assert.equal(text, "﻿法人名,所在地,従業員数\nA社,東京都見本区,8\n");
  assert.ok(Logic.toCsv([{ name: "=cmd", location: "a,b", industries: [], employees: null, founded: "", capital: null, number: "", added: "" }], ["location"]).includes("'=cmd,\"a,b\""));
});

test("条件をURLに載せて、同じ条件に戻せる。おかしな値は無視する", () => {
  const state = { list: "tokyo-it", filters: F({ emp: ["10", "30"], ind: ["卸売業、小売業"], q: "東京 都", onlyNew: true }), sort: "employees", size: 50, page: 2 };
  const query = Logic.toQuery(state);
  assert.deepEqual(Logic.fromQuery("?" + query), state);
  assert.equal(Logic.toQuery({ list: "a", filters: Logic.emptyFilters(), sort: "added", size: 20, page: 1 }), "list=a");
  const odd = Logic.fromQuery("?emp=10.999&sort=x&size=7&page=-3&q=%E0%A4%A");
  assert.deepEqual([odd.filters.emp, odd.sort, odd.size, odd.page, odd.filters.q], [["10"], "added", 20, 1, ""]);
});

test("公開しているサンプルは、件数が一覧と合い、ページ送りが要る数がある", () => {
  const dir = path.join(__dirname, "../../docs/data");
  const index = JSON.parse(fs.readFileSync(path.join(dir, "lists.json"), "utf8"));
  for (const entry of index.lists) {
    const companies = Logic.toCompanies(fs.readFileSync(path.join(dir, entry.file), "utf8"));
    assert.equal(companies.length, entry.count);
    assert.ok(companies.length > 20, entry.id);
    assert.equal(companies.filter((c) => c.added === Logic.latestDate(companies)).length, entry.new_count);
    assert.ok(companies.every((c) => /^\d{13}$/.test(c.number)));
    assert.ok(companies.every((c) => c.url === "" && c.detail === "")); // 架空の会社に、実在のページへのリンクを付けない
  }
});

test("画面が使う部品が、ページにそろっている", () => {
  const html = fs.readFileSync(path.join(__dirname, "../../docs/index.html"), "utf8");
  const js = fs.readFileSync(path.join(__dirname, "../../docs/app.js"), "utf8");
  for (const m of js.matchAll(/\$\("([a-z-]+)"\)/g)) assert.ok(html.includes(`id="${m[1]}"`), m[1]);
});

test("業種の名前に「・」が入っていても、1つの業種として扱う", () => {
  assert.deepEqual(Logic.splitIndustries("製造業・卸売業、小売業"), ["製造業", "卸売業、小売業"]);
  assert.deepEqual(Logic.splitIndustries("学術研究、専門・技術サービス業・情報通信業"), ["学術研究、専門・技術サービス業", "情報通信業"]);
  assert.deepEqual(Logic.splitIndustries("電気・ガス・熱供給・水道業"), ["電気・ガス・熱供給・水道業"]);
  assert.deepEqual(Logic.splitIndustries(""), []);
});

test("今回の新着が0社の週は、前の回に加わった会社を「新しく加わった」と出さない", () => {
  assert.equal(Logic.newDate({ new_count: 2 }, list()), LATEST);
  const none = Logic.newDate({ new_count: 0 }, list());
  assert.deepEqual(Logic.filterCompanies(list(), F({ onlyNew: true }), none), []);
});

test("リストを作った日が分かれば、0社で始まったリストの最初の会社も「加わった」と記録する", () => {
  assert.deepEqual(Logic.additions(list(), "2026-01-01").map((e) => e.first), [false, false]);
  assert.deepEqual(Logic.additions(list(), "2026-01-05").map((e) => e.first), [false, true]);
});

test("調べきれない・載せていない会社があるときは、断り書きを出す", () => {
  assert.deepEqual(Logic.listNotes({ pending: 0 }), []);
  const text = Logic.listNotes({ pending: 1, unavailable: 2, searched: 2000, over_limit: 3 }).join("/");
  for (const part of ["ほかに 1社", "会社が 2社", "先頭の 2,000社", "こえた 3社"]) assert.ok(text.includes(part), part);
});

test("式よけの ' は画面では外し、しぼった結果のCSVでは付け直す。負の数はそのまま", () => {
  const [c] = Logic.toCompanies("法人番号,法人名,所在地,業種,事業概要,設立,資本金,従業員数,Webサイト,追加日,詳細ページ\n1,'=1+1,'@東京,,,,,,,,\n");
  assert.deepEqual([c.name, c.location], ["=1+1", "@東京"]);
  assert.ok(Logic.toCsv([c], ["location"]).includes("'=1+1,'@東京"));
  assert.ok(Logic.toCsv([{ ...c, name: "\t=1", location: "-200" }], ["location"]).includes("'\t=1,-200"));
});
