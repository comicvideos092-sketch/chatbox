# Baby video publishing

Starting December 21, 2026, two distinct, AI-labeled vertical MP4s replace the chat episodes. The old renderers and episode files are historical only. A daily manifest under `babies/` and two dated, hour-specific files under `episodes/` are required. A missing manifest stops scheduling. There is no fallback to old content.

The local client validates video and audio, requests short-lived signed upload forms on main and sends MP4s directly to the existing Cloudinary account. GitHub holds metadata only. The signing job accepts only the designated publisher and generates non-overwriting object names based on the file digest. The receiver key is ephemeral. The publishing job downloads and checks the original file against the manifest before scheduling.

At 10:15 Istanbul time the workflow schedules 17:00 Instagram Reels, TikTok and YouTube Shorts plus 19:00 Instagram Reels and TikTok. A 13:30 run recovers missing slots. At 19:45 it verifies sent receipts. Matching posts are reused. An occupied slot, an ambiguous channel or missing media fails closed. No late or immediate posts. Facebook and Pinterest remain manual.

Manual dispatch defaults to read-only preflight for seven days. Use check-media to validate both files, verify to check receipts, or schedule for today or tomorrow. The reporting workflow remains read-only.
