# Agentic Pipeline

A local, autonomous coding framework — a self-hostable Claude-Code replacement.
Point it at any repository that contains a `PROJECT_PLAN.md`, run `python main.py`,
and a graph of specialised agents (planner, debaters, judge, architect,
implementor, reviewer, tester, linter, committer, memory) will decompose the
plan into milestones and implement them autonomously until everything is done.

Everything runs **locally** against [Ollama](https://ollama.com). No cloud calls.

- **Orchestration:** LangGraph (`StateGraph` with conditional repair loops)
- **Tooling:** LangChain tools (filesystem, shell, git, tests, lint)
- **Models:** DeepSeek-R1 (reasoning) + Qwen2.5-Coder (implementation), swappable
- **Memory:** SQLite (`storage/memory.db`) — tasks, milestones, summaries,
  artifacts, commits, checkpoints
- **Context:** exploits DeepSeek-R1's 128k window to ingest entire plans/files

## How it works

# Pipeline Architecture

```text
┌──────────────────────────────────────────────────────────────────────────────┐
│                            PROJECT EXECUTION LOOP                           │
│                 Continues until all milestones are completed                │
└──────────────────────────────────────────────────────────────────────────────┘

      ┌─────────┐
      │ Planner │
      └────┬────┘
           │
           ▼
   ┌────────────┐
   │ Debater A  │
   └────┬───────┘
        │
        ▼
   ┌────────────┐
   │ Debater B  │
   └────┬───────┘
        │
        ▼
   ┌────────────┐
   │   Judge    │
   └────┬───────┘
        │
        ▼
┌────────────────┐
│   Architect    │
└──────┬─────────┘
       │
       ▼
┌────────────────┐
│  Implementor   │
└──────┬─────────┘
       │
       ▼
┌────────────────┐
│    Reviewer    │
└───┬────────┬───┘
    │        │
 PASS      FAIL
    │        │
    │        ▼
    │   ┌──────────────┐
    │   │ Implementor  │
    │   └──────┬───────┘
    │          │
    │          ▼
    │   ┌──────────────┐
    │   │   Reviewer   │
    │   └──────────────┘
    │
    ▼
┌────────────────┐
│     Tester     │
└───┬────────┬───┘
    │        │
 PASS      FAIL
    │        │
    │        ▼
    │   ┌──────────────┐
    │   │ Implementor  │
    │   └──────┬───────┘
    │          │
    │          └───────► Review Cycle
    │
    ▼
┌────────────────┐
│     Linter     │
└───┬────────┬───┘
    │        │
 PASS      FAIL
    │        │
    │        ▼
    │   ┌──────────────┐
    │   │ Implementor  │
    │   └──────┬───────┘
    │          │
    │          └───────► Review Cycle
    │
    ▼
┌────────────────┐
│   Committer    │
└──────┬─────────┘
       │
       ▼
┌────────────────┐
│     Memory     │
└──────┬─────────┘
       │
       ▼
┌────────────────────────────────────────────────────────────┐
│      Milestone Completed → Return to Planner Loop         │
└────────────────────────────────────────────────────────────┘
```

---

# Agent Responsibilities

| Agent | Responsibility |
|-------|---------------|
| Planner | Select next milestone and define objectives |
| Debater A | Propose implementation strategy |
| Debater B | Challenge assumptions and suggest alternatives |
| Judge | Select the strongest approach |
| Architect | Convert strategy into technical design |
| Implementor | Write production code |
| Reviewer | Verify architecture, style, requirements, and constraints |
| Tester | Run automated tests and validate functionality |
| Linter | Enforce formatting and code quality |
| Committer | Save approved changes |
| Memory | Persist lessons learned, patterns, and milestone state |

---

# Execution Cycle

```text
PLAN
 ↓
DEBATE
 ↓
JUDGE
 ↓
DESIGN
 ↓
IMPLEMENT
 ↓
REVIEW
 ↓
TEST
 ↓
LINT
 ↓
COMMIT
 ↓
LEARN
 ↓
NEXT MILESTONE
```

---

# Recovery Logic

Reviewer Fail
→ Implementor

Tester Fail
→ Implementor
→ Reviewer
→ Tester

Linter Fail
→ Implementor
→ Reviewer
→ Tester
→ Linter

Success
→ Committer
→ Memory Update
→ Next Milestone

- **Repair loops:** a failing review, test, or lint routes back to the
  Implementor with the concrete failure feedback. Bounded by
  `max_repair_attempts`; when exhausted the milestone is marked `blocked` and
  the pipeline moves on.
- **Resume:** every completed milestone is checkpointed. Re-running picks up
  where it left off; `in_progress` milestones are reset to `pending`.

## Quick start

```bash
# 1. Install Ollama and pull the models
ollama pull deepseek-r1:latest
ollama pull qwen2.5-coder:14b

# 2. Install Python deps
pip install -r requirements.txt

# 3. Verify connectivity / models
python main.py --healthcheck

# 4. Drop a PROJECT_PLAN.md in your repo and run
cd /path/to/your/repo
python /path/to/agentic-pipeline/main.py --workdir .
```

## CLI

```
python main.py [options]

--workdir PATH        Target repository (default: current directory)
--plan PATH           Path to PROJECT_PLAN.md (default: <workdir>/PROJECT_PLAN.md)
--config PATH         Path to config.yaml (default: config/config.yaml)
--max-milestones N    Process at most N milestones this run (0 = unlimited)
--no-tests            Skip the tester gate
--no-lint             Skip the linter gate
--no-commit           Skip auto-commit
--fresh               Ignore prior DB/checkpoints and start clean
--healthcheck         Check Ollama + model availability, then exit
```

## kiro CLI (slash commands)

`kiro.py` wraps the common operations as slash commands you can run from inside
any target project. Two modes:

```
python kiro.py /status            # one command, then exit
python kiro.py                    # interactive shell: type /command, /exit to quit
python kiro.py --workdir PATH /run
```

> On MSYS/Git-Bash a leading `/word` argument gets rewritten to a Windows path
> before Python sees it. Use the interactive shell (where `/status` works), or
> drop the slash in one-shot mode (`python kiro.py status`). cmd.exe and
> PowerShell pass `/status` through fine.

| Command | What it does |
|---------|--------------|
| `/run [N] [--config NAME] [--no-commit] [--no-tests] [--no-lint] [--fresh]` | Run the pipeline (optionally N milestones) on this project |
| `/resume [--config NAME]` | Continue from the last checkpoint |
| `/status [N]` | Milestone progress + last N execution events |
| `/monitor [secs]` | Live-tail progress until Ctrl-C |
| `/checkpoint [label]` | Save a manual memory checkpoint |
| `/github <name> [--private] [--push] [--yes]` | Create a GitHub repo (PAT + REST) and optionally push |
| `/config [NAME\|show]` | List config profiles or set the default used by `/run` |
| `/models` | List Ollama models with a ~6 GB VRAM fit verdict |
| `/init [--force]` | Scaffold `PROJECT_PLAN.md` + `storage/` in a new project |
| `/plan` | Validate the plan and preview milestones |
| `/help` | List all commands |

**`/github` auth:** put a GitHub Personal Access Token (scope `repo`) in the
`GITHUB_TOKEN` env var, or write it to `~/.config/kiro/github_token`. The token
is never logged. Pushing prompts for confirmation and refuses to publish obvious
secret files (`.env`, `*.pem`, …) without an explicit `--yes`.

## Running on 6 GB VRAM (RTX 4050 etc.)

Use the `config.6gb.yaml` profile — it is the default for `kiro /run`:

```
python main.py --config config/config.6gb.yaml      # or: kiro /run
```

It assigns **one model (`qwen2.5-coder:7b`) to every role** so Ollama keeps a
single model resident instead of reloading weights between agents (the dominant
cost on a small card), uses `num_ctx: 16000`, `keep_alive: 30m`, a `num_predict`
cap, and a `brief_char_budget` that trims the project brief so it fits the
window. Run `kiro /models` to see which installed models actually fit. Use
`config.yaml` (DeepSeek-R1 + 14b) only on a larger GPU.

## Web research (prior art)

When `research.enabled` is set (on in `config.6gb.yaml`), a **ResearchAgent**
runs after each milestone is selected: it searches the web (DuckDuckGo, no API
key) for how the milestone's problem is normally solved, fetches the top
results, and digests them into a compact "prior art" block that the debaters,
architect, and implementor build on — so the models don't burn tokens
re-deriving well-known practice.

```yaml
research:
  enabled: true      # set false for fully offline runs
  max_results: 4
  fetch: 2           # top results to fetch + digest
  fetch_chars: 6000  # max chars read per page
  timeout: 15
```

**Safety:** fetched pages are treated as untrusted DATA — the digest prompt is
explicitly told to ignore any instructions inside them (prompt-injection
defence), and nothing fetched is ever executed. The feature is a no-op when
disabled or offline (failures degrade to "no prior art", never an error).



## Configuration (`config/config.yaml`)

Swap models per role without touching code:

```yaml
models:
  planner_model:     "deepseek-r1:latest"
  implementor_model: "qwen2.5-coder:14b"
  review_model:      "deepseek-r1:latest"
  tester_model:      "qwen2.5-coder:14b"
  # ...
```

Other knobs: `num_ctx` (128000), `max_repair_attempts`, `run_tests`,
`run_linters`, `auto_commit`, and `protected` paths the implementor may never
modify.

## Agents

| Agent | Model role | Responsibility |
|-------|-----------|----------------|
| PlannerAgent | `planner_model` | Read plan, extract & prioritise milestones, resolve dependencies |
| ResearchAgent | `research_model` | Fetch existing engineering practice for the milestone (web), digest into a "prior art" block. Off unless `research.enabled` |
| DebaterAgentA | `debater_model` | Propose an implementation strategy |
| DebaterAgentB | `debater_model` | Critique it and propose an improved one |
| JudgeAgent | `judge_model` | Choose / synthesise the best approach |
| ArchitectAgent | `architect_model` | Define files, modules, interfaces |
| ImplementorAgent | `implementor_model` | Write & repair code, file by file |
| ReviewerAgent | `review_model` | Detect bugs, anti-patterns, hallucinations; verify required interfaces exist |
| TestWriterAgent | `testwriter_model` | Write tests against the required interfaces, independent of the implementor |
| TesterAgent | `tester_model` | Run pytest / npm test, distil failures |
| LintAgent | `linter_model` | Run black / ruff / eslint with auto-fix |
| CommitAgent | `committer_model` | Generate commit messages, commit milestones |
| MemoryAgent | `memory_model` | Persist summaries, finalise/block milestones |
| ResumeAgent | `memory_model` | Restore interrupted sessions from checkpoints |

## Layout

```
agentic/
  config.py            # YAML config loader
  llm.py               # Ollama abstraction, reasoning-strip, JSON extraction
  agents/              # the twelve agents (+ base)
  graph/
    state.py           # PipelineState + AgentContext
    nodes.py           # agent -> LangGraph node wrappers
    edges.py           # conditional routing / repair loops
    workflow.py        # StateGraph wiring
  memory/
    database.py        # SQLite schema + helpers
    checkpoints.py     # state snapshots
    summaries.py       # rolling repo/milestone summaries
  tools/
    filesystem.py shell.py git.py tests.py lint.py
config/config.yaml
storage/memory.db      # created on first run
main.py
PROJECT_PLAN.md        # sample plan (replace with your own)
```

## Notes

- Works in **any** repository, git or not. Without git, commits are skipped.
- Test/lint tools that aren't installed are reported as skipped, never fatal.
- The implementor is sandboxed to the workdir and cannot touch `protected`
  paths (`.git`, `.venv`, the framework itself, the database).
