"""A retest that has to say whether a reported problem is gone: a wrong "gone" is the answer that must not happen."""

import pytest
from PIL import Image
from reproowl.brain.mind import Mind


class Game:
    id, title, data = "toy", "Toy", {}


@pytest.fixture
def judge(tmp_path):
    """`looks` and `pairs`: what the model answers to the two readings of each question."""

    async def ask(looks, pairs=None, moved=True):
        files = []
        for n in (0, 1):
            im = Image.new("RGB", (300, 600), "green")
            if n and moved:
                im.paste("red", (50, 250, 250, 300))
            im.save(tmp_path / f"{n}.png")
            files.append(str(tmp_path / f"{n}.png"))
        mind, looks, pairs = Mind(None, None), list(looks), list(pairs or [])

        async def answer(task, system, user, schema, *a, **k):
            if "silent" in schema["properties"]:
                silent, reacted = pairs.pop(0)
                return {"silent": silent, "reacted": reacted, "before": "SOUND: ON", "after": "SOUND: OFF"}
            return {"answer": looks.pop(0), "because": "thấy"}

        mind.ask, mind._game = answer, lambda p: "A toy"
        earlier = files[0] if pairs else None
        return (await mind.still_there(Game, "The button does not react", {}, files[1], earlier))["answer"]

    return ask


async def test_a_dead_button_looks_right_but_is_still_dead(judge):
    dead = [(True, False)] * 2
    assert await judge(["no", "no"], dead) == "yes"
    assert await judge(["no", "no"], [(True, True)] * 2, moved=False) == "yes"  # the same picture: nothing answered
    assert await judge(["unclear", "yes"], [(True, True)] * 2) == "no"
    assert await judge(["no", "no"], [(True, True), (True, False)]) == "unclear"


async def test_gone_needs_two_readings_that_agree(judge):
    shown = [(False, True)] * 2
    assert await judge(["no", "no"], shown) == "no"
    assert await judge(["no", "yes"], shown) == "unclear"
    assert await judge(["yes", "yes"], shown) == "yes"
    assert await judge(["no", "no"], [(False, True), (True, True)]) == "no"  # either way of judging says so
    assert await judge(["no", "no"], [(False, True), (True, False)]) == "unclear"
    assert await judge(["no", "no"]) == "no" and await judge(["yes", "no"]) == "unclear"
