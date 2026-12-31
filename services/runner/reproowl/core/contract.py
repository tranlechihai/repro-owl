"""Protocol v1 as the runner checks it: the same schema and samples the C# side is held to."""

import json
from functools import lru_cache

from jsonschema import Draft202012Validator

from reproowl.paths import ROOT


@lru_cache
def validator() -> Draft202012Validator:
    return Draft202012Validator(json.loads((ROOT / "contracts/v1/protocol.schema.json").read_text("utf-8")))


def problem(message) -> str | None:
    """None when the message is valid protocol v1, else what is wrong with it."""
    error = next(validator().iter_errors(message), None)
    return None if error is None else f"{'/'.join(map(str, error.path)) or 'message'}: {error.message}"
