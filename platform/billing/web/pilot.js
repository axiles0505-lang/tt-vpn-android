"use strict";
(() => {
  const ui = id => document.getElementById(id);
  const channel = document.body.dataset.channel, mini = channel === "mini";
  let token = "", busy = false, resumePending = false, wasHidden = document.hidden;
  ui("channel").textContent = mini ? "Telegram Mini App" : "Сайт";
  function unauth(message) {
    resumePending = false; token = ""; ui("account").hidden = true; ui("gate").hidden = mini; ui("message").textContent = message;
  }
  async function api(action, data) {
    const headers = {};
    if (mini && token) headers.Authorization = "Bearer " + token;
    if (data !== undefined) headers["Content-Type"] = "application/json";
    const response = await fetch("/pilot/api/" + channel + "/" + action, {
      method: data === undefined ? "GET" : "POST", headers,
      body: data === undefined ? undefined : JSON.stringify(data),
      credentials: mini ? "omit" : "same-origin", cache: "no-store", redirect: "error"
    });
    if (!response.ok) {
      const error = new Error("api"); error.status = response.status; throw error;
    }
    return response.json();
  }
  function show(state) {
    ui("gate").hidden = true; ui("account").hidden = false; ui("message").textContent = "";
    const copy = {
      pending: ["Заявка получена", "Заявка сохранена. Пока она рассматривается, повторять её не нужно."],
      approved: ["Заявка одобрена", "Организатор принял устройство на проверку. VPN-профиль ещё не выдан."],
      retry: ["Заявка возвращена", "Уточните у организатора, какое устройство участвует в пилоте. После этого заявку можно отправить заново."]
    }[state.review] || ["Приглашение принято", "Кабинет открыт. Чтобы запросить доступ для одного тестового устройства, оставьте заявку."];
    ui("state").textContent = copy[0]; ui("info").textContent = copy[1];
    ui("expires").textContent = "Участие в пилоте до " +
      new Date(state.expires * 1000).toLocaleString("ru-RU") + ".";
    ui("submitRequest").textContent = state.review === "retry" ? "Отправить заново" : "Оставить заявку";
    ui("submitRequest").hidden = state.requested && state.review !== "retry"; ui("cancel").hidden = !state.requested;
  }
  async function run(work, failText) {
    if (busy) return;
    busy = true; document.querySelectorAll("button").forEach(b=>b.disabled=true);
    try { await work(); }
    catch (err) {
      if (err.status === 403) unauth(failText ?? (mini ? "Сеанс завершён. Откройте Mini App заново из Telegram." : "Сеанс завершён. Для нового входа нужен новый код."));
      else ui("message").textContent = "Кабинет временно недоступен. Статус можно проверить позже.";
    } finally {
      busy = false; document.querySelectorAll("button").forEach(b=>b.disabled=false);
      refreshOnReturn();
    }
  }
  // Coalesce returns during a manual action; do not renew or replay login or mutations.
  function refreshOnReturn() {
    if (!resumePending || busy || document.hidden) return;
    resumePending = false;
    if (!ui("account").hidden) void run(async()=>show(await api("status")));
  }
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) { wasHidden = true; return; }
    if (!wasHidden) return;
    wasHidden = false;
    if (!ui("account").hidden) { resumePending = true; refreshOnReturn(); }
  });
  ui("entry").addEventListener("submit", e => {
    e.preventDefault(); const invite = ui("invite").value.trim(); ui("invite").value = "";
    void run(async()=>{ await api("enter",{invite}); show(await api("status")); },
      "Код не принят. Проверьте приглашение или запросите новый код.");
  });
  for (const [id,action] of [["submitRequest","request"],["cancel","cancel"]]) {
    ui(id).addEventListener("click",()=>void run(async()=>show(await api(action, {}))));
  }
  ui("refresh").addEventListener("click",()=>void run(async()=>{
    ui("refresh").textContent = "Проверяем…";
    ui("message").textContent = "";
    try {
      show(await api("status"));
      ui("message").textContent = "Статус проверен: " + ui("state").textContent + ".";
    } finally { ui("refresh").textContent = "Обновить"; }
  }));
  ui("logout").addEventListener("click",()=>void run(async()=>{await api("logout",{}); unauth("Вы вышли из кабинета.");}));
  if (mini) {
    const app = window.Telegram?.WebApp;
    if (typeof app?.ready === "function") app.ready();
    if (!app?.initData) { unauth("Откройте Mini App из приглашённого аккаунта Telegram."); return; }
    void run(async()=>{token = (await api("enter",{initData:app.initData})).token; show(await api("status"));},
      "Вход не подтверждён. Откройте Mini App заново из приглашённого аккаунта.");
  } else {
    void run(async()=>show(await api("status")), "");
    ui("gate").hidden = false;
  }
})();
