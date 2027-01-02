# stanlee implementation and acceptance plan

30 December 2026 · Implementation updated 1 January 2027 · [Functional readiness audit](https://github.com/splitintech/stanlee/blob/a3dee622cbfb81557b55f44a82a048a6c8c71fb9/docs/audits/2026-12-30-functional-readiness.md) · [Planning baseline](https://github.com/splitintech/stanlee/commit/a3dee622cbfb81557b55f44a82a048a6c8c71fb9).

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

## Implementation evidence on 1 January 2027

| Step | Implemented and exercised | Remaining qualification |
| --- | --- | --- |
| 1. Inventory | Regenerated the upstream inventory at `408563a37068daf7f1b4c6a9291daef039be8cb5`. The fingerprint check found zero additions, removals or changes. All 124 main-window actions have a reviewed result, with 53 implemented, 57 partial and 14 deferred. Each of the 89 advertised native commands has a [wire contract](../../contracts/operations.json) and a [native test reference](../../contracts/native-test-coverage.json). | The wider inventory has 2,021 pending internal APIs and controls. The reconciliation covers the pinned upstream revision. |
| 2. Editor slice | `vector.transfer` copies curves and complete fills between exact visible vector keys, optionally translating the geometry. Cutting removes the originals in the same native history entry and rejects partial affected fills. Verify geometry, style, source and destination, rollback and save/reopen through the [native regression](../../tests/test_native.py). Native Pencil `74021686345916a69ef9c983e614e0eec98455d8` carries the change in [Pencil PR #7](https://github.com/splitintech/pencil/pull/7), stacked on [PR #6](https://github.com/splitintech/pencil/pull/6). | System clipboard, cross-document palette handling, unrestricted selections and the remaining preferences and dialogs are tracked in the [status inventory](../STATUS.md). |
| 3. Persistence, export and recovery | Installed SDK qualification includes bitmap strokes, camera and timeline keys, native vector transfer, a saved and reopened document, ordered RGB frames and independent original test audio. The native and Python crash fixtures exercise editor archive publication and multi-directory output recovery. | Full historical-format, physical GUI input interleaving, power-loss, and platform-specific crash acceptance remain open. |
| 4. Client matrix | The installed-wheel acceptance uses standard MCP over stdio and exercises the actual editor. Real-client results are recorded separately below. | Qualify the full reference workflow in Codex, Cursor and Claude Desktop on each supported OS. |
| 5. Matched package | Editor archives bind the exact controller and native Git revisions, Qt version, architecture, contained source and notices, and wheel filename and SHA-256. Packaging requires identical native and wheel registries. Installed qualification requires the pip receipt for that exact wheel. Mac universal merging and the experimental publication gate enforce the same wheel hash across all targets. The native workflow runs once per pull request and on pushes to main. | Signed archive qualification, clean-machine Windows/Linux and macOS Intel, encoder reproducibility, distribution installation and production publication remain release gates. The project retains the source channel for the experimental `0.1.0.dev0` version. |

### Local macOS testing

The native checkout at `74021686345916a69ef9c983e614e0eec98455d8` built with
Qt 6.12.0 on macOS 27.2.1 arm64. The C++ suite passed 83 cases and 1,240
assertions. Regeneration against the pinned upstream checkout found zero
fingerprint changes. The source wheel from controller
`7af801b9cc173c639eb39bb0464e7a993e329b01` was installed in a virtual
environment outside the source tree. Its SHA-256 is
`3525eb649e5ca3551f6a8c6215e95a40f8e1b2fdea158ab0dbee8b05505d2f3e`.

- The original audio source-independence and repeated export tests both passed
  with the native Cocoa editor and Qt's Darwin multimedia backend. The same
  backend reported zero duration when the editor ran under Qt offscreen.
  macOS package acceptance therefore opens the Cocoa editor for the audio
  reference. The bundled offscreen plugin supports startup probes and
  headless graphics rendering.
- Codex CLI `0.180.0-alpha.5.1` connected to the installed wheel over standard
  MCP. In a disposable native workspace, it applied and undid a bitmap
  stroke and timeline transaction, copied a vector curve to an exact key,
  undid and redid the transfer, and saved and reopened the PCLX. Independent
  readback verified 24 FPS, keys 1 and 3, and an 800 × 600 preview. The Cocoa
  window capture showed the drawing and the two keys. The saved drawing
  SHA-256 is `031750060e9e08b6580856c3e3155ff4f319e161575ae877c86deb002cc47122`.
  The same workflow passed again using the extracted experimental ARM64
  editor archive. Its SHA-256 is
  `d5c8a777ab369e824a1ab3913c19d1e98d444f72c92f233456a8cc66fe1f0f09`.
  The reopened archive-run drawing was
  `0d71c64ed85b96e122e47edb0b797455650110da8b8040cb48e5bf7e76e2ec8e`.
  The native preview and visually inspected GUI capture matched the build-output
  run byte for byte.
- The extracted editor paired with the last verified ordinary Pencil2D archive
  passed bridge reconnection, workspace rejection, checkpoint recovery after
  process death, Unicode naming, legacy PCL loading with companion data, and
  ordered 96 × 64 PNG exports. In a disposable directory, the preceding and
  current archive installs produced the same three frame hashes through
  upgrade, downgrade and reinstall. Removing the app preserved the PCLX.
- The full installed SDK fixture on the built editor passed with local FFmpeg
  9.0.1. It rendered a 320 × 240 four-frame MP4 at 24 FPS and validated AVI,
  WebM, GIF and APNG. The ordered MP4 frame errors against native PNGs were
  0.105, 0.145, 0.143 and 0.171 mean absolute RGB levels. The decoded audio
  retained the original 440 Hz fixture tone across 1,206 post-trim samples.
  The relocated editor archive above carries Qt, source and notices and
  exercises native drawing and PNG export. It is the editor-only checkpoint.
- The full ARM64 archive also passed clean extraction and installed-wheel
  SDK acceptance with Qt 6.12.0 and the bundled, source-locked FFmpeg 9.0.2
  encoder. The archive uses native `7402168` and packaging controller
  `b0a7568`. It includes the native corresponding source, five pinned
  encoder and codec source archives, notices and a per-file manifest. The
  archive SHA-256 is
  `e1504fac35c40e76ae0491fdf158797b2e58c4de9a4a53e5bc6116242742a5c8`.
  Its installed wheel SHA-256 is
  `d196c6ccc84d25483d43a7f5de4df76241cccf0d9ca68b30aadc1c5a9284458c`.
  The bundled encoder reproduced the ordered PNG and MP4 frame comparison
  and 440 Hz audio result above. Ad-hoc bundle verification passed. The exact
  full archive also passed the installed paired-editor legacy document and
  checkpoint recovery workflow. Codex CLI completed the drawing, transfer,
  undo/redo, save and reopen on these exact archive bytes. The reopened PCLX
  SHA-256 is `a9c60061f9be8b88d385a6d6b95e5c007a345fd2ab661a806dfa9fa176be0d0b`.
  The full archive also passed the isolated archive upgrade/downgrade and
  reinstall workflow with matching frame hashes and artwork preservation after
  uninstall. The [normalized receipt](../evidence/2027-01-01-macos-arm64-readiness.json)
  records the matching experimental artifacts and checks.
- Cursor Agent returned an authentication requirement before it could draw.
  Claude Desktop was unavailable on the test machine. Windows, Linux and
  macOS Intel client acceptance remain open.

The broad Cocoa run recorded 245 passed, two skipped and two
`stale_revision` rejections before the camera and vector test mutations.
Both exact tests passed unchanged in a focused Cocoa rerun against the
relocated editor. The concurrent offscreen run recorded 243 passed, two
platform skips, two audio cases deselected for Cocoa and two native startup
timeouts. Both startup cases passed unchanged against the relocated editor.
These are separate runs. The combined contracts, export and release check
passed 42 tests. The final full suite against the exact extracted ARM64
archive passed 249 tests with two Windows-only skips and zero failures.

The two macOS native audio timing tests select Cocoa and the Darwin
multimedia backend in their fixtures, including when the parent environment
uses offscreen. The other fixtures keep their default platform. Production
package verification checks the executable and its Qt plugin deployment
after extraction. The experimental dry run rejected publication because only the
local ARM64 target has a receipt for these exact bytes. Trusted signing,
notarization and the remaining platform and client matrix require separate
qualification.

## Recovery and handoff

Keep the last known-compatible editor, wheel and schema manifest together. Disable an affected operation on version mismatch and preserve the last intact document or recovery file before restarting the client.

## Source and test references

- [docs/STATUS.md](https://github.com/splitintech/stanlee/blob/a3dee622cbfb81557b55f44a82a048a6c8c71fb9/docs/STATUS.md)
- [docs/EDITING.md](https://github.com/splitintech/stanlee/blob/a3dee622cbfb81557b55f44a82a048a6c8c71fb9/docs/EDITING.md)
- [docs/PACKAGING.md](https://github.com/splitintech/stanlee/blob/a3dee622cbfb81557b55f44a82a048a6c8c71fb9/docs/PACKAGING.md)
- [build-manifest.json](https://github.com/splitintech/stanlee/blob/a3dee622cbfb81557b55f44a82a048a6c8c71fb9/build-manifest.json)
- [tests/test_mcp.py](https://github.com/splitintech/stanlee/blob/a3dee622cbfb81557b55f44a82a048a6c8c71fb9/tests/test_mcp.py)
- [tests/test_transport.py](https://github.com/splitintech/stanlee/blob/a3dee622cbfb81557b55f44a82a048a6c8c71fb9/tests/test_transport.py)
