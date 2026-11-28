from psycopg2 import sql
import os
from flask import g
from .construct_where_clause import construct_cte_where_clause
from ..edge_distance import distance_to_edge, edge_margin_sql
from ..speed import setting
from ..finer_terms import size_sql


def relation_members_only_relation() -> bool:
    """`RELATION_MEMBERS=relation`: a way that is a member of a relation matching the same filters is left
    out, the relation stays (CAP-routes). Default `both`: every object that matches is a result, as before."""
    return setting("RELATION_MEMBERS", "both") == "relation"


def construct_nwr_cte(node):
    """The node's CTE: `<id> AS (<its query>)`; see `construct_nwr_query` for what it selects."""
    return sql.SQL("{set_id} AS ({query})").format(
        set_id=sql.Identifier(str(node.get("id", 0))),
        query=construct_nwr_query(node),
    )


def construct_nwr_query(node):
    """
    Constructs a SQL Common Table Expression (CTE) to select and transform
    Node/Way/Relation (NWR) data from an OSM-derived table based on given filters.

    This CTE:
      - Applies spatial transformation to geometries.
      - Filters data using provided tag-based filters.
      - Outputs metadata such as set ID, name, geometry, and tags.

    Args:
        node (dict): A dictionary containing node configuration. Expected keys:
            - "id" (str or int): Identifier for the resulting dataset (used as CTE name and set_id).
            - "name" (str): Human-readable name of the set.
            - "filters" (list): A list of filter clauses used in the WHERE condition.

    Returns:
        psycopg2.sql.Composed: A SQL CTE expression for retrieving and filtering NWR features.

    Notes:
        - Uses the UTM projection zone from `flask.g.utm` to transform geometries.
        - Reads the target table name from the `TABLE_VIEW` environment variable.
        - With `DISTANCE_TO_EDGE=on`, adds `edge_margin`: half a line's width in metres
          (`lib/edge_distance.py`).
    """
    set_id = node.get("id", 0)
    set_name = node.get("name", "name")
    filters = construct_cte_where_clause(node.get("filters", []))
    table_view = sql.Identifier(os.getenv("TABLE_VIEW"))
    if relation_members_only_relation():
        # `planet_members` is the loader's table of relation members (outside the contract). Inside the
        # subquery the unqualified names of the filters are the relation's; the way is the outer row.
        filters = sql.SQL(
            """({filters}) AND NOT (primitive_type = 'way' AND EXISTS (
                SELECT 1 FROM planet_members spot_pm
                JOIN {table_view} spot_rel
                  ON spot_rel.primitive_type = 'relation' AND spot_rel.node_id = spot_pm.relation_id
                WHERE spot_pm.member_type = 'way' AND spot_pm.member_id = {table_view}.node_id
                  AND ({filters})))"""
        ).format(filters=filters, table_view=table_view)

    size = size_sql(node, g.utm)   # CAP-c10: "bigger than 1 ha", "longer than 2 km"
    if size is not None:
        filters = sql.SQL("({filters}) AND {size}").format(filters=filters, size=size)

    query = sql.SQL(
        """
        SELECT
            ST_Transform(geom, {utm}) AS transformed_geom,
            geom,
            ARRAY[primitive_type || '/' || node_id] AS osm_ids,
            {set_id} AS set_id,
            {set_name} AS set_name,
            tags,
            primitive_type{edge_margin}
        FROM
            {table_view}
        WHERE
            {filters}
        """
    ).format(
        set_id=sql.Literal(str(set_id)),
        utm=sql.Literal(g.utm),
        set_name=sql.Literal(set_name),
        table_view=table_view,
        filters=filters,
        edge_margin=(sql.SQL(",\n            {} AS edge_margin").format(edge_margin_sql())
                     if distance_to_edge() else sql.SQL("")),
    )

    return query
