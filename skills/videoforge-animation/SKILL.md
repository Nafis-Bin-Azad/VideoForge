---
name: videoforge-animation
description: Choose camera motion, transitions, marks or coded stick-figure scenes for VideoForge shots.
---

# Choose the motion

**Camera** works on any picture. Set `motion` with `edit_shots`: `still`, `push`, `pull`, `pan`, `fade`, `parallax`, or `keyframes`, which moves from `zoom`, `x`, `y` to `end_zoom`, `end_x`, `end_y`. Zoom runs from 1 to 3, positions from 0 to 1. Do not give neighbours the same move.

**Transition** is how a shot begins: `cut`, `crossfade`, `black`, `white`, `wipe`, `slide`. Keep `cut` for most shots and use the others when a chapter begins.

**Marks and titles** are `layers` on a shot. A layer has exactly one of `text`, `asset` or `mark` (`circle`, `underline`, `spotlight`, `arrow`), with `x`, `y`, `scale`, and `start` and `end` from 0 to 1 of the shot. `enter` and `leave` are `none`, `fade`, `pop` or `slide`.

```json
{"layers":[{"mark":"circle","x":0.62,"y":0.4,"scale":0.2,"start":0.3,"end":0.9,"enter":"pop"}]}
```

Sending `layers` replaces the whole list, so include the ones that should stay.

**Coded stage** scenes are drawn by the computer, look the same every time and need no image model. Use them for gestures, reactions, maps and comparisons:

```json
{"provider":"stage","stage":{"backdrop":"savanna",
 "actors":[{"rig":"scout","x":0.3,"to_x":0.3,"action":"point","mood":"worried"},
           {"rig":"friend","x":1.15,"to_x":0.72,"facing":"left","action":"walk"}],
 "props":[{"kind":"alert","x":0.3,"y":0.2,"at":0.3}]}}
```

Send this through `edit_shots`, then draw the shot with `generate_image`.

- Backdrops: paper, savanna, city, night, cave, snow, sea, asset.
- Actions: idle, walk, run, point, wave, talk, stop, think, celebrate.
- Moods: neutral, happy, worried, shocked, sad, angry.
- Props: tree, bird, lion, fire, sun, moon, cloud, question, idea, alert, arrow, bubble, label, map, bars, linechart, timeline, route, versus, counter.

Charts take their numbers from `values`, up to 8. Use only numbers from the sources.

Use only rigs that belong to the shot's cast, so the same person never changes appearance between shots.

The project's `animation` setting (`light`, `balanced`, `rich`) controls how much motion a new script gets.
