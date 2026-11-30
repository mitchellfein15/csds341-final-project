# Demo script

Four minutes total. Overtime is penalized. Finishing early is fine.

Spend about **90 seconds on the other slides** and **one minute on the demo video**. That leaves half a minute to stop cleanly. Do not read the reflection slide out loud. One spoken sentence at the end is enough. The reflections are already on the slide.

One person talks. If a second person is up there, they watch the clock and tap the presenter at **3:00** and again at **3:30**.

The demo is a screen recording, not the live app. The video is one minute, with no sound. You are the voice. It holds on each screen and then moves on by itself.

## The slide

`docs/demo_slide.pptx` is a single widescreen slide. The recording fills the slide, and it is stored inside the file. `docs/demo_walkthrough.mp4` is the same recording on its own, in case the deck is Google Slides instead of PowerPoint.

Drop the slide into the team deck where the demo goes, or open `demo_slide.pptx` when you reach the demo. Open it in the PowerPoint desktop app. A browser preview and a PDF will not play the video.

## The night before

1. Open `docs/demo_slide.pptx` in PowerPoint.
2. Advance onto the demo slide. The video should start on its own, on the queue screen.
3. Watch it once all the way through, about one minute. You should see:
   - **0:00** Account **46161**, **10** senders, **$25,000**, **9 minutes**
   - **0:18** Ten payments of **$2,500**, device **40006** on every row, and a cash withdrawal that leaves **$0.00**
   - **0:38** Device **40006**, **11** accounts, rule line **5**, red chip **46161**
   - **1:00** It ends and stays on that phone screen
4. Rehearse the words below once while the video plays. Start the first sentence the moment the slide appears.
5. If the video does not start, click the picture once. After it is playing, do not click it again. A second click pauses it. Leave the slide with the right arrow key.

## Slides, then the recording

About 90 seconds, then the demo slide.

- What the warehouse is and what question it answers.
- The eight rules, and the stack: PostgreSQL, the SQL rules, Streamlit.
- Who did what, in one sentence total.

Then: "I'll follow one alert from the queue." Move to the demo slide and start talking. The video moves for you.

## Step 1 — 0:00 to 0:18, the queue

The video opens on account 46161: 10 senders, $25,000, 9 minutes.

Say:

> An investigator starts at the alert queue. The fan-in rule scores an account by how many different accounts paid it a large amount in one day. This account is first. Ten senders, twenty-five thousand dollars, in nine minutes. The rule is scoring the transactions. It does not read the labels we used to plant the case.

Point at the four numbers. The table shows the other fan-in alerts at 7 senders. You can gesture at it. At about 0:18 the recording clicks **Follow the money**.

## Step 2 — 0:18 to 0:38, the money

The sentence on screen says ten payments of $2,500 arrived one minute apart, and the withdrawal left $0.00. The cards show $2,500, then $25,000 into 46161, then a balance of $0.00. Every device cell is 40006. The last row is the cash withdrawal.

Say:

> Each payment is twenty-five hundred dollars, from a different account, one minute apart. At 3:55 the account withdraws the full balance, about twenty-six thousand dollars, and the balance left is zero. Look at the device column. Every payment, and the withdrawal, came from the same phone.

At about 0:38 the recording clicks **Open the device**.

## Step 3 — 0:38 to 1:00, the device

The screen shows device 40006, 11 accounts, a rule line of 5, and a red chip for 46161.

Say:

> That phone was used by eleven accounts. Ten of them are the senders. The red one received the money and cashed it out. Ordinary devices in this data are shared by at most four accounts, so the shared-device rule starts at five. This phone was already in the queue, from a second rule that never looks at who paid whom. That's the case.

Stop. The video ends on this screen and the picture stays up.

If the clock is under 3:30, one closing sentence, then the reflection slide:

> All thirty planted scenarios were caught, and on this run none of the alerts were on a benign account. Thank you.

## If someone asks

Keep the answer to two sentences, then stop. Do not leave the video to open the live app.

**Did the rules see the answer?**
No. `ground_truth` is only used afterward to score the rules. Nothing in `sql/rules/` reads that table. The walkthrough starts from the alert queue.

**How do you know it worked?**
All 30 planted scenarios were detected by the rules we expected. Of 194 alerts, none were on a benign account or device. Benign device sharing is recorded on purpose, and it stays under the line of five accounts.

**Why flag a shared device at all?**
Sharing a phone is normal. The generator lets benign devices reach four accounts and stops there. The rule fires at five. This phone has eleven.

**Can you show another pattern?**
This recording is the one case an investigator would open first, because it is ranked at the top of the queue. The same queue also has cycles, structuring, and dense groups. Don't offer to play another video.

**Is this a machine-learning model?**
No. Each alert is a SQL rule over the warehouse. NetworkX answers the same graph questions as the recursive SQL, as a comparison, not as a detector.

## If something breaks

| What you see | What you do |
| --- | --- |
| The picture is up and nothing is playing | Click the picture once. Then leave it alone. |
| The video pauses | You clicked it again. Click it once more to resume. |
| PowerPoint says the video is missing | The file was opened from a preview. Open `docs/demo_slide.pptx` itself in the desktop app. |
| The deck is Google Slides and the embed is gone | Insert `docs/demo_walkthrough.mp4` on the demo slide. |
| The video will not play at all | Leave the still of the queue up and say the three steps from this script. The numbers are the same. |

## What you do not do

- Do not switch to the browser, the terminal, or the database during the four minutes.
- Do not scroll, and do not click the video once it is playing.
- Do not explain indexes, query plans, or NetworkX unless someone asks.
- Do not read every teammate's reflection. That slide can sit up for a few seconds.
