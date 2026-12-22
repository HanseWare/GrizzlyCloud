# Administration and UI crosswalk

The earlier [API comparison](parity.md) counts paths only. This review also checks [frontend routes](https://github.com/toniebox-reverse-engineering/teddycloud_web/blob/00e5d233e7864853a1bcbfc1e759eb24595eb3dd/src/App.tsx) at the pinned revision. There are 47 named paths. Root and fallback bring the table to 49 route declarations including aliases and plugin slots. No private settings values, device records or frontend implementation were copied.

**Local** means a working equivalent for the central task. **Partial** means a narrower workflow. **Open** has no corresponding page. Different navigation or a matching route does not establish feature parity.

| Reference | GrizzlyCloud | Status | Coverage and exclusions |
| --- | --- | --- | --- |
| `/` | `#/` | Local | Overview, speaker, activity and media. |
| `/home/stats` | `#/statistics` | Partial | Request and RTNL counters, library, activity, live, cloud and local claim flags. No vendor ownership verification. |
| `/home/features` | `#/guide` | Partial | Task-oriented entry points. No reference feature announcements. |
| `/home/toniemeeting` | `#/statistics?gallery=1` | Partial | Shuffled gallery of up to 500 locally linked figures. The source gallery uses the public catalog. |
| `/home/plugin/:pluginId` | `#/plugins` | Partial | ZIP inspection, installation, activation, shortcuts and isolated standalone pages. No general plugin bridge. |
| `/tonies` | `#/tags` | Partial | All tag entries, diagnostics, Flex and next-tag assignment, live, local claim and cloud policies. No vendor ownership or credential editor. |
| `/tonies/audioplayer` | `#/player` | Local | Dedicated playback, local files and library sources. Check accepted formats with real media. |
| `/audioplayer` | `#/player` | Local | Dedicated playback, local files and library sources. Check accepted formats with real media. |
| `/tonies/system-sounds` | `#/sounds` | Partial | Library assignments and bulk sound pack preview, export and removal. Operator supplies licensed sounds. |
| `/tonies/content` | `#/content` | Partial | Metadata, playback, TAF, cache copies, shared device marks and private progress. Managed content only. |
| `/tonies/library` | `#/media` | Partial | Folders, move, rename, delete, drag and drop, artwork, jobs and import. Managed paths only. |
| `/tonies/customimages` | `#/models` | Partial | Custom artwork through personal models or the label studio. No standalone image directory. |
| `/tonies/encoder` | `#/encoder` | Local | Job submission, conversion, TAF and browser audio tools. Encoding settings differ. |
| `/tonies/tap` | `#/playlists` | Partial | TAP import and export with source resolution, ordered tracks, chapters and local compilations. External paths and streams need migration checks. |
| `/tonies/teddystudio` | `#/studio` | Partial | Labels from the catalog and personal artwork with A4 layout and PDF export. Printer scaling and format equivalence need physical checks. |
| `/tonies/customeditor` | `#/models` | Partial | Personal model creation, editing, import, export and artwork. No lossless reference schema guarantee. |
| `/tonies/plugin/:pluginId` | `#/plugins` | Partial | ZIP inspection, installation, activation, shortcuts and isolated standalone pages. No general plugin bridge. |
| `/tonieboxes` | `#/devices` | Partial | Per-box settings, cloud controls, diagnostics, access and hardware catalog with custom artwork. Physical checks outstanding. |
| `/tonieboxes/boxsetup` | `#/setup` | Partial | Create or import a server identity, enroll a speaker, start or stop access and check connection status. Flashing remains open. |
| `/tonieboxes/boxsetup/identifyboxversion` | `#/guide?topic=hardware` | Partial | Identification and hardware-specific guidance with external references. No flashing. |
| `/tonieboxes/boxsetup/openboxguide` | `#/guide?topic=hardware` | Partial | Identification and hardware-specific guidance with external references. No flashing. |
| `/tonieboxes/boxsetup/boxversioninfo` | `#/guide?topic=hardware` | Partial | Identification and hardware-specific guidance with external references. No flashing. |
| `/tonieboxes/boxsetup/tb2/flashing` | — | Open | No firmware flashing or patching workflows. |
| `/tonieboxes/boxsetup/esp32/flashing` | — | Open | No firmware flashing or patching workflows. |
| `/tonieboxes/boxsetup/esp32/legacy` | — | Open | No firmware flashing or patching workflows. |
| `/tonieboxes/boxsetup/cc3200/flashing` | — | Open | No firmware flashing or patching workflows. |
| `/tonieboxes/boxsetup/cc3235/flashing` | — | Open | No firmware flashing or patching workflows. |
| `/tonieboxes/plugin/:pluginId` | `#/plugins` | Partial | ZIP inspection, installation, activation, shortcuts and isolated standalone pages. No general plugin bridge. |
| `/settings` | `#/settings` | Partial | Tiered, searchable global defaults with persistence, reset and operator facts. See option index below. |
| `/settings/guisettings` | `#/interface` | Partial | Import, export, reset and preview of browser preferences including language, theme, motion, list layout, model details and player confirmation. |
| `/settings/webauth` | `#/accounts` | Partial | Account administration, renewed sessions, access rules and reauthentication. First account and login activation require operator setup. |
| `/settings/certificates` | `#/certificates` | Partial | Pairing, expiry checks, public certificate import and export, inactive storage and enrollment. Protected setup can import the server key once and manage enrolled speakers. |
| `/settings/rtnl` | `#/rtnl` | Partial | Decoded log with filters, pause, JSON export, severity, color and optional rolling file. No raw capture. |
| `/settings/notifications` | `#/notifications` | Partial | Filter and page retained events with per-account read tracking. The history limit applies. |
| `/settings/plugin/:pluginId` | `#/plugins` | Partial | ZIP inspection, installation, activation, shortcuts and isolated standalone pages. No general plugin bridge. |
| `/community` | `#/guide?topic=community` | Partial | Community, contribution, attribution and external project resources. No mirrored upstream content. |
| `/community/tcplugins` | `#/plugins` | Partial | ZIP inspection, installation, activation, shortcuts and isolated standalone pages. No general plugin bridge. |
| `/community/tcplugins/:pluginId` | `#/plugins` | Partial | ZIP inspection, installation, activation, shortcuts and isolated standalone pages. No general plugin bridge. |
| `/community/plugin/:pluginId` | `#/plugins` | Partial | ZIP inspection, installation, activation, shortcuts and isolated standalone pages. No general plugin bridge. |
| `/community/faq` | `#/guide?topic=support` | Partial | Troubleshooting and a redacted support summary. |
| `/community/supportrequestguide` | `#/guide?topic=support` | Partial | Troubleshooting and a redacted support summary. |
| `/community/contribution` | `#/guide?topic=community` | Partial | Community, contribution, attribution and external project resources. No mirrored upstream content. |
| `/community/contribution/tonies-json` | `#/guide?topic=community` | Partial | Community, contribution, attribution and external project resources. No mirrored upstream content. |
| `/community/contribution/translations` | `#/guide?topic=community` | Partial | Community, contribution, attribution and external project resources. No mirrored upstream content. |
| `/community/contributors` | `#/guide?topic=community` | Partial | Community, contribution, attribution and external project resources. No mirrored upstream content. |
| `/community/attribution` | `#/guide?topic=community` | Partial | Community, contribution, attribution and external project resources. No mirrored upstream content. |
| `/community/changelog` | `#/guide?topic=community` | Partial | Community, contribution, attribution and external project resources. No mirrored upstream content. |
| `/plugin/:pluginId` | `#/plugins` | Partial | ZIP inspection, installation, activation, shortcuts and isolated standalone pages. No general plugin bridge. |
| `/*` | `#/` | Different | Unknown hashes redirect to the dashboard. |

Additional actions outside the route table include catalog refresh in `#/catalog`, browser language and theme in `#/interface`, recent notifications in `#/notifications` and passive upstream status in `#/statistics`. A signed-in administrator can restart a managed instance from expert settings after password confirmation. The service does not interrupt the host or call an orchestrator from an HTTP control. No vendor probe is sent. A reply is evidence of HTTP traffic and may include HTTP errors. The monitor separates attempts, header responses, local policy denials and failure events.

## Reference option index

This baseline lists 137 IDs from `GET /api/settings/getIndex`. Each ID appears once below. The ID is an interoperability reference, never a setting to send verbatim to GrizzlyCloud. **UI** identifies a related interactive control. **Operator** requires startup or private configuration. **Fixed** describes built-in behavior. **Excluded** describes intentionally unsupported handling of credentials or captures. **Partial** and **Open** include missing controls. Even related controls can differ in units, limits and scope. No count in this table is a parity percentage.

| Reference setting | Access | Location | Behavior |
| --- | --- | --- | --- |
| `log.level` | ui | `#/rtnl` | Decoded log, severity, color and rolling file |
| `log.color` | ui | `#/rtnl` | Decoded log, severity, color and rolling file |
| `log.logFullAuth` | excluded | — | Sensitive traffic logging |
| `core.server.http_port` | operator | `#/settings` | Admin port · --port |
| `core.server.https_web_port` | operator | `#/settings` | Admin HTTPS and public address · --https-port / --host-url |
| `core.server.https_api_port` | operator | `#/settings` | Device interface · --device-host / --device-port |
| `core.server.bind_ip` | operator | `#/settings` | Device interface · --device-host / --device-port |
| `core.host_url` | operator | `#/settings` | Admin HTTPS and public address · --https-port / --host-url |
| `core.certdir` | operator | `#/certificates` | Startup files, inspection and private route configuration |
| `core.contentdir` | operator | `#/content` | Shared --data directory with managed subdirectories |
| `core.librarydir` | operator | `#/content` | Shared --data directory with managed subdirectories |
| `core.datadir` | operator | `#/content` | Shared --data directory with managed subdirectories |
| `core.wwwdir` | operator | `#/settings` | Frontend directory · --web |
| `core.pluginsdir` | partial | `#/plugins` | Managed plugin ZIPs in local storage |
| `core.firmwaredir` | operator | `#/devices` | Private V1 images · ota_images, firmware-v1 |
| `core.cachedir` | operator | `#/content` | Shared --data directory with managed subdirectories |
| `core.sslkeylogfile` | excluded | — | Sensitive traffic logging |
| `core.server.http_client_timeout` | fixed | — | Transport limits |
| `core.file_upload_timeout_ms` | fixed | — | Transport limits |
| `core.server_cert.file.ca` | partial | `#/setup` | One-time server identity import or creation in speaker setup |
| `core.server_cert.file.ca_der` | partial | `#/setup` | One-time server identity import or creation in speaker setup |
| `core.server_cert.file.ca_key` | operator | `#/certificates` | Private CA in the data directory · --create-certificates |
| `core.server_cert.file.crt` | partial | `#/setup` | One-time server identity import or creation in speaker setup |
| `core.server_cert.file.key` | partial | `#/setup` | One-time server identity import or creation in speaker setup |
| `core.server_cert.data.ca` | partial | `#/setup` | One-time server identity import or creation in speaker setup |
| `core.server_cert_tb2.file.ca` | operator | `#/certificates` | Independent V3 certificate files and DER download · --tb2-ca |
| `core.server_cert_tb2.file.ca_der` | operator | `#/certificates` | Independent V3 certificate files and DER download · --tb2-ca |
| `core.server_cert_tb2.file.ca_key` | operator | `#/certificates` | Private V3 authority · --create-tb2-certificates |
| `core.server_cert_tb2.file.crt` | operator | `#/certificates` | Independent V3 certificate files and DER download · --tb2-ca |
| `core.server_cert_tb2.file.key` | operator | `#/certificates` | Independent V3 certificate files and DER download · --tb2-ca |
| `core.server_cert_tb2.data.ca` | operator | `#/certificates` | Independent V3 certificate files and DER download · --tb2-ca |
| `core.client_cert.file.ca` | operator | `#/certificates` | Startup files, inspection and private route configuration |
| `core.client_cert.file.crt` | operator | `#/certificates` | Startup files, inspection and private route configuration |
| `core.client_cert.file.key` | operator | `#/certificates` | Startup files, inspection and private route configuration |
| `core.client_cert_fake.file.ca` | excluded | — | No alternative client identities |
| `core.client_cert_fake.file.crt` | excluded | — | No alternative client identities |
| `core.client_cert_fake.file.key` | excluded | — | No alternative client identities |
| `core.allowOrigin` | fixed | — | Same-origin UI, restricted outbound requests |
| `core.boxCertAuth` | partial | `#/setup` | Enroll public speaker certificates or set trust at startup via --trust |
| `core.allowPrivateFetch` | fixed | — | Same-origin UI, restricted outbound requests |
| `core.allowNewBox` | partial | `#/setup` | Enroll public speaker certificates or set trust at startup via --trust |
| `core.flex_enabled` | ui | `#/tags` | Reusable Flex tag and assignment |
| `core.flex_uid` | ui | `#/tags` | Reusable Flex tag and assignment |
| `core.settings_level` | ui | `#/settings` | Basic, advanced, expert |
| `core.tonies_json_auto_update` | ui | `#/settings` | Catalog update interval, zero disables |
| `core.tonies_json_update_interval` | ui | `#/settings` | Catalog update interval, zero disables |
| `core.full_taf_validation` | ui | `#/backup` | TAF, playlist sources and chapter checks per scan |
| `core.tap_taf_validation` | ui | `#/backup` | TAF, playlist sources and chapter checks per scan |
| `core.track_pos_taf_validation` | ui | `#/backup` | TAF, playlist sources and chapter checks per scan |
| `security_mit.warnAccess` | ui | `#/accounts` | Access and warning policies |
| `security_mit.lockAccess` | ui | `#/accounts` | Access and warning policies |
| `security_mit.httpsOnly` | ui | `#/accounts` | Access and warning policies |
| `security_mit.onBlacklistDomain` | ui | `#/accounts` | Access and warning policies |
| `security_mit.onCrawler` | ui | `#/accounts` | Access and warning policies |
| `security_mit.onRobotsTxt` | ui | `#/accounts` | Access and warning policies |
| `cloud.enabled` | ui | `#/devices` | Per speaker within operator limits |
| `cloud.remote_hostname` | operator | `#/devices` | Private route TOML · origin / cache_seconds / stream_content |
| `cloud.remote_hostname_tb2` | operator | `#/devices` | One private origin per box profile |
| `cloud.remote_port` | operator | `#/devices` | Private route TOML · origin / cache_seconds / stream_content |
| `cloud.remote_port_tb2` | operator | `#/devices` | One private origin per box profile |
| `cloud.enableV1Claim` | ui | `#/devices` | Per speaker within operator limits |
| `cloud.enableV1CloudReset` | ui | `#/devices` | Per speaker within operator limits |
| `cloud.enableV1FreshnessCheck` | ui | `#/devices` | Per speaker within operator limits |
| `cloud.enableV3FreshnessCheck` | partial | `#/devices` | V3 forwarding by profile, pending hardware validation |
| `cloud.enableV1Log` | ui | `#/devices` | Per speaker within operator limits |
| `cloud.enableV1Time` | ui | `#/devices` | Per speaker within operator limits |
| `cloud.enableV1Ota` | ui | `#/devices` | Per speaker within operator limits |
| `cloud.enableV3Ota` | partial | `#/devices` | V3 forwarding by profile, pending hardware validation |
| `cloud.enableV2Content` | ui | `#/devices` | Per speaker within operator limits |
| `cloud.enableV3SetupStatus` | partial | `#/devices` | V3 forwarding by profile, pending hardware validation |
| `cloud.enableV3ContentMeta` | partial | `#/devices` | V3 forwarding by profile, pending hardware validation |
| `cloud.enableV3Chapter` | partial | `#/devices` | V3 forwarding by profile, pending hardware validation |
| `cloud.cacheOta` | operator | `#/devices` | Private V1 images · ota_images, firmware-v1 |
| `cloud.localOta` | operator | `#/devices` | Private V1 images · ota_images, firmware-v1 |
| `cloud.cacheContent` | operator | `#/devices` | Private route TOML · origin / cache_seconds / stream_content |
| `cloud.cacheToLibrary` | ui | `#/settings` | Copy validated downloads to library |
| `cloud.markCustomTagByPass` | partial | `#/devices` | Restricted forwarding with UID and authorization checks |
| `cloud.markCustomTagByUid` | partial | `#/devices` | Restricted forwarding with UID and authorization checks |
| `cloud.prioCustomContent` | fixed | `#/devices` | Local assignments win. A different audio ID requests a refresh. |
| `cloud.updateOnLowerAudioId` | fixed | `#/devices` | Local assignments win. A different audio ID requests a refresh. |
| `cloud.dumpRuidAuthContentJson` | excluded | — | Sensitive traffic logging |
| `cloud.autoMarkListenedOnSync` | partial | `#/settings` | Optional mark after playback starts with a matching unique audio ID |
| `encode.bitrate` | ui | `#/encoder` | Encoder defaults and limits |
| `encode.ffmpeg_stream_buffer_ms` | ui | `#/encoder` | Encoder defaults and limits |
| `encode.ffmpeg_stream_restart` | partial | `#/encoder` | Bounded radio reconnection, no new file on speaker resume |
| `encode.ffmpeg_sweep_startup_buffer` | ui | `#/encoder` | Discard initial stream buffer and set delay |
| `encode.ffmpeg_sweep_delay_ms` | ui | `#/encoder` | Discard initial stream buffer and set delay |
| `encode.stream_max_size` | ui | `#/encoder` | Encoder defaults and limits |
| `encode.use_frontend` | partial | `#/encoder` | Browser audio preparation, server-side TAF encoding |
| `frontend.split_model_content` | ui | `#/interface` | Display preferences and player confirmation |
| `frontend.ignore_web_version_mismatch` | ui | `#/interface` | Local UI and API version warning |
| `frontend.confirm_audioplayer_close` | ui | `#/interface` | Display preferences and player confirmation |
| `frontend.check_cc3200_cfw` | partial | `#/interface` | Review existing firmware information in the hardware guide |
| `frontend.web_auth_enabled` | operator | `#/accounts` | First administrator and --accounts at startup |
| `toniebox.api_access` | ui | `#/devices` | Per-speaker API access |
| `toniebox.certPin` | partial | `#/setup` | Enroll public speaker certificates or set trust at startup via --trust |
| `toniebox.overrideCloud` | ui | `#/settings` | Global defaults and per-speaker overrides |
| `toniebox.boxGeneration` | fixed | `#/devices` | CC3200 target |
| `toniebox.max_vol_spk` | ui | `#/settings` | Global defaults and per-speaker overrides |
| `toniebox.max_vol_hdp` | ui | `#/settings` | Global defaults and per-speaker overrides |
| `toniebox.slap_enabled` | ui | `#/settings` | Global defaults and per-speaker overrides |
| `toniebox.slap_back_left` | ui | `#/settings` | Global defaults and per-speaker overrides |
| `toniebox.led` | ui | `#/settings` | Global defaults and per-speaker overrides |
| `toniebox.overrideFields` | ui | `#/settings` | Global defaults and per-speaker overrides |
| `toniebox.field2` | ui | `#/settings` | Global defaults and per-speaker overrides |
| `toniebox.field6` | ui | `#/settings` | Global defaults and per-speaker overrides |
| `toniebox2.baby_mode` | partial | `#/settings` | TB2 via MQTT · operator binding required, pending device confirmation |
| `toniebox2.lightring_brightness` | partial | `#/settings` | TB2 via MQTT · operator binding required, pending device confirmation |
| `rtnl.logRaw` | open | `#/rtnl` | Raw RTNL capture pending owner decision |
| `rtnl.logHuman` | ui | `#/rtnl` | Decoded log, severity, color and rolling file |
| `rtnl.logRawFile` | open | `#/rtnl` | Raw RTNL capture pending owner decision |
| `rtnl.logHumanFile` | ui | `#/rtnl` | Decoded log, severity, color and rolling file |
| `pcap.enabled` | excluded | — | Sensitive traffic logging |
| `pcap.filename` | excluded | — | Sensitive traffic logging |
| `mqtt.enabled` | ui | `#/integrations` | MQTT client settings |
| `mqtt.hostname` | ui | `#/integrations` | MQTT client settings |
| `mqtt.port` | ui | `#/integrations` | MQTT client settings |
| `mqtt.username` | ui | `#/integrations` | MQTT client settings |
| `mqtt.password` | ui | `#/integrations` | MQTT client settings |
| `mqtt.identification` | ui | `#/integrations` | Client identity, delivery, trust and discovery |
| `mqtt.topic` | ui | `#/integrations` | MQTT client settings |
| `mqtt.qosLevel` | ui | `#/integrations` | Client identity, delivery, trust and discovery |
| `mqtt.retain_will` | ui | `#/integrations` | Client identity, delivery, trust and discovery |
| `mqtt.disable_on_error` | ui | `#/integrations` | Client identity, delivery, trust and discovery |
| `mqtt.tls_enabled` | ui | `#/integrations` | MQTT client settings |
| `mqtt.tls_ca_file` | ui | `#/integrations` | Client identity, delivery, trust and discovery |
| `mqtt.tls_insecure` | fixed | `#/integrations` | Certificate verification required for MQTT over TLS |
| `mqtt_server.enabled` | partial | `#/integrations` | Optional Mosquitto sidecar · compose.mqtt.yaml |
| `mqtt_server.port` | partial | `#/integrations` | Optional Mosquitto sidecar · compose.mqtt.yaml |
| `mqtt_server.cert.crt` | partial | `#/integrations` | Optional Mosquitto sidecar · compose.mqtt.yaml |
| `mqtt_server.cert.key` | partial | `#/integrations` | Optional Mosquitto sidecar · compose.mqtt.yaml |
| `hass.name` | ui | `#/integrations` | Client identity, delivery, trust and discovery |
| `hass.id` | ui | `#/integrations` | Client identity, delivery, trust and discovery |
| `tonie_json.cache_images` | ui | `#/settings` | Download and cache covers on demand |
| `tonie_json.cache_preload` | ui | `#/catalog` | Background cover preload |
| `tonie_json.custom_backup_keep` | ui | `#/models` | Personal catalog versions and retention |
| `debug.web.pcm_encode_console_url` | ui | `#/encoder` | Browser-local PCM diagnostics and temporary URL |

See [settings](settings.md), [certificates](certificates.md) and [cloud routing](cloud.md) for boundaries and activation.
