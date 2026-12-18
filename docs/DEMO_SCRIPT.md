# LeadOps demo script

The live demo inside the ten-minute talk: 3 minutes 20 seconds for two people. One **speaks** (D) and one **drives** the laptop (S). Every
click was tested on 4 Dec 2026 at 1366 by 768, the presenting laptop's screen size. Rehearse it at least three times with a timer.

The story: a property website has three visitors, a **Bot**, a **Broker** and a **Buyer**. LeadOps asks each one three questions: Human?
Honest? Hot?

## Set up, 20 minutes before

1. **Run everything on the presenting laptop.** The demo then doesn't depend on the venue's internet, and the real bot can run.
   Follow "Run it" in the README. Install the bot's packages once, from the repo root:
   `backend\.venv\Scripts\python -m pip install -r ml/requirements.txt` (Mac/Linux: `backend/.venv/bin/python`).
2. **Start the backend on a clean database,** with a passcode you choose. From `backend/`, in Windows PowerShell:

   ```powershell
   Remove-Item demo_day.db -ErrorAction SilentlyContinue
   $env:DATABASE_URL="sqlite:///./demo_day.db"; $env:DASHBOARD_PASSCODE="your-own-passcode"
   $env:LLM_TIMEOUT_SECONDS="8"; $env:LLM_RETRIES="0"
   .venv\Scripts\python -m uvicorn app.main:app
   ```

   - Mac or Linux: `rm -f demo_day.db`, then the same settings in front of `.venv/bin/python -m uvicorn app.main:app`.
   - No LLM key, or weak internet? Also set `LLM_PROVIDER` to `none`: templates then answer at once. `/health` shows what is in use.
   - A chat message makes two LLM calls. The two settings above keep a bad connection to seconds, and then a template answers.
   - It takes about 15 seconds until http://localhost:8000/health answers. Start the site (`npm run dev` in `frontend/`) after that.
3. **The sales team:** a normal Edge window at http://localhost:5173/dashboard, at **100% zoom** (Ctrl and 0). At 125% on this screen the
   visitor panel drops below the table. Sign in now, before anyone is watching.
4. **The Bot:** on the dashboard choose **Stealth bot** and press **Run a real bot**. Wait for its result line (under a minute).
5. **The Broker:** in another browser (Chrome, Incognito) open http://localhost:5173/property/BLR-001 and press **Accept**. Read and
   scroll for 30 seconds, then send an enquiry with the message `I am a channel partner. Please share your inventory and commission.`
6. On the dashboard click the **Bot** row and the **Junk** row once, so that their briefs are ready. Press **All** and scroll until
   **Visitors** is at the top.
7. **The Buyer:** an InPrivate Edge window at http://localhost:5173, at 100% zoom. Touch nothing else in it.
8. Keep these in Notepad, ready to paste: the two messages, a made-up name and a made-up number that starts with 6 to 9.

   ```
   Pune mein 90 lakh tak 3BHK chahiye, 3 mahine mein shift karna hai
   Saturday subah ki site visit chahiye
   ```
9. Notifications off, charger in, the recorded video open in another window.

## On stage

| Clock | S clicks | D is saying |
|---|---|---|
| **0:05** | Buyer: **Try the live demo**, **Accept** | The site asks my permission. Nothing is recorded before I say yes |
| **0:15** | **Browse homes**, **Pune**, **3 BHK**, then the third picture (Indigo Greens) | I want a 3 BHK in Pune. I look at one home |
| **0:25** | **All homes**, **Browse homes**, then the middle picture (Aranya Courtyard) | Then a second one |
| **0:32** | Move **Down payment** two steps, wait 2 seconds, **Download floor plan** | I check the EMI. I download the floor plan |
| **0:42** | **Ask about homes**, then the suggestion **What's the payment plan at Aranya Courtyard?** | The answer comes from this project's own brochure |
| **0:55** | Paste the first message, then the second | Now in Hinglish. And I ask for a site visit |
| **1:10** | In the form: name, number, tick the box, **Visit book karein** | My number goes into a form, never into the AI |
| **1:20** | Switch to the dashboard **at once**, press **View** on the pop-up (it stays 12 seconds) | A new Hot lead. Nobody pressed refresh |
| **1:38** | **Draft a follow-up** | One click writes the WhatsApp message, in Hinglish |
| **1:52** | **Bot** and the row marked Test: bot, then **Junk** and the broker | Why each of them was filtered out |
| **2:17** | Scroll up, **Simulate traffic**, **Start** | 250 visitors in 30 seconds. They are simulated: a stress test, not an accuracy claim |
| **3:02** | Point at the scoreboard | Read the three numbers on the screen, whatever they are |

The Buyer goes from Warm (60 points, before the booking) to **Hot (85)**. Forgetting any one step before the booking still leaves 72 or more,
and Hot starts above 70.

**Move the mouse slowly and calmly in the Buyer's window, and keep it a normal window (no F11).** The human check judges how the mouse
moves. After each rehearsal close every InPrivate window and delete `demo_day.db`.

## Backup plan

| If this happens | Do this |
|---|---|
| The pop-up has gone | Click the top row under Visitors: the same panel opens. |
| The Buyer is Warm, not Hot | Check that the visit was booked. Say what the 60 points are for. |
| The Buyer is Bot or Review | Say that the engine is careful, press **Genuine** and go on: a salesperson's verdict always wins. |
| **Run a real bot** is greyed out | Skip it. Say what the bot does, and that all 15 runs of LeadOps' three test bots were caught (`docs/RESULTS.md`). |
| The assistant's LLM is slow or fails | Keep talking. After 8 seconds a template answers by itself. |
| The dashboard asks for the passcode again | Type it (the session lasts 12 hours, in one tab). Too many wrong tries: restart the backend. |
| The laptop's setup fails | Show the demo pictures in the deck, or play the recorded video and narrate it. |

## Questions judges may ask

**How accurate is it on real people?** Quote section 1 of `docs/RESULTS.md`. Until real sessions have been collected, say plainly
that this test is the next step. Never quote the simulated numbers as real-world accuracy.

**Could it block a real buyer?** Yes, it can. Unsure people go to Review, a likely junk visitor with high intent goes to Review too, nothing
is deleted, and a salesperson's verdict always overrules the engine.

**Who can open the dashboard?** Only someone with the passcode. Without one nothing loads: every dashboard route and the live feed refuse,
and a missing passcode on the server locks the dashboard instead of opening it. Five wrong tries mean a 10-minute wait. Show it:
open `/dashboard` in a private window.

**Can the sales team change the data?** Yes: they can add, read, change and delete enquiries, site visits, buyer details, verdicts and
homes. Show it in under a minute: **Homes**, **Add a home**, save, then open the property site: it is there, and the assistant
suggests it. Remove it again afterwards.

**How do you handle privacy?** Tracking waits for consent. Phone numbers and emails are masked before any text reaches an LLM.
Personal data is removed after 180 days by default, and a visitor can be erased on request.

**What if the LLM goes down?** The assistant falls back to templates, so the site keeps working. Scoring never needs the LLM.

**Is the phone check real?** Not yet. The OTP is mocked for the demo, and a real SMS provider can replace it.

**How would a developer adopt it?** By adding one script tag to their website. The sales team then works from the dashboard.
