"""
The AI at the controls. It picks from what a player could really do now, the runner does it with a real press and looks at what changed.
Getting there is judged by facts, never by the AI saying so. Not getting there is BLOCKED: it says nothing about the game.
"""

import asyncio
import json
import re
import time
from collections import Counter

from PIL import Image

from reproowl.brain.ai import Unready
from reproowl.brain.mind import _alike
from reproowl.core.facts import judge, said_so
from reproowl.play.player import PlayerLost, Refused


class Stuck(Exception):
    """The bot could not do or reach something. Says nothing about the game."""


ADVISE_AFTER = (14, 34)  # moves without getting there before the thorough model has a look
TURNS = 12  # a dial nobody reports the value of may be turned so often
TICK = re.compile("[✓✔☑✅]")
LIVE = " (The goal text comes from the game's documents and may be behind. The task line the game itself shows on the screen now is what counts: when it names something else, that part of the goal is done, so do what the task line says.)"
AGAIN = 3  # other moves in between before a button that led nowhere new is offered again in the same state
WHERE = 10  # moves between two looks at which stretch of a long game this is
LAPS = 2  # the same way round so many times, and it is time to think
AFOOT = ("walk", "roam", "toward", "use")  # moves that need the player's legs
GONE = object()


WAIT = "wait 2 seconds and watch"
STEER = re.compile(
    r"(?i)joy.?stick|\bstick\b|d.?pad|(move|look|touch|camera).?(pad|stick|surface|area|zone)"
)  # as in OwlMoves.cs: drawn on the screen to steer with, never to be tapped
EYEING = re.compile(r"(?i)look|camera|touch")
BLIND = ("wait", "key ", "swipe ", "tap middle", "point")  # tried in the hope that something happens
WAYS = {"left": (-1, 0), "right": (1, 0), "up": (0, -1), "down": (0, 1)}


class Pilot:
    """The half of a Play that thinks. Uses the other half's eyes (`_facts`, `_ui`, `_place`) and hands (`_do`)."""

    def _names(self) -> dict:
        """Every fact seen in this attempt with its last value; a draft case may only speak of these."""
        self.vocabulary.update({k: v for k, v in self._facts().items() if v is not None})
        return self.vocabulary

    def _glimpse(self) -> str | None:
        """The live picture, when it is fresh. Costs the game nothing."""
        picture = self.folder / "live.jpg"
        return str(picture) if picture.exists() and time.time() - picture.stat().st_mtime < 4 else None

    async def _play(self, n, body):
        entry = {
            "goal": body.get("goal") or "",
            "until": body.get("until") or [],
            "reached": False,
            "said": False,
            "moves": 0,
            "places": 0,
        }
        self.played.append(entry)
        try:
            await self._steer(n, body, entry)
        finally:
            self.trek = [
                *getattr(self, "trek", []),
                *("(earlier) " + x.split(". ", 1)[-1] for x in getattr(self, "log_now", [])),
            ][-60:]
            if self.frozen and not self.session.lost:
                await self._flow()
        return entry

    async def _steer(self, n, body, entry):
        if self.mind is None or self.mind.provider is None:
            raise Stuck("bước này cần AI, nhưng AI đang tắt hoặc chưa có model")
        goal, until, learning = body.get("goal") or "", body.get("until") or [], bool(body.get("learn"))
        end, most = self.clock.now() + body.get("seconds", 180), body.get("moves", 80)
        history, screens, seen, dull, odd, pictures = [], {}, Counter(), Counter(), [], []
        self.log_now = history
        reached = said = False
        asking, asked_at, task_line = None, 0, None  # where in the whole game this is, asked beside the play
        past = (
            getattr(self, "trek", []) if body.get("ahead") else []
        )  # one stretch after the other is still one game: what was done before counts
        aim = goal + (LIVE if body.get("ahead") else "")
        trail, tried, been = [], {}, Counter()  # tried: exact state -> action -> the state it led to
        ways, drawn, turned = {}, Counter(), 0  # move -> its words; how often it changed only the picture
        loops, left_by, circled = (
            Counter(),
            {},
            Counter(),
        )  # loops: short rounds (pause, resume); left_by: place -> the move that last led away from it; circled: how often that move ended back there
        barred = {}  # place -> until when nobody can walk there, and how often that was the answer: a box is open, or the game holds the player
        at_move, rooted = (
            {},
            Counter(),
        )  # at_move: (state, action) -> when it was last done there; rooted: walks in a row that led nowhere, per room
        undoes, last = (
            {},
            None,
        )  # undoes: action -> the ones seen to take it back; last: (state, action) before this one
        failed, last_act, self.path = 0, time.monotonic(), []
        advice, advised, rounds, line = (
            "",
            0,
            LAPS,
            [],
        )  # rounds: how often the same way round it takes before it is thought over; line: what the AI already wants to do after this move
        while self.clock.now() < end and len(history) < most:
            if await self._heed(n):
                self.log_now, last, last_act = history, None, time.monotonic()
                if getattr(self, "told_presses", 0):
                    history.append(
                        f"{len(history) + 1}. (the developer took the controls and made {self.told_presses} moves, then handed back)"
                    )
                    self.told_presses = 0
                continue
            facts = dict(self._names() and self._facts())
            self.ticks = next(
                (v for v in facts.values() if isinstance(v, str) and len(TICK.findall(v)) > 1),
                getattr(self, "ticks", ""),
            )
            if (
                until
                and judge(until, facts, self.mine)[0] is True
                or body.get("place")
                and self._place() == body["place"]
            ):
                reached = True
                break
            if body.get(
                "ahead"
            ):  # a journey: the game may have gone past this stretch while the tester still looks for its end
                if asking is not None and asking.done():
                    entry["passed"], entry["because"] = asking.result()
                    asking = None
                    if entry["passed"]:
                        said = True
                        break
                if (
                    asking is None
                    and history
                    and len(history) - asked_at >= ((2 if past else 4) if self._scene() != task_line else WHERE)
                ):
                    asked_at, task_line = len(history), self._scene()
                    asking = asyncio.create_task(
                        self._where(
                            body["ahead"],
                            [*past, *history],
                            {
                                **(
                                    {"the game's own list of tasks, when last seen": self.ticks}
                                    if getattr(self, "ticks", "")
                                    else {}
                                ),
                                **facts,
                            },
                        )
                    )
            if until and not learning and advised < len(ADVISE_AFTER) and len(history) >= ADVISE_AFTER[advised]:
                advised, asked = advised + 1, time.monotonic()
                await self._still()
                advice = await self._advice(aim, until, facts, history) or advice
                rounds = max(rounds, max(circled.values(), default=0) + 1)
                end += time.monotonic() - asked  # thinking it over is not playing time
                last_act += time.monotonic() - asked
            elif (
                circled and (worst := circled.most_common(1)[0])[1] >= rounds and advised < 6
            ):  # a person who lost three times the same way tries another
                advised, rounds, asked = advised + 1, rounds + LAPS, time.monotonic()
                await self._still()
                advice = (
                    await self._advice(
                        aim,
                        until,
                        facts,
                        [*past[-8:], *history],
                        f"{ways.get(worst[0][1], worst[0][1])}: done {worst[1]} times, and each time the tester was thrown back to the same place",
                    )
                    or advice
                )
                line.clear()
                end, last_act = end + time.monotonic() - asked, last_act + time.monotonic() - asked
            here = self._place()
            if here not in screens:
                asked = time.monotonic()
                await self._arrived(n, here)
                end += (time.monotonic() - asked) * 0.7  # looking around is part of the work, but playing comes first
                last_act += time.monotonic() - asked
                here = self._place()
            asked = time.monotonic()
            await self._gaze()
            end, last_act = end + (time.monotonic() - asked) * 0.7, last_act + time.monotonic() - asked
            moves = self._legal(
                body.get("avoid") or [],
                here not in screens or bool(history) and history[-1].endswith("nothing changed"),
            )
            seen[here] += 1
            ways.update({k: m[2] for k, m in moves.items()})
            room = self._room()
            spot = lambda k: (
                room,
                k,
                self.pushes if k.startswith("push ") else turned,
            )  # a wall a step back is no wall here, and a dial turned on is another lock
            moves = {
                k: v
                for k, v in moves.items()
                if dull[spot(k)] < 2 and not (v[0] in AFOOT and barred.get(room, (0,))[0] > self.clock.now())
            }
            fewer = {k: v for k, v in moves.items() if loops[spot(k)] < 2}
            # A round trip is dropped for something better, never for nothing: "Try again" may be the only way out of here.
            if any(not k.startswith(BLIND) for k in fewer):
                moves = fewer
            # Waiting is a move too, until it has twice changed nothing here.
            names = [*(["wait"] if dull[spot("wait")] < 2 or not moves else []), *moves]
            # A look costs a second or two, so only where words may not be enough: a new place, or when the last move did nothing.
            exact = self._exact(self._legal(body.get("avoid") or []))
            been[exact] += 1
            before_here = tried.setdefault(exact, {})
            if been[exact] > 1:  # back where it was: what is new here comes before what only led to places already seen
                fresh = [
                    k
                    for k in names
                    if k != "wait"
                    and (
                        k not in before_here
                        or been[before_here[k]] == 0
                        or len(history) - at_move.get((exact, k), 0) > AGAIN
                        and dull[spot(k)] == 0
                    )
                ]  # a code typed anew looks just like the last one: after a few other moves the same button is worth another press
                names = (
                    [k for k in names if k == "wait" and k not in before_here or k in fresh]
                    if any(not k.startswith(BLIND) for k in fresh)
                    else names
                )  # never a dozen keys in the dark before the button that works
            onward = [k for k in names if last and k not in undoes.get(last[1], ())]
            if any(not k.startswith(BLIND) for k in onward):
                names = onward  # straight after a step, the step back is not worth a turn
            stuck = bool(history) and history[-1].endswith("nothing changed")
            if stuck:
                line.clear()
            picture = (
                self._glimpse()
                if body.get("eyes", True)
                and (
                    seen[here] == 1
                    or stuck
                    or bool(history)
                    and "the picture did" in history[-1]
                    or any(how == "steer" for how, _, _ in moves.values())
                )
                else None
            )  # whoever walks has to see where
            if here not in screens:
                screens[here] = self._label()
                if picture and len(pictures) < 3:
                    shot = await self._photo(f"{n:02d}-seen-{len(pictures) + 1}")
                    pictures += [str(self.folder / shot)] if shot else []
            await self._still()
            began, idle = time.monotonic(), self._thumb()
            try:
                ahead = line.pop(0) if line else None
                shown = said_so(facts)
                told = lambda k: (
                    (
                        f"  (done {circled[spot(k)]} times, each time you ended up back here)"
                        if circled[spot(k)] > 1
                        else "  (done before: it ended with you back here)"
                        if circled[spot(k)] and k.startswith(BLIND)
                        else ""
                    )
                    or ("" if been[exact] < 2 or k in before_here else "  (not tried in this state)")
                )
                wish = (
                    {"why": ahead[1], "pick": names.index(ahead[0]), "done": False, "odd": "", "then": []}
                    if ahead and ahead[0] in names
                    else await self.mind.move(
                        self.profile,
                        aim,
                        until,
                        shown,
                        [(WAIT if k == "wait" else moves[k][2]) + told(k) for k in names],
                        [*past[-8:], *history],
                        picture,
                        learning,
                        seen[here],
                        advice,
                        self.hints,
                    )
                )
                failed = 0
            except (PlayerLost, asyncio.CancelledError):
                raise
            except Unready as e:
                raise Stuck(str(e))
            except Exception as e:  # a bad or late answer costs a turn, not the case
                failed += 1
                self.session.note("think", error=f"{type(e).__name__}: {e}"[:200])
                if failed >= 3:
                    raise Stuck(f"AI không trả lời được 3 lần liền ({e})")
                continue
            self.session.check()
            if self.clock.held or self.orders:
                continue  # a word from the person outranks the move just chosen
            self._noticed(facts, time.monotonic() - began)
            if wish["done"] and not until and not learning and len(history) > 0:
                said = True
                self._think(wish, "dừng, AI cho là đã xong", "", began)
                break
            if (
                until and judge(until, self._facts(), self.mine)[0] is True
            ):  # the game went on while the AI was thinking
                reached = True
                break
            name = names[wish["pick"]]
            if wish.get("then"):
                line = [
                    (names[i], wish["why"])
                    for i in wish["then"]
                    if 0 <= i < len(names) and names[i] not in ("drag a piece", "point", "go there")
                ][:3]
            if name != "wait" and name not in self._legal(body.get("avoid") or [], True):
                history.append(f"{len(history) + 1}. {moves[name][2]} -> gone before it could be pressed")
                continue
            gap, took = began - last_act, time.monotonic() - began
            before, stood = dict(self._facts()), self._scene()
            if name == "wait":
                before = facts  # waiting began when the thinking did
                await self._flow()
                await self._settle(2.0)
                doing = WAIT
            else:
                how, target, doing = moves[name]
                left = False
                if how in (
                    "drag",
                    "point",
                    "toward",
                ):  # which piece, which spot: one more question, asked only when this kind of move was wanted
                    try:
                        how, target, doing = await self._aim(how, goal, wish["why"], facts)
                    except (PlayerLost, asyncio.CancelledError):
                        raise
                    except Exception as e:
                        history.append(f"{len(history) + 1}. {doing} -> could not say where: {str(e)[:80]}")
                        dull[spot(name)] += 1
                        continue
                self._keep(how, target, min(8.0, gap + took))
                still = self._thumb()
                try:
                    await self._do(how, target)
                except Refused as e:
                    history.append(f"{len(history) + 1}. {doing} -> refused: {e}")
                    line.clear()
                    if how in AFOOT and str(e) == "cannot_steer":
                        times = barred.get(room, (0, 0))[1] + 1
                        barred[room] = self.clock.now() + min(60, 5 * 2**times), times
                    elif not (str(e) == "no_map" and await self._map_again()):
                        dull[spot(name)] += 1
                    continue
                except PlayerLost:
                    if not await self._left(how, target):
                        raise
                    left = True
                if not left:
                    try:
                        await self._settle(1.0)
                    except PlayerLost:
                        if not await self._left(how, target):
                            raise
                        left = True
            last_act = time.monotonic()
            effect = self._effect(before, stood)
            if name != "wait" and left:
                effect = "the game closed because this key leaves it; it was opened again"
            if (
                effect == "nothing changed"
                and name.startswith(("press ", "tap "))
                and drawn[room, name] < TURNS
                and (where := _redrawn(idle, still, self._thumb()))
            ):
                drawn[room, name] += 1
                self.pushes, turned = self.pushes + 1, turned + 1
                effect = f"no value changed, but the picture did, {where}"
            # Doing nothing twice in the same place is enough; the AI gets to choose among the rest.
            if effect == "nothing changed":
                dull[spot(name)] += 1
            # There and back again (pause, resume) is also nothing: after two rounds the way out of here has to be another one.
            trail.append(spot(name))
            there = self._room()
            if len(trail) > 1 and trail[-2][0] != room and there == trail[-2][0]:
                loops[trail[-2]] += 1
            if there != room:
                left_by[room] = spot(name)
                line = [
                    x for x in line if x[0] != "wait"
                ]  # planned for the place it was in; somewhere new may not give it the time
                if there in left_by:
                    circled[left_by[there]] += 1
                    self.rushed += (
                        2 if left_by[there][1] == "wait" else 1
                    )  # thrown back while it stood and thought: from now on the game waits for it
            if name != "wait" and moves[name][0] in AFOOT:
                rooted[room] = rooted[room] + 1 if effect == "nothing changed" else 0
                if rooted[room] > 1:  # a box is open, or the game holds the player: other things first
                    barred[room], rooted[room] = (self.clock.now() + 25, barred.get(room, (0, 0))[1]), 0
            at_move[exact, name] = len(history) + 1
            now = before_here[name] = self._exact(self._legal(body.get("avoid") or []))
            if last and now == last[0] and now != exact and "wait" not in (name, last[1]):
                undoes.setdefault(last[1], set()).add(name)
                undoes.setdefault(name, set()).add(last[1])
            if now != exact:  # what changed nothing does not make the way back any newer
                last = (exact, name)
            history.append(
                f"{len(history) + 1}. {doing} -> {effect}"
                + (" (back in a state you had already seen)" if been[now] and now != exact else "")
            )
            entry |= {"moves": len(history), "places": len(screens)}  # kept as it goes: the case may run out of time
            self._think(wish, doing, effect, began, took)
            self._moved()
            await self._alive(n, name, moves)
            if self.store is not None and name != "wait":
                self._remember_route(here, name, self._place(), screens[here])
            if len(wish["odd"]) > 8 and len(odd) < 4 and not any(_alike(wish["odd"], o[0]) for o in odd):
                shot = await self._photo(f"{n:02d}-odd-{len(odd) + 1}")
                odd.append((wish["odd"], shot, bool(picture)))
                if body.get("quiet"):
                    self.oddities.append(
                        {
                            "text": wish["odd"],
                            "shot": shot,
                            "log": history[-12:],
                            "facts": dict(self._facts()),
                            "place": self._place(),
                            "label": self._label(),
                            "path": list(self.whole),
                        }
                    )
        if asking is not None:
            passed, because = await asking
            if passed:
                entry["passed"], entry["because"], said = passed, because, True
        reached = reached or bool(until) and judge(until, self._facts(), self.mine)[0] is True
        shot = await self._photo(f"{n:02d}-play-end")
        self.mine["play"] = {"moves": len(history), "places": len(screens), "reached": reached}
        entry |= {"reached": reached, "said": said, "moves": len(history), "places": len(screens)}
        if not body.get("quiet"):
            await self._doubts(n, odd)
        if learning:
            await self._learn(
                n, history, list(screens.values()), pictures or ([str(self.folder / shot)] if shot else [])
            )
            if not body.get("quiet"):
                self._record(
                    n,
                    "SYS-R05",
                    True,
                    {"seconds": body.get("seconds", 180)},
                    {"moves": len(history), "states": len(screens)},
                    shot,
                )
            return
        await self._reflect(goal, reached or said, history)
        alone = self.case.group == "ai" and not body.get("quiet")
        if reached:
            if alone:
                self._record(n, "SYS-R08", True, {"all": until}, judge(until, self._facts(), self.mine)[1], shot)
        elif said:
            if alone:  # inside a written case the checks that follow decide
                self._record(
                    n,
                    "SYS-R09",
                    False,
                    {"mục tiêu": goal},
                    {"AI nói": self.thoughts[-1]["why"] if self.thoughts else ""},
                    shot,
                )
        else:
            why = "hết giờ" if self.clock.now() >= end else f"hết {most} lượt"
            raise Stuck(
                f"AI chơi {len(history)} lượt nhưng chưa tới mục tiêu ({why})"
                + (f": {'; '.join(until)}" if until else "")
            )

    async def _where(self, ahead, history, facts) -> tuple[int, str]:
        """An answer that does not come leaves the tester where it is: nothing is counted as passed for lack of an answer."""
        try:
            passed, because = await self.mind.whereabouts(self.profile, ahead, history, facts, self._glimpse())
        except Exception as e:
            self.session.note("think", error=f"{type(e).__name__}: {e}"[:200])
            return 0, ""
        self.session.note("where", passed=passed, of=len(ahead), because=because)
        return passed, because

    async def _advice(self, goal, until, facts, history, loop="") -> str:
        """The quick model plays, the thorough one reads the log now and then and says what to do differently."""
        self.on_step(f"{self.case.id} · AI đang xem lại cách chơi")
        try:
            text = await self.mind.advise(
                self.profile,
                goal,
                until,
                facts,
                [m[2] for m in self._legal([]).values()],
                history,
                self._glimpse(),
                loop,
            )
        except (PlayerLost, asyncio.CancelledError):
            raise
        except Exception as e:
            self.session.note("think", error=f"{type(e).__name__}: {e}"[:200])
            return ""
        self._think({"why": text, "odd": ""}, "xem lại cách chơi", "", 0)
        return text

    async def _look(self, n, body):
        """One picture, looked at for what a player would notice. Only ever raises a question."""
        if self.mind is None or self.mind.provider is None:
            raise Stuck("bước này cần AI, nhưng AI đang tắt hoặc chưa có model")
        shot = await self._photo(f"{n:02d}-look")
        if not shot:
            raise Stuck("không chụp được ảnh")
        try:
            problems = await self.mind.inspect(str(self.folder / shot), body.get("for") or "")
        except Exception as e:
            self.session.note("think", error=str(e)[:200])
            return
        self.looks += 1
        if problems:
            self._record(
                n, "SYS-R07", False, {"nhìn thấy": "không có gì lạ"}, {p["where"]: p["what"] for p in problems}, shot
            )

    async def _doubts(self, n, odd):
        """What seemed odd in passing gets one careful look at the picture before anyone is bothered with it."""
        for text, shot, _ in odd:
            if not shot:
                continue
            try:
                problems = await self.mind.inspect(
                    str(self.folder / shot),
                    f'While playing, a tester noted: "{text}". Is that, or anything else, visibly wrong in this picture? If the picture does not show it, leave the list empty.',
                )
            except Exception:
                continue
            if problems:
                self._record(
                    n,
                    "SYS-R07",
                    False,
                    {"nhìn thấy": "không có gì lạ"},
                    {p["where"]: p["what"] for p in problems},
                    shot,
                )

    async def _learn(self, n, history, screens, pictures):
        self.on_step(f"{self.case.id} · AI đang ghi lại điều đã học")
        try:
            await self.mind.digest(
                self.profile, history, screens, pictures, {k: v for k, v in list(self.vocabulary.items())[:80]}
            )
            self.on_step(f"{self.case.id} · AI đang viết ca kiểm tra đề xuất")
            self.drafted = await self.mind.write_cases(self.profile, "", "", self.vocabulary)
            await self.mind.reflect(self.profile, "get to know the game", True, history)
        except (PlayerLost, asyncio.CancelledError):
            raise
        except Exception as e:  # what was learned is a bonus; the play itself still counts
            self.session.note("think", error=f"{type(e).__name__}: {e}"[:200])

    async def _reflect(self, goal, reached, history):
        try:
            await self.mind.reflect(self.profile, goal, reached, history)
        except (PlayerLost, asyncio.CancelledError):
            raise
        except Exception as e:
            self.session.note("think", error=f"{type(e).__name__}: {e}"[:200])

    async def _aim(self, how, goal, why, facts):
        """The second half of a move that needs a place: a piece and its way, or a spot in the picture."""
        if how in ("point", "toward"):
            picture = self._glimpse()
            if not picture:
                raise ValueError("chưa có ảnh mới của game")
            at = await self.mind.point(picture, goal, why)
            if how == "toward":
                return "toward", {"xy": at["xy"]}, f"walk to {at['what']}"
            return "at", {"xy": at["xy"]}, f"touch {at['what']} at {at['xy'][0]:.2f}, {at['xy'][1]:.2f}"
        pieces = self._pieces()
        a = await self.mind.drag(
            self.profile,
            goal,
            facts,
            [
                f"{p['id']}"
                + (f" ({p['title']})" if p.get("title") else "")
                + f" at {p['xy'][0]:.2f}, {p['xy'][1]:.2f}"
                for p in pieces
            ],
            self._glimpse(),
        )
        piece = pieces[a["piece"]]
        return self._dragged(piece, a["way"] if a["onto"] < 0 else pieces[a["onto"]])

    def _sticks(self) -> list:
        return [
            o
            for o in self.session.state.get("objects", [])
            if o.get("in_view") and o.get("xy") and STEER.search(o["id"])
        ]

    async def _push(self, target):
        """A stick is held over, not tapped. A game that tells nobody where its player stands is judged by the picture: it moves or it does not."""
        before = self._thumb()
        await self.session.act("drag", 6, xy=target["xy"], to=target["to"], ms=target["ms"])
        await self._settle(0.5)  # the live picture is up to half a second behind
        now = self._thumb()
        if before and now and sum(abs(a - b) for a, b in zip(before, now)) / len(now) > 4:
            self.walked_on = "the view turned" if target["turns"] else "the player walked, the view moved"
            self.pushes += 1

    def _thumb(self) -> bytes | None:
        try:
            with Image.open(self._glimpse()) as p:
                return p.convert("L").resize((48, 27)).tobytes()
        except (OSError, AttributeError, ValueError):
            return None  # no picture, or one half written

    def _pieces(self) -> list:
        return [
            o
            for o in self.session.state.get("objects", [])
            if "drag" in (o.get("action") or "") and o["in_view"] and o.get("xy") and not STEER.search(o["id"])
        ][:80]

    def _dragged(self, piece, way):
        """One step towards the neighbour that way, or right onto another piece."""
        x, y = piece["xy"]
        if isinstance(way, dict):
            to, said = way["xy"], "onto " + way["id"]
        else:
            dx, dy = WAYS[way]
            steps = [
                abs(o["xy"][0] - x if dx else o["xy"][1] - y)
                for o in self._pieces()
                if (o["xy"][0] - x) * dx + (o["xy"][1] - y) * dy > 0.01
                and abs(o["xy"][1] - y if dx else o["xy"][0] - x) < 0.03
            ]
            step = min(steps, default=0.2)
            to, said = [min(0.98, max(0.02, x + dx * step)), min(0.98, max(0.02, y + dy * step))], way
        return (
            "swipe",
            {"xy": [x, y], "to": to, "ms": 260},
            f"drag {piece['id']}" + (f" ({piece['title']})" if piece.get("title") else "") + f" {said}",
        )

    # ---------------------------------------------------------------- small things

    async def _settle(self, seconds):
        """Until things are quiet or the time is up. A belt that never stops must not hold up the next move."""
        end = time.monotonic() + seconds
        while (left := end - time.monotonic()) > 0:
            await self.session.next_change(min(left, 0.4))

    def _exact(self, moves) -> str:
        """Everything the game says, plus what can be done: two moments alike in this are the same moment to a player. A step taken with a stick is another moment, though nothing says so but the picture."""
        return json.dumps([sorted(self._facts().items(), key=lambda x: x[0]), sorted(moves), self.pushes], default=str)

    def _scene(self) -> tuple:
        """Where the player stands and what there is to press, with the words on it."""
        return self._stands(), {
            i["id"]: i["text"] or "" for i in self.session.state.get("ui", []) if i["interactable"] and not i["covered"]
        }

    def _room(self) -> tuple:
        """The place, and which buttons are open there: a box asking "are you sure?" is not the menu under it."""
        return self._place(), tuple(sorted({re.sub(r"#\d+$", "", i) for i in self._scene()[1]}))

    def _effect(self, before, was) -> str:
        now, (stood, had), (stands, has) = self._facts(), was, self._scene()
        # Texts without a name of their own are only numbered, and one more moves all the numbers: there the words count, not the numbers.
        both = {**before, **now}
        crowd = {k.split("#")[0] for k in both if k.startswith("text.") and "#" in k}
        loose = {k for k in both if k.startswith("text.") and k.split("#")[0] in crowd}
        changed = [
            f"{k}: {_brief(before.get(k))} → {_brief(now.get(k))}"
            for k in both
            if k not in loose and before.get(k, GONE) != now.get(k, GONE)
        ]
        old, new = ([str(facts[k]) for k in both if k in loose and facts.get(k)] for facts in (before, now))
        # Watched values say more than the words that merely repeat them.
        changed.sort(key=lambda c: c.startswith("text."))
        if come := [_brief(w) for w in dict.fromkeys(new) if w not in old]:
            changed.append("now to read: " + ", ".join(f'"{w}"' for w in come[:6]))
        if gone := [_brief(w) for w in dict.fromkeys(old) if w not in new]:
            changed.append("no longer to read: " + ", ".join(f'"{w}"' for w in gone[:3]))
        # A box that opens may be told by no watched value, yet a player sees it at once.
        named = lambda ids, of: ", ".join(f'"{_brief(of[i])}"' if of[i] else i for i in ids[:4])
        if come := [i for i in has if i not in had]:
            changed.append("now to press: " + named(come, has))
        if gone := [i for i in had if i not in has]:
            changed.append("no longer to press: " + named(gone, had))
        changed += [
            f'button {i}: "{_brief(had[i])}" → "{_brief(has[i])}"'
            for i in has
            if i in had and re.sub(r"[\d:.,\s]+", "", had[i]) != re.sub(r"[\d:.,\s]+", "", has[i])
        ]
        if walked := getattr(self, "walked_on", ""):
            self.walked_on = ""
            return "; ".join([walked, *changed[:5]])
        if not changed and max(abs(a - b) for a, b in zip(stands, stood)) > 0.5:
            return (
                "moved, but not all the way: something shuts the way there"
                if getattr(self, "fell_short", False)
                else "moved"
            )
        return "; ".join(changed[:7]) or "nothing changed"

    def _think(self, wish, doing, effect, began, took=0.0):
        thought = {"why": wish["why"], "do": doing, "effect": effect, "ms": round(took * 1000), "odd": wish["odd"]}
        self.thoughts.append({**thought, "n": len(self.thoughts) + 1})
        self.session.note("think", **thought)
        self.on_step(f"{self.case.id} · AI: {wish['why']}")

    def _keep(self, how, target, gap):
        """The path as fixed steps, so a way the AI found once can be walked again without it."""
        begun = len(self.path)
        if gap > 1.2:
            self.path.append({"pause": round(gap, 1)})
        if how in ("tap", "hold"):
            self.path.append({how: dict(target)})
        elif how == "at":
            self.path.append({"tap": {"at": target["xy"]}})
        elif how == "use":
            self.path += [{"look_at": {"object": target["object"]}}, {"key": {"key": self.keys["use"]}}]
        elif how in ("swipe", "steer"):
            self.path.append({"drag": {"from": target["xy"], "to": target["to"], "ms": target.get("ms", 180)}})
        elif how in ("roam", "toward"):
            pass  # where it ends is known only afterwards
        elif how == "walk":
            self.path.append({"walk_to": {"object": target["object"]}})
        else:
            self.path.append({"key": {"key": target["key"], **({"ms": target["ms"]} if target.get("ms") else {})}})
        self.whole += self.path[begun:]


def _redrawn(idle, before, after) -> str:
    """Where a press changed the picture, leaving out what was moving anyway. Nothing when it did not, or when that cannot be told."""
    if not idle or not before or not after:
        return ""
    moving = {i + d for i, (a, b) in enumerate(zip(idle, before)) if abs(a - b) > 8 for d in (0, -1, 1, -48, 48)}
    if len(moving) > 400:  # everything moves: a press proves nothing
        return ""
    new = [i for i, (a, b) in enumerate(zip(before, after)) if abs(a - b) > 14 and i not in moving]
    if not 5 <= len(new) <= 900:
        return ""
    x, y = sum(i % 48 for i in new) / len(new) / 48, sum(i // 48 for i in new) / len(new) / 27
    return f"{'at the top' if y < 0.33 else 'at the bottom' if y > 0.67 else 'halfway down'}, {'on the left' if x < 0.33 else 'on the right' if x > 0.67 else 'in the middle'}: look at it"


def _brief(value) -> str:
    text = re.sub(r"\s+", " ", str(value))
    return text if len(text) <= 60 else text[:59] + "…"
