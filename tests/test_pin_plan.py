from datetime import datetime, timedelta, timezone
import importlib.util
from pathlib import Path
import re
import os
import subprocess
import sys

import unittest
from functools import wraps


def cases(_names, values):
    def decorate(function):
        function._cases = [(value,) for value in values] if "," not in _names else values
        return function
    return decorate

# Works both in renovate-config (runner is not a package) and isolated handoff.
spec = importlib.util.spec_from_file_location("pin_plan", Path(__file__).parents[1] / "runner" / "pin_plan.py")
pin_plan = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pin_plan)
parse_active_portfolio = pin_plan.parse_active_portfolio
parse_pins = pin_plan.parse_pins
plan_repo = pin_plan.plan_repo
estimate_pr_ci_jobs = pin_plan.estimate_pr_ci_jobs
regular_weekday = pin_plan.regular_weekday

OLD = "a" * 40
HEAD = "b" * 40
FIX = "c" * 40
NOW = datetime(2026, 11, 7, 12, tzinfo=timezone.utc)
PATH = ".github/workflows/ci.yml"


def workflow(root=".github/actions/review", ref=OLD):
    return f"on: [pull_request, merge_group]\njobs:\n  test:\n    runs-on: self-hosted\n    steps:\n      - uses: SylphxAI/.github/{root}@{ref} # main\n"


def plan(*, files=None, fixes=None, changes=None, now=NOW, regular=False, branches=(), pins=None):
    return plan_repo("SylphxAI/example", files or {PATH: workflow()}, HEAD,
                     fixes or [], changes or [], now, list(branches), regular, pins=pins)


def change(*, sha=FIX, age=timedelta(hours=25), files=None, **kwargs):
    return {"sha": sha, "merged_at": (NOW - age).isoformat(),
            "files": files if files is not None else [".github/actions/review/action.yml"],
            "number": 23, **kwargs}


def _test_portfolio_repository_cells_only_in_active_sections():
    text = """# Portfolio
Prose `SylphxAI/not-listed`
## Open source
| # | Product | Repository | Owns |
| 0 | Public | `SylphxAI/not-active` | |
## Drive — SylphxAI
| # | Product | Repository | Owns |
| ---: | --- | --- | --- |
| 1 | Cloud | `SylphxAI/cloud`; foundation support: `SylphxAI/.github`, `SylphxAI/infra` ([names.md](names.md)) | `SylphxAI/not-a-cell` is a dependency |
| 2 | Renamed | `SylphxAI/new` (renamed from `SylphxAI/old` 2026-09-23) | Active |
| 3 | Parked | `SylphxAI/parked` | Play is preserved. Parked: last in queue |
| 4 | Product **paused** | `SylphxAI/paused` | Preserve data |
| 5 | Legacy | `SylphxAI/archived` (archived) | |
## Maintain — Cubeage
| # | Product | Repository | Owns |
| 6 | Frozen | `Cubeage/frozen` and its ranking service `Cubeage/rank` | Frozen with notice; sign-in/play still run |
| 7 | Retired | `Cubeage/retired` | Retired and archived. Support now in `Cubeage/active` |
## Retired — history only
| # | Product | Repository | Owns |
| 8 | Past | `SylphxAI/past` | |
## Drive and Maintain — other organizations
| # | Product | State | Repository | Owns |
| 9 | BGCA | Maintain | `SylphxAI/bgca` | Client software; repository carries `sylphx_delivery=delivered` |
| 10 | Suite | Drive | `EpiowAI/epiow`, `EpiowAI/minutes` | |
## CI names
`SylphxAI/nope`
"""
    assert parse_active_portfolio(text) == ["Cubeage/frozen", "Cubeage/rank", "EpiowAI/epiow", "EpiowAI/minutes", "SylphxAI/.github", "SylphxAI/cloud", "SylphxAI/infra", "SylphxAI/new"]


def _test_sto_register_parses_active_tables_and_skips_inactive_modes_and_links():
    text = """# Group State Registers

## Register 1: ENR
| # | Entity |
|---|---|
| 1 | `SylphxAI/ignore-register-1` |

## Register 2: `STO` — Product, Engine, Repository, Store ID & Domain Ownership Register

### 2.1 Drive — Foundations (`ENT-EX-ONE`)
| `#` | Product / Engine | Canonical Repository | Owner | Scope |
|---:|---|---|---|---|
| **1** | **Platform** | `ExampleOrg/cloud` (foundation support: `ExampleOrg/infra`, `ExampleOrg/.github`, `ExampleOrg/renovate-config`) | `core` | Platform |
| **3** | **Engine** | `SylphxAI/keel` (release source: `SylphxAI/engine-src`) | `core` | Engine (Legacy `#74` is retired.) |

### 2.2 Drive, Maintain & Retired — Group (`ENT-EX-TWO`)
| `#` | Title | Mode | Live V1 Repository & `public.game.id` | Remake Repository | Notes |
|---:|---|---|---|---|---|
| **16** | **Platform** | **Drive** | `Cubeage/active` (`Cubeage/old-web`) | — | Web |
| **19 / 31** | **Title One** | **Drive (Flagship #1)** | `Cubeage/game-one` (`game.id = 1`) | `Cubeage/game-one-next` (`#31`) | Flagship |
| **21 / 33** | **Title Two** | **Maintain** | `Cubeage/game-two` (`game.id = 2`), `Cubeage/rank` | `Cubeage/game-two-next` (`#33`, Deferred) | Live |
| **65** | **Paused Title** | **Paused** | — | `Cubeage/paused-next` (private) | Paused |
| **15, 34** | **Parked** | **Parked / Deferred** | — | `Cubeage/parked-next` (`#15`) | Parked |
| **18** | **Retired** | **Retired** | `Cubeage/retired` (`#18`) | — | Archived |

### 2.3 Drive, Maintain & Retired — First-Party & Partner
| `#` | Product | Mode | Entity | Canonical Repository & Public Surface |
|---:|---|---|---|---|
| **41** | **App A** | **Drive** | `ENT-EX-THREE` | `EpiowAI/epiow` (`example.com`), `EpiowAI/minutes`. |
| **42** | **Site A** | **Drive** | `ENT-EX-FOUR` | `OzyrixLtd/site-a` (`https://example.org/`). |
| **43** | **Delivered** | **Maintain** | `ENT-EX-ONE` | `SylphxAI/bgca` (`sylphx_delivery=delivered`). |
| **44** | **Personal** | **Drive** | Personal | `ExampleUser/site`. |
| **51, 69–72, 74** | **Internal** | **Maintain / Retired** | `ENT-EX-ONE` | `SylphxAI/tool-a` (`#70`), Local tools (`#69`, [`docs/tools.md`](../docs/tools.md)). Retired: `SylphxAI/tool-old` (`#51`). |

## Register 3: `ASR` — Approved Recurring Spend Register
| `asr_id` | Asset |
|---|---|
| **`ASR-CI-003`** | `SylphxAI/ignore-register-3` |
"""
    assert parse_active_portfolio(text) == [
        "Cubeage/active",
        "Cubeage/game-one",
        "Cubeage/game-one-next",
        "Cubeage/game-two",
        "Cubeage/rank",
        "EpiowAI/epiow",
        "EpiowAI/minutes",
        "ExampleOrg/.github",
        "ExampleOrg/cloud",
        "ExampleOrg/infra",
        "ExampleOrg/renovate-config",
        "ExampleUser/site",
        "OzyrixLtd/site-a",
        "SylphxAI/engine-src",
        "SylphxAI/keel",
        "SylphxAI/tool-a",
    ]


@cases("quote,comment", [("", ""), ("", " # main"), ('"', " # main"), ("'", "")])
def _test_uses_offsets_and_exact_source_match(quote, comment):
    text = "# 雪 🧭\njobs:\n  test:\n    steps:\n" + f"      - uses: {quote}SylphxAI/.github/.github/actions/review@{OLD}{quote}{comment}\n"
    pin, = parse_pins({PATH: text})
    assert pin["sha"] == OLD
    assert pin["roots"] == [".github/actions/review"]
    assert text[pin["start"]:pin["end"]] == OLD
    assert text[pin["match_start"]:pin["match_end"]] == pin["match"]
    assert pin["match"] == f"      - uses: {quote}SylphxAI/.github/.github/actions/review@{OLD}{quote}{comment}"
    # Replacement can be anchored to source rather than reserializing YAML.
    offset = pin["start"] - pin["match_start"]
    regex = re.escape(pin["match"][:offset]) + r"(?P<currentDigest>[a-f0-9]{40})" + re.escape(pin["match"][offset + 40:])
    assert re.search(regex, text)["currentDigest"] == OLD


def _test_shared_main_is_not_a_pin_or_finding():
    files = {PATH: workflow(ref="main")}
    pin, = parse_pins(files)
    assert pin["ref"] == "main"
    assert pin["sha"] is None and pin["finding"] is None
    report = plan(pins=[pin])
    assert report["findings"] == []
    assert not report["should_open"]


@cases("ref", ["v1", "abcdef1", "${{ inputs.ref }}"])
def _test_nonimmutable_uses_are_findings(ref):
    pin, = parse_pins({PATH: workflow(ref=ref)})
    assert pin["sha"] is None
    assert pin["ref"] == ref
    assert pin["finding"] == "non_immutable_ref"


@cases("reverse,quoted", [(False, False), (True, False), (False, True), (True, True)])
def _test_checkout_both_field_orders_quoted_and_infer_cloud_review_root(reverse, quoted):
    q = '"' if quoted else ""
    fields = [f"repository: {q}SylphxAI/.github{q}", f"ref: {q}{OLD}{q} # main"]
    if reverse:
        fields.reverse()
    text = "jobs:\n  test:\n    steps:\n      - uses: actions/checkout@v4\n        with:\n" + "".join("          " + line + "\n" for line in fields) + "          path: review-shared\n      - uses: ./review-shared/.github/actions/pr-review\n"
    pin, = parse_pins({PATH: text})
    assert pin["kind"] == "checkout"
    assert pin["consumed_roots"] == [".github/actions/pr-review"]
    assert text[pin["start"]:pin["end"]] == OLD
    assert "repository:" in pin["match"] and "ref:" in pin["match"]
    assert "- uses: ./review-shared" not in pin["match"]


def _test_missing_uses_ref_is_a_finding():
    text = "steps:\n- uses: SylphxAI/.github/.github/actions/review\n"
    pin, = parse_pins({PATH: text})
    assert pin["finding"] == "non_immutable_ref"
    assert pin["sha"] is None


def _test_checkout_unknown_ref_and_unresolved_consumption_still_reported():
    text = "jobs:\n  x:\n    steps:\n      - uses: actions/checkout@v4\n        with: {repository: 'SylphxAI/.github', ref: main, path: shared}\n      - run: echo done\n"
    pin, = parse_pins({PATH: text})
    assert pin["roots"] == [""]
    assert pin["finding"] == "non_immutable_ref"


def _test_checkout_does_not_infer_another_job_or_replaced_destination():
    text = f"""jobs:
  first:
    steps:
      - uses: actions/checkout@v4
        with: {{repository: SylphxAI/.github, ref: {OLD}, path: shared}}
      - uses: actions/checkout@v4
        with: {{repository: Someone/else, path: shared}}
      - uses: ./shared/.github/actions/not-original
  second:
    steps:
      - uses: ./shared/.github/actions/not-same-job
"""
    assert parse_pins({PATH: text})[0]["roots"] == [""]


def _test_checkout_script_consumption_and_reusable_workflow_pin():
    text = f"""jobs:
  first:
    uses: SylphxAI/.github/.github/workflows/verify.yml@{OLD}
  second:
    steps:
      - uses: actions/checkout@v4
        with: {{repository: SylphxAI/.github, ref: {OLD}, path: .image-lane}}
      - run: python3 .image-lane/scripts/publish.py
"""
    pins = parse_pins({PATH: text})
    assert [pin["roots"] for pin in pins] == [[".github/workflows/verify.yml"], ["scripts/publish.py"]]


def _test_comment_and_shell_strings_are_not_declarations_and_malformed_yaml_is_finding():
    text = f"# uses: SylphxAI/.github/.github/actions/review@{OLD}\nsteps:\n- run: |\n    uses: SylphxAI/.github/.github/actions/review@{OLD}\n"
    assert parse_pins({PATH: text}) == []
    assert parse_pins({PATH: "x: [\n# SylphxAI/.github"})[0]["finding"] == "invalid_yaml"


def _test_no_ancestry_is_unknown_not_a_fix_or_lag_breach():
    report = plan(fixes=[change()])
    assert report["outdated_count"] == 1  # Explicitly a head mismatch, not ancestry.
    assert report["qualifying_fixes"] == []
    assert report["lag_alerts"] == []
    assert report["findings"][0]["kind"] == "ancestry_unknown"
    assert not report["should_open"]


def _test_pin_newer_than_fix_is_not_qualifying():
    report = plan(fixes=[change(included_by_pins=[OLD])])
    assert report["qualifying_fixes"] == []
    assert report["lag_alerts"] == []
    assert report["findings"] == []


def _test_equal_fix_pin_is_included_without_separate_ancestry():
    report = plan(files={PATH: workflow(ref=FIX)}, fixes=[change()])
    assert report["qualifying_fixes"] == []
    assert report["findings"] == []


def _test_affected_fix_key_and_existing_immutable_branch():
    record = change(behind_pins=[OLD])
    report = plan(fixes=[record])
    assert report["branch_key"] == f"fix-{FIX}"
    assert report["should_open"]
    assert report["qualifying_fixes"][0]["affected_paths"] == [PATH]
    assert report["lag_alerts"][0]["kind"] == "marked_fix"
    report = plan(fixes=[record], branches=[f"renovate/shared-ci-fix-{FIX}"])
    assert report["branch_exists"] and not report["should_open"]


def _test_unrelated_fix_does_not_qualify_and_only_declared_helpers_do():
    assert not plan(fixes=[change(files=[".github/actions/unrelated/action.yml"], behind_pins=[OLD])])["qualifying_fixes"]
    shared_change = change(files=["scripts/common.py"], behind_pins=[OLD])
    report = plan(fixes=[shared_change])
    assert not report["qualifying_fixes"]
    assert report["findings"][0]["kind"] == "dependency_unknown"
    pins = parse_pins({PATH: workflow()})
    pins[0]["dependency_paths"] = ["scripts/common.py"]
    assert plan(fixes=[shared_change], pins=pins)["qualifying_fixes"]
    assert not plan(fixes=[change(files=["docs/readme.md"], behind_pins=[OLD])])["qualifying_fixes"]


@cases("marked,hours,expected", [(True, 24, 0), (True, 24.01, 1), (False, 192, 0), (False, 192.01, 1)])
def _test_lag_boundaries_are_strict(marked, hours, expected):
    records = [change(age=timedelta(hours=hours), behind_pins=[OLD])]
    report = plan(fixes=records if marked else [], changes=[] if marked else records)
    assert len(report["lag_alerts"]) == expected


def _test_conflicting_ancestry_is_unknown_and_future_merge_is_not_eligible():
    report = plan(fixes=[change(behind_pins=[OLD], included_by_pins=[OLD])])
    assert not report["qualifying_fixes"]
    assert report["findings"][0]["kind"] == "ancestry_unknown"
    report = plan(fixes=[change(age=timedelta(hours=-1), behind_pins=[OLD])])
    assert not report["qualifying_fixes"]
    assert report["findings"][0]["kind"] == "future_merged_at"


def _test_regular_week_uses_iso_year_and_is_not_reopened():
    date = datetime(2027, 1, 1, tzinfo=timezone.utc)
    assert plan(now=date, regular=True)["branch_key"] == "week-2026-53"
    assert not plan(now=date, regular=True, branches=["renovate/shared-ci-week-2026-53"])["should_open"]
    assert not plan(files={PATH: workflow(ref=HEAD)}, regular=True)["should_open"]


def _test_ci_static_matrices_and_path_filters_and_ignored_nonpr_workflow():
    text = """on: pull_request
jobs:
  test:
    strategy:
      matrix:
        os: [linux, mac]
        version: [20, 22, 24]
        exclude: [{os: mac, version: 20}]
        include: [{os: win, version: 24}]
    runs-on: self-hosted
  gate:
    runs-on: self-hosted
"""
    docs = "on:\n  pull_request:\n    paths: ['docs/**']\njobs:\n  docs:\n    runs-on: self-hosted\n"
    files = {PATH: text, ".github/workflows/docs.yml": docs,
             ".github/workflows/release.yml": "on: workflow_dispatch\njobs:\n  release:\n    runs-on: self-hosted\n"}
    report = estimate_pr_ci_jobs(files, [PATH])
    assert report["known_jobs"] == 7
    assert report["jobs_upper_bound"] == 7
    assert report["exact"]
    assert [item["path"] for item in report["workflows"]] == [PATH]


def _test_ci_dynamic_matrix_external_reusable_and_conditions_are_not_false_exact():
    text = f"""on: [pull_request]
jobs:
  build:
    strategy:
      matrix: ${{{{ fromJSON(needs.plan.outputs.matrix) }}}}
    runs-on: self-hosted
  external:
    uses: SylphxAI/.github/.github/workflows/build.yml@{OLD}
  gate:
    if: always()
    runs-on: self-hosted
  never:
    if: false
    runs-on: self-hosted
"""
    report = estimate_pr_ci_jobs({PATH: text}, [PATH])
    assert report["known_jobs"] == 1
    assert report["jobs_upper_bound"] is None
    assert report["dynamic_matrices"] == 1
    assert report["reusable_calls"] == 1
    assert not report["exact"]
    assert len(report["uncertainties"]) == 3


def _test_ci_local_reusable_expansion():
    caller = "on: pull_request\njobs:\n  call:\n    uses: ./.github/workflows/called.yml\n    strategy:\n      matrix:\n        version: [20, 22]\n"
    called = "on: workflow_call\njobs:\n  test:\n    runs-on: self-hosted\n  gate:\n    runs-on: self-hosted\n"
    report = estimate_pr_ci_jobs({PATH: caller, ".github/workflows/called.yml": called}, [PATH])
    assert report["known_jobs"] == 4
    assert report["reusable_calls"] == 2
    assert report["exact"]


def _test_aware_timestamps_required_and_inputs_are_not_modified():
    with unittest.TestCase().assertRaisesRegex(ValueError, "UTC offset"):
        plan(now=NOW.replace(tzinfo=None))
    record = change(behind_pins=[OLD])
    before = repr(record)
    plan(fixes=[record])
    assert repr(record) == before


def _test_regular_requires_relevant_proven_changes_not_source_head_churn():
    monday = datetime(2026, 11, 9, 4, 17, tzinfo=timezone.utc)
    assert regular_weekday("SylphxAI/example") == 0
    assert not plan(now=monday, regular=True)["should_open"]
    for paths in ([".github/actions/unrelated/action.yml"], ["scripts/unrelated.py"], ["docs/readme.md"]):
        report = plan(now=monday, regular=True, changes=[change(files=paths, behind_pins=[OLD])])
        assert not report["should_open"], paths
        assert not report["relevant_changes"], paths
    assert not plan(now=monday, regular=True, changes=[change()])["should_open"]
    report = plan(now=monday, regular=True, changes=[change(behind_pins=[OLD])])
    assert report["regular_due"] and report["regular_eligible"]
    assert report["should_open"]
    assert report["branch_key"] == "week-2026-46"


def _test_regular_declared_dependency_closure_and_missing_graph():
    monday = datetime(2026, 11, 9, 4, 17, tzinfo=timezone.utc)
    pins = parse_pins({PATH: workflow()})
    pins[0]["dependency_paths"] = ["scripts/declared.py", "scripts/nested-helper.py"]
    relevant = change(files=["scripts/nested-helper.py"], behind_pins=[OLD])
    assert plan(now=monday, regular=True, changes=[relevant], pins=pins)["should_open"]
    unrelated = change(files=["scripts/not-used.py"], behind_pins=[OLD])
    report = plan(now=monday, regular=True, changes=[unrelated], pins=pins)
    assert not report["should_open"]
    assert not report["findings"]  # Explicit closure is known, even if empty.
    pins[0]["dependency_paths"] = []
    report = plan(now=monday, regular=True, changes=[relevant], pins=pins)
    assert not report["should_open"] and not report["findings"]
    report = plan(now=monday, regular=True, changes=[relevant])
    assert not report["should_open"]
    assert report["findings"][0]["kind"] == "dependency_unknown"


def _test_regular_slot_and_weekend_do_not_throttle_marked_fixes():
    relevant = change(behind_pins=[OLD])
    tuesday = datetime(2026, 11, 10, 4, 17, tzinfo=timezone.utc)
    for date in (NOW, tuesday):
        report = plan(now=date, regular=True, changes=[relevant])
        assert not report["regular_due"]
        assert not report["should_open"]
        report = plan(now=date, regular=True, fixes=[relevant])
        assert report["should_open"]
        assert report["reason"] == "marked_fix"


def _test_regular_weekday_is_stable_across_process_hash_seeds_and_case():
    assert regular_weekday("SylphxAI/cloud") == 2
    assert regular_weekday("sylphxai/CLOUD") == 2
    script = "from runner.pin_plan import regular_weekday; print(regular_weekday('SylphxAI/cloud'))"
    for seed in ("1", "12345"):
        result = subprocess.check_output([sys.executable, "-c", script],
                                         env={**os.environ, "PYTHONHASHSEED": seed},
                                         cwd=Path(__file__).parents[1], text=True)
        assert result.strip() == "2"


def _test_aggregate_regular_evidence_does_not_invent_lag_age():
    monday = datetime(2026, 11, 9, 4, 17, tzinfo=timezone.utc)
    record = change(age=timedelta(days=30), behind_pins=[OLD], lag_eligible=False)
    report = plan(now=monday, regular=True, changes=[record])
    assert report["should_open"]
    assert len(report["relevant_changes"]) == 1
    assert not report["lag_alerts"]


def _test_aggregate_records_same_target_preserve_per_pin_file_association():
    monday = datetime(2026, 11, 9, 4, 17, tzinfo=timezone.utc)
    other = "d" * 40
    text = workflow() + f"      - uses: SylphxAI/.github/.github/actions/other@{other}\n"
    records = [change(sha=HEAD, files=["docs/readme.md"], behind_pins=[OLD], lag_eligible=False),
               change(sha=HEAD, files=[".github/actions/review/action.yml"], behind_pins=[other], lag_eligible=False)]
    report = plan(now=monday, regular=True, changes=records, files={PATH: text})
    assert not report["should_open"]  # Neither old pin changed its own consumed root.
    assert not report["relevant_changes"]
    records[0]["files"] = [".github/actions/review/action.yml"]
    report = plan(now=monday, regular=True, changes=records, files={PATH: text})
    assert report["should_open"]
    assert len(report["relevant_changes"]) == 1
    assert report["relevant_changes"][0]["behind_pins"] == [OLD]


def _test_opaque_checkout_consumption_is_not_broadly_eligible():
    monday = datetime(2026, 11, 9, 4, 17, tzinfo=timezone.utc)
    text = f"steps:\n- uses: actions/checkout@v4\n  with: {{repository: SylphxAI/.github, ref: {OLD}, path: shared}}\n"
    record = change(behind_pins=[OLD])
    report = plan(now=monday, regular=True, files={PATH: text}, changes=[record])
    assert not report["should_open"]
    assert report["findings"][0]["kind"] == "consumption_unknown"
    pins = parse_pins({PATH: text})
    pins[0]["dependency_paths"] = [".github/actions/review"]
    assert plan(now=monday, regular=True, files={PATH: text}, changes=[record], pins=pins)["should_open"]


class TestPinPlan(unittest.TestCase):
    pass


def _attach(function, arguments):
    @wraps(function)
    def run(self):
        function(*arguments)
    return run


for _name, _function in list(globals().items()):
    if _name.startswith("_test_") and callable(_function):
        for _index, _arguments in enumerate(getattr(_function, "_cases", [()])):
            _method = _name[1:] + (f"_{_index}" if hasattr(_function, "_cases") else "")
            setattr(TestPinPlan, _method, _attach(_function, _arguments))


if __name__ == "__main__":
    unittest.main()
