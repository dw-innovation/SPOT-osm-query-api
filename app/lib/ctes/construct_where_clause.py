import re
from psycopg2 import sql

from ..utils import LENGTH_KEYS, filter_value, is_any
from .construct_search_area import construct_search_area_filter

def construct_cte_where_clause(filters):
    """
    Constructs a SQL WHERE clause for filtering OSM features based on tag conditions
    and spatial intersection with the search area.

    Args:
        filters (list): A list of dictionaries representing filter conditions.
                        Each filter can use logical operators ("and", "or") or
                        direct key/operator/value conditions.

    Returns:
        psycopg2.sql.Composed: A composed SQL WHERE clause combining the search
        area filter and user-defined tag filters.

    Notes:
        - Always adds the search area filter of the current request, see
          `construct_search_area_filter`.
        - Returns an empty string if no filters are provided.
    """

    if not filters:
        return ""

    where_filters = [construct_filter(f) for f in filters]
    where_filters.insert(0, construct_search_area_filter())

    return sql.SQL(" AND ").join(where_filters)


# What a "~" name test ignores, on both sides: everything but letters and digits, in any script
# (spaces, dots, hyphens, apostrophes), so "St. Peter" finds "St Peter". In PostgreSQL the class
# follows the database's character type, which must be a UTF-8 locale (en_US.utf8 in the
# PostGIS images): under "C", letters outside A-Z would be dropped as well.
IGNORED_IN_NAMES_SQL = "[^[:alnum:]]"


def sanitize_for_regex(value):
    """The value without the characters a "~" test ignores (`IGNORED_IN_NAMES_SQL`), in Python.

    Letters and digits of every script stay: "Café" stays "Café", "Кафе Москва" becomes
    "КафеМосква". It used to keep only A-Z and 0-9, so "Café" became "Caf" (and found "Cafe"),
    and a Cyrillic or Greek name became "", which matched every object with the key.

    Args:
        value (str or any): The string to clean. Non-string values are returned as-is.

    Returns:
        str or original type: The cleaned string or original input if not a string.
    """
    if isinstance(value, str):
        return "".join(character for character in value if character.isalnum())
    return value


def contains_text_sql(key, value):
    """The tag contains the value, in any case, ignoring what is not a letter or digit.

    A plain substring test (`strpos`), so the value is never read as a regular expression. A
    value with no letter or digit at all ("&") is looked for as written, in any case, instead
    of becoming an empty pattern that every tag contains.
    """
    text = str(value)
    as_written = sql.SQL("COALESCE(strpos(lower(tags->>{key}), lower({value})) > 0, FALSE)").format(
        key=sql.Literal(key), value=sql.Literal(text)
    )
    if not sanitize_for_regex(text):
        return as_written
    # both sides cleaned by the same SQL class, so a letter PostgreSQL and Python classify
    # differently (a combining mark) is dropped or kept on both; a value PostgreSQL cleans to
    # nothing ("½", which Python counts as a digit) is looked for as written, never as ''
    cleaned = sql.SQL("lower(regexp_replace({value}, {ignored}, '', 'g'))").format(
        value=sql.Literal(text), ignored=sql.Literal(IGNORED_IN_NAMES_SQL)
    )
    return sql.SQL(
        "(CASE WHEN {cleaned} = '' THEN {as_written} ELSE"
        " COALESCE(strpos(lower(regexp_replace(tags->>{key}, {ignored}, '', 'g')), {cleaned}) > 0, FALSE) END)"
    ).format(cleaned=cleaned, as_written=as_written, key=sql.Literal(key), ignored=sql.Literal(IGNORED_IN_NAMES_SQL))


# A number with an optional decimal comma, as a tag holds it.
TAG_NUMBER = "-?[0-9]+(?:[.,][0-9]+)?"

# How a length tag (height, width, length, ele, ...) is read in metres: a number with or without "m", or
# with "km", "ft"/"'" or feet and inches (6'5"), the forms the OSM wiki lists. Anything else
# gives NULL, which never matches.
LENGTH_TAG_UNITS = [
    ("m|meters?|metres?", 1, "~*"),
    ("km|kilometers?|kilometres?", 1000, "~*"),
    ("ft|feet|foot|'", 0.3048, "~*"),
]

# Two lengths are equal when they differ by less than a millimetre (10 ft = 3.048 m).
LENGTH_TOLERANCE = 0.001


def length_tag_sql(key):
    """The tag's value in metres, as SQL (NULL when the tag holds no length)."""
    tag = sql.SQL("(tags->>{key})").format(key=sql.Literal(key))
    number = sql.SQL("replace(substring({tag} from {pattern}), ',', '.')::float").format(
        tag=tag, pattern=sql.Literal(TAG_NUMBER)
    )
    branches = [
        sql.SQL("WHEN {tag} {match} {pattern} THEN {number} * {factor}").format(
            tag=tag,
            match=sql.SQL(match),
            pattern=sql.Literal(f"^[[:space:]]*{TAG_NUMBER}[[:space:]]*({units})" + ("?" if factor == 1 else "")
                                + "[[:space:]]*$"),
            number=number,
            factor=sql.Literal(factor),
        )
        for units, factor, match in LENGTH_TAG_UNITS
    ]
    branches.append(
        sql.SQL(
            "WHEN {tag} ~ {pattern} THEN substring({tag} from {feet})::float * 0.3048"
            " + substring({tag} from {inches})::float * 0.0254"
        ).format(
            tag=tag,
            pattern=sql.Literal("^[[:space:]]*[0-9]+'[[:space:]]*[0-9]+([.][0-9]+)?\"[[:space:]]*$"),
            feet=sql.Literal("^[[:space:]]*([0-9]+)"),
            inches=sql.Literal("'[[:space:]]*([0-9]+(?:[.][0-9]+)?)\""),
        )
    )
    return sql.SQL("(CASE {branches} END)").format(branches=sql.SQL(" ").join(branches))


def number_tag_sql(key):
    """The tag's value as a number, as SQL (NULL unless the tag is a plain number like -1 or 2,5)."""
    tag = sql.SQL("(tags->>{key})").format(key=sql.Literal(key))
    return sql.SQL(
        "(CASE WHEN {tag} ~ {pattern} THEN replace(trim({tag}), ',', '.')::float END)"
    ).format(tag=tag, pattern=sql.Literal(f"^[[:space:]]*{TAG_NUMBER}[[:space:]]*$"))


def equal_value_sql(key, value):
    """The tag equals the value, in any case, or one of the values of a ";" list equals it.

    OSM writes several values of one key with ";" ("cuisine=italian;pizza"), so a restaurant
    with "italian;pizza" is an Italian restaurant; and "=" used to be case-sensitive, so
    "cuisine=Italian" was not "italian". Spaces around a ";" do not count.
    """
    tag = sql.SQL("lower(tags->>{key})").format(key=sql.Literal(key))
    # lowered by PostgreSQL like the tag: Python folds "İ" and a final "Σ" differently
    wanted = sql.SQL("lower({value})").format(value=sql.Literal(str(value)))
    return sql.SQL(
        "({tag} = {wanted} OR (strpos({tag}, ';') > 0 AND {wanted} = ANY("
        "regexp_split_to_array({tag}, {separator}))))"
    ).format(tag=tag, wanted=wanted, separator=sql.Literal("[[:space:]]*;[[:space:]]*"))


def construct_filter(filter):
    """
    Recursively constructs a SQL condition from a filter dictionary.

    Supports:
      - Logical combinations with "and"/"or".
      - Basic key/operator/value filters.
      - Special handling for numeric comparisons and regex matches.

    Args:
        filter (dict): A filter clause. Can be a logical group (with "and"/"or") or
                       a leaf filter with "key", "operator", and "value".

    Returns:
        psycopg2.sql.Composed: A SQL expression representing the filter clause.

    Notes:
        - Converts distance units for numeric comparisons involving tags like "height"
          (`filter_value`, which raises SpotQueryError for a value it cannot convert).
        - Translates `***any***` (in any case) to `tags ? key` (tag presence), before any conversion.
        - "=" on any other key compares in any case and matches one value of a ";" list
          (`equal_value_sql`).
        - A length key (height, width, length) with "=" or "~" compares the tag's value in
          metres (`length_tag_sql`) with the value in metres, within a millimetre.
        - "<" and ">" compare the tag in metres for a length key, as a plain number
          (`number_tag_sql`) for any other key; a tag that cannot be read never matches.
        - "~" is "contains", in any case, letters and digits of any script only
          (`contains_text_sql`); the value is never a regular expression.
        - Supports numeric filtering with type casting.
    """
    if "and" in filter:
        return sql.SQL("({})").format(
            sql.SQL(" AND ").join([construct_filter(f) for f in filter["and"]])
        )

    if "or" in filter:
        return sql.SQL("({})").format(
            sql.SQL(" OR ").join([construct_filter(f) for f in filter["or"]])
        )

    key = filter.get("key", "key")
    operator = filter.get("operator", "operator")
    value = filter_value(filter)

    if is_any(value):
        return sql.SQL("tags ? {key}").format(key=sql.Literal(key))

    if key in LENGTH_KEYS and operator in ("=", "~"):
        # a length equals the value in metres, whatever unit the tag uses: "=" used to compare
        # the text ("10" with "10.0", never equal) and "~" the digits ("2" matched 20 and 120)
        return sql.SQL("COALESCE(ABS({measured} - {value}) < {tolerance}, FALSE)").format(
            measured=length_tag_sql(key),
            value=sql.Literal(float(value)),
            tolerance=sql.Literal(LENGTH_TOLERANCE),
        )

    if operator == "~":
        sql_template = contains_text_sql(key, value)

    elif operator in [">", "<"]:
        # a length key compares in metres, whatever unit the tag uses; any other key compares
        # plain numbers. Before, a tag with a unit ("30 m") or a sign ("-1") never matched.
        measured = length_tag_sql(key) if key in LENGTH_KEYS else number_tag_sql(key)
        sql_template = sql.SQL("COALESCE({measured} {operator} {value}, FALSE)").format(
            measured=measured,
            operator=sql.SQL(operator),
            value=sql.Literal(float(value)),
        )

    else:
        sql_template = equal_value_sql(key, value)

    return sql_template
