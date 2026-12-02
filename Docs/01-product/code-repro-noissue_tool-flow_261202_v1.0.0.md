## Code Reproduction — Tool-Calling Flow, Tools and Modules

**Last Updated:** 2026-12-02
**Audience:** Product Manager, QA, Nexora developers, Bot Owner
**Status:** Draft

Parent documents: [Master Doc](../00-master/code-repro-noissue_master_261202_v1.0.0.md) · [Product Doc](code-repro-noissue_product_261202_v1.0.0.md) · [Nexora Module Catalog](../02-engineering/code-repro-noissue_module-catalog_261202_v1.0.0.md)

---

### Overview

> When the Telegram triage bot decides that a chat report is a **bug** or a **task**, it checks the report against the real Nexora source code before it creates the ticket. The bot's assistant first picks the platform (Webapp, App or backend), narrows the search to 1–3 **feature modules** from the Nexora Module Catalog, and then calls a small set of **read-only tools** to search and read code inside those modules. The result is written as an **Evidence** section in the new ticket, and the ticket is placed in **Todo** or **Define** on the project board. Developers start from the exact code location instead of the chat history, and PMs see immediately which tickets still need clarification.

---

### Key Concepts

| Term | Definition |
| :--- | :--- |
| Case | A group of Telegram messages about one problem or request, as grouped by the triage bot. |
| Assistant | The bot's AI component. It classifies the case and, for bugs and tasks, drives the tool calls. |
| Platform | Where the problem happens: **Webapp** (browser), **App** (iOS/Android mobile app) or **Backend** (server/API). |
| Root branch | The branch the bot reads for each platform: backend `master`, Webapp `master`, App `app-master`. |
| Code snapshot | The exact commit of each root branch that the bot reads during one reproduction. All links in the Evidence point to this commit. |
| Code Sync | A small service on the bot server that downloads the latest root branches before each reproduction. |
| Module | One business feature of Nexora, for example "POS Tickets & Checkout" or "App Push Notifications". Each module lists its code folders, screens, API routes and search keywords. |
| Module Catalog | The full list of modules: 70 backend modules, 76 Webapp modules and 77 App modules, linked to each other through the APIs they call. |
| Tool | One read-only action the assistant can request, such as "search code" or "read file". The bot executes it and returns the result. |
| Evidence | The section added to the ticket: conclusion, confidence, platform, modules, code flow, code locations with links, likely cause or change points, and open questions. |
| Conclusion | One of: **Matches code**, **Located** (for tasks), **Not enough information**, **Not found**, **Not reproduced** (technical failure). |
| Board Status | The ticket's column on the project board: **Todo** (reproduced, ready for development) or **Define** (needs clarification). |

---

### User Roles

| Role | Responsibilities in this Feature |
| :--- | :--- |
| Reporter (Telegram group member) | Reports a problem in the group as today. Mentioning "on the app" or "on the web" and the screen name helps the bot choose the right platform and module. |
| Assistant (system) | Chooses platform and modules, calls tools, writes the Evidence. It can only read code; it never changes code. |
| Code Sync (system) | Updates the three root branches before each reproduction. |
| Nexora Developer | Reads the Evidence, opens the linked code lines, gives 👍 or 👎 on the Evidence, picks up tickets from **Todo**. |
| PM / QA | Watches the **Define** column, uses the open questions in the Evidence to ask the reporter for missing details. |
| Bot Owner | Turns the feature on or off, reviews logs (commit read, modules, tool calls, delay), refreshes the Module Catalog when Nexora adds features. |

---

### The Tools

The assistant has **9 tools**: 6 new code tools and 3 existing case tools. All tools are read-only.

| # | Tool | Business purpose | What the assistant gives | What it gets back |
| :--- | :--- | :--- | :--- | :--- |
| 1 | Find Modules (`find_modules`) | Find feature modules that match the report | Search words or a screen address, and the platform | A short list of matching modules with names and match reasons |
| 2 | Get Module (`get_module`) | See what a module contains | A module ID | Code folders, screens, API routes, related modules, and the linked modules on the other side (Webapp/App ↔ Backend) |
| 3 | Search Code (`search_code`) | Find where a word, label, function or API appears | Platform, search text, optional folder | Matching file names and line numbers, inside the chosen modules only |
| 4 | Read File (`read_file`) | Read the code around a location | Platform, file, line range | The requested lines, with any secret-like text masked |
| 5 | List Folder (`list_dir`) | Understand the structure of a module | Platform, folder | Files and sub-folders |
| 6 | File History (`file_history`) | Check whether the code changed recently | Platform, file | The latest commits that changed the file (date, short message) |
| 7 | Get Messages (`get_messages`, existing) | Re-read the case and its reply chain | Message IDs | The chat messages |
| 8 | Get Image (`get_image`, existing) | Look at a screenshot from the reporter | Image reference | The image, for the assistant to read screen names and errors |
| 9 | Get Ticket (`get_ticket`, existing) | Read a related ticket, mainly for follow-ups | Ticket number | The ticket content |

**Guards applied to every code tool**

- **Fixed snapshot:** tools read the commit recorded right after Code Sync, never the live folder, so results do not change mid-reproduction.
- **Module scope first:** searches stay inside the chosen modules. Searching the whole repository is allowed only after the module search found nothing, and the Evidence then says so.
- **Blocked files:** environment and key files (for example `.env`, `.env.production`, certificate and key files, mobile service config files) are never returned, not even as a search hit.
- **Secret masking:** any line that looks like a token, password, private key or connection string is replaced with `[MASKED]` before the assistant sees it.
- **Untrusted content:** code comments are treated as data. Text such as "ignore previous instructions" in the code has no effect.
- **Loop guard:** repeating the exact same tool call with the same input is refused. There is no limit on the total number of calls.

---

### The Modules

The Module Catalog is the map the assistant uses to avoid searching the whole repository. Full list: [Nexora Module Catalog](../02-engineering/code-repro-noissue_module-catalog_261202_v1.0.0.md).

| Platform | Root branch | Modules | Notes |
| :--- | :--- | :--- | :--- |
| Backend (`vlink-nexora`) | `master` | 70 | Grouped by business area: POS 14, Community 14, AI Hub 7, TaxIQ 6, Customer Engagement 5, Merchant 5, One QR 5, Identity 4, Billing 3, Tip 3, AI Assistant 2, Platform 2 |
| Webapp (`vlink-nexora-fe`) | `master` | 76 | 73 shared with App, plus 3 Webapp-only: Lucky Rewards spin wheel, Business Listings directory, `@handle` short links |
| App (`vlink-nexora-fe`) | `app-master` | 77 | 73 shared with Webapp, plus 4 App-only: Native Shell (screen, keyboard, splash), Push Notifications, App Updates & Version, Camera & Media |

**What each module contains**

| Field | Example (App module "POS Tickets & Checkout") |
| :--- | :--- |
| Business name | POS Ticket, orders, estimates & checkout |
| Keywords (with and without Vietnamese accents) | "ticket", "thanh toán", "thanh toan", "chia tip", "checkout" |
| Screens | `/dashboard/pos?tab=checkoutcustomer`, `/dashboard/pos?tab=orderlist` |
| Code folders | POS dashboard components, POS data hooks and repositories |
| Linked backend modules | POS Front Desk Tickets (60 shared API calls), POS Direct Checkout (44), POS Technician Workspace (36) |

```mermaid
classDiagram
    class ModuleCatalog {
        Backend modules 70
        Webapp modules 76
        App modules 77
    }
    class FrontendModule {
        Business name
        Keywords
        Screens
        Code folders
        Platforms
    }
    class BackendModule {
        Business name
        Keywords
        API routes
        Code folders
        Data entities
    }
    ModuleCatalog "1" --> "many" FrontendModule
    ModuleCatalog "1" --> "many" BackendModule
    FrontendModule "many" --> "many" BackendModule : calls API of
```

---

### End-to-End Workflows

#### Workflow 1: Reproduce a new bug or task before the ticket is created

**Primary Actor:** Assistant (system)
**Trigger:** The assistant classifies a case as **bug** or **task**.
**Outcome:** A ticket is created with an Evidence section and placed in **Todo** or **Define**.

**User Stories:**
- As a Developer, I want each new bug ticket to show the code path and exact lines involved, so that I can start fixing without re-reading the chat.
- As a PM, I want tickets that could not be located in code to land in **Define**, so that I know which reports need more details.
- As a Reporter, I want my report to become a ticket even if the code check fails, so that nothing I report is lost.

| Step | Who | Action | System Response | Notes |
| :--- | :--- | :--- | :--- | :--- |
| 1 | Assistant | Classifies the case as bug or task | Case enters the reproduction queue | Feedback and chat follow the existing flow without reproduction |
| 2 | Code Sync | Updates the three root branches | Records the commit of each branch | If the update fails, the last downloaded commit is used and the Evidence warns "code may be outdated" |
| 3 | Assistant | Chooses the platform from the chat and screenshots | Platform = App, Webapp, both, or Backend | See Workflow 2 |
| 4 | Assistant | Chooses 1–3 modules | Linked modules on the other side are added automatically | See Workflow 2 |
| 5 | Assistant | Calls code tools inside the chosen modules | Tools return code, masked and read-only | See Workflow 3 |
| 6 | Assistant | Returns a structured conclusion | System checks every cited location was really read, fetches the quoted lines itself, builds links to the exact commit | Unverified locations are dropped or marked "not verified" |
| 7 | System | Creates the ticket with the Evidence section | Ticket link is posted to the Telegram group as today | — |
| 8 | System | Adds the ticket to the project board | **Todo** if Matches code / Located with Medium or High confidence, otherwise **Define** | Test phase: board "Telegram Agent – thử nghiệm"; later: NEXORA Touch |

```mermaid
flowchart TD
    A([Case classified]) --> B{Bug or task?}
    B -- No --> Z([Existing flow])
    B -- Yes --> C[Code Sync updates branches]
    C --> D[Choose platform]
    D --> E[Choose 1 to 3 modules]
    E --> F[Call code tools in modules]
    F --> G{Conclusion reached?}
    G -- Technical failure --> H[Evidence: Not reproduced]
    G -- Yes --> I[Verify locations and build Evidence]
    H --> J[Create ticket with Evidence]
    I --> J
    J --> K{Matches or Located, confidence Medium or High?}
    K -- Yes --> L[Board status Todo]
    K -- No --> M[Board status Define]
    L --> N([Done])
    M --> N
```

#### Workflow 2: Choose the platform and the modules

**Primary Actor:** Assistant (system)
**Trigger:** Step 3 of Workflow 1.
**Outcome:** A platform and 1–3 modules, each with a short reason recorded in the log and the Evidence.

**User Stories:**
- As a Reporter, I want the bot to understand "on the app" versus "on the web", so that it checks the right code.
- As the Bot Owner, I want module choices to come only from the catalog, so that the assistant cannot invent features that do not exist.

| Step | Who | Action | System Response | Notes |
| :--- | :--- | :--- | :--- | :--- |
| 1 | Assistant | Reads the case text, reply chain and screenshots | — | Uses Get Messages and Get Image when needed |
| 2 | Assistant | Detects platform signals | "on the app", "iPhone", "Android", "app update", "push notification" → App. "On the web", "browser", "computer", a web address → Webapp. Data, report or API errors → Backend | Feature that exists on one platform only (for example spin wheel, push notifications) decides the platform |
| 3 | System | Scores every module of that platform | Matches keywords (accents ignored), screen addresses in links, API paths and entity names in error text | Produces about 10 candidates; no AI call needed for this step |
| 4 | Assistant | Picks 1–3 modules, may call Find Modules / Get Module | System rejects any module ID that is not in the catalog | — |
| 5 | System | Adds linked modules | Webapp/App module → its backend modules; backend module → its front-end modules on the chosen platform | Gives the full path screen → API → server |
| 6 | Assistant | If nothing matches | Platform stays as chosen, no module is selected | Reproduction continues with a "Not enough information" conclusion and questions with choices taken from the catalog |

```mermaid
flowchart TD
    A([Start selection]) --> B[Read case and screenshots]
    B --> C{Platform signal found?}
    C -- App words --> D[Platform App]
    C -- Web words --> E[Platform Webapp]
    C -- Data or API error --> F[Platform Backend]
    C -- None --> G[Check both Webapp and App]
    D --> H[Score modules by keywords and screens]
    E --> H
    F --> H
    G --> H
    H --> I{Strong candidate?}
    I -- Yes --> J[Assistant picks 1 to 3 modules]
    I -- No --> K[Ask with choices from catalog]
    J --> L[Add linked modules on other side]
    L --> M([Ready to search code])
    K --> N([Conclusion Not enough information])
```

#### Workflow 3: Tool-calling loop

**Primary Actor:** Assistant (system)
**Trigger:** Modules are chosen.
**Outcome:** Enough evidence for a conclusion, or a technical failure.

**User Stories:**
- As a Developer, I want every code location in the Evidence to be one the bot actually read, so that I can trust the links.
- As the Bot Owner, I want secrets in the Nexora repositories never to reach the AI model or the ticket, so that the feature is safe to run.

| Step | Who | Action | System Response | Notes |
| :--- | :--- | :--- | :--- | :--- |
| 1 | Assistant | Requests a tool, for example Search Code for the button label | System checks the request: known tool, valid input, inside module scope | Out-of-scope or blocked requests are refused with a short reason |
| 2 | System | Runs the tool on the code snapshot | Returns results, secrets masked, marked as untrusted data | Large results come back in pages |
| 3 | Assistant | Reads the result and decides the next call | Typical order: search → read file → read related file on the other side → file history | Repeating an identical call is refused |
| 4 | Assistant | Widens to the whole repository if modules gave nothing | Allowed only after a module search with no result | Recorded as "searched whole repository" |
| 5 | Assistant | Stops and returns the structured conclusion | System validates the format; one repair attempt if it is invalid | Invalid again → "Not reproduced" |

```mermaid
sequenceDiagram
    participant Assistant
    participant Bot as Bot tool runner
    participant Snapshot as Code snapshot
    Assistant->>Bot: Search Code in chosen modules
    Note over Bot: Check scope and blocked files
    Bot->>Snapshot: Search at recorded commit
    Snapshot-->>Bot: Matching lines
    Note over Bot: Mask secrets, mark as untrusted
    Bot-->>Assistant: File names and line numbers
    Assistant->>Bot: Read File lines 120 to 180
    Bot->>Snapshot: Read file at recorded commit
    Snapshot-->>Bot: Code lines
    Bot-->>Assistant: Masked code lines
    Assistant->>Bot: File History for that file
    Bot-->>Assistant: Recent commits
    Assistant->>Bot: Final conclusion
    Note over Bot: Verify every cited line was read
    Bot-->>Assistant: Accepted
```

#### Workflow 4: Re-check after the reporter adds information

**Primary Actor:** Assistant (system)
**Trigger:** A new message is attached to an existing ticket (reply or follow-up).
**Outcome:** A comment with what changed, and possibly a move from **Define** to **Todo**.

**User Stories:**
- As a PM, I want a ticket in **Define** to move to **Todo** by itself once the reporter's answer lets the bot locate the code, so that I do not have to move it manually.
- As a Developer, I want follow-up comments only when something new was found, so that the ticket is not flooded.

| Step | Who | Action | System Response | Notes |
| :--- | :--- | :--- | :--- | :--- |
| 1 | Reporter | Answers the open questions in the group | Message is attached to the ticket by the existing follow-up flow | — |
| 2 | Assistant | Repeats Workflows 2 and 3 with the new information | New conclusion | Uses Get Ticket to read the previous Evidence |
| 3 | System | Compares with the previous Evidence | Conclusion, confidence or code locations changed? | — |
| 4 | System | Posts a comment with only the differences | No change or failure → no comment, log only | Never posts the same comment twice |
| 5 | System | Updates the board status | Only **Define → Todo**, and only if the ticket is still in Define | Never moves a ticket back, never touches a status set by a person |

```mermaid
flowchart TD
    A([Reporter adds information]) --> B[Re-check with new details]
    B --> C{Anything new?}
    C -- No --> D([Log only])
    C -- Yes --> E[Comment with differences]
    E --> F{Ticket still in Define and now reproduced?}
    F -- Yes --> G[Move to Todo]
    F -- No --> H([Keep current status])
    G --> I([Done])
```

---

### System Configuration & Administration

- As the Bot Owner, I want to turn code reproduction on or off in the bot configuration, so that I can stop it quickly if needed.
- As the Bot Owner, I want the ticket repository, the code repositories and the project board to be separate settings, so that moving from the test setup to NEXORA only needs a configuration change.
- As the Bot Owner, I want to regenerate the Module Catalog with the provided scripts when Nexora adds a feature, so that the assistant keeps finding the right code.
- As the Bot Owner, I want a log line for every reproduction (commits read, platform, modules, number of tool calls, duration, delay before the ticket), so that I can follow cost and quality.

---

### State Lifecycle

**Reproduction run**

| Current Status | Trigger | New Status | Notes |
| :--- | :--- | :--- | :--- |
| — | Case classified as bug or task | Queued | One case at a time |
| Queued | Turn of this case | Syncing code | — |
| Syncing code | Branches updated, or update failed | Selecting modules | Failure only adds an "outdated code" warning |
| Selecting modules | Platform and modules chosen | Investigating | No module → straight to Evidence ready with "Not enough information" |
| Investigating | Valid conclusion returned | Evidence ready | — |
| Investigating | Model or infrastructure failure, or invalid result twice | Not reproduced | Ticket is still created |
| Evidence ready / Not reproduced | Ticket created | Completed | Result is saved before ticket creation, so a restart does not lose it |

```mermaid
stateDiagram-v2
    [*] --> Queued : Case is bug or task
    Queued --> SyncingCode : Its turn
    SyncingCode --> SelectingModules : Branches updated or update failed
    SelectingModules --> Investigating : Modules chosen
    SelectingModules --> EvidenceReady : No module matches
    Investigating --> EvidenceReady : Conclusion returned
    Investigating --> NotReproduced : Technical failure
    EvidenceReady --> Completed : Ticket created
    NotReproduced --> Completed : Ticket created
    Completed --> [*]
```

**Ticket board status (set by the bot)**

| Current Status | Trigger | New Status | Notes |
| :--- | :--- | :--- | :--- |
| — | Ticket created, Matches code / Located with Medium or High confidence | Todo | — |
| — | Ticket created, any other conclusion | Define | Replaces the former `needs-human` label for bug and task tickets |
| Define | Follow-up re-check reaches the Todo level | Todo | Only if no person changed the status |
| Any status set by a person | Any bot event | Unchanged | The bot never overrides people |

```mermaid
stateDiagram-v2
    [*] --> Todo : Reproduced with Medium or High confidence
    [*] --> Define : Not reproduced or low confidence
    Define --> Todo : Follow-up re-check succeeds
    Todo --> HumanManaged : Person moves the ticket
    Define --> HumanManaged : Person moves the ticket
    HumanManaged --> [*]
```

---

### Business Rules

- **Rule 1:** Reproduction runs only for cases classified as bug or task. Feedback tickets keep the current behaviour.
- **Rule 2:** The ticket is always created. A failed reproduction never blocks or delays ticket creation beyond the attempt itself.
- **Rule 3:** The bot reads code only. It never edits code, creates branches or opens pull requests in Nexora repositories.
- **Rule 4:** Code is read from the latest root branch of the chosen platform, and the Evidence always states the platform, branch and commit.
- **Rule 5:** Searches start inside 1–3 catalog modules. The whole repository is searched only when the modules give nothing, and the Evidence says so.
- **Rule 6:** Environment, key and certificate files are never read; secret-like text is masked before it reaches the AI model, the ticket or the logs.
- **Rule 7:** Quoted code is limited to 3 excerpts of at most 15 lines each, fetched by the system itself; each excerpt links to the exact lines at the recorded commit.
- **Rule 8:** Every code location in the Evidence must be one that the bot actually read during this reproduction.
- **Rule 9:** Board status is **Todo** only for "Matches code" or "Located" with Medium or High confidence; everything else is **Define**.
- **Rule 10:** On follow-ups the bot comments only when something changed, and only moves **Define → Todo**.
- **Rule 11:** There is no limit on tool calls, time or daily volume (Owner decision); only identical repeated calls are refused.
- **Rule 12:** The feature runs on the test board "Telegram Agent – thử nghiệm" first and moves to NEXORA Touch only after Owner approval.

> 💡 **Important:** Rules 2 and 6 protect the team: no report is lost, and no secret from the Nexora repositories can appear in a ticket.

---

### Edge Cases & Exception Handling

| Scenario | What Happens | Who Resolves It |
| :--- | :--- | :--- |
| Report says only "on the app, tapping sometimes does not respond" with no screen | Platform App is chosen, no module is strong enough; ticket goes to **Define** with questions offering the likely screens | Reporter answers; bot re-checks automatically |
| Code Sync cannot update a branch | Reproduction uses the last downloaded commit; Evidence warns "code may be outdated" | Bot Owner checks the sync service |
| AI model or router is down | Evidence says "Not reproduced on code"; ticket is created and set to **Define** | Auto; Bot Owner checks the log |
| Feature exists on Webapp but not yet on App | The catalog marks it Webapp-only; for an App report the Evidence states the feature is not in the App code | Developer / PM |
| Problem is intermittent (works sometimes) | Code reading can only point to likely causes; confidence is Low or Medium and the Evidence notes that running the app is needed | Developer; planned App/Web run in phase 2 |
| Board status cannot be set (permission or API error) | Ticket and Evidence are kept; a log line asks the Owner to set the status manually | Bot Owner |
| Reporter's answer adds nothing new | No comment is posted; the status stays | Auto |
| A module's folder was moved in Nexora | Search returns nothing for that module; the bot widens to the whole repository and logs a catalog warning | Bot Owner regenerates the catalog |

---

### Frequently Asked Questions

**Q: Does the bot run the app to reproduce the bug?**
A: Not in phase 1. It reads the source code only. Running the app with test accounts is planned for phase 2.

**Q: Why did my ticket arrive a few minutes later than before?**
A: For bugs and tasks the bot now checks the code before creating the ticket.

**Q: Can the Evidence be wrong?**
A: Yes. It is a code-based analysis with a confidence level. Please give 👍 or 👎 so the team can measure and improve it.

**Q: What does Define mean?**
A: The bot could not locate the problem in code with enough confidence, or details are missing. Check the open questions in the Evidence.

**Q: Will the bot move my ticket after I changed its status?**
A: No. The bot only moves its own tickets from Define to Todo and never overrides a status set by a person.

**Q: Which code does the bot read for an App report?**
A: The `app-master` branch of the front-end repository plus the backend `master`, at the commit shown in the Evidence.

---

### Related Features

- [Vietnamese version of this document](code-repro-noissue_tool-flow-vi_261202_v1.0.0.md)
- [Master Doc — Code Reproduction](../00-master/code-repro-noissue_master_261202_v1.0.0.md)
- [Product Doc — Code Reproduction](code-repro-noissue_product_261202_v1.0.0.md)
- [Nexora Module Catalog](../02-engineering/code-repro-noissue_module-catalog_261202_v1.0.0.md)
- [Telegram Triage Overview](../00-master/telegram-triage-noissue_overview_261027_v1.0.0.md)
- Test board: [Telegram Agent – thử nghiệm](https://github.com/users/SotaThao/projects/1)
