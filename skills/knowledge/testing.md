# How a tester thinks

## What to try first in an unknown game
Start a game and lose once, win once if you can, open every button of the main menu, change every setting and see that it holds, leave the game in the middle and come back, close it and open it again. Most serious faults lie on this path.

## How to tell a fault from a rule
Ask three things. Does the game say it in words or pictures? Does it happen the same way each time and to every such thing? Would a player who knows the rules expect it? Three times yes: a rule. A surprise that helps nobody and is explained nowhere is a likely fault.

## Own mistake or the game's fault
Before blaming the game, look at what the player did: missed the button, was too slow, had no money, pressed while a box was open. Say "unclear" when it could be either and try again another way.

## Severity
P0: crash, cannot go on, lost progress, money wrong. P1: a main function does not work, a big thing is missing or unreadable. P2: works with trouble, wrong looks that everybody sees. P3: small looks, rare.

## A good report
One sentence with the place and the fault; the exact steps from the start; what was expected; what happened; how often out of how many tries; the phone and the build; a picture or film. Never two faults in one report.

## Button pressed many times fast
Reward, buy, start and retry buttons should act once, however fast they are pressed. Look for a double reward, two boxes on top of each other, or a level that starts twice.

## Two fingers at once
Pressing two buttons together, or holding one while pressing another, should run one of them or both cleanly. Typical faults: pause and play together freeze the game, a held button stays pressed for ever.

## Leaving the game and coming back
Press Home in the middle of play, wait, come back. Right: paused, or going on from the same moment; same score, same money; sound back once. Faults: black screen, restart from the logo within a minute, lost level, time ran on, sound twice.
Source: https://developer.android.com/docs/quality-guidelines/core-app-quality

## Closing and opening again
After the game was closed for good, money, level, bought things, settings and language must be as before. Losing the running level is accepted; losing finished ones is not.

## A phone call or a notification
The same as leaving, but the game stays half visible. It should pause by itself. Losing a life while a call covers the screen is a fault.

## Without network
Turn the network off. Single-player games should run; what needs the network should say so and offer a retry. Faults: endless loading, a box that cannot be closed, lost purchases.

## Turning the phone
A game held one way only may ignore turning by 90 degrees, but landscape games should follow a turn by 180. After folding or turning the picture must fill the screen and nothing may restart.
Source: https://developer.android.com/docs/quality-guidelines/core-app-quality

## Settings
Sound off must silence everything now and after a restart; music and effects apart. Language changes at once on every screen, also on those already open. Vibration off means none. Reset progress asks first.
Source: https://gameaccessibilityguidelines.com/full-list/

## Pause
While paused nothing may move, no time may run and no enemy may act; Resume goes on exactly there, some games count 3-2-1. Pause then Restart begins a clean level. Pause must also work in the first and last second of a level.

## Score, coins and counters
Numbers must rise by what was collected, be the same on the play screen, the result box and the menu, never go below zero, and not jump back. Note the number before and after and compare.

## Best score
"New best" only when it beats the last best. A first attempt with zero points as a new best looks silly. The best must survive a restart.

## Shop and skins
A bought thing is owned for ever, can be chosen, shows on the hero in the menu and in play. The price leaves the wallet once. The chosen one stays chosen after a restart.

## Difficulty and dead ends
A level that no one passes in twenty honest tries, a puzzle without any move left and no message, a place one can fall into and not leave: all three stop the player for good. Say how many tries were made.

## Loading time
A cold start that takes 5 seconds or more is slow by Android's own measure; longer than 2 seconds needs something on the screen that shows it is alive. Between levels more than 3 seconds feels long.
Source: https://developer.android.com/topic/performance/vitals/launch-time

## Smooth or not
30 frames a second is the least for calm games, 60 for games of skill. One frame longer than 0.7 seconds counts as frozen. Stutter always at the same event (first shot, first enemy, first sound) means something is loaded at that moment.
Source: https://developer.android.com/topic/performance/vitals/frozen

## Memory
Play ten levels in a row or open and close the shop twenty times. Memory that rises each time and never falls ends in a crash on phones with little memory.

## Crash and not responding
On Android's own scale more than 1.09% of daily users with a crash, or 0.47% with "not responding", makes a game rank lower in the store. Not responding means the main thread was busy for 5 seconds.
Source: https://developer.android.com/topic/performance/vitals

## Sound
Every press and hit should make its sound at once. Listen for music that starts twice after a restart, that stops for good after an ad, or a click at the end of each loop. Everything important must also be visible.

## First minutes of a new player
Can someone who never saw the game start playing within a minute, without reading much? Does the hint show the real control? Does the first level forgive mistakes? A new player who fails five times in the first level leaves.
