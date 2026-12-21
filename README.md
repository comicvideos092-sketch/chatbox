# Baby video publishing

Starting December 21, 2026, two distinct, AI-labeled vertical MP4s replace the chat episodes. The old renderers and episode files are historical only. A daily manifest under `babies/` and two dated, hour-specific files under `episodes/` are required. A missing manifest stops scheduling. There is no fallback to old content.

The local client validates video and audio, requests short-lived signed upload forms on main and sends MP4s directly to the existing Cloudinary account. GitHub holds metadata only. The signing job accepts only the designated publisher and generates non-overwriting object names based on the file digest. The receiver key is ephemeral. The publishing job downloads and checks the original file against the manifest before scheduling.

At 10:15 Istanbul time the workflow schedules Instagram Reels, TikTok and YouTube Shorts for both 17:00 and 19:00. A 13:30 run recovers missing slots. At 19:45 it verifies all six sent receipts. Matching posts are reused. An occupied slot, an ambiguous channel or missing media fails closed. No late or immediate posts. Facebook and Pinterest remain manual.

Instagram and TikTok use Buffer. Set the YOUTUBE_OAUTH Actions secret via the local channel authorization tool before setting YOUTUBE_DIRECT_FROM to an ISO timestamp with a UTC offset. From that time, new YouTube uploads use the YouTube Data API. Existing Buffer reservations take priority. Keep the Buffer channel connected for this check. A missing or invalid Google authorization stops the affected YouTube slots. Do not switch back to Buffer before checking Studio for pending videos.

The uploader requests YouTube read-only and upload access, checks the owner channel, matches recent uploads and confirms private scheduling before publication. It preserves the AI disclosure and the existing general-audience setting. After publication the report checks public visibility. If Google returns an uncertain result, inspect Studio before any manual retry. Google OAuth testing credentials for these scopes expire in seven days.

Manual dispatch defaults to read-only Buffer preflight for seven days. Use check-media to validate both files, verify to check receipts, or schedule for today or tomorrow. The reporting workflow remains read-only.
