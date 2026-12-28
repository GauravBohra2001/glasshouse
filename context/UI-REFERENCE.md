# UI Reference — Tea Party (Hackachusetts track winner)

Source: `github.com/anchalxy/hackachusetts`, `design/DESIGN.md` + `design/tokens/tokens.json`, read Dec 27 2026.
This is the system we follow. Tokens are exact. Copy below is quoted from their shipped strings.

---

## 1. The three rules everything else follows

1. **Clean first, cute second.** The base is a near-white, airy, modern layout. Personality lives in illustration and copy, never in the layout.
2. **One bespoke surface.** Exactly one screen gets custom art. Everything else is plain native chrome. This is how two people looked expensive in a weekend.
3. **Must not look AI-generated.** Their explicit banned list: tinted icon squares on every row, pills everywhere, evenly weighted cards, gradient blobs, emoji, Inter font.

---

## 2. Color

### Core
| Token | Hex | Use |
|---|---|---|
| `bg` | `#FCFBF8` | App background. Near-white, barely warm. Not yellow, not parchment. |
| `surface` | `#FFFFFF` | Cards, bars |
| `border` | `#ECE6DA` | 1px borders and dividers |
| `tile` | `#F3EFE6` | Square behind every list icon |
| `panel` | `#F7F4EE` | Soft inner panels |
| `ink` | `#1E2A3A` | Primary text |
| `slate` | `#5B6573` | Secondary text |
| `mute` | `#8A919B` | Timestamps, dates, inactive icons |
| `primary` (teal) | `#2F6F73` | Every tappable button, links, timelines |
| `onPrimary` | `#FFFFFF` | |
| `brick` | `#C2533F` | Unread dot, urgency accent |
| `gold` | `#B8892E` | Rare accent |
| `tealTint` | `#E6F0EE` | Active tab pill |

### Currency green (only ever for the reward currency)
`base #5DAE72` · `dark #2F7A4E` (outline + text color for amounts) · `light #9AD3A6` · `tint #EEF6EF` (badge background) · `blush #F29A8A` (mascot cheeks)

### Status: tinted background, colored text, no dot, no border
| Status | Ring | Bg | Fg | Glyph |
|---|---|---|---|---|
| Submitted | `#7B8CC9` | `#ECEEF8` | `#4A5891` | clock |
| In review | `#C99A3B` | `#F6EEDC` | `#8A6620` | eye |
| Approved | `#2F6F73` | `#E3EFEC` | `#22545A` | thumbs-up |
| Fixed | `#3A4A5E` | `#E6E9EF` | `#1E2A3A` | check |
| Not approved | `#C2533F` | `#F8E4DE` | `#9C3F2F` | × |

Red is reserved for the failure state only. The neutral waiting state gets calm periwinkle, not red, because waiting is not a problem. Every status carries a glyph so it never depends on color alone.

### Highlight card (the one accent card)
bg `#2F6F73` · title `#FFFFFF` · body `#D7EAE7` · meta `#CFE3E0` · texture at 0.14 opacity · button is white with teal text. Black and navy were rejected as too heavy.

### Color rules
- Use color sparingly. Most of the UI is ink, slate and white.
- **Teal means tappable.** A solid teal pill is always pressable.
- **Green always means currency.** Nothing else is green.

---

## 3. Type

**Headings:** Bricolage Grotesque 700/800, slight negative tracking.
**Body and UI:** DM Sans 400/500/600/700.
**Rejected:** Fredoka and Nunito (too round), Libre Caslon and serifs, **Inter (generic, reads as AI)**.

| Role | Font | Size / weight / tracking |
|---|---|---|
| Screen title | Bricolage | 30 / 700 |
| Page title | Bricolage | 26 / 700 |
| Profile name | Bricolage | 24 / 700 / −0.4 |
| Hero title | Bricolage | 19–21 / 700 / −0.3 |
| Section header | Bricolage | 18 / 700 / −0.2 |
| Top-bar name | DM Sans | 17 / 700 |
| List row | DM Sans | 14 (bold lead-in 700, rest 400) |
| Secondary | DM Sans | 13.5 / 400 slate |
| Button | DM Sans | 13.5 / 600 |
| Badge | DM Sans | 12.5 / 600 |
| Meta / date | DM Sans | 11.5–12 / 400–500 mute |
| Tab label | DM Sans | 11 / 500 (active 700) |

---

## 4. Layout

Frame 402 wide · side gutter **20**, everything aligns to it · card radius **20**, padding **16**, 1px border, **no shadows** · gap between cards **12** · gap before a section **26** · list row height **68**, 44px icon tile (radius 12), text starts **58** from the gutter · dividers inset to the text, never full-bleed · hero icon tile 64 (radius 16).

**Interactive and informational must look different:**
- **Button** = solid teal pill, height 32, fully rounded, white text.
- **Badge** = tinted rectangle, height 26, **radius 8** (squarer), colored text, no border.
- Never an outlined or ghost button next to a badge. They read as ambiguous.
- **No button without a destination. Badges are never tappable.**

Radii: card 20 · tile 12 · hero tile 16 · badge 8 · button pill.
Sizes: button 32 · badge 26 · list icon tile 44 · list icon 32 · hero icon tile 64 · tab bar 84.

---

## 5. Copy — the rules

1. **Sentence case everywhere.** Never Title Case. Never all-caps eyebrow labels (they rejected "CITY BOUNTY").
2. **Contractions throughout.** "Let's try that again", "Paul couldn't see it", "Here's what we'll send".
3. **The actor is a person or an office, never the system.** "Fixed by Dana R., DPW", not "Your ticket was closed."
4. **Rows read as sentences with a bold lead-in**, activity-feed style, two short lines max:
   `**DPW approved** your graffiti report on Broadway · 2d`
5. **Middle dot `·` is the only separator.**
6. **Numbers are shown, not described.** "4 open · 1 fixed · 12 all time". "120 of 150 leaves" / "30 to go". "Day 1 of ~5".
7. **Subtitles carry a value or a problem, never a description.** "Cambridge · Ward 4", "20", "@ishaan.t", or in brick: "Camera access is off". **If the title says it, leave the subtitle off.**
8. **Every failure state says what did not happen and what it cost.** "Nothing was sent. No points lost."
9. **Every error gives a specific reason, a tip, and the one action that helps.** When no action helps, offer no button: the "not a city issue" screen has no retake, because retaking won't help.
10. **Headlines are personal questions, not ad copy.** "How do you get to Central Sq?" beat "Renters 18–24 wanted".

---

## 6. Copy — exact shipped strings

**Status labels:** Submitted · In review · Approved · Fixed · Not approved

**Buttons:** Start · RSVP · Say thanks · Take survey · View report · Back to map · Retake photo · Try again · Open Settings · Allow camera access · Send to 311 · Start challenge · Toss it in the harbor! · Save to My Deals · See all notifications

**Progress and counts**
- "Week 5" / "4 of 5 done · Oct 19–25"
- "Your reports" / "4 open · 1 fixed" / "4 open · 1 fixed · 12 all time"
- "120 of 150 leaves" / "30 to go" / "1 more ready"
- "12 reports · 9 challenges"
- "Day 1 of ~5"

**A task card** (from the live demo)
> Asked by
> **Katherine Oetheimer**
> Boston Parks and Recreation
>
> Source: boston.gov · Urban Wilds Strategic Plan op… ›
>
> pills: `+70 tea leaves` `Due Sun, Nov 8` `45–60 min` `In person`
> Due: Sun, Nov 8 — "Add it to Google Calendar"

Note the shape: a named human, their institution, a tappable source link under the claim, four factual pills, one primary action. Nothing decorative inside the card.

**Notification rows**
- "Your 5-week streak / Do a challenge to keep it" → badge `1 day left`
- "**DPW approved** your graffiti report on Broadway · 2d"
- Report rejected, shown in the list with the reason as the subtitle: "Private lot, not city property"

**Hero**
- "Your pothole got fixed!"
- "Fixed by Dana R., DPW" · "+50 tea leaves" · button `Say thanks`
- Bounty: "How do you get to Central Sq?" / "…renters like you" / "Double tea leaves / Ends Friday"

**The AI flow, every state**
| State | Copy |
|---|---|
| Working | "Paul's inspecting your photo…" / "Just a few seconds" |
| Still working (8s) | "Still looking…" |
| Timeout (20s) | "Hmm, Paul couldn't see it" + photo is saved + `Try again` |
| Unclear input | "Let's try that again" / "Nothing was sent" / specific reason + tip / `Retake photo` / "Emergency? Call 911 instead." |
| Out of scope | "We can't send this one" / "Nothing was sent. No points lost." / specific reason / "Think it's public? Try a photo that shows the street." / `Back to map`, no retake |
| Draft ready | "Here's what we'll send" / "We wrote this from your photo. Change anything." / field tip: "add when it's worst or who it affects" |
| Mismatch check | "Hmm, this doesn't match your photo. Tell us about the problem you snapped." + "Reset to AI draft" |
| Sent | "On its way to 311!" / "Routed to Traffic, Parking & Transportation" / "Tea leaves are on the way" |

**Provenance labels:** `Written by AI` · `AI draft` · `Your words`
Their report page shows the AI summary, then the classification ("Street markings · Medium urgency"), then a divider, then **Your words** in small slate text. The machine's version and the human's version are both kept, visibly, side by side.

**Status card sentence:** one plain sentence naming who is acting. "Traffic & Parking is checking it."
**Next-step placeholder:** "Next: Approved / You'll get a notification" on a dashed connector.

---

## 7. Icon recipe ("Leafy")

Flat fill → outline in a **darker shade of the same hue**, never black, stroke 1.4 on a 24 grid, round joins → side shade: darker copy of the right 25% at 20–28% opacity → one white shine stroke top-left at 0.85 → chunky proportions, readable at 24px.
**Faces only on the mascot and on people.** Everything else is faceless. "Faces everywhere" was rejected as too many smileys.
Inactive state: fill `#F3F0EA`, outline `#8A919B`, no shade or shine.

Icon palette, fill / outline:
teal `#3F8C8F / #1F4E52` · brick `#E0694F / #9C3F2F` · gold `#E9C46A / #A57C2A` · navy `#4A5D78 / #1E2A3A` · green `#5DAE72 / #2F7A4E` · blue `#6BAED6 / #2F6E9A` · wood `#C98B5A / #7E5233` · stone `#C3C8CF / #5E6672` · orange `#F08A4B / #A4512A` · paper `#FFFFFF / #3A4A5E` · cream `#F1DEC0 / #9C8261` · glow `#FFE08A / #C99A3B` · asphalt `#7D8692 / #4A525E`

---

## 8. Motion

sheet spring 350ms · content cross-fade 150ms · "still working" copy swap at 8000ms · timeout at 20000ms · easing `easeInOutCubic` and `easeOutCubic` · a single continuous reward animation with **exactly one tap**, everything else plays itself · nothing pops in: glow, sparkle and title all ease in after the subject settles.

---

## 9. Banned (their list, do not reintroduce)

Parchment or yellow backgrounds · heavy color · rounded bubbly fonts and serifs · Inter · stat-tile dashboards · story-highlight rows · rank chips · XP rings · three-bar progress meters (use a dot timeline) · black or navy accent cards · all-caps eyebrow labels · demographic ad-style headlines · ghost buttons for non-actions · colored status dots inside badges · faces on every icon · emoji · gradient blobs · colored rings around photos · confetti · badge clutter · filter chips plus a dense pinned banner.

---

## 10. Translating this to a Dumroo deliverable

Dumroo is a pipeline, an agent network or a backtest, not a mobile app. The illustration does not transfer and chasing it burns the clock. These do:

- **Background `#FCFBF8`, ink `#1E2A3A`, one teal `#2F6F73` for every action.** Bricolage for headings, DM Sans for body. Instant separation from every Inter-on-white submission.
- **The status five-pack** maps straight onto verdicts, trust states and data-quality flags: calm periwinkle for pending, gold for in review, teal for passed, navy for done, brick for failed only.
- **Named provenance on every number.** Their "Asked by Katherine Oetheimer, Boston Parks and Recreation" becomes "Computed from `observations.csv`, 1,482 rows, LOINC 4548-4" sitting under the figure.
- **A source link under every claim**, tappable, pointing at the file and the rule.
- **Keep both versions visibly.** `Written by AI` / `Your words` becomes tool verdict next to reviewer verdict, or raw row next to normalized row.
- **Every rejection states the reason, the cost and the one next action.** Their "Nothing was sent. No points lost." becomes "Row rejected: HbA1c in mmol/mol, not %. Not counted. Converted and logged in `rejects.csv`."
- **Button vs badge discipline.** Teal pill is pressable, tinted square is information. Never mix.
- **One bespoke surface.** Pick the single screen the judge will stare at and spend the whole design budget there.
