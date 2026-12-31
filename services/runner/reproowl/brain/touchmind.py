"""The questions the AI is asked while it holds a phone: what game this is, what to try, where to press, what is wrong on this screen."""

import asyncio
import re

from reproowl.brain import library, playbook
from reproowl.brain.mind import LIST, TEXT, obj
from reproowl.targets import bundle

SPOT = {"type": "array", "items": {"type": "integer"}, "minItems": 2, "maxItems": 2}
BOX = {"type": "array", "items": {"type": "integer"}, "minItems": 4, "maxItems": 4}
ACTS = {
    "tap": "press once",
    "hold": "press and keep the finger there for `seconds`",
    "swipe": "move the finger from `at` to `to` within `seconds` (also for dragging: 0.6 to 1.0 seconds)",
    "look": "turn the view of a 3D world so that what is at `at` comes to the middle of the picture; for something beyond the edge take a point at that edge (x 20 or 980), for something behind you do that three times",
    "push": "put the finger on a round stick drawn on the screen (`at`: its middle), push it to one side (`to`: up is forward, about a tenth of the screen away) and keep it there for `seconds` (1 is two or three steps, 4 crosses a room); this is how one walks or steers",
    "beat": "tap again and again at `at`: one tap each `every` seconds, for `seconds` in all; this is how games of reflex are played, since you are too slow to answer each moment",
    "pulse": "hold and let go in turn: each `every` seconds hold for half of it, for `seconds` in all",
    "wait": "do nothing for `seconds`",
    "back": "the phone's own back",
}
WRONG = {
    "cut": "text or picture cut off",
    "covered": "covered by something else, or two things on top of each other",
    "outside": "under the phone's black cut-out, or partly outside the screen",
    "unreadable": "text that cannot be read: too small, too little contrast, missing letters or a placeholder",
    "missing": "a missing picture, a pink or bare patch, an empty frame",
    "place": "a thing drawn at a wrong place or in a wrong order, a gap in the background, a stretched picture",
    "language": "single texts left in another language than all other texts of this game (the language you write your answer in does not count)",
}
TOLD = {
    "cut": "Bị cắt mất một phần",
    "covered": "Bị che hoặc chồng lên nhau",
    "outside": "Nằm dưới tai thỏ hoặc ra ngoài màn hình",
    "unreadable": "Chữ khó đọc",
    "missing": "Thiếu hình",
    "place": "Vẽ sai chỗ",
    "language": "Lẫn hai ngôn ngữ",
}
ANYWHERE = re.compile(
    r"(?i)\b(tap|touch|click|press)\b.*\b(to|any|screen)\b|chạm.*để|\bcontinue\b|tiếp tục"
)  # these words stand for the whole screen
REFLEX = "This game runs on while you think, for about four seconds. So never begin a round with a single tap: use `beat` on the very spot that begins it, so that the start and the rhythm are one move. Menus wait for you: tap there, the rhythm is only for the press that sets play going (such as TAP TO START). One tap in the middle of play is always too late. To pause or do anything else during play, begin the round and name that press in `then`."
ENOUGH = " You have written down this oddity several times already; it is noted. Unless something really new is left to try, set `stuck`."
MISSING = (
    " You said the goal is reached, but whoever reads your log does not see it: {why} Press what is still missing now."
)
AGAIN = " You have pressed `{what}` {n} times in this task. Go on only if a number that counts moved each time. Otherwise it is not what the game wants: press what the pointing hand, arrow or bright frame marks, or something not tried yet."
CUTOUT = "The solid black shape at the short edge and the black rounded corners are the phone's own cut-out, not part of the game. "


def notes(shelf, *about, most=3, books=()) -> str:
    text = library.read(shelf.find(" ".join(str(a) for a in about if a), most, books))
    return f"\n\n{text}" if text else ""


async def identify(mind, p, b: dict, pictures: list) -> dict:
    """From the words in the build and the first screens: what is this, how is it played, what is in it."""
    books = playbook.books()
    return await mind.ask(
        "learn",
        "You get a finished mobile game nobody has told you about. From its first screens and from the names and texts inside its files, work out what it is. The picture always tells something: what is drawn, what the buttons say. Names in code tell the features (skins, levels, enemies, power-ups); texts tell the rules. Some files say nothing: then go by the pictures alone. "
        "`about`: the game in two sentences, in English. `loop`: how one round is played and what the finger does, in English. `controls`: how to steer, most exact first. `real_time`: true only when a player who does nothing for four seconds loses the round (flying, running, dodging, racing, shooting back). Puzzles, matching, sorting, cards, farms, idle, tycoon and story games wait: false. `three_d`: true when the game shows a world with depth that one walks or drives through, false for flat pictures, also when single things in them look round. `features`: what there is to test besides playing, each two to five words, in English. `kind`: closest genre.",
        f"BUILD: {bundle.brief(b)}\n\nKINDS:\n" + "\n".join(f"- {k}: {books[k]['signs']}" for k in playbook.genres()),
        obj(
            about=TEXT(320),
            loop=TEXT(320),
            controls=LIST(TEXT(120), 4),
            real_time={"type": "boolean"},
            three_d={"type": "boolean"},
            features=LIST(TEXT(50), 10),
            kind={"type": "string", "enum": playbook.genres()},
            also={"type": "string", "enum": playbook.genres()},
        ),
        pictures,
        900,
    )


async def missions(
    mind, p, shelf, b: dict, features: list[str], wish: str, most: int, tried=(), screens=(), pictures=()
) -> list[dict]:
    """What to try, most telling first. The tester's cards of this kind of game are offered, the game's own features decide."""
    kinds = await mind.kinds(p)
    cards = [playbook.card(c["id"]) for c in mind.cards(p, kinds) if not c["drill"]]
    a = await mind.ask(
        "charter",
        "You plan a short test session of a mobile game that is played by touch, without any look inside it. "
        + ("The pictures show screens of it. " if pictures else "")
        + "`seen`: what proves that this game has the thing the mission is about: the button or words in a picture, a text or a screen in the build, copied exactly; `none` when it is only usual in such games (a level list, losing, a pause button, a language choice). Missions with `none` are thrown away, so do not write them. A mission never ends with a box being open: it uses what is in it, up to the edge (buys the cheapest thing, then one there is not enough money for; flips a switch and looks whether it stays flipped; takes a gift and tries to take it again). `goal`: what the tester does on the screen, concrete and possible with this very game, in English. `right`: what must be true afterwards when the game has no fault, something that can be seen on the screen, in English. "
        "`title`: the same in up to eight Vietnamese words. `why`: why it is worth trying, one short Vietnamese sentence. `card`: the id of the card it comes from, or empty. "
        + (
            "This is the next round of the same session: plan only what has not been tried yet and is really there on the screens seen. Go further than before: play on to what was not reached, use a feature not touched, buy until the money is gone, press a buy or reward button twice quickly (right is that it counts once: never paid twice for one thing, never given twice), open a box while another is open, leave in the middle. Return fewer missions, or none, rather than repeating one. They are"
            if tried
            else "The first mission is what the developer wishes, exactly as they put it. The others are"
            if wish
            else "The first mission is always to play the main mode until one round is won or lost, no matter which, and to begin the next one. Only the first one is about playing well. The others are"
        )
        + " about what surrounds play and is most likely to break: buying with and without enough money, a reward taken twice, every switch in the settings, pause and go on, the level list, language. "
        "Never plan paying with real money, watching ads, or signing in.",
        f"{mind._game(p)}\nFEATURES: {', '.join(features)}\nSCREENS IN THE BUILD: {', '.join(b['scenes'])}\nTEXTS IN THE BUILD: {', '.join(b['words'][:70])}"
        + (f"\nWISH: {wish}" if wish else "")
        + (
            f"\nSCREENS SEEN: {', '.join(screens)}\nALREADY TRIED:\n" + "\n".join(f"- {t}" for t in tried)
            if tried
            else ""
        )
        + "\n\nCARDS OF THIS KIND OF GAME:\n"
        + "\n".join(f"- {c['id']}: {c['goal']} | {c['right']}" for c in cards)
        + notes(shelf, "what to try first unknown game", *features, most=4, books=("testing",)),
        obj(
            missions=LIST(
                obj(seen=TEXT(80), goal=TEXT(200), right=TEXT(200), title=TEXT(80), why=TEXT(140), card=TEXT(40)), most
            )
        ),
        list(pictures),
        max_tokens=1700,
    )
    known = {c["id"] for c in cards}
    return [
        {**m, "card": m["card"] if m["card"] in known else ""}
        for n, m in enumerate(a["missions"])
        if n == 0 and not tried or m.get("seen", "").strip(" .`'\"").lower() not in ("none", "")
    ]


DEADLY = "THE GAME CRASHED when this was pressed: {what}. That is reported already. Do not press it again, not even when the goal names it: do the rest of the goal without it, or say `stuck`."


async def turn(
    mind,
    p,
    shelf,
    goal: str,
    screens: list[str],
    history: list[str],
    pictures: list,
    strip: bool,
    android: bool,
    said=(),
    last="",
    hint="",
    world=False,
) -> dict:
    """One move. The picture now is the last one; before it, when `strip`, the frames of the last action."""
    acts = {k: v for k, v in ACTS.items() if (k != "back" or android) and (k not in ("look", "push") or world)}
    system = (
        "You test a mobile game by playing it with one finger on a real phone. "
        + (
            "Picture 1 shows frames from your last action with their seconds, oldest first; picture 2 is the screen now. "
            if strip
            else "The picture is the screen now. "
        )
        + CUTOUT
        + "Points are x, y from 0 to 1000: 0, 0 is the upper left corner, 1000, 1000 the lower right. "
        "`screen`: a short Vietnamese name for this kind of screen, two to four words, no underscores; take a known name when it is that screen again; a box or window over a screen has a name of its own, such as `cửa hàng`. `now`: what is on it and what your last action changed, with the numbers that count (score, coins, level). `why`: what you do next and why, one short Vietnamese sentence. `act`: "
        + "; ".join(f"`{k}`: {v}" for k, v in acts.items())
        + ". `what`: the words on the thing you press, or what it is. `at`: its middle. `to`: only for swipe and push, else the same as `at`. `seconds`, `every`: only where the act needs them, else 0. "
        "`then`: a second press that has to follow before you could think again, such as the pause button right after a round began: its words, its middle as `then_at`, and `then_after` seconds after the first act has ended (0.2 to 4). Else empty, with 0, 0 and 0. "
        "`look_up`: what you would look up in a handbook for game testers at this moment, three to six English words. `odd`: empty, unless the game itself did something a player would call broken; then what, one sentence. Losing, a locked thing or your own miss is not odd. `done`: true as soon as what the goal asks for has happened, on the screen now or in what you did so far; do not go on after that. A press you are only about to make has not happened. `stuck`: true when three honest tries, each different, have not brought the goal closer, or the thing the goal names is not in this game; the test then goes on with something else, which is worth more than a tenth try. "
        + (
            "`world`: true when the picture shows the world one walks through, false for a menu or a box over it. In a world the way is mostly told on the screen (a goal, a distance, an outlined thing): turn with `look` until it is in the middle, then walk with `push`, shorter the nearer it is; press a thing only when it is near and in the middle. When the distance no longer falls, something is in the way: look, step aside, open the door. "
            if world
            else ""
        )
        + "In a tutorial only the thing marked by a hand, an arrow or a bright frame answers, all that is dimmed is blocked: press the marked thing itself, even when the text talks about another one, then the next marked one. When your last action changed nothing, do something else or press the middle more exactly. When a round is lost, look at the frames: how did it end, and what has to be different? Change the rhythm accordingly. Never confirm a payment, never open an ad or a link that leaves the game."
    )
    user = (
        f"{mind._game(p)}\n\nGOAL: {goal}"
        + (f"\nTHE DEVELOPER, WATCHING LIVE, SAYS (follow it): {' / '.join(said)}" if said else "")
        + (f"\nHINT: {hint}" if hint else "")
        + f"\n\nKNOWN SCREENS: {', '.join(screens[-20:]) or '(none yet)'}\n\nWHAT YOU DID SO FAR:\n"
        + ("\n".join(history[-12:]) or "(nothing yet)")
        + notes(shelf, last, goal, most=3)
        + "\n\nWhat do you do now?"
    )
    return await mind.ask(
        "play",
        system,
        user,
        obj(
            screen=TEXT(40),
            look_up=TEXT(60),
            now=TEXT(220),
            why=TEXT(140),
            act={"type": "string", "enum": list(acts)},
            what=TEXT(60),
            at=SPOT,
            to=SPOT,
            seconds={"type": "number", "minimum": 0, "maximum": 12},
            every={"type": "number", "minimum": 0, "maximum": 3},
            then=TEXT(40),
            then_at=SPOT,
            then_after={"type": "number", "minimum": 0, "maximum": 5},
            odd=TEXT(200),
            done={"type": "boolean"},
            stuck={"type": "boolean"},
            **({"world": {"type": "boolean"}} if world else {}),
        ),
        pictures,
        520,
    )


async def find(mind, what: str, picture) -> list[float] | None:
    """Where a named thing is on this screen, 0 to 1."""
    a = await mind.ask(
        "point",
        "Find one thing on the screen of a mobile game. `there`: false when it is not on this screen. `at`: its middle, x and y from 0 to 1000.",
        f"FIND: {what}",
        obj(there={"type": "boolean"}, at=SPOT),
        [picture],
        80,
        temperature=0.0,
    )
    return [min(1000, max(0, v)) / 1000 for v in a["at"]] if a["there"] else None


async def behind(mind, pictures: list, at) -> bool:
    """Whether a press landed beside an open box, which blocks everything behind it. Only the box's frame comes from the eye."""

    async def box(picture):
        a = await mind.ask(
            "point",
            "Is a dialog box open over this screen of a mobile game (paused, a question, a reward, a result), with the rest dimmed or waiting behind it? `open`. `title`: its words, else empty. `box`: its whole frame with all its buttons, x1, y1, x2, y2 from 0 to 1000, else zeros. A tip or a small hint is no dialog box.",
            "Is a box open?",
            obj(open={"type": "boolean"}, title=TEXT(60), box=BOX),
            [picture],
            120,
            temperature=0.0,
        )
        x1, y1, x2, y2 = (v / 1000 for v in a["box"])
        return (
            a["open"]
            and x2 > x1
            and y2 > y1
            and not (x1 - 0.02 <= at[0] <= x2 + 0.02 and y1 - 0.02 <= at[1] <= y2 + 0.02)
        )

    return len(pictures) > 1 and all(await asyncio.gather(*(box(p) for p in pictures)))


async def controls(mind, picture) -> list[dict]:
    """Everything a finger can press here, with its frame."""
    a = await mind.ask(
        "point",
        CUTOUT
        + "List every button and other control a finger can press on this screen of a mobile game, with a tight frame around the whole button, not only its text. `name`: the words on it, exactly as written there. `box`: x1, y1, x2, y2 from 0 to 1000. Pure text, numbers, scenery and the title of a screen or box, also on a plate of its own (PAUSED, VICTORY), are not controls. `is`: what each one is: `button` (pressing it does something: go, open, buy, close, switch), `label` (it only tells something: a name, a title, a level, a count, a price without a button, a tip, also on a plate or ribbon of its own), `picture` or `bar`. On a loading or in-between screen nothing waits for a press, so what stands there is a label.",
        "What can be pressed?",
        obj(
            controls=LIST(
                obj(
                    name=TEXT(40), box=BOX, **{"is": {"type": "string", "enum": ["button", "label", "picture", "bar"]}}
                ),
                14,
            )
        ),
        [picture],
        1200,
        temperature=0.0,
    )
    return [
        {"name": c["name"], "box": [v / 1000 for v in c["box"]]}
        for c in a["controls"]
        if c.get("is", "button") == "button"
        and not ANYWHERE.search(c["name"])
        and c["box"][2] > c["box"][0]
        and c["box"][3] > c["box"][1]
    ]


async def faults(mind, p, shelf, screen: str, picture, phone: str, world=False) -> list[dict]:
    """Keen eye on one screen. It points; `sure` decides."""
    a = await mind.ask(
        "look",
        f"You check the screen of a mobile game on {phone} the way a careful tester does, before release. "
        + CUTOUT
        + "Look at every text, number, icon and button, one after the other, and then along all four edges. Point at what is broken: "
        + "; ".join(f"`{k}`: {v}" for k, v in WRONG.items())
        + ". Art style, dark or grey locked items, dimmed background behind a box, scenery running over the edge and effects are not faults. `box`: x1, y1, x2, y2 from 0 to 1000 around the spot. Leave the list empty when all is right."
        + (
            " The picture behind is a 3D world: walls, posts, people and things in it cover each other as in life. Check only the texts, icons and buttons laid over it."
            if world
            else ""
        ),
        f"{mind._game(p)}\n\nSCREEN: {screen}"
        + notes(shelf, screen, "text cut edge notch overlap letters contrast shapes", most=3, books=("looking",))
        + "\n\nWhat is broken on this screen?",
        obj(
            problems=LIST(obj(thing=TEXT(60), what=TEXT(160), kind={"type": "string", "enum": list(WRONG)}, box=BOX), 4)
        ),
        [picture],
        600,
        temperature=0.1,
    )
    return [
        {**q, "box": [v / 1000 for v in q["box"]]}
        for q in a["problems"]
        if q["box"][2] > q["box"][0] and q["box"][3] > q["box"][1]
    ]


async def sure(mind, p, views: list, q: dict, screen: str) -> dict | None:
    """The same spot, close up, by two who do not know of each other; both must see it."""

    def read(warm):
        return mind.ask(
            "look",
            "You decide whether a doubt about one spot of a mobile game's screen is right. Picture 1: the whole screen with the spot in a red frame (the frame is not part of the game). Picture 2: the spot close up. "
            + CUTOUT
            + "Most doubts are wrong: look for yourself. "
            "`seen`: what is really in the frame. `reads`: for a text, exactly the letters that can be seen there, else empty. `should_read`: for a text, what it is meant to say in full, else empty. `usual`: how it should look. `wrong`: true only when a player would notice it and call it a mistake; false for style, a locked or dimmed thing, a background that runs over the edge, a moving thing caught in between, a thing that only sits close to an edge but is whole. "
            "`title`: what is wrong in up to ten Vietnamese words, naming the thing. `severity`: P1 cannot be used or read, P2 plainly ugly, P3 small.",
            f"{mind._game(p)}\n\nSCREEN: {screen}\nDOUBT: {q['thing']}: {q['what']} ({WRONG[q['kind']]})",
            obj(
                seen=TEXT(160),
                reads=TEXT(120),
                should_read=TEXT(120),
                usual=TEXT(120),
                wrong={"type": "boolean"},
                title=TEXT(100),
                severity={"type": "string", "enum": ["P1", "P2", "P3"]},
            ),
            views,
            400,
            temperature=warm,
        )

    said = await asyncio.gather(read(0.0), read(0.6))
    if q["kind"] == "unreadable" and any(
        not re.search(r"\w{2}", a.get("should_read", "") + a.get("reads", "")) for a in said
    ):
        return None  # a small icon is not a text
    if q.get("measured"):  # the contrast was measured and is too low: one who sees it too is enough
        return next(({**a, "seen": f"{a['seen']} (tương phản {q['measured']}:1)"} for a in said if a["wrong"]), None)
    if (
        not all(a["wrong"] for a in said)
        or q["kind"] in ("cut", "place", "outside")
        and any(whole(a.get("reads", ""), a.get("should_read", "")) for a in said)
    ):
        return None
    if q["kind"] == "language":
        return said[0] if mixed(await tongues(mind, views)) else None
    art = await meant(mind, p, views, q, screen)
    return (
        said[0] if art["fault"] and art["harm"].strip(" .`").lower() not in ("none", "không", "không có", "") else None
    )


def whole(reads: str, should: str) -> bool:
    """All letters are there: whatever else is said about it, this text is not cut."""
    a, b = (re.sub(r"\W+", "", t).lower() for t in (reads, should))
    return bool(a) and a == b


async def tongues(mind, views: list) -> dict:
    """The texts of a screen by language, read without knowing the doubt."""
    return await mind.ask(
        "look",
        "Read every text on this screen of a mobile game. `main`: the language most of its texts are in; `main_texts`: up to four of them, exactly as written. `other`: a second language in which whole words or sentences stand on this same screen, or `none`; `other_texts`: those, exactly as written. "
        "Names, numbers, brands and short words used in every game (OK, LEVEL, VIP, SHOP) belong to no language.",
        "Which languages are on this screen?",
        obj(main=TEXT(30), main_texts=LIST(TEXT(80), 4), other=TEXT(30), other_texts=LIST(TEXT(80), 4)),
        views[:1],
        300,
        temperature=0.0,
    )


def mixed(t: dict) -> bool:
    """Two languages, each with a text of its own to show for it."""
    a, b = ({x.strip().lower() for x in t[k] if x.strip()} for k in ("main_texts", "other_texts"))
    return bool(a and b - a) and t["other"].strip(" .`").lower() not in ("none", "", "không", t["main"].strip().lower())


async def meant(mind, p, views: list, q: dict, screen: str) -> dict:
    """A third one, who asks what the artist wanted: much of what looks odd in a game is drawn so on purpose."""
    return await mind.ask(
        "look",
        "You are the art director of a mobile game and get a complaint about one spot. Picture 1: the whole screen with the spot in a red frame (the frame is not part of the game). Picture 2: the spot close up. "
        + CUTOUT
        + "`purpose`: why an artist could have drawn exactly this on purpose (a title plate over a picture, a frame, an effect, something flying past), or `none`. `harm`: what a player cannot read, press or tell apart because of it, naming the letters or the button, or `none`. "
        "`fault`: true when there is real harm, or when something is plainly cut off, spilled out of its frame or put on the edge of another thing by mistake; false when everything can be read and pressed and the drawing makes sense.",
        f"{mind._game(p)}\n\nSCREEN: {screen}\nCOMPLAINT: {q['thing']}: {q['what']}",
        obj(purpose=TEXT(160), harm=TEXT(160), fault={"type": "boolean"}),
        views,
        300,
        temperature=0.0,
    )


async def kept(mind, p, shelf, what: str, before, after) -> dict:
    """The same game before and after it was left or closed: was anything lost?"""
    return await mind.ask(
        "judge",
        "Picture 1 is a mobile game before, picture 2 the same game after what is described. "
        + CUTOUT
        + "`before`, `after`: the screen and every number that belongs to the player (coins, level, stars, score). `answer`: `held` when nothing that belongs to the player was lost and the game can go on; `broken` when something was lost, the screen is black or empty, or it cannot go on; "
        "`unclear` when the two screens show different things that cannot be compared. Another screen alone is not a loss, and a number that is higher afterwards is never one: income goes on while the player is away. A round in play may be paused, or lost when the game was closed for good. `observed`: one Vietnamese sentence with the values. `title`: when broken, what is wrong in up to ten Vietnamese words, else empty.",
        f"{mind._game(p)}\n\nWHAT HAPPENED: {what}" + notes(shelf, what, most=2, books=("testing",)),
        obj(
            before=TEXT(160),
            after=TEXT(160),
            answer={"type": "string", "enum": ["held", "broken", "unclear"]},
            observed=TEXT(200),
            title=TEXT(90),
        ),
        [before, after],
        450,
    )


async def honest(mind, p, shelf, odd: str, log: list[str], pictures: list, look_up="") -> dict:
    """What struck the player, weighed once more by two cool heads with the rules of testing at hand."""

    def read(warm):
        return mind.ask(
            "judge",
            "A tester playing a mobile game says something is broken. You decide whether it goes to the developer. "
            + CUTOUT
            + "`rule`: which rule of such games could explain it (locked, no money, tutorial, round lost, own miss, too slow; a box is open and everything behind it is blocked; coins came in by themselves meanwhile; the game asks for something else first, like a name, an age or signing in; a button is only missed because other games have it)? `real`: true only when no rule explains it, the log or the pictures show it, and a player would complain. "
            "`title`: the fault in up to twelve Vietnamese words. `observed`: one Vietnamese sentence, what happened after which action. `usual`: one Vietnamese sentence, what should have happened instead. `kind`: `logic` or `look`. `severity`: P0 crash or lost progress, P1 cannot go on, P2 annoying, P3 small. `flipped`: true only when the complaint is about a switch and the log shows it did change its side when pressed (ON became OFF, or OFF became ON); false when it stayed as it was, and for anything else. `twice`: true when the complaint is about pressing the same button two times quickly. Then count from the numbers before and after: `paid`: how many times the price went away (coins fell by one price: 1, by two prices: 2), `got`: how many of the thing were received; else 0 and 0. `refuse`: true when the complaint is that something was bought or opened that should have been refused; then `had`: the coins the log shows right before that press, `price`: what it costs; else false, 0 and 0. `misread`: true when the complaint is only that a picture looks different from how the log describes the same thing (a colour, a place, a word): the log is the tester's own reading and may be wrong; false when the game did something. `dragged`: true only when the complaint is that something pulled with the finger (a slider, a card, a list) did not follow. `pulls`: how many swipes on that thing the log shows, else 0.",
            f"{mind._game(p)}\n\nTHE TESTER SAYS: {odd}\n\nLOG, oldest first:\n"
            + "\n".join(log[-14:])
            + notes(shelf, look_up, odd, most=3, books=("testing", "playing", "looking", "engines")),
            obj(
                rule=TEXT(140),
                real={"type": "boolean"},
                title=TEXT(120),
                observed=TEXT(240),
                usual=TEXT(160),
                kind={"type": "string", "enum": ["logic", "look"]},
                severity={"type": "string", "enum": ["P0", "P1", "P2", "P3"]},
                flipped={"type": "boolean"},
                twice={"type": "boolean"},
                paid={"type": "integer", "minimum": 0, "maximum": 9},
                got={"type": "integer", "minimum": 0, "maximum": 9},
                refuse={"type": "boolean"},
                had={"type": "integer", "minimum": 0},
                price={"type": "integer", "minimum": 0},
                misread={"type": "boolean"},
                dragged={"type": "boolean"},
                pulls={"type": "integer", "minimum": 0, "maximum": 20},
            ),
            pictures,
            450,
            temperature=warm,
        )

    said = await asyncio.gather(read(0.0), read(0.6))
    if all(a.get("flipped") for a in said):
        return {**said[0], "real": False, "rule": "công tắc có đổi, chỉ là trước đó đã ở phía kia"}
    if all(a.get("twice") and a.get("paid") == a.get("got") == 1 for a in said):
        return {**said[0], "real": False, "rule": "bấm đúp mà chỉ tính một lần là đúng"}
    if all(a.get("misread") for a in said):
        return {**said[0], "real": False, "rule": "chỉ là lời ghi của người thử khác với ảnh"}
    if all(a.get("refuse") and a.get("had", 0) >= a.get("price", 0) > 0 for a in said):
        return {**said[0], "real": False, "rule": "lúc bấm đã đủ tiền, nên mua được là đúng"}
    if all(a["real"] for a in said) and any(a.get("dragged") and a.get("pulls", 0) < 2 for a in said):
        return {**said[0], "real": False, "rule": "mới kéo một lần, có thể ngón tay kéo hụt"}
    return {**said[0], "real": all(a["real"] for a in said)}


async def same_problem(mind, new: str, old: list[str]) -> bool:
    """Whether a problem is already in the list, in other words."""
    return await mind.twin(new, old) >= 0
