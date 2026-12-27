# SnapSaveBot

Inline photo albums are sent as Telegram Rich Message slideshows. The bot
uploads the photos to Telegram without sending them to a staging chat.

Send public Instagram, TikTok, or X post links in private chat or inline mode.
X supports photos and videos from `x.com` and `twitter.com`. The bot tries X's
embed endpoint first and uses FxTwitter when the embed endpoint has no usable
media. Inline mode shows the first video in video posts and a slideshow for
photo-only albums.

## Configuration

Set these environment variables in your deployment before starting the bot:

- `API_ID` and `API_HASH`: your Telegram API credentials from https://my.telegram.org.
- `BOT_TOKEN`: the bot token from @BotFather.

For local use, install the requirements and create a `.env` file in the project
directory with these three variables, then run `python main.py`. Existing
environment variables take precedence over values in `.env`. Configure the same
variables in your hosting provider's secret settings for deployment.

If a token has been exposed, revoke it in @BotFather and update your deployment
with the replacement. Removing it from the current files does not remove it
from Git history. Never commit credentials or share session files.
