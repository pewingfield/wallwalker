# Changelog

Each release's notes on GitHub come from its section here.

## 1.0.33

- **No more going dark on the way out of a game.** Windows' "busy" signal on its own flickers on for a few seconds outside games, and stayed on for about 40 seconds while Fortnite was closing, which turned the fans and RAM off just as you left. On its own it now has to hold for a minute. A game covering a whole monitor (borderless, like Fortnite), exclusive fullscreen and presentations still hand over after 3 seconds.
- When a newly focused window is nearly monitor-sized but isn't counted as fullscreen, the log says so once with its size, to track down games that don't get detected.

## 1.0.32

- **Razer comes back by itself after Synapse drops out.** When Synapse's Chroma service stops answering (it did for about 40 seconds after leaving a game), Wallwalker now notices within a few seconds from the missed heartbeats and keeps reopening the session every 3 seconds, then resends the card color. Before, it waited for the next card change, so the Razer gear sat on Synapse's default for up to a minute.

## 1.0.31

- **About item in the tray menu.** The bottom of the right-click menu shows the running version ("About: v1.0.31"); clicking it opens that release's notes on GitHub. Hovering the icon also shows the version.
- Includes the first shared card turn (Squall, SeeD Mercenary, AFIN-47).

## 1.0.30

- **`wallwalker turn left|right|180 [--monitor N]`** turns a card from the command line, the same as Tray > Current cards > Turn (shared turns included).
- **The tray icon comes back by itself.** It once vanished while Wallwalker kept running; if the icon's loop ever stops, that's now logged and the icon recreated. `wallwalker tray` also re-adds it by hand if Windows drops it from the notification area.

## 1.0.29

- **Split cards show "//" between the two mana costs**, matching the name ("Fire // Ice": {1}{R} // {1}{U}). Adventure and other two-part cards that share one image get it too.

## 1.0.28

- **Motherboard and fans come back after a game.** Going dark for a fullscreen game switched devices with an "Off" mode (the MSI board) into it; switching back to Static afterwards left the board on its own spectrum cycle, ignoring every color sent. Devices now go dark by showing black in the mode sync already uses, so nothing changes mode. Coming back from the game also shows the current card right away instead of at the next card change.

## 1.0.27

- **Set code shown once, on the artist's line.** With "Set shown as: Symbol and code" the code appeared twice (in its own line with the rarity letter, and again after the artist). The rarity and set code now sit on the artist's line right after the symbol ("- Yongjae Choi [symbol] U • M19"), once.
- **Parent set code option.** Appearance > "Parent set code" shows a promo's or Art Series card's main set (ORI instead of PORI, HOB instead of AHOB).

## 1.0.26

- **No more re-checking every Art Series card.** 1.0.23-1.0.25 checked all of them once more, assuming cards already the right way up would stay put. They didn't always: the check compares against the normal printing's differently cropped art, and on art that had already been turned it could call a close one upside down, flipping correct cards (12 on the maintainer's library, put back by hand). Cards are now checked once, and again only when the file is downloaded fresh. The 1.0.23 fallback that compared a card with other cards by the same artist is gone too: different art can't say which way is up.

- **Set details as the card was printed.** By default the set symbol, its colors and the collector line follow the printing's era: no expansion symbol on Alpha through Fifth Edition (and Chronicles, which reused other sets' symbols); plain black symbols until Exodus (1998) colored them by rarity; the "R • M19" rarity-and-set-code line only on cards from Magic 2015 (2014) on. Appearance > "Rarity and set code" can also show it always or never (it replaces 1.0.23's "Rarity letter").
- **Card layout bottom line, like the real card.** The collector line sits above the artist on the left, the printing's year (e.g. 1993) is on the right, with power/toughness or the loyalty/defense badge at the far right. The year can be turned off in Appearance.
- Each wallpaper now also stores its printing's release date (added to existing files on the next library refresh, no re-download). Until then, older files go by their frame.

## 1.0.25

- **Card layout follows the new caption options.** With *Frame layout: Card layout*, the type line can be hidden, the set shows as its symbol, code or both, and the bottom line on the border carries the collector info like a real card (rarity letter and set code, e.g. "R • M19") plus the power/toughness (or loyalty/defense badge) at the right. Plain and sword-and-shield stats use dark ink on white-bordered cards.

## 1.0.24

- **Share your card turns.** Cards you turn by hand are collected, and Tray > Tools > Share card turns opens a prefilled GitHub issue listing them (one click to submit, no GitHub token involved). A GitHub workflow reads it: the maintainer's reports go straight into `rotation_overrides.json`, anyone else's are counted, and once three different people (on accounts at least 30 days old) report the same turn for the same card, a pull request proposes it for the maintainer to merge. Either way fixes reach installs only in a signed release, so nobody can push turns to you directly.

## 1.0.23

- **Sideways Art Series cards, properly this time.** Three gaps closed:
  - A re-downloaded wallpaper (after an update re-renders it, or a fix to the manual list) kept its old "already checked" mark, so it stayed in the raw, often sideways orientation without ever being checked again. Downloads now clear that mark, so the fresh file is checked.
  - Art Series cards whose name adds a variant, like "Plains (Summer)", are now matched with the normal printing ("Plains").
  - Wallwalker's log counts the cards left without a normal printing to compare with: turn those by hand.
- **Turn a card by hand.** Tray > Current cards > the card > Turn left / Turn right / Turn upside down turns the wallpaper file at once, the automatic check leaves it alone afterwards, and the turn is redone if the file is ever downloaded again. The log records each turn with the card's id.
- **Set code and rarity letter.** Appearance > "Set shown as" picks the set symbol, its code (FRA, TRK) or both; "Rarity letter" adds C, U, R, M (L for basic lands, S/B/T for special rarities), in the rarity's color.
- **OpenRGB stays connected after a rough reconnect.** If the connection dropped again right after reconnecting (while re-sending the color), Wallwalker stopped trying, leaving the RAM on its last color and the motherboard and fans on their own effect until RGB sync was toggled. It now keeps retrying.
- **Planeswalker loyalty and battle defense badges.** Loyalty is drawn in the planeswalker's crest shape and defense in the battle shield, instead of the square box.

## 1.0.22

- **Type line and power/toughness in the caption.** Under the card name: its type line ("Legendary Creature — Elf Druid") and its stats: power/toughness, a planeswalker's loyalty, or a battle's defense. Power/toughness follows how the card was printed by default: a sword and shield for the Portal sets (Portal, Portal Second Age, Portal Three Kingdoms), plain text for other 1993 and 1997 frames, a box for 2003 and later. It can also always be a box, plain text, or a sword and shield, or be hidden. Both are in *Appearance...* ("Type line", "Power/toughness").
- Power, toughness, loyalty and defense are now stored with each wallpaper. Existing files get them on the next library refresh, without re-downloading; until then their stats don't show.

## 1.0.21

- **Lighting conflict warnings.** Other vendors' lighting software (MSI Center / Mystic Light, Corsair iCUE, ASUS Armoury Crate, Gigabyte RGB Fusion, ASRock Polychrome, NZXT CAM, Lian Li L-Connect, SignalRGB) keeps writing to the same motherboard, RAM and fan controllers as OpenRGB, so colors "send" fine and nothing changes. While RGB sync is on, Wallwalker checks every 5 minutes and tells you once which one is running. Turn the check off with `"rgb_conflict_check": false`.
- **Tray > Tools > Fix lighting conflicts.** One administrator prompt, then it stops and disables those programs' services, ends their processes, and restarts the OpenRGB service so it reopens its devices (what un-stuck MSI red fans), then re-sends the current color. Razer, OpenRGB and Wallwalker are never touched. What it did goes to the log and lighting_conflicts.log.

## 1.0.20

- **Fullscreen games: OpenRGB devices go dark again.** While a game has focus your Razer gear shows the game's effect, which Wallwalker can't see, so matching Synapse's saved color clashed with it. Sync off still matches Synapse. `"openrgb_fullscreen": "match"` brings the 1.0.19 behavior back.
- **OpenRGB reconnects put the color back.** When the connection to OpenRGB drops and comes back, the devices get the last color again right away instead of sitting on whatever the reconnect left them showing until the next card (or indefinitely while matching Synapse).
- The log now lists each OpenRGB device's zones and LED counts once per run, to help spot fan or cooler headers OpenRGB has sized at 0 LEDs.

## 1.0.19

- **OpenRGB devices match your Razer color when they're not showing cards.** With RGB sync off, or while a fullscreen game has focus, the RAM, motherboard and other OpenRGB devices now show the color your Razer devices are set to in Synapse (the quick effect of each device's active profile, e.g. Static green), instead of going dark. Wallwalker reads it from Synapse 4's saved settings, read-only, and checks again every 30 seconds so a change in Synapse carries over. If your Razer gear is on a multicolor effect like Spectrum Cycling, or Synapse's settings can't be read, they go dark as before. Turn it off with `"openrgb_match_synapse": false`.

## 1.0.18

- **Leave a device to Synapse.** New `openrgb_leave` setting: OpenRGB devices whose name contains one of its entries are never touched. Use it for a motherboard Synapse already drives through Chroma Connect (e.g. `["MSI"]` for MSI Mystic Light): it then follows your Razer lighting everywhere, card colors included, since those go through Synapse too.
- **Razer follow is off by default.** Synapse 4 reports Chroma Broadcast as disabled for the developer app IDs Wallwalker can use, and never lists them under Chroma Connect, so there's nothing to switch on: it needs an app ID registered with Razer. 1.0.16-1.0.17 also left a background thread stuck waiting on Synapse in that case; that's fixed. The setting (`rgb_follow_razer`) stays for if that changes.

## 1.0.17

- **Signed updates download properly.** 1.0.15 and 1.0.16 verified the signature correctly but then asked GitHub for the code in a way GitHub's API rejects ("HTTP Error 415"), so the install failed and the old version kept running. They now download from GitHub's archive server. A 1.0.15 or 1.0.16 install needs this one update done by hand (see the release notes); after that, signed updates install on their own.

## 1.0.16

- **Razer follow works once it's switched on in Synapse.** Synapse answered Wallwalker's Chroma Broadcast request with "switched off" (its Connect toggle for the app), and 1.0.15 took that as a refusal and gave up. Wallwalker now keeps listening, so turning the app on under Synapse > Connect starts the follow right away, and the log says which toggle to flip.
- First update meant to install on its own: it's signed, so a 1.0.15 install picks it up within the hour and installs it a few minutes after a notification.

## 1.0.15

- **Signed updates install themselves.** Release tags are now signed with a key that only exists on the publisher's computer. When a new release's signature checks out against the key built into your install, Wallwalker installs it on its own a few minutes after a notification (never while a fullscreen game has focus), downloading exactly the signed code. Someone who took over the GitHub account couldn't use this to push code: without the key, a release is unsigned and still waits for *Install update*. Updates are also checked every hour now instead of every six. Turn automatic installs off with `"auto_update": false`.
- **OpenRGB devices follow your Razer lighting when they're not showing cards.** With RGB sync off, or while a fullscreen game has focus, the RAM, motherboard and other OpenRGB devices now show the color Synapse is showing, live: your Synapse effect normally, and a Chroma game's lighting while you play. This uses Razer's Chroma Broadcast (the feed Hue, Nanoleaf and partner RGB software use), which comes with Synapse's Chroma Connect module. If it isn't available they go dark as in 1.0.14. Turn it off with `"rgb_follow_razer": false`.

## 1.0.14

- **Predictable OpenRGB lighting when sync turns off.** Without an "MTG Wallpapers Off" profile, Wallwalker used to put back whatever OpenRGB read from each device, which often came out as a rainbow cycle or the wrong colors. Now the devices it synced simply go dark (devices left to Synapse are never touched). A profile with that name still takes priority, but it has to be in the OpenRGB that's actually running: the OpenRGB 1.1 service keeps its own profiles in `C:\Program Files\OpenRGB\service_config\profiles`, separate from the OpenRGB window's. The log lists the profiles it can see. The old behavior is available with `"openrgb_release": "restore"`.

## 1.0.13

- **Razer lights hold the card color through updates.** A restart used to open a new Synapse session, and Synapse shows its default lighting for a new session until that session's colors take, which could take a few seconds or a minute. The restarted app now takes over the session the old one was using, so nothing changes on your devices. The 20-second session renewal from 1.0.10 is gone, since it opened a new session too.

## 1.0.12

- **Chinese, Japanese and Korean artist names show properly.** Credits like 李铁 (Portal's Chinese printings) drew as empty boxes because the caption font has no such characters; they now use the matching Windows font (Microsoft YaHei, Yu Gothic or Malgun Gothic).
- **More sideways Art Series cards found.** When an artist credit is shared (e.g. "Leinil Francis Yu & Sunny Gho"), Scryfall splits it across the Art Series card's two faces, so the orientation check never found the normal printing to compare with. It now matches on the first credited artist. Thor, God of Thunder (AMSH-26) was one of these; the next library refresh turns it and any others.

## 1.0.11

- **No more dark Razer gear after a restart.** Synapse can accept a color sent in the first seconds of a new session and still show its default, or nothing, until the next card a minute later. Wallwalker now sends the current color again 3, 6, 10 and 20 seconds after each Razer session opens.

## 1.0.10

- **Lights stay on across updates.** Restarting for an update used to hand your lighting back (to the OpenRGB profile, or Synapse's own effects) and then take it again a few seconds later, so Razer and OpenRGB gear could drop out. Now a restart leaves the lights showing the current card and the new version picks them up. Synapse can also accept the restarted app's lighting yet keep showing its own default, so 20 seconds after a restart Wallwalker opens a fresh Razer session, the same as turning RGB sync off and on.
- **Your OpenRGB "MTG Wallpapers Off" profile gets used.** OpenRGB 1.x, running in the background as Wallwalker starts it, can report no saved profiles even when the file is there, so turning sync off restored each device's read-back state instead (often the wrong effect). Wallwalker now still restores that state and then asks OpenRGB for the profile by name, which applies it whenever OpenRGB has it.

## 1.0.9

- **Leftover old-style wallpapers get redone.** A few files from before 1.0 still had the card name drawn into the image, so they ignored the Appearance settings (e.g. the name bottom-right when you'd picked top-right). Every refresh now finds any such file and downloads it again in the current format.
- **Nine more cards the right way up.** Technodrome (ATMT-22) was sideways; its round, dark silhouette matches its normal printing about equally in every direction, so the automatic check left it.
- **Eight cards the hand-made fix list turned wrong.** Satya, Aetherflux Genius; Thanos, the Mad Titan; Obscura Charm; Obscura Interceptor; Ragavan, Nimble Pilferer; Susur Secundi, Void Altar; Thrasta, Tempest's Roar and Yuriko, the Tiger's Shadow (their Art Series printings) had a hand-made rotation fix that turned them the wrong way. The next library refresh re-downloads and turns them correctly.

## 1.0.8

- **Sideways and upside-down Art Series cards get fixed automatically.** Scryfall serves some Art Series art turned on its side or upside down, and new sets kept bringing more that the hand-made fix list didn't cover. The library refresh now compares each Art Series card (once) with the normal printing of the same art (trying every printing with the same name and artist when Scryfall doesn't link them) and turns it the right way up when another rotation clearly matches better. Each turn is logged. Tested against 105 cards with known answers: 28 of 30 sideways ones fixed, 1 wrongly turned.

## 1.0.7

- **Borderless fullscreen games count as fullscreen.** 1.0.6 relied on Windows' own fullscreen check, which misses many games running in borderless windowed mode, so OpenRGB devices weren't handed back during them. A focused window covering a whole monitor (taskbar included) now counts too. The log notes each switch and why.

## 1.0.6

- **Games get your lighting while they're fullscreen.** When a fullscreen game or app has focus, Wallwalker hands the OpenRGB devices (fans, RAM, motherboard) back - to your *MTG Wallpapers Off* profile in OpenRGB, or to what they showed before - so a Chroma game's lighting or your own setup takes over, the way Razer devices already follow the game through Synapse. A few seconds after the game closes, Wallwalker takes them back. Brief alt-tabs don't count. Turn it off with `rgb_pause_fullscreen: false`.

## 1.0.5

- **RGB sync recovers OpenRGB on its own.** If OpenRGB closes or crashes while sync is on, Wallwalker notices on the next color change, relaunches it (through the task the OpenRGB setup created) and takes the devices back. If OpenRGB isn't up yet when you sign in, it keeps retrying in the background instead of giving up.
- **Lighting can't be taken over for long.** Vendor apps that start after Wallwalker at sign-in (MSI Center, iCUE and the like) can switch a device back to their own effect. Wallwalker now re-applies its mode every minute while sync is on.

## 1.0.4

- **Streaming mode respects Scryfall's rate limits.** A fresh streaming install filled its first cache faster than Scryfall allows for random cards and searches (2 requests a second) and got locked out briefly. It now paces those requests.

## 1.0.3

- **Razer lighting reconnects.** When Synapse drops the Chroma session (it restarts, or registers Wallwalker as a new app the first time), Razer devices no longer stay dark until RGB sync is toggled - the session is reopened on the next color change.

## 1.0.2

- **Installer: switching to a full library cleans up.** Running the installer with `-WallpaperDir <folder>` on a streaming install now switches to that library (it used to be ignored) and removes the streaming cache instead of leaving it behind.

## 1.0.0

The first public release.

- **A different card on every monitor**, cross-fading on a timer, behind your desktop icons. Monitors change together or in a cascade, and double-faced cards show their front on one monitor and their back on the next. Ultrawides (21:9, 32:9) show two or three cards side by side.
- **Every card art on Scryfall**, either streamed on demand (about 300 MB) or as a full local library (about 7 GB, ~55,000 arts) that refreshes itself weekly - new sets show up without you doing anything.
- **Card details drawn live**: name, artist, set symbol (with rarity colors) and mana cost, including hybrid and Phyrexian symbols. Where each goes, how big, and what fills the space around the art are all set from the tray (*Appearance...*), and the text stays clear of the taskbar.
- **Card frames** around the art if you want them: the classic, retro, 2003, modern or Future Sight look, or each card's own era. Colors follow the card - split frames for hybrid and gold cards, grey for artifacts with the card's color around the art, brown rock for lands trimmed in the colors they make - plus Nyx, snow, devoid, vehicle, colorshifted and miracle frames, and white, silver and gold borders. Borderless, extended-art and full-art printings are shown frameless, as printed.
- **RGB sync**: the primary monitor's card color drives Razer devices through Synapse and everything OpenRGB supports (fans, RAM, motherboard, and more). Off by default; turning it off gives your normal lighting back.
- **Show any card** from the tray, the `wallwalker` command (`wallwalker show "Lightning Bolt"`, `wallwalker skip`, ...) or automatically while you browse Scryfall with the optional browser extension. Open the current card on Scryfall, block cards you never want to see, or limit the rotation to any Scryfall search.
- **Handles the desktop changing under it**: monitors plugged in, removed or rearranged, Explorer restarting, display scaling.
- **One-step installer** (`install.bat`): finds or installs Python, sets up start-at-sign-in, a Start Menu shortcut and the `wallwalker` command. Updates are announced in the tray and only installed when you say so.
