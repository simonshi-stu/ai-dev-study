"use strict";
// 网页只负责显示。内容在各目录的 .md 和知识卡里，目录由 build.py 生成在 catalog.js。
const REPO = "https://github.com/simonshi-stu/ai-dev-study";
const TYPE = { read: "阅读", qa: "问答", code: "编程", project: "项目", card: "知识卡" };
const $ = (s, el = document) => el.querySelector(s);
const main = $("#main"), side = $("#side");
const esc = s => String(s).replace(/[&<>"']/g, c => `&#${c.charCodeAt()};`);

/* ---------- 目录 ---------- */
const lessons = [], byId = {}, bySrc = {};
for (const t of CATALOG) for (const c of t.chapters) for (const x of c.items) {
  x.t = t; x.c = c; byId[x.id] = x; lessons.push(x);
  (bySrc[x.src] ||= []).push(x);
}
const itemsOf = t => t.chapters.flatMap(c => c.items);
const problems = lessons.filter(x => x.type === "code");

/* ---------- 学习记录：只存在这个浏览器里 ---------- */
const KEY = "study-progress";
let state = { mark: {}, code: {}, last: null, show: false };
try { Object.assign(state, JSON.parse(localStorage.getItem(KEY)) || {}); } catch { /* 记录坏了就从头开始 */ }
const save = () => { try { localStorage.setItem(KEY, JSON.stringify(state)); } catch { toast("浏览器存不下学习记录了"); } };
const mark = id => state.mark[id]?.s;
function setMark(id, s) {
  if (s) state.mark[id] = { s, at: Date.now() }; else delete state.mark[id];
  save();
}
const done = list => list.filter(x => mark(x.id) === "done").length;

function toast(text) {
  const el = document.createElement("div");
  el.className = "toast"; el.role = "status"; el.textContent = text;
  document.body.append(el); setTimeout(() => el.remove(), 2600);
}

/* ---------- 小零件 ---------- */
const dot = x => `<span class="dot ${mark(x.id) || ""}" title="${{ done: "学会了", review: "要复习" }[mark(x.id)] || "还没学"}"></span>`;
const bar = list => { const n = done(list), p = list.length ? n / list.length * 100 : 0; return `<span class="bar"><i style="width:${p}%"></i></span><span class="num">${n} / ${list.length}</span>`; };
const row = (x, where) => `<li><a class="row" href="#/l/${x.id}">${dot(x)}<span class="name">${esc(x.title)}${where ? `<small>${esc(x.t.name)} · ${esc(x.c.name)}</small>` : ""}</span>${x.level ? `<span class="level l${"简单中等困难".indexOf(x.level)}">${x.level}</span>` : ""}<span class="type ${x.type}">${TYPE[x.type]}</span></a></li>`;
const rows = (list, where) => `<ul class="rows">${list.map(x => row(x, where)).join("")}</ul>`;
const pick = list => {
  const fresh = list.filter(x => mark(x.id) !== "done"), from = fresh.length ? fresh : list;
  if (from.length) location.hash = "#/l/" + from[Math.random() * from.length | 0].id;
};

/* ---------- 页面 ---------- */
function home() {
  const last = byId[state.last], groups = [...new Set(CATALOG.map(t => t.group))];
  const next = last ? (mark(last.id) === "done" ? lessons[lessons.indexOf(last) + 1] || last : last) : lessons[0];
  main.innerHTML = `<div class="page">
    <h1>AI 应用开发学习路线</h1>
    <p class="lead">从上往下学，也可以直接点想补的那一类。</p>
    <div class="now"><a class="btn main" href="#/l/${next.id}">${last ? "继续" : "开始"}：${esc(next.title)}</a>
      <button class="btn" data-pick="code">随机一道编程题</button><button class="btn" data-pick="qa">随机一道面试题</button></div>
    <div class="total">${bar(lessons)}</div>
    ${groups.map((g, i) => `<section class="lane g${i}"><h2>${g}</h2><div class="nodes">${CATALOG.filter(t => t.group === g).map(t => `
      <a class="node" href="#/t/${t.id}"><b>${esc(t.name)}</b><p>${esc(t.desc)}</p><span class="line">${bar(itemsOf(t))}</span></a>`).join("")}</div></section>`).join("")}
  </div>`;
  main.querySelectorAll("[data-pick]").forEach(b => b.onclick = () => pick(lessons.filter(x => x.type === b.dataset.pick)));
}

function track(t) {
  main.innerHTML = `<div class="page g${groupIndex(t)}"><p class="crumb"><a href="#/">路线</a></p><h1>${esc(t.name)}</h1><p class="lead">${esc(t.desc)}</p>
    <div class="total">${bar(itemsOf(t))}</div>
    <div class="now"><button class="btn" id="rand">随机学一个</button></div>
    ${t.chapters.map((c, i) => `<details class="chapter" ${t.chapters.length < 9 || !i ? "open" : ""}><summary><h2>${esc(c.name)}</h2><span class="line">${bar(c.items)}</span></summary>${rows(c.items)}</details>`).join("")}</div>`;
  $("#rand").onclick = () => pick(itemsOf(t));
}
const groupIndex = t => [...new Set(CATALOG.map(x => x.group))].indexOf(t.group);

let filter = { level: "", state: "" };
function practice() {
  const list = problems.filter(x => (!filter.level || x.level === filter.level) && (!filter.state || (filter.state === "done") === (mark(x.id) === "done")));
  const chips = (key, options) => options.map(([v, n]) => `<button class="chip" aria-pressed="${filter[key] === v}" data-key="${key}" data-v="${v}">${n}</button>`).join("");
  main.innerHTML = `<div class="page"><h1>编程题</h1><p class="lead">写完点“运行”，就能看到哪一组测试没过。</p><div class="total">${bar(problems)}</div>
    <div class="now">${chips("level", [["", "全部难度"], ["简单", "简单"], ["中等", "中等"], ["困难", "困难"]])}<i class="gap"></i>${chips("state", [["", "全部"], ["todo", "没做"], ["done", "做过"]])}</div>
    ${CATALOG.map(t => [t, list.filter(x => x.t === t)]).filter(([, l]) => l.length).map(([t, l]) => `<h2>${esc(t.name)}</h2>${rows(l)}`).join("") || `<p class="muted">没有符合的题。</p>`}</div>`;
  main.querySelectorAll(".chip").forEach(b => b.onclick = () => { filter[b.dataset.key] = b.dataset.v; practice(); });
}

function review() {
  const list = lessons.filter(x => mark(x.id) === "review").sort((a, b) => state.mark[a.id].at - state.mark[b.id].at);
  main.innerHTML = `<div class="page"><h1>复习</h1>${list.length ? `<p class="lead">这里是你标了“要复习”的 ${list.length} 课，最早标的在前。</p><div class="now"><button class="btn main" id="rand">随机抽一个</button></div>${rows(list, true)}`
    : `<p class="lead">还没有要复习的课。学的时候点“要复习”，就会出现在这里。</p>`}</div>`;
  if (list.length) $("#rand").onclick = () => pick(list);
}

async function search(q) {
  main.innerHTML = `<div class="page"><h1>搜索</h1><p class="muted">正在找…</p></div>`;
  const now = location.hash;
  await script("site/search.js");
  if (location.hash !== now) return;
  const words = q.toLowerCase().split(/\s+/).filter(Boolean);
  const hits = words.length ? lessons.map(x => {
    const title = x.title.toLowerCase(), text = (SEARCH[x.id] || "").toLowerCase();
    if (!words.every(w => title.includes(w) || text.includes(w))) return null;
    return { x, score: words.reduce((s, w) => s + (title.includes(w) ? 10 : 0) + Math.min(text.split(w).length - 1, 5), 0), at: text.indexOf(words.find(w => text.includes(w)) || words[0]) };
  }).filter(Boolean).sort((a, b) => b.score - a.score) : [];
  const light = s => words.reduce((h, w) => h.replace(new RegExp(esc(w).replace(/[.*+?^${}()|[\]\\]/g, "\\$&"), "gi"), "\u0001$&\u0002"), esc(s)).replace(/\u0001/g, "<mark>").replace(/\u0002/g, "</mark>");
  main.innerHTML = `<div class="page"><h1>“${esc(q)}”</h1><p class="lead">${hits.length ? `找到 ${hits.length} 课${hits.length > 60 ? "，先显示最相关的 60 课" : ""}。` : "没找到。换个短一点的词，或者试试英文。"}</p>
    <ul class="rows">${hits.slice(0, 60).map(({ x, at }) => `<li><a class="row" href="#/l/${x.id}">${dot(x)}<span class="name">${light(x.title)}<small>${esc(x.t.name)} · ${esc(x.c.name)}</small>${at >= 0 ? `<em>${light((SEARCH[x.id] || "").slice(Math.max(0, at - 30), at + 90))}</em>` : ""}</span><span class="type ${x.type}">${TYPE[x.type]}</span></a></li>`).join("")}</ul></div>`;
}

/* ---------- 读内容 ---------- */
const scripts = {};
const script = src => scripts[src] ||= new Promise((ok, no) => { const s = document.createElement("script"); s.src = src; s.onload = ok; s.onerror = () => { delete scripts[src]; no(Error("没能读到 " + src)); }; document.head.append(s); });
const files = {};
const url = path => path.split("/").map(encodeURIComponent).join("/");
const text = path => files[path] ||= fetch(url(path)).then(r => { if (!r.ok) throw Error(`没能读到 ${path}（${r.status}）`); return r.text(); }).catch(e => { delete files[path]; throw e; });
const resolve = (from, to) => decodeURIComponent(new URL(to, "http://x/" + url(from)).pathname.slice(1));

/** Markdown 变成网页内容。先放进 template，改好图片和链接的地址再显示。 */
function render(md, src) {
  const math = [];
  if (md.includes("$$") || /\$\\|\$[A-Za-z0-9_^{}\\]+[^$\n`]*\$/.test(md) && src.startsWith("ml/")) {
    const keep = (tex, displayMode) => { math.push(katex.renderToString(tex, { displayMode, throwOnError: false })); return `@@M${math.length - 1}@@`; };
    md = md.split(/(```[\s\S]*?```|`[^`\n]*`)/).map((p, i) => i % 2 ? p : p.replace(/\$\$([\s\S]+?)\$\$/g, (_, t) => keep(t, true)).replace(/\$([^$\n]+?)\$/g, (_, t) => keep(t, false))).join("");
  }
  const html = marked.parse(md).replace(/@@M(\d+)@@/g, (_, n) => math[n]);
  return fix(html, src);
}
function fix(html, src) {
  const box = document.createElement("template");
  box.innerHTML = html;
  const el = box.content;
  for (const img of el.querySelectorAll("img[src]")) {
    const s = img.getAttribute("src");
    if (!/^(https?|data):/.test(s)) img.src = url(resolve(src, s));
    img.loading = "lazy";
  }
  const used = {};
  for (const h of el.querySelectorAll("h1,h2,h3,h4")) {
    let id = h.id || h.textContent.trim().toLowerCase().replace(/[^\p{L}\p{N}\s_-]/gu, "").replace(/\s/g, "-");
    h.id = "h-" + (used[id] ? `${id}-${used[id]++}` : (used[id] = 1, id));
  }
  for (const a of el.querySelectorAll("a[href]")) {
    const href = a.getAttribute("href");
    if (href.startsWith("#")) { a.dataset.jump = "h-" + decodeURIComponent(href.slice(1)); continue; }
    if (/^[a-z]+:/i.test(href)) { a.target = "_blank"; a.rel = "noopener"; continue; }
    a.setAttribute("href", inside(resolve(src, href.split("#")[0])));
    if (!a.getAttribute("href").startsWith("#/")) { a.target = "_blank"; a.rel = "noopener"; }
  }
  for (const t of el.querySelectorAll("table")) if (!t.closest(".table-wrap")) { const w = document.createElement("div"); w.className = "table-wrap"; w.tabIndex = 0; t.replaceWith(w); w.append(t); }
  for (const c of el.querySelectorAll("pre > code")) {
    const lang = /language-(\w+)/.exec(c.className)?.[1];
    if (lang && hljs.getLanguage(lang)) hljs.highlightElement(c);
    c.parentElement.tabIndex = 0;
  }
  return box;
}
/** 仓库里的相对链接：有对应的课就去那一课，其他文件用查看页打开。 */
function inside(path) {
  path = path.replace(/^(exam-notes\/q1\/cards\/.+)\.md$/, "$1.html");
  if (bySrc[path]) return "#/l/" + bySrc[path][0].id;
  if (path.endsWith(".html")) return url(path);
  if (!path || path.endsWith("/") || !/\.[A-Za-z0-9]+$/.test(path)) return path ? `${REPO}/tree/main/${url(path.replace(/\/$/, ""))}` : REPO;
  if (/\.(md|py|js|ts|sql|sh|cmd|ps1|txt|json|yml|yaml|toml|java|cpp|css)$/i.test(path)) return "#/file/" + url(path);
  return url(path);
}

async function lessonBody(x) {
  const raw = await text(x.src);
  if (x.type === "card") {
    const page = new DOMParser().parseFromString(raw, "text/html");
    return fix($("article.md", page).innerHTML, x.src);
  }
  const lines = raw.split(/\r?\n/).slice(x.start, x.end), skip = new Set(x.skip.map(n => n - x.start));
  return render(lines.filter((_, n) => !skip.has(n)).join("\n"), x.src);
}

/* ---------- 一课 ---------- */
async function lesson(x) {
  state.last = x.id; save();
  const list = itemsOf(x.t), at = list.indexOf(x), prev = list[at - 1], next = list[at + 1];
  const quiz = x.type === "qa";
  main.innerHTML = `<article class="lesson g${groupIndex(x.t)} ${x.type === "code" ? "wide" : ""}">
    <p class="crumb"><a href="#/t/${x.t.id}">${esc(x.t.name)}</a> / ${esc(x.c.name)}</p>
    <h1>${esc(x.title)}</h1><p class="meta"><span class="type ${x.type}">${TYPE[x.type]}</span>${x.level ? `<span class="level l${"简单中等困难".indexOf(x.level)}">${x.level}</span>` : ""}</p>
    <div id="body"><p class="muted">正在打开…</p></div>
    <div class="finish"><button class="btn" data-mark="done">✓ 学会了</button><button class="btn" data-mark="review">↻ 要复习</button></div>
    <nav class="pager" aria-label="上一课和下一课">${prev ? `<a href="#/l/${prev.id}"><small>上一课</small>${esc(prev.title)}</a>` : "<i></i>"}${next ? `<a class="next" href="#/l/${next.id}"><small>下一课</small>${esc(next.title)}</a>` : `<a class="next" href="#/t/${x.t.id}"><small>这一类学完了</small>回到${esc(x.t.name)}</a>`}</nav></article>`;
  const buttons = main.querySelectorAll("[data-mark]");
  const paint = () => buttons.forEach(b => b.setAttribute("aria-pressed", mark(x.id) === b.dataset.mark));
  x.paint = () => { paint(); drawSide(x); };
  buttons.forEach(b => b.onclick = () => { setMark(x.id, mark(x.id) === b.dataset.mark ? null : b.dataset.mark); x.paint(); });
  paint();
  const body = $("#body");
  try {
    if (x.type === "code") return await problem(x, body);
    const box = await lessonBody(x);
    if (!body.isConnected) return;
    const content = document.createElement("div");
    content.className = "md"; content.append(box.content);
    if (x.practice) content.insertAdjacentHTML("beforeend", `<aside class="try"><b>动手写一遍</b>${rows(x.practice.map(i => byId[i]))}</aside>`);
    if (quiz && !state.show) {
      body.innerHTML = `<div class="think"><p>先自己说一遍，再看答案。</p><button class="btn main" id="reveal">看答案</button><label><input type="checkbox" id="always"> 以后直接显示</label></div>`;
      $("#always").onchange = e => { state.show = e.target.checked; save(); };
      $("#reveal").onclick = () => body.replaceChildren(content);
    } else {
      body.replaceChildren(content);
      if (quiz) { content.insertAdjacentHTML("beforebegin", `<p><button class="link" id="hide">先藏起答案，自己想</button></p>`); $("#hide").onclick = () => { state.show = false; save(); lesson(x); }; }
    }
    if ($("pre.mermaid", content)) await diagrams(content);
  } catch (e) { body.innerHTML = `<p class="bad">${esc(e.message)}</p>`; }
}
async function diagrams(el) {
  await script("exam-notes/assets/mermaid.min.js");
  mermaid.initialize({ startOnLoad: false, securityLevel: "strict", theme: "neutral", flowchart: { useMaxWidth: true } });
  await mermaid.run({ nodes: el.querySelectorAll("pre.mermaid") });
}

/* ---------- 编程题 ---------- */
let server;
const online = () => server ||= fetch("api/ping").then(r => r.ok && r.json()).then(r => !!r?.study).catch(() => false);

async function problem(x, body) {
  const parts = {};
  let name = "题目";
  for (const p of (await text(x.src)).replace(/^---\r?\n[\s\S]*?\r?\n---\r?\n/, "").split(/^## (提示|起始代码|测试|参考答案)\s*$/m)) {
    if (/^(提示|起始代码|测试|参考答案)$/.test(p)) name = p; else parts[name] = p.trim();
  }
  if (!body.isConnected) return;
  const code = s => s.replace(/^```python\r?\n/, "").replace(/\r?\n?```$/, "").replace(/\r/g, "");
  const start = code(parts["起始代码"]);
  body.innerHTML = `<div class="work"><div class="ask md"><div id="ask"></div>
      <p><a href="#/l/${x.read}">先看讲解：${esc(byId[x.read].title)}</a></p>
      <details><summary>提示</summary><div id="hint"></div></details><details><summary>测试怎么写的</summary><div id="tests"></div></details><details><summary>参考答案</summary><div id="answer"></div></details></div>
    <div class="desk"><div class="tools"><button class="btn main" id="run">运行</button><kbd>Ctrl + Enter</kbd><button class="link" id="reset">恢复起始代码</button></div><div id="editor"></div><div id="result" aria-live="polite"></div></div></div>`;
  for (const [id, key] of [["ask", "题目"], ["hint", "提示"], ["tests", "测试"], ["answer", "参考答案"]]) $("#" + id).append(render(parts[key], x.src).content);
  const editor = CodeMirror($("#editor"), { value: state.code[x.id] ?? start, mode: "python", lineNumbers: true, indentUnit: 4, viewportMargin: Infinity,
    extraKeys: { "Ctrl-Enter": () => run(), "Cmd-Enter": () => run(), Tab: c => c.somethingSelected() ? c.indentSelection("add") : c.replaceSelection("    "), "Shift-Tab": c => c.indentSelection("subtract"), Esc: c => c.getInputField().blur() } });
  editor.getInputField().setAttribute("aria-label", "代码编辑区，按 Esc 离开");
  editor.on("change", () => { state.code[x.id] = editor.getValue(); save(); });
  $("#reset").onclick = () => { if (editor.getValue() === start || confirm("你写的代码会被起始代码换掉，确定吗？")) { editor.setValue(start); delete state.code[x.id]; save(); } };
  const button = $("#run"), result = $("#result");
  async function run() {
    if (button.disabled) return;
    button.disabled = true; result.innerHTML = `<p class="muted">正在运行…</p>`;
    try {
      const r = await fetch("api/run", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ id: x.id.slice(2), code: editor.getValue() }) });
      if (!r.ok) throw Error(`服务器返回 ${r.status}`);
      const out = await r.json(), good = out.cases.filter(c => c.ok).length;
      result.innerHTML = `<p class="${out.ok ? "good" : "bad"}">${out.ok ? "全部通过" : out.error ? esc(out.error) : `通过 ${good} / ${out.cases.length} 组`}</p>${out.print ? `<pre>${esc(out.print)}</pre>` : ""}
        ${out.cases.map(c => `<details class="case" ${c.ok ? "" : "open"}><summary><span class="${c.ok ? "good" : "bad"}">${c.ok ? "✓" : "✗"}</span> ${esc(c.name)}</summary><dl><dt>你的结果</dt><dd><code>${esc(c.got)}</code></dd><dt>应该是</dt><dd><code>${esc(c.want)}</code></dd>${c.out ? `<dt>print 输出</dt><dd><pre>${esc(c.out)}</pre></dd>` : ""}</dl></details>`).join("")}`;
      if (out.ok && mark(x.id) !== "done") { setMark(x.id, "done"); if (button.isConnected) x.paint(); }
    } catch { result.innerHTML = `<p class="bad">连不上判题程序。看看启动网站的黑色窗口是不是关掉了。</p>`; }
    button.disabled = false;
  }
  button.onclick = run;
  if (!await online()) { button.disabled = true; result.innerHTML = `<p class="muted">在线版不能运行代码。想判题，请在电脑上<a href="${REPO}#在自己电脑上启动" target="_blank" rel="noopener">下载并启动这个网站</a>。</p>`; }
}

/* ---------- 看文件 ---------- */
async function file(path) {
  main.innerHTML = `<article class="lesson"><p class="crumb"><button class="link" id="back">返回</button></p><h1>${esc(path.split("/").pop())}</h1><p class="meta muted">${esc(path)}</p><div id="body" class="md"></div></article>`;
  $("#back").onclick = () => history.length > 1 ? history.back() : location.hash = "#/";
  const body = $("#body");
  try {
    const raw = await text(path);
    if (!body.isConnected) return;
    if (/\.md$/i.test(path)) return body.append(render(raw, path).content);
    const lang = { py: "python", js: "javascript", sh: "bash", yml: "yaml" }[path.split(".").pop()] || path.split(".").pop();
    const pre = document.createElement("pre"), c = document.createElement("code");
    c.textContent = raw; pre.append(c); body.append(pre);
    if (hljs.getLanguage(lang)) { c.className = "language-" + lang; hljs.highlightElement(c); }
  } catch (e) { body.innerHTML = `<p class="bad">${esc(e.message)}</p>`; }
}

/* ---------- 左侧目录 ---------- */
function drawSide(x) {
  const keep = side.scrollTop, same = side.dataset.track === x.t.id;
  side.dataset.track = x.t.id;
  side.className = "g" + groupIndex(x.t);
  side.innerHTML = `<a class="up" href="#/t/${x.t.id}">${esc(x.t.name)}</a>${x.t.chapters.map(c => `<details ${c === x.c ? "open" : ""}><summary>${esc(c.name)}<span class="num">${done(c.items)}/${c.items.length}</span></summary><ul>${c.items.map(i => `<li><a href="#/l/${i.id}" ${i === x ? 'aria-current="page"' : ""}>${dot(i)}${esc(i.title)}</a></li>`).join("")}</ul></details>`).join("")}`;
  if (same) side.scrollTop = keep;
  const cur = $("[aria-current]", side);
  if (cur) { const a = cur.getBoundingClientRect(), b = side.getBoundingClientRect(); if (a.top < b.top || a.bottom > b.bottom) side.scrollTop += a.top - b.top - b.height / 3; }
}
const closeMenu = () => { document.body.classList.remove("menu-open"); $("#menu").setAttribute("aria-expanded", "false"); };

/* ---------- 换页 ---------- */
function route() {
  const [, page = "", ...rest] = location.hash.split("/"), arg = decodeURIComponent(rest.join("/"));
  const x = page === "l" && byId[arg], t = page === "t" && CATALOG.find(t => t.id === arg);
  closeMenu();
  document.body.classList.toggle("has-side", !!x);
  $("#search input").value = page === "search" ? arg : "";
  document.querySelectorAll(".top nav a").forEach(a => a.toggleAttribute("aria-current", a.getAttribute("href") === ({ practice: "#/practice", review: "#/review" }[page] || "#/")));
  document.title = (x?.title || t?.name || { practice: "编程题", review: "复习", search: "搜索" }[page] || "学习路线") + " · 学习站";
  scrollTo(0, 0);
  if (x) { drawSide(x); lesson(x); }
  else if (t) track(t);
  else if (page === "practice") practice();
  else if (page === "review") review();
  else if (page === "search") search(arg).catch(e => main.innerHTML = `<p class="bad">${esc(e.message)}</p>`);
  else if (page === "file") file(arg);
  else if (page) main.innerHTML = `<div class="page"><h1>没有这一页</h1><p><a href="#/">回到路线</a></p></div>`;
  else home();
}
addEventListener("hashchange", () => { route(); main.focus({ preventScroll: true }); });
$("#search").onsubmit = e => { e.preventDefault(); const q = e.target.q.value.trim(); if (q) location.hash = "#/search/" + encodeURIComponent(q); };
$("#theme").onclick = () => { const v = document.documentElement.dataset.theme === "dark" ? "light" : "dark"; document.documentElement.dataset.theme = v; localStorage.setItem("study-theme", v); };
$("#menu").onclick = () => $("#menu").setAttribute("aria-expanded", document.body.classList.toggle("menu-open"));
addEventListener("keydown", e => {
  if (e.key === "Escape") closeMenu();
  if (e.key === "/" && !e.target.closest("input,textarea")) { e.preventDefault(); $("#search input").focus(); }
});
document.addEventListener("click", e => {
  const a = e.target.closest("a[data-jump]");
  if (a) { e.preventDefault(); document.getElementById(a.dataset.jump)?.scrollIntoView({ behavior: "smooth" }); }
  else if (document.body.classList.contains("menu-open") && !e.target.closest("#side,#menu")) closeMenu();
});
$(".skip").onclick = e => { e.preventDefault(); main.focus(); };
route();
