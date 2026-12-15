# Relation catalogue v1: review sheet for an agronomist

- Belongs to: ADR-064 §3 and §3.1. Catalogue version on this sheet: `adr-064.1`.
- State on 2026-12-14: **UNVERIFIED. 26 of 26 lines are `unreviewed`.** The list was written by a software
  architect from general greenhouse physics. No grower or agronomist has read it.
- Who fills it in: an agronomist or an experienced grower. About 30 minutes.
- Please fill it in **before** you look at any result of the measurement on the greenhouse data. If you have
  already seen results, say so on the last line.

## How to read a line

"A -> B" means: when A changes, B should follow. "Plus" means B goes up when A goes up. "Minus" means B goes down
when A goes up. "Lag" is how long B may take to follow. "Day" or "Night" says when the link is tested; no word
means always. The software later tests every line on each greenhouse's own data, so a line that is true in general
but not in one house does no harm. A line with the wrong direction or a far too short lag does harm: the link is
then thrown out.

For each line choose one:

- **confirmed**: right as written.
- **changed**: right idea, but write what to change (direction, lag, day or night).
- **struck**: wrong, or not a direct link. One word of why is enough.

## Checklist for every line

1. Is the direction (plus or minus) right in a normal production greenhouse?
2. Is it right in every season, or only with heating on, or only with vents open? If only sometimes, say when.
3. Is the lag range wide enough? Give the shortest and the longest time you would expect.
4. Is the link direct? If A acts on B only through a third thing, name the third thing.
5. Does it depend on the type of greenhouse or equipment (glass or foil, shade screen or energy screen, CO2
   dosing or not)? If yes, say which.

## Temperature

| # | Link | As written | Note from the document check | confirmed / changed / struck, and what |
|---|---|---|---|---|
| 1 | Sun radiation or PAR -> air temperature inside | Plus. Lag 0-2 h. Day | | |
| 2 | Sun radiation or PAR -> plant (canopy) temperature | Plus. Lag 0-1 h. Day | No project document supports it | |
| 3 | Outdoor temperature -> air temperature inside | Plus. Lag 0-3 h | | |
| 4 | Air temperature -> plant temperature | Plus. Lag 0-30 min | | |
| 5 | Heating pipe temperature -> air temperature | Plus. Lag 15 min-3 h. Night | Is "night" right, or should it be "while heating is on"? The computer also heats the pipe more *because* the air is cold: can the two then move in opposite directions? | |
| 6 | Heating setpoint -> pipe temperature (control) | Plus. Lag 0-2 h | | |
| 7 | Heating setpoint -> air temperature (control) | Plus. Lag 0-3 h. Night | Acts through the pipe (lines 6 and 5). Keep as its own line? | |

## Humidity

| # | Link | As written | Note from the document check | confirmed / changed / struck, and what |
|---|---|---|---|---|
| 8 | Air temperature -> relative humidity | Minus. Lag 0-30 min | By day the crop adds water to the air when it gets warm and bright. Does humidity still fall then? At 100 % it cannot follow at all | |
| 9 | Air temperature -> humidity deficit | Plus. Lag 0-30 min. Calculated value: never used as proof of a fault | Changed on 2026-12-14: where the climate computer calculates the deficit from temperature and humidity, this link holds by calculation | |
| 10 | Relative humidity -> humidity deficit | Minus. Lag 0-15 min. Calculated value: never used as proof of a fault | | |
| 11 | Heating pipe temperature -> relative humidity | Minus. Lag 15 min-3 h. Night | Acts mostly through air temperature (lines 5 and 8). Keep as its own line? | |
| 12 | Outdoor humidity -> indoor humidity | Plus. Lag 0-3 h | No project document supports it. Is relative humidity the right thing to compare, or the amount of water in the air? | |

## Ventilation

| # | Link | As written | Note from the document check | confirmed / changed / struck, and what |
|---|---|---|---|---|
| 13 | Vent position -> relative humidity | Minus. Lag 0-1 h | | |
| 14 | Vent position -> air temperature | Minus. Lag 0-1 h. Day | Opposite of line 15 on purpose | |
| 15 | Air temperature -> vent position (control: the computer opens vents when warm) | Plus. Lag 0-30 min | Opposite of line 14 on purpose. The data decides which one shows | |
| 16 | Ventilation setpoint -> vent position (control) | Minus. Lag 0-1 h | No project document gives the direction | |
| 17 | Rain -> vent position (control: vents close) | Minus. Lag 0-30 min | No project document supports it | |
| 18 | Wind speed -> air temperature | Minus. Lag 0-1 h | No project document supports it. Only with vents open? Only when it is colder outside? | |
| 19 | Vent position -> CO2 | Minus. Lag 0-1 h. Day | Documents point both ways: with CO2 dosing, opening vents lowers CO2; without dosing the crop pulls CO2 below the outdoor level and opening vents raises it. Should the direction be "either"? | |

## Light and screens

| # | Link | As written | Note from the document check | confirmed / changed / struck, and what |
|---|---|---|---|---|
| 20 | Screen position -> air temperature (screen keeps heat) | Plus. Lag 0-2 h. Night | No project document supports it | |
| 21 | Screen position -> plant temperature (screen shades) | Minus. Lag 0-1 h. Day | One project document names "screens stuck shut" as a cause of *over*-heating of the air. Does the direction depend on the screen type? | |
| 22 | Sun radiation -> screen position (control) | Either direction. Lag 0-1 h. Day | | |
| 23 | Outdoor light -> indoor light | Plus. Lag 0-15 min. Day | | |
| 24 | Screen position -> indoor light | Minus. Lag 0-15 min. Day | | |
| 25 | Sun radiation -> CO2 (the crop uses CO2 in light) | Minus. Lag 0-2 h. Day | No project document supports it. With dosing by day the direction may turn | |
| 26 | CO2 setpoint -> CO2 (control) | Plus. Lag 0-1 h. Day | | |

## Day and night (added 2026-12-14, ADR-064 §16.5)

Some lines above are tested only by "Day" or only by "Night". The software decides this from a light sensor: the
outdoor one if the greenhouse has one, otherwise an indoor one. "Night" means the sensor reads dark; the dark
level is learned from the sensor's own readings (its lowest tenth plus its noise), so no light value is typed in.
The architect chose this without an agronomist. Please answer:

| # | Question | Your answer |
|---|---|---|
| A1 | Lines 5, 7, 11 and 20 are tested at "Night". Is "it is dark outside" the right condition? Or should it be "heating is on" (5, 7, 11) and "the screen is closed" (20)? | |
| A2 | Should dusk and dawn count as night for these lines? Up to what light level would you call the greenhouse dark? | |
| A3 | In a greenhouse with assimilation lamps: for the crop lines tested by "Day" (2, 19, 21, 25, 26), is "day" the sun or the lamps? The software uses the sun. | |
| A4 | If a greenhouse has only an indoor light sensor (under screens and lamps), may it be used to tell day from night? | |
| A5 | Some greenhouses record a value only every 15 minutes or slower. Do the lag ranges above still make sense there? | |

## Not tested yet (the software has no sensor type for it): irrigation

Irrigation -> substrate wetness; irrigation -> drain; radiation -> irrigation; irrigation -> substrate EC.
Tell us whether these four are the right ones to add first.

## Links the documents name and the list does not have

Would you add any of these? For each: direction, lag, day or night.

- Two probes of the same kind in one compartment (two air temperatures, two humidities) should move together.
- CO2 dosing on/off -> CO2.
- Humidifier or fogging on/off -> humidity.
- Humidity setpoint -> humidity, vents or minimum pipe.
- Air temperature -> pipe temperature (control: colder air, hotter pipe).

## Your own additions

| A -> B | Plus / minus / either | Lag (shortest-longest) | Day / night / always | Why |
|---|---|---|---|---|
| | | | | |

## Record

- Reviewed by (role, not a name, unless you want the name kept): __
- Date: __
- Type of greenhouse and crop you know best: __
- Had you seen results of the measurement before filling this in? Yes / No

## How your answers get back into the software

Give the sheet (paper, photo or text) to Eugene. He passes it to the architect, who writes your answers into
ADR-064 §3 and §3.1 and plans one small change of the catalogue. Until that change is merged, every report of the
software says that the catalogue is unverified. A struck line stays on record as "struck" and is no longer tested.
