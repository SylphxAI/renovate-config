"""Pure discovery and reporting for shared ``SylphxAI/.github`` pin rolls.

No clock, filesystem, network or mutation lives here. Offsets are Python string
indices in the supplied UTF-8-decoded text; ``text[start:end]`` is exactly the
existing SHA. ``match`` is an exact source fragment for Renovate, not rewritten
YAML. Unpinned uses of the shared main branch are tracked without a finding or a
repin candidate. Other non-immutable refs still produce findings.

Change records have sha, merged_at (aware datetime or ISO-8601), files, and an
optional number. Ancestry must be supplied by the caller: ``behind_pins`` lists
pins proven strictly behind that change; ``included_by_pins`` lists pins proven
to contain it. Unequal SHAs never establish ancestry. Missing evidence is a
finding, not an urgent roll or a lag breach.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from fnmatch import fnmatchcase
from hashlib import sha256
from itertools import product
import re
from typing import Any

import yaml
from yaml.nodes import MappingNode, ScalarNode, SequenceNode

SOURCE = "SylphxAI/.github"
FULL_SHA = re.compile(r"[0-9a-fA-F]{40}\Z")
REPOSITORY = re.compile(r"`([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)`")


def _keep_parenthetical(match: re.Match[str]) -> str:
    inner = match.group(1).strip()
    if re.match(r"^(?:foundation\s+support|release\s+source)\s*:", inner, re.I):
        return match.group(0)
    return ""


def _extract_active_repositories(cell: str) -> list[str]:
    """Return active owner/repo names from one STO or legacy repository cell."""
    cleaned = re.sub(r"\bRetired\s*:.*$", "", cell, flags=re.I)
    cleaned = re.sub(r"\[[^\]]*\]\([^)]*\)", "", cleaned)
    # Exclude per-repository deferred/paused/retired annotations and legacy former names.
    cleaned = re.sub(
        r"`[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+`\s*\([^()]*(?:paused|parked|deferred|retired|archived|delivered)[^()]*\)",
        "",
        cleaned,
        flags=re.I,
    )
    cleaned = re.sub(r"\(([^()]*)\)", _keep_parenthetical, cleaned)
    return REPOSITORY.findall(cleaned)


def parse_active_portfolio(text: str, *, sto_only: bool = False) -> list[str]:
    """Read active STO repository cells; permit legacy layouts only for offline fixtures.

    Foundation-support and release-source repositories and multiple active
    repositories in a cell count. Prose, Owns/Scope references, Paused/Parked/
    Deferred/Retired sections or rows, delivered projects, per-repo deferred
    annotations and former names do not.
    """
    in_sto = False
    seen_sto = False
    active = False
    table_started = False
    columns: list[str] = []
    repo_columns: list[str] = []
    repositories: set[str] = set()
    for line in text.splitlines():
        h2 = re.match(r"^##\s+(.+?)\s*#*\s*$", line)
        if h2:
            title = re.sub(r"[*`]", "", h2.group(1)).strip()
            in_sto = bool(re.match(r"Register\s+2\s*:\s*STO\b", title, re.I))
            if sto_only and in_sto and seen_sto:
                raise ValueError("duplicate STO section")
            seen_sto |= in_sto
            active = not sto_only and bool(re.match(r"(?:Drive|Maintain)\b", title, re.I))
            if sto_only and columns and not table_started:
                raise ValueError("missing STO table divider")
            table_started = False
            columns = []
            repo_columns = []
            continue
        h3 = re.match(r"^###\s+(.+?)\s*#*\s*$", line)
        if h3:
            if in_sto:
                sub = re.sub(r"[*`]", "", h3.group(1)).strip()
                active = bool(re.search(r"\b(?:Drive|Maintain)\b", sub, re.I))
                if sto_only and columns and not table_started:
                    raise ValueError("missing STO table divider")
                table_started = False
                columns = []
                repo_columns = []
            continue
        if not active or not line.lstrip().startswith("|"):
            continue
        parts = re.split(r"(?<!\\)\|", line.strip())
        if sto_only and parts[-1] != "":
            raise ValueError("unclosed STO table row")
        cells = [cell.strip() for cell in parts[1:-1]]
        plain_cells = [re.sub(r"[*`]", "", cell).strip() for cell in cells]
        is_header = any("Repository" in cell for cell in plain_cells)
        if sto_only and is_header and "#" in plain_cells:
            if (columns and not table_started) or len(plain_cells) != len(set(plain_cells)):
                raise ValueError("invalid STO table header")
            table_started = False
        if is_header and (not sto_only or "#" in plain_cells):
            columns = plain_cells
            repo_columns = [cell for cell in plain_cells if "Repository" in cell]
            continue
        if not columns or not repo_columns or len(cells) != len(columns):
            if sto_only:
                raise ValueError("invalid STO table columns")
            continue
        if sto_only and not table_started:
            if not all(re.fullmatch(r":?-+:?", cell) for cell in cells):
                raise ValueError("invalid STO table divider")
            table_started = True
            continue
        row = dict(zip(columns, cells))
        row_num = re.sub(r"[*`]", "", row.get("#", "")).strip()
        if not row_num or not re.search(r"\d", row_num) or not re.fullmatch(r"[\d\s,/–-]+", row_num):
            if sto_only:
                raise ValueError("invalid STO row number")
            continue
        plain_row = re.sub(r"[*`]", "", " ".join(row.values()))
        if re.search(r"sylphx_delivery\s*=\s*delivered", plain_row, re.I):
            continue
        if "Mode" in row:
            mode = re.sub(r"[*`]", "", row["Mode"]).strip()
            if not re.match(r"^(?:Drive|Maintain)\b", mode, re.I):
                continue
        else:
            status = " ".join(row.get(key, "") for key in ("Product", "State", "Repository"))
            if re.search(r"\b(paused|parked|retired|archived|delivered)\b", status, re.I):
                continue
            owns = row.get("Owns", "")
            plain_owns = re.sub(r"[*`]", "", owns).strip()
            if (re.match(r"(?:paused|parked|retired|archived|delivered)\b", plain_owns, re.I)
                    or re.search(r"\b(?:paused|parked)\s*[:(]", plain_owns, re.I)):
                continue
        if in_sto:
            for col in repo_columns:
                repositories.update(_extract_active_repositories(row[col]))
        else:
            cell = row["Repository"]
            while re.search(r"\([^()]*\)", cell):
                cell = re.sub(r"\([^()]*\)", "", cell)
            repositories.update(REPOSITORY.findall(cell))
    if sto_only and (not seen_sto or not repositories or (columns and not table_started)):
        raise ValueError("missing or empty STO register")
    return sorted(repositories, key=str.casefold)


def _mapping(node: Any) -> dict[str, Any]:
    return {key.value: value for key, value in node.value if isinstance(key, ScalarNode)} if isinstance(node, MappingNode) else {}


def _scalar(node: Any, default: str = "") -> str:
    return node.value if isinstance(node, ScalarNode) else default


def _walk(node: Any, sequence: SequenceNode | None = None, seen: set[int] | None = None):
    seen = set() if seen is None else seen
    if node is None or id(node) in seen:
        return
    seen.add(id(node))
    if isinstance(node, MappingNode):
        yield node, sequence
        for _, value in node.value:
            yield from _walk(value, None, seen)
    elif isinstance(node, SequenceNode):
        for value in node.value:
            yield from _walk(value, node, seen)


def _scalar_values(node: Any, seen: set[int] | None = None):
    seen = set() if seen is None else seen
    if node is None or id(node) in seen:
        return
    seen.add(id(node))
    if isinstance(node, ScalarNode):
        yield node.value
    elif isinstance(node, SequenceNode):
        for value in node.value:
            yield from _scalar_values(value, seen)
    elif isinstance(node, MappingNode):
        for _, value in node.value:
            yield from _scalar_values(value, seen)


def _root(path: str) -> str:
    path = path.removeprefix("./").rstrip("/")
    action = re.match(r"(\.github/actions/[^/]+)(?:/|$)", path)
    return action.group(1) if action else path


def _checkout_roots(step: MappingNode, sequence: SequenceNode | None, destination: str) -> list[str]:
    if not sequence or not destination or "${{" in destination:
        return [""]
    destination = destination.removeprefix("./").rstrip("/")
    pattern = re.compile(r"(?<![\w.-])(?:\./)?" + re.escape(destination) + r"/([\w.+/-]+)")
    roots = set()
    later = False
    for other in sequence.value:
        if other is step:
            later = True
            continue
        if not later:
            continue
        values = _mapping(other)
        with_values = _mapping(values.get("with"))
        if (_scalar(values.get("uses")).lower().startswith("actions/checkout@")
                and _scalar(with_values.get("path")).removeprefix("./").rstrip("/") == destination):
            break  # A later materialization owns this destination now.
        for value in _scalar_values(other):
            for match in pattern.finditer(value):
                relative = match.group(1).rstrip("/.")
                if relative and not any(part == ".." for part in relative.split("/")):
                    roots.add(_root(relative))
    return sorted(roots) or [""]


def _fragment(text: str, node: Any, multiline: bool) -> tuple[int, int, str]:
    begin = text.rfind("\n", 0, node.start_mark.index) + 1
    if multiline:
        end = node.end_mark.index
        # Mapping end marks may contain the next step's leading indentation.
        end = begin + len(text[begin:end].rstrip())
    else:
        end = text.find("\n", node.end_mark.index)
        if end < 0:
            end = len(text)
    return begin, end, text[begin:end]


def _pin(text: str, path: str, kind: str, ref: str, roots: list[str], value_node: Any, context_node: Any) -> dict:
    match_start, match_end, fragment = _fragment(text, context_node, kind == "checkout")
    immutable = bool(FULL_SHA.fullmatch(ref))
    start = text.find(ref, value_node.start_mark.index, value_node.end_mark.index) if ref else -1
    if immutable and start < 0:
        immutable = False  # Escaped YAML scalars need a different updater.
    return {
        "path": path, "kind": kind, "ref": ref,
        "sha": ref if immutable else None,
        "roots": roots, "consumed_roots": roots,
        "start": start if immutable else None,
        "end": start + len(ref) if immutable else None,
        "match_start": match_start, "match_end": match_end, "match": fragment,
        "finding": None if immutable or (kind == "uses" and ref == "main" and roots[0].startswith(".github/")) else "non_immutable_ref",
    }


def parse_pins(files: dict[str, str]) -> list[dict]:
    """Find real YAML uses scalars and actions/checkout source materializations.

    Quoted/block/flow YAML, either checkout field order, optional # main,
    action.yml and reusable workflows are supported. Strings embedded in run
    scripts and comments are not declarations. A malformed YAML file containing
    the shared source is retained as ``invalid_yaml`` rather than disappearing.
    Checkout roots come from later references in the same steps sequence; an
    unresolved consumption conservatively has root ``''`` (whole source).
    """
    pins: list[dict] = []
    for path, text in sorted(files.items()):
        if not path.lower().endswith((".yaml", ".yml")) or SOURCE.lower() not in text.lower():
            continue
        try:
            documents = list(yaml.compose_all(text, Loader=yaml.SafeLoader))
        except yaml.YAMLError as exc:
            pins.append({"path": path, "kind": "invalid_yaml", "sha": None, "ref": None,
                         "roots": [""], "consumed_roots": [""], "start": None, "end": None,
                         "match": None, "match_start": None, "match_end": None,
                         "finding": "invalid_yaml", "detail": str(exc)})
            continue
        seen_offsets = set()
        for document in documents:
            for node, sequence in _walk(document):
                fields = _mapping(node)
                uses_node = fields.get("uses")
                uses = _scalar(uses_node)
                match = re.match(r"^SylphxAI/\.github/([^@\s]+)(?:@(.+))?$", uses, re.I)
                if match:
                    pin = _pin(text, path, "uses", match.group(2) or "", [_root(match.group(1))], uses_node, uses_node)
                    identity = (pin["match_start"], uses_node.start_mark.index)
                    if identity not in seen_offsets:
                        pins.append(pin)
                        seen_offsets.add(identity)
                if not uses.lower().startswith("actions/checkout@"):
                    continue
                with_fields = _mapping(fields.get("with"))
                if _scalar(with_fields.get("repository")).lower() != SOURCE.lower():
                    continue
                ref_node = with_fields.get("ref") or with_fields["repository"]
                ref = _scalar(with_fields.get("ref"))
                roots = _checkout_roots(node, sequence, _scalar(with_fields.get("path")))
                pin = _pin(text, path, "checkout", ref, roots, ref_node, node)
                identity = (pin["match_start"], ref_node.start_mark.index)
                if identity not in seen_offsets:
                    pins.append(pin)
                    seen_offsets.add(identity)
    return sorted(pins, key=lambda pin: (pin["path"], pin["match_start"] or 0))


def _date(value: Any) -> datetime:
    parsed = value if isinstance(value, datetime) else datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("timestamps must include a UTC offset")
    return parsed.astimezone(timezone.utc)


def regular_weekday(repo: str) -> int:
    """Stable Mon=0..Fri=4 slot, independent of process hash randomization.

    GitHub repository names are case-insensitive. Use SHA-256 of the casefolded
    full owner/name, first eight digest bytes as an unsigned big-endian integer,
    modulo five. Never use Python's randomized ``hash()`` for fleet scheduling.
    """
    return int.from_bytes(sha256(repo.casefold().encode("utf-8")).digest()[:8], "big") % 5


def _changed_paths(changed_files: list) -> list[str]:
    return [(item.get("filename", "") if isinstance(item, dict) else str(item)).removeprefix("./")
            for item in changed_files]


def _affected(pin: dict, changed_files: list) -> bool:
    # The runner owns the declared dependency closure at the immutable source.
    # Missing closure does not mean every script is a dependency. Empty roots
    # retain discovery's uncertainty, but are not positive change evidence.
    roots = [root.removeprefix("./").rstrip("/") for root in
             [*pin["roots"], *pin.get("dependency_paths", [])] if root]
    return any(path == root or path.startswith(root + "/")
               for path in _changed_paths(changed_files) for root in roots)


def _dependency_findings(pins: list[dict], record: dict) -> list[dict]:
    paths = _changed_paths(record.get("files", []))
    pending = [pin for pin in pins if _ancestry(pin, record) != "included"]
    unknown_scripts = [pin for pin in pending if "dependency_paths" not in pin
                       and any(path.startswith("scripts/") for path in paths)
                       and not _affected(pin, [path for path in paths if path.startswith("scripts/")])]
    findings = []
    if unknown_scripts:
        findings.append({"kind": "dependency_unknown", "sha": record["sha"],
                         "paths": sorted({pin["path"] for pin in unknown_scripts}),
                         "source_paths": sorted(path for path in paths if path.startswith("scripts/"))})
    opaque = [pin for pin in pending if not any(pin["roots"]) and not pin.get("dependency_paths")]
    if paths and opaque:
        findings.append({"kind": "consumption_unknown", "sha": record["sha"],
                         "paths": sorted({pin["path"] for pin in opaque})})
    return findings


def _ancestry(pin: dict, change: dict) -> str:
    sha = (pin.get("sha") or "").lower()
    if not sha:
        return "unknown"
    if sha == str(change.get("sha", "")).lower():
        return "included"
    behind = {item.lower() for item in change.get("behind_pins", [])}
    included = {item.lower() for item in change.get("included_by_pins", [])}
    if sha in behind and sha in included:
        return "conflict"
    if sha in behind:
        return "behind"
    if sha in included:
        return "included"
    return "unknown"


def _path_matches(path: str, pattern: str) -> bool:
    # GitHub's **/ also matches zero directories, unlike fnmatch's literal /.
    patterns = {pattern}
    while any("**/" in item for item in patterns):
        expanded = {item.replace("**/", "", 1) for item in patterns if "**/" in item}
        new = expanded - patterns
        if not new:
            break
        patterns.update(new)
    return any(fnmatchcase(path, item) for item in patterns)


def _selected_path(path: str, patterns: list[str]) -> bool:
    selected = False
    for pattern in patterns:
        negative = pattern.startswith("!")
        if _path_matches(path, pattern[1:] if negative else pattern):
            selected = not negative
    return selected


def _matrix_count(job: dict) -> int | None:
    matrix = job.get("strategy", {}).get("matrix") if isinstance(job.get("strategy", {}), dict) else None
    if matrix is None:
        return 1
    if not isinstance(matrix, dict):
        return None
    axes = {key: values for key, values in matrix.items() if key not in ("include", "exclude")}
    if any(not isinstance(values, list) for values in axes.values()):
        return None
    if any("${{" in str(value) for value in matrix.values()):
        return None
    if not all(isinstance(item, dict) for key in ("include", "exclude") for item in matrix.get(key, [])):
        return None
    combinations = [dict(zip(axes, values)) for values in product(*axes.values())] if axes else []
    combinations = [combo for combo in combinations if not any(
        all(combo.get(key) == value for key, value in exclusion.items())
        for exclusion in matrix.get("exclude", []))]
    extra = sum(not any(all(key not in axes or combo.get(key) == value for key, value in item.items())
                            for combo in combinations) for item in matrix.get("include", []))
    return len(combinations) + extra


def estimate_pr_ci_jobs(files: dict[str, str], changed_paths: list[str]) -> dict:
    """Estimate static PR job expansions, never claim actual runner usage.

    Known finite matrices and local reusable workflows are expanded. Dynamic
    matrices and unavailable reusable workflows make the upper bound unknown;
    job conditions and branch/event filters are explicitly uncertain. The
    ``known_jobs`` count excludes unknown expansions, not a guess of one job per
    reusable invocation. Exact means exact *static expansion*, not execution.
    """
    workflows: dict[str, dict] = {}
    uncertainties: set[str] = set()
    for path, text in sorted(files.items()):
        if not path.startswith(".github/workflows/") or not path.endswith((".yml", ".yaml")):
            continue
        try:
            data = yaml.safe_load(text)
            if isinstance(data, dict):
                workflows[path] = data
        except yaml.YAMLError:
            uncertainties.add(f"{path}: invalid YAML; PR job count unknown")
    reusable_calls = 0
    dynamic_matrices = 0
    unknown_expansion = bool(uncertainties)

    def count(path: str, chain: tuple[str, ...] = ()) -> int:
        nonlocal reusable_calls, dynamic_matrices, unknown_expansion
        if path in chain or path not in workflows:
            unknown_expansion = True
            uncertainties.add(f"{path}: unavailable or recursive reusable workflow")
            return 0
        data = workflows[path]
        total = 0
        jobs = data.get("jobs", {})
        if not isinstance(jobs, dict):
            unknown_expansion = True
            uncertainties.add(f"{path}: invalid jobs mapping")
            return 0
        for name, job in jobs.items():
            if not isinstance(job, dict):
                unknown_expansion = True
                uncertainties.add(f"{path}:{name}: invalid job")
                continue
            condition = job.get("if")
            if condition is False or str(condition).strip() in ("false", "${{ false }}"):
                continue
            if condition is not None:
                uncertainties.add(f"{path}:{name}: runtime job condition")
            size = _matrix_count(job)
            if size is None:
                dynamic_matrices += 1
                unknown_expansion = True
                uncertainties.add(f"{path}:{name}: dynamic matrix")
                continue
            uses = job.get("uses")
            if uses:
                reusable_calls += size
                if str(uses).startswith("./"):
                    total += size * count(str(uses)[2:], chain + (path,))
                else:
                    unknown_expansion = True
                    uncertainties.add(f"{path}:{name}: external reusable workflow {uses}")
            else:
                total += size
        return total

    reports = []
    known = 0
    for path, data in workflows.items():
        events = data.get("on", data.get(True, {}))  # PyYAML's YAML-1.1 'on'.
        if isinstance(events, str):
            events = {events: {}}
        elif isinstance(events, list):
            events = {str(event): {} for event in events}
        if not isinstance(events, dict):
            continue
        triggered = False
        for event in ("pull_request", "pull_request_target"):
            if event not in events:
                continue
            settings = events[event] or {}
            if not isinstance(settings, dict):
                uncertainties.add(f"{path}: dynamic PR trigger")
                triggered = True
                continue
            include = settings.get("paths")
            ignore = settings.get("paths-ignore")
            if isinstance(include, list) and not any(_selected_path(item, include) for item in changed_paths):
                continue
            if isinstance(ignore, list) and changed_paths and all(any(_path_matches(item, pattern) for pattern in ignore) for item in changed_paths):
                continue
            if any(key in settings for key in ("branches", "branches-ignore", "types")):
                uncertainties.add(f"{path}: PR branch/event filters not evaluated")
            triggered = True
        if triggered:
            jobs = count(path)
            known += jobs
            reports.append({"path": path, "known_jobs": jobs})
    return {"event": "pull_request", "known_jobs": known, "estimated_jobs": known,
            "jobs_upper_bound": None if unknown_expansion else known,
            "exact": not uncertainties, "reusable_calls": reusable_calls,
            "dynamic_matrices": dynamic_matrices, "workflows": reports,
            "uncertainties": sorted(uncertainties),
            "semantics": "Static expansions for a workflow-only pin PR; not actual executed jobs or runner minutes."}


def plan_repo(repo: str, files: dict[str, str], source_head: str, fixes: list[dict],
              changes: list[dict], now: datetime, existing_branches: list[str], regular: bool,
              *, pins: list[dict] | None = None) -> dict:
    """Report a deterministic candidate without writing to GitHub.

    A regular batch gets an ISO-week key, urgent batches use the latest missing
    qualifying fix's complete merged SHA. Existing immutable keys are not opened
    again. Outdated means different from source_head, NOT proven behind it.
    Fix qualification and >24h marked / >8d general alerts require both consumed
    path relevance and explicit ancestry. Durations are strict greater-than.

    Regular rolls additionally require a relevant source change proven behind
    a consumed pin and the repository's stable Mon-Fri slot. Main-head inequality
    alone is never eligible. The optional ``pins`` argument accepts parse_pins
    records enriched by the runner with per-pin ``dependency_paths``: declared
    transitive source paths/directories. An explicitly empty closure means no
    shared dependencies; an absent closure yields dependency_unknown for script
    changes, not blanket relevance. Changes with ``lag_eligible=False`` may prove
    regular eligibility but never create age alerts (e.g. a per-pin compare
    snapshot whose timestamp is not the change's original merge time). Multiple
    aggregate records may share sha; each retains its own file/pin association.
    Fleet PR caps belong to the runner.
    """
    now = _date(now)
    pins = parse_pins(files) if pins is None else [dict(pin) for pin in pins]
    outdated = [pin for pin in pins if pin.get("sha") and pin["sha"].lower() != source_head.lower()]
    findings = [{"kind": pin["finding"], "path": pin["path"], "ref": pin.get("ref")}
                for pin in pins if pin.get("finding")]
    qualifying = []
    relevant_changes = []
    alerts = []
    fix_shas = {str(fix["sha"]).lower() for fix in fixes}
    # Per-pin aggregate comparisons can share source_head but have different
    # changed files. Keep their file/behind_pins association; unioning them would
    # falsely attribute another old pin's changes to this pin.
    records = [(change, False) for change in changes
               if change.get("lag_eligible") is False or str(change["sha"]).lower() not in fix_shas]
    records.extend((fix, True) for fix in fixes)
    records.sort(key=lambda item: (str(item[0]["sha"]), item[1],
                                  tuple(sorted(item[0].get("behind_pins", []))),
                                  tuple(sorted(_changed_paths(item[0].get("files", []))))))
    for record, marked in records:
        findings.extend(_dependency_findings(pins, record))
        relevant = [pin for pin in pins if (not record.get("comparison_pin") or
                    pin.get("sha") == record["comparison_pin"]) and _affected(pin, record.get("files", []))]
        states = [(pin, _ancestry(pin, record)) for pin in relevant]
        behind = [pin for pin, state in states if state == "behind"]
        unknown = [pin for pin, state in states if state in ("unknown", "conflict")]
        if unknown:
            findings.append({"kind": "ancestry_unknown", "sha": record["sha"],
                             "pins": sorted({pin.get("sha") or pin.get("ref") or "<missing>" for pin in unknown}),
                             "paths": sorted({pin["path"] for pin in unknown})})
        if not behind:
            continue
        try:
            merged_at = _date(record.get("merged_at", record.get("date")))
        except (ValueError, TypeError):
            findings.append({"kind": "invalid_merged_at", "sha": record["sha"]})
            continue
        if merged_at > now:
            findings.append({"kind": "future_merged_at", "sha": record["sha"]})
            continue
        detail = dict(record)
        detail["merged_at"] = merged_at.isoformat()
        detail["behind_pins"] = sorted({pin["sha"] for pin in behind})
        detail["affected_paths"] = sorted({pin["path"] for pin in behind})
        detail["consumed_roots"] = sorted({root for pin in behind for root in pin["roots"]})
        relevant_changes.append(detail)
        if marked:
            qualifying.append(detail)
        age = now - merged_at
        threshold = timedelta(hours=24) if marked else timedelta(days=8)
        if record.get("lag_eligible", True) and age > threshold:
            alerts.append({"kind": "marked_fix" if marked else "general", "sha": record["sha"],
                           "number": record.get("number"), "merged_at": merged_at.isoformat(),
                           "age_hours": age.total_seconds() / 3600,
                           "threshold_hours": threshold.total_seconds() / 3600,
                           "paths": detail["affected_paths"], "pins": detail["behind_pins"],
                           "consumed_roots": detail["consumed_roots"]})
    qualifying.sort(key=lambda record: (record["merged_at"], record["sha"]))
    if qualifying:
        branch_key = f"fix-{qualifying[-1]['sha']}"
        reason = "marked_fix"
    elif regular:
        year, week, _ = now.isocalendar()
        branch_key = f"week-{year}-{week:02d}"
        reason = "regular"
    else:
        branch_key = None
        reason = None
    branches = {item.removeprefix("refs/heads/") for item in existing_branches}
    exists = branch_key is not None and (branch_key in branches or f"renovate/shared-ci-{branch_key}" in branches)
    ci_jobs = estimate_pr_ci_jobs(files, sorted({pin["path"] for pin in outdated}))
    regular_day = regular_weekday(repo)
    regular_due = now.weekday() == regular_day
    eligible = bool(qualifying or (regular and regular_due and relevant_changes))
    return {"repo": repo, "source_head": source_head, "pins": pins,
            "pin_count": len(pins), "outdated_pins": outdated, "outdated_count": len(outdated),
            "outdated_semantics": "Full-SHA pins unequal to source_head; ancestry is not implied.",
            "qualifying_fixes": qualifying, "relevant_changes": relevant_changes,
            "lag_alerts": alerts, "findings": findings,
            "regular_day": regular_day, "regular_due": regular_due,
            "regular_eligible": bool(regular and regular_due and relevant_changes),
            "branch_key": branch_key, "branch_exists": exists, "reason": reason,
            "should_open": bool(outdated and branch_key and not exists and eligible),
            "estimated_ci_jobs": ci_jobs}
