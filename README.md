# XR500 robot vacuum for Home Assistant

Adds the map and the missing functions of the Liectroux XR500 laser robot vacuum to Home Assistant. It works next to the official
Tuya integration, which must be set up first.

**Which robots:** only robots with the Tuya product ID `kljjvealoaepeysi`. The same robot is sold under several names, and some may have another ID.

**This is an unofficial project. It is not affiliated with, or endorsed by, Liectroux, Tuya or any brand that sells this robot.**

| Rooms | Order | Split a room | Schedule |
| --- | --- | --- | --- |
| ![Rooms](images/rooms.png) | ![Order](images/order.png) | ![Split a room](images/split.png) | ![Schedule](images/schedule.png) |

The house in the pictures is made up.

## What it does

- Dashboard card with the map: zoom, full screen, the path of the current cleaning.
- A robot entity that shows when it is cleaning or stopped by a fault. Tuya's own entity stays "docked" while this robot cleans.
- Clean rooms, areas or one spot. Set the order of the rooms.
- Name rooms and set their suction, water and number of passes. Join and split rooms.
- Virtual walls and forbidden areas.
- A schedule kept in Home Assistant, past cleanings with their maps, and saved maps.
- Quiet hours, faults, continuing after a recharge, driving by hand.

## Languages

English and Portuguese (Brazil). The card and the messages follow each user's language in Home Assistant; other languages show English.
Entity IDs are made from the names in the language of your server.

To add a language, copy `custom_components/xr500/translations/en.json` to `<language>.json` and translate the values. Nothing in the code
needs to change.

## Install

1. In HACS, add this repository as a custom repository (Integration), or copy `custom_components/xr500` to your `config/custom_components`.
2. Restart Home Assistant.
3. Settings, Devices & services, Add integration, **XR500 Robot Vacuum**.

The map needs your own project at [platform.tuya.com](https://platform.tuya.com), linked to your Smart Life account, with the services
IoT Core and Sweeping Robot Open Service. Tuya may limit or charge for them. Without the key, everything but the map works.

Use this integration's robot entity in dashboards and automations, not the one from Tuya. Its name is **XR500**, so it is normally
`vacuum.xr500`.

Add the card with your own entities:

```yaml
type: custom:xr500-map
vacuum: vacuum.xr500
watch:
  - image.your_robot_map
  - vacuum.xr500
  - sensor.your_robot_activity
```

## What was tested

On one real robot: the map, walls, forbidden areas, room names and settings, room order, joining and splitting rooms. Area and spot cleaning,
the schedule and the buttons of the robot entity were tested only with a simulated robot.
Joining and splitting change the map in the robot: save the map first.

## Privacy

The Access ID and Secret stay in your Home Assistant. Maps are downloaded from Tuya and kept in `config/.storage`. The integration talks
only to Tuya. Do not post those files in an issue: they show your home.

## For AI agents

Read [AGENTS.md](AGENTS.md) before installing or changing this integration.

## Thanks

What is known about the robot's commands and files comes from these projects, all MIT, and from Tuya's public documentation:
[tuya-vacuum](https://github.com/jaidenlabelle/tuya-vacuum),
[tuya_cloud_map_extractor](https://github.com/oven-lab/tuya_cloud_map_extractor),
[tuya-lds-vacuum-map](https://github.com/MotaLabs/tuya-lds-vacuum-map), xr500-re and Tuya's `@ray-js/robot-protocol`.
The fan icon in the card comes from [Material Design Icons](https://github.com/Templarian/MaterialDesign) (Apache 2.0).

## License

[MIT](LICENSE)
