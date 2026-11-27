"""Where a distance to a line is measured from (a setting, off by default).

Distances are measured between the stored geometries: from a building's outline, from a
river's centre line. A river mapped as a centre line is often wider than the distance asked
for ("schools along the Neckar" within 50 m of a 100 m wide river finds nothing on land), so
`DISTANCE_TO_EDGE=on` measures from a line's edge instead: half of its width is added to the
distance. The width is the line's `width` tag in metres (read like `height`), else the
default for its `waterway` value from `DISTANCE_EDGE_WIDTHS` ("river=50,canal=20" when unset);
other lines, points and areas are measured as before. Which convention SPOT uses is the
team's decision (plan, "Decisions for the team"); unset or `off` keeps today's.
"""

import os

from psycopg2 import sql

DEFAULT_WIDTHS = "river=50,canal=20"


def distance_to_edge() -> bool:
    """True when distances to lines are measured from their edges (read when a query is built)."""
    return os.getenv("DISTANCE_TO_EDGE", "off").strip().lower() in ("on", "true", "1", "yes")


def default_widths() -> dict:
    """{waterway value: width in metres} from DISTANCE_EDGE_WIDTHS ("river=50,canal=20").

    Raises:
        ValueError: if the setting is not a list of value=metres pairs.
    """
    text = os.getenv("DISTANCE_EDGE_WIDTHS")
    text = DEFAULT_WIDTHS if text is None else text
    widths = {}
    for part in filter(None, (piece.strip() for piece in text.split(","))):
        value, _, metres = part.partition("=")
        if not value.strip() or not metres.strip():
            raise ValueError(f"DISTANCE_EDGE_WIDTHS: '{part}' is not value=metres")
        widths[value.strip().lower()] = float(metres)
    return widths


def edge_margin_sql():
    """Half the width of the row's line in metres, as SQL (0 for points, areas and lines of
    unknown width): the column `edge_margin` of a node CTE when `distance_to_edge()`."""
    from .ctes.construct_where_clause import length_tag_sql

    defaults = sql.SQL(" ").join(
        sql.SQL("WHEN lower(tags->>'waterway') = {value} THEN {width}").format(
            value=sql.Literal(value), width=sql.Literal(width)
        )
        for value, width in default_widths().items()
    )
    default = sql.SQL("CASE {defaults} END").format(defaults=defaults) if default_widths() else sql.SQL("NULL")
    return sql.SQL(
        "(CASE WHEN GeometryType(geom) IN ('LINESTRING', 'MULTILINESTRING') "
        "THEN GREATEST(COALESCE({width}, {default}, 0), 0) / 2.0 ELSE 0 END)"
    ).format(width=length_tag_sql("width"), default=default)
