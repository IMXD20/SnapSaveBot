# SnapSaveBot

Inline photo albums are sent as Telegram Rich Message slideshows. Set
`TELEGRAM_STAGING_CHAT_ID` to the numeric ID of a private staging chat where
the bot can send photos and delete its own messages. Photos are temporarily
sent there to obtain reusable Telegram file IDs, then the staging messages
are deleted. The bot needs access to that chat before handling albums.

Single photos and videos do not require the staging chat.
