# DotaRelay

A native Wayland translator for Dota 2 on KDE Plasma 6. The PySide6 window and Qt layer-shell HUD share no X11 or Tk dependency. This is a separate Linux fork of the MIT-licensed Dota Chat Translator. Its GSI parser, online translators, glossary and parts of the KDE helper come from the local Rucerdo port.

## Run

Launch **DotaRelay** from KDE or run `./run` here. This machine already has a Dota Game State Integration configuration pointing to 127.0.0.1 port 53123. The app leaves that file alone.

- To try it while the original translator runs, choose **Preview overlay** or **Translate sample**. A busy port puts DotaRelay into preview with shortcuts disabled. `./run --preview` forces preview and does not persist settings.
- To switch, close the original translator and click **Connect**. The next heartbeat can take about 30 seconds. To revert, quit DotaRelay and reopen the original.
- Open team or all chat in Dota, type a message, tap Ctrl+Enter or Ctrl+F8 and release both keys. DotaRelay edits the current draft. Press Enter to send it. **Send after verification** opts into automatic sending. Team language uses the most common detected foreign language for this match and falls back to Russian.
- Keep Dota focused. Avoid typing or changing the clipboard during translation. The helper verifies the focused Dota process and draft, but cannot inspect which in-game text field is open. Use only in chat. Plain text or a PNG image is restored on a best-effort basis. Clipboard managers may retain intermediate text. A draft operation expires after eight seconds.
- The sample field always translates into **Read in**. It never sends game input.

## Privacy and performance

Online mode uses Google with MyMemory as fallback. It sends message text to those services. Offline mode uses a small built-in English/Russian phrasebook, then optionally imports Argos Translate with separately installed local models. No model weights are bundled. Unavailable translations show the original. History is opt-in and stored in `$XDG_DATA_HOME/DotaRelay` (normally `~/.local/share/DotaRelay`). Turning history off stops new writes. It does not delete prior records.

Portrait capture is off by default. When enabled, Spectacle temporarily writes the focused window to a private runtime folder. A separate worker crops and caches all ten top-bar portraits for later messages, then the temporary file is removed. Focus is checked before and after capture. Fast window changes can still capture another window temporarily. This implementation assumes the standard centered HUD. When a portrait arrives after its translation, the feed and visible overlay update in place. The settings panel reports the number of captured portraits. No persistent screen stream is opened.

## Development

- System Python 3 with PySide6, Pillow and requests. KDE Plasma Wayland with wl-clipboard. Spectacle is optional.
- Qt 6 Widgets and D-Bus, KWaylandClient, KF6GlobalAccel, LayerShellQt, pkg-config and a C++20 compiler. `./build` compiles the helper. The launcher rebuilds it when needed. Run `./install-launcher` again after moving the folder.
- `python -m unittest -v` uses an ephemeral loopback port and simulated drafts. No game input or external translation requests.
- `app/main.py` owns the UI, bounded translation queue and history. `app/bridge.py` manages the helper and clipboard. `app/kde.cpp` handles focus, shortcut release, input and HUD rendering. `app/engine.py` contains draft verification, portrait crops and offline routing.
- Before enabling automatic sending, test team and all chat in a private lobby with auto-send disabled. Confirm draft replacement, focus cancellation, overlay position and clipboard behavior on the actual game.
