"""The retained identity ledger: every bundle a persisted release may name (#271).

Persisted Graph Releases name a protected-assembly bundle and a schema contract by
identity.  Once the compatibility runtime is gone, these code-owned bundles are
the only way such a release is runnable, so removing one strands every release
that names it.  The ledger below is written as literals (C44; epic correction
C-24): it must never be imported from the code it checks.

The resolvable set must be a superset of the ledger.  Removing a bundle turns this
RED; adding one does not, but its identity must then be appended here.
"""

from __future__ import annotations

import pytest

from src.services.agent_runtime import MODEL_DRIVEN_AGENT_KEYS
from src.services.agent_schema_registry import (
    HISTORICAL_SCHEMA_CONTRACT_BUNDLES,
    SCHEMA_CONTRACT_BUNDLES,
    AgentSchemaRegistry,
)
from src.services.agent_schema_types import SchemaContractIdentity, SchemaOverlay
from src.services.graph_definition_manifest import ContentIdentity
from src.services.prompt_assembler import PromptAssembler

PROTECTED_ASSEMBLY_LEDGER = {
    (1, "e4ff3d6197ea926de2a4b7445c57a1d8b7cb906453ad76345ffd0666a0976852"),
    (2, "fb651a0d28276a0daf7b0db09f2648eb6b50d9429a7100cfaf69e3fc2b08592a"),
    (2, "4e9e32ab3554202474ec4ebae486f6007b4c455a5cef78341d0f1e9ba200b41d"),
    (2, "cb940ea3b990e12483eb660aca60f624e45711f4bcde6679ea928ae3391d3854"),
}

SCHEMA_CONTRACT_LEDGER = {
    ("architect", 1, "a03440e5a8578cf3ced4fd1e83219466ccb0abb5f3d7b04f7836fefd4423fafd"),
    ("data_analyst", 1, "610545fe1d094f2544a5c602c2ebb45f542b813bf47e347e96ba7e22a6bfc281"),
    ("builder", 1, "fc4bd6a9020b228a79cc0d933066478225947605916e05bd6f44ba7eccc82387"),
    ("build_reviewer", 1, "50963d37738f8c97b12caa7688d282d3174a1e0c5e3606c8ec7a73c5ae50c70d"),
    ("fixer", 1, "7a4e984c602d16ea73c2f5f3f26ac385c440527001fa14b1cfb5c1245de12297"),
    ("fix_reviewer", 1, "31ff0a6d02cefb7db4cd2c499b4e7905fdadcda789c658e1c7605cdde01020df"),
    ("deck_reviewer", 1, "56c7ce141e07a70fc2c57f614e915ebb9e3914d24b3c11057401c4cc1c637467"),
    ("architect", 2, "a03aefb1735275226fe58c2edd04605e7f4126710c7023caf0e676126fbf4122"),
    ("data_analyst", 2, "0543006dd98d1d84dc72c1f9b918a97daa93a3020d31e3557b2af8a91715b6c5"),
    ("builder", 2, "65f29cb9774f96f131dba7dfe48ff04b8775dc0960f95a3c6efc19f326ba6aad"),
    ("build_reviewer", 2, "20f69d5e65e0b94d4401b0645d16f8b238acd8b4571f9ce184b9d7d9956fc6b1"),
    ("fixer", 2, "a77a9896705534109179e75a542eec212dbb25fd78582dff256d6b6c976a6143"),
    ("fix_reviewer", 2, "bbe6bf025d5c2e5dcbe1c23db029caff425890602f7e3819c6472c46e7fdfd99"),
    ("deck_reviewer", 2, "c466043b24678ceef8c80d3707f7e80672275415a8b1c0e4385f94bfea7104d3"),
    ("architect", 1, "9704af4e9213f942104f449f09b66e41461cc774c7bfdd47e8c86a25b53b6285"),
    ("architect", 2, "39ed9e91b3640ded4f2859c074db3d6a8f24c14dff49f7011e590b7473956da9"),
    ("architect", 1, "9f090efe370a30b17779dcae11125b3645cb16153f2ef5c2dd234bf7c5f6970e"),
    ("architect", 2, "9d83be8d41cae5550012e7a32c83f126ce38fb70965c46f749f53c8032102132"),
    ("architect", 1, "ba70181315fea46e5eed33f7afefbce3d60ea6ce2e98c7cf655a7c5a4a2ad7ab"),
    ("architect", 2, "0db6fdaf0cec0c6dd2d1b0442c76eb3e41ff54834dd9975e7553a33d37480725"),
    ("architect", 1, "4b2a1c2441a66ac659a3bc3cc978b8f37cfde9c347a56e754cdc4c254f5cd274"),
    ("architect", 2, "2154fe15616ac5923b3e1f3b663f068f2bcdd1e6bdd7518382d135d1bd3fd3b4"),
}

#: The one live digest per ``(role, version)``; every other ledger row is historical.
LIVE_SCHEMA_CONTRACT_DIGESTS = {
    ("architect", 1): "4b2a1c2441a66ac659a3bc3cc978b8f37cfde9c347a56e754cdc4c254f5cd274",
    ("data_analyst", 1): "610545fe1d094f2544a5c602c2ebb45f542b813bf47e347e96ba7e22a6bfc281",
    ("builder", 1): "fc4bd6a9020b228a79cc0d933066478225947605916e05bd6f44ba7eccc82387",
    ("build_reviewer", 1): "50963d37738f8c97b12caa7688d282d3174a1e0c5e3606c8ec7a73c5ae50c70d",
    ("fixer", 1): "7a4e984c602d16ea73c2f5f3f26ac385c440527001fa14b1cfb5c1245de12297",
    ("fix_reviewer", 1): "31ff0a6d02cefb7db4cd2c499b4e7905fdadcda789c658e1c7605cdde01020df",
    ("deck_reviewer", 1): "56c7ce141e07a70fc2c57f614e915ebb9e3914d24b3c11057401c4cc1c637467",
    ("architect", 2): "2154fe15616ac5923b3e1f3b663f068f2bcdd1e6bdd7518382d135d1bd3fd3b4",
    ("data_analyst", 2): "0543006dd98d1d84dc72c1f9b918a97daa93a3020d31e3557b2af8a91715b6c5",
    ("builder", 2): "65f29cb9774f96f131dba7dfe48ff04b8775dc0960f95a3c6efc19f326ba6aad",
    ("build_reviewer", 2): "20f69d5e65e0b94d4401b0645d16f8b238acd8b4571f9ce184b9d7d9956fc6b1",
    ("fixer", 2): "a77a9896705534109179e75a542eec212dbb25fd78582dff256d6b6c976a6143",
    ("fix_reviewer", 2): "bbe6bf025d5c2e5dcbe1c23db029caff425890602f7e3819c6472c46e7fdfd99",
    ("deck_reviewer", 2): "c466043b24678ceef8c80d3707f7e80672275415a8b1c0e4385f94bfea7104d3",
}


def test_the_ledger_covers_every_role_at_both_schema_versions():
    assert {(role, version) for role, version, _ in SCHEMA_CONTRACT_LEDGER} == {
        (role, version) for role in MODEL_DRIVEN_AGENT_KEYS for version in (1, 2)
    }
    assert set(LIVE_SCHEMA_CONTRACT_DIGESTS) == {
        (role, version) for role in MODEL_DRIVEN_AGENT_KEYS for version in (1, 2)
    }
    assert {
        (role, version, digest) for (role, version), digest in LIVE_SCHEMA_CONTRACT_DIGESTS.items()
    } <= SCHEMA_CONTRACT_LEDGER


@pytest.mark.parametrize(("version", "digest"), sorted(PROTECTED_ASSEMBLY_LEDGER))
def test_each_retained_protected_assembly_resolves(version, digest):
    bundle = PromptAssembler().resolve_bundle(ContentIdentity(version=version, digest=digest))
    assert (bundle.identity.version, bundle.identity.digest) == (version, digest)


@pytest.mark.parametrize(("role", "version", "digest"), sorted(SCHEMA_CONTRACT_LEDGER))
def test_each_retained_schema_contract_resolves(role, version, digest):
    registry = AgentSchemaRegistry()
    identity = SchemaContractIdentity(role, version, digest)
    live = registry.identity_for(role, version)
    if digest == LIVE_SCHEMA_CONTRACT_DIGESTS[(role, version)]:
        assert live == identity
    else:
        assert live != identity
    composed = registry.compose(role, identity, SchemaOverlay())
    assert composed.model is not None


def test_the_resolvable_bundles_are_a_superset_of_the_ledger():
    resolvable_protected = set(PromptAssembler()._bundles)
    assert PROTECTED_ASSEMBLY_LEDGER <= resolvable_protected

    resolvable_schema = {
        (bundle.identity.agent_key, bundle.identity.version, bundle.identity.digest)
        for bundle in (
            *SCHEMA_CONTRACT_BUNDLES.values(),
            *HISTORICAL_SCHEMA_CONTRACT_BUNDLES.values(),
        )
    }
    assert SCHEMA_CONTRACT_LEDGER <= resolvable_schema
