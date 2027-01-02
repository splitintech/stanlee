import json
import math
from pathlib import Path

import pytest

from stanlee.errors import StanleeError
from stanlee.registry import OPERATIONS, validate
from stanlee.workspace import Workspace, check_private
from stanlee.service import Service
import sys


def test_registry_matches_packaged_contract():
    root = Path(__file__).parents[1]
    assert json.loads((root/"contracts/operations.json").read_text()) == json.loads((root/"src/stanlee/operations.json").read_text())
    assert all(c["requires_revision"] for c in OPERATIONS.values() if c["effects"] != "observation")


@pytest.mark.parametrize("arguments", [{"fps": 0}, {"fps": 121}, {"fps": True}, {"fps": 1.5}, {"fps": 12, "extra": 1}, {}])
def test_fps_rejects_invalid_arguments(arguments):
    with pytest.raises(StanleeError, match="invalid_arguments"):
        validate("project.fps", arguments)


def test_strokes_reject_invalid_pressure_and_nonfinite_coordinates():
    for point in ({"x": math.nan, "y": 0}, {"x": 0, "y": 0, "pressure": 1.5}):
        with pytest.raises(StanleeError):
            validate("canvas.stroke", {"points": [point, {"x": 10, "y": 10}]})


def test_workspace_rejects_traversal_and_symlinks(tmp_path):
    root = tmp_path/"granted"
    root.mkdir()
    outside = tmp_path/"private"
    outside.mkdir()
    link = root/"escape"
    try:
        link.symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("Symlink creation unavailable")
    workspace = Workspace([root])
    assert workspace.path(str(root/"new.pclx")) == root/"new.pclx"
    for path in (str(root/"../private/data"), str(link/"data")):
        with pytest.raises(StanleeError, match="workspace_denied"):
            workspace.path(path)


def test_unknown_operation_is_explicitly_unsupported():
    with pytest.raises(StanleeError, match="unsupported_capability"):
        validate("QObject.invoke", {})


@pytest.mark.parametrize("operation,arguments", [("document.save", {"path": "/tmp/a.pclx"}),
    ("tool.configure", {"values": {"width": 1}}), ("history.undo", {}), ("edit.batch", {"operations": []})])
def test_atomic_batches_exclude_files_settings_history_and_nesting(operation, arguments):
    with pytest.raises(StanleeError, match="unsupported_atomic_operation"):
        validate("edit.batch", {"operations": [{"operation": operation, "arguments": arguments}]})


def test_live_launch_rejects_an_executable_without_bridge_identity(tmp_path):
    service = Service([str(tmp_path)], tmp_path/"sessions", executable=sys.executable)
    with pytest.raises(StanleeError, match="unsupported_capability"):
        service.launch()
    assert service.children == []


def test_native_operation_evidence_and_main_window_mappings_are_current():
    root = Path(__file__).resolve().parents[1]
    evidence = json.loads((root / 'contracts/native-test-coverage.json').read_text(encoding="utf-8"))
    assert evidence.keys() == OPERATIONS.keys()
    for operation, reference in evidence.items():
        path, test = reference.split('::')
        module = (root / path).read_text(encoding="utf-8")
        assert f'def {test}(' in module, operation

    coverage = json.loads((root / 'contracts/coverage.json').read_text(encoding="utf-8"))
    links = {operation: set() for operation in OPERATIONS}
    for row in coverage['entries']:
        if row['source'] == 'app/ui/mainwindow2.ui' and row['kind'] == 'QAction':
            assert row['reviewed'] and row['review_rationale'], row['id']
            assert row['implementation'] in {'implemented', 'partial', 'deferred'}, row['id']
        if row['operation']:
            links[row['operation']].add(row['id'])
        for operation in row.get('related_operations', []):
            links[operation].add(row['id'])
    for operation, contract in OPERATIONS.items():
        assert set(contract['coverage_entries']) == links[operation], operation
