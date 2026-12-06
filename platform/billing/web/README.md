# TT Web local preview

From platform/billing run python3 demo_cabinet.py and open the loopback address printed by the server. Enter the temporary synthetic token printed locally. This displays an expired demo account using the same read-only API contract as the Flutter client. CSS and JS are local; no external CDN or Telegram script. Payment is deliberately disabled.

Do not expose this development server to the Internet, use real credentials, or accept money. Production needs HTTPS, verified independent sign-in, durable storage, merchant onboarding and gateway integration, direct-network reachability tests and applicable policy/legal review. The browser demo currently uses manual synthetic token entry, not real recovery or sign-in.
