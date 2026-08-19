/* Novel2Drama 前端逻辑：API 自动适配 + 四阶段生成 + 剧本评分 */
"use strict";

/* ========== 1. 服务商预设与自动适配 ========== */
const PROVIDERS = {
  auto:     { name: "自动识别（按 Key 特征）", url: "", model: "" },
  deepseek: { name: "DeepSeek",               url: "https://api.deepseek.com/v1",            model: "deepseek-chat" },
  moonshot: { name: "Kimi (Moonshot)",        url: "https://api.moonshot.cn/v1",            model: "moonshot-v1-8k" },
  qwen:     { name: "通义千问",                url: "https://dashscope.aliyuncs.com/compatible-mode/v1", model: "qwen-plus" },
  zhipu:    { name: "智谱 GLM",               url: "https://open.bigmodel.cn/api/paas/v4",   model: "glm-4-flash" },
  openai:   { name: "OpenAI",                 url: "https://api.openai.com/v1",             model: "gpt-4o-mini" },
  minimax:  { name: "MiniMax",                url: "https://api.minimaxi.com/v1",           model: "MiniMax-Text-01" },
  volces:   { name: "豆包 (火山方舟)",         url: "https://ark.cn-beijing.volces.com/api/v3", model: "" },
  custom:   { name: "自定义",                  url: "", model: "" },
};

// 根据 API Key 特征自动推断服务商（无法可靠区分时返回 null）
function detectProvider(key) {
  key = (key || "").trim();
  if (!key) return null;
  if (key.startsWith("sk-")) {
    // sk- 前缀：DeepSeek / Kimi / 通义 / OpenAI 共用，默认 DeepSeek
    return "deepseek";
  }
  if (key.startsWith("eyJ")) {
    // JWT 格式：MiniMax API Key
    return "minimax";
  }
  // 智谱/豆包等无 sk- 前缀的长随机串，无法可靠区分
  return null;
}

function providerListHtml() {
  return Object.entries(PROVIDERS).map(([k, v]) =>
    `<option value="${k}">${v.name}${k !== "auto" && k !== "custom" ? " · " + v.model : ""}</option>`
  ).join("");
}

/* ========== 2. 状态 ========== */
const S = {
  files: [],            // 解析后的文件 [{name, text, chapters, order, char_count}]
  currentKey: null,     // 当前选中来源的 key（文本=text / 文件=文件名）
  results: {},          // key -> {stage1, stage2, stage3, stage4, score}；stage2/3/4 为 [{no, content}, ...]（多集）或字符串（旧单集）
  tasks: {},            // key -> 断点任务状态 {stage1:{state}, stage2:{episodes:{no:done|failed}}, ...}
  stage: "1",
  episode: 1,           // 当前激活集号
  expanded: {},         // 折叠列表：集号 -> 是否展开
  editing: false,
};

/* ---- 断点任务状态工具 ---- */
// 读取某来源某阶段未完成的集号（stage2 专用）；无任务记录时返回 null（=全部生成）
function getPendingEpisodes(k, stage) {
  const t = (S.tasks[k] || {})["stage" + stage];
  if (!t || !t.episodes) return null;
  const eps = t.episodes;
  const pending = Object.keys(eps).map(Number)
    .filter(no => eps[no] !== "done")
    .sort((a, b) => a - b);
  return pending.length ? pending : [];
}
// 标记某集完成/失败
function markEpisode(k, stage, no, state) {
  const key = "stage" + stage;
  if (!S.tasks[k]) S.tasks[k] = {};
  if (!S.tasks[k][key]) S.tasks[k][key] = {};
  if (!S.tasks[k][key].episodes) S.tasks[k][key].episodes = {};
  S.tasks[k][key].episodes[no] = state;
}
// 标记某阶段整体完成（阶段1/3/4 单块结果）
function markStage(k, stage, state) {
  const key = "stage" + stage;
  if (!S.tasks[k]) S.tasks[k] = {};
  S.tasks[k][key] = { state: state || "done" };
}
// 根据任务状态生成阶段2请求的 episode_select（只请求未完成集）
function pendingSelectExpr(k, total) {
  const pending = getPendingEpisodes(k, 2);
  if (pending === null) return null;                 // 无记录：交给用户输入的 select
  if (pending.length === 0) return "0";              // 全部完成：不生成任何集（0 表示空）
  return pending.join(",");
}

const STAGE_META = {
  "1":     { title: "阶段 1 · 小说拆解",   btn: "生成拆解",     next: "2" },
  "2":     { title: "阶段 2 · 剧本",       btn: "生成剧本",     next: "3" },
  "3":     { title: "阶段 3 · 分镜表",     btn: "生成分镜",     next: "4" },
  "4":     { title: "阶段 4 · 提示词",     btn: "生成提示词",   next: null },
  "score": { title: "剧本评分报告",        btn: "评分剧本",     next: null },
};

/* ========== 3. DOM 快捷引用 ========== */
const $ = (id) => document.getElementById(id);
const outputEl = () => $("output");
const toastEl = () => $("toast");

function toast(msg, isErr) {
  let t = $("toast");
  if (!t) { t = document.createElement("div"); t.id = "toast"; t.className = "toast"; document.body.appendChild(t); }
  t.className = "toast" + (isErr ? " err" : "");
  t.textContent = msg;
  clearTimeout(t._timer);
  t._timer = setTimeout(() => { t.style.opacity = "0"; setTimeout(() => t.remove(), 300); }, 2600);
  t.style.opacity = "1";
}

/* ========== 4. 轻量 Markdown 渲染（零依赖） ========== */
function esc(s) {
  return s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}
function inline(s) {
  return s
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
    .replace(/`([^`]+)`/g, "<code>$1</code>");
}
function renderMarkdown(src) {
  if (!src) return '<div class="empty">暂无内容</div>';
  const lines = src.replace(/\r\n/g, "\n").split("\n");
  let html = "", i = 0, inCode = false, inTable = false;
  const flushTable = () => { if (inTable) { html += "</table>"; inTable = false; } };
  while (i < lines.length) {
    const line = lines[i];
    if (line.trim().startsWith("```")) {
      flushTable();
      if (!inCode) { inCode = true; html += "<pre><code>"; }
      else { inCode = false; html += "</code></pre>"; }
      i++; continue;
    }
    if (inCode) { html += esc(line) + "\n"; i++; continue; }
    const t = line.trim();
    if (!t) { flushTable(); i++; continue; }
    const hm = t.match(/^(#{1,3})\s+(.*)/);
    if (hm) { flushTable(); const h = hm[1].length; html += `<h${h}>${inline(esc(hm[2]))}</h${h}>`; i++; continue; }
    if (/^\|/.test(t) && /\|$/.test(t)) {
      const cells = t.split("|").slice(1, -1).map(c => c.trim());
      const isSep = cells.every(c => /^:?-{2,}:?$/.test(c));
      if (!inTable && !isSep) {
        inTable = true; html += "<table>";
        html += "<tr>" + cells.map(c => "<th>" + inline(esc(c)) + "</th>").join("") + "</tr>";
      } else if (inTable && !isSep) {
        html += "<tr>" + cells.map(c => "<td>" + inline(esc(c)) + "</td>").join("") + "</tr>";
      }
      i++; continue;
    }
    flushTable();
    if (/^---+\s*$/.test(t) || /^\*\*\*+\s*$/.test(t)) { html += "<hr>"; i++; continue; }
    if (/^&gt;/.test(t) || /^>/.test(t)) { html += "<blockquote>" + inline(esc(t.replace(/^>\s?/, ""))) + "</blockquote>"; i++; continue; }
    if (/^[-*+]\s+/.test(t)) {
      const items = [t];
      while (i + 1 < lines.length && /^\s*[-*+]\s+/.test(lines[i + 1])) { items.push(lines[i + 1].trim()); i++; }
      html += "<ul>" + items.map(x => "<li>" + inline(esc(x.replace(/^[-*+]\s+/, ""))) + "</li>").join("") + "</ul>";
      i++; continue;
    }
    if (/^\d+[.、)]\s+/.test(t)) {
      const items = [t];
      while (i + 1 < lines.length && /^\s*\d+[.、)]\s+/.test(lines[i + 1])) { items.push(lines[i + 1].trim()); i++; }
      html += "<ol>" + items.map(x => "<li>" + inline(esc(x.replace(/^\d+[.、)]\s+/, ""))) + "</li>").join("") + "</ol>";
      i++; continue;
    }
    html += "<p>" + inline(esc(t)) + "</p>";
    i++;
  }
  flushTable();
  if (inCode) html += "</code></pre>";
  return html;
}

/* ========== 5. API 配置 ========== */
function loadApi() {
  const saved = JSON.parse(localStorage.getItem("n2d_api") || "{}");
  $("providerSel").value = saved.provider || "auto";
  $("apiKey").value = saved.api_key || "";
  $("baseUrl").value = saved.base_url || "";
  $("model").value = saved.model || "";
  if (saved.provider && saved.provider !== "auto" && saved.provider !== "custom" && PROVIDERS[saved.provider]) {
    $("baseUrl").value = PROVIDERS[saved.provider].url;
    $("model").value = PROVIDERS[saved.provider].model || saved.model || "";
  }
}
function saveApi() {
  const provider = $("providerSel").value;
  const data = { provider, api_key: $("apiKey").value.trim(), base_url: $("baseUrl").value.trim(), model: $("model").value.trim() };
  localStorage.setItem("n2d_api", JSON.stringify(data));
  toast("API 配置已保存");
}
function getApi() {
  return { api_key: $("apiKey").value.trim(), base_url: $("baseUrl").value.trim(), model: $("model").value.trim() };
}
function applyProvider(k, silent) {
  const p = PROVIDERS[k];
  if (!p) return;
  $("baseUrl").value = p.url;
  if (p.model) $("model").value = p.model;
  if (!silent) toast(`已切换为 ${p.name}`);
}
// 服务商下拉切换
$("providerSel").addEventListener("change", () => {
  const k = $("providerSel").value;
  if (k === "auto") return;
  if (k === "custom") { toast("请在下方手动填写 API 地址与模型名"); return; }
  applyProvider(k);
});
// Key 输入自动适配：失焦时若为 auto 模式且能识别出特征，自动切换并回填
$("apiKey").addEventListener("blur", () => {
  const key = $("apiKey").value.trim();
  if (!key) return;
  const k = $("providerSel").value;
  if (k === "auto") {
    const d = detectProvider(key);
    if (d) {
      $("providerSel").value = d;
      applyProvider(d);
      $("apiHint").textContent = "";
      toast("已根据 Key 自动识别为 " + PROVIDERS[d].name);
    } else {
      $("apiHint").textContent = "无法自动识别，请在服务商下拉中选择";
    }
  } else if (k === "custom") {
    $("apiHint").textContent = "";
  }
});
$("apiKey").addEventListener("input", () => { $("apiHint").textContent = ""; });
$("saveApi").addEventListener("click", saveApi);
// 测试 API Key 是否可用
$("testApi").addEventListener("click", async () => {
  const btn = $("testApi");
  const hint = $("apiHint");
  const api = getApi();
  if (!api.api_key) { toast("请先填写 API Key", true); return; }
  btn.disabled = true;
  const oldText = btn.textContent;
  btn.textContent = "测试中…";
  hint.textContent = "";
  try {
    const r = await post("/api/test-key", { api });
    if (r.ok) {
      hint.textContent = "✓ 连接成功 · " + (r.model || "") + " · 回复: " + (r.reply || "");
      toast("API Key 可用");
    } else {
      hint.textContent = "✗ 连接失败: " + (r.error || "未知错误");
      toast("API Key 不可用", true);
    }
  } catch (e) {
    hint.textContent = "✗ 请求异常: " + e.message;
    toast("请求异常", true);
  } finally {
    btn.disabled = false;
    btn.textContent = oldText;
  }
});

/* ========== 6. 来源解析（文本 / 文件） ========== */
$("btnAnalyzeText").addEventListener("click", async () => {
  const text = $("novelText").value.trim();
  if (!text) { toast("请先粘贴小说文本", true); return; }
  try {
    const r = await post("/api/analyze-text", { text });
    S.files = [{ name: "text", text, char_count: r.char_count, hanzi_count: r.hanzi_count, chapter_count: r.chapter_count, chapters: r.chapters, order: 1 }];
    S.currentKey = "text";
    renderInfo();
    applyRecommendedEpisodes(r.chapter_count);
    toast(`解析完成：${r.chapter_count}章 · ${fmtCount(r.char_count)}字符（汉字${fmtCount(r.hanzi_count)}）`);
  } catch (e) { toast(e, true); }
});

let pendingFiles = [];
$("dropZone").addEventListener("click", () => $("fileInput").click());
$("dropZone").addEventListener("dragover", (e) => { e.preventDefault(); $("dropZone").classList.add("drag"); });
$("dropZone").addEventListener("dragleave", () => $("dropZone").classList.remove("drag"));
$("dropZone").addEventListener("drop", (e) => {
  e.preventDefault(); $("dropZone").classList.remove("drag");
  handleFiles([...e.dataTransfer.files]);
});
$("fileInput").addEventListener("change", () => { handleFiles([...$("fileInput").files]); $("fileInput").value = ""; });

function handleFiles(list) {
  if (list.length > 10) { toast("单次最多 10 个文件", true); return; }
  pendingFiles = pendingFiles.concat(list).slice(0, 10);
  renderFileList();
  $("btnAnalyzeFiles").disabled = pendingFiles.length === 0;
}
function renderFileList() {
  const box = $("fileList");
  box.innerHTML = "";
  pendingFiles.forEach((f, i) => {
    const d = document.createElement("div");
    d.className = "file-item";
    d.innerHTML = `<span class="no">${i + 1}</span><span class="nm">${esc(f.name)}</span><span class="st">${fmtSize(f.size)}</span><button class="del" data-i="${i}">✕</button>`;
    box.appendChild(d);
  });
  box.querySelectorAll(".del").forEach(b => b.addEventListener("click", () => {
    pendingFiles.splice(+b.dataset.i, 1);
    renderFileList();
    $("btnAnalyzeFiles").disabled = pendingFiles.length === 0;
  }));
}
function fmtSize(n) {
  if (n < 1024) return n + " B";
  if (n < 1048576) return (n / 1024).toFixed(1) + " KB";
  return (n / 1048576).toFixed(1) + " MB";
}
function fmtCount(n) {
  n = n || 0;
  if (n < 10000) return String(n);
  return (n / 10000).toFixed(1) + "万";
}

// 解析完成后应用分集默认值与推荐：默认集数 = 章数（上限99）；推荐每集约4章
function applyRecommendedEpisodes(chapters) {
  const el = $("episodeCount");
  if (!el) return;
  const c = Number(chapters) || 0;
  if (c <= 0) return;
  const max = 99;
  el.value = Math.min(max, c);
  const rec = Math.min(max, Math.max(1, Math.ceil(c / 4)));
  const recEl = $("epRec");
  if (recEl) recEl.textContent = `推荐${rec}集`;
  el.title = `共 ${c} 章，默认每章 1 集；推荐 ${rec} 集（每集约 4 章）`;
}

$("btnAnalyzeFiles").addEventListener("click", async () => {
  if (!pendingFiles.length) return;
  const files = [];
  for (const f of pendingFiles) {
    const buf = await f.arrayBuffer();
    const bytes = new Uint8Array(buf);
    let bin = "";
    for (let i = 0; i < bytes.length; i++) bin += String.fromCharCode(bytes[i]);
    files.push({ name: f.name, base64: btoa(bin) });
  }
  try {
    const r = await post("/api/analyze-files", { files });
    S.files = r.files;
    S.currentKey = r.files[0] ? r.files[0].name : null;
    pendingFiles = [];
    renderFileList();
    renderInfo();
    $("btnAnalyzeFiles").disabled = true;
    applyRecommendedEpisodes(r.files.length ? r.files[0].chapter_count : 0);
    toast(`解析完成：${r.files.length} 个文件，已按文件名自动排序`);
  } catch (e) { toast(e, true); }
});

function renderInfo() {
  const box = $("infoBox");
  box.innerHTML = "";
  if (!S.files.length) { $("btnBatch").disabled = true; return; }
  S.files.forEach(f => {
    const d = document.createElement("div");
    d.className = "file-item" + (f.name === S.currentKey ? "" : "");
    d.style.cssText = "cursor:pointer;border-color:" + (f.name === S.currentKey ? "var(--accent)" : "var(--line)");
    const label = f.name === "text" ? "粘贴文本" : f.name;
    const cnt = `${f.chapter_count || 0}章 · ${fmtCount(f.char_count)}字符` + (f.hanzi_count ? `（汉字${fmtCount(f.hanzi_count)}）` : "");
    d.innerHTML = `<span class="no">${f.order}</span><span class="nm">${esc(label)}${f.fromHistory ? ' <span style="color:var(--accent2)">[历史]</span>' : ""}</span><span class="st">${cnt}</span>`;
    d.addEventListener("click", () => { S.currentKey = f.name; S.episode = 1; renderInfo(); renderEpisodeTabs(); renderOutput(); });
    box.appendChild(d);
  });
  $("btnBatch").disabled = false;
}

/* ========== 7. 请求与生成 ========== */
async function post(url, body) {
  const r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  let data = {};
  try { data = await r.json(); } catch (e) {}
  if (!r.ok) throw (data.error || ("HTTP " + r.status));
  return data;
}

function getCurrent() {
  if (S.currentKey && S.files.some(f => f.name === S.currentKey)) return S.currentKey;
  if (S.files.length) { S.currentKey = S.files[0].name; return S.currentKey; }
  return null;
}

function ensureResult() {
  const k = getCurrent();
  if (!k) return null;
  if (!S.results[k]) S.results[k] = {};
  return S.results[k];
}

/* ---- 多集结果工具 ---- */
// 统一读取阶段结果：数组返回集列表，字符串视为单集（第1集）
function toEpisodes(v) {
  if (Array.isArray(v)) return v;
  if (v) return [{ no: 1, content: v }];
  return [];
}
// 读取当前激活集的内容
function getEpisodeContent(res, stage) {
  const arr = toEpisodes(res && res["stage" + stage]);
  if (!arr.length) return null;
  const hit = arr.find(e => e.no === S.episode);
  return hit ? hit.content : arr[0].content;
}
// 写入/更新某集内容（保持集序）
function upsertEpisode(res, stage, no, content) {
  const arr = toEpisodes(res["stage" + stage]);
  const hit = arr.find(e => e.no === no);
  if (hit) hit.content = content;
  else { arr.push({ no, content }); arr.sort((a, b) => a.no - b.no); }
  res["stage" + stage] = arr;
}
// 折叠分集列表渲染：只在阶段结果含多集（>1集）时显示；点击标题展开/收起对应集
function renderEpisodeTabs() {
  const k = getCurrent();
  const res = k ? S.results[k] : null;
  const wrap = $("episodeTabs");
  const bar = $("episodeBar");
  if (!res) {
    wrap.style.display = "none"; wrap.innerHTML = "";
    bar.style.display = "none";
    return;
  }
  const curArr = toEpisodes(res["stage" + S.stage]);
  // 集数基准：阶段3/4 用前一阶段已生成的集数列表（保证分镜/提示词未生成时也能选择要生成的集）
  let base = res["stage" + S.stage];
  if ((S.stage === "3" || S.stage === "4")) {
    const prevArr = toEpisodes(res["stage" + (S.stage === "3" ? "2" : "3")]);
    if (prevArr.length > 0) base = res["stage" + (S.stage === "3" ? "2" : "3")];
  }
  const arr = toEpisodes(base);
  const isMulti = arr.length > 1;
  if (S.stage === "2" || S.stage === "3" || S.stage === "4") {
    $("episodeParams").style.display = "grid";
  } else {
    $("episodeParams").style.display = "none";
  }
  if (!isMulti) { wrap.style.display = "none"; wrap.innerHTML = ""; bar.style.display = "none"; return; }
  // 首次进入多集视图时，默认只展开当前激活集
  if (!Object.keys(S.expanded).length) {
    arr.forEach(e => { S.expanded[e.no] = e.no === S.episode; });
  }
  wrap.style.display = "flex";
  bar.style.display = "flex";
  $("episodeCnt").textContent = "共 " + arr.length + " 集";
  wrap.innerHTML = arr.map(e => {
    const no = e.no;
    const curHit = curArr.find(c => c.no === no);
    const has = !!(curHit && curHit.content && curHit.content.trim().length > 0);
    const open = !!S.expanded[no];
    const state = has ? "" : (curHit && curHit.error
      ? `<span class="ep-state fail">（失败）</span>`
      : `<span class="ep-state">（未生成）</span>`);
    const body = open ? (has ? renderMarkdown(curHit.content) : esc((curHit && curHit.error) || "本集尚未生成内容，点击选中后点击上方「生成" + (S.stage === "3" ? "分镜" : S.stage === "4" ? "提示词" : "剧本") + "」即可单独生成")) : "";
    return `<div class="ep-item${open ? " open" : ""}${has ? "" : " pending"}" data-ep="${no}">
      <div class="ep-head" title="${e.error ? esc(e.error) : "第" + no + "集"}">
        <span class="ep-arrow">▶</span>
        <span class="ep-no">第${no}集</span>${state}
      </div>
      <div class="ep-body"><div class="md">${body}</div></div>
    </div>`;
  }).join("");
  wrap.querySelectorAll(".ep-item").forEach(item => {
    item.querySelector(".ep-head").addEventListener("click", () => {
      const no = +item.dataset.ep;
      S.expanded[no] = !S.expanded[no];
      S.episode = no;
      renderEpisodeTabs();
    });
  });
}
// 全部展开 / 全部收起
function setAllExpanded(v) {
  const k = getCurrent();
  const res = k ? S.results[k] : null;
  if (!res) return;
  toEpisodes(res["stage" + S.stage]).forEach(e => { S.expanded[e.no] = v; });
  renderEpisodeTabs();
}
$("btnExpandAll").addEventListener("click", () => setAllExpanded(true));
$("btnCollapseAll").addEventListener("click", () => setAllExpanded(false));

$("btnGenerate").addEventListener("click", async () => {
  const k = getCurrent();
  if (!k) { toast("请先解析小说来源", true); return; }
  const api = getApi();
  if (!api.api_key) { toast("请先填写并保存 API Key", true); return; }

  const stage = S.stage === "score" ? "2" : S.stage;
  const res = ensureResult();
  const meta = STAGE_META[stage];
  const f = S.files.find(x => x.name === k);

  // 依赖检查：前一阶段必须有内容
  if (stage === "1") {
    if (!f || !f.text) { toast("来源文本为空", true); return; }
    if (f.fromHistory) { toast("历史记录已含阶段 1 拆解结果，请直接进入阶段 2，或先清空来源重新解析", true); return; }
  } else if (stage === "2") {
    if (!res.stage1) { toast("请先生成阶段 1（拆解）", true); return; }
  } else {
    const prev = getEpisodeContent(res, stage - 1);
    if (!prev) { toast(`请先生成阶段 ${stage - 1}（当前集）`, true); return; }
  }

  setBusy(true, meta.btn + "中…");
  try {
    const body = { stage, api, key: k, source_name: (f && f.name === "text") ? "粘贴文本" : (f ? f.name : k), task: S.tasks[k] || {} };
    if (stage === "1") {
      body.novel_text = f.text;
    } else if (stage === "2") {
      // 断点续跑：有任务记录时只请求未完成集；全部已完成则直接跳过
      const pendExpr = pendingSelectExpr(k);
      if (pendExpr === "0") {
        setBusy(false);
        toast("阶段 2 已全部生成完毕，无需重新生成", false);
        return;
      }
      body.context = res.stage1;
      body.novel_text = f.text || "";
      body.episode_count = parseInt($("episodeCount").value || "10", 10) || 10;
      body.episode_select = pendExpr !== null ? pendExpr : $("episodeSelect").value.trim();
      body.tik_duration = 3;
      body.scene_limit = 5;
      body.episode_title = "命运的齿轮";
      // 前情提要：把已完成的集一起传给后端，补跑时带上上一集剧本上下文，避免前后不衔接
      body.existing_episodes = toEpisodes(res.stage2).filter(e => e.content && e.content.trim()).map(e => ({ no: e.no, content: e.content }));
    } else {
      body.context = getEpisodeContent(res, stage - 1);
      body.tik_duration = 3;
      body.scene_limit = 5;
      if (stage === "4") body.style_prefix = "电影级质感，8K，超高细节";
    }
    const r = await post("/api/generate", body);
    if (stage === "2") {
      // 合并旧集 + 本次返回（本次可能只请求未完成集）
      const newArr = (r.episodes && r.episodes.length) ? r.episodes : [{ no: 1, content: r.content }];
      const oldMap = {};
      toEpisodes(res.stage2).forEach(e => { oldMap[e.no] = e; });
      newArr.forEach(e => { oldMap[e.no] = e; });
      res.stage2 = Object.keys(oldMap).map(Number).sort((a, b) => a - b).map(no => oldMap[no]);
      newArr.forEach(e => markEpisode(k, 2, e.no, (e.content && e.content.trim()) ? "done" : "failed"));
      S.episode = 1;
      S.expanded = {}; // 新结果生成后重置折叠状态，默认展开第 1 集
      res.score = null; // 剧本更新后旧评分作废
    } else {
      const no = S.episode || 1;
      upsertEpisode(res, stage, no, r.content);
      markStage(k, stage, "done");
      S.expanded = {};
      res.score = null;
    }
    if (r.warning) toast(r.warning);
    S.stage = stage;
    renderSteps();
    renderEpisodeTabs();
    renderOutput();
    persistHistory(); // 生成成功后自动写入历史记录（含断点任务状态）
  } catch (e) {
    toast("生成失败：" + e, true);
  } finally {
    setBusy(false);
  }
});

/* ========== 8. 剧本评分 ========== */
$("btnScore").addEventListener("click", async () => {
  const k = getCurrent();
  if (!k) { toast("请先解析小说来源", true); return; }
  const res = ensureResult();
  const script = getEpisodeContent(res, 2);
  if (!script) { toast("请先生成剧本（阶段 2）", true); return; }
  const api = getApi();
  if (!api.api_key) { toast("请先填写并保存 API Key", true); return; }

  setBusy(true, "评分中…");
  try {
    const r = await post("/api/score", { script, api });
    res.score = r.content;
    renderScore();
    persistHistory(); // 评分结果同样自动保存
    toast("评分完成");
  } catch (e) {
    toast("评分失败：" + e, true);
  } finally {
    setBusy(false);
  }
});

/* ========== 9. 渲染 ========== */
function renderSteps() {
  document.querySelectorAll(".step").forEach(el => {
    const st = el.dataset.stage;
    el.classList.toggle("active", st === S.stage);
    const k = getCurrent();
    const res = k ? S.results[k] : null;
    let done = false;
    if (res) {
      if (st === "score") done = !!res.score;
      else if (st === "1") done = !!res.stage1;
      else done = toEpisodes(res["stage" + st]).some(e => e.content && e.content.trim().length > 0);
    }
    el.classList.toggle("done", done);
  });
}

function renderOutput() {
  const k = getCurrent();
  const res = k ? S.results[k] : null;
  if (!res) {
    $("cardTitle").textContent = "阶段 1 · 小说拆解";
    $("cardSub").textContent = "";
    $("btnGenerate").textContent = "生成";
    $("btnScore").style.display = "none";
    outputEl().className = "md empty";
    outputEl().innerHTML = "先在左侧粘贴小说文本或上传文件，解析后点击「生成」。";
    $("scoreSec").style.display = "none";
    $("episodeParams").style.display = "none";
    $("episodeTabs").style.display = "none";
    $("episodeTabs").innerHTML = "";
    $("episodeBar").style.display = "none";
    outputEl().style.display = "";
    return;
  }

  const stage = S.stage;
  const meta = STAGE_META[stage];
  $("cardTitle").textContent = meta.title + (k === "text" ? "" : " · " + k);
  $("cardSub").textContent = "";
  $("btnGenerate").textContent = meta.btn;
  $("btnScore").style.display = stage === "score" || stage === "2" ? "inline-block" : "none";
  renderEpisodeTabs();

  // 多集视图：正文由折叠分集列表承载，隐藏单集输出区
  const isMulti = (stage === "2" || stage === "3" || stage === "4") && toEpisodes(res["stage" + stage]).length > 1;
  if (isMulti) {
    outputEl().style.display = "none";
    $("scoreSec").style.display = "none";
    return;
  }
  outputEl().style.display = "";

  const content = stage === "score" ? null : getEpisodeContent(res, stage);
  if (stage === "score") {
    outputEl().className = "md";
    outputEl().innerHTML = '<div class="empty">点击「评分剧本」对当前集剧本进行专业评分。</div>';
    renderScore();
  } else if (content) {
    outputEl().className = "md";
    outputEl().innerHTML = renderMarkdown(content);
    S.editing = false;
    $("btnEdit").textContent = "编辑";
    $("scoreSec").style.display = "none";
  } else {
    outputEl().className = "md empty";
    outputEl().innerHTML = "尚未生成。点击「" + meta.btn + "」开始。";
    $("scoreSec").style.display = "none";
  }
}

function renderScore() {
  const k = getCurrent();
  const res = k ? S.results[k] : null;
  const sec = $("scoreSec");
  if (!res || !res.score) { sec.style.display = "none"; return; }
  sec.style.display = "block";
  $("scoreOut").innerHTML = renderMarkdown(res.score);
}

/* ========== 10. 编辑 / 复制 / 导出 ========== */
// 是否为多集视图（正文由折叠分集列表承载）
function isMultiView(res) {
  return res && (S.stage === "2" || S.stage === "3" || S.stage === "4") && toEpisodes(res["stage" + S.stage]).length > 1;
}
$("btnEdit").addEventListener("click", () => {
  const k = getCurrent();
  const res = k ? S.results[k] : null;
  if (!res || S.stage === "score") return;
  const content = getEpisodeContent(res, S.stage);
  if (!content) return;
  if (!S.editing) {
    S.editing = true;
    // 多集视图：临时隐藏折叠列表，把 #output 作为当前集编辑画布
    if (isMultiView(res)) {
      $("episodeTabs").style.display = "none";
      $("episodeBar").style.display = "none";
      outputEl().style.display = "";
    }
    outputEl().className = "editing";
    outputEl().textContent = content;
    outputEl().contentEditable = "true";
    $("btnEdit").textContent = "完成";
  } else {
    const no = S.episode || 1;
    upsertEpisode(res, S.stage, no, outputEl().textContent);
    S.editing = false;
    outputEl().contentEditable = "false";
    outputEl().className = "md";
    if (isMultiView(res)) {
      // 编辑完成：隐藏编辑画布，恢复折叠列表展示
      outputEl().style.display = "none";
      renderEpisodeTabs();
    } else {
      outputEl().innerHTML = renderMarkdown(getEpisodeContent(res, S.stage));
    }
    $("btnEdit").textContent = "编辑";
    renderEpisodeTabs();
    persistHistory(); // 编辑后的修改同步到历史
    toast("已保存修改（第" + no + "集）");
  }
});

$("btnCopy").addEventListener("click", () => {
  const k = getCurrent();
  const res = k ? S.results[k] : null;
  const content = S.stage === "score" ? (res && res.score) : getEpisodeContent(res, S.stage);
  if (!content) { toast("暂无可复制内容", true); return; }
  navigator.clipboard.writeText(content).then(() => toast("已复制到剪贴板"), () => toast("复制失败", true));
});

function buildExport(k) {
  const res = S.results[k] || {};
  const label = k === "text" ? "粘贴文本" : k;
  const parts = [`# Novel2Drama 输出 · ${label}`, "", `生成时间：${new Date().toLocaleString("zh-CN")}`, ""];
  const names = { stage1: "阶段 1 · 小说拆解", stage2: "阶段 2 · 剧本", stage3: "阶段 3 · 分镜表", stage4: "阶段 4 · 提示词" };
  // 阶段1为全局档案；阶段2/3/4按集导出
  if (res.stage1) { parts.push(`## ${names.stage1}`, "", res.stage1, "", "---", ""); }
  for (const s of ["stage2", "stage3", "stage4"]) {
    const arr = toEpisodes(res[s]);
    if (!arr.length) continue;
    parts.push(`## ${names[s]}`);
    for (const e of arr) {
      if (!e.content) continue;
      parts.push(`### 第${e.no}集`, "", e.content, "");
    }
    parts.push("---", "");
  }
  if (res.score) { parts.push(`## 剧本评分报告`, "", res.score, ""); }
  return parts.join("\n");
}

$("btnExport").addEventListener("click", () => {
  const k = getCurrent();
  if (!k || !S.results[k]) { toast("暂无可导出内容", true); return; }
  const md = buildExport(k);
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([md], { type: "text/markdown;charset=utf-8" }));
  a.download = "novel2drama_" + (k === "text" ? "text" : k.replace(/\.[^.]+$/, "")) + ".md";
  a.click();
  URL.revokeObjectURL(a.href);
  toast("已导出 Markdown");
});

/* ========== 11. 批量生成 ========== */
$("btnBatch").addEventListener("click", async () => {
  if (!S.files.length) return;
  const api = getApi();
  if (!api.api_key) { toast("请先填写并保存 API Key", true); return; }
  const episodeCount = parseInt($("episodeCount").value || "10", 10) || 10;
  const episodeSelect = $("episodeSelect").value.trim();
  setBusy(true, "批量生成中…");
  try {
    for (let idx = 0; idx < S.files.length; idx++) {
      const f = S.files[idx];
      currentBatchInfo = "文件 " + (idx + 1) + "/" + S.files.length + "（" + f.name + "）";
      S.currentKey = f.name;
      if (!S.results[f.name]) S.results[f.name] = {};
      const res = S.results[f.name];
      // 阶段1：无结果或任务未标记完成才生成（断点续跑，不重复）
      const t1 = (S.tasks[f.name] || {}).stage1;
      if (!res.stage1 || (t1 && t1.state !== "done")) {
        const r1 = await post("/api/generate", { stage: "1", api, novel_text: f.text, key: f.name, source_name: f.name, task: S.tasks[f.name] || {} });
        res.stage1 = r1.content;
        markStage(f.name, 1, "done");
      }
      // 阶段2：按断点状态只补未完成集；全部完成则跳过
      const pendExpr = pendingSelectExpr(f.name);
      if (pendExpr !== "0") {
        const r2 = await post("/api/generate", { stage: "2", api, key: f.name, source_name: f.name, task: S.tasks[f.name] || {}, context: res.stage1, novel_text: f.text || "", episode_count: episodeCount, episode_select: pendExpr !== null ? pendExpr : episodeSelect, concurrency: parseInt($("concurrency").value || "3", 10) || 3, tik_duration: 3, scene_limit: 5, episode_title: "命运的齿轮" });
        const newArr = (r2.episodes && r2.episodes.length) ? r2.episodes : [{ no: 1, content: r2.content }];
        const oldMap = {};
        toEpisodes(res.stage2).forEach(e => { oldMap[e.no] = e; });
        newArr.forEach(e => { oldMap[e.no] = e; });
        res.stage2 = Object.keys(oldMap).map(Number).sort((a, b) => a - b).map(no => oldMap[no]);
        newArr.forEach(e => markEpisode(f.name, 2, e.no, (e.content && e.content.trim()) ? "done" : "failed"));
      }
      renderSteps();
    }
    S.stage = "2";
    S.episode = 1;
    S.expanded = {};
    renderSteps();
    renderEpisodeTabs();
    renderOutput();
    persistHistory(); // 批量生成后统一保存
    toast("批量生成完成：" + S.files.length + " 个来源的剧本已生成");
  } catch (e) {
    toast("批量生成中断：" + e, true);
  } finally {
    setBusy(false);
  }
});

/* ========== 12. 其他 ========== */
$("btnClear").addEventListener("click", () => {
  if (!confirm("确定清空所有已解析来源与生成结果？（历史记录不受影响）")) return;
  S.files = []; S.results = {}; S.currentKey = null; pendingFiles = [];
  $("novelText").value = ""; $("fileList").innerHTML = ""; $("infoBox").innerHTML = "";
  $("btnAnalyzeFiles").disabled = true; $("btnBatch").disabled = true;
  S.stage = "1"; S.episode = 1; S.expanded = {}; renderSteps(); renderOutput();
  toast("已清空");
});

/* ========== 12.5 生成记录（历史） ========== */
function buildHistoryPayload() {
  // 汇总 S.results 中所有有内容的来源，一次性保存
  const items = [];
  for (const k of Object.keys(S.results)) {
    const res = S.results[k];
    if (!res || Object.keys(res).length === 0) continue;
    const f = S.files.find(x => x.name === k) || {};
    const payload = {
      key: k,
      source_name: k === "text" ? "粘贴文本" : k,
      char_count: f.char_count || 0,
      chapter_count: f.chapter_count || 0,
      results: {
        stage1: res.stage1 || null,
        stage2: res.stage2 || null,
        stage3: res.stage3 || null,
        stage4: res.stage4 || null,
        score: res.score || null
      },
      task: S.tasks[k] || null
    };
    items.push(payload);
  }
  return items;
}

async function persistHistory() {
  const items = buildHistoryPayload();
  if (!items.length) return;
  try {
    const r = await post("/api/history/save", { items });
    if (r.items) renderHistory(r.items);
  } catch (e) { /* 保存失败不阻塞主流程 */ }
}

async function refreshHistory() {
  try {
    const r = await post("/api/history/save", { items: buildHistoryPayload() }); // 先把当前会话结果也并入
    renderHistory(r.items || []);
  } catch (e) {
    $("historyList").innerHTML = `<div class="empty" style="padding:8px;font-size:12px">历史加载失败：${esc(e)}</div>`;
  }
}

function renderHistory(items) {
  const box = $("historyList");
  if (!items.length) {
    box.innerHTML = `<div class="empty" style="padding:8px;font-size:12px">暂无项目记录，生成结果会自动保存。</div>`;
    return;
  }
  box.innerHTML = "";
  items.forEach(h => {
    const has = h.has || {};
    const tags = Object.keys(has).filter(s => has[s]).map(s => s === "score" ? "评分" : "阶段" + s.slice(5)).join("·");
    const resume = buildTaskTag(h);
    const item = document.createElement("div");
    item.className = "file-item";
    item.style.cssText = "margin-bottom:6px;padding:8px;cursor:pointer;position:relative";
    item.innerHTML = `<span class="nm" style="flex:1;padding-right:30px">${esc(h.source_name)}<span style="display:block;font-size:11px;color:var(--muted)">${h.chapter_count || 0}章 · ${fmtCount(h.char_count)}字符 · ${esc(tags)} · ${esc(h.updated_at || "")}</span>${resume ? `<span style="display:inline-block;margin-top:4px;font-size:11px;font-weight:600;color:var(--accent)">${resume}</span>` : ""}</span><button class="more" title="更多操作" style="position:absolute;right:6px;top:50%;transform:translateY(-50%);background:transparent;color:var(--muted);padding:0 6px;font-size:16px;line-height:1;border:none;cursor:pointer">⋯</button><div class="item-menu" style="display:none;position:fixed;left:0;top:0;z-index:50;background:var(--bg);border:1px solid var(--line);border-radius:8px;box-shadow:0 4px 14px rgba(0,0,0,.12);padding:4px;min-width:110px"><button class="del" data-key="${esc(h.key)}" title="删除此项目记录" style="display:block;width:100%;text-align:left;background:transparent;color:var(--danger,#e5484d);padding:6px 10px;font-size:12px;border:none;border-radius:6px;cursor:pointer">删除记录</button></div>`;
    const moreBtn = item.querySelector(".more");
    const menu = item.querySelector(".item-menu");
    const closeMenu = () => { menu.style.display = "none"; };
    moreBtn.addEventListener("click", (ev) => {
      ev.stopPropagation();
      const show = menu.style.display === "none";
      document.querySelectorAll(".file-item .item-menu").forEach(m => m.style.display = "none");
      if (show) {
        const r = moreBtn.getBoundingClientRect();
        const mw = 118, mh = 38;
        let left = Math.max(6, r.right - mw);
        let top = r.bottom + 6;
        if (top + mh > window.innerHeight) top = Math.max(6, r.top - mh - 6);
        menu.style.left = left + "px";
        menu.style.top = top + "px";
        menu.style.display = "block";
      }
    });
    document.addEventListener("click", (ev) => {
      if (!item.contains(ev.target)) closeMenu();
    });
    menu.querySelector(".del").addEventListener("click", async (ev) => {
      ev.stopPropagation();
      closeMenu();
      if (!confirm(`确定删除项目记录「${esc(h.source_name)}」？此操作会同时删除已生成的分镜/提示词/评分内容，且不可恢复。`)) return;
      try {
        const r = await post("/api/history/delete", { key: h.key });
        if (r.items) renderHistory(r.items);
        if (S.currentKey === h.key) {
          delete S.results[h.key];
          delete S.tasks[h.key];
          S.files = (S.files || []).filter(f => f.name !== h.key);
          S.currentKey = null;
          S.stage = "1";
          renderInfo(); renderSteps(); renderOutput();
        }
        toast("已删除项目记录");
      } catch (e) {
        toast("删除失败：" + e, true);
      }
    });
    item.addEventListener("click", () => loadHistoryItem(h.key));
    box.appendChild(item);
  });
}

// 断点续跑标签：从 task 状态推导"接着做什么"
function buildTaskTag(h) {
  const t = h.task || {};
  const s1 = (t.stage1 || {}).state;
  const s2 = (t.stage2 || {}).state;
  const s3 = (t.stage3 || {}).state;
  const s4 = (t.stage4 || {}).state;
  const sc = (t.score || {}).state;
  const eps = (t.stage2 || {}).episodes || {};
  const vals = Object.values(eps);
  const doneEps = vals.filter(v => v === "done").length;
  const failedEps = vals.filter(v => v === "failed").length;
  const totalEps = vals.length;
  if (totalEps && !s3 && doneEps < totalEps) {
    return `▶ 接着做：补剧本 ${doneEps}/${totalEps} 集` + (failedEps ? `（${failedEps} 集失败可重试）` : "");
  }
  if (totalEps && !s3 && failedEps) {
    return `▶ 接着做：重试失败剧本 ${failedEps} 集`;
  }
  if (s1 === "done" && !s2) return "▶ 接着做：生成剧本";
  if (s2 === "done" && !s3) return "▶ 接着做：生成分镜";
  if (s3 === "done" && !s4) return "▶ 接着做：生成提示词";
  if (s4 === "done" && !sc) return "▶ 接着做：剧本评分";
  return "";
}

async function loadHistoryItem(key) {
  try {
    const r = await post("/api/history/load", { key });
    const it = r.item;
    if (!it) { toast("记录不存在", true); return; }
    // 恢复来源占位（不含全文，仅保留元信息，标记 fromHistory 防止误触发阶段1重生成）
    if (!S.files.find(x => x.name === it.key)) {
      S.files.push({
        name: it.key,
        text: "",
        char_count: it.char_count || 0,
        chapter_count: it.chapter_count || 0,
        order: S.files.length + 1,
        fromHistory: true
      });
    }
    S.results[it.key] = it.stages || {};
    S.tasks[it.key] = it.task || {};
    S.currentKey = it.key;
    S.stage = (it.stages && it.stages.stage4) ? "4" : (it.stages && it.stages.stage3) ? "3" : (it.stages && it.stages.stage2) ? "2" : (it.stages && it.stages.stage1) ? "1" : "1";
    renderInfo();
    renderSteps();
    renderOutput();
    toast("已载入历史记录：" + it.source_name);
  } catch (e) {
    toast("载入失败：" + e, true);
  }
}

$("btnRefreshHistory").addEventListener("click", refreshHistory);
refreshHistory(); // 初始化时载入历史

let progressTimer = null;
let currentBatchInfo = null; // 批量生成时的文件级提示，如"文件 2/5（第3章.txt）"
function startProgress(label) {
  const box = $("progressBox"), bar = $("progressBar"), tip = $("progressTip");
  box.style.display = "block";
  bar.style.width = "3%";
  tip.textContent = label || "处理中…";
  progressTimer = setInterval(async () => {
    try {
      const r = await fetch("/api/progress").then(x => x.json());
      if (r.running) {
        bar.style.width = Math.max(3, Math.min(100, r.percent || 3)) + "%";
        tip.textContent = (currentBatchInfo ? currentBatchInfo + " · " : "") + (r.message || label || "处理中…");
      }
    } catch (e) { /* 轮询失败忽略，下一轮重试 */ }
  }, 800);
}
function stopProgress() {
  clearInterval(progressTimer); progressTimer = null;
  currentBatchInfo = null;
  const box = $("progressBox"), bar = $("progressBar"), tip = $("progressTip");
  box.style.display = "none";
  bar.style.width = "0";
  tip.textContent = "";
}
function setBusy(busy, label) {
  const btn = $("btnGenerate");
  btn.disabled = busy;
  $("btnBatch").disabled = busy || !S.files.length;
  $("btnScore").disabled = busy;
  if (busy) {
    btn.innerHTML = `<span class="spin"></span>${label || "处理中…"}`;
    startProgress(label);
  } else {
    btn.textContent = STAGE_META[S.stage === "score" ? "2" : S.stage].btn;
    stopProgress();
  }
}

document.querySelectorAll(".tab").forEach(t => t.addEventListener("click", () => {
  document.querySelectorAll(".tab").forEach(x => x.classList.remove("active"));
  t.classList.add("active");
  const which = t.dataset.tab;
  $("panelText").style.display = which === "text" ? "block" : "none";
  $("panelFile").style.display = which === "file" ? "block" : "none";
}));

document.querySelectorAll(".step").forEach(el => el.addEventListener("click", () => {
  S.stage = el.dataset.stage;
  renderSteps();
  renderOutput();
}));

/* ========== 13. 初始化 ========== */
$("providerSel").innerHTML = providerListHtml();
loadApi();
renderSteps();
renderOutput();
