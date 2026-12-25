# SnapSaveBot

Inline photo albums are sent as Telegram Rich Message slideshows. The bot
uploads the photos to Telegram without sending them to a staging chat.

## Configuration

Set these environment variables in your deployment before starting the bot:

- `TELEGRAM_API_ID` and `TELEGRAM_API_HASH`: your Telegram API credentials from https://my.telegram.org.
- `TELEGRAM_BOT_TOKEN`: the bot token from @BotFather.

For local PowerShell use, set `$env:TELEGRAM_API_ID`, `$env:TELEGRAM_API_HASH`,
and `$env:TELEGRAM_BOT_TOKEN` in the shell before running `python main.py`.
Configure the same variables in your hosting provider's secret settings for
deployment. The bot does not automatically load `.env` files.

If a token has been exposed, revoke it in @BotFather and update your deployment
with the replacement. Removing it from the current files does not remove it
from Git history. Never commit credentials or share session files.
