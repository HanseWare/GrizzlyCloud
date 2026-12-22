# Roadmap

The public preview is for evaluation. Each item below maps to one **Build** entry in the [acceptance queue](acceptance.md). Hardware verification and decisions about deliberate differences remain separate. The order reflects dependencies, with no scheduled release dates.

## 01 · Speaker playback and setup

Establish repeatable playback, routing, assignment and configuration on isolated speakers.

- **[Complete upstream routing and cache recovery (#1)](https://github.com/HanseWare/GrizzlyCloud/issues/1)** — Check V3 chapter names and per-speaker content selection against authorized fixtures.
- **[Verify tag policies and playback attribution (#4)](https://github.com/HanseWare/GrizzlyCloud/issues/4)** — Exercise Flex and next-tag assignment across two speakers, including removal and reassignment.
- **[Complete setup, access controls and configuration precedence (#5)](https://github.com/HanseWare/GrizzlyCloud/issues/5)** — Test a fresh deployment with and without login, one-time certificate adoption, account changes and an authenticated restart.

[View milestone](https://github.com/HanseWare/GrizzlyCloud/milestone/1)

## 02 · Library and migration

Preserve collections and media across import, compilation, backup and recovery.

- **[Preserve catalog metadata across import and export (#2)](https://github.com/HanseWare/GrizzlyCloud/issues/2)** — Round-trip model identity, artwork references and unknown fields in both catalog formats.
- **[Finish library workflows and verify audio output (#3)](https://github.com/HanseWare/GrizzlyCloud/issues/3)** — Reconcile nested folders and ordered chapters after playlist import and export, including missing sources.
- **[Reconcile migration and verify recoverable backups (#8)](https://github.com/HanseWare/GrizzlyCloud/issues/8)** — Compare source and destination inventories for sidecars, profiles, settings, jobs, history and media.

[View milestone](https://github.com/HanseWare/GrizzlyCloud/milestone/2)

## 03 · Integrations and hardware

Validate external services, extensions and remaining hardware-specific workflows.

- **[Verify Home Assistant, broker and webhook lifecycle (#6)](https://github.com/HanseWare/GrizzlyCloud/issues/6)** — Exercise discovery, reconfiguration, removal and retained state against Home Assistant and a disposable authenticated broker.
- **[Close setup and extension gaps by hardware family (#7)](https://github.com/HanseWare/GrizzlyCloud/issues/7)** — Document the boundary between server setup, speaker enrollment and device provisioning for each hardware family.

[View milestone](https://github.com/HanseWare/GrizzlyCloud/milestone/3)

## Release gates

Test a clean Compose install, upgrades and recovery. Confirm behavior on each claimed device family. Review third-party redistribution terms, source availability and both CPU platforms before publishing container images. Keep private operational data out of issues and release artifacts.
