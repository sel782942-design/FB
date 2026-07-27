# Telegram Ads Campaign Assistant

A Telegram bot that helps you **prepare** ad campaigns for [ads.telegram.org](https://ads.telegram.org).

## What this bot does NOT do

`ads.telegram.org` has no public API. This bot cannot create, submit, launch,
or manage campaigns on the platform automatically — that would require
automating a login/dashboard session, which violates Telegram's Terms of
Service and risks getting your account restricted. There is no way around
this without Telegram publishing an official Ads API.

## What this bot DOES do

It's a drafting/organizing assistant:

- `/newad` — guided flow to draft a title, text, target link, CPM, and budget
- Validates your draft against ads.telegram.org's rules (character limits,
  link must point to a Telegram chat/bot, not an external site)
- `/myads` — view, mark as launched/paused, or delete saved drafts
- `/budget <cpm> <budget>` — quick reach estimate

Once a draft looks right, you copy the fields into the official
**Create Ad** form on ads.telegram.org yourself (takes a few seconds).

## Setup

1. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```
2. Get a bot token from [@BotFather](https://t.me/BotFather) on Telegram
   (`/newbot`, follow the prompts).
3. Open `bot.py` and replace:
   ```python
   BOT_TOKEN = "PUT_YOUR_BOT_TOKEN_HERE"
   ```
   with your real token. (For anything beyond local testing, load it from
   an environment variable instead of hardcoding it.)
4. Run it:
   ```bash
   python bot.py
   ```
5. Open your bot in Telegram and send `/start`.

## Notes on sending video

Telegram ad units on ads.telegram.org are text + a CTA button (no native
video upload in the standard sponsored-message format). If you're looking
to run **video ads**, that's a different product — Telegram doesn't
currently offer self-serve video ad units through ads.telegram.org.
Third-party networks like AdsGram support video/image creatives across
Telegram Mini Apps, bots, and channels, if that's what you need instead.

## Data

Drafts are stored locally in `ads.db` (SQLite), one row per ad, scoped to
the Telegram user who created it.
