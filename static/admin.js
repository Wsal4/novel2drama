/* Novel2Drama 后台管理逻辑（零依赖） */
"use strict";

function $(id) { return document.getElementById(id); }
function toast(msg, isErr) {
  let t = document.querySelector(".toast");
  if (!t) { t = document.createElement("div"); t.className = "toast"; document.body.appendChild(t); }
  t.className = "toast" + (isErr ? " err" : "");
  t.textContent = msg;
  clearTimeout(t._timer);
  t._timer = setTimeout(() => { t.style.opacity = "0"; setTimeout(() => t.remove(), 300); }, 2600);
  t.style.opacity = "1";
}
function esc(s) {
  return String(s == null ? "" : s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

async function post(url, body) {
  const r = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body || {})
  });
  let data = {};
  try { data = await r.json(); } catch (e) { /* 忽略 */ }
  if (!r.ok) throw (data.error || ("HTTP " + r.status));
  return data;
}
async function get(url) {
  const r = await fetch(url);
  let data = {};
  try { data = await r.json(); } catch (e) { /* 忽略 */ }
  if (!r.ok) throw (data.error || ("HTTP " + r.status));
  return data;
}

/* ---------- 权限校验 ---------- */
async function checkAuth() {
  try {
    const r = await get("/api/admin/check");
    if (r.ok) { showAdmin(); return; }
  } catch (e) { /* 未登录，走登录层 */ }
  showLogin();
}

function showLogin() {
  $("loginGate").style.display = "flex";
  $("adminWrap").style.display = "none";
}

function showAdmin() {
  $("loginGate").style.display = "none";
  $("adminWrap").style.display = "block";
  loadUsers();
  loadInvites();
  loadLogs();
  loadKeys();
  loadSettings();
}

/* ---------- 标签页 ---------- */
document.querySelectorAll("#mainTabs .tab").forEach(t => t.addEventListener("click", () => {
  document.querySelectorAll("#mainTabs .tab").forEach(x => x.classList.remove("active"));
  t.classList.add("active");
  document.querySelectorAll(".pane").forEach(p => p.classList.remove("active"));
  $("pane-" + t.dataset.pane).classList.add("active");
}));

/* ---------- 用户管理 ---------- */
async function loadUsers() {
  try {
    const r = await get("/api/admin/users");
    const tb = $("userTbody");
    tb.innerHTML = "";
    if (!r.users || !r.users.length) { tb.innerHTML = '<tr><td colspan="6" class="empty">暂无用户</td></tr>'; return; }
    r.users.forEach(u => {
      const tr = document.createElement("tr");
      tr.innerHTML = `
        <td>${u.id}</td>
        <td>${esc(u.username)}</td>
        <td><b>${u.credits}</b></td>
        <td>${u.banned ? '<span class="badge banned">已封禁</span>' : '<span class="badge on">正常</span>'}</td>
        <td class="mono">${esc(u.created_at || "")}</td>
        <td>
          <button class="btn" data-act="set_credits" data-id="${u.id}" data-name="${esc(u.username)}">调积分</button>
          <button class="btn" data-act="${u.banned ? "unban" : "ban"}" data-id="${u.id}" data-name="${esc(u.username)}">${u.banned ? "解封" : "封禁"}</button>
          <button class="btn" data-act="set_password" data-id="${u.id}" data-name="${esc(u.username)}">重置密码</button>
          <button class="btn danger" data-act="delete" data-id="${u.id}" data-name="${esc(u.username)}">删除</button>
        </td>`;
      tb.appendChild(tr);
    });
  } catch (e) { toast("加载用户失败：" + e, true); }
}

$("userTbody").addEventListener("click", async (ev) => {
  const btn = ev.target.closest(".btn");
  if (!btn) return;
  const act = btn.dataset.act, id = btn.dataset.id, name = btn.dataset.name;
  try {
    if (act === "set_credits") {
      const val = prompt(`设置用户「${name}」的积分数值（可为负数）`);
      if (val === null) return;
      const credits = parseInt(val, 10);
      if (isNaN(credits)) { toast("请输入数字", true); return; }
      const reason = prompt("调整原因（可选）") || "管理员调整";
      await post("/api/admin/users", { action: "set_credits", user_id: id, credits, reason });
      toast("积分已调整");
    } else if (act === "ban" || act === "unban") {
      if (!confirm(`确定${act === "ban" ? "封禁" : "解封"}用户「${name}」？`)) return;
      await post("/api/admin/users", { action: act, user_id: id });
      toast(act === "ban" ? "已封禁" : "已解封");
    } else if (act === "set_password") {
      const pwd = prompt(`为「${name}」设置新密码（至少 6 位）`);
      if (!pwd) return;
      await post("/api/admin/users", { action: "set_password", user_id: id, password: pwd });
      toast("密码已重置");
    } else if (act === "delete") {
      if (!confirm(`确定删除用户「${name}」？其生成记录与积分将一并删除，不可恢复。`)) return;
      await post("/api/admin/users", { action: "delete", user_id: id });
      toast("已删除用户");
    }
    loadUsers();
  } catch (e) { toast("操作失败：" + e, true); }
});

/* ---------- 邀请码 ---------- */
async function loadInvites() {
  try {
    const r = await get("/api/admin/invites");
    const tb = $("inviteTbody");
    tb.innerHTML = "";
    if (!r.invites || !r.invites.length) { tb.innerHTML = '<tr><td colspan="6" class="empty">暂无邀请码</td></tr>'; return; }
    r.invites.forEach(it => {
      const tr = document.createElement("tr");
      tr.innerHTML = `
        <td class="mono">${esc(it.code)}</td>
        <td>${esc(it.created_by || "-")}</td>
        <td>${it.used_by ? esc(it.used_by) : "-"}</td>
        <td class="mono">${esc(it.created_at || "")}</td>
        <td class="mono">${esc(it.used_at || "")}</td>
        <td>${it.used_by ? '<span class="badge off">已使用</span>' : '<span class="badge on">可用</span>'}</td>`;
      tb.appendChild(tr);
    });
  } catch (e) { toast("加载邀请码失败：" + e, true); }
}

$("btnCreateInvites").addEventListener("click", async () => {
  const count = parseInt($("inviteCount").value || "1", 10);
  try {
    const r = await post("/api/admin/invites", { action: "create", count });
    $("newCodes").textContent = (r.codes || []).join("\n");
    toast(`已生成 ${(r.codes || []).length} 个邀请码`);
    loadInvites();
  } catch (e) { toast("生成失败：" + e, true); }
});

/* ---------- 积分流水 ---------- */
async function loadLogs() {
  try {
    const r = await get("/api/admin/logs");
    const tb = $("logTbody");
    tb.innerHTML = "";
    if (!r.logs || !r.logs.length) { tb.innerHTML = '<tr><td colspan="4" class="empty">暂无流水</td></tr>'; return; }
    r.logs.forEach(l => {
      const tr = document.createElement("tr");
      tr.innerHTML = `
        <td>${esc(l.username)}</td>
        <td style="color:${l.delta >= 0 ? "var(--accent2)" : "var(--danger)"}">${l.delta >= 0 ? "+" : ""}${l.delta}</td>
        <td>${esc(l.reason || "")}</td>
        <td class="mono">${esc(l.created_at || "")}</td>`;
      tb.appendChild(tr);
    });
  } catch (e) { toast("加载流水失败：" + e, true); }
}

/* ---------- API Key ---------- */
async function loadKeys() {
  try {
    const r = await get("/api/admin/keys");
    const tb = $("keyTbody");
    tb.innerHTML = "";
    if (!r.keys || !r.keys.length) { tb.innerHTML = '<tr><td colspan="6" class="empty">暂无 Key，请添加服务端默认 Key</td></tr>'; return; }
    r.keys.forEach(k => {
      const tr = document.createElement("tr");
      tr.innerHTML = `
        <td>${esc(k.name)}${k.is_default ? ' <span class="badge admin">默认</span>' : ""}</td>
        <td class="mono">${esc(k.base_url)}</td>
        <td class="mono">${esc(k.model)}</td>
        <td class="mono">${esc(k.api_key_masked || "***")}</td>
        <td>${k.enabled ? '<span class="badge on">启用</span>' : '<span class="badge off">停用</span>'}</td>
        <td>
          <button class="btn" data-act="${k.enabled ? "disable" : "enable"}" data-id="${k.id}">${k.enabled ? "停用" : "启用"}</button>
          <button class="btn danger" data-act="delete" data-id="${k.id}" data-name="${esc(k.name)}">删除</button>
        </td>`;
      tb.appendChild(tr);
    });
  } catch (e) { toast("加载 Key 失败：" + e, true); }
}

$("keyTbody").addEventListener("click", async (ev) => {
  const btn = ev.target.closest(".btn");
  if (!btn) return;
  const act = btn.dataset.act, id = btn.dataset.id;
  try {
    if (act === "delete") {
      if (!confirm(`确定删除 Key「${btn.dataset.name}」？`)) return;
      await post("/api/admin/keys", { action: "delete", key_id: id });
    } else {
      await post("/api/admin/keys", { action: act, key_id: id });
    }
    loadKeys();
  } catch (e) { toast("操作失败：" + e, true); }
});

$("btnAddKey").addEventListener("click", async () => {
  const body = {
    action: "add",
    name: $("keyName").value.trim() || "默认",
    base_url: $("keyUrl").value.trim(),
    api_key: $("keyVal").value.trim(),
    model: $("keyModel").value.trim()
  };
  if (!body.base_url || !body.api_key || !body.model) { toast("地址 / Key / 模型不能为空", true); return; }
  try {
    await post("/api/admin/keys", body);
    toast("Key 已添加");
    $("keyName").value = ""; $("keyUrl").value = ""; $("keyVal").value = ""; $("keyModel").value = "";
    loadKeys();
  } catch (e) { toast("添加失败：" + e, true); }
});

/* ---------- 站点设置 ---------- */
const SETTING_LABELS = {
  enable_credits: "启用积分（1 开 / 0 关，关闭时生成与评分不扣积分）",
  register_open: "开放注册（1 开 / 0 关）",
  invite_required: "注册需邀请码（1 是 / 0 否）",
  register_credits: "注册赠送积分",
  cost_stage1: "阶段1 拆解消耗积分",
  cost_stage2_per_ep: "阶段2 每集消耗积分",
  cost_stage3: "阶段3 分镜消耗积分",
  cost_stage4: "阶段4 提示词消耗积分",
  cost_score: "评分消耗积分"
};

async function loadSettings() {
  try {
    const r = await get("/api/admin/settings");
    const form = $("settingsForm");
    form.innerHTML = "";
    Object.keys(SETTING_LABELS).forEach(k => {
      const box = document.createElement("div");
      box.innerHTML = `<label style="font-size:12px;color:var(--muted)">${SETTING_LABELS[k]}</label><input data-key="${k}" value="${esc(r.settings[k] || "")}">`;
      form.appendChild(box);
    });
  } catch (e) { toast("加载设置失败：" + e, true); }
}

$("btnSaveSettings").addEventListener("click", async () => {
  const settings = {};
  document.querySelectorAll("#settingsForm input").forEach(inp => {
    settings[inp.dataset.key] = inp.value.trim();
  });
  try {
    await post("/api/admin/settings", { settings });
    toast("设置已保存");
  } catch (e) { toast("保存失败：" + e, true); }
});

/* ---------- 顶部操作 ---------- */
$("btnBack").addEventListener("click", () => { location.href = "/"; });
$("btnLogout").addEventListener("click", async () => {
  try { await post("/api/admin/logout", {}); } catch (e) { /* 忽略 */ }
  showLogin();
});

/* ---------- 管理密码登录 ---------- */
$("btnAdminLogin").addEventListener("click", doAdminLogin);
$("adminPwd").addEventListener("keydown", (ev) => { if (ev.key === "Enter") doAdminLogin(); });

async function doAdminLogin() {
  const pwd = $("adminPwd").value;
  $("loginErr").textContent = "";
  if (!pwd) { $("loginErr").textContent = "请输入管理密码"; return; }
  try {
    await post("/api/admin/login", { password: pwd });
    $("adminPwd").value = "";
    showAdmin();
  } catch (e) {
    $("loginErr").textContent = "登录失败：" + e;
  }
}

/* ---------- 修改管理密码 ---------- */
$("btnChgAdmPwd").addEventListener("click", async () => {
  const oldPwd = $("admOldPwd").value;
  const newPwd = $("admNewPwd").value;
  if (!oldPwd || !newPwd) { toast("请填写原密码与新密码", true); return; }
  try {
    await post("/api/admin/password", { old_password: oldPwd, new_password: newPwd });
    $("admOldPwd").value = "";
    $("admNewPwd").value = "";
    toast("管理密码已修改");
  } catch (e) {
    toast("修改失败：" + e, true);
  }
});

/* ---------- 初始化 ---------- */
checkAuth();
