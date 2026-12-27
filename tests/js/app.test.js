// 画面の動き(docs/app.js)を、ブラウザのごく一部をまねたもので確かめる。
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const docs = path.join(__dirname, "../../docs");

class Node {
  constructor(page, tag) { Object.assign(this, { page, tag, children: [], parentNode: null, dataset: {}, attrs: {}, on: {}, hidden: false, disabled: false, text: "", classes: new Set() }); }
  get nodeType() { return 1; }
  get className() { return [...this.classes].join(" "); }
  set className(value) { this.classes = new Set(value.split(" ").filter(Boolean)); }
  get classList() { return { add: (c) => this.classes.add(c), remove: (c) => this.classes.delete(c) }; }
  get isConnected() { return this === this.page.body || (!!this.parentNode && this.parentNode.isConnected); }
  get textContent() { return this.text + this.children.map((c) => c.textContent).join(""); }
  set textContent(value) {
    const active = this.page.document.activeElement;
    this.children.forEach((c) => { if (c.all().includes(active)) this.page.document.activeElement = this.page.body; c.parentNode = null; });
    this.children = [];
    this.text = String(value);
  }
  appendChild(child) { child.parentNode = this; this.children.push(child); return child; }
  setAttribute(name, value) { this.attrs[name] = value; }
  addEventListener(type, fn) { this.on[type] = fn; }
  all() { return [this, ...this.children.flatMap((c) => c.all())]; }
  querySelectorAll(selector) {
    const match = { details: (n) => n.tag === "details", ".only-new": (n) => n.classes.has("only-new"), "[data-focus-key]": (n) => n.dataset.focusKey !== undefined }[selector];
    return this.all().filter(match);
  }
  focus() { if (this.isConnected && !this.disabled) this.page.document.activeElement = this; }
  scrollIntoView() {}
  // 押す:ブラウザと同じく、先にフォーカスが移る
  press() { this.focus(); if (this.type === "checkbox") { this.checked = !this.checked; this.on.change({ target: this }); } else this.on.click(); }
}

const HEAD = "法人番号,法人名,所在地,業種,事業概要,設立,資本金,従業員数,Webサイト,追加日,詳細ページ\n";
const FILES = {
  "data/lists.json": JSON.stringify({ mode: "sample", updated_at: "2026-01-05 06:00", lists: [
    { id: "tokyo", name: "東京", count: 25, new_count: 0, file: "lists/tokyo.csv" },
    { id: "osaka", name: "大阪", count: 1, new_count: 0, file: "lists/osaka.csv" },
  ] }),
  "data/lists/tokyo.csv": HEAD + Array.from({ length: 25 }, (_, i) => `${i + 1},東京${i + 1}社,東京都,情報通信業,,2001-01-01,,${i ? 20 : 5},,2026-01-05,`).join("\n") + "\n",
  "data/lists/osaka.csv": HEAD + "99,大阪社,大阪府,製造業,,2001-01-01,,20,,2026-01-05,\n",
};
const settle = () => new Promise((resolve) => setImmediate(resolve));

async function open() {
  const page = {};
  page.body = new Node(page, "body");
  const ids = {};
  for (const m of fs.readFileSync(path.join(docs, "index.html"), "utf8").matchAll(/id="([a-z-]+)"/g)) ids[m[1]] = page.body.appendChild(new Node(page, "div"));
  page.body.appendChild(new Node(page, "label")).className = "only-new";
  page.ids = ids;
  page.document = {
    body: page.body, activeElement: page.body, getElementById: (id) => ids[id],
    createElement: (tag) => new Node(page, tag), createTextNode: (text) => { const n = new Node(page, "#text"); n.text = text; return n; },
    querySelector: (s) => page.body.querySelectorAll(s)[0], querySelectorAll: (s) => page.body.querySelectorAll(s),
  };
  page.waiting = {}; // ここに入れた名前のファイルは、手で渡すまで届かない
  const response = (url) => ({ ok: true, status: 200, text: async () => FILES[url], json: async () => JSON.parse(FILES[url]) });
  const context = {
    document: page.document, console, location: { search: "", pathname: "/" }, history: { replaceState() {} },
    fetch: (url) => (url in page.waiting ? new Promise((resolve) => { page.waiting[url] = () => resolve(response(url)); }) : Promise.resolve(response(url))),
  };
  context.window = context.self = context;
  vm.createContext(context);
  for (const file of ["logic.js", "app.js"]) vm.runInContext(fs.readFileSync(path.join(docs, file), "utf8"), context);
  await settle();
  page.find = (tag, text) => page.body.all().filter((n) => n.tag === tag && n.textContent.includes(text))[0];
  return page;
}

test("リストを続けて切りかえても、最後に選んだリストの名前と中身がそろう", async () => {
  const page = await open();
  page.waiting["data/lists/osaka.csv"] = null;
  const [tokyo, osaka] = page.ids["list-tabs"].children;
  osaka.press();
  tokyo.press();
  await settle();
  page.waiting["data/lists/osaka.csv"](); // 先に選んだ方が、あとから届く
  await settle();
  assert.ok(page.ids["sentence-text"].textContent.startsWith("東京"));
  assert.ok(page.ids.rows.textContent.includes("東京1社") && !page.ids.rows.textContent.includes("大阪社"));
  assert.equal(tokyo.attrs["aria-pressed"], "true");
});

test("読み込みを待つ間は、前のリストの名前と中身を出したままにする", async () => {
  const page = await open();
  page.waiting["data/lists/osaka.csv"] = null;
  page.ids["list-tabs"].children[1].press();
  page.ids.search.on.input({ target: { value: "" } }); // 待つ間に操作しても、名前だけ先に変わらない
  assert.ok(page.ids["sentence-text"].textContent.startsWith("東京"));
  page.waiting["data/lists/osaka.csv"]();
  await settle();
  assert.ok(page.ids["sentence-text"].textContent.startsWith("大阪"));
  assert.ok(page.ids.rows.textContent.includes("大阪社"));
});

test("条件を選んでも、行を開いても、ページを送っても、キーボードの位置が残る", async () => {
  const page = await open();
  const active = () => page.document.activeElement;
  const box = () => page.find("label", "10〜29人").children[0];
  box().press();
  assert.ok(active() === box());
  assert.equal(active().checked, true);

  const name = () => page.find("button", "東京2社");
  name().press();
  assert.ok(active() === name());
  assert.equal(active().attrs["aria-expanded"], "true");

  page.find("button", "次へ").press(); // 最後のページでは「次へ」を押せなくなるので、結果の見出しへ
  assert.ok(active() === page.ids["results-title"]);
  page.find("button", "前へ").press();
  assert.ok(active() === page.ids["results-title"]);
});

test("条件の札を外すと、結果の見出しへ移る。いた場所が残っていれば動かさない", async () => {
  const page = await open();
  page.find("label", "10〜29人").children[0].press();
  page.ids.active.children[0].children[0].press();
  assert.ok(page.document.activeElement === page.ids["results-title"]);
  page.ids.search.focus();
  page.ids.search.on.input({ target: { value: "東京1" } });
  assert.ok(page.document.activeElement === page.ids.search);
});
