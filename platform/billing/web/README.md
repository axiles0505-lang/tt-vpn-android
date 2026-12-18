# TT Web local preview

From `platform/billing`, run `python3 -B demo_cabinet.py` and open the loopback address it prints. Select **Проверить подписку** to view the expired synthetic account. The preview loads CSS, JavaScript and the TT logo locally. It requires no credentials or payment.

Only the standalone demo serves `GET /sample/subscription`. The response is a fixed synthetic example of the subscription status schema. The separate `/v1/me/subscription` API still requires a valid bearer session. Tests that supply an explicit credential disable the sample endpoint.

Run `python3 -B cabinet_browser_check.py` with Playwright and Chrome for keyboard, outage and retry checks at two screen widths. For the interactive store and Android pairing, use [the isolated storefront instructions](../SHOP.md). Keep both servers on loopback and use synthetic data only.
