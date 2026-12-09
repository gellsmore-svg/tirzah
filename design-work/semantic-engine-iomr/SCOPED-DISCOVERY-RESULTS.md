# Scoped discovery experiment

The new `SemanticEngine.latest` and `list_latest` methods return exact
references for source, entity, contract and assertion keys. Both apply today's
grants and validate the complete dependency closure using one snapshot. A
denied root is removed before applying the visible bound. Direct lookup raises
the same `Unavailable` for absent and denied results. Listing returns an empty
tuple if the scope is unavailable. The existing mapping read/active contract
continues to supply selected projections.

The namespace fixture now verifies G2 behavior on JSON and real MongoDB,
including a denied assertion whose dependencies cross scopes, revocation,
reopen and access to historical definitions by exact reference. The three
semantic suites reported 73 passed, 20 skipped and 12 expected failures.
The reserved G1 and cross-model strict controls remain visible. Listing scans
the bounded loaded state and does not establish scalable indexed discovery.

```sh
python -m pytest -q tests/test_semantic_model_namespaces_experiment.py \
  tests/test_semantic_engine_experiment.py tests/test_semantic_segmented_store_experiment.py
```

Compatible SCL main 43cc3498f4f9282beab76a14ded3b5e464e2609a validated
proposal revision `7bb4bdc88ad0eb0bc8591f2e636cd8e15166beb84875c7aa9acae352373e47a6`
with zero findings. Contract namespaces and pinning, typed revisioned
attributes, host-attested speaker, paged storage indexes and durable work
ownership remain open.
