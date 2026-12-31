# Architecture

```mermaid
flowchart LR
    UI[Desktop UI] -->|HTTP| Runner
    Claude[Claude Code] -->|MCP| MCP[MCP server] -->|HTTP| Runner
    Runner -->|questions and screenshots| Model[Vision model]
    Runner <-->|WebSocket| Unity[Unity package]
    Runner -->|touch and video| Simulator[iOS simulator]
```

Everything runs on one Mac except the vision model. The runner accepts connections from this Mac only.

## Runner

`services/runner/reproowl` holds the main logic.

| Package | Purpose |
| --- | --- |
| `core` | Database, game profiles, problems, facts, rules and reports |
| `brain` | Questions to the model, playbooks for each genre and the knowledge it can look up |
| `play` | Playing a game, watching for faults, and replaying problems |
| `targets` | Unity Editor, builds, simulators and phones |
| `scheduler` | Queue of runs, and optional tests after code changes |
| `server` | HTTP API, project setup and the link to Claude Code |

## How a test runs

1. The scheduler takes a run from the queue and opens the game in the Editor or in a simulator.
2. The model works out what kind of game it is and chooses what to try from `skills/genres`.
3. The player looks at the screen, acts, and compares the state before and after.
4. Checks run alongside: layout, crashes, logs, flashes between frames, and values that make no sense.
5. Each new problem is replayed. Steps that are not needed are removed and a clip is recorded.

An answer from the model is a suggestion. What can be measured is measured, and anything that rests only on the model's
opinion is marked as suspected.

## Unity package

`packages/com.reproowl.unity` connects the Editor or a QA build to the runner. It sends the state of the game and
performs the input it is asked for. The messages are described in `contracts/v1/protocol.schema.json`. A game can add
its own facts by implementing `GameAdapter`, which is optional.

## Adding a model provider

Create `services/runner/reproowl/brain/providers/<name>.py` with a class `Provider`, using
[local.py](../services/runner/reproowl/brain/providers/local.py) as the example. Then set `ai.provider: <name>` in the
game's profile.
