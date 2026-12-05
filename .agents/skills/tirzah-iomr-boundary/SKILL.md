---
name: tirzah-iomr-boundary
description: Use before Tirzah IOMR or SCL modelling, model review, release preparation, or implementing an IOMR-driven change that might affect the running memory engine.
---

# Tirzah IOMR boundary preflight

This is a repository-local adapter to the upstream
[SCL intent-modelling skill at 739ce93d](https://github.com/gellsmore-svg/SCL/blob/739ce93db531e84b4692f6a4f5455c427917cdd5/.kiro/skills/intent-modelling/SKILL.md).
Read that pinned skill for the SCL workflow when doing model authoring; do not
copy it into a competing local procedure. If it cannot be read, report the
limitation before performing a model mutation. Use the semantic tooling for
ordinary authoring; do not treat review, validation and approval as synonyms.

1. Read `meta/iomr-boundary.json` and obtain live context:
   `scl --root . api get_context --json '{}'`. Before proposing a change, name the
   product, whole product model, exact SCL model revision, metamodel and phase.
   Use *interaction model* for an individual SCL `Model` record. Do not substitute
   a Git commit, SCL package version or engine release for the model revision.
2. Classify each new or altered dependency on model data, SCL, model approval or
   a checkpoint. If an already running engine would read it, call it, wait
   for it or refuse an operation without it, the phase is `runtime`, even if
   the proposal describes it as release governance. Calling or checking it in
   authoring, build, test or release tooling is a different phase.
3. Record those dependencies in a review request and run the checked preflight
   described in `docs/iomr-alpha/model-boundary.md`; pass an explicit empty
   list only if none changed. Review the list against the actual proposal:
   it is structured input, not an automatic scanner. If rejected, do not add
   the runtime dependency to the graph or code. Surface it as a separate
   architecture decision and wait for explicit review. If a declaration or
   current revision is missing, establish it before proceeding; do not assume
   runtime use.
4. A pass only checks the declared boundary. It does not validate the full
   model, prove implementation, authorise a change, or grant release approval.
   Continue with the upstream modelling workflow and the relevant tests.

Normal data-plane authorisation and source-revision integrity are in scope for
Tirzah Engine. They are not IOMR execution or approval dependencies.
