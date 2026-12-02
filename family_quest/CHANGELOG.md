# Changelog

## 1.2.2 (in preparation)

- **Sign in with Home Assistant behind HTTPS:** the Home Assistant login now opens at the same https address
  (e.g. `https://ha.example.org`) instead of port 8123, which failed with «no secure connection».
- **License:** from this version on Family Quest is published under the Business Source License 1.1 – free for
  families and other non-commercial use (also on your own Home Assistant or server), commercial use and hosting for
  others only with a separate license; every version becomes open source (MPL 2.0) four years after its release.
  Versions up to 1.2.1 stay MIT. Nothing changes for families.
- **HTTPS behind a reverse proxy:** Family Quest works behind the NGINX app of Home Assistant under a sub-path (e.g.
  `https://ha.example.org/familyquest/`). Parent area › Settings › «Link for tablets and phones» has a **public
  address** – the QR code, the poster, guest invitations, the kiosk link and «Family Quest App» use it – and **trusted
  proxies**: only from these the forwarded client address (`X-Forwarded-For` / `X-Real-IP`, the right-most address that
  is not a proxy) is read, so the network filter, guest networks and login log see the real device. New: the help
  «🔒 Over HTTPS (NGINX app)» with the ready NGINX block (copy, or write it to `/share` after a confirmation, never
  silently overwriting) and the hint to let only the home network in – direct access is only protected by the
  profile PINs.
- **HTTPS set up by itself:** after saving an `https` App URL the dialog «🔧 Set up HTTPS» opens at once, with a
  checklist (file in `/share`, NGINX app installed and running, «Custom configuration» on, domain, test). After a
  confirmation Family Quest writes its block, switches on `customize` in the NGINX app (only `active`, and `default`
  when it is empty – the full options otherwise unchanged), restarts the NGINX app and tests the App URL. A banner at
  the top of «Link for tablets and phones» shows whether HTTPS works («⚠️ HTTPS not set up yet – the QR code does not
  work yet» with a big button), «🔄 Update HTTPS» after a change of the App URL, and «↩ Undo». For this the app now
  has the Supervisor role `manager` (used only for the NGINX app, only on request); the manual block stays as a
  fallback.
- **HTTPS setup trusts the NGINX app:** the setup now also adds the NGINX app to the trusted proxies (checklist
  item «Trusted proxy (NGINX app)»; an existing list is kept, the lock-out check still applies; «↩ Undo» removes it
  again only if the setup added it). HTTPS only counts as active with it – otherwise the banner says «⚠️ Family Quest
  does not trust the NGINX app yet – everyone is blocked». Without it every phone behind NGINX got «Access from this
  network is not allowed – 172.30.33.x»: that page (and the API answer) now explains to add the NGINX app to the
  trusted proxies when the refused address is in the Home Assistant network and the request came with
  `X-Forwarded-For` – only a hint, nothing is trusted by itself. The trusted-proxies field no longer shows a grey
  `172.30.32.0/23` that looked like a saved value.
- **HTTPS setup – security review:**
  - The setup now trusts **only the NGINX app** as a proxy («NGINX app (172.30.33.x)», stored as `core-nginx-proxy`)
    instead of the whole Home Assistant network `172.30.32.0/23` – there Home Assistant Core, apps with host network
    and every other app could have claimed any address in `X-Forwarded-For`. Family Quest looks up the NGINX app's
    address at runtime (Supervisor, else DNS) and again every 60 seconds. A `172.30.32.0/23` added by an earlier setup
    is replaced automatically; one typed by hand stays. The button under *Trusted proxies* is now **+ NGINX app**.
  - Behind a trusted proxy an address of the Home Assistant network in `X-Forwarded-For` is no longer skipped (only
    through Home Assistant ingress).
  - The NGINX block always starts with `deny 172.30.32.0/23` (and the IPv6 Home Assistant network): a tunnel app that
    forwards to the NGINX app can no longer let the internet in through `172.16.0.0/12`.
  - The block also lets in the *guest networks* and the global IPv6 prefixes of Home Assistant's networks (phones
    with a `2a02:…` address got «403 Forbidden»).
  - The `manager` role is limited in code: every Supervisor call goes through a fixed list of paths (this app, the
    network, Home Assistant's port, and only the NGINX app's info / options / restart / start) – never another app.
  - The test tells Family Quest's own «403» (e.g. the network filter) apart from NGINX's; the setup is refused while
    direct access is off («Direct access must be on»).
  - «↩ Undo» restarts the NGINX app only when it runs and something changed, never starts a stopped one, and removes
    Family Quest's block from `/share` (with `customize` already on before the setup it stayed active).
  - «Sign in with Home Assistant»: behind the NGINX app the automatic address and the test in the parent settings
    now show `https://<domain>` instead of `http://<domain>:8123`.
  - Saving network lists and trusted proxies in one go checks each against the new value of the other.
- **Fix:** «✕ Load failed» during the HTTPS setup when the parent area itself was open through the NGINX app – the
  restart cut the request. Setup, «Update HTTPS» and «Undo» now answer first and restart the NGINX app a second later
  in the background; the dialog shows «⏳ NGINX is restarting …» and waits (up to 60 seconds, no answer in between is
  expected) for the final checklist.
- **Fix:** nginx «403 Forbidden» on a phone in the home Wi-Fi when Home Assistant sits in another subnet / VLAN (e.g.
  phone 192.168.10.82, Home Assistant 192.168.35.x). Without *allowed networks* the NGINX block only let Home
  Assistant's own subnet in; now it lets every private network in (`192.168.0.0/16`, `10.0.0.0/8`, `172.16.0.0/12`
  and `fc00::/7` for IPv6) – never the internet. Your own *allowed networks* still win, IPv4 and IPv6 (a `0.0.0.0/0`
  or `::/0` in them is left out of the block). The checklist and the banner show a line «Who may come in» / «Home
  network (allow)» with the networks, where they come from (allowed networks or private networks) and a link to the
  network filter. When the block in `/share` no longer matches (App URL or allowed networks changed, or a block of an
  older version), the banner offers «🔄 Update HTTPS»; Family Quest's own block is rewritten without the overwrite
  question (a file of someone else still asks).

## 1.2.1.1

- **Fix:** a family quiz with only one language (most quizzes, also imported ones) showed an empty page after
  «Start».

## 1.2.1

Version 1.2.1 – everything that was tested in the betas 1.2.1-beta.1 … 3.

- **Guest WiFi:** with a guest WiFi QR code from Home Assistant (e.g. the UniFi image entity, chosen in Settings ›
  Home Assistant) the «Invite guests» dialog has a switch «🎲 Game | 📶 Guest WiFi» – guests join the WiFi first,
  then the game. The picture (it holds the WiFi password) is only shown on signed-in family devices.
- **Invite guests** is now a visible button in the waiting box of every game (still also in the ☰ menu).
- **Guest avatars:** guests pick their avatar when joining – 8 quick picks, random or customize with the free avatar
  parts – and can change it later in the game via ☰ «My avatar».
- **Parent area:** the box with light/dark mode, language, log out and version always sits at the bottom of the screen.

## 1.2.0

Version 1.2.0 – everything that was tested in the betas 1.1.1-beta.17 … 30.

**Before updating:** download a backup in the parent area (Settings › System › Backup & restore).

**Changes you will notice:** the parent area menu is reorganised – Goals, Deals, Family crest, Family view and the
FamilyTime games are on the Family page, the Dashboard is in Settings › App, the release notes open from the version
at the bottom left, «Rewards» is now «Points & rules» and History has its own menu item. Parent sessions on the app
port end after 12 hours (30 days in Home Assistant); a new PIN signs out every device. «Sign in with Home Assistant»
in the app only works with the internal Home Assistant or an address set in the parent area. AI imports take the JSON
file of the AI (no more paste field). For automatic backups include Family Quest in the Home Assistant backup settings.

- **Analytics (new):** dashboards with a timeline filter and period picker, reports from templates or an ad-hoc
  builder (dimensions and measures into columns, rows, data, group), 9 chart types incl. bubbles, «My reports».
- **Privacy (new):** retention periods for every kind of data, clean-up runs with preview, a snapshot before each
  run, past runs, optional nightly clean-up, master switch and a badge with the number of due entries – balances,
  levels and statistics stay unchanged.
- **Backup:** full, data and customizing backups with one restore that detects the kind; the values of this
  installation (ports, links, Home Assistant connection) are kept; consistent hot backups by Home Assistant.
- **Season designs** show the live weather of a chosen weather sensor and follow day, dusk and night of the real sun;
  party mode with a spotlight on the disco ball.
- **Parent area tidied up:** group headings with folded tiles on every page, explanations in ⓘ buttons, small fields
  side by side, child rows with weather quick-pick and coins, games grouped like in the app, bolder refresh icon,
  Family Quest App link in the menu header.
- **Install guide** for iPhone with Safari's new menu step; AI import forms with template download, example prompt
  and «Copy prompt».
- **Security:** Home Assistant sign-in in the app can no longer be faked, parent networks apply to every parent
  function, limited parent sessions and «Log out everywhere», PIN lockout per profile, hardened restore (no planted
  triggers, damaged files change nothing), Content-Security-Policy and sandboxed media files.
- **Faster and more robust:** new indexes, no database writes on the main thread (no hang during Home Assistant
  backups), Family Planer bookings never twice, the link to the parent area works with newer Home Assistant.

## 1.1.1

Version 1.1.1 – everything that was tested in the betas 1.1.1-beta.1 … 16.

**Before updating:** download a backup in the parent area (Settings › Backup & restore).

**Changes you will notice:** families whose language isn't German no longer get the German-only learning packs
(German year 5, Thurgau, TG year 5, general knowledge) – packs with learning progress stay, all can be added again
under Learning packs › More packs. The Family Quest panel is now visible to all Home Assistant users (the parent
area still needs the PIN or a linked parent user). Direct access is on by default for new installations.

- **New in the Library:** books (picture books), interactive books (mostly linear with a few choices, several happy
  endings, templates «The princess who didn't want to marry» and «The little fox's birthday») and own vector drawings
  (SVG) for pages, backgrounds, rooms and things – with AI import/export and visibility «only me» (also parents
  can't read it), other children or the whole family.
- **Games:** adventure games (point & click with rooms, things, dialogues and a solvability check) in a new «Custom
  games» group with the family quiz and Pair Hunt (photo sets with presets, ZIP import/export); «24h Endurance» as a
  short, fast team race with battery swaps, pit stops, chicanes, rain and night; Clap the Beat with a run-up bar;
  word games in every language; game prices, rent, free tries, game battery and party mode with Disco theme.
- **Deals:** children trade coins, chores, avatar items, pets and bought games with each other and with parents.
- **Learning:** language courses ask in the learner's own language (progress is kept); German-only packs optional;
  a paste box for AI-made packs; time limits per child for games, learning and internet.
- **Parents:** a dialog with the QR code of the kids' app (print, open); optional sign-in of children with their own
  Home Assistant user; the Home Assistant integration in all languages; all game sections folded with status chips;
  profile dialog in tabs.
- **French and other languages:** a full French pass of the kids' app and the parent area.
- **Reviews:** many fixes from code, security and usability reviews – no deadlock on deal chores, profile ids never
  reused, HA actions only for admins, safer coin bookings, fewer database queries, phone landscape layouts, larger tap
  targets, better contrast in dark mode, focus handling in dialogs, notch-safe game screens.

## 1.1.0

Version 1.1 – everything that was tested in the betas 1.1.0-beta.1 … 15.

**Before updating:** download a backup in the parent area (Settings › Backup & restore). Home Assistant may ask you
to confirm that the app may now write to its config folder – this is only used by the optional Family Quest HA
integration (off by default) and only for `custom_components/familyquest`.

**New defaults – please check parent area › Games:** quick games rent for 100 coins per week and game-corner games
for 20 coins per day (one free try each, other games stay free), and every child has a game battery with 5 charges
(recharging costs 50 coins). Every value can be changed or switched off per game, per family or per child.

- **New games:** Star Runner (3-lane run as your own avatar, the others as ghosts), Escape Room (56 riddles, teams),
  Snack Rush (own snack stand), Traffic Cadet (traffic lights without accidents), the cube solver for 2×2 and 3×3 in
  the game corner; Werewolves from 2 people with bots; Jump with crates, cacti and a cloud parcours.
- **Games page:** running games on top, then the family quiz, «For a game night», «Quick games for in between» and
  the game corner as tiles; a header note (with a chime) when somebody opens a table – join with one tap; ☰ game
  menu in every game (rules, guests, language, sound, leave); who begins: dice, leader or chosen player.
- **Game prices, battery and party mode:** parents set a buy and / or rent price (day, week, month) and free tries
  per game – children unlock games in the shop; children may always join tables a parent opened; game battery with
  recharge, goal and chore bonus and unlimited periods; 🎉 party mode unlocks all games and / or gives unlimited
  battery (optionally lifting time limits) for all or chosen children – with a Disco theme in the app; the one-armed
  bandit gets a win-chance slider.
- **Time per day for each child:** sliders for games, learning and internet, per weekday if wanted (∞ by default).
- **Family:** bulletin boards (sticky notes, texts, drawings, zoom); FamilyTime game wishes and vote; the special
  quiz «Family Quest Facts» made from the family's own data; multilingual quizzes (all 28 templates translated);
  running quizzes can be cancelled.
- **Parent area:** own «Games» menu (active / without bots / inactive, search); «Community» is now «Family»; shop
  with search, own prices, switched-off items and items paid with new XP; learning packs with search, own packs on
  top, own XP and coins per lesson; 15 new avatar backgrounds; the session renews itself after a long pause.
- **Family Quest HA integration** (optional, off by default): devices per child and for the family with sensors
  (XP, level, coins, goal, chores, time left, running games, approvals), an internet switch and actions to book
  points and approve chores and rewards.
- Game names translated, many fixes from code, security and usability reviews, older iPhones display boards
  correctly, backups of older versions can be restored.

## 1.0.0

Version 1 – everything that was tested in the betas 0.4.0-beta.1 … 26 and 1.0.0-beta.1 … 5.

**Before updating:** download a backup in the parent area (Settings › Backup & restore). After the update restart the
app once – the media folder of Home Assistant is now mapped writable (for the photo/PDF import).

- **14 new games** (own menu item, switchable per game and child; alone against bots and / or at a family table,
  guests via QR code, coins for places 1–3, the «No. 1» hat until the next family game):
  Paarjagd (pairs with own photo sets), «Wer bin ich?», Kartenlauf, Stadt-Land-Fluss, Zeichnen & Raten, Fünf Würfel,
  Verbotene Wörter, Heimwärts (race board game), Jass (Schieber), Jump (own lanes, same obstacles for all), Werwölfe
  (party game, the app is the game master), Klatsch den Beat (rhythm), **Schach** (chess – games can be paused and
  continued) and **Dorfmarkt** (property trading in a Swiss village).
- **More to play:** Ping-Pong and Tic-Tac-Toe on two phones, Ping-Pong doubles (2 against 2), the one-armed bandit in
  the game corner, bot reaction time in all bot games.
- **Pets:** pet sitting by a family member or the pet hotel, more pets of one kind, babies, the hamster that mines
  coins, dino egg, goldfish, turtle, aquarium, terrarium and nest.
- **Shop:** many new avatar items (jetpack, wings, laser sword, dark knight helmet, bat mask, devil horns, pirate
  apprentice, pyjamas, round belly …), new slots «on the back», «costume», «figure» and «in the hand»; pranks:
  the **ink bomb** (smears the screen of chosen family members) and the **whoopee cushion** (a fart on all
  speakers of the home); own coin icon.
- **Parents:** list of all running games (end one or all), failed logins folded, parent area link on the login
  screen and in the app menu, refresh button ⟳ everywhere, chore plan in the standard look and fit for phones.
- **Photos from Home Assistant Media** for photo sets and the family crest – only referenced, not copied.
- **Backup:** much smaller (only own data; Home Assistant Media photos as references, the app's own content left
  out), restore in 4 MB pieces (no more «HTTP 413» behind Home Assistant), sizes shown; old photo copies are linked
  back to Home Assistant Media at start.
- **Photo/PDF → draft pack** now uses the AI set up in Home Assistant (AI Task: OpenAI, Google, Anthropic, a local
  Ollama …). The options «Anthropic API key» and «Claude model» are gone.
- Sharp SVG flags and coats of arms, France quiz templates, Domino as a snake, song quiz «the others show the
  solution», many fixes.

## 0.3.0

The big community and family release – everything that was tested in the beta 0.3.0-beta.1 … beta.76.

- **New app menu:** ☰ menu at the top left (Home, Learning, My card box, Shop, Me, Family, Games, Planner, language,
  light / dark, sound, log out), header like the Family Planer with clock and an animated **season design**
  (seasons, Halloween, Christmas and own designs, scheduled in the parent area). Light and dark mode everywhere.
- **Community:** family quiz (own quizzes, templates by region, estimation, map and picture questions), family council,
  polls, **Wichteln** (secret gift giving with rules and planner to-dos), history – collapsed lists with filters.
- **Games** (own menu item, switchable per game and child): bingo, **Errate den Song** (speaker playlist, buzzer,
  countdown, volume, game-show sounds), Tschau Sepp, Kartenkarussell, Texas Hold'em, **Domino** (double-6 / double-9,
  simple or Cuban, teams, Pollona), game corner (Tic-Tac-Toe, Sudoku, Patience, Ping-Pong, Pairs with photo sets and
  family crest) – alone against bots (also own bots of the children) or at a family table, guests via QR code.
- **Learning:** language courses and general knowledge, **My card box** (own flash card decks, words from the lessons
  with one click, Leitner repetition).
- **Family & time:** family calendar (list, day, week, month, year; FamilyTime and OfflineTime; school holidays,
  ICS / CSV, Home Assistant calendars – also in the planner), **internet budget per child** (per day / week, other
  weekdays, block times with «app normal / without games / only a message»), behaviour weather in the overview.
- **Avatar «Me»:** free glasses, braces and hair clips, pink colours, pets clearly visible, new shop items.
- **Parent area:** only through Home Assistant if wanted (login with the Home Assistant user), Home Assistant look,
  works on the phone, ⓘ info for every box, Bring! shopping list sync, season designs, release notes with update check.
- **Security:** own AppArmor profile, PIN throttling, children only see the parts of Home Assistant the planner needs,
  many fixes from a code review.

## 0.2.1

- **Fix: Home Assistant connection.** The app showed «without Home Assistant»: the Supervisor key did not reach the
  app. It now starts with the container environment (and reads the key from the s6 environment as a fallback), so
  push messages, devices, internet time and the Planer's Home Assistant features work again.

## 0.2.0

- **Family Planer inside Family Quest:** the Family Planer (MIT, magibuilds) now runs in the app – button «Planner» in
  the learning app and in the parent area. Chore plan, special chores, to-dos, lists, awards, seasons and settings
  work without a separate integration (data in the Family Quest database). Linking with the Family Quest profiles,
  import from an existing Family Planer and translations follow in the next versions.
- **Own photos:** upload photos in the card editor (📷 per card or «Add photos as cards»), e.g. family members for
  «Pairs», quiz and flash cards. Photos are scaled down in the browser before uploading.
- **Backup & restore:** everything (database, Planer data, pack pictures) in one file, in the parent area.
- **Mood:** sad avatar face, «Today I feel …» text, quiet message to the parents.
- **Language exercises** show which language to answer in.

## 0.1.0

First version.

- **Learning:** packs (YAML/ZIP) and level packs, learning path with stars, daily lesson, quiz round with timer,
  flash cards, pairs, gap text, listening, typing with special characters, drag & drop sorting, arithmetic trainer
  (number pad, fractions, division with remainder). Leitner repetition per card and per arithmetic skill.
- **Packs included:** Mathematik 5. Klasse (generators), Französisch «La maison», Deutsch (Artikel, Wortarten),
  Englisch «In the classroom», Geografie Kanton Thurgau (7 stations), level pack «5. Klasse Thurgau».
- **Rewards:** accounts, rules with daily limits, shop with approval, levels, streak, badges, avatar editor with
  unlockable items, family view and family goal.
- **Badges:** all badges visible with how to get them, progress bar and the avatar items they unlock.
- **Internet time in the app:** firewall/traffic rule per child, budget in the account «Internet minutes», start/stop
  for the child with countdown, automatic block at zero, stop button for parents, sensor with the remaining minutes.
- **More parents:** add further parent profiles with own PIN and own push target.
- **Chore plan:** own chores with points, frequency, fixed or rotating assignment, duty/bonus, parent confirmation
  (OK / once more, also as push buttons), week bonus, week plan, reminder, open-chores sensor.
- **Card box:** Leitner boxes per pack (new, box 1–5), «repeat due cards» across all units, flash cards per unit.
- **Import / export:** CSV/Excel with column mapping, YAML, JSON (file and API), ZIP, link, photo/PDF via the Claude API
  (optional); drafts and editor; export per pack as ZIP, JSON or YAML and all packs as one JSON file.
- **Home Assistant:** sensors and events per child, Family Planer persons and chores, internet minutes, Family Planer
  points, scripts, push approvals, learning reminders; UniFi blueprint for internet time.
- **Languages:** English, Deutsch, Schwiizerdütsch, Français, Italiano, Español, Nederlands, Polski, Português (Brasil),
  Svenska – the same translation system as the IP Manager for UniFi.
