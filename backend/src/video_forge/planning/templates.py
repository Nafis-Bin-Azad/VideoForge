"""Internal scene structure templates and shot pacing rules.

These constants are embedded into LLM prompts to guide the screenplay writer
and shot planner toward producing cinematic, well-structured video scenes
rather than vague or generic descriptions.
"""

DIALOGUE_SCENE_TEMPLATE = """\
Dialogue Scene Structure (8-12 shots):
1. Establishing wide shot — set location, time of day, mood
2. Medium two-shot — characters positioned, body language shows relationship
3. Dialogue close-up A — first speaker, expressive face, gestures while talking
4. Reaction close-up B — listener reacts with eyes, subtle expression change
5. Over-shoulder A->B — speaker continues, depth of field on listener
6. Over-shoulder B->A — listener responds, shift in power/dynamic
7. Insert shot — detail that matters (object, hand movement, symbolic item)
8. Reaction close-up A — emotional response to what was said
9. Medium two-shot — characters together, body language changed from shot 2
10. Wide or establishing — resolution, characters separate or come together
"""

ACTION_SCENE_TEMPLATE = """\
Action Scene Structure (6-10 shots):
1. Wide establishing — show the arena/battlefield/location of conflict
2. Medium shot — protagonist prepares, determined expression
3. Action wide — first clash, full body movement, dynamic camera
4. Close-up impact — hit lands, effect particle, expression of effort
5. Reaction medium — opponent recoils, shifts stance
6. Insert detail — weapon, special move charging, environmental destruction
7. Action close-up — intense exchange, rapid movement
8. Wide aftermath — result of clash, dust settles, characters repositioned
"""

EMOTIONAL_SCENE_TEMPLATE = """\
Emotional Confrontation Structure (6-8 shots):
1. Medium shot — characters face each other, tension in posture
2. Close-up A — pain/anger/sadness visible in eyes
3. Dialogue close-up B — speaks truth that hurts
4. Extreme close-up A — tears forming, jaw clenching, trembling
5. Wide pull-back — physical distance mirrors emotional distance
6. Close-up hands — clenching fists, reaching out, letting go
7. Close-up A — resolution on face, acceptance or determination
8. Wide shot — new arrangement, characters changed
"""

SUSPENSE_SCENE_TEMPLATE = """\
Suspense Scene Structure (6-8 shots):
1. Wide establishing — ominous setting, shadows, limited light
2. Medium tracking — character moves cautiously through environment
3. Close-up face — fear, alertness, sweat drops
4. Insert detail — threat element partially visible
5. Over-shoulder — character sees something, audience delayed reveal
6. Wide reveal — the source of tension fully visible
7. Reaction close-up — shock, fear, determination
8. Action or escape medium — character responds to threat
"""

SLICE_OF_LIFE_TEMPLATE = """\
Slice of Life Scene Structure (6-8 shots):
1. Wide establishing — peaceful setting, warm lighting
2. Medium shot — character in daily activity, comfortable posture
3. Close-up — small detail that brings joy (food, flower, pet)
4. Two-shot — friend/companion arrives, greeting gestures
5. Medium conversation — relaxed dialogue, natural body language
6. Insert — shared moment detail (passing object, laughing together)
7. Wide shot — characters together in their world
8. Transition — sunset, clock, seasonal marker
"""

SHOT_PACING_RULES = """\
Shot Duration Rules:
- Establishing shots: 3-5 seconds (set the scene, let audience breathe)
- Dialogue close-ups: 3-6 seconds (match spoken line length)
- Reaction shots: 2-3 seconds (quick emotional read)
- Action shots: 4-8 seconds (enough for movement to register)
- Insert/detail shots: 2-3 seconds (quick focus on important element)
- Transition shots: 2-4 seconds (smooth bridge between scenes)
- Emotional close-ups: 4-6 seconds (hold on the feeling)
- Two-shots/medium: 4-6 seconds (establish spatial relationship)
- Tracking run: 4-6 seconds (sustained chase/running movement)
- Dramatic zoom: 2-3 seconds (fast zoom impact, brief and punchy)
- Speed line: 2-4 seconds (quick burst of high-velocity action)
- Pan across: 4-6 seconds (slow reveal of environment or crowd)
- Aerial: 3-5 seconds (overhead geography/spatial context)
- Character intro: 3-5 seconds (dramatic entrance reveal)
- Power-up: 4-6 seconds (transformation buildup and release)
- Silhouette: 3-4 seconds (symbolic/dramatic beat)

Pacing Guidelines:
- Dialogue scenes: slower rhythm, 4-5s average per shot
- Action scenes: faster rhythm, 3-4s average per shot
- Chase scenes: rapid rhythm, 3-4s average, tracking and speed line heavy
- Emotional scenes: mixed, hold on key moments (5-6s), quick reactions (2s)
- Never have more than 3 shots of the same type in a row
- Alternate between close and wide to maintain visual interest
- Every 3-4 shots, include a wider shot to re-establish spatial awareness
- Use dramatic zoom and speed line sparingly — maximum 2 per scene for impact
"""

SHOT_TYPE_DESCRIPTIONS = {
    "establishing": "Wide shot showing location, environment, and mood. No character close-ups.",
    "medium_two_shot": "Two characters framed together, waist-up. Shows body language and spatial relationship.",
    "dialogue_closeup": "Head and shoulders of speaking character. Must show lip movement and facial expression.",
    "over_shoulder": "Camera behind one character looking at the other. Creates intimacy and perspective.",
    "reaction": "Quick close-up of character reacting to something. Eyes and micro-expressions key.",
    "insert": "Detail shot of important object, hand gesture, or environmental element.",
    "action_wide": "Full-body or wider shot for physical action. Characters must be moving significantly.",
    "transition": "Bridge shot between scenes. Can be environmental, symbolic, or temporal.",
    "emotional_closeup": "Slow, held close-up on face during emotional peak. Eyes are the focus.",
    "tracking_run": "Camera tracks alongside a running or moving character. Conveys speed and urgency with motion blur and dynamic framing.",
    "dramatic_zoom": "Rapid zoom-in on a character's face or key object. High-impact moment with sharp focus shift.",
    "speed_line": "Action shot with radial or horizontal speed lines emphasizing velocity. Character dashes, strikes, or lunges with motion blur.",
    "pan_across": "Slow horizontal pan across a landscape, crowd, or environment. Reveals scale and context gradually.",
    "aerial": "Bird's-eye or overhead shot looking down at the scene. Establishes geography and spatial relationships from above.",
    "character_intro": "Dramatic character entrance or reveal. Camera sweeps upward or pulls back to show the character in full, often with wind or lighting effects.",
    "power_up": "Character gathers energy, transforms, or activates an ability. Glowing aura, particles, hair rising, clothes rippling with radiating force.",
    "silhouette": "Character shown as a backlit silhouette against a bright or colored background. Dramatic, symbolic, often used for reveals or emotional weight.",
}

SCENE_TYPE_TO_TEMPLATE = {
    "dialogue": DIALOGUE_SCENE_TEMPLATE,
    "action": ACTION_SCENE_TEMPLATE,
    "emotional": EMOTIONAL_SCENE_TEMPLATE,
    "suspense": SUSPENSE_SCENE_TEMPLATE,
    "slice_of_life": SLICE_OF_LIFE_TEMPLATE,
}

WAN_PROMPT_STYLE_GUIDE = """\
WAN Animation Prompt Guide:
- Start with the action: "A girl turns her head to the left and smiles"
- Include body language: "crosses arms, shifts weight, leans forward"
- Specify motion direction: "walks from left to right", "camera pans upward"
- Include expression details: "eyes widen with surprise, mouth opens slightly"
- Add environmental motion: "wind blows hair, leaves scatter, water ripples"
- For dialogue shots: "character speaks animatedly, gestures with right hand"
- For reaction shots: "character's eyes narrow, slight frown, body tenses"
- Avoid static descriptions: never say "standing still" or "posing"
- Every prompt must describe MOVEMENT, not just appearance
"""

LTX_PROMPT_STYLE_GUIDE = """\
LTX-2.3 Prompting Guide (from official Lightricks documentation):

FORMAT:
- Write as a SINGLE FLOWING PARAGRAPH in present tense
- Aim for 4-8 descriptive sentences
- Match detail level to shot scale (close-ups need more detail than wide shots)
- Describe camera movement relative to the subject

SIX KEY ELEMENTS (include ALL in every prompt):
1. SHOT ESTABLISHMENT — Use cinematography terms matching the genre:
   close-up, medium shot, wide establishing, over-shoulder, tracking shot, dolly-in,
   dolly-out, dolly-left, dolly-right, jib-up, jib-down, handheld, static frame,
   overhead view, low-angle, bird-eye, crane shot, rack focus
2. SCENE SETTING — Describe lighting (flickering candles, neon glow, natural sunlight,
   dramatic shadows, backlighting, rim light), textures (rough stone, smooth metal,
   worn fabric, glossy surfaces), color palette (vibrant, muted, monochromatic,
   high contrast), atmosphere (fog, rain, dust, smoke, particles)
3. ACTION DESCRIPTION — Write core action as a natural sequence flowing from beginning
   to end. Use temporal flow: slowly, gradually, suddenly, over several seconds.
   Describe motion as a complete sequence, not a frozen pose
4. CHARACTER DEFINITION — Include age, hairstyle, clothing, distinguishing features.
   Express emotion through PHYSICAL CUES (clenched jaw, glistening eyes, trembling
   lips), never abstract labels alone. Include fabric movement and hair physics
5. CAMERA MOVEMENT — Specify how and when: "camera follows", "tracks left", "pans
   across", "circles around", "tilts upward", "pushes in", "pulls back".
   IMPORTANT: Describe how subjects appear AFTER the movement to help the model
   complete the motion accurately
6. AUDIO — Clearly describe ambient sound, music, speech, or singing.
   Place spoken dialogue in quotation marks. Specify language/accent if needed.
   LTX-2.3 generates synchronized audio

CAMERA LANGUAGE REFERENCE:
- Follows / Tracks / Pans across / Circles around / Tilts upward
- Pushes in / Pulls back / Overhead view / Handheld movement
- Over-the-shoulder / Wide establishing / Static frame
- Jib up / Jib down / Dolly in / Dolly out / Dolly left / Dolly right

VISUAL STYLE CATEGORIES:
Animation: stop-motion, 2D, 3D, claymation, hand-drawn, cel-shaded
Stylized: comic book, cyberpunk, 8-bit pixel, surreal, minimalist, painterly
Cinematic: period drama, film noir, fantasy, epic, thriller, romance, arthouse

PACING AND TEMPORAL EFFECTS:
- Slow motion, time-lapse, rapid cuts, lingering shot, continuous shot
- Freeze-frame, fade-in/fade-out, seamless transition, sudden stop
- Motion blur, depth of field shifts, particle systems

WHAT WORKS WELL:
- Cinematic compositions with thoughtful lighting and shallow depth of field
- Emotive human moments with subtle gestures and facial nuance
- Atmosphere: fog, mist, golden-hour light, rain, reflections
- Clear camera language: "slow dolly in", "handheld tracking shot"
- Stylized aesthetics: painterly, noir, analog film, cel-shaded animation
- Lighting and mood: backlighting, rim light, flickering lamps, color palettes
- Characters can talk and sing; multiple languages supported

WHAT TO AVOID:
- Internal emotional state labels without physical cues
- Readable text and logos (not reliable in generation)
- Complex chaotic physics (though dancing is OK)
- Overloaded scenes with too many characters or simultaneous actions
- Conflicting lighting from multiple incompatible sources
- Quality tags like 'masterpiece', '8k', 'best quality' (Gemma 3 ignores them)
- Overcomplicated prompts — start simple, layer complexity gradually

STYLE-SPECIFIC LTX TIPS:
- For realistic style: prefix prompts with "Cinematic photorealistic scene, natural lighting, film-quality production."
- For animation style: prefix prompts with "Anime scene - 2D anime cel-shaded art style."
- Describe character features concretely: physical cues, hair, clothing, movement.
- Use cinematic visual vocabulary: dolly-in, tracking shot, over-the-shoulder, rack focus.
- For dialogue scenes, describe mouth movement and expression changes explicitly:
  "lips part to speak, eyes narrowing with determination."
- Keep spoken dialogue in quotation marks with speaker attribution nearby.
- For scenes up to 20 seconds, a single comprehensive paragraph works best.
- For longer scenes, write one paragraph per distinct visual moment or camera setup.

EXAMPLE PROMPT (REALISTIC):
"Cinematic photorealistic scene, natural lighting, film-quality production, sharp focus,
stable character identity, coherent background perspective, cinematic widescreen 16:9 composition.
The camera starts in a tight cinematic close-up of a woman and a man in their 30s in a warm
sunny backyard, facing each other with serious expressions. The woman, emotional, eyes glistening,
says softly, 'That is it... Dad has lost it. And we have lost Dad.' The man exhales, slightly
annoyed, his brow furrowing: 'Stop being so dramatic, Jess.' A beat passes as he glances aside,
then mutters defensively, 'He is just having fun.' The camera slowly pans right, revealing the
grandfather in the garden wearing enormous butterfly wings, waving his arms with full commitment
as he shouts 'Wheeeew!' The woman covers her face, on the verge of tears. Birds sing in the warm
afternoon air and distant wind chimes ring softly."

EXAMPLE PROMPT (CINEMATIC):
"A close-up shot focuses on a young woman with dark braided hair and a worn
leather jacket standing in a rain-soaked alley, neon signs reflecting off the
wet pavement in streaks of pink and blue. She displays glistening eyes and a
clenched jaw, then slowly raises her hand toward the camera over two seconds.
The camera pushes in gradually toward her face, settling into an extreme
close-up where only her eyes fill the frame. Steady rainfall patters on
metal surfaces as she speaks: 'I won't let this end here.'"
"""

SINGLE_SCENE_DIALOGUE_TEMPLATE = """\
Single-Scene Dialogue Structure (3-8 shots):
1. Establishing — wide shot, one location, set mood and time, characters visible
2. Medium two-shot — both characters present, body language establishes dynamic
3. Dialogue close-up — first speaker delivers key line, facial expression central
4. Response / over-shoulder — other character responds, shift in dynamic
5. Reaction — emotional impact of what was said, held close-up
6. Resolution medium — characters in new emotional state, scene wraps
"""

SINGLE_SCENE_CONFRONTATION_TEMPLATE = """\
Single-Scene Confrontation Structure (4-7 shots):
1. Establishing — location, tension in atmosphere, characters at distance
2. Medium approach — one character steps forward, the other holds ground
3. Dialogue challenge — close-up of challenger, intense delivery
4. Reaction — close-up of challenged, processing what was said
5. Escalation — over-shoulder or medium, physical tension increases
6. Emotional peak — extreme close-up, the moment of truth
7. Aftermath — medium or wide, new reality after confrontation
"""

SINGLE_SCENE_ACTION_TEMPLATE = """\
Single-Scene Action Structure (4-8 shots):
1. Wide establishing — arena/location, combatants in position
2. Approach — characters prepare, battle stance, tension builds
3. First exchange — dynamic wide shot, attack and dodge
4. Impact reaction — close-up of hit or near-miss, effort visible
5. Counter — reverse angle, opponent strikes back
6. Determination — close-up on protagonist, inner resolve
7. Decisive moment — climactic action, full commitment
8. Result — wide aftermath, winner/loser or stalemate revealed
"""

SINGLE_SCENE_TRAINING_TEMPLATE = """\
Single-Scene Training Structure (4-6 shots):
1. Training ground — establishing shot of location, equipment visible
2. Warm-up — medium shot, character begins exercises
3. Effort — action wide, intense training movement
4. Coaching moment — close-up dialogue, advice or encouragement
5. Push through — action shots of peak effort, sweat and strain
6. Achievement — emotional close-up, satisfaction or exhaustion
"""

SINGLE_SCENE_TEMPLATES = {
    "dialogue": SINGLE_SCENE_DIALOGUE_TEMPLATE,
    "confrontation": SINGLE_SCENE_CONFRONTATION_TEMPLATE,
    "action": SINGLE_SCENE_ACTION_TEMPLATE,
    "training": SINGLE_SCENE_TRAINING_TEMPLATE,
    "emotional": SINGLE_SCENE_CONFRONTATION_TEMPLATE,
    "slice_of_life": SINGLE_SCENE_DIALOGUE_TEMPLATE,
    "chase": SINGLE_SCENE_ACTION_TEMPLATE,
}
