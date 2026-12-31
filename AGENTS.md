# AGENTS.md

Home Assistant integration (domain `xr500`) for the Liectroux XR500 robot vacuum. It adds the map and the functions that the official
Tuya integration leaves out. Read [README.md](README.md) first; this file only adds what an agent tends to miss.

## Installing it for someone

1. Check the robot first: its Tuya product ID must be `kljjvealoaepeysi`. With any other ID, setup says that the robot was not found.
2. The official Tuya integration must already be set up and show the robot.
3. Follow "Install" in the README. The person types the Tuya Access ID and Secret into Home Assistant. Never ask for them in chat.
4. Entity IDs depend on the server's language. Look them up before writing the card's YAML; do not guess them.

## Where things are (`custom_components/xr500`)

- `protocol.py`: robot commands, map and path formats. No Home Assistant imports.
- `robot.py`: state, checks, commands and their answers. `cloud.py`: signed Tuya requests and downloads.
- `map-card.js`: the dashboard card, plain JavaScript with no build step.
- `translations/`: every text, also the card's ("common") and the errors ("exceptions").

## What the robot does

- Areas must be sent clockwise, or it gives up and returns to the dock.
- It moves walls by about half a cell when it saves them. Do not compare them exactly.
- After joining or splitting rooms, the new map can take up to a minute. Ask again until it changes.
- It answers version 1 of Tuya's laser robot protocol. It does not answer version 2, its timers (0x31) or obstacles (0x37).
- Tuya's cloud drops the status it sends while cleaning and on a fault. Read `Robot.activity`, never the Tuya vacuum entity.
- Cleaning chosen rooms says `select_room`, the whole house `smart`. Any status not in `LISTED` means cleaning.
- It uploads its map only when asked (`request`: `get_both`), then about every 2 seconds for about 2.5 minutes.
- `foward` in `button.py` is the robot's own spelling. Do not correct it.

## Rules

- No visible text in the code: add it to `en.json` and `pt-BR.json`, with the same keys in both.
- Raise `version` in `manifest.json` when `map-card.js` changes, or browsers keep the old card.
- Nothing from a real home in the repository, issues or pull requests: no keys, device IDs, maps, room names or logs.
- Do not copy code from projects without a license. Credit the sources in the README.
- Ask the owner before any test that moves the robot or changes its map. Never delete a map as a test.
- There are no automated tests here yet. Say what you tested, and whether it was on a real robot.

## Another robot

A different product ID may use other commands or another map format. Read its map and compare its answers before sending anything that
changes it. Do not just add the ID to `robot.py`.
