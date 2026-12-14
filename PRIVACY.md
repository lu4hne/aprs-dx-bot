# Privacy Policy — APRS DX Alerts Bot

**Last updated:** 2026-12-14

**APRS DX Alerts** is a free, open-source Amateur Radio utility that monitors public **APRS-IS** traffic and sends Telegram notifications when a monitored IGate or Digipeater receives distant RF stations.

## Data We Store
To provide alerts, the bot stores only the minimum configuration required in a local SQLite database:
- Your Telegram **chat ID** (private chat or group ID)
- Your selected **monitored APRS node callsigns**, minimum distance threshold, RF mode, cooldown, language (`en`/`es`), and distance units (`km`/`mi`)
- Publicly broadcast **APRS-IS node coordinates** and recent DX station callsigns/distances (automatically purged after 30 days)

## Data We Do Not Collect
- We do **not** read or store regular group chat messages (Telegram privacy mode enabled).
- We do **not** sell, rent, or share any user data with third parties.
- We do **not** use ads, trackers, or analytics.

## Data Deletion
You can stop all monitoring and remove your subscriptions at any time using `/unfollow <NODE>` for each node and blocking/removing the bot.

## Source Code & Contact
This bot is open source: https://github.com/lu4hne/aprs-dx-bot  
Maintained by **LU4HNE**.
