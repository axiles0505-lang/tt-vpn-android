"use strict";
const el = id => document.getElementById(id);
const show = (id, yes) => { el(id).hidden = !yes; };
const text = (id, value) => { el(id).textContent = value; };
const make = (name, value, cls) => {
  const part = document.createElement(name);
  if (value) part.textContent = value;
  if (cls) part.className = cls;
  return part;
};
const day = 86400000;
const portable = document.body.dataset.mode === "offline";
const embedded = document.body.dataset.mode === "telegram";
const preview = portable ? offlineAccount(window.sample.plans, window.sample.regions) : null;
const sessions = new Map();
let busy = false, channel, client, snapshot, selected, retry;
const date = value => new Date(value).toLocaleDateString("ru-RU", {
  day: "numeric", month: "long", year: "numeric"
}).replace(/\s*г\.$/, "");
function money(amount, currency) {
  return Math.round(currency === "RUB" ? amount / 100 : amount).toLocaleString("ru-RU") +
    (currency === "RUB" ? " ₽" : " ★");
}
function price(plan) { return money(plan.amount_minor, plan.currency); }

async function call(path, body, token) {
  const feed = path === "/v1/me/feed";
  const headers = {Accept: feed ? "text/plain" : "application/json"};
  if (body) headers["Content-Type"] = "application/json";
  if (token) headers.Authorization = "Bearer " + token;
  const response = await fetch(path, {
    method: body ? "POST" : "GET", headers, credentials: "omit", cache: "no-store",
    redirect: "error", signal: AbortSignal.timeout(12000),
    body: body ? JSON.stringify(body) : undefined
  });
  if (!response.ok) throw Error(String(response.status));
  return feed ? response.text() : response.json();
}

async function connection(mode) {
  if (sessions.has(mode)) return sessions.get(mode);
  let service;
  if (preview) {
    service = preview(mode);
  } else {
    let tg = null;
    if (embedded) {
      tg = window.Telegram?.WebApp;
      if (!tg || mode !== "mini") throw Error("Telegram required");
    } else if (mode === "mini") {
      const fixture = await call("/sample/session", {channel: "mini"});
      tg = {initData: fixture.initData, ready() {}};
    }
    service = storeTransport(call, tg);
  }
  await service.login();
  sessions.set(mode, service);
  return service;
}

async function run(action) {
  if (busy) return;
  busy = true;
  show("reload", false);
  text("notice", "");
  ["pay","check","web","mini","reload"].forEach(id => { el(id).disabled = true; });
  try {
    await action();
  } catch (e) {
    if (["401", "403"].includes(e.message)) sessions.delete(channel);
    if (e.message === "409") retry = undefined;
    show("account", false);
    show("reload", true);
    text("title", "Статус не подтверждён");
    show("locations", false);
    text("subtitle", "Проверьте подписку ещё раз, прежде чем создавать новый заказ.");
    text("notice", e.message === "409" ?
      "Возможно, уже открыт другой заказ. Обновите статус или повторите через 10 минут." :
      "Не удалось получить ответ. Не повторяйте оплату.");
  } finally {
    busy = false;
    ["pay","check","web","mini","reload"].forEach(id => { el(id).disabled = false; });
  }
}

function switchTo(mode) {
  run(async () => {
    channel = mode;
    document.body.classList.toggle("mini", mode === "mini");
    ["web","mini"].forEach(id => el(id).setAttribute("aria-pressed", String(mode === id)));
    client = await connection(mode);
    draw(await client.read());
  });
}

function draw(next) {
  if (next.channel !== channel || !["none","expired","pending_activation","active"].includes(next.state)
      || !Number.isInteger(next.revision) || !Array.isArray(next.plans) || !next.plans.length
      || next.plans.some(p => p.currency !== (channel === "web" ? "RUB" : "XTR"))
      || !Number.isFinite(Date.parse(next.server_time)) ||
      (next.state !== "none" && !Number.isFinite(Date.parse(next.expires_at)))) throw Error("bad state");
  snapshot = next;
  if (retry && retry.revision !== next.revision) retry = undefined;
  const active = next.state === "active";
  const waiting = next.state === "pending_activation";
  const renewing = active || next.state === "expired";
  text("eyebrow", channel === "web" ? "Демо · Android" : "Демо · Telegram Mini App");
  text("title", {none:"Подписка TT VPN", active:"Подписка активна",
    pending_activation:"Ждём активации", expired:"Срок истёк"}[next.state]);
  text("subtitle", active ? "Демо-доступ до " + date(next.expires_at) + ". При продлении оставшиеся дни сохранятся." :
    waiting ? "Заказ принят. Проверим, готов ли доступ." :
    next.state === "expired" ? "Новый срок начнётся после подтверждения оплаты." :
    channel === "web" ? "Одна подписка для сайта и Telegram. Продлевайте вручную, без автосписаний." :
    "Выберите срок и оплатите разово в Telegram Stars. Автопродления нет.");
  text("regionTitle", next.regions.length === 2 ? "Две страны" : "Посмотреть серверы");
  document.querySelectorAll(".flag").forEach(f => {
    f.hidden = !next.regions.some(region => f.classList.contains(region.id));
  });
  text("termTitle", renewing ? "Продление подписки" : "Срок подписки");
  text("orderTitle", renewing ? "Продление" : "Ваш заказ");
  text("pay", renewing ? "Продлить в демо" : "Оформить в демо");
  text("method", channel === "web" ? "На сайте" : "Telegram Stars");
  text("accessText", portable ? "Автономное демо. Доступны инструкции." :
    "Для тестового приложения доступен одноразовый код. VPN не запускается.");
  show("account", true);
  show("locations", true);
  show("waiting", waiting);
  const available = next.regions.length > 0;
  show("offer", !waiting && available);
  if (!available && !waiting) {
    text("notice", active ?
      "Свободных серверов сейчас нет. Подписка сохранена. Обновите статус позже." :
      "Свободных серверов сейчас нет. Оформление временно приостановлено.");
    show("reload", true);
  }
  show("connected", active && available);
  if (waiting || !available) return;
  el("plans").replaceChildren();
  const base = next.plans[0];
  const currentCode = next.plans.some(p => p.code === selected?.code) ? selected.code : base.code;
  for (const plan of next.plans) {
    const row = make("label", "", "plan");
    const radio = make("input");
    radio.type = "radio";
    radio.name = "term";
    radio.value = plan.code;
    const desc = make("span");
    const name = make("strong", plan.days + " дней");
    const savings = Math.round(100 * (1 - plan.amount_minor / plan.days * base.days / base.amount_minor));
    if (savings > 0) name.append(make("span", "−" + savings + "%", "saving"));
    const perDay = money(plan.amount_minor / plan.days, plan.currency);
    desc.append(name, make("span", "≈ " + perDay + " в день", "sub"));
    row.append(radio, desc, make("strong", price(plan), "price"));
    el("plans").append(row);
    radio.addEventListener("change", () => select(plan));
    if (plan.code === (currentCode || base.code)) {
      radio.checked = true;
      select(plan);
    }
  }
}

function select(plan) {
  selected = plan;
  text("term", plan.days + " дней");
  const base = Math.max(Date.parse(snapshot.server_time), Date.parse(snapshot.expires_at) || 0);
  text("until", date(base + plan.days * day));
  text("total", price(plan));
}

function dialog(title, confirm = false) {
  text("sheetTitle", title);
  const target = el("content");
  target.replaceChildren();
  show("actions", confirm);
  el("sheet").showModal();
  return target;
}
function help() {
  const target = dialog("Вопросы и ответы");
  const entries = [
    ["С меня спишут деньги?", "Нет. Все суммы и события условные. Реальные серверы и оплата отключены."],
    ["Как продлить подписку?", "Выберите срок и подтвердите заказ в демо. Оставшиеся дни сохраняются. После истечения срок отсчитывается от нового заказа."],
    ["Как проверяется доступ?", "Сначала учитывается оплата, затем проверяется активация. Если заказ уже принят, не повторяйте оплату."],
    ["Где мои данные?", portable ? "Оба режима используют один тестовый аккаунт в этой вкладке. При перезагрузке всё сбросится." :
      "Тестовый аккаунт хранится на локальном стенде. Данные не отправляются в банк или Telegram."],
    ["Как рассчитана скидка?", "Сравниваем стоимость дня с периодом 30 дней до округления. Процент и цена дня округлены."],
    ["Как получить помощь?", "В тестовой версии обращения не отправляются. Тестовая команда бота — /paysupport. Не отправляйте пароли и ссылки подписки."]
  ];
  for (const [q, a] of entries) {
    const item = make("details");
    item.append(make("summary", q), make("p", a));
    target.append(item);
  }
}
el("help").onclick = el("support").onclick = help;
el("locations").onclick = () => {
  const target = dialog("Серверы для пилота");
  for (const item of snapshot?.regions || []) {
    const row = make("div", "", "where");
    row.append(make("span", "", "flag " + item.id), make("span", item.country + " · " + item.city));
    target.append(row);
  }
  target.append(make("p", "Это тестовый список. Доступность узлов и скорость сети ещё не проверены."));
};
el("how").onclick = () => {
  const target = dialog("Подключение в TT VPN");
  if (!portable) {
    const issue = make("button", "Получить код для Android", "primary");
    const field = make("code");
    const sheet = el("sheet");
    let timer, closed = false;
    const clear = () => {
      clearTimeout(timer);
      field.textContent = "";
    };
    const hide = () => { if (document.hidden && sheet.open) sheet.close(); };
    document.addEventListener("visibilitychange", hide);
    sheet.addEventListener("close", () => {
      closed = true;
      clear();
      document.removeEventListener("visibilitychange", hide);
    }, {once: true});
    const test = make("button", "Проверить передачу серверов", "outline");
    const result = make("p");
    result.setAttribute("role", "status");
    target.append(make("p", "На изолированном стенде откройте «Подписки» → «Код TT VPN · демо». Код действует до двух минут. Новый код или проверка заменит предыдущий доступ."), issue, field, result,
      make("strong", "Имитация в браузере"), test);
    issue.onclick = async () => {
      clear();
      issue.disabled = test.disabled = true;
      result.textContent = "Получаем код…";
      try {
        const {code, ttl} = await client.pair();
        if (closed || !sheet.open || document.hidden) return;
        field.textContent = "TT-" + code;
        result.textContent = "Введите код на тестовом устройстве. Не пересылайте его.";
        timer = setTimeout(() => {
          clear();
          result.textContent = "Срок кода истёк. Запросите новый.";
        }, ttl);
      } catch (error) {
        result.textContent = error.message === "503" ?
          "Список серверов временно недоступен. Повторите позже." :
          "Код не получен. Проверьте статус подписки.";
      } finally {
        issue.disabled = test.disabled = false;
      }
    };
    test.onclick = async () => {
      clear();
      issue.disabled = test.disabled = true;
      result.textContent = "Проверяем одноразовый код…";
      try {
        const count = await client.testDevice();
        result.textContent = "Тест пройден. Получено профилей — " + count + ". VPN выключен в этом тесте.";
      } catch {
        result.textContent = "Передача не подтверждена. Обновите статус подписки и повторите проверку.";
      } finally {
        issue.disabled = test.disabled = false;
      }
    };
  }
  if (portable) target.append(make("p","Демо не выдаёт действующую ссылку. Для подключения понадобится подписка от сервера."),
    make("strong","В приложении на Android"),
    make("p","Нажмите «+» и добавьте подписку по ссылке или QR-коду. Проверьте список серверов и подтвердите импорт."),
    make("p","Выберите сервер и нажмите кнопку подключения. Не передавайте ссылку или QR-код другим людям."));
};
el("pay").onclick = () => {
  const target = dialog("Подтвердите заказ", true);
  target.append(make("strong", el("term").textContent + " · " + price(selected)),
    make("p", "Доступ до " + el("until").textContent + ". Разовая оплата, без автопродления."),
    make("p","Тестовый режим. Деньги и звёзды не спишутся. Доступ к реальным серверам не выдаётся."));
};
el("close").onclick = el("cancel").onclick = () => el("sheet").close();
el("confirm").onclick = () => {
  el("sheet").close();
  run(async () => {
    if (!retry || retry.code !== selected.code || retry.channel !== channel) {
      retry = {request: Array.from(crypto.getRandomValues(new Uint8Array(16)),
        b => b.toString(16).padStart(2,"0")).join(""), channel,
        revision: snapshot.revision, code: selected.code};
    }
    const {request, code, revision} = retry;
    const next = await client.checkout({request, code, revision});
    draw(next);
    if (revision === next.revision) {
      show("offer",false);
      text("notice","Подтверждения оплаты пока нет. Проверьте статус перед повторным заказом.");
      show("reload",true);
    }
    window.scrollTo(0,0);
  });
};
el("check").onclick = () => run(async () => {
  draw(await (preview ? client.verify() : client.read()));
  if (snapshot.state === "pending_activation") text("notice", "Активация ещё не подтверждена.");
  window.scrollTo(0,0);
});
el("web").onclick = () => switchTo("web");
el("mini").onclick = () => switchTo("mini");
el("reload").onclick = () => switchTo(channel);
for (let i = 0; i < 50; i++) {
  const line = document.createElementNS("http://www.w3.org/2000/svg","path");
  const t = i / 49;
  line.setAttribute("d", "M0 " + (150 + 134*t) + " C142 " + (236 - 190*t) +
    " 236 " + (15 + 158*t) + " 339 97 S452 " + (63 + 215*t) +
    " 519 168 S611 " + (78 - 106*t) + " 715 " + (21 + 116*t));
  line.setAttribute("opacity", .22 + .44 * t);
  el("lines").append(line);
}
if (embedded) document.querySelector(".switch").hidden = true;
switchTo(embedded || location.pathname === "/mini" ? "mini" : "web");
