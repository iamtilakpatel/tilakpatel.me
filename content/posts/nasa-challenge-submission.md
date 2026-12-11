---
date: May 2026
title: Submitting AERO-LITE: From Prototype to Presentation
tags: [Space Center Houston, Competition, Storytelling]
excerpt: Eight slides and a prototype with live CO₂ readings. What I learned about explaining a technical project without exaggerating what my first prototype actually proved.
slug: nasa-challenge-submission
---

I spent almost 2 months building a CO₂ capture prototype. I spent three weeks figuring out how to explain it in 8 slides for Space Center Houston's Mission Innovation Challenge.

## The Deck Is Not the Project

My first draft had 14 slides. I thought more detail = more impressive. I was wrong. The challenge guide said maximum 8 slides. I had to kill slides I loved.

The slide about zeolite pore structure? Gone. The slide about PTC heater thermal curves? Gone. What stayed was the story: **problem → gap → solution → proof.**

## The Voice Problem

I asked AI to help me write the first draft of my presentation. Big mistake. It came back sounding like a senior engineer wrote it from a cubicle. "AERO-LITE is a regenerative CO₂ preprocessor leveraging zeolite adsorption and thermal swing regeneration..." I read it out loud to my dad, who is my mentor as well, and he said it sounded like I was reading someone else's research paper. I wanted the judges to hear a 14-year-old who actually built this thing on his desk, not a NASA press release. So I threw the AI draft away and wrote it myself.

Here is how I would explain the idea now, more accurately than I did in that first draft: while reading about Artemis and life-support systems on the ISS, I learned that astronauts' exhaled CO₂ can be captured, but not all of it is recycled. A Sabatier reactor reacts some of that CO₂ with hydrogen to produce water and methane. Oxygen can then be recovered from water through electrolysis. That made me wonder whether a future lunar habitat could capture and concentrate more CO₂ before sending it to a recovery system. My bench prototype explored the capture end of that idea; it did not demonstrate the whole loop.

## The Numbers Have to Match

My firmware had placeholder timing (10/10/2 minutes). My slides and architecture notes described a different schedule. A judge who opened my GitHub repo could have seen conflicting versions of how the system was supposed to operate.

I updated the firmware settings and slides to describe the same **intended cycle**: approximately **5 minutes of adsorption, 1 minute of regeneration, and 15 seconds of purging**. That adds up to **6 minutes 15 seconds**, not exactly 6 minutes. These were design timings, **not a measured result from a fully validated capture-and-regeneration cycle**.

Then I triple-checked the claims. My early prototype used LEDs to simulate parts of the heater-control sequence; that is not the same as demonstrating repeated thermal regeneration. If I mentioned **90% capture efficiency**, I had to label it as a **design target requiring future validation**, not a measured result.

## The Photo Is Everything

The challenge did not require a prototype. I had a photo of three mason jars and a live dashboard. In one recorded view, the **Cabin sensor showed 1,029 ppm** and the **Purified sensor showed 477 ppm**. Those are useful readings from that test setup, but one observation does **not** establish capture efficiency or prove sustained performance. The photo still matters because it shows that I built real hardware and could read data from it.

## What I Would Do Differently

- Start the deck earlier. I wrote it in the final week.
- Get feedback from someone who does not know engineering. If they understand the gap, the judges will too.
- Record a 30-second video of the dashboard updating. Even if it is optional, proof beats promises.

## The Waiting

I submitted on May 15, 2026. Now I wait. Whatever happens, I have a GitHub repo with 10+ commits, a working bench prototype, and a story that matters to me. That is the real prize.

## The Win

The ceremony was in Spring 2026. I had the Zoom open on my laptop and my parents on either side, which I pretended to be annoyed by but actually wanted.

They ran through Elementary School awards first. I watched team after team get called up — kids who built moss walls and water filters. I was happy for them and also quietly calculating how much longer until the Middle School section.

Then the slide changed.

**Middle School**  
**Top Individual Award**  
**Tilak Patel**  
**Thompson Thunders | AERO-LITE**  
**Thompson Middle School**

I did not breathe for about three seconds. My mom started clapping before I processed what I was looking at. My dad just pointed at the screen like I had not already seen it.

I barely heard the comments because I was staring at my name on a Space Center Houston slide and thinking about three months ago — mid-March, that first email from the STEM Innovation Team, the moment I realized I had eight weeks to build something I barely understood.

I thought about the SCD41 that would not show up on the I²C scanner for three days. The activated carbon I threw out after learning that moisture could interfere with the approach I was considering. The night I ran the nitrogen compression numbers and felt stupid, then redesigned everything. The 3D-printed housing that warped on the first print. The web dashboard that actually worked on the third try.

All of that was on that slide. Not the glass jars. Not the wires. The _decisions_ — why zeolite 13X, why thermal swing, why concentrate before compress, why a bimetallic failsafe when software alone is not enough.

Those were the trade-offs I wanted the judges to see: mass, power, automation, safety, future development. Not buzzwords. Decisions I actually worked through at this desk.

I still have the prototype. It is still on my desk, still collecting dust, with the state-machine code I wrote for it. But now it is not just a project I submitted and hoped would work. It is a project I could share with others, and one that earned a Space Center Houston award.

The repo is public. The build log is documented. And I no longer have to end this story with "whatever happens."

This is what happened.

- **[Watch the ceremony →](https://github.com/iamtilakpatel/aero-lite/blob/main/media/videos/NASA_Challenge_Winner_Announcement.mp4)**
- **[Ceremony award screen →](/assets/images/ceremony-award.jpg)**
- **[Official winners announcement →](https://spacecenter.org/wp-content/uploads/2026/08/WinnersBlurb.pdf)**
- **[NASA's explanation of ISS life support →](https://www.nasa.gov/reference/environmental-control-and-life-support-systems-eclss/)**
- **[GitHub repo →](https://github.com/iamtilakpatel/aero-lite)**
