#!/usr/bin/env python3
"""
MS-11 ("Silent Machines: How Ancient Builders Mastered Gravity, Wind & Water")
Episodes 4 and 5 Locked Documentary Scripts (SOP-03 / ABR-AG-SOP-v2.1)
=============================================================================
- Continuous Master Voice Track (Stem 1), 0 per-scene audio padding
- Decoupled visual pacing across exact 901.00s (15:01), min hold >= 15.0s
- Spoken Word Budget: 1,650 - 1,850 words per 15-minute episode
- Zero ellipses (...), zero [PAUSE] markers, zero musical references.
"""

from __future__ import annotations

MS11_E04_LINES: list[tuple[int, str]] = [
    # Segment A (01..07): Quiet Introduction & Site Overview (00:00 - 02:00)
    (1, "Across the sun-baked semi-arid plains of Gujarat in western India, where fierce dry seasons stretch for eight months between brief monsoon rains, some of the grandest architecture vanishes downward into the earth."),
    (2, "Walking across the flat ochre ground near the historic town of Patan, a traveler sees no towering dome or tall spire rising above the trees until reaching the very brink of a carved chasm."),
    (3, "Suddenly, the earth opens into a breathtaking inverted monument of golden sandstone: seven terraced stories of symmetrical staircases, cool shaded pavilions, and carved stone corridors descending twenty-seven meters underground."),
    (4, "At the tranquil bottom of this subterranean gallery lies a still, mirror-dark pool of clear groundwater, shielded from scorching desert winds and glaring midday sunlight by thousands of tons of stone."),
    (5, "Welcome to Silent Machines, Episode Four: Stepwells of Gujarat, a calm documentary exploring how ancient Indian hydraulic architects harnessed thermal mass and monsoon groundwater harvesting without mechanical pumps."),
    (6, "Centered on Rani-ki-Vav, the Queen's Stepwell at Patan, inscribed by the UNESCO World Heritage Centre under Reference 922, this subterranean sanctuary merges sacred artistry with timeless hydro-engineering."),
    (7, "To understand how a stepped pit carved into alluvial earth can harvest seasonal rain and cool the desert air by eight degrees, we descend slowly from the sunlit rim."),

    # Segment B (08..26): Passive Physics & Material Geometry (02:00 - 07:00)
    (8, "The climate of northern Gujarat presents a sharp seasonal rhythm: for a few intense weeks each summer, monsoon clouds drench the plains, followed by long months of relentless dry heat."),
    (9, "Surface ponds dug into open fields suffer rapid evaporation under forty-five-degree afternoon sun, leaving cracked mudflats long before the next summer rains return across the Arabian Sea."),
    (10, "Yet deep beneath the sandy alluvial plains of the Saraswati River valley lies a vast natural reservoir: permeable layers of gravel and sandstone holding recharged monsoon groundwater."),
    (11, "A conventional narrow village well can reach that deep water with a rope and bucket, yet only one or two people can draw water at a time beneath the blistering sun."),
    (12, "Ancient Indian engineers solved both evaporation and access at once by inventing the vav, or stepwell, elongating the vertical well shaft into a wide, stepped architectural descent."),
    (13, "Commissioned in the eleventh century during the Solanki dynasty, Rani-ki-Vav extends sixty-four meters in length and twenty meters in width, stepping gracefully downward like an inverted temple."),
    (14, "As the groundwater table rises high during the August monsoon and recedes slowly through dry winter and spring months, the water simply climbs or retreats along the wide stone stairs."),
    (15, "At every season of the year, villagers could walk calmly down the exact number of steps needed to reach the water's edge, filling copper and clay vessels without complex hoists."),
    (16, "Even more remarkable is the passive microclimate created inside this sunken stone geometry, which operates as a silent thermal sanctuary throughout the hottest afternoons of May."),
    (17, "First, the deep subterranean walls are backed directly by thousands of cubic meters of stable earth, whose deep underground temperature remains close to the cool annual average year-round."),
    (18, "Second, the multi-tiered sandstone pavilions spanning across the stepped trench block direct overhead sunlight from striking the lower galleries and the calm cistern water below."),
    (19, "Because warm outdoor air is lighter and more buoyant than cool dense air, hot surface winds sweeping across the dusty plain glide right over the open top rim without plunging downward."),
    (20, "Meanwhile, cool dense air chilled by contact with the shaded sandstone pillars and the evaporating water surface pools quietly at the bottom of the seven-story shaft like an invisible lake."),
    (21, "Measurements inside historic Gujarati stepwells confirm that air down in the lower pillared galleries stays five to eight degrees Celsius cooler than the sunlit courtyard just twenty meters above."),
    (22, "That thermal stratification happens continuously with zero moving parts: shade blocks solar gain, deep earth absorbs heat, and cold air settles naturally by gravity along the lowest stairs."),
    (23, "Look closely at the stepped geometric rhythm of the flights themselves, where hundreds of crisp right-angled sandstone steps crisscross down the terraced flanks in repeating diamond patterns."),
    (24, "Those intersecting staircases were not carved merely for visual harmony; they allowed dozens of people carrying heavy water jars to descend and ascend simultaneously along separate cool landings."),
    (25, "Every pavilion landing offered a broad stone bench bathed in filtered twilight, turning the daily chore of gathering water into a quiet communal pause away from the desert glare."),
    (26, "In this way, passive thermal physics shaped daily human rhythm, inviting travelers, farmers, and townspeople alike into a hushed subterranean oasis carved right into the water table."),

    # Segment C (27..45): Structural Mechanics & Environmental Adaptation (07:00 - 12:00)
    (27, "Building a seven-story open trench twenty-seven meters deep in soft alluvial soil posed an immense structural challenge: how to keep the surrounding earth from crushing the sidewalls inward."),
    (28, "Whenever you excavate a deep vertical pit in sandy clay, the massive weight of the earth around the perimeter exerts tremendous horizontal lateral pressure inward against every wall."),
    (29, "To resist that relentless earthen squeeze without steel girders or reinforced concrete, the Solanki builders engineered Rani-ki-Vav as a tightly braced three-dimensional stone frame."),
    (30, "Running horizontally across the width of the trench at every terraced level stand rows of heavy sandstone beam-and-pillar pavilions called kutas, spanning smoothly from the north wall to the south wall."),
    (31, "These carved pillared galleries act as monumental horizontal compression struts, transferring inward earth pressure from one side directly across the open void into the opposing wall."),
    (32, "At the deepest end of the complex, where lateral soil pressure and hydrostatic groundwater pressure reach their peak, the rectangular stepped corridor transitions into a massive circular well shaft."),
    (33, "A circular masonry ring distributes radial inward pressure uniformly around its entire circumference in pure hoop compression, making the deep cylindrical well virtually immune to inward buckling."),
    (34, "Every sandstone block throughout the seven stories was dressed with razor precision and joined using dry-fitted interlocking mortise-and-tenon notches reinforced with recessed iron and copper clamps."),
    (35, "Because the stonework was assembled in balanced compression rather than relying on fragile mortar beds, the structure withstood centuries of monsoon saturation and even regional earthquakes."),
    (36, "Beneath the lowest stepped tank, builders also cut narrow horizontal percolation channels into the surrounding sandy strata so monsoon water could recharge the cistern naturally from the sides."),
    (37, "At the very top of the perimeter rim, a raised stone parapet wall encircled the excavation, preventing muddy surface runoff and windblown debris from spilling directly into the clean drinking reserve."),
    (38, "Instead, monsoon rainwater soaked slowly through the surrounding fields and permeable sand layers, undergoing natural geological filtration before entering the deep cylindrical well crystal clear."),
    (39, "Covering the vertical retaining walls between the bracing pavilions are more than five hundred major sandstone sculptures and over a thousand smaller carved reliefs depicting serene classical figures."),
    (40, "Even these intricate carvings played a quiet practical role: the deep recessed niches broke up harsh reflected glare and softened subterranean echoes into a calm, hushed acoustic stillness."),
    (41, "When the nearby Saraswati River shifted its course and flooded the plain with thick layers of fine alluvial silt centuries later, Rani-ki-Vav vanished almost completely beneath the earth."),
    (42, "Remarkably, that soft blanket of river silt acted as a protective cushion, sealing the delicate sandstone carvings away from wind erosion and preserving them in crisp detail for generations."),
    (43, "When archaeologists carefully excavated the buried silt during the late twentieth century, the entire seven-story stone frame emerged structurally sound, its pillars still holding the earth apart."),
    (44, "Across Gujarat and neighboring Rajasthan, hundreds of similar stepwells once lined historic trade routes, spaced a quiet day's walk apart so caravans could rest in cool subterranean shade."),
    (45, "Each stepwell functioned simultaneously as a monsoon recharge basin, a community water reserve, a passive desert cooler, and an enduring civic monument built from local sandstone."),

    # Segment D (46..56): Enduring Legacy & Quiet Closing (12:00 - 15:00)
    (46, "Today, as modern cities across semi-arid India face falling groundwater levels and rising summer heat, urban hydrologists are returning to ancient stepwells with renewed respect."),
    (47, "Rather than letting brief monsoon downpours rush uselessly down paved concrete storm drains into the sea, restored stepwells once again capture, filter, and bank seasonal rain underground."),
    (48, "Every quiet architectural decision inside Rani-ki-Vav demonstrates how deeply ancient builders understood both soil mechanics and thermal comfort without a single watt of electricity."),
    (49, "Heavy stone pavilions brace the earth apart, deep shadow shields the water from desert evaporation, and cool dense air settles gently over every carved sandstone landing."),
    (50, "Standing on the fourth shaded gallery today, the dry heat of the plain above feels worlds away, replaced by the quiet hush of cool stone and faint footsteps echoing softly below."),
    (51, "Far down in the circular well shaft, the still dark surface of the groundwater reflects a small square of pale sky, undisturbed by pumps, pipes, or hurry."),
    (52, "Nothing here forces nature to yield; the architecture simply steps patiently downward to meet the water table where it rests safely beneath the sun."),
    (53, "That single inverted monument reminds us that the smartest way to survive a harsh climate is often to build with the earth's own cool depth and quiet rhythm."),
    (54, "In Episode Five, the finale of Silent Machines, we rise out of the cool subterranean earth into open river valleys to witness the precision hydraulic gradient of Roman aqueducts."),
    (55, "Spanning fifty kilometers of hills and valleys at an average drop of just thirty-four centimeters per kilometer, the three-tiered limestone arches of Pont du Gard carried spring water purely by gravity."),
    (56, "For now, linger calmly in the shaded sandstone hush of the stepwell, where quiet stone geometry holds seasonal rain cool and clear beneath the desert floor."),
]

MS11_E05_LINES: list[tuple[int, str]] = [
    # Segment A (01..07): Quiet Introduction & Site Overview (00:00 - 02:00)
    (1, "Rising nearly fifty meters above the tranquil emerald current of the Gardon River in southern France, three stacked tiers of honey-colored limestone arches span the wooded valley in complete silence."),
    (2, "Built nearly two thousand years ago without modern cranes, hydraulic cement, or steel cables, this monumental bridge carried forty thousand cubic meters of fresh spring water every single day."),
    (3, "Yet the famous three-tiered arcade of the Pont du Gard represents less than one percent of a far longer, almost invisible machine: a fifty-kilometer gravity water channel winding toward Nimes."),
    (4, "Across rocky limestone ridges, buried stone trenches, hillside tunnels, and sweeping valley bridges, Roman surveyors guided spring water for fifty kilometers with a total drop of barely seventeen meters."),
    (5, "Welcome to Silent Machines, Episode Five, our series finale: Roman Aqueducts, a calm documentary exploring precision hydraulic gradients, mortarless masonry arches, and gravity-driven water delivery."),
    (6, "Inscribed by the UNESCO World Heritage Centre under Reference 344, the Pont du Gard stands as the crowning structural masterpiece of the ancient Nimes aqueduct system."),
    (7, "To understand how Roman engineers surveyed a millimeter-scale slope across fifty kilometers of rugged terrain, we begin beside the quiet limestone spring at Uzes."),

    # Segment B (08..26): Passive Physics & Material Geometry (02:00 - 07:00)
    (8, "In the first century, the thriving Roman colony of Nemausus, known today as Nimes, outgrew its local spring and needed a steady, unfailing supply of clean water for fountains, baths, and homes."),
    (9, "Twenty kilometers away as the crow flies, near the hillside town of Uzes, the clear Eure spring gushed reliably from porous limestone hills at an elevation slightly higher than Nimes."),
    (10, "Between the spring and the city lay a formidable tangle of rocky gorges, wooded limestone hills, and the broad Gardon River valley, where sudden autumn floods could surge fifteen meters high."),
    (11, "Roman hydraulic engineers knew that water moves effortlessly through an open channel purely by gravity, provided the channel maintains a gentle, unbroken downward slope from source to destination."),
    (12, "If they had tried to run a straight pipeline up and down the hills, immense water pressure at the bottom of deep valleys would have burst stone conduits and leaked through lead joints."),
    (13, "Instead, they chose a winding fifty-kilometer contour route hugging the natural hillsides so the water stayed near a single steady elevation all the way from Uzes to Nimes."),
    (14, "The elevation difference between the spring intake at Uzes and the receiving basin in Nimes was only seventeen meters across fifty full kilometers, an astonishing average slope of thirty-four centimeters per kilometer."),
    (15, "Along certain flat valley stretches approaching the Pont du Gard, the channel drops by only seven millimeters across one hundred meters, a gradient finer than the tilt of a calm dining table."),
    (16, "Achieving that hair-thin precision without optical transits or satellite levels required a simple, remarkably accurate wooden instrument called the chorobates."),
    (17, "The chorobates was a long, straight timber bench roughly six meters in length, fitted with weighted plumb lines at each corner and a narrow water-filled groove carved right along its upper beam."),
    (18, "Because standing water inside that narrow wooden trough always seeks a true horizontal plane under Earth's gravity, surveyors could sight across calibrated wooden poles even on breezy hillsides."),
    (19, "Step by patient step across fifty kilometers of scrub oak and limestone ridges, survey teams staked out a continuous downward path where water flowed smoothly without ever rushing or stagnating."),
    (20, "For more than ninety percent of its fifty-kilometer journey, the Nimes aqueduct did not travel on tall dramatic bridges at all; it ran quietly underground inside a vaulted stone trench."),
    (21, "Carved into bedrock or built of mortared rubble beneath a cool earth cover, the subterranean channel shielded the water from summer heat, fallen leaves, and surface contamination."),
    (22, "Inside the rectangular stone trough, roughly one meter wide and nearly two meters tall, builders applied multiple coats of waterproof pink mortar called opus signinum, blended from lime and crushed terracotta."),
    (23, "Where the floor met the sidewalls, masons molded smooth quarter-round fillets of waterproof mortar, eliminating sharp corners where silt could gather or water pressure could open hairline cracks."),
    (24, "Above the water flowed a cool pocket of air beneath flat limestone capstones, allowing maintenance workers to descend through periodic stone manholes and clear away accumulated mineral scale."),
    (25, "Every drop of water traveling that fifty-kilometer course took roughly twenty-seven hours to glide from the spring at Uzes into the city fountains of Nimes at a calm walking pace."),
    (26, "No valves forced it forward and no pumps lifted it upward; the entire city drank from a quiet river balanced on a hairline slope carved by gravity and patience."),

    # Segment C (27..45): Structural Mechanics & Environmental Adaptation (07:00 - 12:00)
    (27, "Only where the winding contour channel confronted the wide, steep-walled gorge of the Gardon River did the Roman builders have to lift the waterway high across open air."),
    (28, "To carry the water channel smoothly across the river valley without breaking its thirty-four-centimeter-per-kilometer slope, they constructed the Pont du Gard, rising forty-eight point eight meters above low water."),
    (29, "Every golden yellow limestone block in the bridge was quarried less than a kilometer away along the riverbank, split cleanly along natural bedding planes into massive blocks weighing up to six tons."),
    (30, "Remarkably, the huge lower and middle tiers of the Pont du Gard were assembled completely dry, without a single trowelful of mortar between their precision-dressed limestone voussoirs."),
    (31, "Like the dry-stone walls of Episode Three elevated to monumental scale, each wedge-shaped arch stone locks tightly against its neighbors purely through downward gravity and stone-on-stone friction."),
    (32, "Look closely at the piers of the lowest tier standing right inside the rocky riverbed: their upstream faces are shaped like sharp triangular ship prows called cutwaters."),
    (33, "Those angled stone prows part rushing autumn floodwaters smoothly around the bridge piers, reducing turbulence and protecting the foundations from floating timber and surging gravel."),
    (34, "The first tier spans the valley with six broad semicircular arches, the widest stretching more than twenty-four meters directly over the main river channel so no pier stands in deep fast current."),
    (35, "Above it rises a second tier of eleven tall, graceful arches aligned directly over the massive lower piers, channeling the immense weight of stone straight downward into bedrock."),
    (36, "Crowning the entire monument is a delicate third tier of thirty-five smaller arches supporting the enclosed rectangular water conduit, its mortarless capstones sealing the cool stream against desert wind."),
    (37, "Look closely at the weathered stone faces of the bridge today and you can still see small rectangular limestone blocks jutting peacefully outward along the piers and inner arch curves."),
    (38, "Those projecting bosses were not accidental leftovers; Roman masons intentionally left them in place to support wooden scaffolding frames during construction and future repair without drilling into the arches."),
    (39, "Many individual stones also still bear crisp chiseled Roman numerals and directional marks carved at the quarry, guiding builders to lift each numbered block into its exact waiting slot."),
    (40, "Even the subtle horizontal curve of the upper bridge, bowing barely a few centimeters upstream against the river's flow, reflects attentive structural balance across the wide gorge."),
    (41, "After gliding smoothly across the Pont du Gard and continuing along thirty more kilometers of hillside trenches and stone tunnels, the spring water finally entered the northern wall of Nimes."),
    (42, "There it flowed calmly into a circular stone distribution chamber called the castellum divisorium, a masterpiece of passive urban hydraulics still visible in Nimes today."),
    (43, "Inside that round basin, fine limestone silt settled quietly to the stone floor before clean water exited through ten circular lead-pipe outlets set at carefully graded heights."),
    (44, "Public drinking fountains stood lowest so they received water even in dry seasons, while public baths and private courtyards drew from higher outlets only when full spring flow arrived."),
    (45, "For nearly five centuries, this silent limestone aqueduct delivered clear mountain water to Nimes, until gradual mineral carbonate deposits and shifting medieval upkeep finally stilled its channel."),

    # Segment D (46..56): Enduring Legacy & Quiet Closing (12:00 - 15:00)
    (46, "Yet long after the water stopped flowing along its top trough, the three-tiered limestone arches of the Pont du Gard remained standing calmly above the Gardon River."),
    (47, "Medieval travelers walked across its lower roadway, Renaissance architects measured its dry-fitted stone joints in wonder, and flood after flood surged harmlessly past its triangular stone cutwaters."),
    (48, "Two thousand years of rain, wind, and river currents have gently softened the golden limestone edges, yet every arch still holds its exact semicircular curve in pure gravitational compression."),
    (49, "As we reach the close of Silent Machines, step back and see the single quiet thread uniting all five ancient structures we have visited across four regions of the world."),
    (50, "Beneath the Persian desert, hand-carved qanats guided mountain snowmelt for kilometers along a hairline slope, letting gravity deliver cool water without a single mechanical pump."),
    (51, "Above the mud-brick alleys of Yazd, tall windcatchers and conical yakhchal domes harnessed dry breezes and clear night skies to cool summer halls and freeze solid winter ice."),
    (52, "Across misty upland hills, mortarless dry-stone walls stood calm for centuries by trading rigid cement for balanced weight, clean drainage, and honest stone-on-stone friction."),
    (53, "Deep beneath the plains of Gujarat, seven-story sandstone stepwells stepped gracefully down to meet monsoon groundwater, creating cool shaded sanctuaries out of earth and stone."),
    (54, "And here in southern France, the Roman arches of Pont du Gard carried fifty kilometers of spring water across valleys on a millimeter drop surveyed by timber and standing water."),
    (55, "None of these machines burned fuel, rattled with gears, or fought the landscape with noise; every one succeeded by listening carefully to gravity, wind, water, and stone."),
    (56, "Let that quiet timeless rhythm settle calmly around you now, as steady limestone water glides softly onward through the warm evening valley."),
]
