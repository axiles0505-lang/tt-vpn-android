"use strict";
const byId = id => document.getElementById(id);
const labels = new Map([
  ["none", "Нет подписки"], ["expired", "Подписка закончилась"],
  ["pending_activation", "Ожидается активация"], ["active", "Подписка активна"]
]);
function formatDate(value) {
  if (typeof value !== "string" || !/(Z|[+-]\d\d:\d\d)$/.test(value)) throw Error("date");
  const date = new Date(value);
  if (!Number.isFinite(date.getTime())) throw Error("date");
  return date.toLocaleString("ru-RU");
}
byId("check").addEventListener("click", async () => {
  byId("subscription").hidden = true;
  byId("message").textContent = "Проверяем…";
  byId("check").disabled = true;
  try {
    const response = await fetch("/sample/subscription", {
      headers: {"X-TT-Demo": "read-only", Accept: "application/json"},
      cache: "no-store", credentials: "omit", redirect: "error",
      signal: AbortSignal.timeout(15000)
    });
    if (!response.ok) throw Error("response");
    const result = await response.json();
    if (result.schema_version !== 1 || !labels.has(result.state) ||
        typeof result.can_renew !== "boolean" ||
        ((result.state === "none") !== (result.expires_at === null))) throw Error("schema");
    const serverTime = formatDate(result.server_time);
    const expiry = result.expires_at === null ? null : formatDate(result.expires_at);
    if (expiry !== null && ((result.state === "expired") !==
        (Date.parse(result.expires_at) <= Date.parse(result.server_time)))) throw Error("state");
    byId("state").textContent = labels.get(result.state);
    byId("expiry").textContent = expiry ? "Срок действия: " + expiry : "Тариф не выбран.";
    byId("checked").textContent = "Проверено: " + serverTime;
    byId("renewable").textContent = result.can_renew
      ? "Продление предусмотрено. Реальная оплата ещё не подключена."
      : "Продление недоступно.";
    byId("subscription").hidden = false;
    byId("message").textContent = "Статус обновлён.";
  } catch (_) {
    byId("message").textContent = "Не удалось получить статус. Повторите проверку позже.";
  } finally {
    byId("check").disabled = false;
  }
});
