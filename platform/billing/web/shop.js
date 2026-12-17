"use strict";
// Dependencies injected by the host. A browser event can ask for a refresh,
// never change the account. The downloadable preview uses no transport.
function storeTransport(call, telegram) {
  let token;
  const mode = telegram ? "mini" : "web";
  return {
    async login() {
      if (telegram) {
        telegram.ready();
        if (!telegram.initData) throw Error("missing launch");
        token = (await call("/v1/mini/session", {initData: telegram.initData})).token;
      } else {
        token = (await call("/sample/session", {channel: "web"})).token;
      }
      if (!token) throw Error("missing session");
    },
    async read() {
      const result = await call("/v1/me/store", null, token);
      if (result.channel !== mode) throw Error("channel");
      return result;
    },
    async pair() {
      const {code, expires_at} = await call("/v1/me/pair", {}, token);
      const ttl = Date.parse(expires_at) - Date.now();
      if (typeof code !== "string" || !/^[A-Za-z0-9_-]{32}$/.test(code) ||
          !Number.isFinite(ttl) || ttl <= 0) throw Error("code");
      return {code, ttl: Math.min(ttl, 120000)};
    },
    async testDevice() {
      const {code} = await this.pair();
      const device = await call("/v1/device/exchange", {code});
      if (typeof device.token !== "string" || !/^[A-Za-z0-9_-]{43}$/.test(device.token)
          || device.token === token) throw Error("device");
      const feed = await call("/v1/me/feed", null, device.token);
      const rows = feed.trim().split("\n");
      if (!rows.every(row => /^hy2:\/\/synthetic@[a-z]+\.invalid:443#\S+$/.test(row)))
        throw Error("unexpected feed");
      return rows.length;
    },
    async checkout(order) {
      const result = await call("/v1/me/checkout", order, token);
      if (result.url !== undefined) {
        if (!telegram || typeof result.url !== "string" ||
            !/^https:\/\/t\.me\/(?:\$|invoice\/)[a-zA-Z0-9_-]+$/.test(result.url)) {
          throw Error("untrusted invoice");
        }
        // Even a "paid" result from the webview is not a trusted charge.
        await new Promise(resolve => telegram.openInvoice(result.url, () => resolve()));
      }
      return this.read();
    }
  };
}

function offlineAccount(catalog, regions, clock = Date.now) {
  let expiry = 0, pending = false, revision = 0;
  let previous;
  return (channel) => ({
    async login() {},
    async read() {
      const now = clock();
      return {channel, state: !expiry ? "none" : expiry <= now ? "expired" :
        pending ? "pending_activation" : "active", plans: catalog[channel], revision, regions,
        server_time: new Date(now).toISOString(),
        expires_at: expiry ? new Date(expiry).toISOString() : null};
    },
    async checkout(order) {
      const plan = catalog[channel].find(p => p.code === order.code);
      if (previous && previous.request === order.request) {
        if (previous.channel !== channel || previous.code !== order.code ||
            previous.revision !== order.revision) throw Error("retry");
        return this.read();
      }
      if (!plan || (pending && expiry > clock()) || revision !== order.revision) throw Error("conflict");
      previous = {...order, channel};
      revision++;
      expiry = Math.max(expiry, clock()) + plan.days * 86400000;
      pending = true;
      return this.read();
    },
    async verify() {
      pending = false;
      return this.read();
    }
  });
}

if (typeof module !== "undefined") module.exports = {storeTransport, offlineAccount};
