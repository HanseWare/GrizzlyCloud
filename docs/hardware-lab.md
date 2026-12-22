# Isolated CC3200 playback check

Use this procedure on a test library and a speaker that is already pointed at the isolated device listener. The helper does not route traffic, change a tag, contact a server or modify the library. It can write one new PCM WAV file. The commands below assume the project environment was installed beforehand and run in PowerShell 7 from the project root.

## Prepare a recognizable recording

Use `lab.doctor` first to check credentials and existing local assignments. Check the effective volume limits before connecting a speaker. The next freshness reply can change persistent device settings. Keep the original route available for restoration.

```powershell
$python = ".\.venv\Scripts\python.exe"
$data = Read-Host "GrizzlyCloud test data directory"
$wav = Join-Path $env:TEMP ("test-" + [guid]::NewGuid().ToString("N") + ".wav")
& $python -m lab.playback tone --out $wav --variant 3
```

The five-second melody contains two short phrases with pauses and a distinctive final note. Choose a variant from 1 to 8. The file is mono, 48 kHz, 16-bit. Existing files are never overwritten.

In the test administration UI, upload the WAV and assign it to the intended alternative tag. Keep track of the previous mapping. Use a fresh audio ID and a sound different from the one already on the SD card. Avoid assigning the tag during a measured attempt. The `tone` command itself performs no upload or assignment.

## Measure a single placement

Start with the tag removed. Let the speaker finish booting and complete the freshness check. Take a cursor immediately before placing the tag. The data directory must belong to the same GrizzlyCloud process throughout.

```powershell
$cursor = & $python -m lab.playback cursor --data $data
if ($LASTEXITCODE -ne 0) { throw "Cannot read the event cursor" }
$env:GRIZZLYCLOUD_TEST_RUID = Read-Host "Test rUID (16 hex characters)" -MaskInput
try {
    & $python -m lab.playback check --data $data --after $cursor --wait 60
    $result = $LASTEXITCODE
} finally {
    Remove-Item -LiteralPath Env:GRIZZLYCLOUD_TEST_RUID -ErrorAction SilentlyContinue
}
```

Place the tag while `check` is waiting. Listen for the new recording and let it finish. The rUID is the byte-reversed UID as used in the device content URL. The masked environment input avoids storing it in shell history or passing it on the process command line. The explicit `--ruid` option also works. The cursor prints just an event position. The result prints aggregate counts and excludes tag values, identities, paths and title names.

To analyze recorded events after the fact, use the same cursor and omit `--wait`. Waiting polls every half second for up to 300 seconds. A full response plus a start can finish the check early, allowing a short interval for optional audio-ID telemetry. A later check can capture delayed telemetry. Take a new cursor before each trial, especially if changing speaker, recording or mapping.

## Read the result

| Exit | Interpretation |
| --- | --- |
| 0 | At least one placement produced a full local response and a playback start. A reported audio ID must agree with the media record. The report distinguishes matching and unavailable audio IDs. |
| 1 | No complete attempt. Possible cases include a missing tag event, a partial transfer, conflicting evidence, a full response without a start or a start consistent with SD playback. |
| 2 | Input or database problem. Check the data directory, retained event window, rUID and schema. An existing WAV destination also returns 2. |

Each placement requires `tag.valid` for the requested tag. HTTP and RTNL can arrive out of order. When there is no active placement, the checker can attach an unclaimed request up to one second before the tag event. The request must be after the cursor and match the speaker, rUID and media ID. The response may finish on either side of the tag event. An early request also needs a matching reported audio ID for a passing result. This grace period is a conservative test heuristic. A new valid tag starts a new attempt on that speaker. Removal, invalidation, stop, boot, reassignment or more than 120 seconds ends the correlation window. The checker uses one verified speaker pseudonym per attempt. It requires a local `content.requested` before the playback start and a matching `content.response` for the same media ID with HTTP 200 and exactly the stored TAF byte count. The start can precede the end of the transfer. Multiple 206 responses are insufficient because the events do not describe byte offsets. External-cache playback is outside this local-file test.

The helper opens the existing rollback-journal SQLite database read-only and releases each snapshot immediately. Missing events, a cursor older than the retained window, an incompatible schema or WAL mode can invalidate the check. The evidence records bytes handed to the HTTP server and telemetry received by GrizzlyCloud. It cannot prove receipt of every byte by the speaker or audible output. Record the listening result separately, remove the tag and restore the intended settings and route after the trial.

See [device protocol and limitations](protocol.md) for the exact wire paths, UID representations and cloud policy.
