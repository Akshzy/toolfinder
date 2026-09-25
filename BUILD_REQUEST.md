# BUILD REQUEST — Evidence-Driven AI Research Engine

## 1. WHAT TO BUILD

**Application:** Evidence-Driven AI Research Engine

Build a production-quality web application that accepts a natural-language research request and autonomously investigates it across multiple sources, verifies the collected evidence, and produces a traceable research briefing.

The system must treat retrieved evidence—not the LLM's prior knowledge—as the source of truth.

### Core pipeline

```text
User Request
    ↓
Research Planning
    ↓
Task Graph
    ↓
GitHub / Web / Data Sources
    ↓
Evidence Collection
    ↓
Context Engineering
    ↓
Entity Resolution
    ↓
Claim Extraction
    ↓
Evidence Graph
    ↓
Claim Verification
    ↓
AI Synthesis
    ↓
Cited Verified Briefing
```

---

## 2. CORE FEATURES

### Research

- Natural-language research input.
- Research planner that decomposes a request into structured tasks.
- Parallel execution of independent research tasks where appropriate.
- GitHub research:
  - repositories
  - README
  - source structure
  - issues
  - releases
  - commits
  - dependencies
- Web research with source URL, metadata, publication date when available, extracted content, and provenance.
- Extensible connector architecture for future data sources.

### Evidence & Context

- Normalize retrieved information.
- Deduplicate evidence.
- Rank sources and evidence.
- Hybrid retrieval: keyword, semantic, and metadata filtering.
- Build task-specific context.
- Resolve references that represent the same entity.
- Avoid automatically merging ambiguous entities.
- Extract claims with claim-level provenance.
- Build an evidence graph connecting entities, claims, evidence, sources, and relationships.

### Verification

- Check whether important claims have supporting evidence.
- Detect contradictory evidence where possible.
- Distinguish verified fact, inference, opinion, uncertainty, and unsupported claim.
- Prefer primary sources where practical.
- Never fabricate evidence or citations.
- Never claim a source was checked when it was not.
- Final synthesis must use verified research context.

### Research Runs

- Persist research runs.
- Persist tasks, sources, evidence, entities, claims, relationships, and verification results.
- Allow incomplete research to resume.
- Allow failed tasks to retry.
- Maintain a chronological research timeline / flight recorder.
- Allow users to inspect how important conclusions were produced.
- Support continuing an existing research run with follow-up questions.
- Reuse existing evidence where relevant instead of unnecessarily repeating research.

---

## 3. MAIN USER FLOWS

### Start Research

1. User enters a natural-language research request.
2. System creates a structured research plan.
3. Planner selects appropriate research tools.
4. Independent tasks execute in parallel where appropriate.
5. Evidence is collected and normalized.
6. Context Engine assembles task-specific context.
7. Entities are resolved.
8. Claims are extracted.
9. Evidence graph is constructed.
10. Verification checks supporting and contradictory evidence.
11. AI generates a final briefing from verified context.
12. User receives a cited briefing.

### Continue Research

1. User opens an existing research run.
2. User asks a follow-up question.
3. System identifies what information is already available.
4. System researches only missing information where possible.
5. New evidence is merged into the existing research state.
6. Verification runs again where necessary.
7. Updated briefing is generated.

### Inspect Evidence

The user must be able to navigate:

```text
Claim
  ↓
Evidence
  ↓
Source
```

For contradictions:

```text
Claim
  ↓
Conflicting Evidence
  ↓
Source A / Source B
```

### Research History

Users can reopen previous runs, inspect the timeline, resume incomplete runs, retry failed tasks, and compare research runs where practical.

---

## 4. UI / UX

**Platform:** Web

**Preferred stack:** Next.js + TypeScript + Tailwind CSS

Create a clean, modern research/analyst interface. The product should feel like a research and investigation tool, not a generic chatbot.

Evidence and provenance should be visually prominent.

The user should understand whether the system is planning, searching, processing, resolving, verifying, synthesizing, completed, partially failed, or blocked.

Do not overwhelm the user with raw execution logs by default.

### Required screens

#### Research Home

- Research input
- Example research prompts
- Recent research runs

#### Active Research

Show goal, plan, task status, sources discovered, entities discovered, claims extracted, and verification progress.

#### Final Briefing

Show executive summary, main findings, evidence-backed sections, confidence/uncertainty, contradictions, and citations/sources.

#### Evidence Explorer

Allow inspection of claims, evidence, sources, entities, and relationships.

#### Research Graph

Interactive visualization of:

```text
Entity → Relationship → Claim → Evidence → Source
```

#### Research Timeline

Chronological execution history.

#### Source Viewer

Display source metadata, URL, relevant extracted passages, provenance, and relationship to claims.

### Important interactions

- Claim → evidence
- Evidence → source
- Entity → entity details
- Contradiction → conflicting evidence
- Task → task output
- Resume research
- Retry failed task
- Filter by source type, confidence, and status

### Responsive behavior

- Desktop-first
- Tablet usable
- Mobile supports research reading
- Graph view may simplify on mobile

---

## 5. TECHNICAL REQUIREMENTS

### Frontend

- Next.js
- TypeScript
- Tailwind CSS

### Backend

- Python
- FastAPI
- Async execution where appropriate

### Database

- PostgreSQL
- pgvector initially

Store at minimum:

- users
- research runs
- tasks
- sources
- documents
- entities
- claims
- evidence
- relationships
- research state
- verification results

Do **not** introduce Neo4j initially unless implementation evidence shows that PostgreSQL is insufficient.

### AI

Create a configurable LLM provider abstraction. Do not hard-code the entire system around a single model provider.

Configuration should support model, embedding model, context/token limits, and provider configuration.

### Retrieval

Implement keyword retrieval, semantic retrieval, metadata filtering, source ranking, and evidence ranking. Prefer hybrid retrieval.

### Orchestration

Prefer:

```text
Planner
   ↓
Task Graph
   ↓
Deterministic Tools / Connectors
   ↓
Evidence
   ↓
Verification
   ↓
Synthesis
```

Do not build one monolithic autonomous agent. Use reasoning agents only where reasoning is necessary. Keep deterministic operations deterministic.

### Initial connectors

Implement first:

1. GitHub
2. Web research

The connector architecture must allow future additions such as documentation, package registries, academic sources, news, public APIs, and other authorized data sources.

### GitHub

Use the official GitHub API where appropriate. Never hard-code credentials.

### Reliability

Implement caching where useful, rate limiting, exponential backoff, connector-specific retry policies, and graceful partial failure.

---

## 6. SECURITY & DATA INTEGRITY

The system must:

- keep credentials out of source code
- use environment/configuration management
- validate external inputs
- restrict connector permissions
- prevent unauthorized external write actions
- preserve provenance
- maintain an auditable chain from final claim to source
- clearly distinguish unavailable data from verified data

External write operations must require explicit authorization.

---

## 7. OBSERVABILITY

Track at minimum:

- research run ID
- task ID
- tool calls
- latency
- errors
- retries
- retrieved sources
- verification results
- token/cost information where available
- task state transitions

Maintain a research timeline that allows a completed or failed run to be reconstructed.

---

## 8. NON-NEGOTIABLE RULES

The application must **not**:

- treat LLM knowledge as verified evidence
- fabricate evidence
- fabricate citations
- claim that a source was checked when it was not
- present unsupported claims as facts
- silently hide source conflicts
- automatically merge ambiguous entities
- depend entirely on one external provider
- use an LLM for deterministic work unnecessarily
- mark research complete merely because a model generated an answer
- treat search snippets as equivalent to verified source content

The final briefing must preserve:

```text
Final Claim
    ↓
Evidence
    ↓
Original Source
```

Important conclusions must remain inspectable.

---

## 9. ACCEPTANCE CRITERIA

The application is complete only when the harness can produce actual verification evidence for the following.

### Core Research

- Natural-language research request works.
- Planner creates a structured research plan.
- GitHub research works.
- Web research works.
- Independent tasks can execute in parallel.
- Evidence is normalized.
- Context Engine produces task-specific context.
- Clear entities are resolved correctly.
- Ambiguous entities are not silently merged.
- Claims are extracted.
- Evidence graph stores relevant relationships.
- Verification checks supporting and contradictory evidence.
- AI produces a final briefing from verified context.

### Provenance

- Important claims link to evidence.
- Evidence links to original sources.
- Users can inspect sources.
- Unsupported claims are identified or excluded.
- Contradictions are surfaced.

### Research State

- Research runs persist.
- Runs can be reopened.
- Incomplete runs can resume.
- Failed tasks can retry.
- Research timeline is available.

### Reliability

- Individual source failures do not crash the complete research run.
- Rate limits are handled.
- Retries work.
- Partial results are clearly identified.
- No fabricated citations or sources are produced.

### UI

- User can start research.
- User can monitor research progress.
- User can read the final briefing.
- User can inspect evidence.
- User can inspect sources.
- User can inspect entities and relationships.
- User can view research history.

---

## 10. REQUIRED END-TO-END VERIFICATION

The implementation must test at least these scenarios:

### Test 1 — Authoritative Source

Research question where a reliable primary/authoritative source exists.

Verify source retrieval, evidence storage, claim-to-evidence linkage, and citation in the final briefing.

### Test 2 — Multiple Agreeing Sources

Verify that multiple independent sources supporting the same claim are represented correctly.

### Test 3 — Contradictory Sources

Provide a research question where credible sources disagree.

Verify that conflicting evidence is retained, contradiction is detected or surfaced, and the final briefing does not silently choose one side without evidence.

### Test 4 — Unavailable Source

Simulate or use an unavailable source.

Verify that failure is recorded, retry policy operates, remaining research can continue, and the system does not fabricate the missing source.

### Test 5 — Ambiguous Entity

Use an entity name that could refer to multiple entities.

Verify that ambiguity is detected, entities are not silently merged, and additional evidence or uncertainty is surfaced.

### Test 6 — Multi-Tool Research

Use a research question requiring both GitHub and Web research.

Verify:

```text
Question
→ Plan
→ GitHub
→ Web
→ Evidence
→ Context
→ Entity Resolution
→ Claims
→ Verification
→ Synthesis
```

### Test 7 — Failure and Resume

Interrupt or fail a research task.

Verify:

```text
Failure
→ Persist State
→ Resume
→ Retrieve Missing Information
→ Continue
→ Verify
→ Complete
```

---

## 11. INITIAL MVP SCOPE

Build the first production-capable version around:

1. Natural-language research input
2. Planning Agent
3. GitHub connector
4. Web connector
5. Context Engine
6. Basic Entity Resolution
7. Claim Extraction
8. Evidence/provenance storage
9. Verification
10. AI synthesis
11. Cited final briefing
12. Persistent research runs

Do not overbuild V1.

Do not add a dedicated graph database, large connector ecosystem, automated monitoring, alerts, advanced temporal reasoning, or other future capabilities unless implementation evidence demonstrates that they are required for the MVP acceptance criteria.

---

## 12. PRODUCT PRINCIPLE

Do not build:

```text
Question
   ↓
LLM
   ↓
Answer
```

Build:

```text
Question
   ↓
Plan
   ↓
Retrieve
   ↓
Normalize
   ↓
Resolve Entities
   ↓
Extract Claims
   ↓
Collect Evidence
   ↓
Check Contradictions
   ↓
Verify
   ↓
Reason
   ↓
Cited Answer
```

Position the product as an evidence-driven AI research engine that plans investigations, gathers information from heterogeneous sources, resolves entities, constructs an evidence graph, verifies claims, and produces traceable research briefings.

---

## 13. AUTONOMOUS BUILD INSTRUCTION

Build the application autonomously when sufficient information exists.

Do not repeatedly ask for confirmation for reasonable implementation decisions.

Choose sensible defaults when details are unspecified.

Ask the user only when genuinely blocking information is missing.

If an implementation approach fails, diagnose the problem, inspect the existing implementation, and choose a valid alternative where possible.

Keep the implementation modular and maintainable.

Do not consider the task complete because the UI renders or because the model reports success.

Completion requires actual verification evidence.

Before declaring completion, demonstrate:

```text
Natural Language
→ Planning
→ GitHub/Web Research
→ Context Engine
→ Entity Resolution
→ Evidence Graph
→ Claim Verification
→ AI Synthesis
→ Verified Briefing
```

Final claims must be traceable to retrieved evidence.

---

## 14. DEFINITION OF DONE

The project is DONE only when:

- required MVP functionality is implemented
- the application runs successfully
- core user flows work
- persistence works
- GitHub research works
- Web research works
- evidence provenance works
- verification works
- contradiction handling works
- resume/retry works
- required UI flows work
- required end-to-end tests pass
- security constraints are enforced
- no fabricated evidence/citations are accepted
- important final claims can be traced back to retrieved evidence
- the harness has recorded actual verification evidence for completion

If correctness cannot be established, report the run as incomplete, blocked, or failed rather than pretending it succeeded.
