# stanlee implementation and acceptance plan

30 December 2026 · Proposed work · [Functional readiness audit](https://github.com/splitintech/stanlee/blob/a3dee622cbfb81557b55f44a82a048a6c8c71fb9/docs/audits/2026-12-30-functional-readiness.md) · [Planning baseline](https://github.com/splitintech/stanlee/commit/a3dee622cbfb81557b55f44a82a048a6c8c71fb9).

**Starting point.** MCP, protocol and transport work in fixtures. The native editor extension is experimental and incomplete.

**Accountable roles.** Python MCP and native bridge maintainers share the version pin. A client/platform tester and release owner qualify packages and signing.

**Prepare before starting.** Obtain the matching Pencil2D automation revision, authorised temporary workspaces, and real Codex, Cursor and Claude Desktop clients on the platforms the release intends to support.

## Remaining audit items

| Audited workflow | Open work recorded in the audit | Steps |
| --- | --- | --- |
| Connect an agent | Connect a supported agent client to the pinned packaged editor on a clean system and verify its observed changes. | 1, 2, 4, 5 |
| Edit an animation | Run a representative multi-step reference edit and compare the saved, reopened document and export on each supported OS. | 1, 2, 3, 4 |
| Install and recover | Close signing, clean install/upgrade, crash recovery and human-client acceptance for the exact release. | 3, 4, 5 |

The public version queries returned [stanlee-mcp@0.1.0.dev0](https://pypi.org/pypi/stanlee-mcp/0.1.0.dev0/json) (HTTP 404). The release steps below use those results as the starting point.

## Implementation sequence

### 1. Reconcile the native operation inventory

Regenerate the inventory at the pinned upstream editor revision. Classify each remaining menu/control by implementation, partial support or deferral with rationale. Group missing selections/clipboard, vector transfers, timeline edits, preferences and dialogs by editor workflow.

**Acceptance.** Every advertised operation links to an explicit semantic mapping and a native test. The status page distinguishes unsupported operations and unreconciled upstream changes.

### 2. Implement a usable editor slice at a time

Implement each missing item in the native command registry and its Python contract, including preconditions, undo history, errors and deterministic readback. Start with an end-to-end edit involving drawing, layers, a timeline change and save/reopen before broadening controls.

**Acceptance.** For each slice a supported client can perform the edit, inspect actual native state and undo it. Interrupted operations preserve a consistent document.

### 3. Qualify persistence, export and recovery

Exercise representative old-format and current documents, interleaved human and automated edits, clipboard/vector transfers, file publication and independent original test audio where relevant to export. Compare container, frame order, timing and content and exercise crash points listed in the recovery guide.

**Acceptance.** Reopened documents preserve the intended result, exports match the fixture contract, and crashes either leave the original recoverable or a clearly identifiable completed output.

### 4. Qualify actual client combinations

Install the candidate MCP wheel outside the checkout, connect it to the extracted native build and run the full reference workflow in Codex, Cursor and Claude Desktop on the declared operating systems. Inspect the edited/reopened result in the GUI.

**Acceptance.** Each advertised client/OS combination has an installed-client receipt and observed native result. A missing client stays an explicit gap.

### 5. Package and release the matched pair

Verify platform encoder/toolchain pins, dependency notices and corresponding source, clean-machine install, upgrade, downgrade and uninstall. Exercise platform signing/notarization on the actual archives and run the stable or nightly gate appropriate to the candidate. Decide whether to publish the audited Python version or retain a documented source channel.

**Acceptance.** A fresh machine installs the supported wheel and editor from the advertised locations. The manifest links exact native/controller revisions, archive checksums, signed artifacts and the qualification matrix.

## Verification

- Verify the Python transport and contracts. `python -m pytest -q tests/test_mcp.py tests/test_contracts.py tests/test_transport.py`.
- Run the native/export coverage with the configured pinned editor and tools. `python -m pytest -q tests/test_native.py tests/test_export.py`.
- Exercise package and release policy. `python -m pytest -q tests/test_release.py`.

## Recovery and handoff

Keep the last known-compatible editor, wheel and schema manifest together. Disable an affected operation on version mismatch and preserve the last intact document or recovery file before restarting the client.

## Source and test references

- [docs/STATUS.md](https://github.com/splitintech/stanlee/blob/a3dee622cbfb81557b55f44a82a048a6c8c71fb9/docs/STATUS.md)
- [docs/EDITING.md](https://github.com/splitintech/stanlee/blob/a3dee622cbfb81557b55f44a82a048a6c8c71fb9/docs/EDITING.md)
- [docs/PACKAGING.md](https://github.com/splitintech/stanlee/blob/a3dee622cbfb81557b55f44a82a048a6c8c71fb9/docs/PACKAGING.md)
- [build-manifest.json](https://github.com/splitintech/stanlee/blob/a3dee622cbfb81557b55f44a82a048a6c8c71fb9/build-manifest.json)
- [tests/test_mcp.py](https://github.com/splitintech/stanlee/blob/a3dee622cbfb81557b55f44a82a048a6c8c71fb9/tests/test_mcp.py)
- [tests/test_transport.py](https://github.com/splitintech/stanlee/blob/a3dee622cbfb81557b55f44a82a048a6c8c71fb9/tests/test_transport.py)
