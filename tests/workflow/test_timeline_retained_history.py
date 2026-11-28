"""Real accumulated-history regression, without live state or provider calls."""
import json
from pathlib import Path

from orch.contracts import RunState
from orch.reporting import gateway_nodes

HISTORY = Path(__file__).parents[1] / "ui/fixtures/retained_timeline_history.json"


def test_cross_visit_continuation_keeps_current_stage_prerequisite():
    history = json.loads(HISTORY.read_text())
    nodes = {node.id: node for node in gateway_nodes(
        RunState(**history["state"]), history["events"])}
    # A stale interruption on the previous cycle's code reviewer must not pull
    # this cycle's attempt ahead of its own REVIEW visit and peer reviewer.
    code = nodes["attempt-review-code-5-5"]
    docs = nodes["attempt-review-docs-5-5"]
    assert code.parent_id == docs.parent_id == "stage-review-19"
    assert code.predecessor_ids == docs.predecessor_ids == ["stage-review-19"]
    # Actual same-visit infrastructure retries still follow their prior turn.
    assert nodes["attempt-w01-3-5"].predecessor_ids == ["attempt-w01-3-4"]
    assert nodes["attempt-w01-3-5"].kind == "retry"
    assert code.kind == "attempt"
    # Nothing is removed to make the graph easy to draw.
    assert len(nodes) == 115
    assert any(node.kind == "interruption" for node in nodes.values())
