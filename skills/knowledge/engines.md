# What an engine's log and habits tell

## NullReferenceException
A script used a thing that is not there: destroyed, never assigned, or not loaded yet. The rest of that function did not run, so look for what stopped working right after: a button without effect, a counter that stands still, a box that does not close.

## MissingReferenceException
A script still talks to something that was destroyed, typical after a restart of the level or a scene change. Often shows on the second play, not on the first.

## IndexOutOfRange and KeyNotFound
A list was shorter than expected: the last level, an empty shop page, a save from an older version. Try the first and the last entry of every list.

## Shader not supported or not found
"Shader ... not supported on this GPU" or pink surfaces: works in the editor, not on this phone. The build left a variant out or the phone's graphics are weaker.

## OutOfMemory, memory warning, low memory
The system is about to close the game. Look for huge pictures, many levels loaded at once and music kept unpacked.

## ANR in, Input dispatching timed out
The main thread did not answer for five seconds on Android. Usual causes: loading files or the network on the main thread, an endless loop, a very large scene.

## SIGSEGV, SIGABRT, EXC_BAD_ACCESS
The game died in native code: a plugin, the graphics driver or damaged data. The names nearest the top that are not the system's own point to the cause.

## Coroutine couldn't be started because the game object is inactive
An animation or a wait was asked from something switched off. The visible effect is a box that never opens or closes, or a number that never counts up.

## DontDestroyOnLoad doubles
Music twice as loud, two of the same manager, buttons that act twice after going to the menu and back: something that lives across scenes was made again.

## Physics that depends on speed
Things that fall through the floor or walls when the phone is slow or the hero is fast; jumps that reach higher on fast phones. The movement was tied to the frame, not to time. Test at 30 and at 60 or 120 frames.

## Safe area in Unity
Controls placed at the edge of the canvas go under the notch unless Screen.safeArea is used. When a top bar is right on one phone and hidden on another, this is the cause.

## Canvas that does not scale
Buttons tiny on a tablet or huge on a small phone: the canvas scaler works with fixed pixels or matches the wrong side. Landscape games should mostly match the height.

## Text that shows boxes
TextMeshPro draws a box for letters that its font table lacks. The fix is a fallback font or adding those letters. Vietnamese, Chinese, Japanese, Korean and Thai are the usual cases.

## Input in the simulator and on the phone
A simulated iPhone runs with the speed of the computer and its own graphics driver: layout, logic, text and crashes are real, but frame rate, heat, memory limits, camera, vibration and payments are not. Never report speed from it as the phone's.

## Development build
A "Development Build" text in a corner, a debug menu or free coins in level 1 left from testing must not reach players.
