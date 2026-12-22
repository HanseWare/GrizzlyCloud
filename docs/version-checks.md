# Version checks

Open **Interface → Version checks**. Both settings apply to the current browser and stay outside the portable appearance file.

## Web application

When the production interface opens, GrizzlyCloud compares the compiled UI package version with the local OpenAPI version. It also compares the running Vite entry identifier with the entry in the server's current HTML. This can detect a stale browser tab even when the release numbers match. The checks use same-origin requests for `/openapi.json` and `/index.html` without caching or following redirects. **Check now** repeats the comparison.

If the entry changed, reload the page. If the versions differ after reloading, check that the web and API packages come from the same release. An unavailable or unrecognised value cannot establish a mismatch. Development builds skip the automatic check. **Ignore web version mismatch** hides the warning and disables future checks in this browser.

The [pinned TeddyCloud UI check](https://github.com/toniebox-reverse-engineering/teddycloud_web/blob/00e5d233e7864853a1bcbfc1e759eb24595eb3dd/src/hooks/useWebVersionMismatchCheck.tsx) compares web revision identifiers. GrizzlyCloud does not embed an expected Git revision in its server. The local comparison cannot detect every packaging error or independently verify package authenticity.

## CC3200

Enable **CC3200 · enable local Hackiebox check**. Open **Help & community → Identify a speaker**, choose a first-generation speaker with charging station and select the known CC3200 main-chip marking. An ambiguous Texas Instruments identification alone is insufficient.

- Select an existing JSON file of up to 4 KiB containing a single [Hackiebox battery report](https://github.com/toniebox-reverse-engineering/hackiebox_cfw/blob/master/WrapperWebServer.cpp#L241-L255). The browser checks the seven [documented field types](https://github.com/toniebox-reverse-engineering/hackiebox_cfw/blob/master/BoxBattery.h) locally. This is format evidence only. A matching report cannot identify the installed build or prove what is running now.
- If you already know the release tag, enter it separately. The local list recognises ten [published Hackiebox tags](https://github.com/toniebox-reverse-engineering/hackiebox_cfw/releases) from `nightly-20200928` through the reference `nightly-20220515`. An unlisted tag remains unknown. Review the corresponding release notes before making any decisions. No claim is made about the latest available release.
- The [pinned reference card](https://github.com/toniebox-reverse-engineering/teddycloud_web/blob/00e5d233e7864853a1bcbfc1e759eb24595eb3dd/src/components/tonieboxes/tonieboxcard/TonieboxCard.tsx) checks a battery endpoint on the speaker. GrizzlyCloud makes no speaker or vendor request, saves no report or release input and performs no firmware operation. The release notes link opens only on request.

The synthetic unit tests in `frontend/src/versionChecks.test.ts` cover changed bundles, version mismatch, incomplete evidence, unknown releases and malformed battery reports.
