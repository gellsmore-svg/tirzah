# Product model identity and execution boundary

| Name | Meaning | Version or identity |
| --- | --- | --- |
| Tirzah Engine | The running memory engine | Package release in `pyproject.toml` |
| Tirzah Product Model | The complete IOMR product specification | Stable ID `tirzah-product-model`; exact snapshot is SCL's full `model_revision` |
| Interaction model | A `Model` record describing one interaction within the specification | Its record ID at a specified product-model revision |
| `iomr-evolved` | Metamodel the specification conforms to | Metamodel version from `imk.json`, currently 2.0.0 |
| SCL | Tooling that reads, validates and changes the specification | Installed tool version or pinned source revision |

For conversation, abbreviate an exact revision as **Tirzah Product Model · draft
`b7d3d46d`** (example only). Use the full live digest in machine requests.
A human release label is optional and is not the engine version.

The pilot declaration is [`meta/iomr-boundary.json`](../../meta/iomr-boundary.json),
not a new SCL schema or runtime configuration. **Tirzah's model use is
`build-time-specification`**: authoring and build/test/release tools may
consume it. The running engine does not depend on the model, SCL, approval or
a checkpoint. Engine-side source access, provenance and stale-reference
behaviour are unaffected. For a different product that genuinely interprets
a model, `runtime-interpreted` requires an explicit executable, dependency
target and reviewed architecture reference for each runtime use.

## Run the pilot check

From the repo root, set a scratch directory and save SCL's context:

```sh
scratch=$(mktemp -d)
scl --root . api get_context --json '{}' > "$scratch/context.json"
```

Save the review request as `"$scratch/request.json"`. The example below
shows a release-only dependency. Replace the example digest with the full
`model_revision` from the context:

```json
{
  "productId": "project-tirzah",
  "modelId": "tirzah-product-model",
  "expectedModelRevision": "REPLACE_WITH_FULL_SCL_MODEL_REVISION",
  "dependencyChanges": [
    {
      "phase": "release",
      "target": "model-approval",
      "executable": "release review job",
      "reason": "Pin the approved specification revision in release evidence."
    }
  ]
}
```

Use an explicit empty list if no relevant dependency changes. The accepted
phases are `design`, `build`, `test`, `release` and `runtime`. The dependency
targets are `iomr-model`, `scl-tooling`, `model-approval` and `model-checkpoint`.
Actual runtime use must include an `authority` matching the declaration.

```sh
python3 scripts/iomr_boundary.py --context "$scratch/context.json" --request "$scratch/request.json"
python3 -m unittest tests.test_iomr_boundary
```

A passing check confirms the **reported** dependency changes conform to the
declaration. The reviewer still checks the report against the proposed change;
there is no automatic semantic scan, verification of ADR signatures or release
approval. The check uses the CLI context file prepared for this review and does
not authenticate it or protect against a deliberately substituted file. Re-run
context and the check after a rebase. In Codex, load the local
`tirzah-iomr-boundary` skill, which routes modelling to the pinned upstream SCL
skill. No global assistant configuration or SCL core change is required for
this pilot.
