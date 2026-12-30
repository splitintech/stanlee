# stanlee functional readiness audit

30 December 2026 · Reviewed `main` at [7378ba4460](https://github.com/splitintech/stanlee/commit/7378ba44604123faa2a530ee0937220ab07924e5).

**MCP, protocol and transport work in fixtures. The native editor extension is experimental and incomplete.**

Python supplies the agent-facing MCP and transport contracts. Native operations require a compatible automation-enabled Pencil2D build, an authorised local workspace and a running editor.

## User workflows and backend coverage

| Workflow | Evidence at this revision | Remaining boundary |
| --- | --- | --- |
| Connect an agent | The MCP, contract and transport suites passed. Existing packaging records describe testing a wheel against an extracted native app. | Connect a supported agent client to the pinned packaged editor on a clean system and verify its observed changes. |
| Edit an animation | The native operation registry covers concrete drawing, layer and timeline actions. The project's status inventory makes clear that many upstream editor operations remain unmapped or partially reviewed. | Run a representative multi-step reference edit and compare the saved, reopened document and export on each supported OS. |
| Install and recover | The project provides package, recovery and release tooling. Earlier job receipts document specific SDK scenarios. | Close signing, clean install/upgrade, crash recovery and human-client acceptance for the exact release. |

## Verification record

| Check | Entry point | Observed result |
| --- | --- | --- |
| protocol | `python -m pytest -q tests/test_mcp.py tests/test_contracts.py tests/test_transport.py` | Passed · 19 passed |

GitHub returned no check rollup for this commit. Local results above describe only the listed checks.

## Distribution and hosted evidence

GitHub listed no published release for this repository at the time of review. The source revision is identified above.

| Exact package checked | Registry response |
| --- | --- |
| [stanlee-mcp@0.1.0.dev0](https://pypi.org/pypi/stanlee-mcp/0.1.0.dev0/json) | HTTP 404 · version unavailable from the public registry |

The [public engineering page](https://www.splitin.net/engineering/open-internal-tools/stanlee) returned HTTP 200 with Vercel’s `react-request-ssr` response header and a heading in the original HTML. This checks the product page. The workflow results above describe the executable itself.

## Acceptance still open

Publish reviewed operation coverage and qualify a signed native application and matching MCP wheel together before declaring broad editor support.

## Reviewed source

- [docs/STATUS.md](https://github.com/splitintech/stanlee/blob/7378ba44604123faa2a530ee0937220ab07924e5/docs/STATUS.md)
- [docs/EDITING.md](https://github.com/splitintech/stanlee/blob/7378ba44604123faa2a530ee0937220ab07924e5/docs/EDITING.md)
- [docs/PACKAGING.md](https://github.com/splitintech/stanlee/blob/7378ba44604123faa2a530ee0937220ab07924e5/docs/PACKAGING.md)
- [build-manifest.json](https://github.com/splitintech/stanlee/blob/7378ba44604123faa2a530ee0937220ab07924e5/build-manifest.json)
- [tests/test_mcp.py](https://github.com/splitintech/stanlee/blob/7378ba44604123faa2a530ee0937220ab07924e5/tests/test_mcp.py)
- [tests/test_transport.py](https://github.com/splitintech/stanlee/blob/7378ba44604123faa2a530ee0937220ab07924e5/tests/test_transport.py)
