# ruff: noqa: F811 — fixtures are imported, then requested by name.
"""Task 10 review: the brand reads tokens and assets in ascending ``id`` order in SQL, not by luck.

The brief takes tokens "in ascending ``id`` order" (first row wins) and the logo as "the first asset of kind ``logo``,
then of kind ``lockup`` (ascending ``id``)". SQLite hands rows back in rowid order with or without ``ORDER BY``, so
the behavioural tests in ``test_htmlit_brand.py`` stay green when the ordering is dropped. PostgreSQL gives no such
promise. These tests pin the ``ORDER BY`` in the statements a cache miss runs.
"""
from __future__ import annotations

import re

from tests.unit.conftest_design_system import png_bytes
from tests.unit.test_generation_rollback import (  # noqa: F401  (fixtures)
    _no_request_id_in_context,
    env,
)
from tests.unit.test_htmlit_brand import (  # noqa: F401  (fixtures)
    _asset,
    _brand_of,
    _fresh_caches,
    _make_ds,
    statements,
)


def _one(statements, table):
    found = [s for s in statements.selects() if re.search(rf"\bfrom {table}\b", s)]
    assert len(found) == 1, statements.seen
    return found[0]


def test_a_miss_reads_the_tokens_in_ascending_id_order(env, statements):
    ds_id = _make_ds(env, tokens=[("z-text", "#000001"), ("a-text", "#000002")])
    brand = statements.run(lambda: _brand_of(env, ds_id))
    assert brand.light["--ink"] == "#000001"
    sql = _one(statements, "design_system_token")
    assert re.search(r"\border by design_system_token\.id\b(?! desc)", sql), sql


def test_a_miss_reads_the_assets_in_ascending_id_order(env, statements):
    ds_id = _make_ds(env, assets=[_asset("logo", "a.png", "image/png", png_bytes()),
                                  _asset("logo", "b.png", "image/png", png_bytes(4, 4))])
    brand = statements.run(lambda: _brand_of(env, ds_id))
    assert brand.logo_data_url is not None
    sql = _one(statements, "design_system_asset")
    assert re.search(r"\border by design_system_asset\.id\b(?! desc)", sql), sql
