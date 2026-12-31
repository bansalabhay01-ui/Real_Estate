# LeadOps architecture

How LeadOps turns a stranger on a property website into a decision the sales team can act on. The exact JSON shapes are in
[CONTRACTS.md](CONTRACTS.md).

## The big picture

```mermaid
flowchart LR
    subgraph Browser["Visitor's browser"]
        Site["Property website"]
        SDK["leadops.js<br/>one script tag"]
        Chat["Chat widget"]
    end

    subgraph Backend["FastAPI backend"]
        Ingest["Event, enquiry and<br/>chat routes"]
        Engine["Scoring engine<br/>rules + ML + intent"]
        Agent["Property assistant<br/>LangGraph"]
        Hub["WebSocket hub"]
    end

    DB[("SQLite in development<br/>Postgres in production")]
    LLM["LLM provider<br/>Claude, Gemini or Groq<br/>(optional)"]
    Dash["Sales dashboard<br/>and analytics"]

    Site --> SDK
    SDK -- "event batches" --> Ingest
    Chat -- "messages" --> Agent
    Ingest --> Engine
    Agent --> Engine
    Engine --> DB
    Engine --> Hub
    Agent -. "masked text" .-> LLM
    Hub -- "live updates" --> Dash
```

| Part | Where | Job |
|---|---|---|
| Tracking script | `sdk/leadops.js` | Collects behaviour after consent and sends it in batches |
| Front page, demo site, dashboard, homes, analytics | `frontend/` | What judges, buyers and the sales team see: the LeadOps front page at `/`, the property site at `/demo`, the dashboard at `/dashboard` |
| API | `backend/app/api/` | One module for each group of routes |
| Who may use the dashboard | `backend/app/auth.py`, `security.py` | The passcode, sessions, the limit on wrong passcodes, request sizes, response headers |
| Scoring engine | `backend/app/scoring/` | Decides each visitor's label and explains it |
| Assistant and other AI | `backend/app/ai/` | Chat, buyer details, visitor type, lead briefs, follow-ups |
| Training and measurement | `ml/` | Simulator, real Playwright bots, training, `evaluate.py` |

## What happens to one visitor

1. **Consent.** The site loads the script with `data-consent="required"`. Nothing is sent or stored until the visitor accepts.
2. **Tracking.** The script records page views, scrolling, clicks, mouse activity counts, the EMI calculator, floor plan
   downloads and similar events. It counts key presses but never records which keys.
3. **Ingestion.** Batches arrive at `POST /events`. Odd input is cleaned rather than rejected, so one bad value never loses a batch.
4. **Scoring.** Every batch, enquiry and chat message rescores the visitor.
5. **An offer, if it helps.** A visitor who looks human and interested can get an offer in the `/events` response.
6. **The dashboard.** The new score goes to every open dashboard over the WebSocket, with the reasons in plain words.
7. **Sales acts and teaches.** A salesperson's verdict overrules the engine, and the next training run learns from it.

## The scoring engine

Three independent checks feed one decision in `scoring/combine.py`.

```mermaid
flowchart TD
    Record["Visitor record<br/>sessions, events, enquiries, chat"] --> Rules["Rules<br/>certain and strong signals"]
    Record --> Features["27 behaviour features"]
    Features --> Model["LightGBM human check<br/>human probability + SHAP reasons"]
    Record --> Intent["Intent points<br/>0 to 100"]
    Record --> Type["Visitor type<br/>buyer, investor, tenant, broker, spam"]
    Rules --> Decide{"Label, first match wins"}
    Model --> Decide
    Intent --> Decide
    Type --> Decide
    Decide --> Bot & Junk & Review & Cold & Warm & Hot
```

**Rules** (`rules.py`). A *certain* signal decides alone: a filled honeypot, `navigator.webdriver`, an automation user agent, a
fake phone number or a spam message. A *strong* signal has an innocent explanation, such as browser autofill, so one alone sends a
visitor to Review at most.

**The ML human check** (`model.py`). LightGBM on 27 behaviour features, trained on simulated visitors that are both whole and cut
short, because live scoring sees a visit while it is still happening. Below 0.2 human probability a visitor can be labelled Bot;
below 0.5 they can go to Review. SHAP values name the features behind each score.

**Intent points** (`combine.py`). Points for buying signals, capped at 100: time on property pages (up to 20), repeat visits (up
to 15), details shared with the assistant (up to 15), a requested site visit (15), the EMI calculator (12), the floor plan (12),
a valid enquiry (10), a focused search (up to 10) and filters (6). The phone check is a demo, so it earns nothing.

| Label | When | What sales does |
|---|---|---|
| **Bot** | Certain bot signal, two strong ones, or a very low human probability | Nothing: filtered out |
| **Junk** | Fake details, spam, a rival broker or a renter | Nothing: filtered out |
| **Review** | Mixed signals, including a likely junk visitor with intent of 70 or more | A person looks |
| **Cold** | Intent under 40 | Leave to nurture |
| **Warm** | Intent 40 to 70 | Follow up |
| **Hot** | Intent over 70 | Call first |

Two safeguards protect real buyers. High intent turns a junk verdict into Review, so a buyer is never silently thrown away. And a
salesperson's verdict always wins: Fake makes a visitor Junk, while Genuine or Converted leaves only intent to decide.

## The property assistant

Each chat message is one run of a LangGraph graph (`ai/agent.py`).

```mermaid
flowchart LR
    Start([Message]) --> U[understand]
    U --> S[search_properties]
    S --> E[calc_emi]
    S --> B[brochure_search]
    S --> V[book_visit]
    S --> C[request_call]
    S --> R[reply]
    E --> R
    B --> R
    V --> R
    C --> R
    R --> L[save_lead_details]
    L --> Done([Answer])
```

- **Grounded answers.** Replies are written from search results only: the homes on the site and their brochures. Brochure
  search uses BM25 keyword ranking, which is small enough for the free hosting plan.
- **Languages.** English, Hinglish, Hindi and Marathi.
- **One LLM wrapper.** Every call goes through `ai/llm_client.py`, so changing the key changes the provider.
- **It never breaks.** With no key, or when a call fails, templates and patterns answer instead.

## The smart engagement trigger

Some real buyers browse carefully and leave without enquiring. After each event batch, `scoring/nudge.py` can offer such a visitor
something useful, like a floor plan on WhatsApp. An offer needs a human probability of at least 0.8, intent of at least 40 and at
least 60 seconds on the site. It waits if the visitor is talking to the assistant, and a visitor gets at most two a day. Offers
come from templates in the visitor's language, and every outcome is saved so the analytics page can report on it.

## Data

Ten tables, defined in `backend/app/models.py`:

| Table | Holds |
|---|---|
| `visitors` | One row per browser: label, score, buyer details, visitor type |
| `sessions` | Visits, with IP address and timing |
| `events` | Everything the script reported |
| `leads` | Enquiries and their phone check |
| `chat_messages` | Conversations with the assistant |
| `site_visits` | Requested and confirmed site visits |
| `nudges` | Offers and what became of them |
| `scores` | The history of label changes |
| `feedback` | Sales verdicts |
| `homes` | The homes on the site: 18 fictional ones to start with, then whatever the sales team adds |

Homes are kept in memory too and read again after each change. A removed home keeps its row, so its ID is never given to another
one and old enquiries still know its name.

## Who can do what

```mermaid
flowchart LR
    Person["Salesperson"] -- "passcode, once" --> Login["POST /auth/login<br/>5 wrong tries, then a 10-minute wait"]
    Login -- "signed session, 12 hours" --> Tab["One browser tab"]
    Tab -- "Authorization: Bearer" --> Routes["Dashboard routes<br/>read, add, change, delete"]
    Tab -- "WebSocket subprotocol" --> Feed["Live feed"]
    Visitor["Website visitor"] --> Open["Events, enquiries, chat,<br/>site visits, homes"]
```

- **Locked unless unlocked.** A missing passcode locks the dashboard; it never opens it. A test goes through every route the API has
  and fails if one that isn't on the short list of public routes answers without a passcode.
- **Sessions** are signed with a key made from the passcode (scrypt, HMAC-SHA256), so nothing is stored on the server and a new
  passcode ends them all. The passcode and the session never appear in an address.
- **What visitors can reach** never gives a name or number back, can't claim to come from the sales team, and can't touch another
  visitor's session or enquiry.
- **Hostile input.** Request bodies are limited to 256 KB. Odd numbers and broken text are cleaned or refused, so they can't stop
  scoring (a bot without a label would be a bot that got away) or break a page.

## Privacy (DPDP Act 2023)

- **Consent first.** Tracking waits for the visitor's answer, and refusing clears their IDs.
- **Masking.** `ai/privacy.py` masks phone numbers and emails before any text reaches an LLM.
- **Names stay out.** Follow-ups are written with a `{name}` placeholder, and the first name is added afterwards.
- **Retention.** After 180 days by default, a daily job deletes browsing data and removes personal details from old enquiries.
- **Erasure.** `DELETE /visitors/{id}` removes a visitor and everything linked to them.
- **A locked dashboard.** Every route that shows or changes personal data needs a session or the passcode.
- **Erasure can't be blocked.** Rows are found through the visitor, their enquiries and their sessions.

## The learning loop

```mermaid
flowchart LR
    Sim["Simulated traffic"] --> Train["ml/train.py"]
    Verdicts["Sales verdicts<br/>weight 5"] --> Train
    Train --> Model["New model"]
    Model --> Rescore["POST /scoring/rescore"]
    Rescore --> Dashboard["Everyone relabelled"]
    Dashboard --> Verdicts
```

`ml/evaluate.py` measures the result on real people, real bots and simulated traffic separately, and writes
[RESULTS.md](RESULTS.md).

## Deployment

The site runs on Vercel, the API on Render and the database on Neon Postgres. The steps are in [DEPLOY.md](DEPLOY.md). The backend
must run as a single process, because the WebSocket hub keeps its connections in memory.

## Known limits

- **The model trained on simulated traffic.** Real sessions are needed before any accuracy claim about real people.
- **The phone check is mocked.** The code appears on screen and no SMS is sent.
- **The listings and brochures are fictional.**
- **One backend process.** Scaling out would need a shared message channel, such as Redis, for the live updates, and a shared
  place for the homes in memory and the count of wrong passcodes.
- **One shared passcode.** The team signs in with the same one, so a change isn't linked to a person.
- **No flood limit on events and enquiries.** Labelling spam is the product, so it is let in on purpose; only chat is limited.
