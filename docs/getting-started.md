# Getting started

Install ReproOwl as described in the [README](../README.md#installation) and start it with `./owl up`, then follow the
steps for what you want to test. The service listens on this Mac only.

## Connect a model

ReproOwl does not download or run a model. It talks to a server of yours that offers an OpenAI-compatible API.

Open **Cài đặt** (Settings), then **AI**, and enter the address, key and model name. Leave the model empty to use the
one the server offers. Start with 2 questions at a time and raise it if the server keeps up. ReproOwl then asks a few
test questions and sends a test picture. Testing builds needs a model that can read pictures.

The same from a terminal:

```sh
./owl ai http://192.168.1.20:8000 --slots 2
```

- The key is stored in `workspace/ai/key`, readable by your account only. `REPROOWL_AI_KEY` overrides it.
- An address outside your own network has to be allowed explicitly, because screenshots are sent to it.
- If the connection fails, check that the server listens on `0.0.0.0` and that its firewall allows the port.

## Test an iOS build

1. Install an iOS simulator in Xcode, under Settings, Components.
2. Open **Thêm game** (Add game). Archives made on this Mac are listed, or choose an `.ipa`, `.xcarchive` or `.app`.
3. Start a test on the **Test** page.

ReproOwl copies the build, so the original stays as it is. It creates simulators of its own, shuts them down after each
test, and leaves yours alone. A newer build of the same game joins that game automatically.

A simulator says nothing about the speed or heat of a real phone, so those are not reported.

## Test an Android build

Without a phone, install the emulator once. It needs the Android module of a Unity Editor or an Android SDK on the Mac,
and asks you to accept Google's SDK licence:

```sh
./owl android
```

It loads 2 GB and takes about 7 GB inside `workspace/tools`. ReproOwl starts this phone for a test without a window and
turns it off afterwards. It does not touch the emulators of Android Studio.

With a phone, turn on USB debugging in its developer options, connect the cable and accept the question on its screen.
A connected phone is used before the emulator.

Then add an `.apk` on **Thêm game** and start a test. An `.aab` cannot be installed on a phone directly, so build an
`.apk` for testing. On Apple silicon the emulator runs ARM64 builds only.

## Test in the Unity Editor

The project needs Unity 6 and Active Input Handling set to `Input System Package` or `Both`.

```sh
./owl setup /path/to/MyGame
```

This adds one line to `Packages/manifest.json`. Switch to Unity so that it loads the package, then open the test window
from the **ReproOwl** menu. A green dot means it is connected. The line points to a folder on your Mac, so do not
commit it. Remove it with `./owl setup --remove /path/to/MyGame`.

During a test Unity enters Play mode by itself. Save files and PlayerPrefs are put aside first and restored afterwards.

## Connect Claude Code

```sh
./owl setup --claude /path/to/MyGame
```

This adds the `reproowl` server to the project's `.mcp.json`. Reopen Claude Code in that project and approve the server.
Claude can then list problems, open their screenshots and steps, and report a fix. ReproOwl replays the problem and says
whether it is gone.

What Claude may see is set for each game in `workspace/games/<game>/profile.yaml`:

```yaml
mcp:
  report_sharing: full # full, summary or off
  share_media: true
```

## Let Claude Code fix a problem

This needs [Claude Code](https://claude.com/claude-code) installed and signed in on the same Mac. It uses your own
Claude account.

1. Open a problem and press **Giao Claude sửa**. Several can be chosen at once. For a game that came as a finished
   build, ReproOwl asks once where its code is.
2. Claude Code looks for the cause. It changes the code, disagrees, or says what it needs from you.
3. After a change, ReproOwl replays the same steps. In the Unity Editor this starts by itself. For a build, add the
   new build and every problem that waits for it is replayed.
4. If the problem is still there, it goes back to Claude Code, for at most three rounds.

When Claude Code disagrees, nothing is changed. Read its reason and either accept it or have the problem fixed anyway.

Claude Code can read and edit files in the game's folder only. It cannot run commands or change scene files, and one
round is limited to 15 minutes and 5 USD. The changes are shown on the problem's page and can be taken back there.
Nothing is committed to Git.

## Commands

```sh
./owl up | down | status | issues
./owl test my-game --wish "try the shop" --minutes 8
./owl test my-game --models        # inspect the 3D models of a Unity project
./owl game build my-game           # build a separate QA copy of a Unity project
```

## Private data

Games, builds, screenshots, the database and the AI key are kept in `workspace/`, which Git ignores. Set
`REPROOWL_HOME` to keep them somewhere else.
