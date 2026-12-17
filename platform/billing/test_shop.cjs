"use strict";
const assert = require("node:assert/strict");
const {storeTransport, offlineAccount} = require("./web/shop.js");
async function run() {
  let opened = 0, ready = 0, invoice = "https://t.me/$synthetic";
  const sdk = {initData:"signed-fixture", ready() { ready++; }, openInvoice(url, callback) {
    opened++; assert.equal(url, invoice); callback("paid");
  }};
  const fromServer = {state:"none", channel:"mini"};
  const mini = storeTransport(async (path, body, token) => {
    if (path === "/v1/mini/session") {
      assert.deepEqual(body, {initData: sdk.initData});
      return {token:"example"};
    }
    assert.equal(token, "example");
    if (path === "/v1/me/checkout") return {url:invoice};
    assert.equal(path, "/v1/me/store");
    return fromServer;
  }, sdk);
  await mini.login();
  assert.equal(ready, 1);
  assert.equal((await mini.checkout({})).state, "none");
  for (invoice of ["https://t.me.bad.invalid/$test", "https://t.me/$test?malformed", "bad"]) {
    await assert.rejects(mini.checkout({}));
  }
  assert.equal(opened, 1);
  for (const host of [null, sdk]) {
    const code = "c".repeat(32), device = "d".repeat(43);
    let response = "hy2://synthetic@ams.invalid:443#AMS";
    const transport = storeTransport(async (path, body, token) => {
      if (path === (host ? "/v1/mini/session" : "/sample/session")) return {token:"cabinet"};
      if (path === "/v1/me/pair") {
        assert.equal(token, "cabinet");
        assert.deepEqual(body, {});
        return {code, expires_at: new Date(Date.now()+90000).toISOString()};
      }
      if (path === "/v1/device/exchange") {
        assert.equal(token, undefined);
        assert.deepEqual(body, {code});
        return {token:device};
      }
      assert.equal(path, "/v1/me/feed");
      assert.equal(token, device);
      return response;
    }, host);
    await transport.login();
    const issued = await transport.pair();
    assert.ok(issued.code === code && issued.ttl > 0 && issued.ttl <= 90000);
    assert.equal(await transport.testDevice(), 1);
    response = "";
    await assert.rejects(transport.testDevice(), /unexpected feed/);
  }
  let now = Date.UTC(2026, 11, 17);
  const plans = [{code:"d30", days:30}];
  const connect = offlineAccount({mini:plans, web:plans}, [], () => now);
  const web = connect("web"), app = connect("mini");
  const order = {code:"d30", revision:0, request:"a"};
  assert.equal((await web.checkout(order)).state, "pending_activation");
  assert.equal((await web.checkout(order)).revision, 1);
  await assert.rejects(app.checkout(order));
  assert.equal((await app.verify()).state, "active");
  const next = await app.checkout({...order, request:"b", revision:1});
  assert.equal(Date.parse(next.expires_at), now + 60 * 86400000);
  await web.verify();
  now += 60 * 86400000;
  assert.equal((await app.read()).state, "expired");
}
run().catch(error => { console.error(error); process.exitCode = 1; });
