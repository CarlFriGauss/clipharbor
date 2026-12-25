# ClipHarbor 0.9.5

- Windows installer: Python 3.14.2, yt-dlp 2026.12.12 and yt-dlp-ejs 0.9.0. First-run media tools use FFmpeg/ffprobe 9.1 with pinned archive and binary digests.
- The official stable-release updater stages installers only after verifying the size and SHA-256, retaining the verified prior installer. Installation waits for normal app exit; opt out using Auto-update in the header. Saved projects and accounts remain in per-user app data.
- The dependency qualification workflow checks compatible package versions, runs the regression tests, and builds qualified candidates. Candidates are not automatically published; release approval and version increment are required.
- The desktop engine exclusively binds a loopback port and selects a free port when the preferred port is occupied. Existing editing, original-stream downloads, subtitle and companion workflows are retained.

Install over the previous version after quitting ClipHarbor normally. The installer is unsigned. The matching browser companion ZIPs and exact Certifi/PyInstaller source archives are included as release assets. The installer downloads FFmpeg from its original distributor rather than redistributing it.

Verified locally: 209 regression tests passed (one skipped), followed by 41 focused tests after the port-binding change, JavaScript regression suites, and the packaged first-run/media/bridge smoke test. No fresh live YouTube download or account authorization has been verified; updating yt-dlp cannot guarantee anonymous access to YouTube.
