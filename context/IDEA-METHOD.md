# How winning ideas were actually found

Three winners studied Dec 27 2026: Tea Party (Hackachusetts track win), PharmaPool (Hackachusetts), Signal2Dose (Hack1984, 1st place, Signal-to-Dose track).

Signal2Dose was read from its Devpost writeup only. The repo (`justin-aj/503brainserviceunavailable`) returned 403, the SharePoint folder needs a Northeastern login, and the Vercel demo is client-rendered. Nothing here comes from its code.

---

## The two kinds of idea work

**Open brief** (Tea Party, PharmaPool): you invent the product. The idea comes from a fact you know and the judge doesn't.

**Given brief** (Signal2Dose, and Dumroo): the problem is handed to you. The idea work is not inventing. It is reading the constraints and finding the seam.

Dumroo is the second kind. Signal2Dose is therefore the closest model we have.

---

## Signal2Dose: the seam

**The constraints they were handed:** no cloud API (pharma data can't leave), a hard cap of 3B parameters, every claim needs an exact supporting quote, messy mixed sources, scored on a composite of seven metrics.

**What most teams do with that:** read the cap as a handicap, take the biggest allowed model, prompt it well. Zero-shot Qwen3.5-2B scored **0.758**.

**What they noticed:** the cap governs what you *ship*, not what you *learn from*.

**The move:** use Claude, frontier and cloud-hosted, as a *teacher* to label about 5,700 items (the package's unlabeled set plus PubMed, web and news gathered with Tavily and Exa). Distill into three small BiomedBERT students, about 110M parameters each, 330M total. Ships offline, far under the cap.

| Approach | Dev composite |
|---|---|
| Zero-shot Qwen3.5-2B | 0.758 |
| Their pipeline (~330M params) | **0.865** |
| Claude teacher (not offline) | 0.923 |

The whole idea is one sentence: **do the expensive thing on the other side of the line the rules actually draw.**

---

## Three structural moves worth copying

**1. Split one hard task into three easy ones.**
An item model for the labels, an extractive quote model, and a quote judge. Each is simple enough to train well on a small budget.

**2. Make the failure unrepresentable, not merely tested.**
- The extractive quote model **always copies text exactly**, so a fabricated quote is impossible by construction.
- The quote judge **sets polarity from the chosen quote**, so the label and the quote cannot disagree. They named the exact bug this kills: a negative safety label sitting next to the quote "well tolerated."

Compare with PharmaPool's `check()`, which catches a hallucinated citation by set membership. Signal2Dose goes one level deeper: PharmaPool detects the bad output, Signal2Dose makes it impossible to produce. **Detection is good. Impossibility is better.**

**3. Use rules where rules win.**
Trial records and FDA adverse-event reports are labeled by rules taken straight from the guide. They did not model what was already deterministic. Same instinct as "the reading is AI, the math is code."

---

## The most mature thing on the page

> "With only 60 gold items, one item moves the score by about 0.02, so many ideas (a larger BERT, Opus labels, direct weight editing) looked good but stayed inside the noise. We built a larger check set to tell them apart."

They noticed their evaluation could not distinguish an improvement from noise, and **fixed the evaluation before chasing the improvements.** Plus: "a held-out set chosen before looking."

Most teams spend the back half of a hackathon chasing a delta that is noise. This is the cheapest available edge and almost nobody takes it.

---

## The headline is a deployment claim, not an accuracy claim

> "It labels 1,733 items in 93 s on a laptop GPU, at no cost, with 0 network connections."

Three of the brief's constraints answered in one sentence, each one verifiable live in front of a judge. "0 network connections" can be proved on stage. Accuracy numbers cannot.

---

---

## Project Xavier (HackPrinceton Fall '26, Best Healthcare + Best Physical AI, 6 main-track wins out of 332 teams)

A wheelchair steered by gaze plus a jaw clench. Read from the Devpost writeup and a LinkedIn post; no repo was provided.

**The problem is stated as a price and a process, not a sentiment.** Not "wheelchairs are hard for disabled people." Instead: Tolt's Ability Drive costs over $22,000 in specialized hardware alone, excluding the chair, and requires finding a specialized distributor, undergoing a professional assistive-technology evaluation, obtaining a custom quote, and arranging professional installation. And the detail that does the most work: devices for people without arm function "were not even publicly quoted."

A named competitor with a named price means the judge needs no explanation. A hoverboard and an OpenBCI against $22,000 is the entire pitch.

### The move: the failure became the mechanism

They tried EEG first, with SSVEP and canonical correlation analysis. They published the result: four stimulus frequencies, 15-second intervals, 10+ minutes of sessions, the classifier correct in **9 of 44 windows, 20.5%, below the 25% chance baseline**. With the diagnosis: electrode contact through hair, muscle interference, placement variation.

Then: *"Because of the noise produced by muscle activity, we decided to use them as the primary signal."*

**The thing ruining the experiment became the experiment.** Muscle noise destroyed the EEG read, and muscle noise is loud, reliable and trivially classifiable. They pivoted to jaw-clench EMG and shipped it.

This is the same shape as everything else that won:

| Project | The obstacle | What it became |
|---|---|---|
| Xavier | EMG noise wrecking the EEG signal | The primary input |
| Signal2Dose | A 3B parameter cap | A distillation strategy that beat the 2B baseline by 0.107 |
| PharmaPool | Judges may have no API key | A complete rule-based product that works offline |
| Tea Party | Can't file real 311 tickets | A published "what's real and what's mocked" section |

### Safety as architecture, not a feature
A state machine running 20 times a second, **defaulting to a stopped state**. Look away from the screen and it stays stopped. Two-factor intent: gaze picks the target, then the EMG model confirms yes before any wheel turns. The chair cannot move by accident. Same instinct as the quote judge: make the bad outcome unrepresentable.

### Sponsor tools absorbed, not bolted on
CoStar and Matterport digital twins, Gemini labelling stairs, ramps, elevators and obstacles, A* pathfinding checked against the chair's own dimensions. That is not "we called the sponsor's API." It is "real estate data is accessibility data," which is a genuine reframe, and it is why the sponsor prizes read as part of the thesis rather than a tax.

### The name is the pitch
Charles Xavier, the professor who gets around by intent instead of hands. A judge understands the project from the title. Same with PharmaPool and Tea Party. All three names carry the idea.

---

## The pattern all four share

| | Tea Party | PharmaPool | Signal2Dose | Xavier |
|---|---|---|---|---|
| The unfair fact | Ishaan got a bike lane built by showing up | Two ex-McKinsey pharma procurement people | Distillation beats prompting on a narrow task | $22k devices for arm function aren't even publicly quoted |
| One idea everywhere | "The government is people" | "Chains have volume and analysts; independents have neither" | "The cap is on the artifact, not the process" | "Repurpose cheap electronics into accessible systems" |
| Honesty published | 11 self-found bugs, what's real vs mocked | Synthetic data declared, Live vs Sample on every figure | The teacher score that beats their own, marked "not offline" | A 20.5% result below the chance baseline |
| Failure structural | Fail open; an outage never blocks the user | 5 gates, 6 fallback notes, works with no key | Hallucinated quotes impossible by construction | Default-stopped state machine, two-factor intent |
| Deterministic where it counts | "AI writes the words; code makes the decisions" | Scores always from `lib/calc.ts` | Rules for trial and FDA records | A* on measured dimensions, not model judgement |

Every one published something that made them look worse, and won anyway. That is not modesty. It is the cheapest available proof that the rest of the numbers are real.

---

---

## Spidey Sense (HackMIT, Healthcare track, 200+ teams; same builder won Entertainment the year before)

Directional hearing. **You hear only what you are looking at.** In a noisy room, only the voice of the person you are facing.

Two people. A microphone array, time-difference-of-arrival across the mics to localise every sound in real time, a custom noise-cancelling pass that suppresses outside a chosen sector and amplifies voices inside it, and a gyroscope, ESP32 and power bank **duct-taped to a Northeastern hat** streaming head direction over WiFi. Audio returns through over-ear headphones.

### The three things this adds

**1. A strong idea is a primitive, not an application.**
Spidey Sense is not "a hearing aid." It is selective directional hearing, which happened to be entered in the healthcare track. The writeup says it directly: judges' feedback surfaced uses from surgery to motorsports that the team had not considered. Xavier is the same, it is control-by-intent before it is a wheelchair.

**The test:** after the one-sentence pitch, does the listener immediately think of a use you did not mention? If yes it is a primitive. If they just nod, it is a feature. A judge who invents a use case for you has already bought in.

**2. The judge's own body is the verification.**
Put on the headphones, turn your head, the sound changes. No metric, no chart, no trust required. Nothing is more convincing than a judge confirming the result with their own senses.

The backend analogue: **the judge supplies the input and watches the right answer come out.** Both P2 and P3 explicitly invite this. P2: "build each one so that we can run it ourselves." P3: "we may also run it on another folder with the same layout and different patients." That is the Spidey Sense property, available in a pipeline.

**3. There is no AI in it.**
The hard part is real signal processing. The differentiator was engineering, not a model. Dumroo allows any stack and no criterion requires AI.

Also worth noting: "Everyone kept asking if we were electrical engineering majors from MIT, and they were always surprised to hear we were computer science majors from Northeastern." That reaction *is* the humble-ingredients gap, reported back by the audience.

---

## What cool actually is

The method finds the blocker. Cool is how you choose among blockers. You can remove a blocker honestly and land on something correct and dull.

**Cool = a large gap between how humble the ingredients are and how impressive the result is.** Every winner is sayable as "X, and yet Y":

- Duct tape, a hat and a mic array, **and yet** you hear only what you look at.
- A hoverboard, a webcam and coat hangers, **and yet** a $22,000 assistive device.
- 330M parameters on a laptop with the network off, **and yet** it beats a 2B model.
- A messy CSV upload, **and yet** a procurement department.
- A phone camera, **and yet** the city fixes your street and names the person who did it.

If an option cannot be written that way, it is not an idea yet.

**Second property: the demo is one shot, no explanation.** Xavier's is a 60-second Short. Spidey Sense is a judge putting on headphones.

---

## The shape of all five ideas

None of them invented a capability. Every one found **a capability that already exists, blocked by something that is not technology**, and removed the blocker cheaply.

- Tea Party: the city already fixes things in hours. Blocked by invisibility.
- PharmaPool: pooled buying already works, GPOs do it. Blocked by missing analysts.
- Signal2Dose: frontier accuracy already exists. Blocked by a deployment rule.
- Xavier: eye-controlled chairs already exist. Blocked by $22,000 and four appointments.
- Spidey Sense: beamforming is decades old. Blocked by nobody wiring it to where you are looking.

**Name the blocker, then remove it with something cheap.** A feature list is what you write when you have not named a blocker.

---

## The filter every option must pass

1. **"X, and yet Y."** One line. Humble ingredients, impressive result.
2. **A named live moment.** Something a judge watches work in the room, in one shot, with no narration.
3. **It is a primitive, not a feature.** A listener thinks of a use I did not mention.
4. **The blocker is named**, and it is not a technology gap.
5. **One failure mode is structurally impossible**, not merely tested.
6. **Something published that makes us look worse**, with the reason it does not count.
7. **Every file is one Gaurav can open cold and change on a 15-minute call.**

If I cannot write lines 1 and 2 for an option, it does not go on the list.

---

## The method, for a given brief

1. **List every constraint the brief states.**
2. **Find the one everybody will read as a handicap.**
3. **Ask what it actually constrains: the output, or the process?** The seam is almost always there.
4. **Do the expensive thing on the other side of that line.**
5. **Decompose until each failure mode is structurally impossible, not merely checked.**
6. **Build the eval that can tell your ideas apart, before you have the ideas.** Know how big a difference your test set can even detect.
7. **Make the headline a claim a judge can verify live**, not a number they have to trust.
8. **Publish the result that makes you look worse.**

## The anti-pattern to kill

Reaching for more features is a tell that steps 1 to 4 did not produce anything. Features never generate a point of view, and judges read the absence instantly. No Dumroo criterion rewards scope; all three briefs say a smaller system that works beats a bigger one that doesn't.
