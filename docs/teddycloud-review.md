# TeddyCloud review

This page compares GrizzlyCloud with the open work in TeddyCloud. The review on 2026-12-23 covered the `develop` branch, 32 open pull requests and 91 open issues of the [server](https://github.com/toniebox-reverse-engineering/teddycloud), and 9 open pull requests and 19 open issues of the [web interface](https://github.com/toniebox-reverse-engineering/teddycloud_web). GrizzlyCloud contains its own implementations. No code was copied.

## Added after the review

| TeddyCloud | GrizzlyCloud |
| --- | --- |
| Change speaker settings from Home Assistant ([#271](https://github.com/toniebox-reverse-engineering/teddycloud/issues/271)) | [Optional MQTT controls](mqtt.md#change-speaker-settings), off by default |
| Title length and remaining time ([#409](https://github.com/toniebox-reverse-engineering/teddycloud/issues/409), [#643](https://github.com/toniebox-reverse-engineering/teddycloud/issues/643)) | Length and playback start over MQTT. The speaker does not report its position. |
| Picture of the current figure ([#194](https://github.com/toniebox-reverse-engineering/teddycloud/issues/194), [#380](https://github.com/toniebox-reverse-engineering/teddycloud/issues/380), [#628](https://github.com/toniebox-reverse-engineering/teddycloud/issues/628)) | Image entity for each speaker |
| Chapters from MP3 and audiobooks ([#174](https://github.com/toniebox-reverse-engineering/teddycloud/issues/174)) | [Embedded chapters](encoding.md#embedded-chapters) in MP3, M4A and M4B |
| Random title ([#105](https://github.com/toniebox-reverse-engineering/teddycloud/issues/105), [#388](https://github.com/toniebox-reverse-engineering/teddycloud/issues/388), [#583](https://github.com/toniebox-reverse-engineering/teddycloud/issues/583)) | [Random option for playlists](playlists.md#play-a-random-title) |
| Old title after a change (related to [#574](https://github.com/toniebox-reverse-engineering/teddycloud/issues/574)) | A replacement with the same audio ID queues a [new download](protocol.md#one-time-downloads) |

The review also uncovered a defect in GrizzlyCloud. The comment header of generated audio declared a wrong length for the vendor name. New files have the correct length. Existing files stay as they are.

## Already covered

| TeddyCloud | Behavior in GrizzlyCloud |
| --- | --- |
| Resume with a different file ([#612](https://github.com/toniebox-reverse-engineering/teddycloud/issues/612)) | A stale `If-Range` value returns the complete new file. |
| Malformed requests ([#626](https://github.com/toniebox-reverse-engineering/teddycloud/issues/626)) | Rejected with an error status |
| Missing end of a title ([#619](https://github.com/toniebox-reverse-engineering/teddycloud/issues/619), [#638](https://github.com/toniebox-reverse-engineering/teddycloud/issues/638)) | Tests compare the decoded length with the source. |
| Entity names ([#549](https://github.com/toniebox-reverse-engineering/teddycloud/issues/549), [#622](https://github.com/toniebox-reverse-engineering/teddycloud/issues/622)), online status ([#50](https://github.com/toniebox-reverse-engineering/teddycloud/issues/50), [#654](https://github.com/toniebox-reverse-engineering/teddycloud/issues/654)), current tag ([#406](https://github.com/toniebox-reverse-engineering/teddycloud/issues/406), [#645](https://github.com/toniebox-reverse-engineering/teddycloud/issues/645)), tag events ([#634](https://github.com/toniebox-reverse-engineering/teddycloud/issues/634)) | Part of MQTT discovery, state and events |
| API description ([#630](https://github.com/toniebox-reverse-engineering/teddycloud/issues/630)) | Generated OpenAPI document |
| Encoding on the server ([web #380](https://github.com/toniebox-reverse-engineering/teddycloud_web/issues/380)) | Default for uploads |
| Repeat a download ([#565](https://github.com/toniebox-reverse-engineering/teddycloud/issues/565)) | One-time downloads and the library check |
| Title of an assigned file ([#296](https://github.com/toniebox-reverse-engineering/teddycloud/issues/296)), settings by speaker ([#656](https://github.com/toniebox-reverse-engineering/teddycloud/issues/656), [#657](https://github.com/toniebox-reverse-engineering/teddycloud/issues/657)) | Titles come from the library. Settings are stored by speaker ID. |

## Not included

| TeddyCloud | Reason |
| --- | --- |
| Continue a cloud download after the speaker disconnects ([#585](https://github.com/toniebox-reverse-engineering/teddycloud/issues/585), [#587](https://github.com/toniebox-reverse-engineering/teddycloud/issues/587)) | Contradicts the documented and tested [cloud routing](cloud.md). Needs a separate decision. |
| Open custom firmware ([#620](https://github.com/toniebox-reverse-engineering/teddycloud/issues/620), [#621](https://github.com/toniebox-reverse-engineering/teddycloud/issues/621)), CC3200 setup in the browser ([#437](https://github.com/toniebox-reverse-engineering/teddycloud/issues/437), [#623](https://github.com/toniebox-reverse-engineering/teddycloud/issues/623)), download of the manufacturer CA ([#268](https://github.com/toniebox-reverse-engineering/teddycloud/issues/268)) | Need real hardware and a rights review |
| Child mode ([web #371](https://github.com/toniebox-reverse-engineering/teddycloud_web/issues/371)) | Needs a permission concept |
| Plugin storage and API ([#383](https://github.com/toniebox-reverse-engineering/teddycloud/issues/383), [#445](https://github.com/toniebox-reverse-engineering/teddycloud/issues/445), [#650](https://github.com/toniebox-reverse-engineering/teddycloud/issues/650), [web #349](https://github.com/toniebox-reverse-engineering/teddycloud_web/issues/349)) | Plugins are isolated from the server on purpose. |
| Disable speakers or tags by time ([#334](https://github.com/toniebox-reverse-engineering/teddycloud/issues/334)), switch off single chapters ([#530](https://github.com/toniebox-reverse-engineering/teddycloud/issues/530)), filter original figures ([#367](https://github.com/toniebox-reverse-engineering/teddycloud/issues/367)), storage totals ([web #221](https://github.com/toniebox-reverse-engineering/teddycloud_web/issues/221)) | Possible later additions |
| Live figures ([#617](https://github.com/toniebox-reverse-engineering/teddycloud/issues/617)), joining more than 99 files ([#89](https://github.com/toniebox-reverse-engineering/teddycloud/issues/89), [#648](https://github.com/toniebox-reverse-engineering/teddycloud/issues/648)) | Need tests of the speaker's behavior |

## Open verification

The additions have automated tests with simulated speakers and brokers. A real speaker still has to confirm embedded chapters, the random title and the repeated download with the same audio ID. The MQTT entities need a check in a real Home Assistant installation.
