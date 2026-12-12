/* あわせ暦：日程あわせのページ（/m）
   ・作るページ（/m）と、調整のページ（/m/<id>）の両方をこのファイルで動かす
   ・入力：ペン（○△✕／消す）を選んで、日の「昼」「夜」をタップして塗る
   ・インポート　：ICS・CSV・JSON・テキストの予定を読み、時間だけにして送る（予定の名前は送らない）。
                 ○✕ はサーバーが予定の時間から自動で決める。△ は本人がペンで付ける
   ・利用者の入力（名前など）は必ず textContent で表示する（HTML として扱わない） */
"use strict";

const $ = (id) => document.getElementById(id);
const WD = ["日", "月", "火", "水", "木", "金", "土"];
const MARK_TEXT = { o: "○", t: "△", x: "✕" };
const SLOT_TEXT = { d: "昼", n: "夜" };
const pad = (n) => String(n).padStart(2, "0");
const fmtHM = (m) => `${pad(Math.floor(m / 60))}:${pad(m % 60)}`;
const isoOf = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const dateOf = (iso) => { const [y, m, d] = iso.split("-").map(Number); return new Date(y, m - 1, d); };
const addDays = (d, n) => { const r = new Date(d); r.setDate(r.getDate() + n); return r; };
const startOfDay = (d) => { const r = new Date(d); r.setHours(0, 0, 0, 0); return r; };
const daysBetween = (a, b) => Math.round((startOfDay(b) - startOfDay(a)) / 86400000);
const md = (iso) => { const d = dateOf(iso); return `${d.getMonth() + 1}/${d.getDate()}(${WD[d.getDay()]})`; };

function el(tag, attrs, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k === "class") e.className = v;
    else if (k === "text") e.textContent = v;
    else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else if (k === "style") for (const [p, val] of Object.entries(v)) e.style.setProperty(p, val);
    else e.setAttribute(k, v === true ? "" : v);
  }
  for (const k of kids.flat()) if (k != null) e.append(k.nodeType ? k : document.createTextNode(String(k)));
  return e;
}

function setStatus(text, err, id = "status") {
  const s = $(id); s.textContent = text || ""; s.classList.toggle("err", !!err);
  if (text) appear(s);
}
/* 操作で画面に出てきたものを、ふわっと出す（--appear-*）。終わったら class を外す（transform が残ると、中の position: fixed がずれるため） */
function appear(node) {
  if (!node || !node.classList) return;
  node.classList.remove("appear"); void node.offsetWidth; node.classList.add("appear");
  const done = (e) => { if (e.target !== node) return; node.classList.remove("appear"); node.removeEventListener("animationend", done); node.removeEventListener("animationcancel", done); };
  node.addEventListener("animationend", done); node.addEventListener("animationcancel", done);
}
/* 月を移ったとき：次の月なら右から、前の月なら左から滑らせて出す */
function slideIn(node, dir) {
  if (!node) return;
  node.style.setProperty("--slide-dir", dir > 0 ? 1 : -1);
  node.classList.remove("slide"); void node.offsetWidth; node.classList.add("slide");
  node.addEventListener("animationend", (e) => { if (e.target === node) node.classList.remove("slide"); }, { once: true });
}
/* 雰囲気（明るめ・暗め）を変えたとき：ページ全体の色を、なめらかに入れ替える（使えるブラウザだけ） */
function crossfade(fn) {
  if (document.startViewTransition && !matchMedia("(prefers-reduced-motion: reduce)").matches) document.startViewTransition(fn); else fn();
}
/* 描き直しが終わってから出す（id か要素を渡す） */
function appearSoon(...xs) { setTimeout(() => { for (const x of xs) appear(typeof x === "string" ? $(x) : x); }, 0); }
/* 開いた details の中身をふわっと出す（「タイトル・概要・候補日を直す」・プライバシーなど） */
if (typeof document !== "undefined") document.addEventListener("toggle", (e) => {
  const d = e.target;
  if (d.tagName === "DETAILS" && d.open && d.closest(".wrap")) for (const c of d.children) if (c.tagName !== "SUMMARY") appear(c);
}, true);

/* ---------- 保存中の幕（値は MOTION と app.css の :root。prototype/motion-lab.html で調整できる） ----------
   ・すぐ終わる通信でちらつかないよう、MOTION.delay（140ms）より早く終われば出さない
   ・一度出したら MOTION.min（600ms）は出しておき、終わったら静かに消す（✓ などの印は出さない。利用者の指定）。失敗はボタンを揺らし、理由は各欄の知らせに出す
   ・opt.box：覆う欄（"full" で画面ぜんぶ）。opt.btn：押したボタン（終わるまで押せなくし、失敗で揺らす）
   ・opt.keep：成功したら幕を消さない（そのままページを移るとき） */
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
/* 動きのうち、JS で決める値（CSS で決める値は app.css の :root。どちらも MOTION_PARAMS で調整できる） */
const MOTION = { delay: 140, min: 600, slowAfter: 4000, popCap: 60, longPress: 350, dragSlop: 8 };
function loaderEl() { return el("div", { class: "ld-week", "aria-hidden": "true" }, ...Array.from({ length: 7 }, (_, i) => el("i", { style: { "--i": i } }))); }
async function withLoading(opt, task) {
  const full = opt.box === "full", host = full ? document.body : opt.box;
  let veil = host.querySelector(":scope > .veil");
  if (!veil) { veil = el("div", { class: "veil" + (full ? " full" : ""), role: "status", "aria-live": "polite" }, el("div", { class: "veil-in" })); host.append(veil); }
  const inner = veil.firstChild;
  // 欄が縦に長くても、いま見えている部分の真ん中に出す
  const place = () => {
    if (full) { inner.style.top = "50%"; return; }
    const r = host.getBoundingClientRect(), top = Math.max(r.top, 0), bot = Math.min(r.bottom, innerHeight);
    inner.style.top = `${Math.max(48, Math.min(r.height - 48, (top + bot) / 2 - r.top))}px`;
  };
  let shownAt = 0, slow;
  const timer = setTimeout(() => {
    shownAt = performance.now(); place();
    inner.replaceChildren(loaderEl(), el("div", { class: "veil-msg", text: opt.msg }), el("div", { class: "veil-sub", text: opt.sub || "" }));
    veil.classList.add("show");
    slow = setTimeout(() => { const s = inner.querySelector(".veil-sub"); if (s && !opt.sub) s.textContent = "少し時間がかかっています…"; }, opt.slowAfter ?? MOTION.slowAfter);
  }, opt.delay ?? MOTION.delay);
  if (opt.btn) opt.btn.disabled = true;
  host.setAttribute("aria-busy", "true");
  let result, error;
  try { result = await task(); } catch (e) { error = e; }
  clearTimeout(timer); clearTimeout(slow);
  if (shownAt && !(opt.keep && !error)) {
    const left = (opt.min ?? MOTION.min) - (performance.now() - shownAt); if (left > 0) await sleep(left);
    veil.classList.remove("show");
  }
  host.removeAttribute("aria-busy");
  if (opt.btn && !(opt.keep && !error)) {
    opt.btn.disabled = false;
    if (error) { opt.btn.classList.remove("shake"); void opt.btn.offsetWidth; opt.btn.classList.add("shake"); }
  }
  if (error) throw error;
  return result;
}

async function api(path, body) {
  const opt = body === undefined ? { cache: "no-store" }
    : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
  let r, d = null;
  try { r = await fetch(path, opt); } catch (e) { throw new Error("通信できませんでした。電波の良いところでもう一度試してください"); }
  try { d = await r.json(); } catch (e) { /* 中身が JSON でない */ }
  if (!r.ok || !d || d.ok === false) throw new Error((d && d.error) || `通信がうまくいきませんでした（${r.status}）`);
  return d;
}

/* ---------- このブラウザに残すもの（編集の鍵・開いた履歴）。使えなくてもページは動く ---------- */
const memoryStore = {};
const store = {
  get(k, fallback) { try { const v = localStorage.getItem(k); return v ? JSON.parse(v) : fallback; } catch (e) { return memoryStore[k] ?? fallback; } },
  set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); return true; } catch (e) { memoryStore[k] = v; return false; } },
};
const keyName = (eid) => `awasegoyomi:keys:${eid}`;
const myKeys = (eid) => store.get(keyName(eid), { people: {}, admin: null });
function saveKeys(eid, keys) { if (!store.set(keyName(eid), keys)) setStatus("このブラウザでは編集の鍵を保存できません。ページを閉じると編集できなくなります。", true); }
function remember(ev) {
  const h = store.get("awasegoyomi:history", []).filter((x) => x.id !== ev.id);
  h.unshift({ id: ev.id, title: ev.title, first: ev.first, last: ev.last });
  store.set("awasegoyomi:history", h.slice(0, 20));
}

/* ---------- 配色（サーバーが決めた CSS の変数をそのまま当てる） ----------
   雰囲気は、作った人が日程あわせごとに決め（ev.theme）、見る人もこのブラウザで「明るめ」「暗め」に切り替えられる（ev.themes） */
const viewerTone = () => store.get("awasegoyomi:tone", "auto");
function themeFor(ev) {
  const t = viewerTone();
  return t !== "auto" && ev.themes && ev.themes[t] ? ev.themes[t] : ev.theme;
}
function renderTone() {
  const box = $("toneBox"); box.hidden = false;
  for (const b of box.querySelectorAll("button")) {
    b.setAttribute("aria-checked", String(b.dataset.tone === viewerTone()));
    b.onclick = () => crossfade(() => { store.set("awasegoyomi:tone", b.dataset.tone); renderTone(); if (S.data) applyTheme(themeFor(S.data.event)); });
  }
}
function applyTheme(theme) {
  const root = document.documentElement.style;
  for (const [k, v] of Object.entries(theme || {})) root.setProperty(k, v);
  document.documentElement.dataset.themed = "1";
}
function renderPalette(p) {
  const box = $("palette"); box.textContent = ""; box.hidden = false;
  const strip = el("div", { class: "strip" });
  p.colors.forEach((c) => strip.append(el("span", { title: `${c.name} ${c.hex}`, style: { background: c.hex } })));
  box.append(strip);   // 配色の出どころの説明文は出さない（利用者の指定）
}

/* =================================================================
   作るページ
   ================================================================= */
/* ---------- タップで日を選ぶカレンダー（作るページの範囲と、候補日を足すときに使う） ----------
   box に「‹ 年月 ›」と月の表を描く。cellFn(iso, d, wd) が各日のボタンを返す */
function renderPicker(box, P, cellFn) {
  box.textContent = "";
  const ym = `${P.month.getFullYear()}-${pad(P.month.getMonth() + 1)}`;
  // 月を移ったら、表を移った向きから滑らせて出す（--slide-x）
  const move = (n) => { P.month = new Date(P.month.getFullYear(), P.month.getMonth() + n, 1); P.redraw(); slideIn(box.querySelector(".month") || box.lastElementChild, n); };
  box.append(el("div", { class: "pnav" },
    el("button", { type: "button", class: "small", "aria-label": "前の月", text: "‹", onclick: () => move(-1) }),
    el("span", { class: "pm", text: `${P.month.getFullYear()}年${P.month.getMonth() + 1}月` }),
    el("button", { type: "button", class: "small", "aria-label": "次の月", text: "›", onclick: () => move(1) })));
  box.append(monthGrid(ym, cellFn));
}
const todayIso = () => isoOf(new Date());
/* 候補日の一覧を、続いた日をまとめて書く（例：12/10〜12/12、12/20） */
function dayRuns(days) {
  const out = []; let a = null, b = null;
  for (const k of days) { if (b && daysBetween(dateOf(b), dateOf(k)) === 1) b = k; else { if (a) out.push(a === b ? md(a) : `${md(a)}〜${md(b)}`); a = b = k; } }
  if (a) out.push(a === b ? md(a) : `${md(a)}〜${md(b)}`);
  return out.join("、");
}

/* 足した日が色づく順番：起点の日に近い日から順に（範囲なら、選び始めた日から終わりの日へ広がる） */
/* 印のメニュー：押した枠から広がって開く（--menu-dur・--menu-scale・--menu-y・--menu-stagger で調整）。
   ← → で選び、Enter で決める。Esc・外を押す・スクロールで閉じる。閉じたら押した枠にフォーカスを戻す */
let MENU = null;
function closeMarkMenu(focusBack = true) {
  const mm = MENU; if (!mm) return;
  MENU = null;
  document.removeEventListener("pointerdown", mm.outside, true);
  window.removeEventListener("scroll", mm.onScroll, true);
  window.removeEventListener("resize", mm.onScroll);
  mm.anchor.classList.remove("menu-open"); mm.anchor.removeAttribute("aria-expanded");
  mm.node.classList.remove("open"); mm.node.classList.add("closing");
  const dur = parseFloat(getComputedStyle(mm.node).transitionDuration) * 1000 || 0;
  setTimeout(() => mm.node.remove(), dur + 30);
  if (focusBack && mm.anchor.isConnected) mm.anchor.focus({ preventScroll: true });
}
function openMarkMenu(anchor, opts, current, onPick, kind = "row") {   // kind: row＝○△✕ を横に並べる、list＝プルダウンの選択肢を縦に並べる
  const reopen = MENU && MENU.anchor.id === anchor.id;
  closeMarkMenu(false);
  if (reopen) return;                                   // 同じ枠をもう一度押したら閉じるだけ
  const pick = (v) => { closeMarkMenu(true); onPick(v); };   // 先に枠へフォーカスを戻す（描き直しても id で同じ枠に戻る）
  const items = opts.map(([v, t], i) => el("button", { type: "button", role: "option", class: (kind === "row" ? `mi mi-${v}` : "mi") + (v === current ? " cur" : ""),
    "aria-selected": String(v === current), style: { "--i": Math.min(i, 8) }, onclick: () => pick(v) }, t));   // 遅れは 8 番目で止める（長い一覧でも待たせない）
  const node = el("div", { class: "mkmenu" + (kind === "list" ? " list" : ""), role: "listbox", "aria-label": anchor.getAttribute("aria-label") }, ...items);
  if (kind === "list") node.style.minWidth = `${anchor.getBoundingClientRect().width}px`;
  node.addEventListener("keydown", (e) => {
    const k = items.indexOf(document.activeElement);
    if (e.key === "Escape") { e.preventDefault(); closeMarkMenu(); }
    else if (e.key === "ArrowRight" || e.key === "ArrowDown") { e.preventDefault(); items[(k + 1) % items.length].focus(); }
    else if (e.key === "ArrowLeft" || e.key === "ArrowUp") { e.preventDefault(); items[(k - 1 + items.length) % items.length].focus(); }
    else if (e.key === "Tab") closeMarkMenu();
  });
  document.body.append(node);
  // 枠の下に出す。下に入らなければ上に。左右は画面の中に収める。広がる起点は枠の中心。
  // スクロールしたら枠についていく（枠が画面から出たら閉じる）
  const place = (first) => {
    if (!anchor.isConnected) {                          // 描き直されたら、同じ id の新しい枠につけ直す
      const a = document.getElementById(anchor.id);
      if (!a) { closeMarkMenu(false); return; }
      anchor = a; mm.anchor = a; a.classList.add("menu-open"); a.setAttribute("aria-expanded", "true");
    }
    const r = anchor.getBoundingClientRect(), gap = 4;
    if (!first && (r.bottom < 0 || r.top > innerHeight)) { closeMarkMenu(false); return; }
    // 長い一覧は、入る高さまでに縮めて中をスクロールさせる（下と上の広いほうに出す）
    const roomB = innerHeight - r.bottom - gap - 8, roomA = r.top - gap - 8;
    if (first) node.style.maxHeight = "";
    const full = node.scrollHeight;
    const below = full <= roomB || (full > roomA && roomB >= roomA);
    if (kind === "list") node.style.maxHeight = `${Math.max(120, Math.min(full, below ? roomB : roomA, 360))}px`;
    const w = node.offsetWidth, h = node.offsetHeight;
    const left = Math.max(8, Math.min(innerWidth - w - 8, kind === "list" ? r.left : r.left + r.width / 2 - w / 2));
    const top = below ? r.bottom + gap : r.top - gap - h;
    Object.assign(node.style, { left: `${left}px`, top: `${top}px`, transformOrigin: `${r.left + r.width / 2 - left}px ${below ? "0" : "100%"}` });
    node.classList.toggle("below", below); node.classList.toggle("above", !below);
  };
  const mm = { node, anchor };
  place(true);
  void node.offsetWidth; node.classList.add("open");
  anchor.classList.add("menu-open"); anchor.setAttribute("aria-expanded", "true");
  mm.outside = (e) => { if (!node.contains(e.target) && !mm.anchor.contains(e.target)) closeMarkMenu(false); };
  mm.onScroll = () => place(false);
  MENU = mm;
  document.addEventListener("pointerdown", mm.outside, true);
  window.addEventListener("scroll", mm.onScroll, true);
  window.addEventListener("resize", mm.onScroll);
  const cur = items.find((b) => b.classList.contains("cur")) || items[0];
  if (kind === "list") node.scrollTop = Math.max(0, cur.offsetTop - node.clientHeight / 2 + cur.offsetHeight / 2);   // 選んでいる項目を真ん中に
  cur.focus({ preventScroll: true });
}
/* プルダウン（select）を、印のメニューと同じ動きで開くメニューに置き換える。
   select はそのまま残して隠し、値の出し入れ（value・change）はこれまでどおり select で行う。
   ボタンには選んでいる項目の文字を出す。select の中身や値が変わったら、ボタンの文字もそろえる */
let FSEL_N = 0;
function fancySelect(sel) {
  if (sel.dataset.fancy || sel.closest(".tune")) return;
  sel.dataset.fancy = "1";
  const text = el("span", { class: "fsel-t" });
  const btn = el("button", { type: "button", class: "fsel", id: sel.id ? `${sel.id}-btn` : `fsel-${++FSEL_N}`, "aria-haspopup": "listbox",
    "aria-label": sel.getAttribute("aria-label") || (sel.labels && sel.labels[0] ? sel.labels[0].querySelector("span")?.textContent || null : null) },
  text, el("i", { class: "fsel-c", "aria-hidden": "true" }));
  const sync = () => { const o = sel.options[sel.selectedIndex]; text.textContent = o ? o.text : ""; btn.disabled = sel.disabled; };
  for (const k of ["value", "selectedIndex"]) {          // コードから値を入れたときも、ボタンの文字を変える
    const d = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, k);
    Object.defineProperty(sel, k, { configurable: true, get() { return d.get.call(this); }, set(v) { d.set.call(this, v); sync(); } });
  }
  new MutationObserver(sync).observe(sel, { childList: true, subtree: true, attributes: true, characterData: true });
  sel.addEventListener("change", sync);
  btn.addEventListener("click", () => openMarkMenu(btn, [...sel.options].map((o) => [o.value, o.text]), sel.value, (v) => {
    if (v === sel.value) return;
    sel.value = v; sel.dispatchEvent(new Event("input", { bubbles: true })); sel.dispatchEvent(new Event("change", { bubbles: true }));
    const id = btn.id; setTimeout(() => { const b = $(id); if (b && document.activeElement === document.body) b.focus({ preventScroll: true }); }, 0);   // 描き直されても同じボタンに戻す
  }, "list"));
  sel.classList.add("fsel-native"); sel.tabIndex = -1; sel.setAttribute("aria-hidden", "true");
  sel.after(btn); sync();
}
function enhanceSelects(root) { if (root) for (const s of root.querySelectorAll("select")) fancySelect(s); }
function popOrder(days, from) {
  if (!days.length) return null;
  const base = days.includes(from) && days.length > 1 ? (from === days[0] ? days[days.length - 1] : from === days[days.length - 1] ? days[0] : from) : from;
  const dist = days.map((d) => Math.abs(daysBetween(dateOf(base), dateOf(d)))), min = Math.min(...dist);
  return new Map(days.map((d, i) => [d, Math.min(dist[i] - min, MOTION.popCap)]));   // 長い範囲でも、遅れは MOTION.popCap 日分まで
}

/* 範囲のタップ（/date の画面と同じ決まり）：開始日 → 終了日。決まったあとは、後ろをタップで伸ばし、前をタップで開始日を移し、
   中をタップで近い方の端を動かす */
function tapRange(R, key) {
  const diff = (a, b) => daysBetween(dateOf(a), dateOf(b));
  if (R.start === null) { R.start = key; R.end = null; }
  else if (R.end === null) { if (key < R.start) R.start = key; else R.end = key; }
  else if (key > R.end) R.end = key;
  else if (key < R.start) R.start = key;
  else if (diff(R.start, key) < diff(key, R.end)) R.start = key;
  else R.end = key;
}

/* =================================================================
   作るページ
   ================================================================= */
function initCreate() {
  $("create").hidden = false;
  document.querySelector(".brand").hidden = true;   // 見出しの「あわせ暦」と二重になるので出さない（利用者の指定）
  const now = new Date();
  // 日程の選び方は /date の画面と同じ（利用者の指定）：「範囲を選ぶ」「候補にする日を選ぶ」（範囲の外の日を1日ずつ足す）
  // 「候補にしない日を選ぶ」（範囲の中の日を外す）。候補日＝（範囲の中の日 ＋ 1日ずつ選んだ日）− 候補にしない日
  const C = { month: new Date(now.getFullYear(), now.getMonth(), 1), start: null, end: null, hol: {}, pick: "range", add: new Set(), skip: new Set() };
  const cStatus = (text, err) => setStatus(text, err, "cStatus");   // 作るボタンの下に出す（利用者の指定）
  const inR = (k) => C.start !== null && C.end !== null && C.start <= k && k <= C.end;
  const incl = (k) => (inR(k) || C.add.has(k)) && !C.skip.has(k);
  const pruneSkip = () => { for (const k of [...C.skip]) if (!inR(k) && !C.add.has(k)) C.skip.delete(k); };
  const chosen = () => { const s = new Set([...C.add].filter((k) => !C.skip.has(k)));
    if (C.start !== null && C.end !== null) for (let d = dateOf(C.start); isoOf(d) <= C.end; d = addDays(d, 1)) if (!C.skip.has(isoOf(d))) s.add(isoOf(d));
    return [...s].sort(); };
  const tap = (k) => {
    cStatus("");
    const before = new Set(chosen());
    if (C.pick === "add") {
      if (C.skip.has(k)) { C.skip.delete(k); if (!inR(k)) C.add.add(k); }   // 候補にしないにしていた日：候補に戻す
      else if (inR(k)) { cStatus("範囲の中の日は、もう候補日に入っています"); return; }
      else if (C.add.has(k)) C.add.delete(k); else C.add.add(k);         // もう一度タップで外す
    } else if (C.pick === "skip") {
      if (C.skip.has(k)) C.skip.delete(k);                               // もう一度タップで戻す
      else if (inR(k)) C.skip.add(k);
      else if (C.add.has(k)) C.add.delete(k);                            // 範囲の外で1日ずつ選んだ日は、選んだのを取り消す
      else { cStatus("候補日ではありません。色の付いた日をタップしてください", true); return; }
    } else tapRange(C, k);
    pruneSkip();
    C.pop = popOrder(chosen().filter((d) => !before.has(d)), k);
    C.redraw();
  };
  const HINT = {
    range: () => (C.start === null ? "開始日をタップし、続けて終了日をタップしてください。月をまたぐときは ‹ › で月を移ってからタップします。"
      : C.end === null ? "終了日をタップしてください。同じ日をもう一度タップすると1日だけになります。"
        : "範囲より後の日をタップすると範囲が伸び、前の日をタップすると開始日が移ります。範囲の中の日をタップすると、近い方の端がそこへ動きます。"),
    add: () => "候補にしたい日を1日ずつタップしてください（範囲の外でも選べます）。もう一度タップすると外れます。",
    skip: () => "候補にしない日をタップしてください。もう一度タップすると戻ります。",
  };
  C.redraw = () => {
    for (const b of $("cPick").querySelectorAll("button")) b.setAttribute("aria-checked", String(b.dataset.pick === C.pick));
    $("cNote").textContent = HINT[C.pick]();
    renderPicker($("cCal"), C, (iso, d, wd) => {
      const pending = C.end === null && iso === C.start, on = incl(iso) || pending, added = C.add.has(iso) && !inR(iso) && !C.skip.has(iso);
      const past = iso < todayIso(), today = iso === todayIso();
      const st = C.skip.has(iso) ? " rm" : on ? " on" : "";   // 1日ずつ足した日も、範囲の中の候補日と同じ色（濃い色は範囲の両端だけ）
      const pop = C.pop && C.pop.has(iso);
      return el("button", { type: "button", disabled: past, "aria-current": today ? "date" : null, class: "pday" + st + (iso === C.start || iso === C.end ? " edge" : "") + (today ? " today" : "")
        + (C.hol[iso] || wd === 0 ? " sun" : wd === 6 ? " sat" : "") + (C.hol[iso] ? " hol" : "") + (pop ? " pop" : ""), title: C.hol[iso] || "", style: pop ? { "--i": C.pop.get(iso) } : null,
        "aria-pressed": String(on), "aria-label": md(iso) + (C.hol[iso] ? " " + C.hol[iso] : "") + (C.skip.has(iso) ? "（候補にしない）" : added ? "（1日ずつ選んだ候補日）" : on ? "（候補日）" : ""),
        onclick: () => tap(iso) }, String(d));
    });
    C.pop = null;
    const days = chosen();
    $("cSum").textContent = (days.length ? `候補 ${days.length}日：${dayRuns(days)}` : "日程が未選択")
      + (C.start !== null && C.end === null ? `\n範囲：${md(C.start)}〜（終了日をタップ。同じ日をもう一度で1日だけ）` : "");
    const wasHidden = $("cReset").hidden;
    $("cReset").hidden = C.start === null && !C.add.size && !C.skip.size;
    if (wasHidden && !$("cReset").hidden) appear($("cReset"));
  };
  for (const b of $("cPick").querySelectorAll("button")) b.addEventListener("click", () => {
    if (b.dataset.pick === "skip" && !chosen().length) { cStatus("先に範囲か、候補にする日を選んでください", true); return; }
    const changed = C.pick !== b.dataset.pick;
    C.pick = b.dataset.pick; cStatus(""); C.redraw();
    if (changed) appear($("cNote"));                   // 働きを切り替えたら、説明をふわっと出し直す
  });
  for (const b of $("cReset").querySelectorAll("button")) b.addEventListener("click", () => {
    const what = b.dataset.reset;
    if (what !== "days") { C.start = C.end = null; }
    if (what !== "range") { C.add.clear(); C.skip.clear(); }
    if (what === "all") C.pick = "range";
    pruneSkip(); C.redraw(); cStatus(`${{ range: "範囲", days: "1日ずつ選んだ日", all: "選んだ日程" }[what]}を消しました`);
  });
  C.redraw();
  // 祝日の色（読めなくても作るのには困らないので、失敗は黙って無視する）
  fetch("/m/api/holidays").then((r) => r.json()).then((j) => { if (j && j.holidays) { C.hol = j.holidays; C.redraw(); } }).catch(() => {});
  const getSlots = slotPicker($("cSlots"), { d: [600, 1080], n: [1260, 1440] });   // 初期値：昼 10〜18時、夜 21〜24時
  $("createForm").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const days = chosen();
    if (C.start !== null && C.end === null) { cStatus("範囲の終了日をタップしてください（同じ日をもう一度タップすると1日だけ）", true); return; }
    if (!days.length) { cStatus("カレンダーで日程を選んでください", true); return; }
    if (days.length > 120) { cStatus("候補日が多すぎます（120日まで）", true); return; }
    const sl = getSlots();
    if (sl.d[0] >= sl.d[1] || sl.n[0] >= sl.n[1]) { cStatus("時間帯の終わりは、始まりより後にしてください", true); return; }
    cStatus("");
    try {
      // 成功したらそのまま新しいページへ移るので、幕は出したままにする（keep）
      const d = await withLoading({ box: $("createForm"), btn: $("cGo"), msg: "配色を作っています…", sub: "30秒ほどかかることがあります", keep: true },
        () => api("/m/api/create", { title: $("cTitle").value, description: $("cDesc").value, days, first: days[0], last: days[days.length - 1], slots: sl, tone: $("cTone").value }));
      saveKeys(d.id, { people: {}, admin: d.admin });
      location.href = `/m/${d.id}`;
    } catch (e) { cStatus(e.message, true); }
  });
  if (DEBUG_SCREEN === "create-saving") holdLoading({ box: $("createForm"), btn: $("cGo"), msg: "配色を作っています…", sub: "30秒ほどかかることがあります" });
  const h = store.get("awasegoyomi:history", []);
  if (h.length) {
    $("history").hidden = false;
    for (const x of h) $("histList").append(el("li", {}, el("a", { href: `/m/${encodeURIComponent(x.id)}` },
      el("span", { class: "t", text: x.title }), el("span", { class: "d", text: `${md(x.first)}〜${md(x.last)}` }))));
  }
}

/* =================================================================
   予定ファイルの読み込み（あわせ暦の読み取りを引き継いだもの）
   ================================================================= */
function unfoldICS(text) { return text.replace(/\r\n/g, "\n").replace(/\n[ \t]/g, ""); }
function parseICSDate(raw) {
  const m = raw.match(/^(\d{4})(\d{2})(\d{2})(?:T(\d{2})(\d{2})(\d{2}))?(Z)?$/);
  if (!m) return null;
  const [, y, mo, da, hh, mi, se, z] = m;
  if (hh === undefined) return { date: new Date(+y, +mo - 1, +da), allDay: true };
  if (z) return { date: new Date(Date.UTC(+y, +mo - 1, +da, +hh, +mi, +se || 0)), allDay: false };
  return { date: new Date(+y, +mo - 1, +da, +hh, +mi, +se || 0), allDay: false };
}
function parseICS(text) {
  const events = []; let cur = null;
  for (const line of unfoldICS(text).split("\n").map((l) => l.trim()).filter(Boolean)) {
    if (line === "BEGIN:VEVENT") { cur = {}; continue; }
    if (line === "END:VEVENT") { if (cur && cur.start) events.push(cur); cur = null; continue; }
    if (!cur) continue;
    const idx = line.indexOf(":"); if (idx === -1) continue;
    const key = line.slice(0, idx).split(";")[0], value = line.slice(idx + 1);
    if (key === "DTSTART") { const p = parseICSDate(value); if (p) { cur.start = p.date; cur.allDay = p.allDay; } }
    else if (key === "DTEND") { const p = parseICSDate(value); if (p) cur.end = p.date; }
    else if (key === "RRULE") cur.rrule = value;
    else if (key === "STATUS" && value === "CANCELLED") cur.cancelled = true;
    // TRANSP:TRANSPARENT（「予定なし」）は捨てない。Google カレンダーの終日予定は初期設定がこれで、
    // 捨てると終日の予定が入らない。ボットの空き日の判定（/2026-9 など）も、この印に関係なく数えている
  }
  return events.filter((e) => e.start && !e.cancelled).map((e) => ({
    start: e.start, end: e.end || new Date(e.start.getTime() + (e.allDay ? 86400000 : 3600000)), rrule: e.rrule || null, allDay: !!e.allDay,
  }));
}
function parseJSONEvents(text) {
  const data = JSON.parse(text); const arr = Array.isArray(data) ? data : data.events || [];
  return arr.filter((e) => e && e.start && e.end).map((e) => ({ start: new Date(e.start), end: new Date(e.end), rrule: e.rrule || null, allDay: !!e.allDay }))
    .filter((e) => !isNaN(e.start) && !isNaN(e.end));
}
function parseCSV(text) {
  const out = [];
  for (const line of text.split(/\r\n|\n/).map((l) => l.trim()).filter(Boolean)) {
    const cols = line.split(",").map((c) => c.trim());
    if (cols.length < 2 || /^(date|start|開始|日付)/i.test(cols[0])) continue;
    const [d, s, e] = cols;
    if (/^(終日|allday|all day)$/i.test(s)) { const st = new Date(`${d}T00:00:00`); if (!isNaN(st)) out.push({ start: st, end: addDays(st, 1), rrule: null, allDay: true }); continue; }
    const st = new Date(`${d}T${pad5(s)}`), en = new Date(`${d}T${pad5(e)}`);
    if (!isNaN(st) && !isNaN(en)) out.push({ start: st, end: en, rrule: null, allDay: false });
  }
  return out;
}
const pad5 = (t) => (t || "").replace(/^(\d):/, "0$1:");
/* 行の終わりの印（「カレンダー」の入力をエクスポートしたテキスト）：✕ か印なし＝予定、△＝△ を付ける時間、○＝予定なし */
const LINE_MARK = { "○": "o", "◯": "o", "〇": "o", "△": "t", "✕": "x", "×": "x" };
function parseSimpleLines(text) {
  const timedRe = /^(\d{4})[-/](\d{1,2})[-/](\d{1,2})\s+(\d{1,2}:\d{2})\s*[-〜~]\s*(\d{1,2}:\d{2})(?:\s+([○◯〇△✕×]))?/;
  const allDayRe = /^(\d{4})[-/](\d{1,2})[-/](\d{1,2})\s+(終日|allday|all day)/i;
  const out = [];
  for (const raw of text.split(/\r\n|\n/)) {
    const line = raw.trim().replace(/[０-９：／－]/g, (c) => String.fromCharCode(c.charCodeAt(0) - 0xfee0));
    const ad = line.match(allDayRe);
    if (ad) { const st = new Date(+ad[1], +ad[2] - 1, +ad[3]); out.push({ start: st, end: addDays(st, 1), rrule: null, allDay: true }); continue; }
    const m = line.match(timedRe); if (!m) continue;
    const base = `${m[1]}-${pad(+m[2])}-${pad(+m[3])}`;
    const st = new Date(`${base}T${pad5(m[4])}:00`); let en = new Date(`${base}T${pad5(m[5])}:00`);
    if (isNaN(st) || isNaN(en)) continue;
    if (en <= st) en = addDays(en, 1);                 // 23:00-1:00 のように日をまたぐ書き方
    out.push({ start: st, end: en, rrule: null, allDay: false, mark: LINE_MARK[m[6]] || "x" });
  }
  return out;
}
function detectAndParse(text, filename = "") {
  const name = filename.toLowerCase();
  if (name.endsWith(".ics") || text.includes("BEGIN:VCALENDAR")) return { events: parseICS(text), format: "ICS" };
  try { const j = JSON.parse(text); if (Array.isArray(j) || j.events) return { events: parseJSONEvents(text), format: "JSON" }; } catch (_) { /* JSON ではない */ }
  if (name.endsWith(".csv") || /^\s*\d{4}-\d{2}-\d{2}\s*,/.test(text)) { const ev = parseCSV(text); if (ev.length) return { events: ev, format: "CSV" }; }
  const simple = parseSimpleLines(text);
  if (simple.length) return { events: simple, format: simple.some((e) => e.mark && e.mark !== "x") || text.includes(EXPORT_HEAD) || text.includes(EXPORT_HEAD_OLD) ? "あわせ暦のエクスポート" : "テキスト" };
  throw new Error("形式を読み取れませんでした（ヘルプの書き方を見てください）");
}
const WD_CODE = { SU: 0, MO: 1, TU: 2, WE: 3, TH: 4, FR: 5, SA: 6 };
const startOfWeek = (d) => { const r = startOfDay(d); r.setDate(r.getDate() - r.getDay()); return r; };
function occurrenceOn(ev, day) {
  const start = ev.start, dur = ev.end - ev.start;
  const params = {}; ev.rrule.split(";").forEach((p) => { const [k, v] = p.split("="); params[k] = v; });
  const interval = parseInt(params.INTERVAL || "1", 10), count = params.COUNT ? parseInt(params.COUNT, 10) : null;
  const until = params.UNTIL ? parseICSDate(params.UNTIL)?.date : null;
  const diff = daysBetween(start, day);
  if (diff < 0 || (until && startOfDay(day) > startOfDay(until))) return null;
  let ok = false, idx = 0;
  if (params.FREQ === "DAILY") { if (diff % interval === 0) { ok = true; idx = diff / interval; } }
  else if (params.FREQ === "WEEKLY") {
    const by = params.BYDAY ? params.BYDAY.split(",").map((c) => WD_CODE[c.trim().slice(-2).toUpperCase()]).filter((v) => v !== undefined) : [start.getDay()];
    const w = Math.round((startOfWeek(day) - startOfWeek(start)) / (7 * 86400000));
    if (w >= 0 && w % interval === 0 && by.includes(day.getDay())) { ok = true; idx = Math.floor(w / interval) * by.length; }
  } else if (params.FREQ === "MONTHLY") {
    const mdiff = (day.getFullYear() - start.getFullYear()) * 12 + day.getMonth() - start.getMonth();
    if (day.getDate() === start.getDate() && mdiff >= 0 && mdiff % interval === 0) { ok = true; idx = mdiff / interval; }
  } else if (params.FREQ === "YEARLY") {
    const y = day.getFullYear() - start.getFullYear();
    if (day.getMonth() === start.getMonth() && day.getDate() === start.getDate() && y >= 0 && y % interval === 0) { ok = true; idx = y / interval; }
  } else ok = diff === 0;
  if (!ok || (count !== null && idx >= count)) return null;
  const s = new Date(day); s.setHours(start.getHours(), start.getMinutes(), start.getSeconds(), 0);
  return { start: s, end: new Date(s.getTime() + dur) };
}
/* 1つの予定が、ある日のどの時間（分）を埋めるか。終日の予定はその日まるごと */
function intervalsOn(ev, day) {
  const d0 = startOfDay(day), d1 = addDays(d0, 1);
  if (ev.allDay) {
    if (ev.rrule) return occurrenceOn(ev, day) ? [[0, 1440]] : [];
    return d0 >= startOfDay(ev.start) && d0 < ev.end ? [[0, 1440]] : [];
  }
  let s = ev.start, e = ev.end;
  if (ev.rrule) { const occ = occurrenceOn(ev, day); if (!occ) return []; s = occ.start; e = occ.end; }
  const a = Math.max(s, d0), b = Math.min(e, d1);
  return b > a ? [[Math.round((a - d0) / 60000), Math.round((b - d0) / 60000)]] : [];
}
function mergeIntervals(list) {
  const out = [];
  for (const [s, e] of [...list].sort((x, y) => x[0] - y[0] || x[1] - y[1])) {
    const last = out[out.length - 1];
    if (last && s <= last[1]) last[1] = Math.max(last[1], e); else out.push([s, e]);
  }
  return out;
}
function busyFromEvents(events, days) {
  const out = {};
  for (const iso of days) {
    const day = dateOf(iso), list = [];
    for (const ev of events) list.push(...intervalsOn(ev, day));
    if (list.length) out[iso] = mergeIntervals(list).slice(0, 48);
  }
  return out;
}
function unionBusy(a, b) {
  const out = {};
  for (const iso of new Set([...Object.keys(a), ...Object.keys(b)])) out[iso] = mergeIntervals([...(a[iso] || []), ...(b[iso] || [])]).slice(0, 48);
  return out;
}

/* ---------- ○△✕ の判定（サーバーの busy_mark / resolve_mark と同じ） ---------- */
let SLOT_RANGE = { d: [600, 1080], n: [1260, 1440] };   // 日程あわせごとの昼・夜（サーバーから受け取って置き換える）
const slotHours = (slot) => `${SLOT_RANGE[slot][0] / 60}〜${SLOT_RANGE[slot][1] / 60}時`;
const hourText = (h) => (h > 24 ? `${h}時（翌${h - 24}時）` : `${h}時`);
const slotLabel = (slot) => `${SLOT_TEXT[slot]}（${slotHours(slot)}）`;
const isFixed = (p, iso, slot) => !!((p.fixed || {})[iso] || {})[slot];
/* 昼・夜の時間帯を選ぶ欄（1時間きざみ）。box に4つのメニューを描き、値を返す関数を返す */
function slotPicker(box, slots, onChange) {
  box.textContent = "";
  const sel = (val, lo, hi, label) => {
    const s = el("select", { "aria-label": label, onchange: onChange || null },
      ...Array.from({ length: hi - lo + 1 }, (_, i) => lo + i).map((h) => el("option", { value: h * 60, selected: h * 60 === val, text: hourText(h) })));
    return s;
  };
  const rows = {};
  for (const slot of ["d", "n"]) {
    // 夜は日をまたいで 27時（翌3時）まで選べる（利用者の指定）。昼は 0〜24時
    const top = slot === "n" ? 27 : 24;
    const a = sel(slots[slot][0], 0, top - 1, `${SLOT_TEXT[slot]}の始まり`), b = sel(slots[slot][1], 1, top, `${SLOT_TEXT[slot]}の終わり`);
    rows[slot] = [a, b];
    box.append(el("div", { class: "slot-row" }, el("span", { class: "lbl", text: SLOT_TEXT[slot] }), a, el("span", { text: "〜" }), b));
  }
  enhanceSelects(box);
  return () => ({ d: rows.d.map((x) => Number(x.value)), n: rows.n.map((x) => Number(x.value)) });
}
/* サーバーの busy_mark と同じ。夜が 24時を越えるとき（例：21〜27時）は、越えた分を翌日の 0時からの予定で調べる */
function busyMark(ivs, slot, nextIvs) {
  const [s0, e0] = SLOT_RANGE[slot];
  if ((ivs || []).some(([s, e]) => s < Math.min(e0, 1440) && e > s0)) return "x";
  if (e0 > 1440 && (nextIvs || []).some(([s, e]) => s < e0 - 1440 && e > Math.max(s0 - 1440, 0))) return "x";
  return "o";
}
const nextIso = (iso) => isoOf(addDays(dateOf(iso), 1));
/* サーバーの resolve_mark と同じ。予定を読み込んでいない日（あとから足した候補日。busy_days に無い日）は、
   予定と重なる枠だけ ✕ にし、ほかは未入力（null）にする */
function autoMark(p, iso, slot) {
  if (!(p.mode === "detail" && p.busy_set)) return null;
  const m = busyMark(p.busy[iso], slot, p.busy[nextIso(iso)]);
  return p.busy_days && !p.busy_days.includes(iso) && m !== "x" ? null : m;
}
/* 予定を保存するときに一緒に送る、読み込んだ候補日の記録。読み込んだとき（shareImport）だけ今の候補日にし、
   予定を1つ消す・手で足す・すべて消す・元に戻すでは前の記録をそのまま送る（読み込んでいない日を読み込んだことにしない） */
const keepBusyDays = (p) => (p.busy_days ? p.busy_days.slice() : null);
/* 予定を受け取る日：候補日と、その翌日（夜が 24時を越えるときの未明の分） */
const busyDays = () => [...new Set(S.data.event.days.flatMap((iso) => [iso, nextIso(iso)]))].sort();
function resolveMark(p, iso, slot) { return (p.marks[iso] || {})[slot] || autoMark(p, iso, slot); }
/* 枠の濃さ（サーバーの heat_level と同じ）：✕ が1人でもいる・誰も入力していない → 白（0）、
   入力した全員が ○ → いちばん濃い（5）、○ と △ だけ → 入力した人数に対する ○ の割合で 1〜4 */
function heatLevel(c) {
  const entered = c.o + c.t + c.x;
  if (c.x > 0 || entered === 0) return 0;
  if (c.o === entered) return 5;
  return 1 + Math.min(3, Math.floor(c.o / entered * 4));
}

/* =================================================================
   調整のページ
   ================================================================= */
const S = {
  eid: document.body.dataset.event, data: null, keys: null, current: null, bulkDates: new Set(), tapDates: new Set(), pickMode: false, bulkSlots: new Set(["d", "n"]),
  unsaved: false, saving: false, selectedDay: null, pending: null, joining: false, roughTab: "input",
};

function me() { return S.data && S.data.people.find((p) => p.id === S.current); }

function initEvent() {
  S.keys = myKeys(S.eid);
  // 別の端末で編集するためのリンク（#p=参加者.鍵）と、作った人のリンク（#a=鍵）を受け取る
  const h = new URLSearchParams(location.hash.slice(1));
  if (h.get("p")) { const [pid, key] = h.get("p").split("."); if (pid && key) S.keys.people[pid] = key; }
  if (h.get("a")) S.keys.admin = h.get("a");
  if (location.hash) { saveKeys(S.eid, S.keys); history.replaceState(null, "", location.pathname); }
  $("joinForm").addEventListener("submit", onJoin);
  $("jCancel").addEventListener("click", () => { S.joining = false; renderMine(); });
  // コピーする URL には、中身が変わるたびに変わる印（?v=…）を付ける。Discord はプレビューを約30分キャッシュするが、
  // URL が変われば取り直すので、貼り直すと最新のプレビューになる
  $("copyUrl").addEventListener("click", () => copyText(`${location.origin}${location.pathname}?v=${S.data ? S.data.event.version : ""}`, $("copyUrl"), "コピーしました"));
  $("saveImg").href = `/m/${S.eid}/image.png`;
  $("saveImg").setAttribute("download", "awasegoyomi.png");
  $("removeEvent").addEventListener("click", onRemoveEvent);
  $("editForm").addEventListener("submit", onSaveEdit);
  $("eCancel").addEventListener("click", () => { E.dirty = false; E.add.clear(); E.rm.clear(); E.anchor = null; E.hint = null; renderEdit(); setStatus("", false, "eStatus"); });
  initEditPicker();
  $("jumpMine").addEventListener("click", jumpToMine);
  initOut();
  $("mPrev").addEventListener("click", () => goMonth(-1));
  $("mNext").addEventListener("click", () => goMonth(1));
  $("overview").addEventListener("scroll", queueMonthNav, { passive: true });
  window.addEventListener("resize", queueMonthNav);
  for (const id of ["eTitle", "eDesc"]) $(id).addEventListener("input", () => { E.dirty = true; });
  const g = $("skelGrid"); for (let i = 0; i < 35; i++) g.append(el("div", { class: "sk", style: { "--i": i } }));
  $("skel").hidden = false;
  if (DEBUG_SCREEN === "loading") return;   // デバッグ：読み込み中の仮の形のまま止める
  load(true);
  // ほかの人の入力を30秒ごとに取り込む。入力欄を操作している間と、保存を待っている間は描き直さない
  const idle = () => document.visibilityState === "visible" && !S.saving && !S.unsaved && !MENU   // 印のメニューを開いている間も描き直さない
    && !(document.activeElement && document.activeElement.closest && document.activeElement.closest("#mine input, #mine textarea, #mine select, #editBox input, #editBox textarea"))
    && !E.dirty;
  setInterval(() => { if (idle()) load(false); }, 30000);
  document.addEventListener("visibilitychange", () => { if (idle()) load(false); });
}

async function load(first) {
  try {
    const path = `/m/api/event/${encodeURIComponent(S.eid)}`;
    const d = S.keys.admin ? await api(`${path}/view`, { admin: S.keys.admin }) : await api(path);
    accept(d);
    if (first) { setStatus(""); applyDebugScreen(); }
  } catch (e) {
    if (first) { $("skel").hidden = true; setStatus(e.message, true); $("title").textContent = "日程あわせが見つかりません"; $("lead").textContent = ""; }
  }
}

/* サーバーの答えを受け取って画面を描き直す。まだ保存していない自分の入力は、サーバーの値で上書きしない */
const OWN_FIELDS = ["name", "memo", "mode", "marks", "fixed"];
function accept(d) {
  const mine = me();
  const keep = mine && S.unsaved ? Object.fromEntries(OWN_FIELDS.map((k) => [k, mine[k]])) : null;
  S.data = d; SLOT_RANGE = d.slots || SLOT_RANGE;
  $("lgD").textContent = `上＝${slotLabel("d")}`; $("lgN").textContent = `下＝${slotLabel("n")}`;
  const ev = d.event;
  // 鍵を持っているのに、もういない参加者（削除された）は忘れる
  for (const pid of Object.keys(S.keys.people)) if (!d.people.some((p) => p.id === pid)) delete S.keys.people[pid];
  if (!S.current || !d.people.some((p) => p.id === S.current)) S.current = Object.keys(S.keys.people).find((pid) => d.people.some((p) => p.id === pid)) || null;
  if (keep && me() && me().id === mine.id) Object.assign(me(), keep);
  document.title = `${ev.title} — あわせ暦`;
  $("title").textContent = ev.title;
  const contiguous = daysBetween(dateOf(ev.first), dateOf(ev.last)) + 1 === ev.days.length;
  $("lead").textContent = `${md(ev.first)} 〜 ${md(ev.last)}${contiguous ? "" : `（候補 ${ev.days.length}日）`}・${d.people.length}人が入力`;
  $("desc").textContent = ev.description || ""; $("desc").hidden = !ev.description;
  applyTheme(themeFor(ev)); renderTone(); renderPalette(ev.palette); remember(ev);
  $("jumpRow").hidden = Object.keys(S.keys.people).length > 0;   // このブラウザでまだ参加していない人にだけ出す
  if ($("event").hidden) { $("skel").hidden = true; $("event").hidden = false; $("event").classList.add("fade-in"); }
  renderBest(); renderOverview(); renderDay(); renderPeople(); renderMine(); renderEdit(); fitBest();
  if ($("outDlg").open) renderOut();                   // 開いている間にほかの人の入力が届いたら、出力も新しくする
}

/* ---------- 候補 ---------- */
function renderBest() {
  const ol = $("best"); ol.textContent = "";
  const n = S.data.people.length;
  if (!n) { $("bestNote").textContent = "まだ誰も入力していません。下の「あなたの入力」から参加してください。"; return; }
  if (!S.data.best.length) { $("bestNote").textContent = "○ か △ の付いた枠がまだありません。"; return; }
  $("bestNote").textContent = "";   // 並び順の説明は出さない（利用者の指定）。候補が無いときの案内だけ出す
  for (const b of S.data.best) {
    const all = b.o === n, ok = b.x + b["-"] === 0;
    ol.append(el("li", {}, el("button", { type: "button", class: "best-item" + (all ? " all" : ok ? " ok" : ""), onclick: () => selectDay(b.day) },
      el("span", { class: "when", text: `${md(b.day)} ${SLOT_TEXT[b.slot]}` }),
      el("span", { class: "counts" }, countChip("o", b.o), countChip("t", b.t), countChip("x", b.x), b["-"] ? el("span", { class: "c none", text: `未${b["-"]}` }) : null))));
    // 「★ 全員 ○」「✕なし」は出さない（利用者の指定。✕ の数は横の「×0」で分かる）
  }
}
/* 候補の数：PC など広い画面（2列）では、みんなのカレンダーの欄の高さに収まるだけ出す（横に余白を作らない。利用者の指定）。
   1列の画面では今までどおり5つ。カレンダーの欄の高さが変わったとき（日の詳細・描き直し・画面の幅）にも数え直す */
const BEST_MIN = 5;
function fitBest() {
  const items = [...$("best").children]; if (!items.length) return;
  const wide = matchMedia("(min-width: 960px)").matches;
  items.forEach((li, i) => li.classList.toggle("cut", !wide && i >= BEST_MIN));
  if (!wide) return;
  const a = $("allBox"), b = $("bestBox");
  a.style.alignSelf = "start"; b.style.alignSelf = "start";          // 測る間だけ、引き伸ばしをやめて中身の高さにする
  const limit = a.getBoundingClientRect().height;
  for (let i = items.length - 1; i >= BEST_MIN && b.getBoundingClientRect().height > limit; i--) items[i].classList.add("cut");
  a.style.removeProperty("align-self"); b.style.removeProperty("align-self");
}
let fitQueued = false;
const queueFit = () => { if (fitQueued) return; fitQueued = true; requestAnimationFrame(() => { fitQueued = false; if (S.data) fitBest(); }); };
window.addEventListener("resize", queueFit);
if (document.fonts && document.fonts.ready) document.fonts.ready.then(queueFit);   // 文字の形が届くと高さが変わる
/* ---------- 候補をテキストで出力（候補の欄の「出力」で開くモーダル） ----------
   出力する範囲（利用者の指定）：上位 N 件・全員 ◯・◯△（✕ と未入力が無く △ がいる）・両方（✕ と未入力が無い）。
   1行に 日付・時間帯・内訳。内訳は ◯ の人数と、△・✕・未入力の人数（名前）。どれも日付順（同じ日は昼→夜） */
const OUT = { mode: "top", n: 5 };
const OUT_DESC = {
  top: "候補の順位の上から、指定した件数を出します（日付順に並べます）。",
  all: "入力した全員が ◯ の枠をすべて出します。",
  ot: "✕ と未入力が無く、△ が1人以上いる枠をすべて出します。",
  both: "全員 ◯ と ◯△ を合わせて出します（✕ と未入力が無い枠すべて）。",
};
function outRows() {
  const ev = S.data.event, n = S.data.people.length, t = S.data.tally;
  let rows;
  if (OUT.mode === "top") rows = S.data.best.slice(0, OUT.n).map((b) => [b.day, b.slot]);
  else {
    rows = [];
    for (const day of ev.days) for (const slot of ["d", "n"]) {
      const c = t[day][slot];
      if (!n || c.x + c["-"] > 0) continue;               // ✕ か未入力がいる枠は出さない
      const allO = c.o === n;
      if (OUT.mode === "all" ? allO : OUT.mode === "ot" ? !allO && c.t > 0 : true) rows.push([day, slot]);
    }
  }
  return rows.sort((a, b) => (a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : a[1] === b[1] ? 0 : a[1] === "d" ? -1 : 1));
}
function outLine(day, slot) {
  const by = { o: [], t: [], x: [], "-": [] };
  for (const p of S.data.people) by[resolveMark(p, day, slot) || "-"].push(p.name);
  const part = (sym, names, named) => (names.length ? `${sym}${names.length}${named ? `(${names.join("・")})` : ""}` : "");
  return `${md(day)} ${SLOT_TEXT[slot]} ${part("◯", by.o, false)}${part("△", by.t, true)}${part("✕", by.x, true)}${part("未", by["-"], true)}`;
}
function renderOut() {
  for (const b of $("outPick").querySelectorAll("button")) b.setAttribute("aria-checked", String(b.dataset.mode === OUT.mode));
  const top = OUT.mode === "top";
  $("outN").disabled = !top; $("outNBox").setAttribute("aria-disabled", String(!top));
  $("outDesc").textContent = OUT_DESC[OUT.mode];
  const rows = outRows(), h = (m) => String(m / 60);
  const slotLine = (s) => `${SLOT_TEXT[s]}: ${h(SLOT_RANGE[s][0])}-${h(SLOT_RANGE[s][1])}:00`;
  const text = rows.length ? ["候補日", "", ...rows.map(([d, s]) => outLine(d, s)), "", slotLine("n"), slotLine("d")].join("\n") : "";
  $("outText").value = text; $("outText").hidden = !rows.length;
  $("outCopy").disabled = !rows.length;
  $("outNote").textContent = rows.length ? `${rows.length}件` : (S.data.people.length ? "当てはまる枠はありません" : "まだ誰も入力していません");
}
function initOut() {
  const dlg = $("outDlg");
  $("outOpen").addEventListener("click", () => { renderOut(); dlg.showModal(); });
  $("outClose").addEventListener("click", () => dlg.close());
  dlg.addEventListener("click", (e) => { if (e.target === dlg) dlg.close(); });   // 枠の外（背景）を押したら閉じる
  for (const b of $("outPick").querySelectorAll("button")) b.addEventListener("click", () => { const changed = OUT.mode !== b.dataset.mode; OUT.mode = b.dataset.mode; renderOut(); if (changed) { appear($("outDesc")); appear($("outText")); } });
  $("outN").addEventListener("input", () => {
    const v = Math.round(Number($("outN").value));
    if (v >= 1) { OUT.n = Math.min(20, v); renderOut(); }
  });
  $("outN").addEventListener("change", () => { $("outN").value = OUT.n; });
  $("outCopy").addEventListener("click", () => copyText($("outText").value, $("outCopy"), "コピーしました"));
}
const countChip = (m, v) => el("span", { class: `c m-${m}`, text: `${MARK_TEXT[m]}${v}` });

/* ---------- みんなのカレンダー ---------- */
function monthsOf(days) {
  const out = []; const seen = new Set();
  for (const iso of days) { const k = iso.slice(0, 7); if (!seen.has(k)) { seen.add(k); out.push(k); } }
  return out;
}
function monthGrid(ym, cellFn, headFn) {
  const [y, m] = ym.split("-").map(Number);
  const wrap = el("div", { class: "month" }, el("h3", { class: "mh" }, el("span", { class: "y", text: `${y}` }), el("span", { class: "m", text: `${m}月` })));
  const grid = el("div", { class: "grid" });
  WD.forEach((w, i) => grid.append(headFn ? headFn(w, i) : el("div", { class: "wd" + (i === 0 ? " sun" : i === 6 ? " sat" : ""), text: w })));
  const first = new Date(y, m - 1, 1), lastDay = new Date(y, m, 0).getDate();
  for (let i = 0; i < first.getDay(); i++) grid.append(el("div", { class: "blank" }));
  for (let d = 1; d <= lastDay; d++) grid.append(cellFn(isoOf(new Date(y, m - 1, d)), d, new Date(y, m - 1, d).getDay()));
  wrap.append(grid);
  return wrap;
}
function renderOverview() {
  const box = $("overview"), keep = box.scrollLeft; box.textContent = "";   // 描き直しても、横のスクロールの位置は保つ
  const days = new Set(S.data.event.days), n = S.data.people.length;
  // 複数の月：PC など広い画面（2列）では月を横に並べ、横にスクロールして移る（欄の高さを1か月分にする。利用者の指定）
  const months = monthsOf(S.data.event.days), multi = months.length > 1;
  box.classList.toggle("multi", multi);
  // 案内は、横に移れるとき（updateMonthNav）だけ出す。指で操作する画面では「スワイプ」と書く
  $("monthHint").textContent = `${months.length}か月あります。「‹」「›」のボタンか、${matchMedia("(pointer: coarse)").matches ? "左右にスワイプ" : "横にスクロール"}すると、ほかの月を見られます`;
  if (multi) { box.tabIndex = 0; box.setAttribute("role", "region"); box.setAttribute("aria-label", "みんなのカレンダー（月ごと）"); }
  else { box.removeAttribute("tabindex"); box.removeAttribute("role"); box.removeAttribute("aria-label"); }
  for (const ym of months) { const g = monthGrid(ym, (iso, d, wd) => {
    if (!days.has(iso)) return el("div", { class: "cell out" }, el("span", { class: "dn", text: d }));
    const halves = ["d", "n"].map((slot) => {
      // マスの中には ○△✕ の人数を出さない（カーソルを合わせても出さない。利用者の指定）。
      // 内訳は、マスをタップすると下の日の詳細に出る。読み上げには、マスの aria-label で伝える
      const c = S.data.tally[iso][slot], lv = heatLevel(c);
      return el("span", { class: `half lv${lv}`, "aria-hidden": "true",
        style: { background: `var(--heat${lv})`, color: `var(--heat-ink${lv})` } });
    });
    const t = S.data.tally[iso];
    return el("button", { type: "button", class: "cell in" + (S.selectedDay === iso ? " sel" : "") + dayClass(iso, wd), title: holName(iso),
      "aria-label": `${md(iso)}${holName(iso) ? " " + holName(iso) : ""} 昼 ○${t.d.o} △${t.d.t} ✕${t.d.x}、夜 ○${t.n.o} △${t.n.t} ✕${t.n.x}`, onclick: () => selectDay(iso) },
    el("span", { class: "dn", text: d }), ...halves);
  }); g.dataset.ym = ym; box.append(g); }
  box.scrollLeft = keep;
  updateMonthNav();
}
/* 月を移るボタン（月を横に並べて、見えていない月があるとき）。前・次の月があるときだけ出し、日程あわせの期間に無い月には移らない（利用者の指定） */
const ymText = (ym) => `${Number(ym.slice(0, 4))}年${Number(ym.slice(5))}月`;
function monthIndex() {
  const box = $("overview"), left = box.getBoundingClientRect().left; let best = 0, d = Infinity;
  [...box.querySelectorAll(".month")].forEach((m, i) => { const x = Math.abs(m.getBoundingClientRect().left - left); if (x < d) { d = x; best = i; } });
  return best;
}
function updateMonthNav() {
  const box = $("overview"), nav = $("monthNav"), ms = [...box.querySelectorAll(".month")];
  nav.hidden = !(box.classList.contains("multi") && box.scrollWidth > box.clientWidth + 1);   // 全部の月が見えているときは出さない
  $("monthHint").hidden = nav.hidden;
  if (nav.hidden) return;
  const i = monthIndex(), prev = $("mPrev"), next = $("mNext"), had = document.activeElement;
  const set = (b, m, text) => { b.hidden = !m; if (m) { b.textContent = text(Number(m.dataset.ym.slice(5))); b.setAttribute("aria-label", `${ymText(m.dataset.ym)}を見る`); } };
  // 画面は「‹」「›」だけ（利用者の指定）。読み上げには月を伝える。2か月ずつ見える幅でも、端まで動いたらその向きのボタンは出さない
  const atStart = box.scrollLeft <= 1, atEnd = box.scrollLeft >= box.scrollWidth - box.clientWidth - 1;
  set(prev, atStart ? null : ms[i - 1], () => "‹"); set(next, atEnd ? null : ms[i + 1], () => "›");
  if (had && had.hidden) (had === prev ? next : prev).focus();   // 押したボタンが端で消えたら、もう一方に移る
}
function goMonth(step) {
  const box = $("overview"), ms = [...box.querySelectorAll(".month")], m = ms[Math.max(0, Math.min(ms.length - 1, monthIndex() + step))];
  if (!m) return;
  box.scrollTo({ left: box.scrollLeft + m.getBoundingClientRect().left - box.getBoundingClientRect().left,
    behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
}
let navQueued = false;
const queueMonthNav = () => { if (navQueued) return; navQueued = true; requestAnimationFrame(() => { navQueued = false; if (S.data) updateMonthNav(); }); };
function selectDay(iso) {
  S.selectedDay = iso; renderOverview(); renderDay(); fitBest(); appear($("day"));
  // 月を横に並べているときは、選んだ日の月まで横に動かす（候補から別の月の日を選んだとき）
  const box = $("overview"), m = box.querySelector(`.month[data-ym="${iso.slice(0, 7)}"]`);
  if (m && box.scrollWidth > box.clientWidth) box.scrollLeft += m.getBoundingClientRect().left - box.getBoundingClientRect().left;
  $("day").scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "nearest" });
}
function renderDay() {
  // 日の詳細：昼・夜の ○△✕ の内訳だけ（利用者の指定）
  const box = $("day"), iso = S.selectedDay;
  if (!iso || !S.data.event.days.includes(iso)) { box.hidden = true; return; }
  box.hidden = false; box.textContent = "";
  const t = S.data.tally[iso];
  box.append(el("div", { class: "head-row" }, el("h3", { text: md(iso) + (holName(iso) ? ` ${holName(iso)}` : "") }), el("button", { type: "button", class: "small", text: "閉じる", onclick: () => { S.selectedDay = null; renderOverview(); renderDay(); fitBest(); } })));
  const count = (c) => `○${c.o} △${c.t} ✕${c.x}${c["-"] ? ` 未${c["-"]}` : ""}`;
  box.append(el("p", { class: "note", text: `昼 ${count(t.d)}　／　夜 ${count(t.n)}` }));
  if (!S.data.people.length) return;
  const table = el("div", { class: "dtable" });
  table.append(el("span", { class: "th", text: "名前" }), el("span", { class: "th c", text: "昼" }), el("span", { class: "th c", text: "夜" }));
  for (const p of S.data.people) {
    table.append(el("span", { class: "nm" }, el("i", { class: "dot", style: { background: p.color } }), el("span", { text: p.name })));
    for (const slot of ["d", "n"]) {
      const m = resolveMark(p, iso, slot);
      table.append(el("span", { class: `mk m-${m || "none"}`, text: m ? MARK_TEXT[m] : "−", title: m ? "" : "未入力" }));
    }
  }
  box.append(table);
}

/* ---------- タイトル・概要・候補日を直す（誰でも。候補日を消すのは作った人だけ） ---------- */
const E = { month: null, add: new Set(), rm: new Set(), dirty: false, pick: "range", anchor: null, drag: null, pop: null, hint: null, suppressUntil: 0 };
/* 候補日を足す選び方
   ・「範囲で選ぶ」：1日目をタップ → 終わりの日をタップで、間の日をまとめて足す（同じ日をもう一度で1日だけ。Esc でやめる）
   ・「1日ずつ選ぶ」：タップで1日ずつ足す・外す
   ・どちらでも、なぞると範囲で選べる。マウスは押したまま、スマホは長押ししてから（そのままの なぞりはページのスクロール）
   ・範囲の中に、まだ足していない日が1日でもあれば「足す」、全部足してあれば「外す」
   ・すでに候補の日は範囲に入れても変えない（消すのは作った人が1日ずつタップ） */
const E_HINT = {
  range: "1日目と終わりの日をタップすると、間の日をまとめて足せます。なぞっても選べます（スマホは長押ししてから）。",
  day: "足したい日をタップしてください。もう一度タップすると外れます。なぞると範囲でまとめて選べます（スマホは長押ししてから）。",
};
const eSelectable = (iso) => iso >= todayIso();
function eRange(a, b) {
  if (a > b) [a, b] = [b, a];
  const cand = new Set(S.data.event.days), days = [];
  for (let d = dateOf(a); isoOf(d) <= b; d = addDays(d, 1)) { const k = isoOf(d); if (eSelectable(k) && !cand.has(k)) days.push(k); }
  return { days, remove: days.length > 0 && days.every((d) => E.add.has(d)) };
}
function eHint(text) { E.hint = text; $("eHint").textContent = text || E_HINT[E.pick]; }
function eCommitRange(a, b) {
  const { days, remove } = eRange(a, b);
  if (!days.length) { eHint("その範囲の日は、もう全部候補日です"); return; }
  for (const d of days) if (remove) E.add.delete(d); else E.add.add(d);
  E.pop = remove ? null : popOrder(days, b);
  E.dirty = true; setStatus("", false, "eStatus");
  eHint(remove ? `${days.length}日を外しました` : `${days.length}日を足しました`);
}
function eTap(iso) {
  E.hint = null;
  if (S.data.event.days.includes(iso)) {
    if (!(S.keys.admin && S.data.admin)) { setStatus("候補日を消せるのは、作った人だけです", true, "eStatus"); return; }
    if (E.rm.has(iso)) E.rm.delete(iso); else E.rm.add(iso);
    E.anchor = null;
  } else if (E.pick === "day") {
    if (E.add.has(iso)) E.add.delete(iso); else { E.add.add(iso); E.pop = popOrder([iso], iso); }
  } else if (!E.anchor) {
    E.anchor = iso; E.hint = `${md(iso)} から。終わりの日をタップしてください（同じ日をもう一度で1日だけ。Esc でやめる）`;
    renderEdit(); return;
  } else { const a = E.anchor; E.anchor = null; eCommitRange(a, iso); renderEdit(); return; }
  E.dirty = true; setStatus("", false, "eStatus"); renderEdit();
}
/* 範囲を選んでいる途中の下書き（点線） */
function ePreview(a, b) {
  const { days, remove } = eRange(a, b), set = new Set(days);
  for (const c of $("eCal").querySelectorAll(".pday[data-iso]")) {
    const on = set.has(c.dataset.iso);
    c.classList.toggle("pv", on); c.classList.toggle("pv-rm", on && remove);
  }
}
function initEditPicker() {
  const cal = $("eCal");
  const cellAt = (x, y) => { const t = document.elementFromPoint(x, y); return t && t.closest ? t.closest("#eCal .pday[data-iso]") : null; };
  const isCand = (iso) => S.data && S.data.event.days.includes(iso);
  cal.addEventListener("pointerdown", (e) => {
    const c = e.target.closest(".pday[data-iso]");
    if (!c || c.disabled || isCand(c.dataset.iso) || (e.pointerType === "mouse" && e.button !== 0)) return;   // 候補日からは なぞり始めない
    const d = E.drag = { from: c.dataset.iso, to: c.dataset.iso, id: e.pointerId, x: e.clientX, y: e.clientY, active: e.pointerType === "mouse", moved: false, touch: e.pointerType !== "mouse" };
    if (d.touch) d.timer = setTimeout(() => {   // 長押し：ここから なぞれる
      if (E.drag !== d) return;
      d.active = true; E.anchor = null; ePreview(d.from, d.to);
      if (navigator.vibrate) navigator.vibrate(10);
      eHint("そのまま なぞってください");
    }, MOTION.longPress);
  });
  cal.addEventListener("pointermove", (e) => {
    const d = E.drag;
    if (!d || e.pointerId !== d.id) return;
    if (!d.active) { if (Math.hypot(e.clientX - d.x, e.clientY - d.y) > MOTION.dragSlop) { clearTimeout(d.timer); E.drag = null; } return; }   // 長押しの前に動いた：スクロール
    const c = cellAt(e.clientX, e.clientY); if (!c || c.dataset.iso === d.to) return;
    d.to = c.dataset.iso; d.moved = true; E.anchor = null;
    ePreview(d.from, d.to);
    const { days, remove } = eRange(d.from, d.to), [lo, hi] = d.from < d.to ? [d.from, d.to] : [d.to, d.from];
    eHint(`${md(lo)}〜${md(hi)}：${days.length}日を${remove ? "外す" : "足す"}`);
  });
  const end = (e, cancel) => {
    const d = E.drag; if (!d || e.pointerId !== d.id) return;
    clearTimeout(d.timer); E.drag = null;
    if (!d.active) return;
    if (cancel) { E.hint = null; renderEdit(); return; }
    if (d.moved || d.touch) { E.suppressUntil = performance.now() + 500; eCommitRange(d.from, d.to); renderEdit(); }   // マウスで動かさなければ、ふつうのクリック
  };
  document.addEventListener("pointerup", (e) => end(e, false));
  document.addEventListener("pointercancel", (e) => end(e, true));
  // 長押しのあとは、指を動かしてもページをスクロールしない
  cal.addEventListener("touchmove", (e) => { if (E.drag && E.drag.active && e.cancelable) e.preventDefault(); }, { passive: false });
  cal.addEventListener("contextmenu", (e) => { if (e.target.closest(".pday")) e.preventDefault(); });
  // 1日目をタップしたあと、マウスを乗せた日までを下書きにする（PC）
  cal.addEventListener("pointerover", (e) => {
    if (!E.anchor || E.drag || e.pointerType !== "mouse") return;
    const c = e.target.closest(".pday[data-iso]"); ePreview(E.anchor, c ? c.dataset.iso : E.anchor);
  });
  cal.addEventListener("pointerleave", () => { if (E.anchor && !E.drag) ePreview(E.anchor, E.anchor); });
  for (const b of $("ePick").querySelectorAll("button")) b.addEventListener("click", () => { const changed = E.pick !== b.dataset.pick; E.pick = b.dataset.pick; E.anchor = null; E.hint = null; renderEdit(); if (changed) appear($("eHint")); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && E.anchor) { E.anchor = null; E.hint = null; renderEdit(); } });
}
function renderEdit() {
  const ev = S.data.event;
  if (!E.dirty) {
    $("eTitle").value = ev.title; $("eDesc").value = ev.description || "";
    E.getSlots = slotPicker($("eSlots"), S.data.slots, () => { E.dirty = true; });
    $("eTone").value = ev.tone || "auto"; $("eTone").onchange = () => { E.dirty = true; };
  }
  if (!E.month) { const f = dateOf(ev.first); E.month = new Date(f.getFullYear(), f.getMonth(), 1); }
  $("eNote").textContent = "調整に追加したい日を選択してください。";   // 文言は利用者の指定（作った人も同じ）
  for (const b of $("ePick").querySelectorAll("button")) b.setAttribute("aria-checked", String(b.dataset.pick === E.pick));
  $("eHint").textContent = E.hint || E_HINT[E.pick];
  const cand = new Set(ev.days);
  E.redraw = renderEdit;
  renderPicker($("eCal"), E, (iso, d, wd) => {
    const isCand = cand.has(iso), past = !eSelectable(iso);
    const st = E.rm.has(iso) ? " rm" : E.add.has(iso) ? " add" : isCand ? " on" : "";
    const today = iso === todayIso(), pop = !!E.pop && E.pop.has(iso) && E.add.has(iso);
    return el("button", { type: "button", "data-iso": iso, disabled: past && !isCand, "aria-current": today ? "date" : null,
      class: "pday" + st + pickDayClass(iso, wd) + (today ? " today" : "") + (E.anchor === iso ? " anchor" : "") + (pop ? " pop" : ""),
      style: pop ? { "--i": E.pop.get(iso) } : null, title: pickHolName(iso),
      "aria-label": md(iso) + (isCand ? "（候補日）" : "") + (E.add.has(iso) ? "（足す）" : "") + (E.rm.has(iso) ? "（消す）" : "") + (E.anchor === iso ? "（範囲の1日目）" : ""),
      onclick: () => { if (performance.now() < E.suppressUntil) return; eTap(iso); } }, String(d));
  });
  E.pop = null;
  const parts = [];
  if (E.add.size) parts.push(`足す ${E.add.size}日：${dayRuns([...E.add].sort())}`);
  if (E.rm.size) parts.push(`消す ${E.rm.size}日：${dayRuns([...E.rm].sort())}（その日の入力も消えます）`);
  $("eSum").textContent = parts.join("\n");
}
async function onSaveEdit(ev) {
  ev.preventDefault();
  if (E.rm.size && !confirm(`${E.rm.size}日の候補日を消します。その日の全員の入力も見えなくなります。`)) return;
  const sl = E.getSlots();
  if (sl.d[0] >= sl.d[1] || sl.n[0] >= sl.n[1]) { setStatus("時間帯の終わりは、始まりより後にしてください", true, "eStatus"); return; }
  setStatus("", false, "eStatus");
  try {
    const d = await withLoading({ box: $("editBox"), btn: $("eSave"), msg: "保存しています…" },
      () => api(`/m/api/event/${S.eid}/edit`, { title: $("eTitle").value, description: $("eDesc").value, slots: sl, tone: $("eTone").value,
        add_days: [...E.add], remove_days: [...E.rm], admin: S.keys.admin }));
    E.dirty = false; E.add.clear(); E.rm.clear(); E.anchor = null; E.hint = null;
    accept(d); setStatus("保存しました", false, "eStatus");
  } catch (e) { setStatus(e.message, true, "eStatus"); }
}

/* ---------- 参加者 ---------- */
function renderPeople() {
  const ul = $("people"); ul.textContent = "";
  const admin = !!S.keys.admin && S.data.admin;
  $("adminRow").hidden = !admin;
  if (!S.data.people.length) ul.append(el("li", { class: "note", text: "まだいません" }));
  for (const p of S.data.people) {
    // 誰でも、どの参加者の入力も編集・削除できる（利用者の指定）。「編集する」で「あなたの入力」の欄にその人を出す
    const own = !!S.keys.people[p.id];
    ul.append(el("li", { class: "person" + (p.id === S.current && !S.joining ? " own" : "") },
      el("i", { class: "dot", style: { background: p.color } }), el("span", { class: "nm", text: p.name }),
      own ? el("span", { class: "tag own", text: "あなた" }) : null,
      el("button", { type: "button", class: "small", text: "編集する", onclick: () => pickPerson(p.id, true) }),
      el("button", { type: "button", class: "small danger", text: "削除", "aria-label": `${p.name} の入力を削除`, onclick: () => onDeletePerson(p, "pStatus") }),
      p.memo ? el("span", { class: "pmemo", text: p.memo }) : null));
  }
}
/* 結果は押したボタンの近く（参加者の一覧の下か、入力の欄）に出す */
async function onDeletePerson(p, where) {
  if (!confirm(`「${p.name}」の入力を削除します。元に戻せません。`)) return;
  try {
    const d = await withLoading({ box: $(where).closest(".box"), msg: "削除しています…" },
      () => api(`/m/api/event/${S.eid}/delete`, { pid: p.id, key: S.keys.people[p.id] || null, admin: S.keys.admin }));
    accept(d); setStatus(`「${p.name}」の入力を削除しました`, false, where);
  }
  catch (e) { setStatus(e.message, true, where); }
}
async function onRemoveEvent() {
  if (!confirm("この日程あわせを、全員の入力ごと削除します。元に戻せません。")) return;
  try {
    await withLoading({ box: "full", btn: $("removeEvent"), msg: "削除しています…", keep: true }, () => api(`/m/api/event/${S.eid}/remove`, { admin: S.keys.admin }));
    store.set(keyName(S.eid), { people: {}, admin: null }); location.href = "/m";
  }
  catch (e) { setStatus(e.message, true, "pStatus"); }
}

/* ---------- あなたの入力 ---------- */
async function onJoin(ev) {
  ev.preventDefault();
  const mode = document.querySelector('input[name="jMode"]:checked').value;
  try {
    const d = await withLoading({ box: $("mine"), btn: $("joinForm").querySelector("button.primary"), msg: "参加しています…" },
      () => api(`/m/api/event/${S.eid}/join`, { name: $("jName").value, mode, admin: S.keys.admin }));
    S.keys.people[d.joined] = d.key; saveKeys(S.eid, S.keys);
    S.current = d.joined; S.joining = false; $("jName").value = "";
    document.querySelector('input[name="jMode"][value="rough"]').checked = true;   // 次に参加する人は入力から
    accept(d); appearSoon("editor"); setStatus(mode === "rough" ? "参加しました。日の枠を押して ○△✕ を選び、「保存する」を押してください" : "参加しました。予定を読み込んでください", false, "mStatus");
  } catch (e) { setStatus(e.message, true, "mStatus"); }
}

/* 見出しの下の「自分の都合を入力する」：入力の欄へ移り、名前の欄に入る（ほかの人を編集していたら、新しく参加するに切り替える） */
async function jumpToMine() {
  if ($("joinForm").hidden && !(await pickPerson(null))) return;
  $("mine").scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "start" });
  $("jName").focus({ preventScroll: true });
  appear($("joinForm"));
}

/* 「あなたの入力」の欄で編集する人を選ぶ。誰でも、どの参加者でも選べる（ブラウザの記録を消しても直せるように） */
async function pickPerson(pid, scroll) {
  if (pid !== S.current && !(await settleUnsaved())) return false;
  if (pid !== S.current) { S.undo = null; S.roughTab = "input"; setStatus("", false, "mStatus"); }
  S.current = pid; S.joining = !pid;
  renderMine(); renderPeople();
  appear(S.joining ? $("joinForm") : $("editor"));
  if (scroll) $("mine").scrollIntoView({ behavior: "smooth", block: "start" });
  return true;
}
function appearAfterSeg() {   // 「カレンダー」「インポート」を切り替えたとき：切り替えの下の中身をふわっと出す
  const seg = $("editor").querySelector(".seg.two"); if (!seg) return;
  for (let n = seg.nextElementSibling; n; n = n.nextElementSibling) appear(n);
}
function renderMine() {
  const box = $("myTabs"); box.textContent = "";
  if (S.data.people.length) {
    const sel = el("select", { id: "whoSel", "aria-label": "編集する人", onchange: (e) => pickPerson(e.target.value || null) },
      el("option", { value: "", selected: S.joining || !me(), text: "新しく参加する" }),
      ...S.data.people.map((p) => el("option", { value: p.id, selected: !S.joining && p.id === S.current, text: p.name + (S.keys.people[p.id] ? "（あなた）" : "") })));
    box.append(el("label", { class: "field who" }, el("span", { text: "編集する人（誰の入力でも直せます）" }), sel));
  }
  const showJoin = S.joining || !me();
  $("joinForm").hidden = !showJoin; $("jCancel").hidden = true;
  $("editor").hidden = showJoin;
  if (!showJoin) renderEditor();
}

function renderEditor() {
  if (MENU) queueMicrotask(() => MENU && MENU.onScroll());   // 開いている印のメニューを、描き直した枠につけ直す
  const p = me(), box = $("editor"); if (!p) return;
  const focusId = document.activeElement && document.activeElement.id;
  box.textContent = "";
  const nameIn = el("input", { id: "eName", value: p.name, "aria-label": "名前" });
  nameIn.addEventListener("input", () => { p.name = nameIn.value; markUnsaved(); });
  box.append(el("div", { class: "row name-row" }, el("label", { class: "field grow" }, el("span", { text: "名前" }), nameIn)));
  const memoIn = el("textarea", { id: "eMemo", rows: 2, placeholder: "例：21時以降なら行けます", "aria-label": "メモ" });
  memoIn.value = p.memo || "";
  memoIn.addEventListener("input", () => { p.memo = memoIn.value; markUnsaved(); });
  box.append(el("label", { class: "field" }, el("span", { text: "メモ（みんなに見えます）" }), memoIn));

  const seg = el("div", { class: "seg two", role: "radiogroup", "aria-label": "入力のしかた" });
  for (const [mode, label, sub] of [["rough", "カレンダー", "自分で ○△✕"], ["detail", "インポート", "読み込んで ○✕"]]) {
    seg.append(el("button", { type: "button", role: "radio", "aria-checked": String(p.mode === mode), class: "seg-btn" + (p.mode === mode ? " on" : ""),
      onclick: () => { if (p.mode !== mode) { p.mode = mode; S.unsaved = true; renderEditor(); appearAfterSeg(); } } }, el("span", { text: label }), el("small", { text: sub })));
  }
  box.append(seg);
  if (p.mode === "detail") box.append(detailPanel(p));
  // 入力は「入力する」「出力する」のタブに分ける。出力（書き出し）はふだん格納しておき、タブで出す（利用者の指定）
  const tab = p.mode === "rough" ? S.roughTab : "input";
  let area = box;
  if (p.mode === "rough") {
    const tabBtn = (id, label) => el("button", { type: "button", role: "tab", id: `tab-${id}`, class: "ptab", "aria-selected": String(tab === id),
      "aria-controls": "roughPanel", tabindex: tab === id ? "0" : "-1", onclick: () => setRoughTab(id),
      onkeydown: (e) => { if (e.key === "ArrowRight" || e.key === "ArrowLeft") { e.preventDefault(); const to = tab === "input" ? "export" : "input"; setRoughTab(to); $(`tab-${to}`).focus(); } } }, label);
    box.append(el("div", { class: "ptabs", role: "tablist", "aria-label": "カレンダー" }, tabBtn("input", "入力する"), tabBtn("export", "出力する")));
    area = el("div", { class: "tabpanel", role: "tabpanel", id: "roughPanel", "aria-labelledby": `tab-${tab}` });
    box.append(area);
    if (tab === "export") area.append(exportPanel(p));   // 入力内容の書き出し（ほかの日程あわせのインポートで使える）
  }

  // まとめて選択：日付 × 時間帯で枠を選び（自分のカレンダーに枠線で出る）、そのあと ○・△・✕・自動に戻す を押して付ける
  const clearName = p.mode === "detail" ? "自動に戻す" : "消す";
  // まとめて選択は「日付の集まり」を選ぶ。曜日のボタンは、その曜日の日をまとめて選ぶ・外す近道。
  // 曜日のボタンは祝日を除く（利用者の指定 a）。「平日」は祝日も含めた月〜金（利用者の指定）。「土日」は土日の祝日も含み、「土日祝」は土日と祝日
  const wdOn = (i) => { const ds = datesOfWeekday(i); return ds.length > 0 && ds.every((x) => S.bulkDates.has(x)); };
  /* まとめて選択の動き：前に描いたときと比べて、いま選ばれたボタン（popon）・選ばれた枠と日（pickin・selin）・外れた枠と日（pickout・selout）にだけ付ける。
     最初に描くときと、人を切り替えたときは動かさない */
  const prevSel = S.selSnap && S.selSnap.who === S.current ? S.selSnap : null;
  const nowSel = { who: S.current, on: new Set(), picked: new Set(), days: new Set() };
  let selJ = 0;
  // 選んだボタンは淡い色から濃い色へ（popon）、外したボタンは濃い色から元の色へ（popoff）。描き直しても色が途切れないようにする（利用者の指定）
  const onCls = (key, on) => {
    if (on) { nowSel.on.add(key); return " on" + (prevSel && !prevSel.on.has(key) ? " popon" : ""); }
    return prevSel && prevSel.on.has(key) ? " popoff" : "";
  };
  const wdBtns = WD.map((w, i) => el("button", { type: "button", class: "tg wdt" + onCls(`wd${i}`, wdOn(i)) + (i === 0 ? " sun" : i === 6 ? " sat" : ""),
    "aria-pressed": String(wdOn(i)), onclick: () => { toggleWeekday(i); renderEditor(); } }, el("span", { text: w })));
  // 全部・平日・土日・土日祝：押すと、その日だけが選ばれた状態にする。すでにその日だけが選ばれているときにもう一度押すと、外す
  const same = (list) => list.length === S.bulkDates.size && list.every((x) => S.bulkDates.has(x));
  const preset = (label, list) => el("button", { type: "button", class: "small" + onCls(`pre-${label}`, !!(list.length && same(list))),
    "aria-pressed": label === "解除" ? null : String(!!(list.length && same(list))),
    onclick: () => {
      S.bulkDates = list.length && !same(list) ? new Set(list) : new Set();
      S.tapDates = new Set();
      renderEditor();
    } }, el("span", { text: label }));
  const evDays = S.data.event.days, wdOf = (x) => dateOf(x).getDay();
  // 時間帯のボタンは、スマホでは時刻を省いて「昼」「夜」だけにする（読み上げには時刻も伝える）
  const slotBtns = ["d", "n"].map((slot) => el("button", { type: "button", class: "tg" + onCls(`slot-${slot}`, S.bulkSlots.has(slot)),
    "aria-pressed": String(S.bulkSlots.has(slot)), "aria-label": slotLabel(slot), onclick: () => { toggleSet(S.bulkSlots, slot); renderEditor(); } },
    el("span", {}, SLOT_TEXT[slot], el("span", { class: "hrs", "aria-hidden": "true", text: `（${slotHours(slot)}）` }))));
  const { targets } = bulkTargets();
  const bulk = el("div", { class: "bulk" },
    el("p", { class: "cap", text: "まとめて選択" }),
    el("div", { class: "bulk-row" }, el("span", { class: "lbl", text: "曜日" }), el("div", { class: "tgs" }, ...wdBtns),
      el("div", { class: "tgs" }, preset("全部", evDays.slice()),
        preset("平日", evDays.filter((x) => wdOf(x) >= 1 && wdOf(x) <= 5)),
        preset("土日", evDays.filter((x) => wdOf(x) === 0 || wdOf(x) === 6)),
        preset("土日祝", evDays.filter((x) => wdOf(x) === 0 || wdOf(x) === 6 || isHol(x))),
        preset("解除", []))));
  // 曜日と日付の行は横長の1行にまとめる（利用者の指定）。「日付」の行の「選択解除」は「解除」と同じ働きなので、「解除」1つにした。選んだ日数は出さない（利用者の指定）
  // 複数選択モード・時間帯（昼・夜）・○△✕ は、カレンダーを見ている間ずっと画面の上に貼り付けて出す（PC・スマホとも。利用者の指定）
  const bulkBar = el("div", { class: "bulk bulkbar", role: "group", "aria-label": "まとめて選択：複数選択モード・時間帯・付ける印" },
    // オン・オフは色だけで見せる（利用者の指定）。読み上げには aria-pressed で伝える
    el("div", { class: "bulk-row" }, el("button", { type: "button", class: "tg pickmode" + onCls("pickmode", S.pickMode), "aria-pressed": String(S.pickMode), "aria-label": "複数選択モード",
      onclick: () => setPickMode(!S.pickMode) }, el("span", {}, "複数選択", el("span", { class: "hrs", text: "モード" })))),
    el("div", { class: "bulk-row" }, el("span", { class: "lbl", text: "時間帯" }), el("div", { class: "tgs" }, ...slotBtns)),
    el("div", { class: "bulk-row" }, el("span", { class: "lbl", text: "選んだ枠に" }),
      el("div", { class: "tgs" }, ...[["o", "○"], ["t", "△"], ["x", "✕"], ["clear", clearName]].map(([k, label]) =>
        el("button", { type: "button", class: `apply pen-${k}`, disabled: !targets.length, onclick: () => paintBulk(k) }, el("span", { text: label }))))));
  if (tab === "input") area.append(el("p", { class: "note", text: p.mode === "detail"
    ? "マスの上が昼、下が夜。予定から ○✕ が自動で付きます。分からない枠は押して △ に。押して選んだ枠（太字）は固定され、複数選択モードでだけ上書きできます。"
    : "マスの上が昼、下が夜。枠を押して ○△✕ を選びます。押して選んだ枠（太字）は固定され、複数選択モードでだけ上書きできます。" }));
  if (tab === "input") area.append(bulk, bulkBar);

  // 自分のカレンダー
  const days = new Set(S.data.event.days);
  const cal = el("div", { class: "months mine" + (S.pickMode ? " picking" : "") });
  for (const ym of monthsOf(S.data.event.days)) cal.append(monthGrid(ym, (iso, d, wd) => {
    if (!days.has(iso)) return el("div", { class: "cell out" }, el("span", { class: "dn", text: d }));
    // 枠ごとのメニュー（利用者の指定）。開くときは枠から広がる動き（--menu-*）
    const halves = ["d", "n"].map((slot) => {
      const manual = (p.marks[iso] || {})[slot], auto = autoMark(p, iso, slot), m = manual || auto;
      const fixed = isFixed(p, iso, slot);
      const picked = S.bulkSlots.has(slot) && S.bulkDates.has(iso) && !protectedSlot(p, iso, slot);   // まとめて選択で変わる枠
      const autoText = p.mode === "detail" ? (auto ? `自動${MARK_TEXT[auto]}` : "自動") : "−";
      // 枠を押すと、○△✕ を横に並べた小さなメニューが枠から開く（ブラウザのメニューは開くときの動きを変えられないので、自前のメニューにした）。
      // 選んだ ○△✕ は「固定」になる。手で付けた印がある枠には「消す」（インポートでは「自動に戻す」）も出す
      const opts = [["o", "○"], ["t", "△"], ["x", "✕"]];
      if (manual) opts.push(["clear", p.mode === "detail" ? "自動に戻す" : "消す"]);
      const now = m ? (fixed ? "固定" : manual ? "まとめて" : "自動") + MARK_TEXT[m] : "未入力";
      // fixed（太字）＝メニューで手で選んだ枠、auto（細字）＝予定から自動
      const mk = S.marked ? S.marked.get(`${iso}-${slot}`) : undefined;   // いま ○△✕ を付けた枠
      const pkey = `${iso}-${slot}`;
      if (picked) nowSel.picked.add(pkey);
      const pmove = !prevSel ? "" : picked && !prevSel.picked.has(pkey) ? " pickin" : !picked && prevSel.picked.has(pkey) ? " pickout" : "";
      const st = {};
      if (mk !== undefined) st["--i"] = Math.min(mk, 40);
      if (pmove) st["--j"] = Math.min(selJ++, 60);
      return el("button", { type: "button", id: `pt-${iso}-${slot}`, class: `paint m-${m || "none"}` + (fixed ? " fixed" : manual ? "" : m ? " auto" : "") + (picked ? " picked" : "") + (mk !== undefined && m ? " marked" : "") + pmove,
        style: Object.keys(st).length ? st : null,
        "aria-haspopup": "listbox", "aria-label": `${md(iso)} ${SLOT_TEXT[slot]}：${now}`,
        title: fixed ? "固定の枠（曜日などのまとめて選択では変わりません。複数選択モードで選ぶと上書きできます）" : "",
        onclick: (e) => openMarkMenu(e.currentTarget, opts, fixed ? manual : null, (v) => setMark(iso, slot, v)) },
        el("small", { text: SLOT_TEXT[slot] }), el("b", { "aria-hidden": "true", text: m ? MARK_TEXT[m] : "−" }));
    });
    // 複数選択モードの間は、日の上に透明なボタンをかぶせて、タップでその日を選ぶ・外す（メニューは開かない）。
    // マウスのドラッグ・指のスワイプで続けて選べる。かぶせたボタンの上ではページは動かない（それ以外の場所のスワイプで上下に動く）
    const chosen = S.bulkDates.has(iso);
    const pick = S.pickMode ? el("button", { type: "button", class: "daypick", "data-iso": iso, "aria-pressed": String(chosen), "aria-label": `${md(iso)}${holName(iso) ? " " + holName(iso) : ""}を${chosen ? "外す" : "選ぶ"}`,
      onpointerdown: (e) => startDrag(e, iso),
      // マウス・指は押した時点で選ぶ（startDrag）。クリックで切り替えるのは、キーボード（Enter・スペース。detail が 0）のときだけ
      onclick: (e) => { if (e.detail !== 0) return; tapPick(iso, !chosen); renderEditor(); } }) : null;
    if (chosen) nowSel.days.add(iso);
    const dmove = !prevSel ? "" : chosen && !prevSel.days.has(iso) ? " selin" : !chosen && prevSel.days.has(iso) ? " selout" : "";
    return el("div", { class: "cell in" + dayClass(iso, wd) + (chosen ? " daysel" : "") + dmove, title: holName(iso),
      style: dmove ? { "--j": Math.min(selJ++, 60) } : null },
      el("span", { class: "dn", text: d }), ...halves, pick);
  }, (w, i) => el("button", { type: "button", class: "wd" + (i === 0 ? " sun" : i === 6 ? " sat" : "") + onCls(`hwd${i}`, !!(datesOfWeekday(i).length && datesOfWeekday(i).every((x) => S.bulkDates.has(x)))),
    "aria-pressed": String(datesOfWeekday(i).length > 0 && datesOfWeekday(i).every((x) => S.bulkDates.has(x))), title: "押すと、この曜日の日（祝日を除く）をまとめて選ぶ・外す", onclick: () => { toggleWeekday(i); renderEditor(); } }, el("span", { text: w }))));
  if (tab === "input") area.append(cal);
  // 複数選択モードの間は、画面の右下にいつでも終えられるボタンを出す（利用者の指定）
  if (S.pickMode && tab === "input") box.append(el("button", { type: "button", class: "pickfloat", "aria-label": "複数選択モードを終える",
    onclick: () => setPickMode(false) }, el("span", { text: "複数選択モード" }), el("b", { "aria-hidden": "true", text: "✕" })));
  if (p.mode === "detail" && Object.keys(p.marks).length) box.append(el("div", { class: "row" }, el("button", { type: "button", class: "small", text: "手で付けた印をすべて消す（自動に戻す）", onclick: () => { p.marks = {}; p.fixed = {}; S.unsaved = true; renderEditor(); } })));

  // 保存のバー：変更は「保存する」を押すまで反映しない（利用者の指定）
  box.append(el("div", { class: "savebar" + (S.unsaved ? " unsaved" : "") },
    el("p", { class: "status", id: "saveState", role: "status", text: S.saving ? "保存しています…" : S.unsaved ? "保存していない変更があります" : (S.savedOnce ? "保存しました" : "") }),
    el("button", { type: "button", id: "saveBtn", class: "primary" + (S.saving ? " busy" : ""), "aria-busy": S.saving ? "true" : null, disabled: !S.unsaved || S.saving, onclick: () => saveNow({}) }, "保存する")));
  box.append(el("div", { class: "row foot-row" },
    el("button", { type: "button", class: "small", text: "新しく参加する", onclick: async () => { if (await settleUnsaved()) { S.joining = true; renderMine(); appear($("joinForm")); } } }),
    el("button", { type: "button", class: "small danger", text: "この入力を削除", onclick: () => onDeletePerson(p, "mStatus") })));
  S.marked = null;                                     // 印の動きは、付けた直後の1回だけ
  S.selSnap = nowSel;                                  // 次に描くときに、選ばれ方が変わったところだけを動かすため
  enhanceSelects($("mine"));                           // 「編集する人」などのプルダウンを、動きのあるメニューにする（フォーカスを戻す前に）
  if (focusId && $(focusId)) $(focusId).focus();
  // 右下の「複数選択モード ✕」を、下に貼り付く保存のバーの上に置くため、バーの高さを測っておく
  const sb = box.querySelector(".savebar");
  if (sb) document.documentElement.style.setProperty("--savebar-h", `${sb.offsetHeight}px`);
}

function setMark(iso, slot, mark) {          // 枠のメニューで選んだ印。○△✕ は「固定」（まとめて選択で変えない）、"clear" は印と固定を外す
  const p = me(); if (!p || !mark) return;
  const row = { ...(p.marks[iso] || {}) }, fx = { ...((p.fixed || {})[iso] || {}) };
  if (mark === "clear") { delete row[slot]; delete fx[slot]; } else { row[slot] = mark; fx[slot] = true; S.marked = new Map([[`${iso}-${slot}`, 0]]); }
  if (Object.keys(row).length) p.marks[iso] = row; else delete p.marks[iso];
  p.fixed = p.fixed || {};
  if (Object.keys(fx).length) p.fixed[iso] = fx; else delete p.fixed[iso];
  S.unsaved = true; renderEditor();
}
function toggleSet(set, v) { if (set.has(v)) set.delete(v); else set.add(v); }
/* まとめて選択の対象：選んだ日付 × 選んだ時間帯の枠（日付を何も選んでいなければ無し）。
   ただし、固定の枠（プルダウンで個別に選んだ枠など）と、インポートで予定があって ✕ になっている枠は変えない（利用者の指定）。
   複数選択モードで選んだ日だけは、固定の枠も上書きできる（利用者の指定） */
function protectedSlot(p, iso, slot) {
  return (isFixed(p, iso, slot) && !S.tapDates.has(iso)) || autoMark(p, iso, slot) === "x";
}
/* 祝日（作ったときに内閣府の一覧から読み込んだもの） */
const holName = (iso) => ((S.data && S.data.event.holidays) || {})[iso] || "";
const isHol = (iso) => !!holName(iso);
const dayClass = (iso, wd) => (isHol(iso) || wd === 0 ? " sun" : wd === 6 ? " sat" : "") + (isHol(iso) ? " hol" : "");   // 祝日は日曜と同じ色
/* 「候補日を足す」カレンダーでは、候補日の外の祝日も色を付ける */
const pickHolName = (iso) => holName(iso) || ((S.data && S.data.event.picker_holidays) || {})[iso] || "";
const pickDayClass = (iso, wd) => (pickHolName(iso) || wd === 0 ? " sun" : wd === 6 ? " sat" : "") + (pickHolName(iso) ? " hol" : "");
/* 曜日のボタンが選ぶ日：その曜日の候補日のうち、祝日でない日（利用者の指定 a） */
const datesOfWeekday = (i) => S.data.event.days.filter((x) => dateOf(x).getDay() === i && !isHol(x));
function toggleWeekday(i) {
  const ds = datesOfWeekday(i);
  if (ds.length && ds.every((x) => S.bulkDates.has(x))) ds.forEach((x) => { S.bulkDates.delete(x); S.tapDates.delete(x); });
  else ds.forEach((x) => S.bulkDates.add(x));
}
function setPickMode(on) { S.pickMode = on; renderEditor(); }
/* 入力のタブ（入力する・出力する）。出力に切り替えるときは、複数選択モードを終える（右下の「終える」ボタンが残らないように） */
function setRoughTab(id) { if (id === "export") S.pickMode = false; const changed = S.roughTab !== id; S.roughTab = id; renderEditor(); if (changed) appearSoon("roughPanel"); }
/* 複数選択モードで選んだ日（S.tapDates）。ここに ○△✕ をまとめて付けると、手で選んだ枠と同じ「固定」になる（利用者の指定） */
function tapPick(iso, on) {
  if (on) { S.bulkDates.add(iso); S.tapDates.add(iso); } else { S.bulkDates.delete(iso); S.tapDates.delete(iso); }
}
/* 複数選択モード：押した日を選ぶ・外し、そのまま PC はマウスのドラッグ、スマホは指のスワイプで、通った日をまとめて選ぶ・外す
   （マウスは左ボタンを押している間だけ。選ばれている日から始めると外す）。
   動かしている間は描き直さず、印だけを付け替えて、離したときに描き直す */
function startDrag(e, iso) {
  if (e.pointerType === "mouse" && e.button !== 0) return;
  e.preventDefault();
  const on = !S.bulkDates.has(iso), seen = new Set();
  const mark = (x) => {
    if (!x || seen.has(x)) return;
    seen.add(x); tapPick(x, on);
    const b = document.querySelector(`.daypick[data-iso="${x}"]`);
    if (b) {
      b.setAttribute("aria-pressed", String(on));
      // なぞっている間も、日の枠線をふわっと出す・消す。描いたことにしておき、離したときの描き直しで二度動かさない
      const c = b.closest(".cell");
      c.classList.remove("selin", "selout"); c.style.removeProperty("--j"); void c.offsetWidth;
      c.classList.toggle("daysel", on); c.classList.add(on ? "selin" : "selout");
      if (S.selSnap) { if (on) S.selSnap.days.add(x); else S.selSnap.days.delete(x); }
    }
  };
  mark(iso);
  const move = (ev) => { const t = document.elementFromPoint(ev.clientX, ev.clientY); mark(t && t.closest && t.closest(".daypick") && t.closest(".daypick").dataset.iso); };
  const up = () => {
    document.removeEventListener("pointermove", move); document.removeEventListener("pointerup", up); document.removeEventListener("pointercancel", up);
    renderEditor();
  };
  document.addEventListener("pointermove", move); document.addEventListener("pointerup", up); document.addEventListener("pointercancel", up);
}
function bulkTargets() {
  const p = me(), targets = [];
  let skipped = 0;
  if (!p) return { targets, skipped };
  for (const iso of S.data.event.days) {
    if (!S.bulkDates.has(iso)) continue;
    for (const slot of ["d", "n"]) {
      if (!S.bulkSlots.has(slot)) continue;
      if (protectedSlot(p, iso, slot)) skipped++; else targets.push([iso, slot]);
    }
  }
  return { targets, skipped };
}
function paintBulk(mark) {
  const p = me(); if (!p) return;
  p.fixed = p.fixed || {};
  S.marked = mark === "clear" ? null : new Map();      // 付けた枠の印を、順に少しずつずらして出す（--mark-stagger）
  for (const [iso, slot] of bulkTargets().targets) {
    if (S.marked) S.marked.set(`${iso}-${slot}`, S.marked.size);
    const row = { ...(p.marks[iso] || {}) };
    if (mark === "clear") delete row[slot]; else row[slot] = mark;
    if (Object.keys(row).length) p.marks[iso] = row; else delete p.marks[iso];
    // 複数選択モードで選んだ日に付けた ○△✕ は固定にする：あとの曜日などのまとめて選択や、予定からの自動の ○✕ で変わらない。
    // 複数選択モードで選んだ日を「消す」（自動に戻す）ときは、固定も外す
    if (S.tapDates.has(iso)) {
      const fx = { ...(p.fixed[iso] || {}) };
      if (mark === "clear") delete fx[slot]; else fx[slot] = true;
      if (Object.keys(fx).length) p.fixed[iso] = fx; else delete p.fixed[iso];
    }
  }
  S.unsaved = true; renderEditor();
}
/* 文字の入力では描き直さず、保存のバーだけを「保存していない変更があります」にする（入力中の欄を消さないため） */
function markUnsaved() {
  S.unsaved = true;
  const st = $("saveState"); if (st) st.textContent = "保存していない変更があります";
  const b = $("saveBtn"); if (b) b.disabled = S.saving;
  const bar = st && st.closest(".savebar"); if (bar) bar.classList.add("unsaved");
}
/* 保存していない変更があるときに、別の人へ切り替える前に聞く。続けてよければ true */
async function settleUnsaved() {
  if (!S.unsaved) return true;
  if (confirm("保存していない変更があります。保存しますか？（キャンセルで変更を捨てます）")) return saveNow({});
  S.unsaved = false; await load(false); return true;
}
/* 保存。まだ保存していない名前・メモ・入力のしかた・印も一緒に送る（「この時間を共有する」などのときも） */
async function saveNow(extra) {
  const p = me(); if (!p) return false;
  const changes = S.unsaved ? { name: p.name, memo: p.memo || "", mode: p.mode, marks: p.marks, fixed: p.fixed || {}, ...extra } : extra;
  if (!Object.keys(changes).length) return true;
  S.saving = true;
  const st = $("saveState"); if (st) st.textContent = "保存しています…";
  const b = $("saveBtn"); if (b) { b.disabled = true; b.classList.add("busy"); }
  try {
    const d = await api(`/m/api/event/${S.eid}/save`, { pid: p.id, key: S.keys.people[p.id], admin: S.keys.admin, changes });
    // 予定を1つ消したときだけ「元に戻す」を出す。ほかの予定の変更をしたら、戻す先が古くなるので消す
    if ("busy" in changes) S.undo = S.undoNext || null;
    S.undoNext = null;
    S.saving = false; S.unsaved = false; S.savedOnce = true; accept(d);
    return true;
  } catch (e) {
    S.saving = false; S.undoNext = null;
    // 理由は、画面の下に留まる保存のバーに出す（ページの上の知らせはスマホでは見えないため）
    const st2 = $("saveState");
    if (st2) { st2.textContent = `保存できませんでした（${e.message}）。` + (Object.keys(extra).length ? "もう一度押してください" : "もう一度「保存する」を押してください"); st2.classList.add("err"); }
    const b2 = $("saveBtn"); if (b2) { b2.disabled = false; b2.classList.remove("busy", "shake"); void b2.offsetWidth; b2.classList.add("shake"); }
    return false;
  }
}
window.addEventListener("beforeunload", (e) => { if (S.unsaved) { e.preventDefault(); e.returnValue = ""; } });

/* ---------- インポート：予定の読み込みと、共有中の予定 ---------- */
function detailPanel(p) {
  const box = el("div", { class: "detail" });
  const file = el("input", { type: "file", accept: ".ics,.json,.csv,.txt,text/calendar,application/json,text/csv,text/plain", class: "visually-hidden", id: "dFile" });
  file.addEventListener("change", async () => {
    const f = file.files && file.files[0]; if (!f) return;
    try { readEvents(await f.text(), f.name); } catch (e) { setStatus(`読み込めませんでした：${e.message}`, true, "dStatus"); }
    file.value = "";
  });
  const paste = el("textarea", { id: "dPaste", rows: 4, placeholder: "例：\n2026-12-04 19:00-20:30\n2026-12-05 終日\n（ICS の中身をそのまま貼っても読めます）" });
  paste.value = S.pasteText || "";
  paste.addEventListener("input", () => { S.pasteText = paste.value; });
  box.append(el("p", { class: "note lines", text: "Google カレンダーなどから書き出した .ics を選ぶか、予定を貼り付けてください。予定から時間の情報だけを抜き出して使います。\nほかの日程あわせで「エクスポート」したファイル・テキストも読めます。" }),   // 文言は利用者の指定
    el("div", { class: "row" }, el("label", { class: "btn", for: "dFile" }, "ファイルを選ぶ（.ics/.csv/.json/.txt）"), file),
    paste,
    el("div", { class: "row" }, el("button", { type: "button", text: "貼り付けた内容を読む", onclick: () => { try { if (paste.value.trim()) { readEvents(paste.value, ""); S.pasteText = ""; } } catch (e) { setStatus(`読み込めませんでした：${e.message}`, true, "dStatus"); } } }),
      el("button", { type: "button", class: "small", text: "書き方", onclick: () => { const h = $("dHelp"); h.hidden = !h.hidden; if (!h.hidden) appear(h); } })),
    el("div", { class: "help", id: "dHelp", hidden: true },
      el("p", { text: "ICS：Google カレンダーの「設定」→ 対象のカレンダー →「エクスポート」で書き出せます（繰り返しの予定にも対応）。" }),
      el("p", { text: "テキスト：1行に1件、「2026-12-04 19:00-20:30」か「2026-12-05 終日」。" }),
      el("p", { text: "CSV：「2026-12-04,19:00,20:30」か「2026-12-05,終日」。" }),
      el("p", { text: "終日の予定は、その日の昼も夜も ✕ になります。" }),
      el("p", { text: "あわせ暦のエクスポート：ほかの日程あわせの「カレンダー」の「出力する」タブで作ったテキスト（「2026-12-04 10:00-18:00 △」のように行の終わりに ○△✕）。✕ は予定、△ は重なる枠に △（固定）、○ は予定なしとして取り込みます。" })),
    el("p", { class: "status act-status", id: "dStatus", role: "status" }));   // 読み込み・予定を足すときの知らせ（ボタンの近くに出す）

  if (S.pending && S.pending.pid === p.id) {
    const pv = S.pending, list = el("ul", { class: "ivs" });
    const keys = Object.keys(pv.busy).sort();
    for (const iso of keys) list.append(el("li", {}, el("span", { class: "d", text: md(iso) }), el("span", { text: pv.busy[iso].map(([s, e]) => s === 0 && e === 1440 ? "終日" : `${fmtHM(s)}–${fmtHM(e)}`).join("、") })));
    box.append(el("div", { class: "preview" },
      el("p", { class: "cap", text: `読み込んだ予定（${pv.format}・${pv.count}件 → 期間内 ${keys.length}日）` }),
      keys.length ? list : el("p", { class: "note", text: "期間内の予定（✕）はありませんでした" }),
      pv.format === "あわせ暦のエクスポート" ? importNote(p, pv) : null,
      el("div", { class: "row" },
        el("button", { type: "button", class: "primary", text: p.busy_set ? "今の予定と置き換えて共有" : "この時間を共有する", onclick: () => shareImport(p, pv.busy, pv.tent) }),
        p.busy_set ? el("button", { type: "button", text: "今の予定に足して共有", onclick: () => { const b = unionBusy(p.busy, pv.busy); shareImport(p, b, pv.tent); } }) : null,
        el("button", { type: "button", class: "small", text: "やめる", onclick: () => { S.pending = null; renderEditor(); } }))));
  }

  // 共有中の予定
  const shared = el("div", { class: "shared" });
  const keys = Object.keys(p.busy).sort();
  shared.append(el("p", { class: "cap", text: p.busy_set ? `共有中の予定（${keys.length}日）` : "まだ予定を共有していません（共有するまで ○✕ は付きません）" }));
  // 予定を1つ消した直後は「元に戻す」を出す（確認の窓は、何件も消すときに煩わしいので出さない）
  if (S.undo && S.undo.pid === p.id) shared.append(el("div", { class: "row undo", role: "status" },
    el("span", { text: `${S.undo.text} を消しました` }),
    el("button", { type: "button", class: "small", text: "元に戻す", onclick: () => { const u = S.undo; S.undo = null; saveNow({ busy: u.busy, busy_days: keepBusyDays(p) }); } })));
  if (keys.length) {
    const ul = el("ul", { class: "ivs" });
    const span = (s, e) => (s === 0 && e === 1440 ? "終日" : `${fmtHM(s)}–${fmtHM(e)}`);
    // 消すボタン（✕）は日付の左に置く（利用者の指定）
    for (const iso of keys) p.busy[iso].forEach(([s, e], i) => ul.append(el("li", {},
      el("button", { type: "button", class: "small del", "aria-label": `${md(iso)} ${span(s, e)} の予定を消す`, text: "✕", onclick: () => {
        const b = JSON.parse(JSON.stringify(p.busy)); b[iso].splice(i, 1); if (!b[iso].length) delete b[iso];
        S.undoNext = { pid: p.id, busy: JSON.parse(JSON.stringify(p.busy)), text: `${md(iso)} ${span(s, e)}` };
        saveNow({ busy: b, busy_days: keepBusyDays(p) }); } }),
      el("span", { class: "d", text: md(iso) }),
      el("span", { text: s === 0 && e === 1440 ? "終日" : `${fmtHM(s)}–${fmtHM(e)}` }))));
    shared.append(ul);
  }
  // 手で足す
  const dSel = el("select", { "aria-label": "日付" }, ...busyDays().map((iso) => el("option", { value: iso, text: md(iso) })));
  const sIn = el("input", { type: "time", value: "19:00", step: 900, "aria-label": "開始" }), eIn = el("input", { type: "time", value: "21:00", step: 900, "aria-label": "終了" });
  const allDay = el("input", { type: "checkbox", id: "dAllDay" });
  shared.append(el("div", { class: "row add-row" }, dSel, sIn, el("span", { text: "〜" }), eIn,
    el("label", { class: "chk" }, allDay, "終日"),
    el("button", { type: "button", class: "small", text: "予定を足す", onclick: () => {
      const toMin = (v) => { const [h, m] = v.split(":").map(Number); return h * 60 + m; };
      let iv;
      if (allDay.checked) iv = [0, 1440];
      else { const s = toMin(sIn.value || "0:0"); let e = toMin(eIn.value || "0:0"); if (e === 0) e = 1440; if (!(e > s)) { setStatus("終了は開始より後にしてください（日をまたぐ予定は2つに分けてください）", true, "dStatus"); return; } iv = [s, e]; }
      saveNow({ busy: unionBusy(p.busy, { [dSel.value]: [iv] }), busy_days: keepBusyDays(p) });
    } })));
  if (p.busy_set) shared.append(el("div", { class: "row" }, el("button", { type: "button", class: "small danger", text: "共有中の予定をすべて消す", onclick: () => { if (confirm("共有中の予定をすべて消します（すべて ○ になります）")) saveNow({ busy: {}, busy_days: keepBusyDays(p) }); } })));
  box.append(shared);
  return box;
}
/* あわせ暦のエクスポートを読んだときの案内：△ を付ける枠の数と、未入力だった枠が ○ になること */
function importNote(p, pv) {
  // 案内は箇条書きで示す（利用者の指定）
  const n = applyTentative(p, pv.busy, pv.tent).n;
  const items = [
    `✕（予定）：${Object.keys(pv.busy).length}日（上の一覧）`,
    `△ を付ける枠：${n}（固定）`,
    "予定（✕）と重なる枠は、△ ではなく ✕ になります",
  ];
  if (pv.missing) items.push(`書き出した内容に無い（未入力だった）枠：${pv.missing}（予定が無いので ○ になります）`,
    "行けるか分からない枠は、共有したあとにメニューで △ や ✕ を選んでください");
  return el("ul", { class: "note spec" }, ...items.map((t) => el("li", { text: t })));
}
function readEvents(text, name) {
  const { events, format } = detectAndParse(text, name);
  const days = busyDays(), of = (m) => events.filter((e) => (e.mark || "x") === m);
  const pv = { pid: S.current, busy: busyFromEvents(of("x"), days), format, count: events.length, tent: {}, missing: 0 };
  // あわせ暦のエクスポート：△ の時間と、書き出した内容に無かった（未入力だった）枠の数も持つ
  if (format === "あわせ暦のエクスポート") {
    pv.tent = busyFromEvents(of("t"), days);
    const all = busyFromEvents(events, days);
    for (const iso of S.data.event.days) for (const slot of ["d", "n"]) if (busyMark(all[iso], slot, all[nextIso(iso)]) === "o") pv.missing++;
  }
  S.pending = pv;
  renderEditor();
}
/* インポートで共有するとき：△ の時間に重なる枠に △ を付けて固定する（利用者の指定）。予定（✕）と重なる枠は ✕ のまま */
function applyTentative(p, busy, tent) {
  const marks = JSON.parse(JSON.stringify(p.marks || {})), fixed = JSON.parse(JSON.stringify(p.fixed || {}));
  let n = 0;
  for (const iso of S.data.event.days) for (const slot of ["d", "n"]) {
    if (busyMark(tent[iso], slot, tent[nextIso(iso)]) !== "x") continue;            // △ の時間と重ならない
    if (busyMark(busy[iso], slot, busy[nextIso(iso)]) === "x") continue;            // 予定と重なる（✕ が優先）
    (marks[iso] = marks[iso] || {})[slot] = "t"; (fixed[iso] = fixed[iso] || {})[slot] = true; n++;
  }
  return { marks, fixed, n };
}
function shareImport(p, busy, tent) {
  S.pending = null;
  const t = applyTentative(p, busy, tent);
  if (t.n) { p.marks = t.marks; p.fixed = t.fixed; S.unsaved = true; }   // 印も一緒に送る（saveNow はまだ保存していない変更をまとめて送る）
  saveNow({ busy, busy_days: S.data.event.days.slice() });   // 読み込んだ予定は、今の候補日全部の分
}

/* ---------- 入力の書き出し（ほかの日程あわせの「インポート」で読める形） ---------- */
const EXPORT_HEAD = "# あわせ暦のエクスポート";
const EXPORT_HEAD_OLD = "# あわせ暦の大雑把入力";   // 名前を変える前に書き出したファイルも読めるように
const EXPORT_SPEC = [
  "1枠1行のテキストです（例：2026-12-01 10:00-18:00 △）",
  "ほかの日程あわせの「インポート」で、このファイルを選ぶか貼り付けると、同じ ○△✕ を使えます",
  "日付と時刻で書くので、昼・夜の時間帯がちがう日程あわせでも、時刻の重なりで合わせます",
  "インポートでは、✕＝予定あり、△＝重なる枠に △（固定）、○＝空きとして取り込みます",
  "未入力の枠は書き出しません（インポートすると ○ になります）",
  "書き出しはこのブラウザの中だけで行い、サーバーには送りません",
];
function exportText(p) {
  const hm = (m) => fmtHM(m % 1440), lines = [];
  for (const iso of [...S.data.event.days].sort()) for (const slot of ["d", "n"]) {
    const m = (p.marks[iso] || {})[slot]; if (!m) continue;
    let [s, e] = SLOT_RANGE[slot], day = iso;
    if (s >= 1440) { day = nextIso(iso); s -= 1440; e -= 1440; }   // 夜が 24時を過ぎてから始まるときは、翌日の日付で書く
    lines.push(`${day} ${hm(s)}-${hm(e)} ${MARK_TEXT[m]}`);
  }
  const one = (t) => String(t || "").replace(/\s+/g, " ").trim();
  return { count: lines.length, text: [
    `${EXPORT_HEAD}（${one(S.data.event.title)}／${one(p.name)}）`,
    ...EXPORT_SPEC.map((t) => `# ・${t}`),
    ...lines, ""].join("\n") };
}
function exportPanel(p) {
  const { text, count } = exportText(p);
  const save = el("button", { type: "button", class: "small", disabled: !count, text: "ファイルに保存（.txt）", onclick: () => {
    const url = URL.createObjectURL(new Blob([text], { type: "text/plain;charset=utf-8" }));
    const a = el("a", { href: url, download: `awasegoyomi-${S.eid}-${p.id}.txt` });   // 名前は英数字だけ（日本語の名前は、ブラウザによって「download」に置き換わることがある。タイトルと名前はファイルの1行目にある）
    document.body.append(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(url), 1000);
  } });
  const copy = el("button", { type: "button", class: "small", disabled: !count, text: "コピー", onclick: (e) => copyText(text, e.currentTarget, "コピーしました") });
  return el("div", { class: "export" },
    el("p", { class: "cap", text: "入力内容を出力" }),
    // 書き出しの仕様は箇条書きで示す（利用者の指定）。ファイルの冒頭にも同じ項目を書く
    count ? el("ul", { class: "note spec" }, el("li", { text: `今の ○△✕（${count}枠）を書き出します` }), ...EXPORT_SPEC.map((t) => el("li", { text: t })))
      : el("p", { class: "note", text: "まだ ○△✕ がありません。印を付けると、ほかの日程あわせの「インポート」で使える形で書き出せます。" }),
    el("div", { class: "row" }, save, copy));
}

async function copyText(text, btn, msg) {
  const old = btn.textContent;
  try { await navigator.clipboard.writeText(text); btn.textContent = msg; }
  catch (e) { prompt("コピーしてください", text); }
  setTimeout(() => { btn.textContent = old; }, 1800);
}

/* =================================================================
   動きの調整（デバッグ用）
   ・MOTION_PARAMS：動きごとに、変えられる値を全部並べたもの。既定値（def）は app.css の :root と MOTION と同じ
   ・URL の末尾に ?tune：どのページにも右下に調整パネルを出す（このタブの間は、ページを移っても出したまま。?tune=0 で消す）
   ・?screen=…：見たい画面（保存中・読み込み中など）で止める（DEBUG_SCREENS）
   ・/lab（prototype/dev_server.py）：パーツごとに、変える前と後を並べて再生する実験室。値はこのパネルと共通
   ================================================================= */
const EASES = ["ease", "ease-out", "ease-in-out", "ease-in", "linear", "cubic-bezier(.22, 1, .36, 1)", "cubic-bezier(.3, .7, .4, 1)", "cubic-bezier(.34, 1.56, .64, 1)", "steps(4, end)"];
const TINTS = ["var(--heat1)", "var(--heat2)", "var(--heat3)", "var(--paper)", "var(--sheet)", "transparent"];
const INKS = ["var(--heat-ink1)", "var(--heat-ink2)", "var(--heat-ink3)", "var(--ink)", "var(--ink-soft)", "var(--ai)"];
const PEAKS = ["var(--heat2)", "var(--heat3)", "var(--heat4)", "var(--heat5)", "var(--ai)", "var(--accent)"];
const MR = (k, label, min, max, step, unit, def) => ({ k, label, min, max, step, unit, def });
const MC = (k, label, opts, def) => ({ k, label, opts, def });
const MOTION_PARAMS = [
  { id: "hover", title: "カーソルを合わせる・押す（日のマス・入力の枠・まとめて選択のボタン）", params: [
    MR("--hover-scale", "大きさ（1 より小さいと縮む）", .85, 1.15, .005, "", .97), MR("--hover-dur", "時間", 0, 600, 10, "ms", 160), MC("--hover-ease", "イージング", EASES, "ease"),
    MC("--hover-tint", "淡い色", TINTS, "var(--heat1)"), MC("--hover-tint-ink", "淡い色の文字", INKS, "var(--heat-ink3)"), MC("--hover-edge", "淡い色の枠", [...TINTS, "var(--ai)"], "var(--heat3)"),
    MR("--press-scale", "押したときの縮み", .8, 1, .005, "", .94)] },
  { id: "pop", title: "確定（淡い色 → 濃い色）", params: [
    MR("--pop-scale", "始まりの大きさ", .9, 1.3, .005, "", 1.04), MR("--pop-dur", "時間", 0, 1500, 20, "ms", 360), MC("--pop-ease", "イージング", EASES, "linear"),
    MC("--pop-from", "始まりの色", TINTS, "var(--heat1)"), MR("--stagger", "1日ずつの遅れ", 0, 120, 2, "ms", 50), MR("popCap", "遅れの上限", 0, 120, 1, "日", 60)] },
  { id: "pulse", title: "範囲の1日目の輪", params: [
    MR("--pulse-scale", "広がり", 1, 1.3, .005, "", 1.05), MR("--pulse-dur", "一回の時間", .3, 4, .1, "s", 1.6), MR("--pulse-opacity", "濃さ", 0, 1, .05, "", .45),
    MR("--pulse-width", "線の太さ", .5, 4, .5, "px", 1.5), MR("--pulse-inset", "マスとの間", 0, 10, 1, "px", 3)] },
  { id: "drag", title: "なぞって選ぶ（スマホ）", params: [
    MR("longPress", "長押しの長さ", 100, 1000, 10, "ms", 350), MR("dragSlop", "スクロールとみなす動き", 2, 30, 1, "px", 8)] },
  { id: "loader", title: "ロード画面の1週間のマス", params: [
    MR("--ld-cycle", "一巡の時間", .6, 6, .1, "s", 1.8), MR("--ld-step", "1マスずつの遅れ", 0, .6, .01, "s", .21), MR("--ld-lift", "膨らみ", 1, 1.4, .01, "", 1.19),
    MR("--ld-size", "マスの大きさ", 6, 24, 1, "px", 12), MR("--ld-gap", "マスの間", 0, 12, 1, "px", 6), MR("--ld-radius", "角の丸み", 0, 12, 1, "px", 3),
    MC("--ld-ease", "イージング", EASES, "ease-in-out"), MC("--ld-base", "地の色", TINTS, "var(--heat1)"), MC("--ld-peak", "灯る色", PEAKS, "var(--heat3)")] },
  { id: "veil", title: "保存中の幕", params: [
    MR("--veil-dur", "出る・消える時間", 0, 1000, 10, "ms", 390), MR("--veil-blur", "ぼかし", 0, 10, .5, "px", 2), MR("--veil-alpha", "幕の濃さ", 0, 100, 1, "%", 78),
    MR("--veil-rise", "中身の浮き上がり", -20, 20, 1, "px", 0), MR("delay", "出るまでの待ち", 0, 1000, 10, "ms", 140), MR("min", "最低表示", 0, 3000, 50, "ms", 600),
    MR("slowAfter", "「時間がかかっています」まで", 1000, 10000, 250, "ms", 4000)] },
  { id: "spin", title: "ボタンの中の回転（入力の「保存する」）", params: [
    MR("--spin-dur", "一回転の時間", .3, 3, .05, "s", .9), MR("--spin-size", "大きさ", 8, 28, 1, "px", 16), MR("--spin-width", "線の太さ", 1, 5, .5, "px", 2)] },
  { id: "shake", title: "失敗したときのボタンの揺れ", params: [
    MR("--shake", "揺れ幅", 0, 12, .5, "px", 3), MR("--shake-dur", "時間", .1, 1.2, .02, "s", .36)] },
  { id: "skel", title: "読み込み中の仮の形", params: [
    MR("--sk-dur", "光が流れる時間", .5, 5, .1, "s", 3.4), MR("--sk-light", "光の淡さ", 0, 100, 1, "%", 65), MR("--sk-step", "1マスずつの遅れ", 0, 80, 1, "ms", 0)] },
  { id: "fade", title: "ページが出るときのフェード", params: [
    MR("--fade-dur", "時間", 0, 1.5, .05, "s", .4), MR("--fade-y", "浮き上がり", 0, 20, 1, "px", 2)] },
  /* ここからはカレンダーの見た目（app.css の「カレンダーの見た目」の :root） */
  { id: "appear", title: "画面が変わるときにふわっと出る", params: [
    MR("--appear-dur", "時間", 0, 1000, 10, "ms", 640), MC("--appear-ease", "イージング", EASES, "ease"),
    MR("--appear-y", "下からのずれ", -20, 30, 1, "px", 17), MR("--slide-x", "月を移るときの横のずれ", 0, 60, 1, "px", 18), MR("--appear-scale", "始まりの大きさ", .9, 1.05, .005, "", .99), MR("--appear-blur", "始まりのぼかし", 0, 10, .5, "px", 0)] },
  { id: "page", title: "ページが移り変わるとき", params: [
    MR("--page-dur", "時間", 0, 1200, 10, "ms", 360), MC("--page-ease", "イージング", EASES, "ease"), MR("--page-y", "下からのずれ", -20, 40, 1, "px", 8),
    MR("--page-out", "前のページが消える速さ（時間に対する割合）", .2, 1, .05, "", .6)] },
  { id: "mark", title: "○△✕ を付けたとき", params: [
    MR("--mark-dur", "時間", 0, 800, 10, "ms", 350), MC("--mark-ease", "イージング", EASES, "linear"),
    MR("--mark-from", "始まりの大きさ", .2, 1.8, .05, "", .85), MR("--mark-stagger", "まとめて付けたときの枠ごとの遅れ", 0, 40, 1, "ms", 8)] },
  { id: "pick", title: "まとめて選択で枠が選ばれる", params: [
    MR("--pick-dur", "時間", 0, 800, 10, "ms", 280), MC("--pick-ease", "イージング", EASES, "ease-out"),
    MR("--pick-stagger", "枠ごとの遅れ", 0, 40, 1, "ms", 6)] },
  { id: "menu", title: "印のメニューが開く", params: [
    MR("--menu-dur", "時間", 0, 600, 10, "ms", 180), MC("--menu-ease", "イージング", EASES, "cubic-bezier(.22, 1, .36, 1)"),
    MR("--menu-scale", "始まりの大きさ", .5, 1, .01, "", .85), MR("--menu-y", "ずれ", -16, 16, 1, "px", -4),
    MR("--menu-stagger", "印ごとの遅れ", 0, 120, 5, "ms", 25), MR("--menu-item", "印の大きさ", 32, 56, 1, "px", 37)] },
  { id: "cal-common", title: "カレンダー：共通", params: [
    MR("--cal-gap", "マスの間", 0, 12, .5, "px", 3), MR("--wd-size", "曜日の文字", 8, 18, .5, "px", 12), MR("--mh-size", "月の文字", 12, 36, 1, "px", 22),
    MR("--months-gap", "月と月の間", 0, 48, 1, "px", 18)] },
  { id: "cal-all", title: "カレンダー：みんなのカレンダー", params: [
    MR("--cell-h", "マスの高さ（スマホ）", 30, 140, 1, "px", 62), MR("--cell-h-wide", "マスの高さ（広い画面）", 30, 160, 1, "px", 74),
    MR("--cell-pad", "マスの内側の余白", 0, 10, .5, "px", 2), MR("--cell-line", "マスの線", 0, 4, .5, "px", 0), MR("--cell-radius", "マスの角", 0, 20, 1, "px", 4),
    MR("--dn-size", "日付の文字", 8, 20, .5, "px", 11), MR("--half-h", "昼・夜の帯の高さ", 6, 48, 1, "px", 18), MR("--half-radius", "昼・夜の帯の角", 0, 12, .5, "px", 3.5),
    MR("--half-size", "帯の文字（スマホ）", 8, 18, .5, "px", 10), MR("--half-size-wide", "帯の文字（広い画面）", 8, 20, .5, "px", 12.5)] },
  { id: "cal-pick", title: "カレンダー：日を選ぶ（作る・候補日を足す）", params: [
    MR("--pday-h", "マスの高さ", 24, 80, 1, "px", 44), MR("--pday-size", "日付の文字", 10, 24, .5, "px", 14), MR("--pday-radius", "マスの角", 0, 24, 1, "px", 6),
    MR("--picker-max", "カレンダーの幅（最大）", 260, 720, 10, "px", 420), MR("--pm-size", "年月の文字", 12, 30, 1, "px", 18), MR("--today-dot", "今日の点", 0, 10, .5, "px", 4)] },
  { id: "cal-mine", title: "カレンダー：あなたの入力", params: [
    MR("--paint-h", "昼・夜の枠の高さ（スマホ）", 14, 64, 1, "px", 24), MR("--paint-h-wide", "昼・夜の枠の高さ（広い画面）", 18, 80, 1, "px", 44),
    MR("--paint-radius", "枠の角", 0, 14, .5, "px", 3), MR("--paint-mark", "○△✕ の文字", 10, 28, .5, "px", 16.5), MR("--paint-label", "「昼」「夜」の文字", 7, 16, .5, "px", 8.5),
    MR("--mine-line", "日の線", 0, 5, .5, "px", 0)] },
];
const TUNE_KEY = "awasegoyomi:tune";
const allParams = () => MOTION_PARAMS.flatMap((g) => g.params);
/* 値を当てる。CSS の値は target（:root か、実験室の「前」「後」の枠）に、JS の値は MOTION に */
function applyMotionValue(target, p, v) {
  if (p.k.startsWith("--")) target.style.setProperty(p.k, p.opts ? String(v) : `${v}${p.unit}`);
  else if (target === document.documentElement) MOTION[p.k] = +v;
}
function applyMotionSet(target, values) { for (const p of allParams()) applyMotionValue(target, p, values[p.k] ?? p.def); }
function applyStoredMotion(target) { applyMotionSet(target, store.get(TUNE_KEY, {})); }
function motionCss(values) {
  const css = allParams().filter((p) => p.k.startsWith("--")).map((p) => `  ${p.k}: ${p.opts ? (values[p.k] ?? p.def) : `${values[p.k] ?? p.def}${p.unit}`};`);
  const js = allParams().filter((p) => !p.k.startsWith("--")).map((p) => `${p.k}: ${values[p.k] ?? p.def}`);
  return `/* app.css の :root */\n:root {\n${css.join("\n")}\n}\n/* app.js の MOTION */\nconst MOTION = { ${js.join(", ")} };`;
}
function tuneOn() {
  try {
    const q = new URLSearchParams(location.search);
    if (q.has("tune")) { if (q.get("tune") === "0") sessionStorage.removeItem("awasegoyomi:tune-on"); else sessionStorage.setItem("awasegoyomi:tune-on", "1"); }
    return sessionStorage.getItem("awasegoyomi:tune-on") === "1";
  } catch (e) { return new URLSearchParams(location.search).has("tune"); }
}

/* ---------- 見たい画面へ（?screen=…） ---------- */
const DEBUG_SCREEN = (() => { try { return new URLSearchParams(location.search).get("screen") || ""; } catch (e) { return ""; } })();
const DEBUG_SCREENS = [
  ["", "作るページ", false], ["create-saving", "作るページ：作っている途中（幕）", false],
  ["loading", "調整のページ：読み込み中（仮の形）", true], ["event", "調整のページ", true],
  ["edit", "候補日を直す", true], ["edit-range", "候補日を直す：範囲の1日目を選んだところ（輪）", true],
  ["edit-saving", "候補日を直す：保存中（幕）", true], ["edit-error", "候補日を直す：保存の失敗（揺れ）", true],
  ["join", "参加する", true], ["joining", "参加する：参加している途中（幕）", true],
  ["editor", "あなたの入力", true], ["editor-saving", "あなたの入力：保存中（ボタンの回転）", true],
  ["people-deleting", "参加者：削除している途中（幕）", true], ["removing", "日程あわせの削除（画面ぜんぶの幕）", true],
  ["output", "候補をテキストで出力", true],
];
const demoEventId = () => store.get("awasegoyomi:lab-demo", null);
function screenUrl(id, eid) {
  const ev = DEBUG_SCREENS.find((x) => x[0] === id);
  const q = id && id !== "event" ? `?screen=${encodeURIComponent(id)}` : "";
  return ev && ev[2] ? (eid ? `/m/${encodeURIComponent(eid)}${q}` : null) : `/m${q}`;
}
/* 幕を出したまま止める（終わらない通信のまね） */
function holdLoading(opt) { withLoading({ ...opt, delay: 0 }, () => new Promise(() => {})).catch(() => {}); }
function applyDebugScreen() {
  const sc = DEBUG_SCREEN; if (!sc || sc === "event") return;
  const show = (id) => { const b = $(id); if (b) b.scrollIntoView({ block: "start" }); };
  const openEdit = () => { $("editBox").open = true; show("editBox"); };
  const pickSomeone = () => {
    const p = S.data.people.find((x) => S.keys.people[x.id]) || S.data.people[0];
    if (!p) { setStatus("デバッグ：参加者がいません。実験室の「デモを用意」で作るか、参加してから開いてください", true, "mStatus"); return false; }
    S.current = p.id; S.joining = false; renderMine(); renderPeople(); return true;
  };
  switch (sc) {
    case "edit": openEdit(); break;
    case "edit-range": {
      openEdit();
      const c = $("eCal").querySelector(".pday[data-iso]:not(.on):not(:disabled)");
      if (c) { E.anchor = c.dataset.iso; E.hint = `${md(c.dataset.iso)} から。終わりの日をタップしてください（同じ日をもう一度で1日だけ。Esc でやめる）`; renderEdit(); }
      break;
    }
    case "edit-saving": openEdit(); holdLoading({ box: $("editBox"), btn: $("eSave"), msg: "保存しています…" }); break;
    case "edit-error": openEdit(); setStatus("デバッグ：通信がうまくいきませんでした（500）", true, "eStatus"); $("eSave").classList.add("shake"); break;
    case "join": S.joining = true; renderMine(); show("mine"); break;
    case "joining": S.joining = true; renderMine(); show("mine"); holdLoading({ box: $("mine"), btn: $("joinForm").querySelector("button.primary"), msg: "参加しています…" }); break;
    case "editor": if (pickSomeone()) show("mine"); break;
    case "editor-saving": if (pickSomeone()) { S.unsaved = true; S.saving = true; renderEditor(); show("mine"); } break;
    case "people-deleting": show("peopleBox"); holdLoading({ box: $("peopleBox"), msg: "削除しています…" }); break;
    case "removing": holdLoading({ box: "full", msg: "削除しています…" }); break;
    case "output": $("outOpen").click(); break;
  }
}

/* ---------- 調整パネル ---------- */
function initTune() {
  const saved = store.get(TUNE_KEY, {}), root = document.documentElement;
  const panel = el("aside", { class: "tune", "aria-label": "動きと見た目の調整" });
  const dump = el("pre"), rows = [];
  const save = () => { store.set(TUNE_KEY, saved); dump.textContent = motionCss(saved); for (const r of rows) r.mark(); };
  const toggle = el("button", { type: "button", text: "－", onclick: () => { panel.classList.toggle("min"); toggle.textContent = panel.classList.contains("min") ? "＋" : "－"; } });
  panel.append(el("div", { class: "tune-h" }, el("span", { text: "動きと見た目の調整" }), toggle));
  // 見たい画面へ
  const eid = S.eid || demoEventId();
  const sel = el("select", { "aria-label": "見たい画面", onchange: () => { const u = screenUrl(sel.value, eid); if (u) location.href = u; } },
    el("option", { value: "-", text: "画面を選んで移る…" }),
    ...DEBUG_SCREENS.map(([id, label, needEv]) => el("option", { value: id, disabled: needEv && !eid, selected: false, text: label + (needEv && !eid ? "（日程あわせが必要）" : "") })));
  sel.value = "-";
  panel.append(sel, el("div", { class: "row" },
    el("a", { class: "btn", href: "/lab", style: { "font-size": "12px", padding: "3px 8px", "min-height": "0", background: "#2a2e35", color: "inherit", "border-color": "#3a3f47" } }, "実験室（前後を比べる）"),
    el("button", { type: "button", text: "パネルを消す", onclick: () => { location.href = location.pathname + "?tune=0"; } })));
  for (const g of MOTION_PARAMS) {
    const det = el("details", {}, el("summary", { text: g.title }));
    for (const p of g.params) {
      const val = saved[p.k] ?? p.def;
      let input; const out = el("output");
      if (p.opts) {
        input = el("select", {}, ...p.opts.map((o) => el("option", { value: o, text: o.replace(/^var\(--(.+)\)$/, "$1") })));
        input.value = val;
      } else { input = el("input", { type: "range", min: p.min, max: p.max, step: p.step }); input.value = val; out.value = `${val}${p.unit}`; }
      const label = el("label", {}, el("span", { text: p.label }), input, out);
      const mark = () => label.classList.toggle("chg", String(saved[p.k] ?? p.def) !== String(p.def));
      input.addEventListener("input", () => {
        const v = p.opts ? input.value : +input.value;
        if (!p.opts) out.value = `${v}${p.unit}`;
        if (String(v) === String(p.def)) delete saved[p.k]; else saved[p.k] = v;
        applyMotionValue(root, p, v); save();
      });
      rows.push({ p, input, out, mark });
      det.append(label);
    }
    if (g.id === "veil") det.append(el("div", { class: "row" }, el("button", { type: "button", text: "幕を3秒出す", onclick: () => {
      const box = document.querySelector("#editBox[open]") || (!$("create").hidden && $("createForm")) || $("mine");
      withLoading({ box: box && box.offsetParent ? box : "full", msg: "保存しています…" }, () => sleep(3000));
    } })));
    panel.append(det);
  }
  panel.append(el("div", { class: "row" },
    el("button", { type: "button", text: "すべて既定に戻す", onclick: () => {
      for (const k of Object.keys(saved)) delete saved[k];
      for (const r of rows) { r.input.value = r.p.def; if (!r.p.opts) r.out.value = `${r.p.def}${r.p.unit}`; applyMotionValue(root, r.p, r.p.def); }
      save();
    } }),
    el("button", { type: "button", text: "CSS をコピー", onclick: (e) => copyText(dump.textContent, e.currentTarget, "コピーしました") })),
    dump);
  document.body.append(panel);
  save();
}

// 実験室（/lab）は、この中の部品（MOTION_PARAMS・withLoading など）だけを使うので、ページは動かさない
if (typeof document !== "undefined" && document.body && !document.body.dataset.lab) {
  if (tuneOn()) applyStoredMotion(document.documentElement);
  // ページの移り変わり：使えるブラウザは CSS の @view-transition で前のページから入れ替わる。使えないブラウザは、読み込んだときにふわっと出す
  if (!("onpagereveal" in window)) {
    const w = document.querySelector(".wrap");
    if (w) { w.classList.add("page-in"); w.addEventListener("animationend", (e) => { if (e.target === w) w.classList.remove("page-in"); }); }   // 終わったら外す（中の position: fixed のため）
  }
  if (S.eid) initEvent(); else initCreate();
  // ページの中のプルダウンは、すべて動きのあるメニューにする（あとから描いたものも）
  const wrap = document.querySelector(".wrap");
  if (wrap) { enhanceSelects(wrap); new MutationObserver(() => enhanceSelects(wrap)).observe(wrap, { childList: true, subtree: true }); }
  if (tuneOn()) initTune();
}
