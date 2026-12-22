---
name: videoforge-animation
description: Choose camera motion or coded stick-figure scenes for VideoForge shots.
---

# Choose the motion

**Camera** works on any picture: `still`, `push`, `pull`, `pan`, `fade`, or `keyframes`, which moves from `zoom`, `x`, `y` to `end_zoom`, `end_x`, `end_y`. Do not give neighbours the same move.

**Coded stage** scenes are drawn by the computer, look the same every time and need no image model. Use them for gestures, reactions, maps and comparisons:

```json
{"provider":"stage","stage":{"backdrop":"savanna",
 "actors":[{"rig":"scout","x":0.3,"to_x":0.3,"action":"point","mood":"worried"},
           {"rig":"friend","x":1.15,"to_x":0.72,"facing":"left","action":"walk"}],
 "props":[{"kind":"alert","x":0.3,"y":0.2,"at":0.3}]}}
```

Send this through `edit_shots`, then draw the shot with `generate_image`. Actions: idle, walk, run, point, wave, talk, stop, think, celebrate. Moods: neutral, happy, worried, shocked, sad, angry. Props: tree, bird, lion, fire, sun, moon, cloud, question, idea, alert, arrow, bubble, label, map, bars. `bars` needs `values` taken from the sources.

Use only rigs that belong to the shot's cast, so the same person never changes appearance between shots.

The project's `animation` setting (`light`, `balanced`, `rich`) controls how much motion a new script gets.
