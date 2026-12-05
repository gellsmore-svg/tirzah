# Tirzah development

For IOMR/SCL authoring, review, release preparation or implementing work based on
the product model, load the repository's
[model boundary skill](.agents/skills/tirzah-iomr-boundary/SKILL.md) and read
[`meta/iomr-boundary.json`](meta/iomr-boundary.json) before proposing a change.

Tirzah Engine is the running memory system. The Tirzah Product Model is a
build-time specification. No ordinary Tirzah operation depends on IOMR
availability, SCL, approval status or a model checkpoint. Do not infer a runtime
dependency from model or release governance. Keep caller scope, provenance and
source-revision safeguards in the engine. Changes to the execution boundary
require explicit architectural review, not an ordinary model edit.

For implementation work on the combined Codex development branch, start with
[the Codex development handoff](docs/iomr-alpha/codex-development.md).
