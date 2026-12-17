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
