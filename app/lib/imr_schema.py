"""The IMR contract: schemas/imr.v1.json, in its two forms.

- `RESOLVED` (the schema's root): what /run-spot-query and /get-pg-query accept. The area is
  resolved to a GeoJSON geometry or a box, and there is at least one node.
- `DRAFT` (`definitions.Draft`): what /validate-spot-query accepts, the form the NLP API and the
  frontend's chat conversion produce before the frontend resolves the area: an area by name, a
  bbox area whose box is the map view still to come, and no nodes for an answer with nothing
  to search.

Other services keep byte-identical copies of the file (see the README); change the version in
its `$id` and file name for a change that rejects what the previous version accepted.
"""

import json
from pathlib import Path

from jsonschema import Draft7Validator
from jsonschema.exceptions import best_match

SCHEMA_FILE = Path(__file__).resolve().parent.parent / "schemas" / "imr.v1.json"

with open(SCHEMA_FILE, "r", encoding="utf-8") as file:
    SCHEMA = json.load(file)


def draft_schema(schema: dict) -> dict:
    """`definitions.Draft` as a schema of its own (its references point into `definitions`)."""
    return {**schema["definitions"]["Draft"], "definitions": schema["definitions"]}


RESOLVED = Draft7Validator(SCHEMA)
DRAFT = Draft7Validator(draft_schema(SCHEMA))


def _check(validator: Draft7Validator, spot_query) -> None:
    # as jsonschema.validate does: raise the most relevant error, not the first one found
    error = best_match(validator.iter_errors(spot_query))
    if error is not None:
        raise error


def check_resolved(spot_query) -> None:
    """Raise jsonschema's ValidationError unless the query can run."""
    _check(RESOLVED, spot_query)


def check_draft(spot_query) -> None:
    """Raise jsonschema's ValidationError unless the query is a valid draft."""
    _check(DRAFT, spot_query)
