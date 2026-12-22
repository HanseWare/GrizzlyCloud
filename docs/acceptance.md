# Definition of done for the TeddyCloud replacement

**Public preview.** Implementation and hardware validation are in progress. See the [roadmap](roadmap.md) for milestones and issues.

## What counts as complete

The baseline is TeddyCloud at commit `7053f3fbdbbd83c00895d58ba7dbafe6f427a1bd`, including its web application, settings at all levels, per-device overrides, and actual user workflows. The [route and settings inventory](ui-crosswalk.md) and [API inventory](parity.md) are starting points. Inventory screen actions, contextual menus, background behavior, alternate states and integrations as well. A missing workflow discovered later is a new gap. The matching web revision is `00e5d233e7864853a1bcbfc1e759eb24595eb3dd`.

1. For each task record a reference action, starting conditions, expected observable outcome, GrizzlyCloud entry point and evidence. Include defaults, units, validation, permissions, per-device precedence, reset and restart. A visible control alone is insufficient.
2. Exercise the real UI, API, durable storage and relevant protocol path together. Verify successful and failed actions, including recovery without silent data loss. Confirm German and English, dark and light, mobile and desktop, keyboard access and status feedback. Document alternate entry points for workflows whose layout differs.
3. Attach repeatable synthetic regressions and record the actual command, build, result and scope. Check integrations with the real dependency and relevant device generation where required. Keep private captures, credentials and identities outside the project. Test doubles count only for the behavior they simulate.
4. Test migration from a representative private copy. Reconcile title, folder, tag, image, model, playlist, profile, setting and history counts and discrepancies. Exercise backup and restore on an empty instance and merge conflicts on a populated one. Rehearse rollback and verify the original service. Use an isolated test environment.
5. The release gate stays open while a workflow is missing, partial, unverified or different without an explicit decision. Record approved deviations with owner, scope, date and reason. A waiver changes the agreed scope and must remain visible in any parity claim. Approved exclusions are listed [below](#approved-deviations). Nothing else is excluded. Secrets and private keys must stay outside distributions.
6. Verify clean install, upgrade, offline operation, logs, recovery, supported container platforms and the published configuration instructions. Publication has additional gates for rights, dependencies, project naming and release approval.

## Current acceptance queue

**Build** means that implementation work remains, including any associated tests. **Verify** means that the named narrow scenario has a candidate implementation and needs real-world evidence. **Decision** marks differences to resolve before claiming equivalence. Items sharing the same page can have different states.

| State | Scenario | Evidence or next acceptance check |
| --- | --- | --- |
| Verify | CC3200 playback with an alternate ISO15693 tag | Compare an imported TAF and a fresh encode, confirm full transfers and audible playback, then interrupt a download and verify resume. See the [verification guide](verification.md). |
| Verify | New installation with its own CA | Both the first-run browser action and `--create-certificates` support creation. See `tests/test_first_run.py` and `frontend/e2e/zz-ca.spec.ts` for non-replacement and public DER export. Copy `ca.der` to a CC3200 with custom firmware, then boot it and download audio through GrizzlyCloud alone. |
| Verify | CC3200 profile delivery | Change each of the seven values on a test profile, inspect the next reply and saved receipt, verify observable behavior on the device, restore previous values. Unknown fields require independent characterization. A receipt proves server output only. |
| Verify | CC3200 offline and multi-box isolation | Test cold boot, radio silence from the external network, replacement of a cached title, interrupted download and resume, two simultaneous speakers, separate settings and correct attribution of RTNL events. |
| Verify | Original cloud for implemented CC3200 routes | [Loopback coverage](cloud.md#verification-and-references) spans eight route families. Verify authorized real upstream requests, selection, caching, outage recovery and disabled policies. Account and firmware actions require controlled fixtures and authorization. |
| Build | Cloud and cache behavior beyond those routes | [V3 application routes](v3.md), V1 pinned OTA, per-tag policies and cache promotion have isolated checks. Verify opaque chapter naming, actual upstream credentials and failure behavior. The [TB2 bridge](box-mqtt.md) supplies six settings. Confirm the age labels, clock, enrollment and the handling of unspecified settings. |
| Build | Figure and hardware catalogs | Test public and custom hardware catalog exchange, scheduled cover preload, backup retention and model identity against a private copy. Resolve loss of unsupported model fields. |
| Build | Library, playlists, encoding, studio and system sounds | Exercise nested folder migration, TAP import/export with external sources, ordered compilation, PCM, encoder limits and sound packs. Continuous speaker streaming and printer output remain open. |
| Build | Tag and activity semantics | Verify per-tag cloud restrictions, live refresh, Flex, next-tag assignment, listening marks, retained notifications and statistics with real devices. Local claim flags cannot establish vendor ownership. |
| Build | Administration | Verify account lifecycle, access rules, signed-in restart, admin HTTPS, public certificate staging, decoded logs and settings precedence. Verify both startup certificate sets and separate HTTPS endpoints on target hardware. Resolve remaining open settings. |
| Build | Integrations | Exercise discovery and removal with real Home Assistant, actual broker authentication, QoS, retention, retries and webhook recipients. The optional Mosquitto sidecar is a separate service. |
| Build | Extensibility, help and hardware setup | Exercise authorized ZIPs with the isolated plugin manager, evaluate API-dependent plugins, support and community workflows. Browser setup supports creating and adopting a server identity, speaker enrollment and listener control. Five flash workflows remain open. |
| Build | Migration and backups | Verify full private inventory and address unsupported sidecars, reference settings, jobs, profiles, credentials handling and history. The [encrypted offline snapshot](snapshot.md) includes selected operating data. Portable library ZIP excludes operational state. |
| Verify | TB2 transport and profile | Isolated HTTPS enrollment and broker exchange passed with synthetic clients. Verify age labels, light ring, volume limits and direction on a real TB2. Confirm chapter playback and application of settings independently. |
| Decision | Reference-specific behavior | Determine requirements for existing API clients, third-party plugin compatibility, reference project community pages and raw RTNL logging (`rtnl.logRaw`, `rtnl.logRawFile`). Other sensitive diagnostic options are [decided](#approved-deviations). Keep each difference open until resolved. |

## Approved deviations

| Scope | Reason |
| --- | --- |
| Excluded features include TLS key logging (`core.sslkeylogfile`), packet capture (`pcap.enabled`, `pcap.filename`), tag credential logging (`log.logFullAuth`, `cloud.dumpRuidAuthContentJson`) and alternative client identities (`core.client_cert_fake.file.ca`, `.crt`, `.key`) | These diagnostics risk exposing secrets or confusing device identity. |

These are deliberate differences. Mention them in any parity claim.

**Release policy.** Distributions exclude vendor sounds, firmware and third-party images without a clear license.

## How to read the inventory

Run `python -m lab.parity` from the project root for the current counts. Add `--gaps` to list incomplete or differing entries by name. The tool checks the internal consistency of the recorded baseline. It cannot discover new source routes or certify the behavior of an implementation. The 49 UI declarations include aliases and plugin slots. The 66 literal API paths include groups with multiple methods. The 137 option identifiers include startup-only and fixed behavior. These sets overlap and must never be added into a percentage.

A related UI setting, local workflow, or protocol test alone does not close an acceptance item. The original source and running reference take precedence if an inventory entry is wrong.
