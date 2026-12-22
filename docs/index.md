# Your library, on your network

GrizzlyCloud serves audio from a local library, links recordings to NFC figures and shows what each connected speaker is doing. Start with a browser and a recording you own. Add the speaker once the library works.

[Start with Docker](getting-started.md){ .md-button .md-button--primary }
[Check compatibility](acceptance.md){ .md-button }

![The dashboard with generated audio examples, speaker setup and live events](dashboard.png)

## Choose a task

<div class="grid cards" markdown>

- **Listen to a recording**

    ---

    Upload a file, check its conversion and play the result. Combine tracks into chapters for a longer story.

    [Open the media guide](media.md) · [Build a playlist](playlists.md)

- **Set up a speaker**

    ---

    Keep a compatible TeddyCloud server identity or create one for a new installation. Review the settings your speaker receives.

    [Set up certificates](certificates.md) · [Review settings](settings.md)

- **Move a collection**

    ---

    Preview conflicts before merging a ZIP archive. Rehearse a restore on a separate volume first.

    [Plan a migration](operations.md#backups-and-migration) · [Make a snapshot](snapshot.md)

- **Follow playback**

    ---

    Read the event log, monitor a speaker or publish updates to a broker on your network.

    [Read the logs](logging.md) · [Connect Home Assistant](mqtt.md)

</div>

## Preview scope

The initial target is the CC3200. The Docker default starts a web library on loopback with login disabled. Device access and upstream routing require separate configuration. Keep a working installation available until you have tested your speakers, media and recovery procedure.

See the [roadmap](roadmap.md) for missing features and the [verification guide](verification.md) for repeatable checks. Please keep keys, certificates, logs with identifying information, tag IDs, images and audio out of public reports.
