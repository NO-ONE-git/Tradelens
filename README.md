# TradeLens

Daily BUY/SELL signals for gold, stocks, forex and crypto, on a web page and in Telegram.
It places no trades. Not financial advice.

## Setup
1. Make a new public GitHub repo named `tradelens`.
2. Add `index.html`, `watcher.py`, `data.json`, `README.md` and `.github/workflows/watch.yml`
   (on a phone: Add file, Create new file, type that full path as the name, paste the contents).
3. In Telegram, message @BotFather, send /newbot and copy the token. Send your new bot a message,
   then open https://api.telegram.org/bot<TOKEN>/getUpdates and copy the chat "id".
4. Repo Settings, Secrets and variables, Actions: add TELEGRAM_TOKEN and TELEGRAM_CHAT_ID.
5. Settings, Pages: Deploy from a branch, main, / (root).
6. Actions tab, TradeLens watcher, Run workflow.

The first run fills the website and sends no alerts. Alerts start with the next new signal.
