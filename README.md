# fleet-review

> A production-grade, multi-agent code review system built on [LangGraph](https://github.com/langchain-ai/langgraph) and Claude. Ten specialized AI agents review a pull request in parallel — catching security holes, auth bugs, performance regressions, API contract breaks, test gaps, and more — with a shared memory layer, a human-in-the-loop checkpoint, and two preprocessing pipelines that keep the system reliable on real-world pull requests.

---

## Why this exists

Most "AI code review" demos point one LLM at a diff and print output. That works on toy examples. It falls apart in production for two reasons:

1. **A git diff hides most of the damage.** A signature change in one file can silently break twenty callers in other files — none of which appear in the diff.
2. **Large PRs exhaust the context window.** Dump a 50-file refactor into one prompt and the model quietly drops the severe bug on page 30.

This system solves both with deterministic, pre-LLM preprocessing — an AST-based impact slicer and a semantic bin packer — then routes each tight, high-signal slice through a fleet of ten specialists.

---

## Architecture

```
┌─────────────────────────────────┐
│  Ingest                         │  AST signature diff + token measure
└────────────────┬────────────────┘
                 │
                 ▼
        ┌────────────────┐    large diff?
        │  Bin Splitter  │──────────────┐
        └────────────────┘              │ Send() per bin
                 │ small diff           │
                 ▼                      ▼
        ┌────────────────┐    ┌────────────────┐
        │  Load Memory   │◄───┤  Load Memory   │  (per bin)
        └────────┬───────┘    └────────┬───────┘
                 ▼                     ▼
        ┌────────────────┐    ┌────────────────┐
        │  Orchestrator  │    │  Orchestrator  │  selects relevant agents
        └────────┬───────┘    └────────┬───────┘
          Send() │ fan-out      Send() │ fan-out
   ┌─────────────┼─────────────────────┼──────────────┐
   ▼             ▼             ▼       ▼              ▼
security   auth   performance   api   testing   …(5 more)
   └─────────────┴─────────────────────┴──────────────┘
                 │ operator.add fan-in
                 ▼
        ┌────────────────────────────┐
        │  Human Review Checkpoint   │  interrupt() on critical / low-confidence
        └────────────┬───────────────┘
                     ▼
        ┌────────────────────────────┐
        │  Aggregate + Finalize      │  dedup · rank · security score · report
        └────────────────────────────┘
```

---

## Project layout

```
fleet-review/
├── main.py                        CLI entry point
├── requirements.txt
├── fleet/
│   ├── state.py                   ReviewState + Finding (shared schema)
│   ├── prompts.py                 10 specialist system prompts
│   ├── agents.py                  Agent factory → AGENT_REGISTRY
│   ├── memory.py                  Postgres store + in-memory fallback
│   ├── graph.py                   LangGraph graph assembly
│   ├── nodes/
│   │   ├── ingest.py              Token measurement + AST preprocessing
│   │   ├── orchestrator.py        LLM-based agent selection
│   │   ├── aggregator.py          Dedup, rank, security score, report
│   │   └── human.py               interrupt()-based human checkpoint
│   └── preprocessing/
│       ├── ast_slicer.py          Signature change detection + call-site finder
│       └── bin_packer.py          Semantic diff bin packing
```

**Import order (no circular deps):**
`state` → `prompts` → `agents` → `nodes/*` → `graph` → `main`

---

## The ten agents

| Agent | Domain |
|---|---|
| `security` | Injection, secrets, insecure defaults, CORS |
| `auth` | Missing auth checks, privilege escalation, session handling |
| `performance` | N+1 queries, blocking I/O in async, unbounded caches |
| `api` | Breaking schema changes, missing pagination, versioning |
| `testing` | Untested logic, flaky patterns, missing edge cases |
| `architecture` | Tight coupling, circular deps, layer violations |
| `ui_ux` | Missing loading/error states, inconsistent design system usage |
| `accessibility` | ARIA, keyboard nav, WCAG AA contrast |
| `seo` | Meta tags, semantic HTML, crawl directives |
| `code_quality` | Unclear naming, duplication, dead code |

---

## Setup

### 1. Clone and install

```bash
git clone https://github.com/your-username/fleet-review.git
cd fleet-review
python -m venv .venv
# Windows
.venv\Scripts\activate
# macOS / Linux
source .venv/bin/activate

pip install -r requirements.txt
```

### 2. Set environment variables

```bash
# Required
export ANTHROPIC_API_KEY=sk-ant-...

# Optional — Postgres for durable memory and checkpointing
# Without these the system uses an in-memory fallback transparently
export REVIEW_MEMORY_CONN=postgresql://user:pass@localhost:5432/review_memory
export REVIEW_STATE_CONN=postgresql://user:pass@localhost:5432/review_state
```

On Windows use `$env:ANTHROPIC_API_KEY = "sk-ant-..."` in PowerShell.

---

## Usage

```bash
# Review a saved diff
python main.py path/to/changes.diff --pr 42 --repo my-org/my-repo --repo-root /path/to/repo

# Pipe directly from git
git diff main...feature-branch | python main.py - --pr 42 --repo my-org/my-repo --repo-root .

# JSON output (for CI pipelines, webhooks, etc.)
python main.py changes.diff --pr 42 --repo my-org/my-repo --output json

# Resume a review that was paused at the human checkpoint
python main.py changes.diff \
  --thread-id <thread-id-printed-on-pause> \
  --resume '{"security:auth.py:42:Missing rate limit": "approve", "performance:cache.py:118:Unbounded cache": "reject"}'
```

### Human checkpoint decisions

When the graph pauses, each finding key is `agent:file:line:title`. Valid verdicts:

| Verdict | Effect |
|---|---|
| `"approve"` | Finding kept as-is in the final report |
| `"reject"` | Finding removed; rejection stored in memory so it doesn't resurface |
| `"refine"` | Finding kept; human note can be appended |

---

## How the preprocessing works

### AST Impact Slicer

Before any LLM call, `preprocessing/ast_slicer.py` parses every modified Python file into an AST, diffs function signatures between old and new, then walks the rest of the repository to locate every external call site of any changed function. Those call sites are prepended to the agent's context as an **Impact Slice** — so agents see not just what changed, but what it breaks.

```
Signature of `check_session` changed from `check_session(token)` to `check_session(token, strict)`.
Found 20 external call site(s) that may be affected:
  api/views.py:134  check_session(user_token)
  middleware/auth.py:88  check_session(request.session["token"])
  ...
```

### Semantic Bin Packer

`preprocessing/bin_packer.py` measures the incoming diff in tokens. If it exceeds the 10,000-token budget, it splits along **file boundaries first**, then falls back to **Git hunk (`@@`) boundaries** for single oversized files, preserving the file header on every fragment. Each bin is routed through the full agent fleet independently and results are merged via `operator.add`.

---

## Design decisions

- **Pre-LLM preprocessing** — neither fix (impact slicing, bin packing) involves an LLM call. Both are deterministic and run in milliseconds.
- **Single AGENT_REGISTRY** — all ten agents are built by one factory from `PROMPT_MAP`. Adding an 11th agent is one entry in `prompts.py`.
- **Memory only reinforces confirmed findings** — findings are persisted only after a human approves them, preventing the memory layer from reinforcing hallucinations.
- **Transparent security score** — starts at 100, subtracts weighted penalties per security/auth finding. Auditable arithmetic, not an opaque model score.
- **Graceful degradation** — Postgres missing? `MemorySaver` and an in-memory store activate silently; zero code change needed.

---

## Extending the fleet

```python
# fleet/prompts.py

PROMPT_MAP = {
    ...
    "dependency_audit": """You are a senior dependency security auditor...
    {memory_context}
    """,
}
```

That's the entire change. The factory, registry, graph wiring, and aggregator all pick it up automatically.

---

## License

MIT
