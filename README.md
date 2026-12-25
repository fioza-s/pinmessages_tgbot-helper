# Pinhelper

[English](README.md) | [Русский](README_RU.md)

A Telegram bot for groups, supergroups, and channels that cleans up pinned messages. Use `/keep` to add specific messages or posts to a whitelist so they are preserved when `/sync` removes unwanted pins.

The bot's purpose is to clean up pinned messages. Use `/keep` to whitelist selected pins so they are preserved by `/sync`.

## Features

- `/keep` — pin a message or channel post and add it to the whitelist. In groups, use the command as a reply. In channels, provide a post link or forward the post to the bot.
- `/unkeep` — remove a message from the whitelist and unpin it.
- `/sync` — unpin all messages in the chat or channel, then pin only the whitelisted items. This removes unwanted pins while preserving the messages you chose to keep.
- Only messages explicitly marked with `/keep` are added to the whitelist. Manually pinned messages are not unpinned by the bot or added to whitelisted items.
- The whitelist is stored in `data/kept.json` and persists after the bot restarts.

## Commands

### In a group or supergroup
Commands are available to chat administrators only.

| Command | Description |
| --- | --- |
| `/start` | Welcome message and brief instructions |
| `/help` | Detailed help |
| `/keep` | Reply to a message to add it to the whitelist and pin it |
| `/unkeep` | Reply to a message to remove it from the whitelist and unpin it |
| `/list` | Show the whitelist |
| `/sync` | Remove unwanted pins and keep only whitelisted messages pinned |

### In a channel
Commands must be sent to the bot in a private chat. Only channel administrators can use them.

For `/keep` and `/unkeep`, provide a post link. For `/list` and `/sync`, provide a channel link. You can also reply to a forwarded channel post with the command.

| Command | Description |
| --- | --- |
| `/keep post-link` | Add a channel post to the whitelist and pin it |
| `/unkeep post-link` | Remove a post from the whitelist and unpin it |
| `/list channel-link` | Show the channel's whitelist |
| `/sync channel-link` | Remove unwanted pins and keep only whitelisted messages pinned |

Examples:

- `/keep https://t.me/channel_name/123`
- `/sync @channel_name`
- `/list https://t.me/c/1234567890`

For a private channel, use a link to any post or forward a post from that channel to the bot.

### Required permissions

The bot must be an administrator:

- In a group: grant the **Pin Messages** permission.
- In a channel: grant the **Edit Messages** permission. This permission allows the bot to pin and unpin posts.

## Getting Started

1. **Create a bot and get its token.** Open [@BotFather](https://t.me/BotFather) in Telegram, send `/newbot`, and choose a name and username. BotFather will provide a token similar to `123456789:AA...`.

   You can also configure the bot's command menu using `/setcommands`. Select your bot and paste:

   ```
   start - Start the bot and view instructions
   help - Show command help
   keep - Add a message or post to the whitelist
   unkeep - Remove an item from the whitelist and unpin it
   list - Show the whitelist
   sync - Clean up pins and preserve whitelisted messages
   ```

2. **Add the token to `.env`.** The `.env` file has already been created from `.env.example`. Open it and set `BOT_TOKEN=...`.

3. **Run the bot.** Double-click `run.bat`, or run this command from the project directory:

   ```
   .venv\Scripts\python.exe main.py
   ```

   To stop the bot, press `Ctrl+C` in the console.

4. **Add the bot to your group or channel and make it an administrator.** In a group, enable **Pin Messages**. In a channel, enable **Edit Messages**.

   When the bot is added to a channel, it sends a private message to you. Start a private chat with the bot by sending `/start` beforehand; Telegram does not allow bots to message users first. When running the packaged application, the bot must also be an administrator to send you a private message first.

5. **Add the messages you want to preserve to the whitelist.** In a group, reply to each message with `/keep`. In a channel, send `/keep <post link>` to the bot in a private chat, or forward a post and reply to it with `/keep`.

   To remove existing extra pins, run `/sync`. It will leave only whitelisted messages pinned.

## Standalone Application: GUI, Installer, and ZIP Package

The bot can be packaged as a desktop application with a simple Tkinter interface. It includes a bot token field, Start/Stop button, status display, and activity log. Python is not required on the recipient's computer.

- **`dist\pinhelper_setup.exe`** — the Inno Setup installer. It asks where to install the application (default: `C:\Program Files\pinhelper`) and whether to create a desktop shortcut. A Start Menu shortcut is always created. The application can be uninstalled through Windows **Apps & Features** or **Installed Apps**. Administrator privileges (UAC) are required.

  The installer does not include the bot token or whitelist. On first launch, the application asks you to enter the token from @BotFather and saves it to `%LOCALAPPDATA%\pinhelper\.env`.

- **`pinhelper.zip`** in the project root — the portable version. It contains the `pinhelper` folder with `pinhelper.exe` (the same GUI), `.env` (your token; remove this file before sharing the package), `data/kept.json` (the current whitelist), `.env.example`, and `README.txt`.

### How the GUI Works

If a token is present in `.env`, the bot starts automatically when the application opens. The Start and Stop buttons control the bot.

The window has a theme selector with **Dark**, **Light**, and **New Year** (falling snow) themes; the selected theme is saved automatically. The window can be minimized to the system tray. Closing the window keeps the application running in the tray, so the bot continues to work. Right-click the tray icon to access **Open Window**, **Start/Stop Bot**, or **Exit**. Exit stops the bot and closes the application.

Only one instance can run with the same token at a time. If another instance is already running, the log displays `Bot is already running`.

### Data Storage

- In the portable version, data is stored next to `pinhelper.exe`.
- When installed under `Program Files`, regular users cannot write to the application directory. In that case, `.env`, `data/kept.json`, and `data/bot.log` are stored in `%LOCALAPPDATA%\pinhelper`.

**Important:** A bot token can be used by only one running instance at a time. If you start a copy on another computer, the bot will stop receiving updates on the first computer. To run a second instance, create a separate bot with a token from @BotFather.

### Rebuilding the Application

After making changes to the code, rebuild the executable:

```
.venv\Scripts\python.exe -m pip install -i https://pypi.tuna.tsinghua.edu.cn/simple pyinstaller
.venv\Scripts\python.exe -m PyInstaller --noconfirm --clean --windowed --onefile --name pinhelper --distpath dist --workpath build --specpath build gui.py
```

Then place `dist\pinhelper.exe` in `dist\pinhelper\` alongside `.env`, `README.txt`, and `data\kept.json`. Update `pinhelper.zip` and rebuild the installer using Inno Setup 6:

```
"%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" installer.iss
```

## Troubleshooting

- **“BOT_TOKEN is missing or does not look valid.”** Make sure `.env` is located next to `main.py` and that the token was copied in full, without spaces or quotation marks.
- **“Telegram rejected BOT_TOKEN.”** The token is incorrect or has been revoked. Get a new one from @BotFather using `/revoke` and update `.env`.
- **The bot does not receive commands in a group.** In groups, commands may be sent as `/keep@bot_username` (Telegram adds the username when you select the command from the menu). Commands are available only to administrators. If Privacy Mode is enabled, commands should still be delivered. To disable it for reliability, open @BotFather, send `/setprivacy`, select your bot, and choose `Disable`. Bots with administrator privileges receive all messages regardless.
- **“Make me an administrator with the Pin Messages permission.”** Open the group settings, go to Administrators, select the bot, and enable **Pin Messages**.
- **The bot cannot pin a channel post.** In the channel settings, go to Administrators, select the bot, and enable **Edit Messages**. Make sure the bot is added to the channel itself, not just its discussion group.
- **Channel commands do not work.** Telegram does not allow bots to receive commands sent directly in a channel. Manage the channel through a private chat with the bot.
- **Error involving `data/kept.json`.** The bot refuses to start with an empty whitelist if the file is invalid, to avoid accidentally unpinning messages. Fix the file manually or delete it to start with a clean list.

## Limitations

- The Telegram Bot API cannot retrieve the complete list of pinned messages in a chat. Therefore, `/sync` unpins everything and then pins only the saved whitelisted items. `/unkeep` removes a single item. Only items explicitly marked with `/keep` are added to whitelisted items. Manually pinned messages are not automatically added to whitelisted items.
- In channels, commands are sent through a private chat with the bot using post links or forwarded posts. For a private channel without a public post link, forward a post to the bot and reply to it with the command.
- Each running bot instance uses one `data/kept.json` file. Do not run two instances with the same token at the same time.

## Developer Notes

- `main.py` — loads configuration, starts polling, and configures the command menu. If no token is provided, it prompts for one in the console. It prevents multiple instances and supports running from a packaged `.exe`. The `.env` and `data/` directories are stored next to the executable, or in `%LOCALAPPDATA%\pinhelper` if the executable is in `Program Files` or the directory is not writable. Supports file logging through `BOT_LOG_FILE` and the `--run-bot` mode for the GUI child process.
- `gui.py` — Tkinter control window with token field, Start/Stop buttons, status, log, theme selector (Dark, Light, New Year with falling snow), and system tray icon (pystray + Pillow). The tray menu includes Open Window, Start/Stop Bot, and Exit. Closing the window minimizes it to the tray. The bot runs as a child process (`sys.executable --run-bot` in the packaged executable), and the process tree is stopped on exit.
- `installer.iss` — Inno Setup 6 installer script (`pinhelper_setup.exe`).
- `handlers.py` — command handlers, pinning and unpinning logic, and welcome message when the bot is added to a chat.
- `links.py` — parses Telegram links to channels and posts (`t.me/...`, `@...`, `-100...`).
- `storage.py` — `KeepStore`: atomic JSON writes and strict validation when reading the file.
- `test_bot.py` — tests for storage and handler logic (requires `aiogram` from `.venv`):

  ```
  .venv\Scripts\python.exe -m unittest -v test_bot
  ```

The `.venv` environment is already set up and dependencies are installed. If you need to reinstall them on this machine (`pypi.org` is not accessible), use the mirror:

```
.venv\Scripts\python.exe -m pip install -i https://pypi.tuna.tsinghua.edu.cn/simple -r requirements.txt
```

## Environment Variables (`.env`)

- `BOT_TOKEN` — required. Enter it in the application's **Bot Token** field on first launch.
- `DATA_PATH` — path to `data/kept.json`; defaults to a path relative to the installation directory.
- `LOG_LEVEL` — logging level; defaults to `INFO`.
