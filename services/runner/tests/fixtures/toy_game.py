"""A door with a two-button lock that speaks protocol v1. Its --reproowl-fault picks how it misbehaves."""

import asyncio
import json
import os
import sys
from pathlib import Path

import websockets

arg = lambda name, default="": sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default
fault, save = arg("--reproowl-fault"), Path(arg("--save"))
facts = {"door.open": False, "picked": "", "wrong": 0, "presses": 0, "door.saved": save.exists()}
if save.exists():
    facts["door.open"] = True
if fault == "dial":  # Right turns it up, Wrong turns it down, and nothing else is counted
    facts = {"level": 0}


phone = {"now": "Tall"}


async def main():
    seq, rev, frame, session, done = 0, 1, 0, None, {}
    async with websockets.connect(arg("--reproowl-url")) as ws:

        async def send(kind, **body):
            nonlocal seq
            seq += 1
            await ws.send(
                json.dumps(
                    {
                        "v": 1,
                        "run": arg("--reproowl-run"),
                        "seq": seq,
                        "type": kind,
                        **({"session": session} if session else {}),
                        **body,
                    }
                )
            )

        async def state():
            ui = [
                {"id": n, "text": n, "xy": [x, 0.5], "interactable": True, "covered": False}
                for n, x in (("Wrong", 0.2), ("Right", 0.4), ("Confirm", 0.6))
            ]
            await send(
                "state",
                state_rev=rev,
                frame_id=frame,
                mono_ms=frame,
                state={"scene": "Hall", "facts": facts, "ui": ui, "objects": [], "player": {"pos": [0, 0, 0]}},
            )

        await send(
            "hello",
            token="nope" if fault == "bad_token" else (arg("--reproowl-token") or os.environ["REPROOWL_TOKEN"]),
            project="toy",
            build="other" if fault == "wrong_build" else arg("--reproowl-build"),
            unity="none",
            platform="toy",
            capabilities=["observe", "reset"]
            if fault == "no_input"
            else ["observe", "input", "reset", *(["audit", "devices"] if "--reproowl-token" in sys.argv else [])],
            viewport=[100, 100],
        )
        async for raw in ws:
            m = json.loads(raw)
            session, frame = m["session"], frame + 1
            if m["type"] == "ready":
                await state()
            elif m["type"] == "observe":
                await state()
            elif m["type"] == "heartbeat" and fault not in ("silent",):
                await send("heartbeat", mono_ms=frame)
            elif m["type"] == "stop":
                return
            elif m["type"] == "act":
                if m["id"] not in done:  # the same action twice runs once
                    if fault == "crash":
                        os._exit(3)
                    if fault == "hang_up" or fault == "hang_up_once" and not (save.parent.parent / "hung_up").exists():
                        (save.parent.parent / "hung_up").touch()
                        return
                    if fault == "back_leaves" and m.get("key") == "Escape":
                        os._exit(0)
                    name = {0.2: "Wrong", 0.4: "Right", 0.6: "Confirm"}.get((m.get("xy") or [0])[0], "")
                    data = {}
                    broken = Path(arg("--reproowl-faults")) if "--reproowl-faults" in sys.argv else save.parent / "none"
                    broken = broken.read_text() if broken.exists() else ""
                    if m["op"] in ("audit", "device"):
                        phone["now"] = m.get("device") or phone["now"]
                        if m["op"] == "audit":
                            data = {
                                "viewport": [100, 200],
                                "safe": [0, 0, 1, 1],
                                "findings": [
                                    {
                                        "kind": "cut",
                                        "object": "Canvas/Confirm",
                                        "text": "OK",
                                        "what": "lòi ra 20 px bên phải",
                                        "rect": [0.8, 0.5, 0.3, 0.1],
                                    }
                                ]
                                if "cut" in broken and phone["now"] == "Small"
                                else [],
                            }
                        done[m["id"]] = {
                            "id": m["id"],
                            "status": "handled",
                            "hit": None,
                            "data": data,
                            "frame_id": frame,
                            "mono_ms": frame,
                            "state_rev": rev,
                        }
                        await send("ack", id=m["id"], accepted=True, state_rev=rev)
                        await send("result", **done[m["id"]])
                        continue
                    if "throws" in broken and name == "Confirm":
                        await send(
                            "log",
                            level="exception",
                            message="NullReferenceException: no door 7",
                            stack="Door.Open () (at Assets/Door.cs:12)",
                        )
                    rev += 1
                    if fault == "dial":
                        facts["level"] += {"Right": 1, "Wrong": -1}.get(name, 0)
                    else:
                        facts["presses"] += 1
                    if fault == "dial":
                        pass
                    elif name == "Confirm":
                        if facts["picked"] == "Right" or fault == "wrong_ok":
                            facts["door.open"] = facts["door.saved"] = True
                            save.write_text("open")
                        else:
                            facts["wrong"] += 1
                    else:
                        facts["picked"] = name
                    done[m["id"]] = {
                        "id": m["id"],
                        "status": "handled",
                        "hit": f"ui:{name}",
                        "frame_id": frame,
                        "mono_ms": frame,
                        "state_rev": rev,
                    }
                await send("ack", id=m["id"], accepted=True, state_rev=rev)
                await send("result", **done[m["id"]])
                await state()


asyncio.run(main())
