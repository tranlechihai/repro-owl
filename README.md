<p align="center">
  <img src="apps/desktop/public/owl.svg" width="88" alt="ReproOwl logo">
</p>

<h1 align="center">ReproOwl</h1>

<p align="center">AI playtester for mobile and Unity games.</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue" alt="MIT license"></a>
  <img src="https://img.shields.io/badge/platform-macOS-lightgrey" alt="macOS">
  <img src="https://img.shields.io/badge/unity-6-black" alt="Unity 6">
  <img src="https://img.shields.io/badge/python-3.12%2B-3776ab" alt="Python 3.12+">
</p>

ReproOwl plays a game by looking at the screen and touching it, reports what is broken, and works out the steps to
make each problem happen again. It can test a finished iOS or Android build on a simulated phone, or a project that
is open in the Unity Editor. No test scripts are needed.

<p align="center">
  <img src="docs/images/problems.png" alt="The problem list of a Unity game. A button is marked as too small for a finger, with its measured size and the steps to get there.">
</p>

<p align="center"><sub>A button that is too small for a finger, measured in HackLab, a Unity game in development.</sub></p>

## Features

- Chooses what to try from the kind of game, or from a request in plain words
- Finds logic errors, crashes, cut-off or covered UI, short visual flashes and lost progress
- Checks layouts on phone and tablet screens
- Inspects 3D models, frame time and memory allocations in Unity projects
- Replays each new problem, removes the steps that are not needed and records a clip
- Keeps measured problems apart from those the AI only suspects
- Hands a problem to Claude Code, which fixes it or argues against it, then replays the same steps to check
- Works with a vision model on your own server

## Requirements

- macOS on Apple silicon
- [uv](https://docs.astral.sh/uv/) and Node.js 22 or later
- A vision model behind an OpenAI-compatible API, such as vLLM, SGLang, LM Studio or Ollama
- Xcode with an iOS simulator, to test iOS builds
- The Android module of a Unity Editor or an Android SDK, to test Android builds
- Unity 6 with the Input System package, to test in the Editor

## Installation

```sh
git clone https://github.com/tranlechihai/repro-owl.git
cd repro-owl

(cd services/runner && uv sync)
(cd apps/desktop && npm install && npm run build)

./owl up
```

Open <http://127.0.0.1:47800>. To use it as a Mac app instead, run `apps/mac/build.sh` and open `ReproOwl.app`.

The interface is in Vietnamese for now.

## Usage

Connect your model once. The key is asked for and is not shown:

```sh
./owl ai http://192.168.1.20:8000
```

**Test a build.** Add an `.apk`, `.ipa`, `.xcarchive` or `.app` on the Game page, then start a test. An iOS build has to
be a Development or Ad Hoc build, because App Store builds are encrypted. For Android without a phone, install the
emulator once with `./owl android`.

**Test in the Unity Editor.** Add the package to your project, then start a test from the app or from the ReproOwl
window in Unity:

```sh
./owl setup /path/to/MyGame            # add --claude to connect Claude Code too
./owl test my-game --wish "try the shop" --minutes 8
```

**Fix a problem.** Press **Giao Claude sửa** (Give to Claude) on a problem. Claude Code changes the code, or says why it
should stay as it is. ReproOwl then replays the problem and sends it back if it is still there, up to three times.

See [Getting started](docs/getting-started.md) for the full setup.

## Project structure

```text
apps/
  desktop/      Web interface (React)
  mac/          Mac app around the web interface
  phone/        Touch input and frame capture for the iOS simulator
contracts/      Message format between the game and the runner
docs/           Documentation
examples/       Sample game with planted faults
packages/       Unity package
services/
  runner/       Test queue, AI player, checks and local API (Python)
  mcp/          MCP server for Claude Code
skills/         What to test for each genre, and background knowledge for the AI
```

[Architecture](docs/architecture.md) explains how the parts work together.

## Status

ReproOwl is in early development.

| Target                         | State                                   |
| ------------------------------ | --------------------------------------- |
| iOS builds in the simulator    | Working                                 |
| Unity Editor                   | Working                                 |
| Android builds in the emulator | Working                                 |
| Physical Android phone         | Implemented, not yet tested on a device |
| Physical iPhone                | Not supported                           |

The AI misses some problems and sometimes reports things that are intended. Treat suspected problems as notes to
review.

## Development

```sh
cd services/runner
uv run pytest -n 6
uvx ruff check . && uvx ruff format --check .
```

Commits follow [Conventional Commits](https://www.conventionalcommits.org/).

## License

[MIT](LICENSE)
