# Changelog

## 1.2.2-dev.19

- HTTPS review fixes: trust only the NGINX app, Supervisor calls limited, HA network denied in the block, guests and IPv6, safer undo, better probe

## 1.2.2-dev.18

- Fix: NGINX block allows all private home networks by default (no more 403 from other VLANs); shows who may come in

## 1.2.2-dev.17

- Fix: Sign in with Home Assistant behind HTTPS uses the same origin

## 1.2.2-dev.16

- HTTPS setup adds the trusted proxy, restarts NGINX after answering, blocked-page hint

## 1.2.2-dev.15

- Automatic HTTPS setup of the NGINX app (checklist, one confirmation, restart, test, undo); Supervisor role manager

## 1.2.2-dev.14

- App URL (was public address); the app link uses a newly saved app URL at once

## 1.2.2-dev.13

- NGINX help per channel (own file and path), Nabu Casa hint and warning

## 1.2.2-dev.12

- HTTPS / reverse proxy: public address, trusted proxies, sub-path, NGINX help

## 1.2.2-dev.11

- Fix: a family quiz with only one language showed an empty page after Start

## 1.2.2-dev.10

- 24h race: straight headlights, finish with chequered flag on the track, every team's number and country, sound from the start

## 1.2.2-dev.9

- 24h race: pit stop - tap everything at once, jobs run in parallel

## 1.2.2-dev.8

- 24h race: trackside banners show only Family Quest and Snowman Tyres

## 1.2.2-dev.7

- 24h race: calmer HUD, handbrake drift, drivers-only pit stops, 7-segment clock (start 16:00)

## 1.2.2-dev.6

- 24h Endurance: a visible pit lane on the right before the finish – steer in yourself or the autopilot does it, 100 km/h limiter, team boxes with the crew, pit exit
- 24h Endurance: small notices at the top instead of big texts in the middle; a really dark night with headlight cones and bright brake lights; very short sight at night in the rain (bots slow down too)
- 24h Endurance: «Pit crew: players / bots» in the settings, a clear standings strip at the top, a yellow dashed racing line (switchable) and shift paddles in manual mode
- Parent area on phones: «Family Quest App» closes the menu first, so the QR code dialog is no longer hidden behind it

## 1.2.2-dev.4

- License: from this version on Family Quest is published under the Business Source License 1.1 – free for families and other non-commercial use, commercial use and hosting for others only with a separate license; every version becomes open source (MPL 2.0) after four years. Versions up to 1.2.1 stay MIT.

## 1.2.2-dev.3

- 24h Endurance: a virtual joystick in the race picture (up gas, down brake, left/right steer) instead of the four buttons – the picture is full height
- 24h Endurance: 6-speed open-gate shifter (R far left at the top) and an «A / M» switch while driving – manual shifting is a little faster (revs into the red, no shift gap); R while moving grinds the gearbox

## 1.2.2-dev.2

- Guess the song: «🏳️ Pass» for everybody who doesn't know – when all players at the table passed, the song is solved without points; buzzing stays possible
- 24h Endurance: real circuit racing – free steering, five corners with braking boards and speed signs, running wide onto the grass when too fast, slipstream and overtaking, bots on the racing line, minimap, lap times and gaps; driving assist (brakes and steers) for younger drivers

## 1.2.2-dev.1

- Guests stay 24 hours and get their own lobby with the open family tables – new tables appear by themselves, one tap to join, no new QR code; after a game they are back in the lobby; «Leave» deletes the guest
- Guess the song: with «Majority» the result comes as soon as it is certain (more than half right, or at least half wrong); «Nobody knows it» is a visible button for the game leader

## 1.2.1-dev.3

- Parent area: the box with light/dark mode, language, log out and version always sits at the bottom of the screen

## 1.2.1-dev.2

- Game lobbies: a visible «👥 Invite guests» button in the waiting box of every game (also still in the ☰ menu)
- Guests pick their avatar when joining – 8 quick picks (women, men, grandparents, neutral), random or customize with the free avatar parts – and can change it later in the game via ☰ «My avatar»

## 1.2.1-dev.1

- Invite guests: with a guest WiFi QR code from Home Assistant (e.g. UniFi image entity, chosen in Settings › Home Assistant) the dialog has a switch «🎲 Game | 📶 Guest WiFi» – guests join the WiFi first, then the game; the picture is only shown on signed-in family devices

## 1.1.1-dev.27

- Security: Content-Security-Policy on every page – only Family Quest's own scripts run; pictures and files under /media are served sandboxed, unknown file types only as download
- Parent area code split into thematic files (no change in behaviour)

## 1.1.1-dev.26

- Profile dialog: «Log out everywhere» ends every login of the profile on all devices
- Sign in with Home Assistant: a warning in the parent area when Family Quest does not know the Home Assistant address yet

## 1.1.1-dev.25

- Security: «Sign in with Home Assistant» in the app only talks to the internal Home Assistant or the address set by the parents – a fake Home Assistant can no longer hand out parent access
- Security: parent networks apply to every parent function; parent sessions end after 12 h on the app port (30 days via Home Assistant); a new PIN signs out all devices; per-profile PIN lockout after 5 wrong tries
- Backups with planted database triggers are refused; a damaged backup changes nothing; orphaned entries after a partial restore are removed; privacy snapshots hold the database only (max. 3, max. 30 days)
- Faster and more robust: database writes off the main thread (no hang during Home Assistant backups), new indexes for running games and dates, privacy clean-ups keep the facts statistics, the Family Planer cannot book twice
- Parent area: chores page shows the system in use first, «Points & rules» instead of «Rewards», keyboard-friendly phone menu and period picker, coins in the collapsed child rows, avatar items as cards on phones, translated backup file picker, better contrast, ⓘ never alone on a line

## 1.1.1-dev.24

- Parent area: group headings on the page background with folded tiles on Overview (Children, Parents …), Games, Privacy and Calendar – like Family and Settings
- Dashboard is no longer its own menu item – it is in Settings → App (old links lead there)
- Analytics: tabs next to the title, data source as chips, new Bubble chart (rows × columns, size = value) with the template «Game time by weekday and child»
- AI imports (packs, quizzes, books, adventure games): «Download template for the AI» on top, the prompt asks for a downloadable JSON file, «Copy prompt» below it, import only as a file (no more paste field)

## 1.1.1-dev.23

- Parent area: the menu header has the same tinted background as the personal part – «Family Quest» with ⟳, and below it «⭐ Family Quest App ↗»

## 1.1.1-dev.22

- Parent area: the release notes open from the version at the bottom left and from Settings → About; the personal part of the menu (light/dark, language, log out) has its own background

## 1.1.1-dev.21

- Parent area: Deals is no longer its own menu item – it is a group on the Family page (old links lead there)
- Main menu: Overview, Family, Chores, Learning packs, Rewards, Games, Shop, Calendar, Dashboard, Analytics, History, Privacy, Settings

## 1.1.1-dev.20

- Install guide for iPhone: new first step in Safari – tap the menu icon left of the address, then «Share»

## 1.1.1-dev.19

- Parent area: the Family Quest header of the menu is the link to the kids' app (QR code); the menu starts with Overview
- Refresh icon centred and a bit larger

## 1.1.1-dev.18

- Parent area: new main menu order – Family Quest App, Overview, Family, Learning packs, Games, Chores, Rewards, Shop, Deals, Calendar, Dashboard, Analytics, History, Privacy, Settings
- Refresh button in the parent area no longer shows the old ⟳ character next to the new icon

## 1.1.1-dev.17

- Analytics (new main menu): dashboards with a timeline filter and period picker, reports from templates or an ad-hoc builder (drag dimensions and measures into columns, rows, data, group), 8 chart types, «My reports»
- Privacy (new main menu): retention periods for every kind of data, clean-up runs with preview, automatic backup before each run, past runs, optional nightly clean-up, master switch and a red badge with the number of due entries; balances stay unchanged (balance brought forward)
- Backup: full, data and customizing backups with one restore that detects the kind; environment values (ports, links, HA connection) are kept on restore; hint and button to include Family Quest in the Home Assistant backups; consistent hot backups by Home Assistant
- Season designs show the live weather of a chosen weather sensor and follow day, night and dusk of the real sun
- Parent area tidied up: explanations in ⓘ buttons, small fields side by side, settings in groups (App, Personalisation, Home Assistant, System), Family page with goals, crest, family view and FamilyTime games, History as its own menu item, everything collapsed by default, bigger expand arrow, games grouped like in the app, ⓘ on table headers
- Overview: one collapsible row per child with weather quick-pick and «Edit profile»; failed logins at the bottom
- Wichteln is translated («Secret gift giving»)

## 1.1.1-dev.16

- Fixed: the link from the app to the parent area gave a 404 on newer Home Assistant – it now opens /app/<slug> (older Home Assistant versions are recognised automatically)
- Party mode banner: a spotlight shines into the disco ball, which throws soft coloured beams into the background
- Bolder, larger refresh icon in the header

## 1.1.1-dev.15

- Everything from 1.1.1-beta.19 plus the dev-only Code Workshop and «Beat the Bureaucracy»

## 1.1.1-dev.14

- Everything from 1.1.1-beta.18 plus the dev-only Code Workshop and «Beat the Bureaucracy»

## 1.1.1-dev.13

- Everything from 1.1.1-beta.17 plus the dev-only Code Workshop and «Beat the Bureaucracy»

## 1.1.1-dev.12

- Everything from 1.1.1-beta.16 plus the dev-only Code Workshop and «Beat the Bureaucracy»

## 1.1.1-dev.11

- Everything from 1.1.1-beta.15 plus the dev-only Code Workshop and «Beat the Bureaucracy»

## 1.1.1-dev.10

- New (dev only): 💡 Code Workshop – block programming for kids on the phone: stage on top, code as a list, tap to insert blocks, events, motion, looks, control and simple sensing; a safe engine with slow motion and step mode; 15 puzzles in 3 worlds with stars and XP (learning time); own programs with templates, visibility like books and remix; parents switch it on per child

## 1.1.1-dev.9

- Everything from 1.1.1-beta.14 plus the dev-only game «Beat the Bureaucracy»

## 1.1.1-dev.8

- Everything from 1.1.1-beta.13 plus the dev-only game «Beat the Bureaucracy»

## 1.1.1-dev.7

- Everything from 1.1.1-beta.12 plus the dev-only game «Beat the Bureaucracy»

## 1.1.1-dev.6

- Everything from 1.1.1-beta.11 plus the dev-only game «Beat the Bureaucracy»

## 1.1.1-dev.5

- Everything from 1.1.1-beta.10 plus the dev-only games

## 1.1.1-dev.4

- Everything from 1.1.1-beta.9 plus the dev-only games

## 1.1.1-dev.3

- Everything from 1.1.1-beta.8 plus the dev-only games

## 1.1.1-dev.2

- Everything from 1.1.1-beta.7 (adventure games) plus the dev-only games

## 1.1.1-dev.1

- First build of the dev channel: «24h Endurance» and «Beat the Bureaucracy» are only here while they are reworked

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
