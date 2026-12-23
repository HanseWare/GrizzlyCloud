# Administration and media workflows

## Assign and verify media

1. Open Library. Import a local title or create a folder, move the title and check the folder path after reloading. The library stores a logical tree. Files on the host are content addressed. A library ZIP carries the folder relationships and tag flags when present. Review the preview before importing into an existing library.
2. Open Tags and assign a title to an existing tag. **Flex** makes the selected tag reusable and requests a refresh while a local title is available. Disabling Flex preserves the current assignment. The next-tag action waits up to ten minutes for one newly observed tag. An existing tag or manual creation in the UI does not consume it. Cancel an unused action. The tag editor and Flex controls warn before replacing a title with another that has the same audio ID. GrizzlyCloud then queues a new download for every known speaker. The previous title may play until the next sync.
3. Edit the tag policy. Live requests a new download even for the current audio ID. No-cloud suppresses tag-specific upstream operations and the inventory entry. It does not redact arbitrary setup or log payloads. The claim flag is local metadata and grants no remote rights.
4. Open Content to inspect shared listening marks. If enabled, the server pairs a playback start and a matching audio ID reported within 30 seconds in either order for the same speaker, tag and local assignment. An audio ID shared by multiple library files requires a manual mark. Downloading alone never marks a title. The shared mark indicates a playback start. Private player position and completion are independent.
5. Copy a validated upstream cache entry into the library manually or enable automatic cache copies in Settings. Copying leaves the cache and tag assignment intact. This may create a second physical copy. Review rights and disk space before enabling it.

See [playlists](playlists.md), [encoder](encoding.md), [sound packs](soundpacks.md), [integrity checks](validation.md), [figure catalog automation](catalog-automation.md) and [box models](box-models.md).

## Operate a local server

- Review [web protection](admin-access.md), [optional admin HTTPS](admin-https.md) and [certificates](certificates.md) separately. Public certificate staging does not activate trust.
- A signed-in administrator can renew a session. Restart requires the managed server, password confirmation and an idle instance. A restart reloads the application in the current process. It cannot change launch arguments, restart the host or call an orchestrator.
- [Notifications](notifications.md) use the configured retention window. [Decoded logs](logging.md) have separate controls. [MQTT](mqtt.md) and [standalone plugins](plugins.md) are optional.
- Review [CC3200 forwarding](cloud.md), [pinned V1 images](firmware.md) and the [experimental V3 API](v3.md) before enabling anything. No external service or hardware is required to use the local library.
- Compare unimplemented actions with the [UI and settings inventory](ui-crosswalk.md), [API inventory](parity.md) and [acceptance queue](acceptance.md).

## Recovery and hardware variants

Use [offline recovery](snapshot.md) for a stopped service. Protect the private directory containing temporary plaintext. The encrypted archive does not replace a separate backup of operator files and credentials. Use the [portable ZIP](operations.md#backups-and-migration) for merges.

The [version checks](version-checks.md) and hardware guide can help identify the available software. Review the [separate V3 listener](v3.md#dedicated-v3-https-endpoint) and [settings bridge](box-mqtt.md) for experimental hardware. Neither starts in the default configuration.

The figure gallery under Statistics shows a shuffled selection of local figures. Open an entry to review the tag and play assigned media. The gallery does not fetch remote pictures.
