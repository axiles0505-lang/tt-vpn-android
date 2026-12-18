"use strict";
(() => {
  const ui = id => document.getElementById(id);
  const channel = document.body.dataset.channel, mini = channel === "mini";
  let token = "", busy = false;
  ui("channel").textContent = mini ? "Telegram Mini App" : "Сайт";
  function unauth(message) {
    token = ""; ui("account").hidden = true; ui("gate").hidden = mini; ui("message").textContent = message;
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
    ui("state").textContent = state.requested ? "Заявка получена" : "Приглашение принято";
    ui("info").textContent = state.requested ? "Заявка сохранена. Пока она рассматривается, повторять её не нужно."
      : "Кабинет открыт. Чтобы запросить доступ для одного тестового устройства, оставьте заявку.";
    ui("expires").textContent = "Участие в пилоте до " +
      new Date(state.expires * 1000).toLocaleString("ru-RU") + ".";
    ui("submitRequest").hidden = state.requested; ui("cancel").hidden = !state.requested;
  }
  async function run(work, failText) {
    if (busy) return;
    busy = true; document.querySelectorAll("button").forEach(b=>b.disabled=true);
    try { await work(); }
    catch (err) {
      if (err.status === 403) unauth(failText ?? (mini ? "Сеанс завершён. Откройте Mini App заново из Telegram." : "Сеанс завершён. Для нового входа нужен новый код."));
      else ui("message").textContent = "Кабинет временно недоступен. Статус можно проверить позже.";
    } finally { busy = false; document.querySelectorAll("button").forEach(b=>b.disabled=false); }
  }
  ui("entry").addEventListener("submit", e => {
    e.preventDefault(); const invite = ui("invite").value.trim(); ui("invite").value = "";
    void run(async()=>{ await api("enter",{invite}); show(await api("status")); },
      "Код не принят. Проверьте приглашение или запросите новый код.");
  });
  for (const [id,action] of [["submitRequest","request"],["cancel","cancel"],["refresh","status"]]) {
    ui(id).addEventListener("click",()=>void run(async()=>show(await api(action, action==="status" ? undefined : {}))));
  }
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
