"""Review-time IOMR dependency preflight; never imported by Tirzah Engine."""

import argparse
import json
from pathlib import Path
import re
import tomllib


PHASES = {"design", "build", "test", "release", "runtime"}
TARGETS = {"iomr-model", "scl-tooling", "model-approval", "model-checkpoint"}
USES = {"build-time-specification", "runtime-interpreted"}


class BoundaryError(ValueError):
    """The review is incomplete or conflicts with the declared boundary."""


def mapping(value, field):
    if not isinstance(value, dict):
        raise BoundaryError(f"{field} must be an object")
    return value


def label(value, field):
    if not isinstance(value, str) or not value.strip():
        raise BoundaryError(f"{field} must be a non-empty string")
    return value


def listed(value, field):
    if not isinstance(value, list):
        raise BoundaryError(f"{field} must be an explicit list")
    return value


def preflight(root, context, request):
    declaration = mapping(json.loads((root / "meta/iomr-boundary.json").read_text()), "boundary")
    if type(declaration.get("schemaVersion")) is not int or declaration["schemaVersion"] != 1:
        raise BoundaryError("unsupported boundary schema version")
    product = mapping(declaration.get("product"), "product")
    model = mapping(declaration.get("productModel"), "productModel")
    project_id = label(product.get("projectId"), "product.projectId")
    model_id = label(model.get("id"), "productModel.id")
    use = label(model.get("use"), "productModel.use")
    if use not in USES:
        raise BoundaryError("model use must be explicitly established before proceeding")
    if model.get("manifest") != "imk.json" or model.get("revisionSource") != "scl:get_context:model_revision":
        raise BoundaryError("unsupported model manifest or revision source")
    manifest = mapping(json.loads((root / "imk.json").read_text()), "SCL manifest")

    context = mapping(context, "SCL context")
    request = mapping(request, "review request")
    revision = context.get("model_revision")
    if context.get("status") != "ok" or not isinstance(revision, str) or not re.fullmatch(r"[a-f0-9]{64}", revision):
        raise BoundaryError("successful SCL get_context with a full model_revision is required")
    data = mapping(context.get("data"), "SCL context data")
    metamodel = mapping(data.get("metamodel"), "SCL metamodel")
    if (data.get("model_location") != manifest.get("model")
            or metamodel.get("name") != manifest.get("metamodel")
            or metamodel.get("version") != manifest.get("metamodelVersion")):
        raise BoundaryError("SCL context and project manifest disagree")
    project_ids = {mapping(v, "SCL project").get("id") for v in listed(data.get("projects"), "SCL projects")}
    if project_id not in project_ids or request.get("productId") != project_id or request.get("modelId") != model_id:
        raise BoundaryError("declared project, SCL context and request identities must agree")
    if request.get("expectedModelRevision") != revision:
        raise BoundaryError("review request has a missing or stale model revision")

    allowed = set()
    for item in listed(model.get("runtimeConsumers"), "runtimeConsumers"):
        item = mapping(item, "runtime consumer")
        target = label(item.get("target"), "runtime consumer target")
        if target not in TARGETS:
            raise BoundaryError("unknown declared runtime target")
        entry = (label(item.get("executable"), "runtime executable"), target,
                 label(item.get("authority"), "reviewed architecture reference"))
        if entry in allowed:
            raise BoundaryError("duplicate runtime declaration")
        allowed.add(entry)
    if (use == "build-time-specification" and allowed) or (use == "runtime-interpreted" and not allowed):
        raise BoundaryError("model use and declared runtime consumers disagree")

    changes = listed(request.get("dependencyChanges"), "dependencyChanges")
    for change in changes:
        change = mapping(change, "dependency change")
        phase = label(change.get("phase"), "phase")
        target = label(change.get("target"), "target")
        executable = label(change.get("executable"), "executable")
        label(change.get("reason"), "reason")
        if phase not in PHASES or target not in TARGETS:
            raise BoundaryError("unknown dependency phase or target")
        if phase == "runtime":
            if use != "runtime-interpreted":
                raise BoundaryError(f"{executable} cannot depend on {target} at runtime: model is build-time only")
            authority = label(change.get("authority"), "reviewed architecture reference")
            if (executable, target, authority) not in allowed:
                raise BoundaryError(f"runtime dependency for {executable} and {target} is not explicitly declared")

    if product.get("releaseVersionSource") != "pyproject.toml#project.version":
        raise BoundaryError("unsupported engine release source")
    release = tomllib.loads((root / "pyproject.toml").read_text())["project"]["version"]
    return {
        "status": "boundary_pass",
        "product": {"id": project_id, "name": label(product.get("name"), "product.name"), "release": release},
        "productModel": {"id": model_id, "name": label(model.get("name"), "productModel.name"),
                         "revision": revision, "use": use},
        "metamodel": {"name": metamodel["name"], "version": metamodel["version"]},
        "dependencyChangesChecked": len(changes),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--context", type=Path, required=True, help="JSON envelope from SCL get_context")
    parser.add_argument("--request", type=Path, required=True)
    args = parser.parse_args()
    try:
        result = preflight(args.root, json.loads(args.context.read_text()), json.loads(args.request.read_text()))
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(json.dumps({"status": "boundary_rejected", "reason": str(error)}))
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
