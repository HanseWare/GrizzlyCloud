# Encoding audio

Use **Audio encoder → Encoding settings** to configure new server jobs. Save the settings before submitting a conversion. The server stores them in its local SQLite database. A queued job keeps the options in effect when it was accepted. Existing TAFs and pass-through TAF uploads retain their original audio.

## Container converter

The Linux image runs FFmpeg 9.1 with libopus 1.6.1 as a separate process.
The converter accepts local files through the `file` protocol. Network
support is disabled at build time. The server handles radio connections
and passes saved audio to the converter.

The supported input extensions are `.wav`, `.mp3`, `.flac`, `.m4a`, `.m4b`,
`.ogg` and `.opus`. The codec inside the file matters. For example, the container
supports AAC and ALAC in M4A, and Vorbis and Opus in Ogg. Output is Ogg
Opus, which the server packages into a TAF.

To inspect a particular image, set `IMAGE` to its reference or digest and run
the converter directly without starting the server.

```sh
docker run --rm --network none --entrypoint /usr/local/bin/ffmpeg "$IMAGE" -version
docker run --rm --network none --entrypoint /usr/local/bin/ffmpeg "$IMAGE" -buildconf
docker run --rm --network none --entrypoint /usr/local/bin/ffmpeg "$IMAGE" -L
```

The [third-party notices](https://github.com/HanseWare/GrizzlyCloud/blob/main/THIRD_PARTY_NOTICES.md#extract-and-verify-the-audio-sources)
explain how to extract the source archives, build script, configuration and
licenses from the image. Development environments may use a broader FFmpeg
build supplied by the ImageIO wheel.

The [container audio test](https://github.com/HanseWare/GrizzlyCloud/blob/main/lab/container_audio.py) generates synthetic
samples with the development converter using `--generate`. Its verification
mode runs inside the image. It checks the converter path and checksums,
converts PCM WAV, MP3, FLAC, AAC in M4A, Ogg Vorbis and Ogg Opus to TAF,
then compiles the six tracks into one playlist and checks the durations.
The test passed on Linux AMD64 and emulated Linux ARM64.
The check of embedded chapters in M4B was added later and has passed on AMD64.

## Bitrate and chapter timing

The bundled FFmpeg produces constant-bitrate stereo Opus at 48 kHz with 20 ms frames. GrizzlyCloud repackages the packets into 4 KiB Ogg blocks. The first audio page starts 512 bytes into the payload. Chapter positions use each profile's frame count and account for the encoder delay.

| Opus rate | Frames in first block | Frames in later blocks |
| --- | ---: | ---: |
| 64 kbit/s | 22 | 25 |
| 96 kbit/s | 14 | 16 |
| 124.4 kbit/s (default) | 11 | 13 |
| 128 kbit/s | 11 | 12 |

Changing the bitrate also changes generated audio IDs. The default retains the previous layout and ID calculation. Tests decode generated audio and verify the chapter positions for each profile. Hardware playback of the optional rates requires separate verification. Return to the default if a speaker has trouble with an optional profile.

### Embedded chapters

Uploaded MP3, M4A and M4B files keep their embedded chapters, including the titles. GrizzlyCloud reads 2–99 chapters. A file with fewer or more chapters becomes one chapter. A TAF chapter can only start at a block boundary. It therefore starts up to about 0.3 s early at the default bitrate and 0.5 s early at 64 kbit/s. The audio stays continuous. Chapters that would share a block are merged. Audio that is compiled into a playlist still counts as one chapter per source.

## Radio limits

Live browser playback buffers MP3 frames by their audio duration before sending the first response. The default is 4000 ms. Choose zero to begin with the first verified frames. Buffering stops early for a shorter file and has a 192 KiB memory limit. The setting also controls the initial burst allowance at 64 KiB/s. The live session limit defaults to 192 MiB and the recording limit to 12 MiB.

Two additional options apply to browser playback and recordings. Both start disabled.

- **Discard the station's startup buffer** removes the initial burst on each connection. The reader stops discarding after the selected interval or 256 KiB, whichever occurs first. Zero disables discarding. At the end it finds a new pair of MP3 frame headers. A short source can end before any usable audio remains.
- **Reconnect interrupted radio** allows up to two new connections after an established stream drops or an open-ended stream ends. The reader waits 0.5 s before the first retry and 1 s before the second. It validates HTTPS, DNS and the MP3 response again each time. It discards incomplete frames. A completed response with a declared length is not replayed. A refused or invalid source stops the operation.

These options govern the server's radio reader. They do not restart a speaker's buffered file. A reconnect uses the same station and retains the original byte and duration limits. No background reconnect runs after the session is closed. FFmpeg only receives local files. New playback tickets and capture jobs use the saved limits.

## Raw PCM

Choose a `.pcm` or `.raw` file containing signed 16-bit little-endian samples. Select the original rate and number of channels. Stereo input must be interleaved. The selections apply to all raw files in the queue. **Download WAV** wraps the samples locally in a WAV header without uploading them. **Convert to TAF** sends the resulting WAV through the regular upload queue. Each file must contain complete frames and fit within 512 MiB including the header. A raw file carries no information to confirm the sample rate or channel count.

## Browser diagnostics

Open **PCM diagnostics** after selecting a raw file or preparing valid clips in Audio studio. **Measure levels** computes sample peak, RMS and full-scale sample count over the first ten seconds. Studio measurements reflect the rendered gain, fades and clip order. The download contains the complete headerless PCM. The optional console action prints a local blob URL only when requested. Closing the panel, changing the source or waiting 60 seconds revokes the URL. No diagnostic audio is submitted to the server.

## API

`GET /api/encoding` returns the current values. `PUT /api/encoding` replaces the settings. Omitted fields use the defaults, so an empty object restores all defaults.

| Field | Accepted values | Default |
| --- | --- | ---: |
| `bitrate` | 64000, 96000, 124400 or 128000 bits/s | 124400 |
| `stream_buffer_ms` | 0–4000 | 4000 |
| `stream_restart` | Boolean | false |
| `sweep_startup_buffer` | Boolean | false |
| `sweep_delay_ms` | 0–10000 | 2000 |
| `stream_max_mib` | 1–192 | 192 |
| `capture_max_mib` | 1–12 | 12 |

Use integers for numeric settings. Unknown keys and out-of-range values return HTTP 422.
