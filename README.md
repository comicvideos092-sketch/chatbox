# Chat Stories

A daily English comedy short assembled from one original episode script. The video uses a black group-chat screen, retains earlier messages as the conversation scrolls, and voices the characters with Kokoro before encoding a vertical MP4 with FFmpeg.

GitHub Actions reads the dated file under `episodes/` at 17:15 Europe/Istanbul, renders it, uploads it to Cloudinary, and asks Buffer for an automatic Instagram Reel, TikTok video, and YouTube Short at 19:00 Europe/Istanbul on that date. Facebook and Pinterest are handled manually. Buffer, which owns the social queue, performs the publication. The workflow also has a read-only verification mode.

## Repository configuration

Existing Actions secrets are used under these supported names.

- Buffer: `BUFFER_API_KEY`, `BUFFER_ACCESS_TOKEN`, or `BUFFER_TOKEN`.
- Cloudinary: `CLOUDINARY_URL`, or the three secrets `CLOUDINARY_CLOUD_NAME`, `CLOUDINARY_API_KEY`, and `CLOUDINARY_API_SECRET`.
- Optional repository variable or secret `BUFFER_ORGANIZATION_ID` to resolve multiple matching Buffer organizations. An ambiguous channel configuration stops before scheduling.
- Optional repository variable `BUFFER_ACCOUNT_EMAIL` to override a changed primary address for this project.

## Episode format

Copy the shape of a dated episode JSON. Use 3–12 short English messages and a distinct voice for each speaker. Supported effects are `emphasis`, `bright`, `surprise`, `dry`, and `ring`. Use `ring` for a silent missed-call event. Optional photos use a direct HTTPS JPEG or PNG from Wikimedia Commons or Public Domain Pictures with an attributable license. Put the photo credit in the `credit` field and, when the license requires it, in the caption.

Pushes on `main` with episode changes also let today’s installment be prepared early. The read-only 19:45 check reports what Buffer says was published. The same 19:00 slot is checked before creating each post, so rerunning can recover missing channels without recreating accepted ones. A Buffer error or occupied slot is reported for review. Manual runs use a date and a mode, with verification selected by default.
