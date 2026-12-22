# Verification guide

## From a clean checkout

Build the [Docker quickstart](getting-started.md) using an empty project volume. Check that the dashboard, library, local OpenAPI explorer and authentication status respond, that no credentials are required, and that only loopback administration is published. Upload a short recording you own, wait for the job, listen and restart. Confirm the same media and assignment appear.

For a development checkout install Python 3.13, uv, Node 24 and npm. Run from the repository root.

```sh
uv sync --frozen
uv run --frozen ruff check backend tests lab
uv run --frozen ruff format --check backend tests lab
uv run --frozen mypy backend tests lab
uv run --frozen python -m lab.parity --gaps
uv run --frozen pytest -q -rs
npm --prefix frontend ci
npm --prefix frontend test
npm --prefix frontend run build
cd frontend
npx playwright install chromium
npm run e2e
```

Read skipped test reasons. Optional broker tests need isolated, disposable services. The browser suite uses temporary libraries and separate administration ports. Keep device files and personal data out of test fixtures, screenshots, traces and reports.

## What to check

| Scenario | Expected result |
| --- | --- |
| First boot | Empty library with no default password. No device port starts without configuration. |
| Identity import | A matching public CA, server certificate and server key can be adopted once. An inconsistent set fails. A repeat import preserves the existing files. |
| UID handling | Both high-bit patterns survive RTNL parsing, byte reversal, JSON and database lookup. Directory siblings remain distinct. |
| Playback | A download alone leaves the shared mark unchanged. A start and unique matching audio ID can create a mark for the same assignment when the option is enabled. |
| Archive merge | The preview lists skipped records and conflicts. The merge preserves existing data. Verify recovery from interrupted imports on a separate library. |
| Integrations | Exercise retained discovery, removal and reconnection against an isolated broker. Verify webhook failure and retry behavior. |
| Admin access | Verify the signed-out state, current-password checks for protected actions and rejection of incorrect origins. |

## Physical playback

Use a separate test network and a speaker that is already provisioned for it. Prepare a known TAF and a short, recognizably different local recording. For each recording, compare the selected title, full response length, reported audio ID, playback event and what can be heard. Repeat after interruption and with a second tag. Check the [hardware procedure](hardware-lab.md) and [speaker profile](protocol.md#speaker-configuration-and-delivery).

A successful HTTP response only establishes transfer. Verify sound, skip direction, volume limits and LED behavior on hardware. Record the version, hardware family, relevant options, expected result and observed result. Remove identifying information before filing an issue.

## Documentation

```sh
uvx --from mkdocs-material==9.8.3 mkdocs build --strict
```

The documentation site is built from this directory on changes to the main branch. Only the generated site is deployed to GitHub Pages. The registry workflow is a separate manual release step.
