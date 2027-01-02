"""Real native integration, enabled only with an explicitly supplied bridge build."""
import asyncio
import base64
import json
import os
import struct
import subprocess
import tempfile
import time
import zipfile
from pathlib import Path

import pytest
from mcp.client import Client

from stanlee.errors import StanleeError
from stanlee.server import create_server
from stanlee.service import Service
from stanlee.export import ExportOptions, export_saved
from stanlee.workspace import private_directory

pytestmark = pytest.mark.skipif(not os.environ.get("STANLEE_TEST_APP"), reason="Requires a built native Pencil2D–Stanlee executable")


@pytest.fixture
def native(request):
    with tempfile.TemporaryDirectory(prefix="st-", dir="/private/tmp" if os.sys.platform == "darwin" else None) as folder:
        root = Path(folder).resolve()
        sessions = root/"sessions"
        private_directory(sessions)
        environment = os.environ.copy()
        environment.update(QT_QPA_PLATFORM=os.environ.get("STANLEE_QPA_PLATFORM", "offscreen"), QT_STYLE_OVERRIDE="Fusion",
                           STANLEE_AUTOMATION="1", STANLEE_DISCOVERY_DIR=str(sessions),
                           STANLEE_WORKSPACES=str(root), STANLEE_SETTINGS_DIR=str(root/"settings"))
        if getattr(request, 'param', None) == 'native-audio' and os.sys.platform == 'darwin':
            # AVFoundation reports source durations through the native Cocoa event loop.
            environment.update(QT_QPA_PLATFORM='cocoa', QT_MEDIA_BACKEND='darwin')
        if getattr(request, 'param', None) == 'isolated-temp':
            temporary = root/'native-temporary'; temporary.mkdir()
            environment.update(TMPDIR=str(temporary), TMP=str(temporary), TEMP=str(temporary))
        log = (root/"native.log").open("w")
        process = subprocess.Popen([os.environ["STANLEE_TEST_APP"]], env=environment, stdin=subprocess.DEVNULL, stdout=log, stderr=log)
        service = Service([str(root)], sessions)
        try:
            for _ in range(200):
                if process.poll() is not None:
                    pytest.fail(f"Native app exited ({process.returncode}): " + (root/"native.log").read_text())
                if service.sessions():
                    break
                time.sleep(.05)
            assert service.sessions(), "Native bridge did not publish discovery: " + (root/"native.log").read_text()
            session = service.sessions()[0]["session_id"]
            yield service, session, root
        finally:
            service.close()
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
            log.close()


def mutate(service, session, operation, arguments):
    state = service.inspect(session)
    return service.command(session, operation, arguments, state["revision"], state["document_id"])


def test_native_ui_controls_panels_and_invalid_context(native):
    service, session, _root = native
    before = service.inspect(session)
    ui = service.command(session, 'ui.inspect', {})
    controls = {row['control']: row for row in ui['controls']}
    assert {'grid', 'onion.previous', 'guide.thirds', 'windows.lock'} <= controls.keys()
    for name, control in controls.items():
        desired = True if name.startswith(('angle.', 'visibility.')) else not control['checked']
        if not control['enabled']:
            with pytest.raises(StanleeError, match='invalid_context'):
                mutate(service, session, 'ui.configure', {'control': name, 'checked': desired})
            continue
        result = mutate(service, session, 'ui.configure', {'control': name, 'checked': desired})
        assert next(row for row in result['controls'] if row['control'] == name)['checked'] == desired
    for visible in (False, True):
        result = mutate(service, session, 'ui.panel', {'panel': 'palette', 'visible': visible})
        assert next(row for row in result['panels'] if row['panel'] == 'palette')['visible'] is visible
    with pytest.raises(StanleeError, match='invalid_context'):
        mutate(service, session, 'ui.configure', {'control': 'angle.2', 'checked': False})
    after = service.inspect(session)
    assert after['dirty'] == before['dirty'] and after['history'] == before['history']
    mutate(service, session, 'ui.layout_reset', {})


def test_native_vector_points_edit_and_restore_through_history(native):
    service, session, _root = native
    layer = mutate(service, session, 'layer.create', {'type': 'vector', 'name': 'Point editing'})['layer_index']
    mutate(service, session, 'vector.path', {'index': layer, 'frame': 1, 'origin': {'x': 0, 'y': 0},
        'segments': [{'c1x': 10, 'c1y': 0, 'c2x': 20, 'c2y': 0, 'x': 30, 'y': 0},
                     {'c1x': 40, 'c1y': 0, 'c2x': 50, 'c2y': 0, 'x': 60, 'y': 0}],
        'color_index': 0, 'width': 3})
    def inspect():
        return service.command(session, 'vector.inspect', {'index': layer, 'frame': 1})
    before = inspect()
    assert before['curves'][0]['segment_count'] == 2 and before['areas'] == []
    mutate(service, session, 'vector.insert_point', {'index': layer, 'frame': 1, 'curve': 0, 'vertex': 0, 'fraction': .5})
    assert inspect()['curves'][0]['segment_count'] == 3
    mutate(service, session, 'history.undo', {})
    assert inspect()['curves'] == before['curves']
    mutate(service, session, 'vector.select_points', {'index': layer, 'frame': 1, 'points': [{'curve': 0, 'vertex': 0}]})
    selected = inspect()['curves'][0]
    assert selected['segments'][0]['selected'] is True and selected['segments'][1]['selected'] is False
    mutate(service, session, 'vector.transform_points', {'index': layer, 'frame': 1,
        'points': [{'curve': 0, 'vertex': 0}], 'matrix': [1, 0, 0, 1, 0, 10]})
    transformed = inspect()['curves'][0]
    assert transformed['segments'][0]['y'] == 10 and transformed['segments'][1]['y'] == 0
    mutate(service, session, 'history.undo', {})
    assert inspect()['curves'][0]['segments'][0]['y'] == 0
    mutate(service, session, 'vector.delete_points', {'index': layer, 'frame': 1,
        'points': [{'curve': 0, 'vertex': 1}]})
    assert inspect()['curves'][0]['segment_count'] == 1
    mutate(service, session, 'history.undo', {})
    assert inspect()['curves'][0]['segment_count'] == 2
    mutate(service, session, 'vector.remove_point', {'index': layer, 'frame': 1, 'curve': 0, 'vertex': 1})
    assert inspect()['curves'][0]['segment_count'] == 1
    mutate(service, session, 'history.undo', {})
    assert inspect()['curves'][0]['segment_count'] == 2


def test_native_image_sequence_is_one_undoable_import_with_explicit_collisions(native):
    service, session, root = native
    paths = [str(bitmap_fixture(root))]
    paths.append(paths[0])
    request = {'index': 1, 'frame': 1, 'spacing': 3, 'paths': paths, 'position': 4}
    before = service.command(session, 'frame.preview', {})['data']
    with pytest.raises(StanleeError, match='overwrite_required'):
        mutate(service, session, 'import.sequence', request)
    result = mutate(service, session, 'import.sequence', {**request, 'overwrite': True})
    assert sorted(key['frame'] for key in result['layers'][1]['frames']) == [1, 4]
    assert service.command(session, 'frame.preview', {})['data'] != before
    mutate(service, session, 'history.undo', {})
    assert service.command(session, 'frame.preview', {})['data'] == before
    assert len(service.inspect(session)['layers'][1]['frames']) == 1


def test_native_animated_image_import_preserves_spacing_and_undo(native):
    service, session, root = native
    application = Path(os.environ['STANLEE_TEST_APP'])
    mutate(service, session, 'camera.configure', {'index': 0, 'width': 64, 'height': 64})
    mutate(service, session, 'layer.select', {'index': 1})
    mutate(service, session, 'tool.select', {'type': 7})
    mutate(service, session, 'canvas.stroke', {'points': [{'x': -20, 'y': 0}, {'x': 20, 'y': 0}]})
    mutate(service, session, 'timeline.add_key', {'frame': 2})
    mutate(service, session, 'canvas.stroke', {'points': [{'x': 0, 'y': -20}, {'x': 0, 'y': 20}]})
    source = root/'animated-source.pclx'
    mutate(service, session, 'document.save', {'path': str(source)})
    gif = root/'animated.gif'
    export_saved(application, service.workspace, ExportOptions(str(source), [str(gif)], end='2'))
    target = mutate(service, session, 'layer.create', {'type': 'bitmap', 'name': 'Animated import'})['layer_index']
    before = service.command(session, 'frame.preview', {})['data']
    result = mutate(service, session, 'import.animated', {'index': target, 'frame': 1, 'spacing': 3, 'path': str(gif), 'overwrite': True})
    assert {key['frame'] for key in result['layers'][target]['frames']} == {1, 4}
    mutate(service, session, 'history.undo', {})
    assert service.command(session, 'frame.preview', {})['data'] == before


@pytest.mark.parametrize('native', ['isolated-temp'], indirect=True)
def test_native_restored_missing_assets_invalidate_the_unavailable_revision(native):
    import wave
    service, session, root = native
    source = root/'asset.wav'
    with wave.open(str(source), 'wb') as output:
        output.setnchannels(1); output.setsampwidth(2); output.setframerate(8000); output.writeframes(b'\0\0'*2000)
    index = mutate(service, session, 'layer.create', {'type': 'sound', 'name': 'Recovery edge'})['layer_index']
    mutate(service, session, 'audio.import', {'index': index, 'frame': 1, 'path': str(source)})
    for _ in range(200):
        if service.inspect(session)['layers'][index]['frames'][0]['duration_ms'] == 250: break
        time.sleep(.05)
    owned = root/'native-temporary'
    assets = {path: path.read_bytes() for path in owned.rglob('*.wav')}
    assert assets, 'Fixture must affect only native assets in its own temporary directory'
    for path in assets: path.unlink()
    unavailable = service.inspect(session)
    assert unavailable['content_available'] is False
    with pytest.raises(StanleeError, match='missing_asset'):
        service.command(session, 'project.fps', {'fps': 24}, unavailable['revision'], unavailable['document_id'])
    for path, data in assets.items(): path.write_bytes(data)
    restored = service.inspect(session)
    assert restored['content_available'] is True
    assert restored['revision'] > unavailable['revision']
    with pytest.raises(StanleeError, match='stale_revision'):
        service.command(session, 'project.fps', {'fps': 24}, unavailable['revision'], unavailable['document_id'])


@pytest.mark.parametrize('layer_type', ['bitmap', 'vector'])
def test_native_polyline_uses_native_tools_and_one_history_step(native, layer_type):
    service, session, _root = native
    index = mutate(service, session, 'layer.create', {'type': layer_type, 'name': 'Polyline content'})['layer_index']
    mutate(service, session, 'tool.select', {'type': 8})
    before = service.command(session, 'frame.preview', {})['data']
    mutate(service, session, 'canvas.polyline', {'points': [{'x': -20, 'y': -10}, {'x': 0, 'y': 20}, {'x': 20, 'y': -10}]})
    assert service.command(session, 'frame.preview', {})['data'] != before
    mutate(service, session, 'history.undo', {})
    assert service.command(session, 'frame.preview', {})['data'] == before
    mutate(service, session, 'history.redo', {})
    assert service.command(session, 'frame.preview', {})['data'] != before


def test_native_video_and_audio_import_jobs_preserve_requests_and_native_undo(native):
    import wave
    from stanlee.imports import ImportOptions
    service, session, root = native
    application = Path(os.environ['STANLEE_TEST_APP'])
    service.executable = application
    mutate(service, session, 'camera.configure', {'index': 0, 'width': 64, 'height': 64})
    mutate(service, session, 'layer.select', {'index': 1})
    mutate(service, session, 'tool.select', {'type': 7})
    mutate(service, session, 'canvas.stroke', {'points': [{'x': -20, 'y': 0}, {'x': 20, 'y': 0}]})
    source = root/'import-source.pclx'
    mutate(service, session, 'document.save', {'path': str(source)})
    movie = root/'import-source.mp4'
    export_saved(application, service.workspace, ExportOptions(str(source), [str(movie)], end='1'))
    state = service.inspect(session)
    request = ImportOptions(str(movie), session, state['revision'], state['document_id'], 1, frame=2)
    job = service.jobs.submit(request)
    service.jobs.threads[job['job_id']].join(timeout=20)
    result = service.jobs.get(job['job_id'])
    assert result['state'] == 'succeeded', result
    assert result['detail']['imported_frames'] == 1
    assert result['detail']['request']['kind'] == 'video'
    assert {key['frame'] for key in service.inspect(session)['layers'][1]['frames']} == {1, 2}
    mutate(service, session, 'history.undo', {})
    assert {key['frame'] for key in service.inspect(session)['layers'][1]['frames']} == {1}
    audio = root/'import-source.wav'
    with wave.open(str(audio), 'wb') as output:
        output.setnchannels(1); output.setsampwidth(2); output.setframerate(8000)
        output.writeframes(b'\0\0'*2000)
    state = mutate(service, session, 'layer.create', {'type': 'sound', 'name': 'Decoded audio'})
    index = state['layer_index']
    job = service.jobs.submit(ImportOptions(str(audio), session, state['revision'], state['document_id'], index, kind='audio'))
    service.jobs.threads[job['job_id']].join(timeout=20)
    result = service.jobs.get(job['job_id'])
    assert result['state'] == 'succeeded', result
    audio.unlink()
    assert len(service.inspect(session)['layers'][index]['frames']) == 1
    for _ in range(200):
        if service.inspect(session)['layers'][index]['frames'][0]['duration_ms'] == 250:
            break
        time.sleep(.05)
    mutate(service, session, 'history.undo', {})
    assert service.inspect(session)['layers'][index]['frames'] == []


def test_native_export_capabilities_reflect_actual_qt_and_encoder(native):
    service, session, _root = native
    service.executable = Path(os.environ['STANLEE_TEST_APP'])
    result = service.export_capabilities()
    assert 'png' in result['image_extensions']
    assert result['native_export_plan'] is True
    assert result['encoder']['available']
    assert 'png' in result['encoder']['encoders']
    assert 'mp4' in result['encoder']['muxers']


def test_native_preferences_shortcuts_captures_and_information(native):
    service, session, _root = native
    before = service.inspect(session)
    settings = service.command(session, 'settings.inspect', {})
    assert len(settings['settings']) == 35
    result = mutate(service, session, 'settings.configure', {'values': {
        'grid.width': 125, 'grid.height': 75, 'onion.minimum_opacity': 20,
        'onion.maximum_opacity': 60, 'sound.scrub': True}})
    values = {row['key']: row['value'] for row in result['settings']}
    assert values['grid.width'] == 125 and values['sound.scrub'] is True
    with pytest.raises(StanleeError, match='invalid_arguments'):
        mutate(service, session, 'settings.configure', {'values': {'onion.minimum_opacity': 90, 'onion.maximum_opacity': 10}})
    unchanged = {row['key']: row['value'] for row in service.command(session, 'settings.inspect', {})['settings']}
    assert unchanged == values
    shortcuts = service.command(session, 'shortcuts.inspect', {})['shortcuts']
    assert len(shortcuts) > 30
    command = next(row['command'] for row in shortcuts if row['key_sequence'])
    other = next(row['command'] for row in shortcuts if row['key_sequence'] and row['command'] != command)
    sequence = next(row['key_sequence'] for row in shortcuts if row['command'] == command)
    with pytest.raises(StanleeError, match='shortcut_conflict'):
        mutate(service, session, 'shortcuts.configure', {'command': other, 'key_sequence': sequence})
    with pytest.raises(StanleeError, match='unsupported_capability'):
        mutate(service, session, 'shortcuts.configure', {'command': 'CmdUnknownAutomationCommand', 'key_sequence': ''})
    result = mutate(service, session, 'shortcuts.configure', {'command': command, 'key_sequence': ''})
    assert next(row['key_sequence'] for row in result['shortcuts'] if row['command'] == command) == ''
    mutate(service, session, 'shortcuts.reset', {})
    restored = service.command(session, 'shortcuts.inspect', {})['shortcuts']
    assert all(row['key_sequence'] == row['default'] for row in restored)
    for operation in ('canvas.capture', 'window.capture'):
        capture = service.command(session, operation, {})
        assert base64.b64decode(capture['data']).startswith(b'\x89PNG')
        assert capture['width'] > 0 and capture['height'] > 0
    assert service.command(session, 'application.info', {})['license'] == 'GPL-2.0-only'
    assert service.inspect(session)['dirty'] == before['dirty']


def test_native_project_layer_import_copies_content_assets_and_palette(native):
    service, session, root = native
    import wave
    mutate(service, session, 'import.image', {'index': 1, 'frame': 1, 'path': str(bitmap_fixture(root)), 'position': 4})
    mutate(service, session, 'palette.add', {'name': 'Imported vector color', 'color': '#ff0088cc'})
    color = len(service.command(session, 'palette.inspect', {})['colors'])-1
    vector = mutate(service, session, 'layer.create', {'type': 'vector', 'name': 'Imported vector'})['layer_index']
    mutate(service, session, 'vector.path', {'index': vector, 'frame': 1, 'origin': {'x': 0, 'y': 0},
        'segments': [{'c1x': 10, 'c1y': 0, 'c2x': 20, 'c2y': 0, 'x': 30, 'y': 0}], 'color_index': color, 'width': 3})
    state = mutate(service, session, 'layer.create', {'type': 'sound', 'name': 'Imported source sound'})
    sound = state['layer_index']
    asset = root/'source sound.wav'
    with wave.open(str(asset), 'wb') as output:
        output.setnchannels(1); output.setsampwidth(2); output.setframerate(8000); output.writeframes(b'\0\0'*2000)
    mutate(service, session, 'audio.import', {'index': sound, 'frame': 1, 'path': str(asset)})
    for _ in range(200):
        if service.inspect(session)['layers'][sound]['frames'][0]['duration_ms'] == 250:
            break
        time.sleep(.05)
    path = root/'source project.pclx'; mutate(service, session, 'document.save', {'path': str(path)})
    original = path.read_bytes()
    mutate(service, session, 'document.new', {'discard': True})
    before = service.inspect(session)
    result = mutate(service, session, 'layer.import', {'path': str(path), 'indices': [1, vector, sound]})
    assert len(result['layers']) == len(before['layers'])+3
    assert result['layers'][-1]['type'] == 4
    assert path.read_bytes() == original
    path.unlink(); asset.unlink()
    pixels = service.command(session, 'bitmap.inspect', {'index': 2, 'frame': 1, 'points': [{'x': 0, 'y': 0}]})
    assert pixels['points'][0]['rgba'] == [255, 0, 0, 255]
    imported_color = next(row for row in service.command(session, 'palette.inspect', {})['colors'] if row['name'] == 'Imported vector color')
    assert service.command(session, 'vector.inspect', {'index': 3, 'frame': 1})['curves'][0]['color_index'] == imported_color['index']
    mutate(service, session, 'history.undo', {})
    assert len(service.inspect(session)['layers']) == len(before['layers'])
    mutate(service, session, 'history.redo', {})
    assert len(service.inspect(session)['layers']) == len(before['layers'])+3
    mutate(service, session, 'document.save', {'path': str(root/'imported.pclx')})


def test_native_batch_publishes_one_native_undo_unit(native):
    service, session, root = native
    mutate(service, session, "tool.select", {"type": 7})
    before = service.inspect(session)
    blank = service.command(session, "frame.preview", {})["data"]
    steps = [
        {"operation": "project.fps", "arguments": {"fps": 24}},
        {"operation": "layer.create", "arguments": {"type": "bitmap", "name": "Batch artwork"}},
        {"operation": "canvas.stroke", "arguments": {"points": [{"x": -20, "y": 0}, {"x": 20, "y": 20}]}},
    ]
    after = mutate(service, session, "edit.batch", {"operations": steps})
    drawn = service.command(session, "frame.preview", {})["data"]
    assert after["completed"] == 3 and after["fps"] == 24
    assert len(after["layers"]) == len(before["layers"]) + 1 and drawn != blank
    assert after["document_id"] == before["document_id"]
    undone = mutate(service, session, "history.undo", {})
    assert undone["fps"] == before["fps"] and undone["layers"] == before["layers"]
    assert undone["document_id"] == before["document_id"]
    assert service.command(session, "frame.preview", {})["data"] == blank
    redone = mutate(service, session, "history.redo", {})
    assert redone["layers"] == after["layers"] and redone["fps"] == 24
    assert service.command(session, "frame.preview", {})["data"] == drawn


def test_native_failed_batch_rolls_back_and_preserves_prior_redo(native):
    service, session, root = native
    mutate(service, session, "tool.select", {"type": 7})
    mutate(service, session, "canvas.stroke", {"points": [{"x": -20, "y": 0}, {"x": 20, "y": 20}]})
    drawn = service.command(session, "frame.preview", {})["data"]
    mutate(service, session, "history.undo", {})
    before = service.inspect(session)
    with pytest.raises(StanleeError, match="invalid_context"):
        mutate(service, session, "edit.batch", {"operations": [
            {"operation": "project.fps", "arguments": {"fps": 18}},
            {"operation": "timeline.add_key", "arguments": {"frame": 1}},
        ]})
    after = service.inspect(session)
    for key in ("document_id", "path", "dirty", "layers", "frame", "fps"):
        assert after[key] == before[key]
    mutate(service, session, "history.redo", {})
    assert service.command(session, "frame.preview", {})["data"] == drawn
    current = service.inspect(session)
    with pytest.raises(StanleeError, match="unsupported_atomic_operation"):
        service._bridge(session).call("edit.batch", {"operations": [
            {"operation": "project.fps", "arguments": {"fps": 30}},
            {"operation": "document.save", "arguments": {"path": str(root/"forbidden.pclx")}},
        ]}, expected_revision=current["revision"], document_id=current["document_id"])
    assert not (root/"forbidden.pclx").exists()
    assert service.inspect(session)["fps"] == before["fps"]


@pytest.mark.parametrize("operation,arguments", [
    ("canvas.stroke", {"points": [{"x": 0, "y": 0, "pressure": 2}, {"x": 10, "y": 10}]}),
    ("timeline.remove_keys", {"index": 1, "frames": [1, 1]}),
    ("layer.create", {"type": "bitmap", "name": "x" * 257}),
    ("camera.key", {"index": 0, "frame": 2, "x": 0, "y": 0, "scale": 1, "rotation": 0, "path_x": 1}),
])
def test_native_batch_validates_nested_contracts_before_any_edit(native, operation, arguments):
    service, session, root = native
    before = service.inspect(session)
    with pytest.raises(StanleeError, match="invalid_arguments"):
        service._bridge(session).call("edit.batch", {"operations": [
            {"operation": "project.fps", "arguments": {"fps": 30}},
            {"operation": operation, "arguments": arguments},
        ]}, expected_revision=before["revision"], document_id=before["document_id"])
    assert service.inspect(session) == before


def test_native_layer_properties_order_duplication_opacity_and_deletion(native):
    service, session, root = native
    mutate(service, session, "layer.create", {"type": "bitmap", "name": "Source"})
    mutate(service, session, "tool.select", {"type": 7})
    mutate(service, session, "canvas.stroke", {"points": [{"x": -20, "y": 0}, {"x": 20, "y": 20}]})
    source = service.inspect(session)["layers"][2]
    changed = mutate(service, session, "layer.update", {"index": 2, "name": "Hidden", "visible": False})
    assert changed["layers"][2]["name"] == "Hidden" and not changed["layers"][2]["visible"]
    restored = mutate(service, session, "history.undo", {})
    assert restored["layers"][2] == source
    copied = mutate(service, session, "layer.duplicate", {"index": 2, "name": "Copy"})
    copy_id = copied["layers"][3]["layer_id"]
    assert copy_id != source["layer_id"]
    ordered = mutate(service, session, "layer.reorder", {"index": 3, "target": 1})
    assert ordered["layers"][1]["layer_id"] == copy_id
    mutate(service, session, "history.undo", {})
    faded = mutate(service, session, "content.opacity", {"index": 3, "frames": [1], "opacity": .25})
    assert faded["layers"][3]["frames"][0]["opacity"] == .25
    removed = mutate(service, session, "layer.delete", {"index": 3})
    assert len(removed["layers"]) == 3
    restored = mutate(service, session, "history.undo", {})
    assert restored["layers"][3]["layer_id"] == copy_id
    assert restored["layers"][3]["frames"][0]["opacity"] == .25
    with pytest.raises(StanleeError, match="invalid_context"):
        mutate(service, session, "layer.delete", {"index": 0})


def test_native_timeline_move_duplicate_exposure_reverse_and_remove(native):
    service, session, root = native
    mutate(service, session, "tool.select", {"type": 7})
    mutate(service, session, "canvas.stroke", {"points": [{"x": -20, "y": 0}, {"x": 20, "y": 20}]})
    original = service.command(session, "frame.preview", {"frame": 1})["data"]
    mutate(service, session, "timeline.duplicate_key", {"index": 1, "from": 1, "to": 3})
    assert service.command(session, "frame.preview", {"frame": 3})["data"] == original
    moved = mutate(service, session, "timeline.move_key", {"index": 1, "from": 3, "to": 5})
    assert {frame["frame"] for frame in moved["layers"][1]["frames"]} == {1, 5}
    exposed = mutate(service, session, "timeline.expose", {"index": 1, "frames": [1], "delta": 2})
    assert {frame["frame"] for frame in exposed["layers"][1]["frames"]} == {1, 7}
    mutate(service, session, "timeline.scrub", {"frame": 7})
    mutate(service, session, "canvas.stroke", {"points": [{"x": -20, "y": 20}, {"x": 20, "y": 0}]})
    second = service.command(session, "frame.preview", {"frame": 7})["data"]
    assert second != original
    mutate(service, session, "timeline.reverse", {"index": 1, "frames": [1, 7]})
    assert service.command(session, "frame.preview", {"frame": 1})["data"] == second
    mutate(service, session, "history.undo", {})
    assert service.command(session, "frame.preview", {"frame": 1})["data"] == original
    removed = mutate(service, session, "timeline.remove_keys", {"index": 1, "frames": [7]})
    assert [frame["frame"] for frame in removed["layers"][1]["frames"]] == [1]
    restored = mutate(service, session, "history.undo", {})
    assert {frame["frame"] for frame in restored["layers"][1]["frames"]} == {1, 7}
    with pytest.raises(StanleeError, match="invalid_context"):
        mutate(service, session, "timeline.remove_keys", {"index": 1, "frames": [1, 7]})
    selected = mutate(service, session, "timeline.select_keys", {"index": 1, "frames": [1, 7]})
    assert all(frame["selected"] for frame in selected["layers"][1]["frames"])


def test_native_camera_animation_reset_preview_and_save_reopen(native):
    service, session, root = native
    mutate(service, session, "camera.configure", {"index": 0, "width": 320, "height": 240})
    mutate(service, session, "layer.select", {"index": 1})
    mutate(service, session, "tool.select", {"type": 7})
    mutate(service, session, "canvas.stroke", {"points": [{"x": -20, "y": 0}, {"x": 20, "y": 20}]})
    mutate(service, session, "camera.key", {"index": 0, "frame": 10, "x": 40, "y": 20,
        "rotation": 10, "scale": 1.3, "easing": 17, "path_x": 15, "path_y": 5, "path_moved": True})
    keys = service.inspect(session)["layers"][0]["frames"]
    end = next(key for key in keys if key["frame"] == 10)
    assert (end["x"], end["y"], end["rotation"], end["scale"], end["easing"]) == (40, 20, 10, 1.3, 17)
    initial = service.command(session, "frame.preview", {"frame": 1, "camera_index": 0})
    animated = service.command(session, "frame.preview", {"frame": 10, "camera_index": 0})
    assert initial["width"] == 320 and initial["height"] == 240 and initial["data"] != animated["data"]
    mutate(service, session, "camera.reset", {"index": 0, "frame": 1, "field": 6})
    assert service.command(session, "frame.preview", {"frame": 10, "camera_index": 0})["data"] == initial["data"]
    mutate(service, session, "history.undo", {})
    assert service.command(session, "frame.preview", {"frame": 10, "camera_index": 0})["data"] == animated["data"]
    mutate(service, session, "project.fps", {"fps": 24})
    path = root/"animated-camera.pclx"
    mutate(service, session, "document.save", {"path": str(path)})
    old = service.inspect(session)
    mutate(service, session, "document.new", {"discard": True})
    mutate(service, session, "document.open", {"path": str(path)})
    reopened = service.inspect(session)
    assert reopened["fps"] == 24 and reopened["document_id"] != old["document_id"]
    assert reopened["layers"][0]["width"] == 320
    assert service.command(session, "frame.preview", {"frame": 10, "camera_index": 0})["data"] == animated["data"]
    mutate(service, session, "timeline.move_key", {"index": 0, "from": 1, "to": 5})
    mutate(service, session, "camera.reset", {"index": 0, "frame": 5, "field": 0})


def test_checkpoint_recovery_preserves_source_and_failure_preserves_active_document(native):
    service, session, root = native
    mutate(service, session, "tool.select", {"type": 7})
    mutate(service, session, "canvas.stroke", {"points": [{"x": -20, "y": 0}, {"x": 20, "y": 0}]})
    source = root/"original.pclx"
    mutate(service, session, "document.save", {"path": str(source)})
    source_bytes = source.read_bytes()
    mutate(service, session, "project.fps", {"fps": 24})
    checkpoint = root/"checkpoint.pclx"
    before = service.inspect(session)
    result = mutate(service, session, "document.checkpoint", {"path": str(checkpoint)})
    after = service.inspect(session)
    assert after["event_sequence"] == before["event_sequence"] + 1
    assert {key: value for key, value in after.items() if key != "event_sequence"} == {
        key: value for key, value in before.items() if key != "event_sequence"}
    assert Path(result["source_path"]) == source
    assert result["source_dirty"] is True
    mutate(service, session, "project.fps", {"fps": 18})
    corrupt = root/"corrupt.pclx"
    corrupt.write_bytes(b"not a native archive")
    before_failure = service.inspect(session)
    with pytest.raises(StanleeError, match="invalid_document"):
        mutate(service, session, "document.recover", {"path": str(corrupt), "discard": True})
    assert service.inspect(session) == before_failure
    with pytest.raises(StanleeError, match="discard_required"):
        mutate(service, session, "document.recover", {"path": str(checkpoint)})
    result = mutate(service, session, "document.recover", {"path": str(checkpoint), "source_path": str(source), "discard": True})
    assert result["document_id"] != before_failure["document_id"]
    assert result["fps"] == 24 and Path(result["path"]) == source and result["dirty"]
    assert source.read_bytes() == source_bytes
    with pytest.raises(StanleeError, match="invalid_document"):
        service.command(session, "project.fps", {"fps": 30}, result["revision"], before_failure["document_id"])


def test_revocation_returns_its_response_then_removes_discovery(native):
    service, session, root = native
    bridge = service._bridge(session)
    result = mutate(service, session, "session.disconnect", {})
    assert result["state"] == "disconnected"
    for _ in range(100):
        if not service.sessions():
            break
        time.sleep(.02)
    assert service.sessions() == []
    assert not (service.directory/(session+".json")).exists()
    with pytest.raises(StanleeError):
        bridge.call("document.inspect")


def test_native_authentication_revision_and_workspace_boundaries(native):
    service, session, root = native
    assert "token" not in service.sessions()[0]
    narrow = root/"narrow-workspace"
    narrow.mkdir()
    narrower_service = Service([str(narrow)], service.directory)
    with pytest.raises(StanleeError, match="workspace_denied"):
        narrower_service.inspect(session)
    bridge = service._bridge(session)
    bridge.record["token"] = "invalid"
    with pytest.raises(StanleeError, match="unauthorized"):
        bridge.call("document.inspect")
    before = service.inspect(session)
    mutate(service, session, "timeline.scrub", {"frame": 2})
    with pytest.raises(StanleeError, match="stale_revision"):
        service.command(session, "project.fps", {"fps": 24}, before["revision"], before["document_id"])
    current = service.inspect(session)
    # Call the bridge directly to prove enforcement beyond Python's preflight.
    with pytest.raises(StanleeError, match="workspace_denied"):
        service._bridge(session).call("document.save", {"path": str(root.parent/"outside.pclx")},
                                     expected_revision=current["revision"], document_id=current["document_id"])
    with pytest.raises(StanleeError, match="invalid_arguments"):
        service._bridge(session).call("project.fps", {"fps": 24, "unknown": 1},
                                     expected_revision=current["revision"], document_id=current["document_id"])
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        short_path = ctypes.WinDLL("kernel32", use_last_error=True).GetShortPathNameW
        short_path.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD]
        short_path.restype = wintypes.DWORD
        buffer = ctypes.create_unicode_buffer(32768)
        count = short_path(str(root), buffer, len(buffer))
        if 0 < count < len(buffer):
            alias = str(Path(buffer.value)/"short-path-snapshot.pclx")
            current = service.inspect(session)
            service._bridge(session).call("document.snapshot", {"path": alias},
                expected_revision=current["revision"], document_id=current["document_id"])
            assert (root/"short-path-snapshot.pclx").is_file()


def test_native_drawing_save_reopen_and_undo(native):
    service, session, root = native
    for kind in ("vector", "sound", "camera"):
        mutate(service, session, "layer.create", {"type": kind, "name": kind})
    assert {row["type"] for row in service.inspect(session)["layers"]} == {1, 2, 4, 5}
    mutate(service, session, "layer.select", {"index": 1})
    mutate(service, session, "tool.select", {"type": 7})
    mutate(service, session, "color.set", {"color": "#ee7828"})
    mutate(service, session, "canvas.stroke", {"points": [{"x": -30, "y": -20, "pressure": .2}, {"x": 0, "y": 30, "pressure": 1}, {"x": 30, "y": -20, "pressure": .2}]})
    painted = service.command(session, "frame.preview", {})
    assert base64.b64decode(painted["data"]).startswith(b"\x89PNG\r\n\x1a\n")
    before_snapshot = service.inspect(session)
    snapshot = root/"unsaved-snapshot.pclx"
    mutate(service, session, "document.snapshot", {"path": str(snapshot), "fps": 18})
    after_snapshot = service.inspect(session)
    for key in ("path", "dirty", "document_id", "revision", "layers", "fps", "frame"):
        assert after_snapshot[key] == before_snapshot[key]
    assert snapshot.read_bytes().startswith(b"PK")
    with zipfile.ZipFile(snapshot) as archive:
        from xml.etree import ElementTree
        xml = ElementTree.fromstring(archive.read("main.xml"))
        assert xml.find(".//fps").get("value") == "18"
    assert service.command(session, "frame.preview", {})["data"] == painted["data"]
    mutate(service, session, "history.undo", {})
    empty = service.command(session, "frame.preview", {})
    assert painted["data"] != empty["data"]
    mutate(service, session, "history.redo", {})
    assert service.command(session, "frame.preview", {})["data"] == painted["data"]
    mutate(service, session, "timeline.add_key", {"frame": 3})
    mutate(service, session, "project.fps", {"fps": 24})
    path = root/"Unicode animation 漫画.pclx"
    mutate(service, session, "document.save", {"path": str(path)})
    assert path.read_bytes().startswith(b"PK")
    assert not service.inspect(session)["dirty"]
    original_bytes = path.read_bytes()
    alias = root/"original-hardlink.pclx"
    try:
        os.link(path, alias)
    except OSError:
        alias = path
    with pytest.raises(StanleeError, match="invalid_path"):
        mutate(service, session, "document.snapshot", {"path": str(alias), "overwrite": True})
    assert path.read_bytes() == original_bytes
    old = service.inspect(session)
    mutate(service, session, "document.new", {"discard": True})
    mutate(service, session, "document.open", {"path": str(path), "discard": True})
    state = service.inspect(session)
    assert state["fps"] == 24
    assert state["document_id"] != old["document_id"]
    assert Path(state["path"]).resolve() == path.resolve()
    assert service.command(session, "frame.preview", {"frame": 1})["data"] == painted["data"]
    result = export_saved(Path(os.environ["STANLEE_TEST_APP"]), service.workspace,
                         ExportOptions(str(path), [str(root/"animation.png")], width=320, height=240, start=1, end="3", transparency=True))
    assert len(result["outputs"]) == 3
    assert all(item["width"] == 320 and item["height"] == 240 for item in result["outputs"])


def test_official_mcp_to_native_edit_and_image(native):
    service, session, root = native
    async def scenario():
        async with Client(create_server(service)) as client:
            state_result = await client.call_tool("inspect_document", {"session_id": session})
            assert not state_result.is_error
            state = state_result.structured_content
            response = await client.call_tool("command", {"session_id": session, "operation": "project.fps", "arguments": {"fps": 18},
                                                          "expected_revision": state["revision"], "document_id": state["document_id"]})
            assert not response.is_error
            assert service.inspect(session)["fps"] == 18
            preview = await client.call_tool("preview", {"session_id": session})
            assert not preview.is_error
            assert any(item.type == "image" for item in preview.content)
    asyncio.run(scenario())


def test_native_tool_properties_validate_before_applying(native):
    service, session, root = native
    mutate(service, session, "tool.select", {"type": 7})
    tool = service.command(session, "tool.inspect", {})
    width = next(p for p in tool["properties"] if "width" in p["name"].lower() and p["type"] in {"integer", "number"} and p["enabled"])
    chosen = max(width["minimum"], min(width["maximum"], 12))
    mutate(service, session, "tool.configure", {"values": {width["name"]: chosen}})
    changed = service.command(session, "tool.inspect", {})
    assert next(p["value"] for p in changed["properties"] if p["name"] == width["name"]) == chosen
    with pytest.raises(StanleeError, match="invalid_arguments"):
        mutate(service, session, "tool.configure", {"values": {width["name"]: width["maximum"]+1}})
    assert service.command(session, "tool.inspect", {})["properties"] == changed["properties"]


def test_native_vector_stroke_uses_palette_and_native_undo(native):
    service, session, root = native
    mutate(service, session, "layer.create", {"type": "vector", "name": "Vector artwork"})
    index = next(layer["index"] for layer in service.inspect(session)["layers"] if layer["type"] == 2)
    mutate(service, session, "layer.select", {"index": index})
    mutate(service, session, "tool.select", {"type": 7})
    with pytest.raises(StanleeError, match="unsupported_capability"):
        mutate(service, session, "color.set", {"color": "#ff0000"})
    palette = service.command(session, "palette.inspect", {})
    assert palette["colors"]
    mutate(service, session, "color.select_index", {"index": 0})
    empty = service.command(session, "frame.preview", {})["data"]
    mutate(service, session, "canvas.stroke", {"points": [{"x": -20, "y": -20, "pressure": .5}, {"x": 0, "y": 20, "pressure": 1}, {"x": 20, "y": -20, "pressure": .5}]})
    drawn = service.command(session, "frame.preview", {})["data"]
    assert drawn != empty
    mutate(service, session, "history.undo", {})
    assert service.command(session, "frame.preview", {})["data"] == empty
    mutate(service, session, "history.redo", {})
    assert service.command(session, "frame.preview", {})["data"] == drawn


def test_launches_a_separate_bridge_profile(native, monkeypatch):
    service, session, root = native
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.setenv("QT_STYLE_OVERRIDE", "Fusion")
    launcher = Service([str(root)], service.directory, executable=os.environ["STANLEE_TEST_APP"])
    launched = launcher.launch()
    process = launcher.children[0]
    try:
        for _ in range(200):
            if process.poll() is not None:
                pytest.fail("Launched bridge process exited")
            if len(launcher.sessions()) == 2:
                break
            time.sleep(.05)
        assert len(launcher.sessions()) == 2
        original = next(item for item in service.sessions() if item["session_id"] == session)
        assert launched["pid"] != original["pid"]
        attached = next(item["session_id"] for item in launcher.sessions() if item["pid"] == launched["pid"])
        mutate(launcher, attached, "project.fps", {"fps": 18})
        assert launcher.inspect(attached)["fps"] == 18
        assert service.inspect(session)["fps"] == 12
    finally:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)

def test_native_vector_geometry_styles_transforms_and_save(native):
    service, session, root = native
    mutate(service, session, 'layer.create', {'type':'vector','name':'Editable paths'})
    state=service.inspect(session);index=state['layer_index']
    args={'index':index,'frame':1,'origin':{'x':-30,'y':0,'pressure':.4},
          'segments':[{'c1x':-10,'c1y':-30,'c2x':10,'c2y':30,'x':30,'y':0,'pressure':1}],
          'color_index':0,'width':8,'variable_width':True}
    mutate(service,session,'vector.path',args)
    inspect=lambda: service.command(session,'vector.inspect',{'index':index,'frame':1})
    vector=inspect();assert vector['curve_count']==1 and vector['curves'][0]['width']==8
    before=service.command(session,'frame.preview',{})['data']
    mutate(service,session,'vector.geometry',{'index':index,'frame':1,'curve':0,'vertex':0,'x':50,'y':20,'c1x':-20,'c1y':-40})
    assert inspect()['curves'][0]['segments'][0]['x']==50
    mutate(service,session,'history.undo',{})
    assert service.command(session,'frame.preview',{})['data']==before
    mutate(service,session,'vector.style',{'index':index,'frame':1,'curves':[0],'width':14,'feather':2})
    assert inspect()['curves'][0]['width']==14
    mutate(service,session,'vector.transform',{'index':index,'frame':1,'curves':[0],'matrix':[1,0,0,1,20,10]})
    assert inspect()['curves'][0]['origin']['x']==-10
    current=service.inspect(session)
    with pytest.raises(StanleeError,match='invalid_arguments'):
        mutate(service,session,'vector.transform',{'index':index,'frame':1,'curves':[0],'matrix':[0,0,0,0,0,0]})
    assert inspect()['curves'][0]['origin']['x']==-10
    path=root/'vector-path.pclx';mutate(service,session,'document.save',{'path':str(path)})
    expected=inspect()['curves']
    mutate(service,session,'document.new',{'discard':True});mutate(service,session,'document.open',{'path':str(path)})
    reopened=inspect()['curves']
    for rows in (expected,reopened):
        for row in rows:
            row.pop('selected',None)
            for segment in row['segments']: segment.pop('selected',None)
    assert reopened==expected
    mutate(service,session,'vector.delete',{'index':index,'frame':1,'curves':[0]})
    assert inspect()['curve_count']==0
    mutate(service,session,'history.undo',{})
    assert inspect()['curve_count']==1


def test_native_vector_transfer_undo_reopen_and_batch_rollback(native):
    service, session, root = native
    source = mutate(service, session, "layer.create", {"type": "vector", "name": "Source"})["layer_index"]
    destination = mutate(service, session, "layer.create", {"type": "vector", "name": "Destination"})["layer_index"]
    mutate(service, session, "timeline.add_key", {"frame": 3})
    points = [(15, -15), (15, 15), (-15, 15), (-15, -15)]
    drawing = {
        "origin": {"x": -15, "y": -15, "pressure": .5},
        "segments": [{"x": x, "y": y, "c1x": x, "c1y": y, "c2x": x, "c2y": y, "pressure": .75}
                     for x, y in points],
        "color_index": 0, "width": 3, "variable_width": True,
    }
    mutate(service, session, "vector.path", {**drawing, "index": source, "frame": 1})
    mutate(service, session, "vector.fill", {"index": source, "frame": 1, "curves": [0], "color_index": 0})
    mutate(service, session, "vector.path", {**drawing, "index": destination, "frame": 3})
    transfer = {"index": source, "frame": 1, "target_index": destination, "target_frame": 3,
                "curves": [0], "dx": 40, "dy": -6}

    def inspect(index, frame):
        details = service.command(session, "vector.inspect", {"index": index, "frame": frame})
        return details["curves"], details["areas"]

    source_before = inspect(source, 1)
    destination_before = inspect(destination, 3)
    for invalid, error in [
        ({"target_frame": 2}, "invalid_context"),
        ({"target_index": 1}, "invalid_context"),
        ({"target_index": source, "target_frame": 1, "cut": True}, "invalid_context"),
        ({"curves": [1]}, "invalid_selection"),
        ({"curves": [0, 0]}, "invalid_arguments"),
    ]:
        with pytest.raises(StanleeError, match=error):
            mutate(service, session, "vector.transfer", {**transfer, **invalid})
        assert inspect(source, 1) == source_before
        assert inspect(destination, 3) == destination_before

    mutate(service, session, "vector.transfer", transfer)
    assert inspect(source, 1) == source_before
    copied_curves, copied_areas = inspect(destination, 3)
    assert len(copied_curves) == 2 and len(copied_areas) == 1
    new_curve = copied_curves[1]
    assert new_curve["origin"] == {"x": 25, "y": -21, "pressure": .5}
    assert new_curve["width"] == 3 and new_curve["variable_width"] is True
    assert new_curve["segments"][0]["c1x"] == 55 and new_curve["segments"][0]["c2y"] == -21
    assert new_curve["segments"][0]["pressure"] == .75
    assert {vertex["curve"] for vertex in copied_areas[0]["vertices"]} == {1}
    assert copied_areas[0]["color_index"] == source_before[1][0]["color_index"]

    mutate(service, session, "history.undo", {})
    assert inspect(destination, 3) == destination_before
    with pytest.raises(StanleeError, match="invalid_context"):
        mutate(service, session, "edit.batch", {"operations": [
            {"operation": "vector.transfer", "arguments": {**transfer, "cut": True}},
            {"operation": "timeline.move_key", "arguments": {"index": destination, "from": 3, "to": 1}},
        ]})
    assert inspect(source, 1) == source_before
    assert inspect(destination, 3) == destination_before
    mutate(service, session, "history.redo", {})
    assert inspect(destination, 3) == (copied_curves, copied_areas)
    mutate(service, session, "history.undo", {})

    mutate(service, session, "vector.transfer", {**transfer, "cut": True})
    assert inspect(source, 1) == ([], [])
    assert inspect(destination, 3) == (copied_curves, copied_areas)
    mutate(service, session, "history.undo", {})
    assert inspect(source, 1) == source_before
    assert inspect(destination, 3) == destination_before
    mutate(service, session, "history.redo", {})

    path = root / "転送-reference.pclx"
    mutate(service, session, "document.save", {"path": str(path)})
    mutate(service, session, "document.new", {"discard": True})
    mutate(service, session, "document.open", {"path": str(path)})
    assert inspect(source, 1) == ([], [])
    assert inspect(destination, 3) == (copied_curves, copied_areas)


def test_native_palette_roundtrip_and_used_color_guard(native):
    service,session,root=native
    original=service.command(session,'palette.inspect',{})['colors']
    mutate(service,session,'palette.add',{'name':'Accent','color':'#12ab78'})
    colors=service.command(session,'palette.inspect',{})['colors'];index=len(colors)-1
    assert colors[-1]['name']=='Accent'
    mutate(service,session,'palette.update',{'index':index,'name':'Changed','color':'#aa3344'})
    mutate(service,session,'palette.move',{'index':index,'target':0})
    assert service.command(session,'palette.inspect',{})['colors'][0]['name']=='Changed'
    mutate(service,session,'history.undo',{})
    assert service.command(session,'palette.inspect',{})['colors'][-1]['name']=='Changed'
    path=root/'palette.xml';mutate(service,session,'palette.export',{'path':str(path)})
    assert path.is_file()
    mutate(service,session,'palette.remove',{'index':index})
    assert service.command(session,'palette.inspect',{})['colors']==original
    mutate(service,session,'history.undo',{})
    assert service.command(session,'palette.inspect',{})['colors'][-1]['name']=='Changed'
    mutate(service,session,'palette.import',{'path':str(path),'replace':True})
    assert service.command(session,'palette.inspect',{})['colors'][-1]['name']=='Changed'
    with pytest.raises(StanleeError,match='unsupported_atomic_operation'):
        mutate(service,session,'edit.batch',{'operations':[{'operation':'palette.import','arguments':{'path':str(path)}}]})


@pytest.mark.parametrize("native", ["native-audio"], indirect=True)
def test_native_sound_asset_import_undo_source_independence_and_timing(native):
    import wave
    service,session,root=native
    source=root/'tone.wav'
    with wave.open(str(source),'wb') as audio:
        audio.setnchannels(1);audio.setsampwidth(2);audio.setframerate(8000);audio.writeframes(b'\0\0'*8000)
    created=mutate(service,session,'layer.create',{'type':'sound','name':'Sound'})
    index=created['layer_index']
    mutate(service,session,'audio.import',{'index':index,'frame':3,'path':str(source),'name':'One second'})
    for _ in range(100):
        state=service.inspect(session);frames=state['layers'][index]['frames']
        if frames and frames[0]['duration_ms']>0:break
        time.sleep(.05)
    assert frames[0]['duration_ms']==1000 and frames[0]['length']==12, (root/'native.log').read_text()[-4000:]
    source.unlink()
    mutate(service,session,'project.fps',{'fps':24})
    assert service.inspect(session)['layers'][index]['frames'][0]['length']==24
    mutate(service,session,'history.undo',{})
    assert service.inspect(session)['fps']==12
    mutate(service,session,'audio.update',{'index':index,'frame':3,'name':'Renamed'})
    assert service.inspect(session)['layers'][index]['frames'][0]['name']=='Renamed'
    mutate(service,session,'history.undo',{})
    assert service.inspect(session)['layers'][index]['frames'][0]['name']=='One second'
    path=root/'sound.pclx';mutate(service,session,'document.save',{'path':str(path)})
    with zipfile.ZipFile(path) as archive:
        assert any(name.endswith('.wav') for name in archive.namelist())


def test_native_playback_view_and_safe_close(native):
    service,session,root=native
    capabilities = service.command(session, 'session.capabilities', {})
    assert {'playback.set', 'events.poll', 'vector.transfer'} <= set(capabilities['operations'])
    # Playback advances revisions. Give the stop command a full frame interval
    # to inspect and dispatch under load.
    mutate(service,session,'project.fps',{'fps':1})
    before = service.command(session, 'events.poll', {})['latest']
    mutate(service,session,'project.playback',{'loop':True,'ranged':True,'start':2,'end':8})
    started = mutate(service,session,'playback.set',{'playing':True,'sound':False})
    assert started['playback']['playing'] is True
    stopped = mutate(service,session,'playback.set',{'playing':False})
    assert stopped['playback']['playing'] is False
    events = service.command(session, 'events.poll', {'after': before})
    assert {'project.playback', 'playback.set'} <= {event['kind'] for event in events['events']}
    assert not events['gap'] and events['latest'] > before
    assert service.inspect(session)['playback']['loop']
    mutate(service,session,'history.undo',{})
    assert not service.inspect(session)['playback']['loop']
    mutate(service,session,'view.set',{'scale':1.5,'rotation':20,'x':12,'y':23,'flip_horizontal':True})
    view=service.command(session,'view.inspect',{})
    assert view['x']==12 and view['y']==23 and view['flip_horizontal']
    mutate(service,session,'project.fps',{'fps':24})
    with pytest.raises(StanleeError,match='discard_required'):mutate(service,session,'session.close',{})
    result=mutate(service,session,'session.close',{'discard':True})
    assert result['state']=='closing'
    for _ in range(100):
        if not service.sessions():break
        time.sleep(.02)
    assert not service.sessions()


def test_native_closed_vector_fill_selection_clear_and_bitmap_import(native):
    service,session,root=native
    created=mutate(service,session,'layer.create',{'type':'vector','name':'Filled vector'})
    index=created['layer_index']
    vertices=[(20,-20),(20,20),(-20,20),(-20,-20)]
    segments=[{'x':x,'y':y,'c1x':x,'c1y':y,'c2x':x,'c2y':y} for x,y in vertices]
    mutate(service,session,'vector.path',{'index':index,'frame':1,'origin':{'x':-20,'y':-20},'segments':segments,'color_index':0,'width':2})
    mutate(service,session,'vector.select',{'index':index,'frame':1,'curves':[0]})
    assert service.command(session,'vector.inspect',{'index':index,'frame':1})['curves'][0]['selected']
    mutate(service,session,'vector.fill',{'index':index,'frame':1,'curves':[0],'color_index':0})
    assert service.command(session,'vector.inspect',{'index':index,'frame':1})['area_count']>0
    painted=service.command(session,'frame.preview',{})['data']
    mutate(service,session,'content.clear',{'index':index,'frames':[1]})
    assert service.command(session,'vector.inspect',{'index':index,'frame':1})['curve_count']==0
    mutate(service,session,'history.undo',{})
    assert service.command(session,'frame.preview',{})['data']==painted
    image=root/'artwork.png';image.write_bytes(base64.b64decode(painted))
    mutate(service,session,'content.clear',{'index':index,'frames':[1]})
    mutate(service,session,'import.image',{'index':1,'frame':1,'path':str(image),'position':1})
    image.unlink()
    assert service.command(session,'frame.preview',{})['data']==painted
    mutate(service,session,'history.undo',{})
    assert service.command(session,'frame.preview',{})['data']!=painted


def bitmap_fixture(root):
    import zlib
    def chunk(kind,data):
        return struct.pack('!I',len(data))+kind+data+struct.pack('!I',zlib.crc32(kind+data)&0xffffffff)
    row=b'\xff\xff\xff\xff'+b'\x00\x00\x00\xff'+b'\xff\x00\x00\xff'+b'\xff\xff\xff\xff'
    data=b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('!IIBBBBB',4,2,8,6,0,0,0))+chunk(b'IDAT',zlib.compress((b'\x00'+row)*2))+chunk(b'IEND',b'')
    path=root/'bitmap.png';path.write_bytes(data);return path


def test_native_bitmap_region_transform_copy_cut_undo_and_paper(native):
    service,session,root=native
    path=bitmap_fixture(root)
    mutate(service,session,'import.image',{'index':1,'frame':1,'path':str(path),'position':4})
    path.unlink()
    def pixels(index,points):
        return [p['rgba'] for p in service.command(session,'bitmap.inspect',{'index':index,'frame':1,'points':[{'x':x,'y':y} for x,y in points]})['points']]
    assert pixels(1,[(-2,-1),(-1,-1),(0,0),(5,5)])==[[255,255,255,255],[0,0,0,255],[255,0,0,255],[0,0,0,0]]
    mutate(service,session,'content.opacity',{'index':1,'frames':[1],'opacity':.35})
    original=service.inspect(session)
    service.command(session,'bitmap.inspect',{'index':1,'frame':1})
    assert service.inspect(session)==original
    mutate(service,session,'bitmap.transform',{'index':1,'frame':1,'rect':{'x':-1,'y':-1,'width':1,'height':2},'matrix':[1,0,0,1,2,0]})
    assert pixels(1,[(-1,-1),(1,-1)])==[[0,0,0,0],[0,0,0,255]]
    mutate(service,session,'history.undo',{})
    assert pixels(1,[(-1,-1),(1,-1)])==[[0,0,0,255],[255,255,255,255]]
    mutate(service,session,'bitmap.transform',{'index':1,'frame':1,'matrix':[-1,0,0,1,0,0]})
    assert pixels(1,[(-1,-1),(0,-1)])==[[255,0,0,255],[0,0,0,255]]
    mutate(service,session,'history.undo',{})
    target=mutate(service,session,'layer.create',{'type':'bitmap','name':'Copy destination'})['layer_index']
    mutate(service,session,'bitmap.copy',{'index':1,'frame':1,'target_index':target,'target_frame':1,'rect':{'x':-1,'y':-1,'width':1,'height':2},'dx':10,'cut':True})
    assert pixels(1,[(-1,-1)])==[[0,0,0,0]]
    assert pixels(target,[(9,-1)])==[[0,0,0,255]]
    mutate(service,session,'history.undo',{})
    assert pixels(1,[(-1,-1)])==[[0,0,0,255]]
    assert pixels(target,[(9,-1)])==[[0,0,0,0]]
    mutate(service,session,'bitmap.paper',{'index':1,'frames':[1],'threshold':240,'red':True,'green':True,'blue':True})
    assert pixels(1,[(-2,-1),(-1,-1),(0,0)])==[[0,0,0,0],[1,1,1,255],[254,0,0,255]]
    assert service.command(session,'bitmap.inspect',{'index':1,'frame':1})['opacity']==.35
    project=root/'bitmap.pclx';mutate(service,session,'document.save',{'path':str(project)})
    mutate(service,session,'document.new',{'discard':True});mutate(service,session,'document.open',{'path':str(project)})
    assert pixels(1,[(-2,-1),(-1,-1),(0,0)])==[[0,0,0,0],[1,1,1,255],[254,0,0,255]]
    assert service.command(session,'bitmap.inspect',{'index':1,'frame':1})['opacity']==.35


    mutate(service,session,'timeline.duplicate_key',{'index':1,'from':1,'to':4})
    mutate(service,session,'bitmap.paper',{'index':1,'frames':[1,4],'threshold':0,'red':False,'green':False,'blue':False})
    for frame in (1,4):
        sample=service.command(session,'bitmap.inspect',{'index':1,'frame':frame,'points':[{'x':-1,'y':-1}]})
        assert sample['points'][0]['rgba']==[0,0,0,0]
    mutate(service,session,'history.undo',{})
    assert pixels(1,[(-1,-1)])==[[1,1,1,255]]


def test_native_bitmap_invalid_geometry_and_batch_restore_pixels(native):
    service,session,root=native
    mutate(service,session,'import.image',{'index':1,'frame':1,'path':str(bitmap_fixture(root)),'position':4})
    def inspect():return service.command(session,'bitmap.inspect',{'index':1,'frame':1,'points':[{'x':1,'y':0}]})
    original=inspect()
    for matrix in ([0,0,0,0,0,0],[10000,0,0,10000,0,0]):
        with pytest.raises(StanleeError,match='invalid_arguments'):
            mutate(service,session,'bitmap.transform',{'index':1,'frame':1,'matrix':matrix})
        assert inspect()['points']==original['points']
    with pytest.raises(StanleeError,match='invalid_selection'):
        mutate(service,session,'edit.batch',{'operations':[
            {'operation':'bitmap.transform','arguments':{'index':1,'frame':1,'matrix':[1,0,0,1,5,0]}},
            {'operation':'bitmap.copy','arguments':{'index':1,'frame':1,'target_index':1,'target_frame':99}}]})
    assert inspect()['points']==original['points']
    assert inspect()['bounds']==original['bounds']


def test_native_cli_rejects_invalid_exports_with_failure_exit(native):
    service, session, root = native
    source = root/'cli-reference.pclx'
    mutate(service, session, 'document.save', {'path': str(source)})
    environment = os.environ.copy()
    environment.update(STANLEE_AUTOMATION='0', STANLEE_SETTINGS_DIR=str(root/'cli-settings'),
                       QT_QPA_PLATFORM='offscreen', QT_STYLE_OVERRIDE='Fusion', LANG='fr_FR.UTF-8')
    environment.pop('STANLEE_DISCOVERY_DIR', None)
    environment.pop('STANLEE_WORKSPACES', None)
    cases = [
        ('missing-camera.png', ['--camera', 'Missing camera']),
        ('unsupported.invalid', []),
        ('missing/image.png', []),
        ('missing/movie.mp4', []),
        ('width.png', ['--width', '0']),
        ('negative-width.png', ['--width', '-1']),
        ('height.png', ['--height', 'not-a-number']),
        ('empty-height.png', ['--height', '']),
        ('start.png', ['--start', '0']),
        ('range.png', ['--start', '2', '--end', '1']),
        ('end.png', ['--end', '-3']),
        ('overflow.png', ['--width', '2147483648']),
        ('area.png', ['--width', '20000', '--height', '20000']),
        ('alpha.mp4', ['--transparency']),
    ]
    before = source.read_bytes()
    for index, (output, options) in enumerate(cases):
        destination = root/f'case-{index}'/output
        destination.parent.parent.mkdir(exist_ok=True)
        # For the explicit missing-parent cases, leave that directory absent.
        if not output.startswith('missing/'):
            destination.parent.mkdir(exist_ok=True)
        result = subprocess.run([os.environ['STANLEE_TEST_APP'], str(source), '--export', str(destination),
                                 '--start', '1', '--end', '1', *options], env=environment,
                                capture_output=True, timeout=30)
        assert result.returncode != 0, (options, result.stdout, result.stderr)
        assert not list(destination.parent.glob(destination.stem+'*'))
    assert source.read_bytes() == before
    # Repeated camera labels are legal document state, but cannot identify one
    # camera in a name-only CLI request. Do not silently choose one of them.
    mutate(service, session, 'layer.create', {'type': 'camera', 'name': 'Camera Layer'})
    mutate(service, session, 'document.save', {'path': str(source), 'overwrite': True})
    destination = root/'ambiguous.png'
    result = subprocess.run([os.environ['STANLEE_TEST_APP'], str(source), '--export', str(destination),
                             '--camera', 'Camera Layer', '--end', '1'], env=environment,
                            capture_output=True, timeout=30)
    assert result.returncode != 0, (result.stdout, result.stderr)
    assert not list(root.glob('ambiguous*'))
    with pytest.raises(StanleeError, match='native_failure'):
        export_saved(Path(os.environ['STANLEE_TEST_APP']), service.workspace,
                     ExportOptions(str(source), [str(root/'unpublished.png')], camera='Camera Layer', end='1'))
    assert not list(root.glob('unpublished*'))


def test_native_movie_matches_selected_camera_image_composition(native):
    import shutil
    service, session, root = native
    application = Path(os.environ['STANLEE_TEST_APP'])
    encoder = application.parent/'plugins'/('ffmpeg.exe' if os.name == 'nt' else 'ffmpeg')
    if not encoder.is_file():
        if os.sys.platform in {'darwin', 'win32'} or not shutil.which('ffmpeg'):
            pytest.skip('Native movie encoder not deployed beside this source build')
        encoder = Path(shutil.which('ffmpeg'))
    mutate(service, session, 'camera.configure', {'index': 0, 'width': 320, 'height': 240})
    mutate(service, session, 'import.image', {'index': 1, 'frame': 1, 'path': str(bitmap_fixture(root)), 'position': 4})
    mutate(service, session, 'bitmap.transform', {'index': 1, 'frame': 1, 'matrix': [40, 0, 0, 40, 0, 0]})
    created = mutate(service, session, 'layer.create', {'type': 'camera', 'name': 'Translated camera'})
    camera = created['layer_index']
    mutate(service, session, 'camera.configure', {'index': camera, 'width': 320, 'height': 240})
    mutate(service, session, 'camera.key', {'index': camera, 'frame': 1, 'x': 90, 'y': 35, 'scale': 1, 'rotation': 0, 'overwrite': True})
    source = root/'camera-composition.pclx'
    mutate(service, session, 'document.save', {'path': str(source)})
    before = source.read_bytes()
    def export(name, camera_name):
        result = export_saved(application, service.workspace, ExportOptions(str(source), [str(root/name)],
            camera=camera_name, width=320, height=240, end='1'))
        return Path(result['outputs'][0]['path'])
    expected = export('translated.png', 'Translated camera')
    other = export('default.png', 'Camera Layer')
    movie = export('translated.mp4', 'Translated camera')
    def decode(path):
        result = subprocess.run([str(encoder), '-v', 'error', '-i', str(path), '-frames:v', '1',
            '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-'], capture_output=True, timeout=30, check=True)
        assert len(result.stdout) == 320*240*3
        return result.stdout
    png, wrong, encoded = map(decode, (expected, other, movie))
    def difference(a, b):
        return sum(abs(x-y) for x, y in zip(a, b))/len(a)
    assert difference(png, wrong) > 5, 'Fixture cameras must produce materially different content'
    assert difference(png, encoded) < 3, 'Movie must retain the selected native camera composition'
    assert source.read_bytes() == before


def test_repeated_camera_label_exports_only_the_selected_id(native):
    import shutil
    service, session, root = native
    application = Path(os.environ["STANLEE_TEST_APP"])
    encoder = application.parent / "plugins" / "ffmpeg"
    if not encoder.is_file():
        found = shutil.which("ffmpeg")
        if not found:
            pytest.skip("ffmpeg is required to decode the selected camera frames")
        encoder = Path(found)
    mutate(service, session, "camera.configure", {"index": 0, "width": 320, "height": 240})
    mutate(service, session, "import.image", {"index": 1, "frame": 1, "path": str(bitmap_fixture(root)), "position": 4})
    mutate(service, session, "bitmap.transform", {"index": 1, "frame": 1, "matrix": [40, 0, 0, 40, 0, 0]})
    created = mutate(service, session, "layer.create", {"type": "camera", "name": "Second view"})
    camera = created["layer_index"]
    mutate(service, session, "camera.configure", {"index": camera, "width": 320, "height": 240})
    mutate(service, session, "camera.key", {"index": camera, "frame": 1, "x": 90, "y": 35, "scale": 1, "rotation": 0, "overwrite": True})
    mutate(service, session, "layer.update", {"index": camera, "name": "Camera Layer"})
    named = [row for row in service.inspect(session)["layers"] if row["name"] == "Camera Layer"]
    assert len(named) == 2
    assert named[0]["native_id"] != named[1]["native_id"]
    source = root / "repeated-label.pclx"
    mutate(service, session, "document.save", {"path": str(source)})
    ambiguous = root / "ambiguous.png"
    with pytest.raises(StanleeError, match="native_failure"):
        export_saved(application, service.workspace, ExportOptions(
            str(source), [str(ambiguous)], camera="Camera Layer", width=320, height=240, end="1"))
    assert not ambiguous.exists()

    def export(native_id):
        result = export_saved(application, service.workspace, ExportOptions(
            str(source), [str(root / f"camera-{native_id}.png")], camera="Camera Layer",
            camera_id=native_id, width=320, height=240, end="1"))
        return Path(result["outputs"][0]["path"])

    def decode(path):
        result = subprocess.run(
            [str(encoder), "-v", "error", "-i", str(path), "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
            capture_output=True, timeout=30, check=True)
        assert len(result.stdout) == 320 * 240 * 3
        return result.stdout

    left, right = (decode(export(row["native_id"])) for row in named)
    difference = sum(abs(a - b) for a, b in zip(left, right)) / len(left)
    assert difference > 5, "The selected camera id must not render the other camera with the same label"


@pytest.mark.parametrize("native", ["native-audio"], indirect=True)
def test_native_audio_document_exports_exit_cleanly_repeatedly(native):
    import wave
    service, session, root = native
    state = mutate(service, session, 'layer.create', {'type': 'sound', 'name': 'Shutdown fixture'})
    sound = state['layer_index']
    asset = root/'silence.wav'
    with wave.open(str(asset), 'wb') as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(8000)
        output.writeframes(b'\0\0'*8000)
    mutate(service, session, 'audio.import', {'index': sound, 'frame': 1, 'path': str(asset)})
    for _ in range(200):
        state = service.inspect(session)
        if state['layers'][sound]['frames'][0]['duration_ms'] == 1000:
            break
        time.sleep(.05)
    assert state['layers'][sound]['frames'][0]['duration_ms'] == 1000
    source = root/'with-audio.pclx'
    mutate(service, session, 'document.save', {'path': str(source)})
    saved = source.read_bytes()
    environment = os.environ.copy()
    environment.update(STANLEE_AUTOMATION='0', QT_QPA_PLATFORM='offscreen', QT_STYLE_OVERRIDE='Fusion')
    environment.pop('STANLEE_DISCOVERY_DIR', None)
    environment.pop('STANLEE_WORKSPACES', None)
    for index in range(5):
        environment['STANLEE_SETTINGS_DIR'] = str(root/f'export-settings-{index}')
        result = subprocess.run([os.environ['STANLEE_TEST_APP'], str(source), '--export', str(root/f'audio-{index}.png'),
                                 '--width', '64', '--height', '64', '--end', '1'],
                                env=environment, capture_output=True, timeout=30)
        assert result.returncode == 0, (result.returncode, result.stdout, result.stderr)
        assert (root/f'audio-{index}0001.png').read_bytes().startswith(b'\x89PNG\r\n\x1a\n')
    assert source.read_bytes() == saved
