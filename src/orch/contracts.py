"""Strict Markdown contracts, approval hashing and portable path rules for every stage."""
from __future__ import annotations

import hashlib
import json
import re
import types
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, ClassVar, Literal, Union, get_args, get_origin

import yaml
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    PrivateAttr,
    ValidationError,
    field_validator,
    model_validator,
)

ERROR_CATEGORIES = (
    "validation",
    "approval_required",
    "infrastructure",
    "check",
    "conflict",
    "interrupted",
)

# The four canonical writable lifecycle statuses (plan section 4). The two
# legacy values ``open`` and ``resolved`` remain accepted because version-one
# run state must load and render without a silent rewrite. New transitions only
# write canonical values.
LIFECYCLE_STATUSES = ("pending", "in_repair", "finished", "escalated")
LifecycleStatus = Literal["pending", "in_repair", "finished", "escalated"]
# One status field is authoritative for every schema version. The union keeps
# historical version-one values parseable while new code writes canonical
# lifecycle values.
IssueStatus = Literal["pending", "in_repair", "finished", "escalated", "open", "resolved"]
LEGACY_STATUS_LIFECYCLE: dict[str, LifecycleStatus] = {
    "open": "pending",
    "resolved": "finished",
}
STATE_SCHEMA_VERSION = 2
SUPPORTED_STATE_SCHEMA_VERSIONS = (1, STATE_SCHEMA_VERSION)
REVIEW_APPLICATION_OPERATION = "review-application:"
EVIDENCE_CLASSIFICATIONS = ("verified", "recomputed_unbound", "unverifiable", "conflict")


class OrchestratorError(Exception):
    """Base for domain errors carrying a stable category for workflow routing."""

    category: ClassVar[str] = "validation"


class ContractError(OrchestratorError, ValueError):
    """A file or argument cannot be trusted as a protocol input."""

    category = "validation"


class ApprovalRequiredError(OrchestratorError, ValueError):
    """Approved inputs changed; the human must approve again before dispatch."""

    category = "approval_required"


class InfrastructureError(OrchestratorError, ValueError):
    """A tool, path or environment failure outside agent judgment."""

    category = "infrastructure"


class CheckError(OrchestratorError, ValueError):
    """A deterministic check failed and must return evidence to its owner."""

    category = "check"


class ConflictError(OrchestratorError, ValueError):
    """A recorded git conflict awaiting conflict resolution."""

    category = "conflict"


class InterruptedError(OrchestratorError, ValueError):
    """A pause, abort, cancellation or timeout stopped the unit of work."""

    category = "interrupted"


class LifecycleTransitionError(ContractError):
    """An issue lifecycle transition is not listed or its guard does not hold.

    Raised before any mutation, so a refused transition never leaves a partial
    status or counter change behind.
    """


class UnverifiableEvidenceError(ContractError):
    """Authoritative consumption was requested without complete provenance."""


class EvidenceConflictError(ConflictError):
    """Retained evidence contradicts itself; affected work must stop."""


def error_category(exc: BaseException) -> str:
    """Classify any raised error into the frozen category set.

    Taxonomy errors self-describe. Classes owned by other modules are mapped
    first because they import this module first and may inherit a taxonomy
    base with a different category. ``workflow.Escalation`` is a control-flow
    signal the reducer handles directly; if classified here it falls back to
    infrastructure.
    """
    import asyncio
    import builtins

    from orch import git_ops, workflow

    if isinstance(exc, git_ops.GitConflict):
        return "conflict"
    if isinstance(exc, workflow.ApprovalRequired):
        return "approval_required"
    category = getattr(exc, "category", None)
    if isinstance(category, str) and category in ERROR_CATEGORIES:
        return category
    if isinstance(exc, (asyncio.CancelledError, TimeoutError, KeyboardInterrupt,
                        builtins.InterruptedError, InterruptedError)):
        return "interrupted"
    if isinstance(exc, (OSError, RuntimeError)):
        return "infrastructure"
    if isinstance(exc, ValueError):
        return "validation"
    return "infrastructure"


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True)


class UniqueLoader(yaml.SafeLoader):
    pass


def _mapping(loader, node, deep=False):
    result = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if not isinstance(key, str) or key in result:
            raise ContractError("Duplicate or non-string YAML key")
        result[key] = loader.construct_object(value_node, deep=deep)
    return result


UniqueLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _mapping)


@dataclass(frozen=True)
class _LocNode:
    """What one error-location component is allowed to name."""

    models: tuple[type[BaseModel], ...] = ()
    kind: str = "opaque"
    child: _LocNode | None = None


_UNRECOGNIZED_FIELD = "<unrecognized field>"


def _loc_node(annotation) -> _LocNode:
    """Describe the models, sequence or mapping a location component indexes.

    Only names the schema declares are safe to print. Mapping keys and any
    component the schema does not declare come from the input document, so the
    traversal reports them as unrecognized instead of echoing them.
    """
    while get_origin(annotation) is Annotated:
        annotation = get_args(annotation)[0]
    origin = get_origin(annotation)
    if origin is None:
        if isinstance(annotation, type) and issubclass(annotation, BaseModel):
            return _LocNode((annotation,), "model")
        return _LocNode()
    if origin in (Union, types.UnionType):
        models = tuple(model for member in get_args(annotation)
                       for model in _loc_node(member).models)
        return _LocNode(models, "model" if models else "opaque")
    arguments = get_args(annotation)
    if origin in (list, set, frozenset, tuple, Sequence):
        child = _loc_node(arguments[0]) if arguments else None
        return _LocNode((), "sequence", child)
    if origin in (dict, Mapping):
        child = _loc_node(arguments[1]) if len(arguments) == 2 else None
        return _LocNode((), "mapping", child)
    return _LocNode()


def _render_location(root: _LocNode, loc) -> str:
    """Render a location using declared field names and integer indices only."""
    if not loc:
        return "<root>"
    node = root
    rendered: list[str] = []
    for part in loc:
        if isinstance(part, int) and not isinstance(part, bool):
            rendered.append(str(part))
            node = node.child if node.kind == "sequence" and node.child else _LocNode()
            continue
        if node.kind == "mapping":
            rendered.append(_UNRECOGNIZED_FIELD)
            node = node.child or _LocNode()
            continue
        found: _LocNode | None = None
        if node.kind == "model" and isinstance(part, str):
            for model in node.models:
                field = model.model_fields.get(part)
                if field is not None:
                    found = _loc_node(field.annotation)
                    break
        if found is None:
            rendered.append(_UNRECOGNIZED_FIELD)
            node = _LocNode()
        else:
            rendered.append(part)
            node = found
    return ".".join(rendered)


def validation_detail(exc: ValidationError, schema: type[BaseModel] | None = None) -> str:
    """Describe schema failures by safe field location and error type only.

    Pydantic's rendered exception includes ``input_value``, which can contain
    credentials, webhook URLs or other sensitive front-matter or TOML values,
    and its location carries the offending mapping key for extra fields and for
    mapping entries. Never render the raw exception or a location component the
    schema does not declare; callers prefix the affected file.
    """
    root = _loc_node(schema) if schema is not None else _LocNode()
    parts: list[str] = []
    for error in exc.errors(include_url=False, include_context=False,
                            include_input=False):
        location = _render_location(root, error.get("loc", ()))
        parts.append(f"{location}: {error.get('type', 'invalid')}")
    return "; ".join(parts) or "invalid value"


def yaml_error_detail(exc: yaml.YAMLError) -> str:
    """Report parser location using numeric marks, never parser prose or source."""
    mark = getattr(exc, "problem_mark", None) or getattr(exc, "context_mark", None)
    line = getattr(mark, "line", None)
    column = getattr(mark, "column", None)
    if type(line) is int and type(column) is int and line >= 0 and column >= 0:
        return f"invalid YAML front matter (line {line + 1}, column {column + 1})"
    return "invalid YAML front matter"


def read_markdown(path: Path, schema: type[BaseModel]) -> tuple[BaseModel, str]:
    """Parse front matter strictly and enforce schema-specific body requirements."""
    text = path.read_text(encoding="utf-8-sig")
    match = re.fullmatch(r"---\r?\n(.*?)\r?\n---(?:\r?\n|$)(.*)", text, re.DOTALL)
    if not match:
        raise ContractError(f"{path}: expected YAML front matter")
    try:
        data = yaml.load(match[1], Loader=UniqueLoader)
        if not isinstance(data, dict):
            raise ContractError("Front matter must be a mapping")
        value = schema.model_validate(data)
    except ValidationError as exc:
        raise ContractError(f"{path}: invalid contract: {validation_detail(exc, schema)}") from exc
    except yaml.YAMLError as exc:
        raise ContractError(f"{path}: {yaml_error_detail(exc)}") from exc
    except ContractError as exc:
        raise ContractError(f"{path}: {exc}") from exc
    except (ValueError, TypeError) as exc:
        raise ContractError(f"{path}: invalid YAML front matter") from exc
    body = match[2]
    for heading in REQUIRED_BODY_SECTIONS.get(schema, ()):
        if heading not in body:
            raise ContractError(f"{path}: body must include a '{heading}' section")
    return value, body


def write_markdown(path: Path, value: BaseModel, body: str = "") -> None:
    from orch.store import atomic_write
    # A feature file contains explicit overrides, not an expansion of inherited
    # global defaults. Expanding null role models/default limits would erase them.
    values = value.model_dump(mode="json", exclude_unset=isinstance(value, FeatureSpec))
    header = yaml.safe_dump(values, sort_keys=False)
    atomic_write(path, f"---\n{header}---\n{body}")


def safe_relative(value: str) -> str:
    if not value or "\\" in value or ":" in value or value.startswith("/"):
        raise ValueError(f"Expected portable repository-relative path: {value!r}")
    if any(p in ("", ".", "..") for p in value.split("/")):
        raise ValueError(f"Unsafe relative path: {value!r}")
    return value


def within(root: Path, relative: str) -> Path:
    path = root / safe_relative(relative)
    if not path.resolve().is_relative_to(root.resolve()):
        raise ContractError(f"Path escapes {root}: {relative}")
    return path


def matches(path: str, pattern: str) -> bool:
    """Anchored portable globs; ** includes zero or more directory components."""
    safe_relative(path)
    safe_relative(pattern)
    parts = pattern.split("/")
    expression = ""
    for i, part in enumerate(parts):
        if part == "**":
            expression += ".*" if i == len(parts) - 1 else "(?:[^/]+/)*"
        else:
            expression += re.escape(part).replace(r"\*", "[^/]*").replace(r"\?", "[^/]")
            if i < len(parts) - 1:
                expression += "/"
    return re.fullmatch(expression, path) is not None


def scopes_overlap(a: str, b: str) -> bool:
    # Reject ambiguous wildcard intersections conservatively rather than permitting collisions.
    def prefix(pattern):
        result = []
        for component in pattern.casefold().split("/"):
            if "*" in component or "?" in component:
                break
            result.append(component)
        return tuple(result)
    pa, pb = prefix(a), prefix(b)
    return pa[:len(pb)] == pb or pb[:len(pa)] == pa


class Limits(StrictModel):
    max_repair_attempts: int = Field(default=3, ge=1)
    max_review_rounds: int = Field(default=3, ge=1)
    max_reassignments: int = Field(default=1, ge=0, le=1)
    max_failed_repairs_per_assignment: int = Field(default=2, ge=1)
    max_issue_depth: int = Field(default=2, ge=0, le=2)
    worker_timeout_min: float = Field(default=45, gt=0)
    max_runtime_min: float = Field(default=480, gt=0)
    max_infrastructure_retries: int = Field(default=2, ge=0)
    concurrency: int = Field(default=4, ge=1, le=4)


# Unicode category Cc: ASCII C0 controls, DEL and the C1 range. Rejected so a
# stored preference cannot inject terminal escapes, split log lines or corrupt
# TOML/Markdown rendering.
_CONTROL_CHARACTERS = re.compile(r"[\x00-\x1f\x7f-\x9f]")


def preference_value(value: str | None, field: str) -> str | None:
    """Validate a user-supplied model or reasoning preference verbatim.

    Values stay exactly as supplied: no trimming, case changes or catalog
    lookups. Reject empty/whitespace-only strings and Unicode control
    characters so persisted settings cannot corrupt TOML, logs or Markdown.
    ``inherit`` is reserved for the replacement clearing command and is never
    a stored reasoning value.
    """
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a nonempty, non-whitespace string")
    if _CONTROL_CHARACTERS.search(value):
        raise ValueError(f"{field} must not contain control characters")
    if field == "reasoning" and value == "inherit":
        raise ValueError("inherit is reserved for clearing a replacement reasoning override")
    return value


class ModelSpec(StrictModel):
    model: str = Field(min_length=1)
    reasoning: str | None = None
    # Optional configured adapter; absent keeps the historical role default
    # (planner codex, other ordinary roles opencode).
    adapter: Literal["codex", "opencode"] | None = None

    @field_validator("model")
    @classmethod
    def model_value(cls, value):
        return preference_value(value, "model")

    @field_validator("reasoning")
    @classmethod
    def reasoning_value(cls, value):
        return preference_value(value, "reasoning")


class ReplacementModel(StrictModel):
    """A replacement reuses the worker model and may override only its reasoning."""

    inherit: Literal["worker"] = "worker"
    reasoning: str | None = None
    adapter: Literal["codex", "opencode"] | None = None

    @field_validator("reasoning")
    @classmethod
    def reasoning_value(cls, value):
        return preference_value(value, "reasoning")


class RoleModels(StrictModel):
    planner: ModelSpec | None = None
    worker: ModelSpec | None = None
    code_reviewer: ModelSpec | None = None
    docs_reviewer: ModelSpec | None = None
    conflict_resolver: ModelSpec | None = None
    # Round-three roles are explicit optional overrides. Absent, they inherit
    # the code-reviewer defaults, so the six-role preference surface is unchanged.
    investigator: ModelSpec | None = None
    final_impact: ModelSpec | None = None
    replacement: ReplacementModel = Field(default_factory=ReplacementModel)

    @staticmethod
    def default_adapter(role: str) -> Literal["codex", "opencode"]:
        return "codex" if role == "planner" else "opencode"

    def resolve(self, role: str) -> ModelSpec:
        """Return the effective specification without mutating configured roles."""
        if role == "replacement":
            worker = self.resolve("worker")
            # Always a fresh value: callers own the resolved replacement and the
            # ordinary worker keeps its independent reasoning setting.
            override = self.replacement.reasoning
            if override is None:
                return worker.model_copy(deep=True)
            return worker.model_copy(update={"reasoning": override}, deep=True)
        if role in {"investigator", "final_impact"} and getattr(self, role) is None:
            return self.resolve("code_reviewer")
        value = getattr(self, role, None)
        if not isinstance(value, ModelSpec):
            raise ContractError(f"Configure models.{role}.model before dispatch")
        return value.model_copy(deep=True)

    def adapter_for(self, role: str) -> Literal["codex", "opencode"]:
        """Effective adapter for a resolved role, stable for invocation identity."""
        if role == "replacement":
            explicit = self.replacement.adapter
            return explicit or self.adapter_for("worker")
        value = getattr(self, role, None)
        if role in {"investigator", "final_impact"} and value is None:
            return self.adapter_for("code_reviewer")
        explicit = getattr(value, "adapter", None)
        return explicit or self.default_adapter(role)


class FeatureSpec(StrictModel):
    _runtime_settings: dict = PrivateAttr(default_factory=dict)

    version: Literal[1] = 1
    slug: str = Field(pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
    target_project: Path
    requirement: Path
    base_branch: str = "main"
    run_mode: Literal["auto", "step"] = "auto"
    models: RoleModels = Field(default_factory=RoleModels)
    limits: Limits = Field(default_factory=Limits)
    commit_plan: bool = True
    strip_plan_on_merge: bool = False
    commit_run_history: bool = False


class WorkerSpec(StrictModel):
    id: str = Field(pattern=r"^[a-zA-Z0-9_-]+$")
    title: str
    instruction: str
    allowed_paths: list[str] = Field(min_length=1)
    depends_on: list[str] = Field(default_factory=list)
    # Selective continuation across reopen. Legacy inputs default to ``work`` so
    # an absent field never silently retains a worker.
    continuation: Literal["work", "retain_complete"] = "work"
    retained_handover: str | None = Field(default=None, min_length=1)
    reviewed_commit: str | None = Field(default=None, pattern=r"^[0-9a-f]{40}$")
    retained_content_hashes: dict[str, str] = Field(default_factory=dict)

    @field_validator("instruction")
    @classmethod
    def instruction_safe(cls, value):
        return safe_relative(value)

    @field_validator("allowed_paths")
    @classmethod
    def paths_safe(cls, values):
        seen = set()
        for value in values:
            safe_relative(value)
            if scopes_overlap(value, ".plans/**"):
                raise ValueError("Worker scopes must exclude .plans and broad parent globs")
            folded = value.casefold()
            if folded in seen:
                raise ValueError(f"Duplicate or case-colliding scope: {value}")
            seen.add(folded)
        return values

    @model_validator(mode="after")
    def retention_provenance(self):
        if self.continuation == "retain_complete":
            if not self.retained_handover:
                raise ValueError("Retained workers require a retained_handover reference")
            if not self.reviewed_commit:
                raise ValueError("Retained workers require the reviewed commit")
            if not self.retained_content_hashes:
                raise ValueError("Retained workers require retained content hashes")
        else:
            if self.retained_handover or self.reviewed_commit or self.retained_content_hashes:
                raise ValueError("Retention provenance is only valid for retain_complete workers")
        return self



class CheckSpec(StrictModel):
    name: str = Field(pattern=r"^[a-zA-Z0-9_-]+$")
    argv: list[str] | None = None
    cmd: str | None = None
    shell: Literal["bash", "pwsh"] | None = None
    timeout_seconds: float = Field(default=300, gt=0)
    applies_to: Literal["worker", "integration", "both"] = "both"

    @model_validator(mode="after")
    def command(self):
        if bool(self.argv) == bool(self.cmd):
            raise ValueError("Specify exactly one nonempty argv or cmd")
        if self.argv and not self.argv[0].strip():
            raise ValueError("argv must start with a nonempty executable")
        if self.cmd is not None and not self.cmd.strip():
            raise ValueError("cmd must not be empty or whitespace")
        if self.cmd and not self.shell:
            raise ValueError("String commands require an explicit shell")
        if self.argv and self.shell:
            raise ValueError("Shell policy applies only to cmd string commands")
        return self


class ReviewerSpec(StrictModel):
    code: str = "reviewer.md"
    docs: str = "doc-reviewer.md"

    @field_validator("code", "docs")
    @classmethod
    def relative(cls, value):
        return safe_relative(value)


class Manifest(StrictModel):
    version: Literal[1] = 1
    slug: str = Field(pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
    branch: str = Field(min_length=1)
    base_branch: str = Field(default="main", min_length=1)
    workers: list[WorkerSpec] = Field(min_length=1, max_length=4)
    reviewers: ReviewerSpec = Field(default_factory=ReviewerSpec)
    checks: list[CheckSpec] = Field(default_factory=list)
    limits: Limits = Field(default_factory=Limits)
    # Optional approved dependency record. When configured it participates in
    # approval hashing exactly like the other reviewed plan inputs.
    dependency_record: str | None = None
    # Optional approved carry-forward inventory. When configured it participates
    # in approval hashing exactly like the other reviewed plan inputs.
    carry_forward_inventory: str | None = None
    # Optional canonical Q&A record. The current runner's legacy approved_files
    # list omits standalone qa.md, so the package names it explicitly; it then
    # participates in approval hashing and its edits stop dispatch until renewed.
    qa_record: str | None = None

    @field_validator("dependency_record")
    @classmethod
    def dependency_record_path(cls, value):
        return safe_relative(value) if value is not None else None

    @field_validator("carry_forward_inventory")
    @classmethod
    def carry_forward_inventory_path(cls, value):
        return safe_relative(value) if value is not None else None

    @field_validator("qa_record")
    @classmethod
    def qa_record_path(cls, value):
        return safe_relative(value) if value is not None else None

    @model_validator(mode="after")
    def branch_is_never_a_protected_destination(self):
        if self.branch == self.base_branch or self.branch in {"main", "master"}:
            raise ValueError("Feature branch must differ from the base and never be main/master")
        if self.branch != f"feature/{self.slug}":
            raise ValueError("Feature branch must be feature/<slug>")
        return self

    @model_validator(mode="after")
    def graph_and_scopes(self):
        ids = [w.id for w in self.workers]
        if len(set(ids)) != len(ids):
            raise ValueError("Duplicate worker IDs")
        if any(len(set(worker.depends_on)) != len(worker.depends_on) for worker in self.workers):
            raise ValueError("Duplicate worker dependency")
        check_names = [check.name.casefold() for check in self.checks]
        if len(set(check_names)) != len(check_names):
            raise ValueError("Duplicate check names")
        if self.reviewers.code.casefold() == self.reviewers.docs.casefold():
            raise ValueError("Code and documentation reviewer instructions must differ")
        graph = {w.id: w.depends_on for w in self.workers}
        seen, active = set(), set()
        def visit(node):
            if node not in graph:
                raise ValueError(f"Unknown dependency: {node}")
            if node in active:
                raise ValueError("Dependency cycle")
            if node in seen:
                return
            active.add(node)
            for dep in graph[node]:
                visit(dep)
            active.remove(node)
            seen.add(node)
        for node in graph:
            visit(node)
        for i, worker in enumerate(self.workers):
            for other in self.workers[i + 1:]:
                if any(scopes_overlap(a, b) for a in worker.allowed_paths for b in other.allowed_paths):
                    raise ValueError(f"Overlapping worker scopes: {worker.id}, {other.id}")
        return self


class CheckEvidence(StrictModel):
    name: str = Field(min_length=1)
    outcome: Literal["pass", "fail", "not_run"]
    evidence: str = Field(min_length=1)

    @field_validator("evidence")
    @classmethod
    def evidence_path(cls, value):
        return safe_relative(value)


class RetainedDoc(StrictModel):
    """A retained documentation input bound to its reviewed candidate content."""

    path: str = Field(min_length=1)
    source_handover: str = Field(min_length=1)
    source_commit: str = Field(pattern=r"^[0-9a-f]{40}$")
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("path")
    @classmethod
    def path_safe(cls, value):
        return safe_relative(value)


class Handover(StrictModel):
    agent: str = Field(min_length=1, pattern=r"^[a-zA-Z0-9_-]+$")
    round: int = Field(ge=1)
    status: Literal["done", "partial", "blocked"]
    files_changed: list[str]
    docs_changed: list[str]
    checks_run: list[CheckEvidence]
    # Retained documentation is reviewed from immutable candidate content; it is
    # never re-declared as a fresh change merely to make it visible.
    retained_docs: list[RetainedDoc] = Field(default_factory=list)

    @field_validator("files_changed", "docs_changed")
    @classmethod
    def paths(cls, values):
        normalized = [safe_relative(v) for v in values]
        if any(scopes_overlap(value, ".plans/**") for value in normalized):
            raise ValueError("Worker handovers cannot report changes inside .plans")
        return normalized

    @model_validator(mode="after")
    def docs_are_declared_changes(self):
        if not set(self.docs_changed) <= set(self.files_changed):
            raise ValueError("docs_changed must be a subset of files_changed")
        changed = {path.casefold() for path in self.files_changed}
        retained = {doc.path.casefold() for doc in self.retained_docs}
        if changed & retained:
            raise ValueError(
                "Retained documentation is not a newly changed file; remove it from files_changed")
        if len(retained) != len(self.retained_docs):
            raise ValueError("Duplicate retained documentation path")
        return self


REQUIRED_BODY_SECTIONS: dict[type, tuple[str, ...]] = {
    # The plan requires this section so a fresh agent can consume the handover
    # without chat context; reviewers judge sufficiency, not the schema.
    Handover: ("## Interfaces and contracts",),
}


class Finding(StrictModel):
    id: str = Field(min_length=1)
    worker: str = Field(min_length=1)
    severity: Literal["blocker", "major", "minor"]
    action: Literal["rework_same_worker", "reassign", "escalate"]
    summary: str = Field(min_length=1)
    parent_issue_id: str | None = None
    root_issue_id: str = Field(min_length=1)
    related_workers: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def lineage_is_sane(self):
        if self.parent_issue_id == self.id:
            raise ValueError("An issue cannot be its own parent")
        if self.root_issue_id == self.id and self.parent_issue_id:
            raise ValueError("A root issue cannot declare a parent")
        return self


class Verdict(StrictModel):
    reviewer: Literal["code", "docs"]
    result: Literal["pass", "rework", "escalate"]
    # New reviewers bind their verdict to the immutable candidate they read.
    # It stays optional so historical verdicts remain parseable; acceptance
    # requires the binding unless an audited legacy recovery verifies the
    # attempt/candidate relationship from the dispatch journal instead.
    candidate_sha: str | None = Field(default=None, pattern=r"^[0-9a-f]{40}$")
    findings: list[Finding] = Field(default_factory=list)
    resolved: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def consistent(self):
        if self.result == "pass" and self.findings:
            raise ValueError("Pass cannot contain unresolved findings")
        if self.result == "rework" and not self.findings:
            raise ValueError("Rework needs actionable findings")
        ids = [f.id for f in self.findings]
        if any(not identity for identity in self.resolved):
            raise ValueError("Resolved issue IDs must not be empty")
        if len(set(ids)) != len(ids) or set(ids) & set(self.resolved):
            raise ValueError("Duplicate or inconsistently resolved findings")
        return self


class Discussion(StrictModel):
    ready: bool = Field(default=False, strict=True)
    blocking_questions: list[str] = Field(default_factory=list)


class RepairOutcome(StrictModel):
    """One actual worker repair outcome with explicit issue/assignment attribution.

    Review rounds and unsuccessful-repair counters are derived from these
    records. ``initial_work`` is ordinal zero and never consumes a repair
    allowance. An outcome is charged at most once; replaying the same review
    therefore returns the retained record instead of adding another charge.
    """

    assignment_id: str = Field(min_length=1)
    repair_ordinal: int = Field(ge=0)
    outcome: Literal["initial_work", "unsuccessful", "successful"]
    review_transaction: str = Field(min_length=1)
    reviewer_role: Literal["code", "docs"]
    charged_failed_repair: bool = False
    charged_review_round: bool = False
    evidence: list[str] = Field(default_factory=list)
    recorded_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())


class SystemCheckOutcome(StrictModel):
    """One attempt-bound deterministic system-check result.

    These records never stand in for reviewer findings. Only a check of an
    actual dispatched repair may be recorded, and its operation identity ties
    the result to the exact run, issue, assignment, repair ordinal and attempt.
    """

    operation_id: str = Field(min_length=1)
    run_id: str = Field(min_length=1)
    cycle: int = Field(ge=1)
    worker: str = Field(min_length=1)
    attempt_id: str = Field(min_length=1)
    issue_id: str = Field(min_length=1)
    assignment_id: str = Field(min_length=1)
    repair_ordinal: int = Field(ge=1)
    result: Literal["successful", "unsuccessful"]
    charged_failed_repair: bool = False
    evidence: list[str] = Field(min_length=1)
    recorded_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())

    @field_validator("evidence")
    @classmethod
    def evidence_is_non_empty(cls, value):
        if any(not isinstance(item, str) or not item.strip() for item in value):
            raise ValueError("system check evidence entries must be non-empty strings")
        return value

    @field_validator("recorded_at")
    @classmethod
    def recorded_at_utc(cls, value):
        return _utc_timestamp(value)

    @model_validator(mode="after")
    def identity_and_result_consistent(self):
        expected = ":".join((
            "system-check", self.run_id, self.issue_id, self.assignment_id,
            str(self.repair_ordinal), self.attempt_id,
        ))
        if self.operation_id != expected:
            raise ValueError(
                "system check operation_id does not match its run, issue, "
                "assignment, repair ordinal and attempt identity")
        if self.result == "successful" and self.charged_failed_repair:
            raise ValueError("a successful system check cannot charge a failed repair")
        return self


class AssignmentState(StrictModel):
    # Stable assignment identity; ``None`` is a version-one record whose
    # identity must be established by explicit migration before attribution.
    assignment_id: str | None = None
    repairs: int = Field(default=0, ge=0)
    failed_repairs: int = Field(default=0, ge=0)
    review_rounds: int = Field(default=0, ge=0)
    # Highest repair ordinal whose outcome has already been assessed by a
    # reviewer. ``None`` marks a legacy record written before this provenance
    # existed; routing normalises it from the retained counters instead of
    # charging the same repair again. The high-water mark makes a failure
    # charge idempotent across revalidation, replay and approval changes.
    assessed_repairs: int | None = Field(default=None, ge=0)
    # Exact actual-repair ordinals charged as failed. ``None`` denotes legacy
    # state that must be reconstructed from retained review transactions;
    # newly written assignments use a concrete list, including an empty one.
    failed_repair_ordinals: list[int] | None = None
    # Separately retained actual outcomes. Counters remain the routing fast
    # path; this history proves the exact attribution when a review is replayed.
    outcomes: list[RepairOutcome] = Field(default_factory=list)
    # Deterministic system-check results bound to actual repair attempts.
    # Absent legacy data loads as an empty list; historical outcomes are never
    # synthesized to make counters look explained.
    system_check_outcomes: list[SystemCheckOutcome] = Field(default_factory=list)
    started_at: str | None = None
    closed_at: str | None = None
    reason: str | None = None

    @model_validator(mode="after")
    def system_check_records_are_consistent(self):
        operation_ids = [outcome.operation_id for outcome in self.system_check_outcomes]
        if len(set(operation_ids)) != len(operation_ids):
            raise ValueError("system check outcomes repeat an operation identity")
        charged_by_review = set(self.failed_repair_ordinals or [])
        for outcome in self.system_check_outcomes:
            if outcome.assignment_id != self.assignment_id and self.assignment_id is not None:
                raise ValueError(
                    "system check outcome belongs to a different assignment")
            if outcome.repair_ordinal > self.repairs:
                raise ValueError(
                    "system check outcome claims a repair ordinal that was never dispatched")
            if outcome.charged_failed_repair and outcome.repair_ordinal in charged_by_review:
                raise ValueError(
                    "system check outcome and review outcome both charge the same "
                    "failed repair ordinal")
        return self


class LifecycleTransition(StrictModel):
    """One committed lifecycle change with its validated guard evidence."""

    issue_id: str
    from_status: LifecycleStatus
    to_status: LifecycleStatus
    guard: str = Field(min_length=1)
    evidence: list[str] = Field(default_factory=list)
    recorded_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())


class IssueState(StrictModel):
    id: str
    worker: str
    root_issue_id: str
    parent_issue_id: str | None = None
    depth: int = Field(default=0, ge=0)
    # Canonical lifecycle values are pending/in_repair/finished/escalated.
    # ``open`` and ``resolved`` are version-one historical values retained for
    # loading and rendering; transitions never write them.
    status: IssueStatus = "open"
    # Original version-one status retained by an explicit migration so
    # historical rendering never pretends the record was always canonical.
    legacy_status: str | None = None
    assignments: list[AssignmentState] = Field(
        default_factory=lambda: [AssignmentState(failed_repair_ordinals=[])])
    attempt: int = Field(default=1, ge=1)
    evidence: list[str] = Field(default_factory=list)
    summary: str = ""
    lifecycle_history: list[LifecycleTransition] = Field(default_factory=list)
    # Reviewer ownership is recorded when a finding is accepted, not inferred
    # from an issue-name prefix. ``system`` covers workflow-created check issues.
    # ``None`` is a legacy record that must be resolved from durable verdict
    # evidence before a reviewer may report or resolve it.
    owner_role: Literal["code", "docs", "system"] | None = None

    @property
    def reassignments(self) -> int:
        """Issue-level reassignment count; maximum one per issue (Q6)."""
        return len(self.assignments) - 1

    @property
    def has_repair_activity(self) -> bool:
        """Whether any assignment records repair, failure or review activity."""
        return any(assignment.repairs or assignment.failed_repairs
                   or assignment.review_rounds for assignment in self.assignments)

    @property
    def lifecycle(self) -> str:
        """Display view: canonical status, mapped historical value, or ambiguity.

        A version-one ``open`` record with repair activity cannot be classified
        as pending or in_repair from counters alone, so it renders ``ambiguous``
        rather than guessing.
        """
        if self.status in LIFECYCLE_STATUSES:
            return self.status
        if self.status == "resolved":
            return "finished"
        if self.status == "escalated":
            return "escalated"
        return "ambiguous" if self.has_repair_activity else "pending"

    def current_lifecycle(self, explicit: LifecycleStatus | None = None) -> LifecycleStatus:
        """Canonical current status, refusing an ambiguous legacy open record."""
        if explicit is not None:
            return explicit
        if self.status in LIFECYCLE_STATUSES:
            return self.status  # type: ignore[return-value]
        if self.status == "resolved":
            return "finished"
        if self.status == "escalated":
            return "escalated"
        if self.has_repair_activity:
            raise ContractError(
                f"Issue {self.id} has a legacy open status with repair activity; "
                "pending versus in_repair is ambiguous and cannot be inferred from "
                "counters. Supply an explicit compatible migration mapping."
            )
        return "pending"


class ReviewResult(StrictModel):
    """One accepted reviewer-role result bound to candidate and input evidence."""

    role: Literal["code", "docs"]
    candidate_sha: str = Field(pattern=r"^[0-9a-f]{40}$")
    evidence_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    attempt_id: str = Field(min_length=1)
    verdict_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    verdict_path: str = Field(min_length=1)
    result: Literal["pass", "rework"]
    findings: list[str] = Field(default_factory=list)
    resolved: list[str] = Field(default_factory=list)
    affected_workers: list[str] = Field(default_factory=list)
    binding: Literal["candidate-sha", "legacy-attempt"] = "candidate-sha"
    accepted_at: str = Field(min_length=1)
    transaction: str = Field(min_length=1)
    escalation: str | None = None


class TransitionGuard(StrictModel):
    """Explicit facts a caller must establish before a lifecycle transition.

    The model is intentionally inert data: no field implies another, so a
    caller cannot request a transition by asserting a generic "ready" flag.
    """

    identity_valid: bool = False
    owner_lineage_valid: bool = False
    dispatch_intent: bool = False
    dependencies_ready: bool = False
    allowance_available: bool = False
    process_ownership_known: bool = False
    subsequent_attempt: bool = False
    permitted_reassignment: bool = False
    reviewer_acceptance: bool = False
    reopening_valid: bool = False
    historical_attribution: bool = False
    remaining_work: bool = False
    stop_boundary: bool = False
    attribution_unsafe: bool = False
    explicit_escalation: bool = False
    allowance_exhausted: bool = False
    depth_stop: bool = False
    stop_rule_applicable: bool = False
    scoped_human_acceptance: bool = False
    owner_disposition: bool = False
    acceptance_evidence: bool = False
    human_continuation: bool = False
    continuation_scope: bool = False
    continuation_allowance: bool = False
    no_change_evidence: bool = False
    # Workflow-owned check issues are accepted only by deterministic check
    # evidence, never by a code/docs reviewer claiming another owner's issue.
    system_check_identity: bool = False
    system_check_evidence: bool = False


# Each rule is an alternative set of facts that all must hold. Groups are
# alternatives, so a transition with two groups may be satisfied by either.
TransitionRules = dict[tuple[LifecycleStatus, LifecycleStatus], tuple[tuple[str, ...], ...]]
TRANSITION_GUARDS: TransitionRules = {
    ("pending", "in_repair"): ((
        "identity_valid", "owner_lineage_valid", "dispatch_intent",
        "dependencies_ready", "allowance_available", "process_ownership_known",
    ),),
    ("in_repair", "in_repair"): (("subsequent_attempt",), ("permitted_reassignment",)),
    ("in_repair", "finished"): (
        ("reviewer_acceptance",),
        ("scoped_human_acceptance", "owner_disposition", "acceptance_evidence"),
    ),
    ("finished", "pending"): ((
        "reopening_valid", "historical_attribution", "remaining_work",
    ),),
    ("finished", "escalated"): (
        ("reopening_valid", "stop_boundary"),
        ("reopening_valid", "attribution_unsafe"),
    ),
    ("pending", "escalated"): (
        ("explicit_escalation",),
        ("allowance_exhausted",),
        ("depth_stop",),
        ("stop_rule_applicable",),
    ),
    ("in_repair", "escalated"): (
        ("explicit_escalation",),
        ("allowance_exhausted",),
        ("depth_stop",),
        ("stop_rule_applicable",),
    ),
    ("pending", "finished"): (
        ("scoped_human_acceptance", "owner_disposition", "acceptance_evidence"),
    ),
    ("escalated", "finished"): (
        ("scoped_human_acceptance", "owner_disposition", "acceptance_evidence"),
    ),
    ("escalated", "pending"): ((
        "human_continuation", "continuation_scope", "continuation_allowance",
    ),),
}


def _satisfied_guards(guard: TransitionGuard, rules: tuple[tuple[str, ...], ...]) -> list[str]:
    matches = []
    for rule in rules:
        if all(getattr(guard, name) for name in rule):
            matches.append("+".join(rule))
    return matches


def apply_lifecycle_transition(issue: IssueState, target: LifecycleStatus,
                               guard: TransitionGuard, *,
                               evidence: list[str] | None = None) -> LifecycleTransition:
    """Validate and commit exactly one listed lifecycle transition.

    The source status is read canonically: a legacy ``open`` record with repair
    activity is ambiguous and must be given an explicit mapping instead of
    being guessed. Every unlisted transition and unmet guard is refused before
    mutation. Counters, assignments and review history are never touched.
    """
    current = issue.current_lifecycle()
    if target not in LIFECYCLE_STATUSES:
        raise LifecycleTransitionError(f"Unknown lifecycle target: {target!r}")
    rules = TRANSITION_GUARDS.get((current, target))
    if (issue.owner_role == "system" and target == "finished"
            and current in ("pending", "in_repair")):
        # Check-owned issues are finished by deterministic check evidence;
        # this does not authorize a code/docs reviewer to resolve them.
        system_rule = ("system_check_identity", "system_check_evidence")
        rules = (rules or ()) + (system_rule,)
    if current == target:
        matches = _satisfied_guards(guard, rules or ())
        if matches:
            rule_label = matches[0]
        elif guard.no_change_evidence:
            rule_label = "same_status_no_change"
        else:
            raise LifecycleTransitionError(
                f"Issue {issue.id}: same-status entry {current} requires a listed "
                "same-status justification or validated application evidence and a "
                "no-change decision"
            )
    else:
        if rules is None:
            raise LifecycleTransitionError(
                f"Issue {issue.id}: lifecycle transition {current} -> {target} is not listed"
            )
        matches = _satisfied_guards(guard, rules)
        if not matches:
            required = " or ".join("+".join(rule) for rule in rules)
            raise LifecycleTransitionError(
                f"Issue {issue.id}: lifecycle transition {current} -> {target} requires {required}"
            )
        rule_label = matches[0]
    record = LifecycleTransition(
        issue_id=issue.id, from_status=current, to_status=target, guard=rule_label,
        evidence=list(evidence or []),
    )
    issue.status = target
    issue.lifecycle_history.append(record)
    return record


SYSTEM_ISSUE_SCOPE = ("check-*", "post-check-*", "integration-check-*")


def create_pending_issue(identity: str, worker: str, *, root_issue_id: str,
                         parent_issue_id: str | None = None, depth: int = 0,
                         owner_role: Literal["code", "docs", "system"],
                         summary: str = "", evidence: list[str] | None = None) -> IssueState:
    """Create one validated new issue in the canonical pending status.

    Creation is the ``new issue -> pending`` transition: it establishes a
    stable identity, owner and lineage and infers no dispatch. Callers must
    still pass the dispatch guard before moving to in_repair.
    """
    if not identity.strip() or not worker.strip() or not root_issue_id.strip():
        raise ContractError("A new issue requires stable identity, owner and root lineage")
    if parent_issue_id == identity:
        raise ContractError("An issue cannot be its own parent")
    if parent_issue_id is None and root_issue_id != identity:
        raise ContractError("A root issue must name itself as its root")
    if parent_issue_id is not None and root_issue_id == identity:
        raise ContractError("A derived issue cannot be its own root")
    if depth < 0:
        raise ContractError("Issue depth must not be negative")
    return IssueState(
        id=identity, worker=worker, root_issue_id=root_issue_id,
        parent_issue_id=parent_issue_id, depth=depth, status="pending",
        owner_role=owner_role, summary=summary, evidence=list(evidence or []),
        assignments=[AssignmentState(failed_repair_ordinals=[])],
    )


def create_system_issue(identity: str, worker: str, *, root_issue_id: str,
                        summary: str, evidence: list[str]) -> IssueState:
    """Create one workflow-owned check issue in the canonical pending status.

    Only the deterministic workflow owns these identities. The ownership value
    is what prevents a code or docs reviewer from later reporting or resolving
    the issue through the ordinary reviewer path.
    """
    if not evidence:
        raise ContractError(f"System issue {identity} requires deterministic check evidence")
    if not any(matches(identity, pattern) for pattern in SYSTEM_ISSUE_SCOPE):
        raise ContractError(
            f"System issue identity {identity!r} is not one of the workflow-owned check names"
        )
    return create_pending_issue(
        identity, worker, root_issue_id=root_issue_id, owner_role="system",
        summary=summary, evidence=evidence,
    )


def finish_system_issue(issue: IssueState, *, check_evidence: list[str]) -> LifecycleTransition:
    """Finish a workflow-owned check issue from deterministic check evidence."""
    if issue.owner_role != "system":
        raise LifecycleTransitionError(
            f"Issue {issue.id}: only a workflow-owned system issue may use the check path"
        )
    if not check_evidence:
        raise LifecycleTransitionError(
            f"Issue {issue.id}: finishing a check issue requires check evidence"
        )
    return apply_lifecycle_transition(
        issue, "finished",
        TransitionGuard(system_check_identity=True, system_check_evidence=True),
        evidence=list(check_evidence),
    )


class HumanDisposition(StrictModel):
    """An explicit human control action recorded with its required evidence.

    This is the only surface for escalated continuation and scoped acceptance
    or deferral. It is invoked by the workflow on behalf of a recorded human
    decision; reviewers cannot construct one implicitly.
    """

    kind: Literal["continuation", "scoped_acceptance", "deferral"]
    issue_id: str = Field(min_length=1)
    scope: str = Field(min_length=1)
    evidence: list[str] = Field(min_length=1)
    allowance_disposition: str = Field(min_length=1)
    dependencies: list[str] = Field(default_factory=list)
    deferred_stage: str | None = None

    @model_validator(mode="after")
    def deferral_is_labelled(self):
        if self.kind == "deferral" and not self.deferred_stage:
            raise ValueError("A deferral must name the approved stage it is deferred for")
        return self


def apply_human_disposition(issue: IssueState,
                            disposition: HumanDisposition) -> LifecycleTransition:
    """Apply one recorded human continuation or scoped acceptance/deferral."""
    if disposition.issue_id != issue.id:
        raise LifecycleTransitionError(
            f"Human disposition for {disposition.issue_id} cannot apply to {issue.id}"
        )
    if disposition.kind == "continuation":
        guard = TransitionGuard(
            human_continuation=True, continuation_scope=True, continuation_allowance=True,
        )
        evidence = [*disposition.evidence, f"scope:{disposition.scope}",
                    f"allowance:{disposition.allowance_disposition}"]
        if disposition.dependencies:
            evidence.extend(f"dependency:{item}" for item in disposition.dependencies)
        return apply_lifecycle_transition(issue, "pending", guard, evidence=evidence)
    guard = TransitionGuard(
        scoped_human_acceptance=True, owner_disposition=True, acceptance_evidence=True,
    )
    evidence = [*disposition.evidence, f"scope:{disposition.scope}",
                f"allowance:{disposition.allowance_disposition}"]
    if disposition.deferred_stage:
        evidence.append(f"deferred-stage:{disposition.deferred_stage}")
    return apply_lifecycle_transition(issue, "finished", guard, evidence=evidence)


class ActivityRecord(StrictModel):
    """Real dispatch/check/review/process activity, separate from counters."""

    activity_id: str = Field(min_length=1)
    kind: Literal["dispatch", "check", "review", "repair", "process", "lifecycle"]
    issue_id: str | None = None
    assignment_id: str | None = None
    attempt: int | None = Field(default=None, ge=1)
    process_ownership: Literal["known", "uncertain"] = "known"
    started_at: str | None = None
    finished_at: str | None = None
    outcome: str | None = None
    evidence: list[str] = Field(default_factory=list)


class RepairOutcomeCharge(StrictModel):
    """The accounting result of one review entry, retained with provenance."""

    issue: str
    assignment_index: int = Field(ge=0)
    assignment_id: str
    repair_ordinal: int = Field(ge=0)
    assessment: Literal[
        "initial_work", "new_failure", "superseding_failure",
        "already_charged", "already_assessed", "resolved",
    ]
    failed_repair_charged: bool
    review_round_charged: bool
    reviewer_role: Literal["code", "docs"]
    review_transaction: str
    provenance_digest: str = Field(pattern=r"^[0-9a-f]{64}$")


class ReviewerProvenance(StrictModel):
    """Mandatory reviewer identity and binding for any authoritative decision."""

    reviewer_role: Literal["code", "docs"]
    attempt_id: str = Field(min_length=1)
    candidate_sha: str = Field(pattern=r"^[0-9a-f]{40}$")
    verdict_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    evidence_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    verdict_path: str = Field(min_length=1)
    transaction: str = Field(min_length=1)
    ownership_valid: bool = False
    dispatch_evidence: bool = False
    completion_evidence: bool = False

    @classmethod
    def from_review_result(cls, result: ReviewResult) -> ReviewerProvenance:
        return cls(
            reviewer_role=result.role,
            attempt_id=result.attempt_id,
            candidate_sha=result.candidate_sha,
            verdict_sha256=result.verdict_sha256,
            evidence_digest=result.evidence_digest,
            verdict_path=result.verdict_path,
            transaction=result.transaction,
            ownership_valid=True,
            dispatch_evidence=True,
            completion_evidence=True,
        )

    @property
    def digest(self) -> str:
        return _digest(self.model_dump(mode="json"))


def _validate_repair_counters(identity: str, assignment: AssignmentState) -> None:
    """Refuse internally contradictory counters before a charge is applied."""
    if assignment.failed_repairs > assignment.repairs:
        raise ContractError(
            f"Issue {identity} records {assignment.failed_repairs} failed repairs for "
            f"{assignment.repairs} repair attempt(s); counters are inconsistent"
        )
    charged = assignment.failed_repair_ordinals
    if (charged is not None
            and (charged != sorted(set(charged))
                 or any(ordinal <= 0 or ordinal > assignment.repairs for ordinal in charged)
                 or len(charged) != assignment.failed_repairs)):
        raise ContractError(
            f"Issue {identity} has contradictory failed-repair ordinal provenance"
        )
    mark = assignment.assessed_repairs
    if mark is not None:
        if mark > assignment.repairs:
            raise ContractError(
                f"Issue {identity} assessed repair {mark} but only {assignment.repairs} "
                "attempt(s) exist"
            )
        if assignment.failed_repairs > mark:
            raise ContractError(
                f"Issue {identity} records {assignment.failed_repairs} failure(s) but only "
                f"repair outcome {mark} as assessed"
            )
        if charged and max(charged) > mark:
            raise ContractError(
                f"Issue {identity} records a failed ordinal above assessed outcome {mark}"
            )


def _require_provenance(provenance: ReviewerProvenance | None, identity: str) -> ReviewerProvenance:
    if provenance is None:
        raise UnverifiableEvidenceError(
            f"Issue {identity}: no reviewer provenance was supplied; authoritative "
            "accounting is refused and there is no weaker caller mode"
        )
    if not provenance.ownership_valid:
        raise UnverifiableEvidenceError(
            f"Issue {identity}: reviewer ownership has not been established"
        )
    if not (provenance.dispatch_evidence and provenance.completion_evidence):
        raise UnverifiableEvidenceError(
            f"Issue {identity}: dispatch and completion evidence is required for "
            "authoritative accounting"
        )
    return provenance


def assess_repair_outcome(issue: IssueState, identity: str,
                          provenance: ReviewerProvenance | None, *,
                          assignment_index: int | None = None,
                          resolved: bool = False) -> RepairOutcomeCharge:
    """Apply the once-per-repair accounting decision with mandatory provenance.

    ``resolved`` marks a passing-review disposition instead of a finding. An
    explicit older ``assignment_index`` charges the assignment that produced the
    defective repair; when the ordinal exists on more than one assignment and
    no index is supplied, attribution is ambiguous and refused before mutation.
    """
    provenance = _require_provenance(provenance, identity)
    if provenance.reviewer_role not in ("code", "docs"):
        raise UnverifiableEvidenceError(f"Issue {identity}: unknown reviewer role")
    if not issue.assignments:
        raise ContractError(f"Issue {identity} has no assignments")
    if assignment_index is None:
        positions = [index for index, assignment in enumerate(issue.assignments)
                     if assignment.repairs == max(a.repairs for a in issue.assignments)]
        if len(positions) != 1:
            raise ContractError(
                f"Issue {identity}: repair outcome attribution is ambiguous across "
                f"assignments {positions}; supply the exact assignment index"
            )
        assignment_index = positions[0]
    if assignment_index < 0 or assignment_index >= len(issue.assignments):
        raise ContractError(f"Issue {identity}: unknown assignment index {assignment_index}")
    assignment = issue.assignments[assignment_index]
    assignment_id = assignment.assignment_id or f"{identity}:{assignment_index}"
    _validate_repair_counters(identity, assignment)
    if assignment.failed_repair_ordinals is None:
        if (assignment.failed_repairs or assignment.review_rounds
                or issue.status in ("resolved", "finished")):
            raise ContractError(
                f"Issue {identity}: counters alone cannot prove which repair outcome "
                "was assessed; explicit migration or retained review evidence is required"
            )
        assignment.failed_repair_ordinals = []
    ordinal = assignment.repairs
    if resolved:
        new_outcome = (assignment.assessed_repairs is None
                       or ordinal > assignment.assessed_repairs)
        round_charged = issue.status in ("open", "pending", "in_repair") and new_outcome
        if round_charged:
            assignment.review_rounds += 1
        assignment.assessed_repairs = max(assignment.assessed_repairs or 0, ordinal)
        charge = RepairOutcomeCharge(
            issue=identity, assignment_index=assignment_index, assignment_id=assignment_id,
            repair_ordinal=ordinal, assessment="resolved", failed_repair_charged=False,
            review_round_charged=round_charged, reviewer_role=provenance.reviewer_role,
            review_transaction=provenance.transaction,
            provenance_digest=provenance.digest,
        )
        _record_outcome(issue, assignment, charge, provenance, resolved=True)
        return charge
    if ordinal == 0:
        if assignment.assessed_repairs is None:
            assignment.assessed_repairs = 0
        charge = RepairOutcomeCharge(
            issue=identity, assignment_index=assignment_index, assignment_id=assignment_id,
            repair_ordinal=0, assessment="initial_work", failed_repair_charged=False,
            review_round_charged=False, reviewer_role=provenance.reviewer_role,
            review_transaction=provenance.transaction,
            provenance_digest=provenance.digest,
        )
        _record_outcome(issue, assignment, charge, provenance)
        return charge
    if ordinal in assignment.failed_repair_ordinals:
        charge = RepairOutcomeCharge(
            issue=identity, assignment_index=assignment_index, assignment_id=assignment_id,
            repair_ordinal=ordinal, assessment="already_charged",
            failed_repair_charged=False, review_round_charged=False,
            reviewer_role=provenance.reviewer_role,
            review_transaction=provenance.transaction,
            provenance_digest=provenance.digest,
        )
        _record_outcome(issue, assignment, charge, provenance)
        return charge
    if issue.status in ("resolved", "finished") and assignment.assessed_repairs == ordinal:
        _refuse_system_check_double_charge(identity, assignment, ordinal)
        assignment.failed_repairs += 1
        assignment.failed_repair_ordinals.append(ordinal)
        charge = RepairOutcomeCharge(
            issue=identity, assignment_index=assignment_index, assignment_id=assignment_id,
            repair_ordinal=ordinal, assessment="superseding_failure",
            failed_repair_charged=True, review_round_charged=False,
            reviewer_role=provenance.reviewer_role,
            review_transaction=provenance.transaction,
            provenance_digest=provenance.digest,
        )
        _record_outcome(issue, assignment, charge, provenance)
        return charge
    if assignment.assessed_repairs is None or ordinal > assignment.assessed_repairs:
        _refuse_system_check_double_charge(identity, assignment, ordinal)
        assignment.assessed_repairs = ordinal
        assignment.failed_repairs += 1
        assignment.failed_repair_ordinals.append(ordinal)
        assignment.review_rounds += 1
        charge = RepairOutcomeCharge(
            issue=identity, assignment_index=assignment_index, assignment_id=assignment_id,
            repair_ordinal=ordinal, assessment="new_failure", failed_repair_charged=True,
            review_round_charged=True, reviewer_role=provenance.reviewer_role,
            review_transaction=provenance.transaction,
            provenance_digest=provenance.digest,
        )
        _record_outcome(issue, assignment, charge, provenance)
        return charge
    charge = RepairOutcomeCharge(
        issue=identity, assignment_index=assignment_index, assignment_id=assignment_id,
        repair_ordinal=ordinal, assessment="already_assessed",
        failed_repair_charged=False, review_round_charged=False,
        reviewer_role=provenance.reviewer_role,
        review_transaction=provenance.transaction,
        provenance_digest=provenance.digest,
    )
    _record_outcome(issue, assignment, charge, provenance)
    return charge


def _record_outcome(issue: IssueState, assignment: AssignmentState,
                    charge: RepairOutcomeCharge, provenance: ReviewerProvenance,
                    *, resolved: bool = False) -> RepairOutcome:
    expected = ("successful" if resolved else
                "initial_work" if charge.repair_ordinal == 0 else "unsuccessful")
    for existing in assignment.outcomes:
        if (existing.assignment_id == charge.assignment_id
                and existing.repair_ordinal == charge.repair_ordinal):
            if existing.outcome != expected:
                raise EvidenceConflictError(
                    f"Issue {issue.id} repair outcome {charge.repair_ordinal} is recorded "
                    f"as {existing.outcome}, contradicting {expected}"
                )
            # A duplicate or replayed review of the same outcome never creates a
            # second worker outcome or allowance charge.
            return existing
    outcome = RepairOutcome(
        assignment_id=charge.assignment_id, repair_ordinal=charge.repair_ordinal,
        outcome=expected,
        review_transaction=provenance.transaction,
        reviewer_role=provenance.reviewer_role,
        charged_failed_repair=charge.failed_repair_charged,
        charged_review_round=charge.review_round_charged,
        evidence=[provenance.verdict_path],
    )
    assignment.outcomes.append(outcome)
    return outcome


def _refuse_system_check_double_charge(identity: str, assignment: AssignmentState,
                                       ordinal: int) -> None:
    """Refuse a review failure charge already recorded by a system check."""
    for outcome in assignment.system_check_outcomes:
        if outcome.charged_failed_repair and outcome.repair_ordinal == ordinal:
            raise EvidenceConflictError(
                f"Issue {identity}: failed repair ordinal {ordinal} is already "
                "charged by a deterministic system check outcome")


def system_check_failed_ordinals(assignment: AssignmentState) -> set[int]:
    """Ordinals a retained system-check outcome already charged as failed."""
    return {outcome.repair_ordinal for outcome in assignment.system_check_outcomes
            if outcome.charged_failed_repair}


def record_system_check_outcome(issue: IssueState,
                                outcome: SystemCheckOutcome) -> bool:
    """Append one attempt-bound system-check result idempotently.

    Returns ``True`` when a new record was retained and ``False`` for an
    identical replay. A reused operation identity with different evidence, an
    ordinal that was never dispatched, or an ordinal already charged by a
    review outcome raises before any mutation. Historical records are never
    synthesized and counters are never incremented here.
    """
    assignments = [assignment for assignment in issue.assignments
                   if (assignment.assignment_id or "") == outcome.assignment_id]
    if outcome.issue_id != issue.id:
        raise ContractError(
            f"Issue {issue.id}: system check outcome names a different issue "
            f"{outcome.issue_id!r}")
    if outcome.worker != issue.worker:
        raise ContractError(
            f"Issue {issue.id}: system check outcome names a different worker "
            f"{outcome.worker!r}")
    if len(assignments) != 1:
        raise ContractError(
            f"Issue {issue.id}: system check outcome names unknown or ambiguous "
            f"assignment {outcome.assignment_id!r}")
    assignment = assignments[0]
    if outcome.repair_ordinal > assignment.repairs:
        raise ContractError(
            f"Issue {issue.id}: system check outcome claims repair ordinal "
            f"{outcome.repair_ordinal} but only {assignment.repairs} repairs were dispatched")
    if outcome.charged_failed_repair and outcome.repair_ordinal in set(
            assignment.failed_repair_ordinals or []):
        raise EvidenceConflictError(
            f"Issue {issue.id}: failed repair ordinal {outcome.repair_ordinal} is "
            "already charged by a review outcome")
    incoming = outcome.model_dump(mode="json")
    incoming.pop("recorded_at")
    for existing in assignment.system_check_outcomes:
        if existing.operation_id != outcome.operation_id:
            continue
        retained = existing.model_dump(mode="json")
        retained.pop("recorded_at")
        if retained != incoming:
            raise EvidenceConflictError(
                f"Issue {issue.id}: system check operation {outcome.operation_id!r} "
                "was already recorded with different evidence")
        return False
    assignment.system_check_outcomes.append(outcome)
    return True


ApplicationEntryState = Literal["not_applied", "applied"]


class ReviewEntry(StrictModel):
    """One deterministic entry from a review sheet and its application state."""

    entry_id: str = Field(min_length=1)
    order_index: int = Field(ge=0)
    kind: Literal["finding", "resolution"]
    issue_id: str = Field(min_length=1)
    issue_before: dict = Field(default_factory=dict)
    proposed_decision: dict = Field(default_factory=dict)
    state: ApplicationEntryState = "not_applied"
    decision: dict | None = None
    applied_at: str | None = None

    @model_validator(mode="after")
    def disposition_is_consistent(self):
        if self.state == "applied" and self.decision is None:
            raise ValueError("An applied entry must retain its explicit decision")
        if self.state == "not_applied" and self.decision is not None:
            raise ValueError("A not_applied entry must not carry a committed decision")
        return self


class ReviewApplication(StrictModel):
    """Durable per-review application record with deterministic entry order."""

    application_id: str = Field(min_length=1)
    transaction: str = Field(min_length=1)
    reviewer_role: Literal["code", "docs"]
    attempt_id: str = Field(min_length=1)
    candidate_sha: str = Field(pattern=r"^[0-9a-f]{40}$")
    evidence_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    verdict_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    verdict_path: str = Field(min_length=1)
    approved_inputs: dict[str, str] = Field(default_factory=dict)
    entries: list[ReviewEntry] = Field(default_factory=list)
    intent_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())
    completed_at: str | None = None
    complete: bool = False

    @model_validator(mode="after")
    def entries_are_ordered_and_unique(self):
        if [entry.order_index for entry in self.entries] != list(range(len(self.entries))):
            raise ValueError("Review entries must be contiguous and deterministically ordered")
        ids = [entry.entry_id for entry in self.entries]
        if len(set(ids)) != len(ids):
            raise ValueError("Duplicate review entry identity")
        if self.complete and any(entry.state != "applied" for entry in self.entries):
            raise ValueError("Completion requires every entry to be applied")
        return self

    @property
    def next_entry_index(self) -> int:
        for index, entry in enumerate(self.entries):
            if entry.state == "not_applied":
                return index
        return len(self.entries)

    @property
    def applied_entry_ids(self) -> list[str]:
        return [entry.entry_id for entry in self.entries if entry.state == "applied"]

    @property
    def fully_applied(self) -> bool:
        return all(entry.state == "applied" for entry in self.entries)


def build_review_application(review: ReviewResult, verdict: Verdict,
                             issues: dict[str, IssueState], *,
                             approved_inputs: dict[str, str] | None = None,
                             proposed_decisions: dict[str, dict] | None = None,
                             intent_at: str | None = None) -> ReviewApplication:
    """Build the deterministic application record for one accepted review.

    Order is the verdict's finding order followed by its resolution order. The
    identity is stable across replay and does not depend on counters or on which
    entries have already been applied.
    """
    if review.role != verdict.reviewer:
        raise ContractError(
            f"Review role {review.role!r} does not match verdict reviewer {verdict.reviewer!r}"
        )
    if set(review.findings) != {finding.id for finding in verdict.findings}:
        raise ContractError("Review result findings do not match the retained verdict")
    if sorted(review.resolved) != sorted(verdict.resolved):
        raise ContractError("Review result resolutions do not match the retained verdict")
    entries: list[ReviewEntry] = []
    proposed = proposed_decisions or {}
    for kind, identity in ([("finding", finding.id) for finding in verdict.findings]
                           + [("resolution", identity) for identity in verdict.resolved]):
        issue = issues.get(identity)
        entry_id = f"{kind}:{identity}"
        entries.append(ReviewEntry(
            entry_id=entry_id,
            order_index=len(entries),
            kind=kind,
            issue_id=identity,
            issue_before=(issue.model_dump(mode="json") if issue is not None else {}),
            proposed_decision=proposed.get(entry_id, {"kind": kind, "issue": identity}),
        ))
    transaction = review.transaction
    application_id = (transaction.replace("review-result", "review-application", 1)
                      if transaction.startswith("review-result")
                      else f"review-application:{transaction}")
    return ReviewApplication(
        application_id=application_id,
        transaction=transaction,
        reviewer_role=review.role,
        attempt_id=review.attempt_id,
        candidate_sha=review.candidate_sha,
        evidence_digest=review.evidence_digest,
        verdict_sha256=review.verdict_sha256,
        verdict_path=review.verdict_path,
        approved_inputs=dict(approved_inputs or {}),
        entries=entries,
        intent_at=intent_at or datetime.now(UTC).isoformat(),
    )


EvidenceClassification = Literal["verified", "recomputed_unbound", "unverifiable", "conflict"]


class EvidenceAssessment(StrictModel):
    """Deterministic classification of review evidence for one consumer stage."""

    operation: str
    application_id: str
    classification: EvidenceClassification
    authoritative: bool
    missing_inputs: list[str] = Field(default_factory=list)
    missing_digests: list[str] = Field(default_factory=list)
    conflicts: list[str] = Field(default_factory=list)
    provenance: ReviewerProvenance | None = None


_STAGE_REQUIREMENTS: dict[str, tuple[str, ...]] = {
    "acceptance": (
        "review_result", "candidate_binding", "ownership", "verdict_identity",
        "accounting_intent", "applied_decisions", "acceptance_events", "completion",
    ),
    "reconstruction": (
        "review_result", "candidate_binding", "verdict_identity", "applied_decisions",
        "acceptance_events", "completion",
    ),
    "replay": (
        "candidate_binding", "verdict_identity", "accounting_intent", "applied_decisions",
    ),
    "gap_check": (
        "candidate_binding", "verdict_identity", "accounting_intent", "applied_decisions",
    ),
    "recovery": (
        "review_result", "candidate_binding", "ownership", "verdict_identity",
        "accounting_intent", "applied_decisions", "acceptance_events", "completion",
    ),
}


def classify_review_evidence(state: RunState, application_id: str, *,
                             operation: str,
                             events: list[dict] | None = None) -> EvidenceAssessment:
    """Classify review evidence for exactly one consumer operation.

    ``verified`` is the only classification permitted for authoritative use.
    ``recomputed_unbound`` is diagnostic: it arises when the retained
    application is internally consistent but the original candidate/verdict
    binding is absent. Missing inputs and missing digests are reported
    separately because they are different historical facts. Any contradiction
    is ``conflict`` and stops affected work.
    """
    if operation not in _STAGE_REQUIREMENTS:
        raise ContractError(f"Unknown evidence consumer operation: {operation!r}")
    app = state.review_applications.get(application_id)
    if app is None:
        return EvidenceAssessment(
            operation=operation, application_id=application_id,
            classification="unverifiable", authoritative=False,
            missing_inputs=["review application"],
        )
    required = set(_STAGE_REQUIREMENTS[operation])
    missing_inputs: list[str] = []
    missing_digests: list[str] = []
    conflicts: list[str] = []
    accepted = state.review_results.get(app.transaction)
    if accepted is None:
        for candidate in state.review_results.values():
            if (candidate.role == app.reviewer_role
                    and candidate.attempt_id == app.attempt_id):
                accepted = candidate
                break
    ownership_ok = True
    ownership_missing = False
    for entry in app.entries:
        issue = state.issues.get(entry.issue_id)
        owner = (issue.owner_role if issue is not None
                 else entry.issue_before.get("owner_role"))
        if owner is None:
            ownership_missing = True
        elif owner != app.reviewer_role:
            ownership_ok = False
            conflicts.append(f"{entry.issue_id} is owned by {owner}, not {app.reviewer_role}")
    if accepted is not None:
        if accepted.role != app.reviewer_role:
            conflicts.append("accepted review result role disagrees with the application")
        if accepted.candidate_sha != app.candidate_sha:
            conflicts.append("accepted review result candidate binding disagrees")
        if accepted.verdict_sha256 != app.verdict_sha256:
            conflicts.append("accepted review result verdict digest disagrees")
    if "review_result" in required and accepted is None:
        missing_inputs.append("accepted review result")
    if "candidate_binding" in required and accepted is None:
        # The application retains a candidate, but no accepted result binds it.
        missing_inputs.append("original candidate binding")
    if "ownership" in required and ownership_missing:
        missing_inputs.append("validated issue ownership")
    if not app.verdict_sha256:
        missing_digests.append("verdict digest")
    if not app.evidence_digest:
        missing_digests.append("approved-input digest")
    if "verdict_identity" in required and not app.verdict_path:
        missing_inputs.append("verdict identity")
    if "accounting_intent" in required and any(
            not entry.proposed_decision for entry in app.entries):
        missing_inputs.append("accounting intent for every entry")
    audits = _review_application_events(events or [], app.application_id)
    audits_by_entry = {event.get("entry_id"): event for event in audits}
    if "applied_decisions" in required:
        for entry in app.entries:
            if entry.state == "applied" and entry.decision is None:
                conflicts.append(f"applied entry {entry.entry_id} has no decision")
            if entry.state == "not_applied" and entry.entry_id in audits_by_entry:
                conflicts.append(f"entry {entry.entry_id} has audit evidence but is not applied")
            if entry.state == "applied" and entry.entry_id in audits_by_entry:
                recorded = audits_by_entry[entry.entry_id].get("decision_digest")
                if recorded != _digest(entry.decision):
                    conflicts.append(f"entry {entry.entry_id} audit decision disagrees")
    if "acceptance_events" in required:
        acceptance = [event for event in (events or [])
                      if event.get("kind") == "review_result_accepted"
                      and event.get("transaction") == app.transaction]
        if not acceptance:
            missing_inputs.append("acceptance audit event")
        elif len(acceptance) > 1:
            conflicts.append("multiple acceptance audit events")
    if "completion" in required:
        if app.complete and not app.fully_applied:
            conflicts.append("application is marked complete before every entry applied")
        if app.fully_applied and not app.complete:
            missing_inputs.append("final completion record")
    if conflicts:
        classification: EvidenceClassification = "conflict"
    elif missing_digests:
        classification = "unverifiable"
    elif missing_inputs:
        classification = ("recomputed_unbound"
                          if set(missing_inputs) <= {"original candidate binding",
                                                     "accepted review result"}
                          else "unverifiable")
    else:
        classification = "verified"
    provenance = None
    if accepted is not None:
        provenance = ReviewerProvenance.from_review_result(accepted)
        provenance.ownership_valid = ownership_ok
    return EvidenceAssessment(
        operation=operation, application_id=application_id,
        classification=classification, authoritative=classification == "verified",
        missing_inputs=sorted(set(missing_inputs)),
        missing_digests=sorted(set(missing_digests)),
        conflicts=sorted(set(conflicts)), provenance=provenance,
    )


def require_authoritative_evidence(state: RunState, application_id: str, *,
                                   operation: str,
                                   events: list[dict] | None = None) -> EvidenceAssessment:
    """The only authoritative evidence entry point; there is no bypass mode."""
    assessment = classify_review_evidence(
        state, application_id, operation=operation, events=events)
    if assessment.classification == "conflict":
        raise EvidenceConflictError(
            f"Review application {application_id} has conflicting evidence: "
            + "; ".join(assessment.conflicts)
        )
    if assessment.classification == "unverifiable":
        detail = ", ".join(assessment.missing_inputs + assessment.missing_digests)
        raise UnverifiableEvidenceError(
            f"Review application {application_id} cannot be verified for {operation}: {detail}"
        )
    if assessment.classification == "recomputed_unbound":
        raise UnverifiableEvidenceError(
            f"Review application {application_id} is recomputed without an original "
            "binding; authoritative consumption is refused"
        )
    return assessment


def _review_application_events(events: list[dict], application_id: str) -> list[dict]:
    return [event for event in events
            if event.get("kind") == "review_entry_applied"
            and event.get("application_id") == application_id]


class FindingDependency(StrictModel):
    """One reviewer-proposed dependency for a finding or verification stage."""

    dependent_issue_id: str = Field(min_length=1)
    prerequisite_issue_ids: list[str] = Field(default_factory=list)
    rationale: str = Field(min_length=1)
    independent_findings: list[str] = Field(default_factory=list)
    shared_resource_paths: list[str] = Field(default_factory=list)
    verification_prerequisites: list[str] = Field(default_factory=list)

    @field_validator("shared_resource_paths")
    @classmethod
    def resource_paths_are_safe(cls, values):
        return [safe_relative(value) for value in values]

    @model_validator(mode="after")
    def no_self_dependency(self):
        if self.dependent_issue_id in self.prerequisite_issue_ids:
            raise ValueError("A finding cannot depend on itself")
        if len(set(self.prerequisite_issue_ids)) != len(self.prerequisite_issue_ids):
            raise ValueError("Duplicate prerequisite identity")
        return self


class DependencyRecord(StrictModel):
    """Physical Markdown dependency record associated with approved verdicts."""

    version: Literal[1] = 1
    plan_version: str = Field(min_length=1)
    source_verdicts: list[str] = Field(min_length=1)
    dependencies: list[FindingDependency] = Field(default_factory=list)

    @model_validator(mode="after")
    def dependents_are_unique(self):
        ids = [item.dependent_issue_id for item in self.dependencies]
        if len(set(ids)) != len(ids):
            raise ValueError("Duplicate dependency record for one issue")
        return self


def validate_dependency_record(record: DependencyRecord, *,
                               known_issue_ids: set[str],
                               issue_owners: dict[str, str],
                               known_worker_ids: set[str],
                               approved_scopes: dict[str, list[str]]) -> None:
    """Validate known IDs, ownership, approved scopes and acyclicity only.

    Scheduling is deliberately out of scope here; the reducer consumes a
    validated record.
    """
    graph: dict[str, list[str]] = {}
    for item in record.dependencies:
        identity = item.dependent_issue_id
        if identity not in known_issue_ids:
            raise ContractError(f"Dependency record names unknown issue {identity}")
        owner = issue_owners.get(identity)
        if owner is None or owner not in known_worker_ids:
            raise ContractError(f"Dependency record issue {identity} has no known owner")
        for prerequisite in item.prerequisite_issue_ids:
            if prerequisite not in known_issue_ids:
                raise ContractError(
                    f"Dependency record {identity} names unknown prerequisite {prerequisite}"
                )
            graph.setdefault(identity, []).append(prerequisite)
        for resource in item.shared_resource_paths:
            owners = [worker for worker, scopes in approved_scopes.items()
                      if any(matches(resource, scope) for scope in scopes)]
            if not owners:
                raise ContractError(
                    f"Dependency record {identity} names shared path {resource} outside "
                    "every approved scope"
                )
        graph.setdefault(identity, [])

    seen: set[str] = set()
    active: set[str] = set()

    def visit(node: str) -> None:
        if node in active:
            raise ContractError(f"Dependency record contains a cycle through {node}")
        if node in seen:
            return
        active.add(node)
        for dependency in graph.get(node, []):
            visit(dependency)
        active.remove(node)
        seen.add(node)

    for node in graph:
        visit(node)


def load_dependency_record(path: Path) -> tuple[DependencyRecord, str]:
    """Parse a reviewed dependency record; validation stays context-specific."""
    value, body = read_markdown(path, DependencyRecord)
    if not isinstance(value, DependencyRecord):
        raise ContractError(f"{path}: expected a dependency record")
    return value, body


def dependency_record_digest(record: DependencyRecord) -> str:
    """Stable digest binding a dependency record to its approved plan version."""
    return _digest(record.model_dump(mode="json"))


def migrate_v1_state(state: RunState, *,
                     issue_lifecycles: dict[str, LifecycleStatus] | None = None,
                     assignment_ids: dict[str, list[str]] | None = None) -> RunState:
    """Explicitly convert version-one state to the canonical schema.

    The caller must supply a lifecycle for every ambiguous legacy open issue and
    every legacy assignment identity that will be used for attribution. Counters,
    evidence, dispositions and lineage are preserved verbatim. Incomplete
    mappings are refused rather than defaulted to fresh allowances.
    """
    if state.version != 1:
        raise ContractError(f"Run state already uses schema version {state.version}")
    mapping = dict(issue_lifecycles or {})
    migrated = state.model_copy(deep=True)
    for identity, issue in migrated.issues.items():
        explicit = mapping.pop(identity, None)
        if issue.status == "open" and issue.has_repair_activity and explicit is None:
            raise ContractError(
                f"Issue {identity}: legacy open status with repair activity is ambiguous; "
                "an explicit pending/in_repair mapping is required"
            )
        target = explicit or issue.current_lifecycle()
        issue.legacy_status = issue.status
        issue.status = target
    if mapping:
        raise ContractError(
            "Lifecycle mapping names unknown issues: " + ", ".join(sorted(mapping))
        )
    assignments = assignment_ids or {}
    for identity, identifiers in assignments.items():
        issue = migrated.issues.get(identity)
        if issue is None:
            raise ContractError(f"Assignment identity mapping names unknown issue {identity}")
        if len(identifiers) != len(issue.assignments):
            raise ContractError(
                f"Issue {identity}: assignment identity inventory is incomplete "
                f"({len(identifiers)} of {len(issue.assignments)} supplied)"
            )
        for assignment, identifier in zip(issue.assignments, identifiers, strict=True):
            if not identifier:
                raise ContractError(f"Issue {identity}: assignment identity must not be empty")
            assignment.assignment_id = identifier
    migrated.version = STATE_SCHEMA_VERSION
    return migrated


def require_operational_schema(state: RunState) -> None:
    """Refuse operational use of version-one state without explicit migration."""
    if state.version != STATE_SCHEMA_VERSION:
        raise ContractError(
            f"Run state schema version {state.version} is historical; operational use "
            "requires an explicit compatible migration"
        )
    for issue in state.issues.values():
        if issue.status not in LIFECYCLE_STATUSES:
            raise ContractError(
                f"Issue {issue.id} retains legacy status {issue.status!r} in canonical state; "
                "explicit migration is required"
            )


Phase = Literal["DRAFT", "DISCUSSING", "PLAN_READY", "APPROVED", "RUNNING", "AWAITING_TEST", "DONE", "ESCALATED", "PAUSED", "ABORTED"]


class RunState(StrictModel):
    # Newly created runs use the canonical schema. Version-one state continues
    # to load and render without a silent rewrite; operational use requires
    # ``migrate_v1_state`` with an explicit inventory.
    version: Literal[1, 2] = STATE_SCHEMA_VERSION
    revision: int = Field(default=0, ge=0)
    run_id: str = Field(pattern=r"^[a-zA-Z0-9_-]+$")
    slug: str
    phase: Phase = "DRAFT"
    previous_phase: Phase | None = None
    stage: str = "PREPARE"
    round: int = 1
    approved_hashes: dict[str, str] = Field(default_factory=dict)
    workers: dict[str, dict] = Field(default_factory=dict)
    issues: dict[str, IssueState] = Field(default_factory=dict)
    operations: dict[str, dict] = Field(default_factory=dict)
    # Accepted role results keyed by role, candidate SHA and input-evidence digest.
    review_results: dict[str, ReviewResult] = Field(default_factory=dict)
    # Durable per-review entry application, keyed by application identity.
    review_applications: dict[str, ReviewApplication] = Field(default_factory=dict)
    # Real activity is separate from counters and from issue lifecycle.
    activity: list[ActivityRecord] = Field(default_factory=list)
    # Reviewer-proposed dependency record (physical Markdown, retained verbatim).
    dependency_record: DependencyRecord | None = None
    workspace: dict = Field(default_factory=dict)
    candidate: dict = Field(default_factory=dict)
    artifacts: dict[str, str] = Field(default_factory=dict)
    started_at: str | None = None
    updated_at: str | None = None
    error: str | None = None
    pending_control: str | None = None


def approved_files(plan: Path, manifest: Manifest) -> list[Path]:
    names = ["feature.md", "requirement.md", "discussion.md", "plan.md", "manifest.md",
             manifest.reviewers.code, manifest.reviewers.docs]
    names += [w.instruction for w in manifest.workers]
    if manifest.dependency_record:
        names.append(manifest.dependency_record)
    if manifest.carry_forward_inventory:
        names.append(manifest.carry_forward_inventory)
    if manifest.qa_record:
        names.append(manifest.qa_record)
    return sorted({within(plan, name) for name in names})


def file_hashes(paths: list[Path]) -> dict[str, str]:
    return {str(p.resolve()): hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}


def _digest(value: object) -> str:
    payload = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def effective_settings(feature: FeatureSpec, manifest: Manifest) -> dict[str, str]:
    """Normalized execution settings that approval must pin.

    Covers effective role models and limits after configuration precedence,
    run mode, plan/history flags, and the manifest's configured checks and
    reviewer instructions, so no unhashed configuration file can change how an
    approved run executes. Runtime reports and approval metadata are excluded.
    """
    return {
        "effective_configuration": _digest({
            "feature": feature.model_dump(mode="json"),
            "runtime_settings": feature._runtime_settings,
        }),
        "effective_checks": _digest({
            "checks": [c.model_dump(mode="json") for c in manifest.checks],
            "reviewers": manifest.reviewers.model_dump(mode="json"),
        }),
    }


def approval_hashes(plan: Path, manifest: Manifest, feature: FeatureSpec) -> dict[str, str]:
    """Content hashes of every approved input plus normalized effective settings."""
    try:
        values = file_hashes(approved_files(plan, manifest))
    except OSError as exc:
        raise ContractError(f"Cannot hash approved inputs: {exc}") from exc
    values.update(effective_settings(feature, manifest))
    return values


def detect_approval_changes(
    approved: dict[str, str], plan: Path, manifest: Manifest, feature: FeatureSpec
) -> list[str]:
    """Describe approved inputs that changed, went missing, or appeared.

    Returns an empty list only when every approved input still matches, which
    is the stage-boundary check required before every dispatch. Missing files
    are reported instead of raising so a deleted input still asks for
    re-approval rather than crashing the boundary check.
    """
    actual: dict[str, str] = {}
    missing: set[str] = set()
    for path in approved_files(plan, manifest):
        try:
            actual[str(path.resolve())] = hashlib.sha256(path.read_bytes()).hexdigest()
        except OSError:
            missing.add(str(path.resolve()))
    actual.update(effective_settings(feature, manifest))
    changes = []
    for key, digest in sorted(approved.items()):
        if key in missing:
            changes.append(f"{key}: missing")
        elif key not in actual:
            changes.append(f"{key}: no longer an approved input")
        elif actual[key] != digest:
            changes.append(f"{key}: content changed")
    for key in sorted(set(actual) - set(approved)):
        changes.append(f"{key}: not covered by the recorded approval")
    return changes


# ---------------------------------------------------------------------------
# I1 — canonical plan package validation
# ---------------------------------------------------------------------------

PLAN_REQUIRED_SECTIONS: tuple[str, ...] = (
    "Status and requirement-gap assessment",
    "Scope and decisions",
    "Repository assessment and retained work",
    "Delivery order and exact ownership",
    "Interfaces",
    "Acceptance criteria",
    "Verification and operator acceptance",
    "Risks and continuation",
)


@dataclass(frozen=True)
class PackageReadiness:
    """The readiness verdict that is deliberately separate from approval."""

    ready: bool
    blocking_questions: tuple[str, ...]
    diagnostics: tuple[str, ...]


def _headings(body: str) -> list[tuple[str, int, int]]:
    """Return (heading text, start offset, content start) for level-two headings."""
    found: list[tuple[str, int, int]] = []
    for match in re.finditer(r"(?m)^##[ \t]+(.+?)[ \t]*$", body):
        line_end = body.find("\n", match.end())
        content_start = len(body) if line_end == -1 else line_end + 1
        found.append((match.group(1).strip(), match.start(), content_start))
    return found


def plan_section_diagnostics(plan_dir: Path) -> list[str]:
    """Return every missing or empty canonical plan section with its file name."""
    path = Path(plan_dir) / "plan.md"
    if not path.is_file():
        return [f"{path}: missing required plan artifact"]
    body = path.read_text(encoding="utf-8-sig")
    headings = _headings(body)
    diagnostics: list[str] = []
    for required in PLAN_REQUIRED_SECTIONS:
        matches = [(start, content) for text, start, content in headings
                   if text.casefold() == required.casefold()]
        if not matches:
            diagnostics.append(f"{path}: missing required section '## {required}'")
            continue
        start, content_start = matches[0]
        following = [s for _, s, _ in headings if s > start]
        end = following[0] if following else len(body)
        if not body[content_start:end].strip():
            diagnostics.append(f"{path}: required section '## {required}' is empty")
    return diagnostics


def plan_package_diagnostics(plan_dir: Path) -> list[str]:
    """Collect all structural package problems instead of stopping at the first.

    Front-matter/schema failures still stop that contract's inspection because a
    partially parsed record cannot be trusted; independent files are still
    reported so an operator or planner sees the complete work list.
    """
    plan = Path(plan_dir)
    if not plan.is_dir():
        return [f"{plan}: plan package directory does not exist"]
    diagnostics: list[str] = []
    parsed: dict[str, BaseModel] = {}
    for name, schema in (("feature.md", FeatureSpec), ("discussion.md", Discussion),
                         ("manifest.md", Manifest)):
        try:
            value, _ = read_markdown(plan / name, schema)
            parsed[name] = value
        except ContractError as exc:
            diagnostics.append(str(exc))
        except OSError as exc:
            diagnostics.append(f"{plan / name}: cannot read plan artifact: {exc.strerror or exc}")
    manifest = parsed.get("manifest.md")
    if isinstance(manifest, Manifest):
        for path in approved_files(plan, manifest):
            if not path.is_file():
                diagnostics.append(f"{path}: missing required plan artifact")
        feature = parsed.get("feature.md")
        if isinstance(feature, FeatureSpec):
            if feature.slug != manifest.slug:
                diagnostics.append(
                    f"{plan / 'feature.md'}: slug does not match manifest.md "
                    f"({feature.slug!r} != {manifest.slug!r})")
            if feature.base_branch != manifest.base_branch:
                diagnostics.append(
                    f"{plan / 'feature.md'}: base_branch does not match manifest.md")
    diagnostics.extend(plan_section_diagnostics(plan))
    return diagnostics


def package_readiness(plan_dir: Path) -> PackageReadiness:
    """Inspect readiness without granting it or hiding structural errors."""
    plan = Path(plan_dir)
    diagnostics = plan_package_diagnostics(plan)
    blocking: tuple[str, ...] = ()
    ready = False
    try:
        discussion, _ = read_markdown(plan / "discussion.md", Discussion)
        blocking = tuple(discussion.blocking_questions)
        ready = bool(discussion.ready) and not blocking
    except (ContractError, OSError) as exc:
        diagnostics.append(str(exc))
    return PackageReadiness(
        ready=ready and not diagnostics,
        blocking_questions=blocking,
        diagnostics=tuple(diagnostics),
    )


def validate_plan_package(plan_dir: Path, *, require_ready: bool = True) -> Manifest:
    """Validate a complete canonical plan package and return its manifest.

    ``require_ready=True`` is the planner-exit/approval gate: discussion must be
    ready with no blocking questions. ``require_ready=False`` is the draft
    diagnostic mode: every package file and required section is still checked,
    but an unready discussion is reported through ``package_readiness`` rather
    than raised. Draft mode never approves or dispatches anything.
    """
    diagnostics = plan_package_diagnostics(plan_dir)
    if diagnostics:
        raise ContractError("; ".join(diagnostics))
    plan = Path(plan_dir)
    if require_ready:
        readiness = package_readiness(plan)
        if readiness.blocking_questions:
            raise ContractError(
                f"{plan / 'discussion.md'}: planning discussion still has blocking questions: "
                + ", ".join(readiness.blocking_questions))
        if not readiness.ready:
            raise ContractError(
                f"{plan / 'discussion.md'}: planning discussion is not ready")
    manifest, _ = read_markdown(plan / "manifest.md", Manifest)
    return manifest


# ---------------------------------------------------------------------------
# I2 — selective continuation and retained review inputs
# ---------------------------------------------------------------------------

def validate_retained_docs(handover: Handover, root: Path) -> list[RetainedDoc]:
    """Verify retained documentation hashes against immutable candidate content."""
    resolved: list[RetainedDoc] = []
    for doc in getattr(handover, "retained_docs", []):
        path = within(Path(root), doc.path)
        if not path.is_file():
            raise ContractError(f"{path}: retained documentation is missing from the candidate")
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if digest != doc.content_hash:
            raise ContractError(
                f"{path}: retained documentation content changed since it was reviewed")
        resolved.append(doc)
    return resolved


# ---------------------------------------------------------------------------
# I1 — planning answers, canonical Q&A document and redaction
# ---------------------------------------------------------------------------

_DELIVERY_STATES = ("saved", "submitted", "consumed", "failed")


def _utc_timestamp(value: str) -> str:
    """Accept only explicit-UTC RFC3339 instants; never invent a local offset."""
    text = value.strip()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|\+00:00)", text):
        raise ValueError("timestamp must be RFC3339 UTC with +00:00 or Z")
    return value


class PlanningAnswer(StrictModel):
    session_id: str = Field(min_length=1)
    question_id: str = Field(min_length=1)
    question_order: int = Field(ge=1)
    question_text: str = Field(min_length=1)
    answer_version: int = Field(ge=1)
    raw_response: str
    source: Literal["chat", "editor", "import"]
    prior_version: int | None = None
    recorded_at: str
    redacted: bool = False
    redaction_reason: str | None = None
    saved_revision: str = Field(min_length=1)
    delivery_id: str = Field(min_length=1)
    delivery_state: Literal["saved", "submitted", "consumed", "failed"] = "saved"

    @field_validator("recorded_at")
    @classmethod
    def recorded_at_utc(cls, value):
        return _utc_timestamp(value)

    @model_validator(mode="after")
    def version_and_redaction_consistent(self):
        if self.prior_version is not None and self.prior_version >= self.answer_version:
            raise ValueError("prior_version must be lower than answer_version")
        if self.prior_version is not None and self.answer_version != self.prior_version + 1:
            raise ValueError("answer_version must advance by exactly one version")
        if self.redacted and not self.redaction_reason:
            raise ValueError("A redacted answer must label its redaction reason")
        if not self.redacted and self.redaction_reason:
            raise ValueError("A redaction reason requires redacted=true")
        return self


# Common credential shapes. This is a warning/redaction aid, not a claim of
# complete arbitrary-secret recognition.
_CREDENTIAL_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?i)\b(?:api[_-]?key|access[_-]?token|secret|password|passwd|authorization)"
               r"\s*[:=]\s*\S+"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{12,}\b"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/-]{12,}=*"),
)


def redact_secrets(text: str, secret_values: Sequence[str] = ()) -> tuple[str, list[str]]:
    """Remove recognizable credentials and configured values from persisted text."""
    reasons: list[str] = []
    redacted = text
    for value in secret_values:
        if value and value in redacted:
            redacted = redacted.replace(value, "[REDACTED]")
            reasons.append("configured secret value")
    for pattern in _CREDENTIAL_PATTERNS:
        if pattern.search(redacted):
            redacted = pattern.sub("[REDACTED:credential]", redacted)
            reasons.append("credential pattern")
    return redacted, reasons


def _fence_for(text: str, marker: str = "`") -> str:
    longest = 0
    for match in re.finditer(re.escape(marker) + "+", text):
        longest = max(longest, len(match.group(0)))
    return marker * max(3, longest + 1)


QA_HEADING = re.compile(r"^##[ \t]+(?P<qid>\S+)[ \t]+—[ \t]+version[ \t]+(?P<version>\d+)[ \t]*$")


class QaDocument(StrictModel):
    """Human-editable canonical Q&A: raw answers plus separate interpretations."""

    entries: list[PlanningAnswer] = Field(default_factory=list)
    interpretations: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def unique_current_answers(self):
        seen: set[str] = set()
        for entry in self.entries:
            key = f"{entry.question_id}:{entry.answer_version}"
            if key in seen:
                raise ValueError(f"Duplicate Q&A record {key}")
            seen.add(key)
        return self

    def current(self) -> list[PlanningAnswer]:
        latest: dict[str, PlanningAnswer] = {}
        for entry in self.entries:
            if entry.question_id not in latest or entry.answer_version > latest[entry.question_id].answer_version:
                latest[entry.question_id] = entry
        return [latest[key] for key in sorted(latest, key=lambda k: latest[k].question_order)]

    def history(self, question_id: str) -> list[PlanningAnswer]:
        return sorted((e for e in self.entries if e.question_id == question_id),
                      key=lambda e: e.answer_version)


def render_qa_document(document: QaDocument) -> str:
    """Render strict, human-editable Markdown without folding raw user text."""
    lines = ["# Planner Q&A record", "",
             "Raw responses are preserved verbatim in a length-checked fenced block.",
             "Planner interpretations are separate from the raw answers.", ""]
    for entry in sorted(document.entries, key=lambda e: (e.question_order, e.answer_version)):
        lines.extend([
            f"## {entry.question_id} — version {entry.answer_version}", "",
            f"- session_id: {entry.session_id}",
            f"- question_order: {entry.question_order}",
            f"- source: {entry.source}",
            f"- prior_version: {entry.prior_version if entry.prior_version is not None else 'none'}",
            f"- recorded_at: {entry.recorded_at}",
            f"- redacted: {str(entry.redacted).lower()}",
            f"- redaction_reason: {entry.redaction_reason or 'none'}",
            f"- saved_revision: {entry.saved_revision}",
            f"- delivery_id: {entry.delivery_id}",
            f"- delivery_state: {entry.delivery_state}",
            f"- answer_chars: {len(entry.raw_response)}", "",
            "### Question", "", entry.question_text, "",
            "### Raw response", "",
        ])
        fence = _fence_for(entry.raw_response)
        lines.extend([fence, entry.raw_response, fence, ""])
    for interpretation in document.interpretations:
        lines.extend(["## Interpretation", "", interpretation.strip(), ""])
    return "\n".join(lines).rstrip() + "\n"


def _parse_qa_metadata(block: str) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in block.splitlines():
        match = re.match(r"^- ([a-z_]+): (.*)$", line)
        if match:
            values[match.group(1)] = match.group(2)
    return values


def parse_qa_document(text: str) -> QaDocument:
    """Parse the canonical Q&A document, preserving raw answers exactly."""
    entries: list[PlanningAnswer] = []
    interpretations: list[str] = []
    heading = re.compile(r"(?m)^##[ \t]+(.+?)[ \t]*$")
    positions = [(m.start(), m.group(1), m.end()) for m in heading.finditer(text)]
    for index, (start, title, content_start) in enumerate(positions):
        end = positions[index + 1][0] if index + 1 < len(positions) else len(text)
        section = text[content_start:end]
        if title == "Interpretation":
            body = section.strip()
            if body:
                interpretations.append(body)
            continue
        match = QA_HEADING.match(f"## {title}")
        if not match:
            continue
        metadata = _parse_qa_metadata(section)
        question_match = re.search(r"(?ms)^### Question\n(.*?)(?=^### Raw response$)",
                                   section)
        if not question_match:
            raise ContractError(f"Q&A record {title}: missing Question block")
        question_text = question_match.group(1).strip("\n")
        raw_match = re.search(r"(?ms)^### Raw response\n(.*)$", section)
        if not raw_match:
            raise ContractError(f"Q&A record {title}: missing Raw response block")
        raw_block = raw_match.group(1)
        raw_block = raw_block.removeprefix("\n")
        raw_lines = raw_block.splitlines()
        if not raw_lines:
            raise ContractError(f"Q&A record {title}: empty Raw response block")
        opening = raw_lines[0]
        if not re.fullmatch(r"`{3,}", opening):
            raise ContractError(f"Q&A record {title}: raw response must use a fenced block")
        fence = opening
        close_index = None
        for number in range(len(raw_lines) - 1, 0, -1):
            if raw_lines[number] == fence:
                close_index = number
                break
        if close_index is None:
            raise ContractError(f"Q&A record {title}: unterminated raw response fence")
        raw_response = "\n".join(raw_lines[1:close_index])
        expected = metadata.get("answer_chars")
        if expected is not None and expected.isdigit():
            missing = int(expected) - len(raw_response)
            if 0 <= missing <= 2:
                raw_response += "\n" * missing
        try:
            answer = PlanningAnswer(
                session_id=metadata["session_id"],
                question_id=match.group("qid"),
                question_order=int(metadata["question_order"]),
                question_text=question_text,
                answer_version=int(match.group("version")),
                raw_response=raw_response,
                source=metadata["source"],
                prior_version=(None if metadata.get("prior_version", "none") == "none"
                               else int(metadata["prior_version"])),
                recorded_at=metadata["recorded_at"],
                redacted=metadata.get("redacted") == "true",
                redaction_reason=(None if metadata.get("redaction_reason", "none") == "none"
                                  else metadata["redaction_reason"]),
                saved_revision=metadata["saved_revision"],
                delivery_id=metadata["delivery_id"],
                delivery_state=metadata.get("delivery_state", "saved"),
            )
        except (KeyError, ValueError) as exc:
            raise ContractError(f"Q&A record {title}: invalid record ({exc})") from exc
        expected = metadata.get("answer_chars")
        if expected is not None and expected.isdigit() and int(expected) != len(raw_response):
            raise ContractError(
                f"Q&A record {title}: raw response length does not match answer_chars")
        entries.append(answer)
    return QaDocument(entries=entries, interpretations=interpretations)


def read_qa_document(path: Path) -> QaDocument:
    try:
        return parse_qa_document(Path(path).read_text(encoding="utf-8-sig"))
    except OSError as exc:
        raise ContractError(f"{path}: cannot read Q&A document: {exc.strerror or exc}") from exc


def write_qa_document(path: Path, document: QaDocument) -> None:
    from orch.store import atomic_write
    atomic_write(Path(path), render_qa_document(document))


# ---------------------------------------------------------------------------
# I3/I4 — accounting, investigation and attempt time records (w01 storage)
# ---------------------------------------------------------------------------

class AttemptRecord(StrictModel):
    attempt_id: str = Field(min_length=1)
    run_id: str = Field(min_length=1)
    round: int = Field(ge=1)
    issue_id: str | None = None
    assignment_id: str | None = None
    repair_ordinal: int = Field(default=0, ge=0)
    kind: Literal["initial", "repair", "revalidation", "reviewer", "investigator", "impact"]
    started_at: str | None = None
    completed_at: str | None = None
    outcome: Literal["running", "complete", "failed", "interrupted", "unknown"] = "running"
    output_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")

    @field_validator("started_at", "completed_at")
    @classmethod
    def timestamps_utc(cls, value):
        return None if value is None else _utc_timestamp(value)


class AccountingDiscrepancy(StrictModel):
    kind: str = Field(min_length=1)
    detail: str = Field(min_length=1)
    attempt_id: str | None = None
    issue_id: str | None = None
    event_ids: list[int] = Field(default_factory=list)


class AccountingAudit(StrictModel):
    audit_id: str = Field(min_length=1)
    candidate_commit: str = Field(pattern=r"^[0-9a-f]{40}$")
    state_revision: int = Field(ge=0)
    evidence_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    result: Literal["clean", "discrepant", "inconclusive"]
    expected_counts: dict[str, int] = Field(default_factory=dict)
    recorded_counts: dict[str, int] = Field(default_factory=dict)
    discrepancies: list[AccountingDiscrepancy] = Field(default_factory=list)
    event_ids: list[int] = Field(default_factory=list)
    attempt_ids: list[str] = Field(default_factory=list)
    recorded_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())


class InvestigationRecord(StrictModel):
    investigation_id: str = Field(min_length=1)
    audit_id: str = Field(min_length=1)
    evidence_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    attempt_id: str = Field(min_length=1)
    status: Literal["pending", "running", "complete", "failed", "interrupted"] = "pending"
    output_ref: str | None = None
    output_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    recorded_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())


class HumanDecision(StrictModel):
    actor: str = Field(min_length=1)
    rationale: str = Field(min_length=1)
    audit_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    action: Literal["accept_integrity_risk", "request_investigation", "reopen_in_scope"]
    recorded_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())


# ---------------------------------------------------------------------------
# I6/I7/I8 — acceptance, integration evidence, archive and cleanup records
# ---------------------------------------------------------------------------

def _absolute_text(value: str) -> str:
    if not value or not Path(value).is_absolute():
        raise ValueError("Expected an absolute OS path")
    return value


class ProductPath(StrictModel):
    path: str
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    mode: str = Field(default="100644", pattern=r"^[0-7]{6}$")
    deleted: bool = False

    @field_validator("path")
    @classmethod
    def absolute(cls, value):
        return _absolute_text(value)


class DeliveryAcceptance(StrictModel):
    acceptance_id: str = Field(min_length=1)
    actor: str = Field(min_length=1)
    accepted_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())
    candidate_commit: str = Field(pattern=r"^[0-9a-f]{40}$")
    baseline_commit: str = Field(pattern=r"^[0-9a-f]{40}$")
    original_target_ref: str = Field(min_length=1)
    product_paths: list[ProductPath] = Field(default_factory=list)
    review_bindings: dict[str, str] = Field(default_factory=dict)
    check_bindings: dict[str, str] = Field(default_factory=dict)


class IntegrationEvidence(StrictModel):
    evidence_id: str = Field(min_length=1)
    acceptance_id: str = Field(min_length=1)
    candidate_commit: str = Field(pattern=r"^[0-9a-f]{40}$")
    target_ref: str = Field(min_length=1)
    target_commit: str = Field(pattern=r"^[0-9a-f]{40}$")
    proof_kind: Literal["ancestry", "tree_equivalence", "failed"]
    reasons: list[str] = Field(default_factory=list)
    delivered_paths: list[ProductPath] = Field(default_factory=list)
    evidence_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    recorded_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())


class ImpactReview(StrictModel):
    review_id: str = Field(min_length=1)
    evidence_id: str = Field(min_length=1)
    attempt_id: str = Field(min_length=1)
    status: Literal["pending", "running", "complete", "failed"] = "pending"
    report_ref: str | None = None
    achieved: list[str] = Field(default_factory=list)
    missing: list[str] = Field(default_factory=list)
    deviations: list[str] = Field(default_factory=list)


class FinalDecision(StrictModel):
    decision_id: str = Field(min_length=1)
    actor: str = Field(min_length=1)
    acceptance_id: str = Field(min_length=1)
    target_commit: str = Field(pattern=r"^[0-9a-f]{40}$")
    evidence_id: str = Field(min_length=1)
    review_id: str = Field(min_length=1)
    action: Literal["revert_requested", "accept_as_is"]
    rationale: str = Field(min_length=1)
    overrides_integration_proof: bool = False
    deviations: list[str] = Field(default_factory=list)
    recorded_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())

    @model_validator(mode="after")
    def override_is_explicit(self):
        if (self.action == "accept_as_is" and self.overrides_integration_proof
                and not self.rationale.strip()):
            raise ValueError("An explicit proof override requires a rationale")
        return self


class ArchiveEntry(StrictModel):
    path: str
    size: int = Field(ge=0)
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")


class ArchiveReceipt(StrictModel):
    archive_id: str = Field(min_length=1)
    state: Literal["pending", "verified", "failed"] = "pending"
    path: str | None = None
    inventory_hash: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    entries: list[ArchiveEntry] = Field(default_factory=list)
    accepted_commit: str = Field(pattern=r"^[0-9a-f]{40}$")
    target_commit: str = Field(pattern=r"^[0-9a-f]{40}$")
    verification_complete: bool = False
    retained_resources: list[str] = Field(default_factory=list)
    recorded_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())

    @model_validator(mode="after")
    def verified_has_inventory(self):
        if self.state == "verified" and (not self.path or not self.inventory_hash
                                         or not self.verification_complete):
            raise ValueError("A verified archive needs a path, inventory hash and verification")
        return self


class RepositoryOperation(StrictModel):
    ticket_id: str = Field(min_length=1)
    request_order: int = Field(ge=0)
    run_id: str = Field(min_length=1)
    operation_id: str = Field(min_length=1)
    git_common_dir: str
    process_identity: str = Field(min_length=1)
    lease_outcome: Literal["acquired", "waiting", "expired", "released", "failed"]
    acquired_at: str | None = None
    released_at: str | None = None

    @field_validator("git_common_dir")
    @classmethod
    def absolute(cls, value):
        return _absolute_text(value)


class CleanupResource(StrictModel):
    id: str = Field(min_length=1)
    kind: Literal["worktree", "branch"]
    path: str | None = None
    ref: str | None = None
    head: str = Field(min_length=1)


class CleanupAuthorization(StrictModel):
    authorization_id: str = Field(min_length=1)
    actor: str = Field(min_length=1)
    verification_id: str = Field(min_length=1)
    final_decision_id: str = Field(min_length=1)
    archive_id: str = Field(min_length=1)
    resources: list[CleanupResource] = Field(default_factory=list)
    ref_hashes: dict[str, str] = Field(default_factory=dict)
    preview_token: str = Field(min_length=1)
    expires_on_change: bool = True
    recorded_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())


class OperationReceipt(StrictModel):
    id: str = Field(min_length=1)
    state: Literal["pending", "complete", "unknown"] = "pending"
    original_response: dict | None = None


# ---------------------------------------------------------------------------
# I9 — strict shared gateway contracts (version 1)
# ---------------------------------------------------------------------------

GATEWAY_VERSION = 1

GATEWAY_OPERATIONS: tuple[str, ...] = (
    "operation.receipt",
    "development.list",
    "development.create",
    "status.get",
    "workflow.action",
    "conversation.start",
    "conversation.attach",
    "conversation.history",
    "conversation.finish_planning",
    "conversation.exit",
    "chat.send",
    "answers.save",
    "answers.notify",
    "feedback.get",
    "feedback.save",
    "feedback.submit",
    "models.catalog",
    "settings.get",
    "settings.models.set",
    "settings.archive.set",
    "files.pick",
    "files.read",
    "files.save",
    "node.output.read",
    "audit.get",
    "audit.decide",
    "integration.verify",
    "integration.review",
    "integration.decide",
    "archive.create",
    "cleanup.preview",
    "cleanup.confirm",
    "events.subscribe",
)

RUN_BOUND_OPERATIONS = frozenset({
    "status.get", "workflow.action", "conversation.start", "conversation.attach",
    "conversation.history", "conversation.finish_planning", "conversation.exit",
    "chat.send", "answers.save", "answers.notify", "feedback.get", "feedback.save",
    "feedback.submit", "files.read", "files.save",
    "node.output.read", "audit.get", "audit.decide", "integration.verify",
    "integration.review",
    "integration.decide", "archive.create", "cleanup.preview", "cleanup.confirm",
    "events.subscribe",
})

MUTATING_OPERATIONS = frozenset({
    "development.create", "workflow.action", "conversation.start",
    "conversation.finish_planning", "conversation.exit", "chat.send",
    "answers.save", "answers.notify", "feedback.save", "feedback.submit",
    "settings.models.set", "settings.archive.set",
    "files.save", "audit.decide", "integration.verify", "integration.review",
    "integration.decide", "archive.create", "cleanup.confirm",
})

NULL_REVISION_OPERATIONS = frozenset({
    "development.list", "operation.receipt", "models.catalog", "files.pick",
})

# Successful run-scoped responses that must report the current observed run
# authority. This is derived from the existing operation sets rather than a second
# authority domain: settings mutations keep their config revision and development
# creation keeps the registry revision. A legacy observation may still omit the
# revision; it stays readable but cannot supply mutation authority.
RUN_AUTHORITY_OPERATIONS = frozenset(
    (MUTATING_OPERATIONS & RUN_BOUND_OPERATIONS) | {"status.get", "feedback.get"}
)

GATEWAY_ERROR_CODES: tuple[str, ...] = (
    "invalid_request", "unsupported_version", "stale_revision", "stale_document",
    "idempotency_conflict", "approval_required", "capability_unavailable",
    "input_busy", "preflight_required", "cursor_gap", "operation_interrupted",
)

GATEWAY_EXIT_STATUS = {
    "validation": 2,
    "conflict": 3,
    "approval_required": 4,
    "infrastructure": 5,
    "check": 6,
    "interrupted": 7,
}


class GatewayError(StrictModel):
    category: Literal["validation", "approval_required", "infrastructure", "check",
                      "conflict", "interrupted"]
    code: Literal[
        "invalid_request", "unsupported_version", "stale_revision", "stale_document",
        "idempotency_conflict", "approval_required", "capability_unavailable",
        "input_busy", "preflight_required", "cursor_gap", "operation_interrupted",
    ]
    message: str = Field(min_length=1)
    retryable: bool = False
    details: dict = Field(default_factory=dict)


class Ref(StrictModel):
    path: str
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("path")
    @classmethod
    def absolute(cls, value):
        return _absolute_text(value)


class GatewayPlanDocument(StrictModel):
    """Authoritative canonical plan reference for one run status observation.

    ``document`` is the current canonical plan Markdown of the selected
    registry entry's plan directory. ``approved_sha256`` is the recorded
    approval hash for that exact canonical input, never the current hash
    substituted as approval. ``None`` means the approval identity is
    unavailable; callers must not label the document approved then.
    """

    document: Ref
    approved_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")


class GatewayNodeOutput(StrictModel):
    """Read-only recorded Markdown output of one evidenced node attempt.

    ``text`` is the bounded content actually read, ``document`` is the resolved
    reference with the single observed hash, and ``editable`` is always false:
    recorded node output is never saved through this contract.
    """

    document: Ref
    text: str
    editable: Literal[False] = False


class GatewayRun(StrictModel):
    id: str = Field(min_length=1)
    slug: str = Field(min_length=1)
    project_root: str
    requirement_path: str
    original_target_ref: str = Field(min_length=1)
    baseline_commit: str = Field(pattern=r"^[0-9a-f]{40}$")
    phase: str = Field(min_length=1)
    stage: str = Field(min_length=1)
    revision: str = Field(min_length=1)
    planning_ready: bool
    execution_approved: bool
    delivery_accepted: bool
    finally_finished: bool
    blocked_reason: str | None = None

    @field_validator("project_root", "requirement_path")
    @classmethod
    def absolute(cls, value):
        return _absolute_text(value)


class GatewayAction(StrictModel):
    id: str = Field(min_length=1)
    enabled: bool
    reason: str | None = None

    @model_validator(mode="after")
    def disabled_has_reason(self):
        if not self.enabled and not self.reason:
            raise ValueError("A disabled action requires a reason")
        return self


class GatewayNode(StrictModel):
    """One status node. ``parent_id`` is containment; ``predecessor_ids`` is causal.

    ``predecessor_ids`` lists the immediate incoming causal edges, ordered by
    stable event order. An empty list means either a genuine root of the current
    snapshot or unknown legacy history; consumers must never infer sequence from
    array position and must label the gap as unavailable instead of inventing an
    edge. Missing legacy data loads with the empty default and is not rewritten.
    """

    id: str = Field(min_length=1)
    parent_id: str | None = None
    visit_id: str = Field(min_length=1)
    attempt_id: str | None = None
    stage: str = Field(min_length=1)
    kind: Literal["stage", "attempt", "retry", "failure", "interruption", "placeholder"]
    state: Literal["future", "running", "complete", "failed", "interrupted", "human_required"]
    started_at: str | None = None
    completed_at: str | None = None
    output_refs: list[Ref] = Field(default_factory=list)
    predecessor_ids: list[str] = Field(default_factory=list)

    @field_validator("started_at", "completed_at")
    @classmethod
    def timestamps_utc(cls, value):
        return None if value is None else _utc_timestamp(value)

    @field_validator("predecessor_ids")
    @classmethod
    def predecessor_edges_are_unique(cls, value):
        for item in value:
            if not isinstance(item, str) or not item.strip():
                raise ValueError("predecessor_ids entries must be non-empty strings")
        if len(set(value)) != len(value):
            raise ValueError("predecessor_ids contains a duplicate edge")
        return value

    @model_validator(mode="after")
    def predecessor_is_not_self(self):
        if self.id in self.predecessor_ids:
            raise ValueError("predecessor_ids contains a self-edge")
        return self


def _validate_causal_graph(nodes: Sequence[GatewayNode],
                           current_node_id: str | None) -> None:
    """Reject duplicate ids, dangling references and directed cycles in a snapshot."""
    ids = [node.id for node in nodes]
    if len(set(ids)) != len(ids):
        raise ValueError("nodes must have unique ids within one status snapshot")
    known = set(ids)
    if current_node_id is not None and current_node_id not in known:
        raise ValueError("current_node_id must reference a node in the snapshot")
    successors: dict[str, list[str]] = {node_id: [] for node_id in known}
    indegree: dict[str, int] = {node_id: 0 for node_id in known}
    for node in nodes:
        for predecessor in node.predecessor_ids:
            if predecessor not in known:
                raise ValueError(
                    f"dangling predecessor reference {predecessor!r} on node {node.id!r}")
            successors[predecessor].append(node.id)
            indegree[node.id] += 1
    ready = [node_id for node_id, degree in indegree.items() if degree == 0]
    ordered = 0
    while ready:
        node_id = ready.pop()
        ordered += 1
        for child in successors[node_id]:
            indegree[child] -= 1
            if indegree[child] == 0:
                ready.append(child)
    if ordered != len(nodes):
        raise ValueError("predecessor_ids must not contain a directed cycle")


WATCH_SNAPSHOT_COLUMNS: tuple[str, ...] = (
    "Agent",
    "Status",
    "Attempt",
    "Provider",
    "Model",
    "Elapsed",
    "Last activity (local)",
    "Checks",
    "Output",
)


class GatewayWatchRow(StrictModel):
    """One literal watch table row captured at a single observation.

    ``cells`` follow ``WATCH_SNAPSHOT_COLUMNS`` exactly. The output cell is the
    complete permitted watch output for that row before the interface applies
    its five-line preview; browsers never parse terminal markup or wrapped
    console text.
    """

    logical_id: str = Field(min_length=1)
    attempt_id: str | None = None
    cells: list[str]

    @field_validator("cells")
    @classmethod
    def exact_literal_cells(cls, value):
        if len(value) != len(WATCH_SNAPSHOT_COLUMNS):
            raise ValueError(
                "watch row must contain exactly "
                f"{len(WATCH_SNAPSHOT_COLUMNS)} cells in the declared column order")
        return value


class GatewayWatchSnapshot(StrictModel):
    """Structured watch table for one status observation.

    Absent on legacy status records. A present snapshot always carries the
    declared columns, and every row identity is unique by logical id and
    attempt. ``watch_text`` remains the ordinary complete console rendering
    and is not derived from this table.
    """

    columns: list[str] = Field(
        default_factory=lambda: list(WATCH_SNAPSHOT_COLUMNS))
    rows: list[GatewayWatchRow] = Field(default_factory=list)

    @field_validator("columns")
    @classmethod
    def declared_columns_only(cls, value):
        if tuple(value) != WATCH_SNAPSHOT_COLUMNS:
            raise ValueError(
                "watch snapshot columns must equal the declared watch columns in order")
        return value

    @model_validator(mode="after")
    def rows_are_unique(self):
        seen = set()
        for row in self.rows:
            key = (row.logical_id, row.attempt_id)
            if key in seen:
                raise ValueError(
                    f"watch snapshot repeats row identity {row.logical_id!r}")
            seen.add(key)
        return self


class GatewayAnswer(StrictModel):
    question_id: str = Field(min_length=1)
    answer_version: int = Field(ge=1)
    document: Ref
    raw_response: str
    redacted: bool
    saved_revision: str = Field(min_length=1)
    delivery: dict


FEEDBACK_QUESTION_ID = "testing_feedback"


class FeedbackContext(StrictModel):
    """Exact identity of one run's current human-test feedback gate.

    ``node_id`` and ``visit_id`` name one evidenced NOTIFY visit, ``candidate_sha``
    is the forty-character lower-case hex candidate under test and ``cycle`` is the
    positive lifecycle cycle of that exact gate. Authority always comes from the
    run record, never from browser selection, node order, Git HEAD or a timestamp.
    """

    node_id: str = Field(min_length=1)
    visit_id: str = Field(min_length=1)
    candidate_sha: str = Field(pattern=r"^[0-9a-f]{40}$")
    cycle: int = Field(ge=1)

    @field_validator("node_id", "visit_id")
    @classmethod
    def non_blank(cls, value):
        if not value.strip():
            raise ValueError("feedback context identities must not be blank")
        return value


def _feedback_answer_identity(answer: GatewayAnswer, document: Ref | None) -> None:
    if answer.question_id != FEEDBACK_QUESTION_ID:
        raise ValueError(
            f"feedback answers must use the reserved question_id {FEEDBACK_QUESTION_ID!r}")
    if document is not None and answer.document.path != document.path:
        raise ValueError("feedback answer must reference the canonical feedback document")


def _latest_answer_version_integer(value):
    """Accept only a real integer or null; JSON producers always send an integer."""
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(  # noqa: TRY004 - pydantic surfaces ValueError as ValidationError
            "latest_answer_version must be a positive integer or null")
    return value


class GatewayFeedbackObservation(StrictModel):
    """Optional status projection of the current authoritative human-test gate.

    Present only when the run has one evidenced current AWAITING_TEST / NOTIFY
    visit. ``document`` is the canonical feedback file when it exists and
    ``answer`` is the latest saved version for this context. Older status records
    load with the whole projection null and never gain active controls.
    """

    context: FeedbackContext
    document: Ref | None = None
    answer: GatewayAnswer | None = None
    # Optional additive recovery observation. It is the latest durable feedback
    # version for this exact context, independent of whether ``answer`` matches
    # the currently observed external bytes. ``None`` means either no durable
    # history or a legacy record that predates this field; consumers must not
    # treat the latter as version zero or as permission to erase history.
    latest_answer_version: int | None = Field(default=None, ge=1)

    @field_validator("latest_answer_version", mode="before")
    @classmethod
    def integer_version(cls, value):
        return _latest_answer_version_integer(value)

    @model_validator(mode="after")
    def answer_belongs_to_document(self):
        if self.answer is not None:
            if self.document is None:
                raise ValueError("a feedback answer requires a canonical document")
            _feedback_answer_identity(self.answer, self.document)
            if self.latest_answer_version is not None \
                    and self.answer.answer_version != self.latest_answer_version:
                raise ValueError(
                    "a matching feedback answer version must equal "
                    "latest_answer_version")
        return self


class GatewayStatus(StrictModel):
    run: GatewayRun
    actions: list[GatewayAction] = Field(default_factory=list)
    nodes: list[GatewayNode] = Field(default_factory=list)
    current_node_id: str | None = None
    issues_summary: dict = Field(default_factory=dict)
    planner_sessions: list[dict] = Field(default_factory=list)
    agent_activity: list[dict] = Field(default_factory=list)
    watch_text: str = ""
    # Optional additive watch table; ``None`` means the observation predates
    # this field and the interface must label the table unavailable rather than
    # reconstructing rows from console text.
    watch_snapshot: GatewayWatchSnapshot | None = None

    # Optional additive canonical plan reference. ``None`` means the selected
    # run has no available canonical plan metadata (for example a legacy run);
    # consumers must show the plan unavailable rather than falling back to the
    # project root or another development's plan.
    plan_document: GatewayPlanDocument | None = None

    # Optional additive current human-test feedback projection. ``None`` means
    # the run has no evidenced current gate or the observation predates this
    # field; historical NOTIFY visits stay read-only and never gain controls.
    testing_feedback: GatewayFeedbackObservation | None = None

    @model_validator(mode="after")
    def causal_graph_is_valid(self):
        _validate_causal_graph(self.nodes, self.current_node_id)
        return self


class GatewayConversation(StrictModel):
    id: str = Field(min_length=1)
    attempt_id: str = Field(min_length=1)
    adapter: Literal["codex", "opencode"]
    adapter_session_id: str | None = None
    state: Literal["starting", "ready", "busy", "exiting", "exited", "interrupted", "failed"]
    resumed: bool


class GatewayFeedbackGet(StrictModel):
    """One read of the canonical feedback document for an exact context.

    An absent document yields an empty text and null reference; the read never
    creates the file and never falls back to planning Q&A or a project-root file.
    """

    context: FeedbackContext
    document: Ref | None = None
    text: str
    answer: GatewayAnswer | None = None
    # Optional additive recovery observation. It is the latest durable feedback
    # version for this exact context even when the current external bytes no
    # longer match ``answer`` (in that case ``answer`` stays null). Reading never
    # creates a version. ``None`` means no durable history or a legacy record
    # whose version metadata is unknown, never version zero.
    latest_answer_version: int | None = Field(default=None, ge=1)

    @field_validator("latest_answer_version", mode="before")
    @classmethod
    def integer_version(cls, value):
        return _latest_answer_version_integer(value)

    @model_validator(mode="after")
    def absent_document_is_empty(self):
        if self.document is None:
            if self.text:
                raise ValueError("an absent feedback document has empty text")
            if self.answer is not None:
                raise ValueError("an absent feedback document has no saved answer")
        elif self.answer is not None:
            _feedback_answer_identity(self.answer, self.document)
        if self.answer is not None and self.latest_answer_version is not None \
                and self.answer.answer_version != self.latest_answer_version:
            raise ValueError(
                "a matching feedback answer version must equal "
                "latest_answer_version")
        return self


class GatewayFeedbackSave(StrictModel):
    """One saved feedback version; saving never starts a model or approves."""

    context: FeedbackContext
    answer: GatewayAnswer

    @model_validator(mode="after")
    def saved_answer_shape(self):
        _feedback_answer_identity(self.answer, None)
        if self.answer.delivery.get("state") != "saved":
            raise ValueError("feedback.save returns a saved delivery")
        return self


class GatewayFeedbackSubmit(StrictModel):
    """Result of submitting one exact durable saved feedback version.

    ``conversation`` is null when no usable conversation was available or the
    broker did not accept the turn; in that case the answer keeps its saved
    delivery state and nothing is claimed as submitted.
    """

    context: FeedbackContext
    answer: GatewayAnswer
    conversation: GatewayConversation | None = None

    @model_validator(mode="after")
    def submit_shape(self):
        _feedback_answer_identity(self.answer, None)
        state = self.answer.delivery.get("state")
        if state not in {"saved", "submitted"}:
            raise ValueError("feedback.submit returns saved or submitted delivery")
        if self.conversation is None and state != "saved":
            raise ValueError("without a conversation the saved version is not submitted")
        if self.conversation is not None and state != "submitted":
            raise ValueError("an accepted submission is marked submitted")
        return self


class GatewayModel(StrictModel):
    id: str = Field(min_length=1)
    display_name: str = Field(min_length=1)
    provider: str = Field(min_length=1)
    reasoning_choices: list[str] = Field(default_factory=list)
    source: str = Field(min_length=1)


class GatewaySetting(StrictModel):
    role: str = Field(min_length=1)
    adapter: str = Field(min_length=1)
    model: str = Field(min_length=1)
    reasoning: str | None = None
    model_source: str = Field(min_length=1)
    reasoning_source: str = Field(min_length=1)


class GatewaySettings(StrictModel):
    scope: Literal["global", "repo", "feature"]
    target_project: str | None = None
    config_revision: str = Field(min_length=1)
    roles: list[GatewaySetting] = Field(default_factory=list)
    archive_destination: str | None = None
    approval_required: bool


class GatewayLifecycleSuccess(StrictModel):
    status: GatewayStatus
    receipt: OperationReceipt


class GatewayVerification(StrictModel):
    id: str = Field(min_length=1)
    acceptance_id: str = Field(min_length=1)
    candidate_commit: str = Field(pattern=r"^[0-9a-f]{40}$")
    target_ref: str = Field(min_length=1)
    target_commit: str = Field(pattern=r"^[0-9a-f]{40}$")
    proof: Literal["ancestry", "tree_equivalence", "failed"]
    reasons: list[str] = Field(default_factory=list)
    evidence: Ref


class GatewayReview(StrictModel):
    id: str = Field(min_length=1)
    verification_id: str = Field(min_length=1)
    state: Literal["pending", "running", "complete", "failed"]
    report: Ref | None = None
    achieved: list[str] = Field(default_factory=list)
    missing: list[str] = Field(default_factory=list)
    deviations: list[str] = Field(default_factory=list)


class GatewayArchive(StrictModel):
    id: str = Field(min_length=1)
    state: Literal["pending", "verified", "failed"]
    path: str | None = None
    inventory: Ref | None = None
    receipt: Ref | None = None
    retained_resources: list[str] = Field(default_factory=list)


class GatewayCleanupPreview(StrictModel):
    token: str = Field(min_length=1)
    verification_id: str = Field(min_length=1)
    final_decision_id: str = Field(min_length=1)
    archive_id: str = Field(min_length=1)
    resources: list[CleanupResource] = Field(default_factory=list)
    blocked_reasons: list[str] = Field(default_factory=list)
    expires_on_change: bool = True


class GatewayPickerResult(StrictModel):
    cancelled: bool
    path: str | None = None

    @model_validator(mode="after")
    def cancel_shape(self):
        if self.cancelled and self.path is not None:
            raise ValueError("A cancelled picker has no selected path")
        if not self.cancelled and not self.path:
            raise ValueError("A successful picker needs an absolute path")
        return self


# Per-operation params. Extra keys are rejected by each strict model and the
# request validator re-checks the operation/params pairing.
class EmptyParams(StrictModel):
    pass


class ReceiptParams(StrictModel):
    id: str

    @field_validator("id")
    @classmethod
    def uuid_text(cls, value):
        uuid.UUID(value)
        return value


class DevelopmentCreateParams(StrictModel):
    slug: str
    project_root: str
    requirement_path: str
    target_ref: str | None = None

    @field_validator("project_root", "requirement_path")
    @classmethod
    def absolute(cls, value):
        return _absolute_text(value)


class WorkflowActionParams(StrictModel):
    action: Literal["next", "start_auto", "pause", "resume", "abort",
                    "approve_execution", "accept_delivery", "reopen"]
    notes_document: Ref | None = None

    @model_validator(mode="after")
    def notes_only_for_reopen(self):
        if self.notes_document is not None and self.action != "reopen":
            raise ValueError("notes_document is only valid for reopen")
        if self.notes_document is not None and not self.notes_document.path.endswith(".md"):
            raise ValueError("notes_document must be a Markdown document")
        return self


class ConversationStartParams(StrictModel):
    purpose: Literal["planning", "testing_feedback"]
    adapter: Literal["codex", "opencode"]
    resume_id: str | None = None
    # Additive round-six binding. ``None`` is the legacy planning default; a
    # testing-feedback conversation requires the exact gate context and a
    # planning conversation refuses one.
    feedback_context: FeedbackContext | None = None

    @model_validator(mode="after")
    def feedback_context_shape(self):
        if self.purpose == "testing_feedback" and self.feedback_context is None:
            raise ValueError("testing_feedback requires feedback_context")
        if self.purpose == "planning" and self.feedback_context is not None:
            raise ValueError("planning requires feedback_context null")
        return self


class ConversationIdParams(StrictModel):
    conversation_id: str


class ChatSendParams(StrictModel):
    conversation_id: str
    purpose: Literal["answer", "testing_feedback"]
    question_id: str | None = None
    text: str
    prior_answer_version: int | None = None

    @model_validator(mode="after")
    def question_shape(self):
        if self.purpose == "testing_feedback" and self.question_id is not None:
            raise ValueError("testing_feedback requires question_id null")
        if self.purpose == "answer" and not self.question_id:
            raise ValueError("answer requires an existing question_id")
        return self


class AnswersSaveParams(StrictModel):
    question_id: str = Field(min_length=1)
    raw_response: str
    prior_answer_version: int | None = None
    expected_document_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class AnswersNotifyParams(StrictModel):
    question_id: str = Field(min_length=1)
    answer_version: int = Field(ge=1)
    conversation_id: str | None = None


class FeedbackGetParams(StrictModel):
    context: FeedbackContext


class FeedbackSaveParams(StrictModel):
    context: FeedbackContext
    text: str
    expected_document_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    prior_answer_version: int | None = Field(default=None, ge=1)


class FeedbackSubmitParams(StrictModel):
    context: FeedbackContext
    answer_version: int = Field(ge=1)
    conversation_id: str | None = None

    @field_validator("conversation_id")
    @classmethod
    def non_blank(cls, value):
        if value is not None and not value.strip():
            raise ValueError("conversation_id must be non-empty or null")
        return value


class ModelsCatalogParams(StrictModel):
    adapter: Literal["codex", "opencode"]


class SettingsScopeParams(StrictModel):
    scope: Literal["global", "repo", "feature"]
    target_project: str | None = None

    @field_validator("target_project")
    @classmethod
    def absolute(cls, value):
        return None if value is None else _absolute_text(value)

    @model_validator(mode="after")
    def target_shape(self):
        if self.scope == "global" and self.target_project is not None:
            raise ValueError("global settings require target_project null")
        if self.scope == "repo" and self.target_project is None:
            raise ValueError("repo settings require an absolute target_project")
        if self.scope == "feature" and self.target_project is not None:
            raise ValueError("feature settings use the run, not target_project")
        return self


class SettingsModelsSetParams(SettingsScopeParams):
    role: str = Field(min_length=1)
    adapter: Literal["codex", "opencode"] | None = None
    model: str | None = None
    reasoning: str | None = None

    @model_validator(mode="after")
    def replacement_shape(self):
        if self.role == "replacement":
            if self.adapter is not None or self.model is not None:
                raise ValueError("replacement requires adapter null and model null")
        elif not self.adapter or not self.model:
            raise ValueError("ordinary roles require adapter and model")
        return self


class SettingsArchiveSetParams(SettingsScopeParams):
    archive_destination: str

    @field_validator("archive_destination")
    @classmethod
    def absolute(cls, value):
        return _absolute_text(value)


class FilesPickParams(StrictModel):
    kind: Literal["project_directory", "requirement_markdown", "archive_directory"]
    initial_path: str | None = None

    @field_validator("initial_path")
    @classmethod
    def absolute(cls, value):
        return None if value is None else _absolute_text(value)


def _markdown_absolute(value: str) -> str:
    _absolute_text(value)
    if not value.lower().endswith(".md"):
        raise ValueError("Expected a Markdown path")
    return value


class FilesReadParams(StrictModel):
    kind: Literal["requirement", "plan", "qa", "testing_feedback"]
    path: str

    @field_validator("path")
    @classmethod
    def markdown(cls, value):
        return _markdown_absolute(value)


class FilesSaveParams(FilesReadParams):
    text: str
    expected_document_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class NodeOutputReadParams(StrictModel):
    """Read one recorded node output document; never a caller-chosen file.

    The node is resolved inside the selected run's authoritative evidence
    graph, and the requested reference must be one of that exact node's
    recorded output references. The handler owns that resolution; this contract
    only refuses empty identities and malformed references.
    """

    node_id: str = Field(min_length=1)
    document: Ref

    @field_validator("node_id")
    @classmethod
    def non_blank(cls, value):
        if not value.strip():
            raise ValueError("node_id must not be blank")
        return value


class AuditGetParams(EmptyParams):
    pass


class AuditDecideParams(StrictModel):
    audit_id: str = Field(min_length=1)
    action: Literal["accept_integrity_risk", "request_investigation", "reopen_in_scope"]
    reason: str = Field(min_length=1)
    operator: str = Field(min_length=1)


class IntegrationVerifyParams(StrictModel):
    acceptance_id: str = Field(min_length=1)
    target_ref: str = Field(min_length=1)


class IntegrationReviewParams(StrictModel):
    verification_id: str = Field(min_length=1)


class IntegrationDecideParams(StrictModel):
    verification_id: str = Field(min_length=1)
    review_id: str = Field(min_length=1)
    action: Literal["revert_requested", "accept_as_is"]
    overrides_integration_proof: bool
    reason: str = Field(min_length=1)
    operator: str = Field(min_length=1)


class ArchiveCreateParams(StrictModel):
    acceptance_id: str = Field(min_length=1)
    final_decision_id: str = Field(min_length=1)
    destination: str

    @field_validator("destination")
    @classmethod
    def absolute(cls, value):
        return _absolute_text(value)


class CleanupPreviewParams(StrictModel):
    verification_id: str = Field(min_length=1)
    final_decision_id: str = Field(min_length=1)
    archive_id: str = Field(min_length=1)


class CleanupConfirmParams(StrictModel):
    preview_token: str = Field(min_length=1)
    operator: str = Field(min_length=1)
    reason: str = Field(min_length=1)


class EventsSubscribeParams(StrictModel):
    source: Literal["journal", "conversation"]
    conversation_id: str | None = None
    after: str | None = None

    @model_validator(mode="after")
    def source_shape(self):
        if self.source == "conversation" and not self.conversation_id:
            raise ValueError("conversation source requires conversation_id")
        if self.source == "journal" and self.conversation_id is not None:
            raise ValueError("journal source requires conversation_id null")
        return self


GATEWAY_PARAMS: dict[str, type[StrictModel]] = {
    "operation.receipt": ReceiptParams,
    "development.list": EmptyParams,
    "development.create": DevelopmentCreateParams,
    "status.get": EmptyParams,
    "workflow.action": WorkflowActionParams,
    "conversation.start": ConversationStartParams,
    "conversation.attach": ConversationIdParams,
    "conversation.history": ConversationIdParams,
    "conversation.finish_planning": ConversationIdParams,
    "conversation.exit": ConversationIdParams,
    "chat.send": ChatSendParams,
    "answers.save": AnswersSaveParams,
    "answers.notify": AnswersNotifyParams,
    "feedback.get": FeedbackGetParams,
    "feedback.save": FeedbackSaveParams,
    "feedback.submit": FeedbackSubmitParams,
    "models.catalog": ModelsCatalogParams,
    "settings.get": SettingsScopeParams,
    "settings.models.set": SettingsModelsSetParams,
    "settings.archive.set": SettingsArchiveSetParams,
    "files.pick": FilesPickParams,
    "files.read": FilesReadParams,
    "files.save": FilesSaveParams,
    "node.output.read": NodeOutputReadParams,
    "audit.get": AuditGetParams,
    "audit.decide": AuditDecideParams,
    "integration.verify": IntegrationVerifyParams,
    "integration.review": IntegrationReviewParams,
    "integration.decide": IntegrationDecideParams,
    "archive.create": ArchiveCreateParams,
    "cleanup.preview": CleanupPreviewParams,
    "cleanup.confirm": CleanupConfirmParams,
    "events.subscribe": EventsSubscribeParams,
}

# Exact success result shapes, used by golden-fixture validation and consumers.
_GATEWAY_RESULTS: dict[str, type[StrictModel]] = {
    "operation.receipt": type("OperationReceiptResult", (StrictModel,), {
        "__annotations__": {"receipt": OperationReceipt}}),
    "development.list": type("DevelopmentListResult", (StrictModel,), {
        "__annotations__": {"developments": list[GatewayRun]}}),
    "development.create": type("DevelopmentCreateResult", (StrictModel,), {
        "__annotations__": {"run": GatewayRun}}),
    "status.get": GatewayStatus,
    "workflow.action": GatewayLifecycleSuccess,
    "settings.get": GatewaySettings,
    "settings.models.set": GatewaySettings,
    "settings.archive.set": GatewaySettings,
    "models.catalog": type("ModelsCatalogResult", (StrictModel,), {
        "__annotations__": {"adapter": Literal["codex", "opencode"], "available": bool,
                            "models": list[GatewayModel]}}),
    "files.pick": GatewayPickerResult,
    "node.output.read": GatewayNodeOutput,
    "feedback.get": GatewayFeedbackGet,
    "feedback.save": GatewayFeedbackSave,
    "feedback.submit": GatewayFeedbackSubmit,
    "audit.get": type("AuditGetResult", (StrictModel,), {
        "__annotations__": {"audit_id": str | None,
                            "result": Literal["clean", "discrepant", "inconclusive"] | None,
                            "report": Ref | None, "investigation": Ref | None,
                            "decision": Ref | None}}),
    "integration.verify": GatewayVerification,
    "integration.review": type("IntegrationReviewResult", (StrictModel,), {
        "__annotations__": {"review": GatewayReview, "receipt": OperationReceipt}}),
    "integration.decide": type("IntegrationDecideResult", (StrictModel,), {
        "__annotations__": {"decision": Ref, "target_commit": str, "status": GatewayStatus}}),
    "archive.create": GatewayArchive,
    "cleanup.preview": GatewayCleanupPreview,
}


class GatewayRequest(StrictModel):
    version: Literal[1]
    request_id: str
    operation: Literal[
        "operation.receipt", "development.list", "development.create", "status.get",
        "workflow.action", "conversation.start", "conversation.attach",
        "conversation.history", "conversation.finish_planning", "conversation.exit",
        "chat.send", "answers.save", "answers.notify", "feedback.get",
        "feedback.save", "feedback.submit", "models.catalog",
        "settings.get", "settings.models.set", "settings.archive.set", "files.pick",
        "files.read", "files.save", "node.output.read", "audit.get", "audit.decide",
        "integration.verify", "integration.review", "integration.decide",
        "archive.create", "cleanup.preview", "cleanup.confirm", "events.subscribe",
    ]
    run_id: str | None = None
    expected_revision: str | None = None
    params: dict = Field(default_factory=dict)

    @field_validator("request_id")
    @classmethod
    def request_uuid(cls, value):
        uuid.UUID(value)
        return value

    @model_validator(mode="after")
    def operation_contract(self):
        if self.operation in RUN_BOUND_OPERATIONS and not self.run_id:
            raise ValueError(f"{self.operation} requires run_id")
        if (self.operation == "development.list" and self.run_id is not None):
            raise ValueError("development.list is not run-bound")
        if self.operation in NULL_REVISION_OPERATIONS:
            if self.expected_revision is not None:
                raise ValueError(f"{self.operation} requires expected_revision null")
        elif self.operation in MUTATING_OPERATIONS:
            if not self.expected_revision:
                raise ValueError(f"{self.operation} requires the current authority revision")
        elif self.operation != "events.subscribe" and self.expected_revision is not None:
            raise ValueError(f"{self.operation} is a read and requires expected_revision null")
        model = GATEWAY_PARAMS[self.operation]
        try:
            parsed = model.model_validate(self.params)
            parsed.model_dump(mode="json")
        except ValidationError as exc:
            raise ValueError(
                f"invalid params for {self.operation}: {validation_detail(exc, model)}") from exc
        if self.operation.startswith("settings."):
            scope = getattr(parsed, "scope", None)
            if scope == "feature" and not self.run_id:
                raise ValueError(f"{self.operation} with feature scope requires run_id")
            if scope in {"global", "repo"} and self.run_id:
                raise ValueError(f"{self.operation} with {scope} scope requires run_id null")
        return self

    def parsed_params(self) -> StrictModel:
        return GATEWAY_PARAMS[self.operation].model_validate(self.params)


class GatewayResponse(StrictModel):
    version: Literal[1] = 1
    request_id: str
    operation: str
    run_id: str | None = None
    revision: str | None = Field(default=None, min_length=1)
    replayed: bool = False
    result: dict | None = None
    error: GatewayError | None = None

    @model_validator(mode="after")
    def exactly_one_outcome(self):
        if (self.result is None) == (self.error is None):
            raise ValueError("Exactly one of result/error must be non-null")
        return self

    def validate_result(self) -> None:
        """Check a success payload against the exact operation result contract."""
        if self.result is None:
            return
        model = _GATEWAY_RESULTS.get(self.operation)
        if model is None:
            return
        try:
            model.model_validate(self.result)
        except ValidationError as exc:
            raise ContractError(
                f"gateway {self.operation} result: {validation_detail(exc, model)}") from exc


class GatewayEvent(StrictModel):
    version: Literal[1] = 1
    request_id: str
    stream_id: str = Field(min_length=1)
    kind: Literal["open", "event", "heartbeat", "gap", "end", "error"]
    cursor: str | None = None
    revision: str | None = None
    at: str
    payload: dict = Field(default_factory=dict)

    @field_validator("at")
    @classmethod
    def at_utc(cls, value):
        return _utc_timestamp(value)

    @model_validator(mode="after")
    def kind_shape(self):
        if self.kind == "open" and "source" not in self.payload:
            raise ValueError("open frame requires payload.source")
        if self.kind == "gap" and self.payload.get("code") != "cursor_gap":
            raise ValueError("gap frame payload.code must be cursor_gap")
        if self.kind == "end":
            reason = self.payload.get("reason")
            if reason not in {"completed", "subscription_closed"}:
                raise ValueError("end frame requires a canonical reason")
        return self


def gateway_operation_params(operation: str) -> type[StrictModel]:
    try:
        return GATEWAY_PARAMS[operation]
    except KeyError as exc:
        raise ContractError(f"Unknown gateway operation: {operation}") from exc


def gateway_result_model(operation: str) -> type[StrictModel] | None:
    return _GATEWAY_RESULTS.get(operation)


def gateway_exit_status(error: GatewayError | None) -> int:
    return 0 if error is None else GATEWAY_EXIT_STATUS[error.category]


def parse_gateway_request(line: str) -> GatewayRequest:
    """Parse one gateway request line with duplicate-key and JSON-number safety."""
    def object_pairs(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ContractError(f"Duplicate JSON key: {key}")
            result[key] = value
        return result

    def reject_constant(value):
        raise ContractError(f"Non-finite JSON number is not allowed: {value}")

    try:
        data = json.loads(line, object_pairs_hook=object_pairs, parse_constant=reject_constant)
    except json.JSONDecodeError as exc:
        raise ContractError(f"invalid gateway request JSON: {exc.msg}") from exc
    except ContractError:
        raise
    except (ValueError, TypeError) as exc:
        raise ContractError("invalid gateway request JSON") from exc
    if not isinstance(data, dict):
        raise ContractError("gateway request must be a JSON object")
    try:
        return GatewayRequest.model_validate(data)
    except ValidationError as exc:
        raise ContractError(f"invalid gateway request: {validation_detail(exc, GatewayRequest)}") from exc
