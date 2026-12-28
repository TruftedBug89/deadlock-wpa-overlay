# Privacy and distribution

Advisor mode contacts deadlock-api.com for catalogs, analytics, match discovery
and live broadcasts. Requests can include the configured or detected account ID, match ID,
hero IDs and query filters. Item artwork is fetched from catalog image URLs.
The app has no telemetry or automatic diagnostic upload.

If you leave the account field blank, the overlay looks for a single account ID
in Deadlock's `account_*.stats` filenames. It does not open those files. It can
locate the game through its running process, Steam's installation entry in the
Windows registry, the default Steam folder or a configured game directory.
If it finds multiple accounts, enter the one you want in settings.

Optional corner OCR reads only the match-stamp crop of foreground Deadlock, in memory.
If the game window provides blank pixels, the reader tries the same visible corner
after checking foreground ownership and sampling the corner for obstructions.
It does not supply items, souls, damage or inventory. It saves no images. OCR is
on by default for new installs. Turn off **Read match ID from game corner**
in settings to disable it. Advice requires API roster verification.

The opt-in `--health-file` playtest report contains local process and status
information, snapshot freshness and item counts. It omits match IDs, player IDs,
item names and raw OCR text.

Account ID, preferences and window position live in overlay_config.json beside
the executable when writable, or the user's local application-data folder.
API caches, downloaded icons and bounded logs live under
%LOCALAPPDATA%/DeadlockWPAOverlay. Logs are local and may contain identifiers
or paths when diagnosing a problem. Do not post them publicly without review.

The separate legacy Statlocker mode and explicit diagnostic commands can capture
images and read companion data. They are not used by Advisor mode. Public builds
do not include the proprietary companion heading template or game artwork.

Git ignores personal settings, logs, captures, caches, virtual environments,
recorded fixtures and assistant context files. Release packaging includes only
the executable and reviewed public documentation. Synthetic tests replace live
player recordings. The release checker inspects tracked paths before content,
and reports only file names for suspected sensitive content.

Never force-add private files. If credentials are accidentally published,
revoke them before addressing history.
