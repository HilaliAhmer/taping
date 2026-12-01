# Changelog

All notable changes to TAPING are documented in this file.

The format is based on the principles of Keep a Changelog, and the project uses semantic versioning.

## [Unreleased]

### Added

- Project website in `docs/` for GitHub Pages (`https://hilaliahmer.github.io/taping/`): a single page with an animated subnet-scan illustration, command examples in taping's real colors, the install steps, a reference and the paping acknowledgement. Free to host, HTTPS by default, light and dark theme, works on phones. Fully self-contained: self-hosted fonts (including the Latin Extended subset, so Turkish letters render in the site's own typefaces), no trackers and no third-party requests. Available in English and Turkish (`docs/tr/`), with a language switch in the header and `hreflang` links for search engines.

### Changed

- README: acknowledgement that the TCP port ping mode was inspired by `paping` by Mike Lovell (MIT).
- Website: social preview image (`docs/og.png`, 1200x630) with `og:image` and `twitter:card` tags on both pages, so shared links show a proper card on LinkedIn, WhatsApp, X and similar. The source is `scripts/og-image.html`.
- README: links to the website (English and Turkish) at the top and in the project links; the version note no longer says 0.3.4 is unpublished.

---

## 0.3.4 — 2026-12-01

Installer release: the program itself is unchanged since 0.3.3. Users of the 0.3.3 installer (which installed into `%LOCALAPPDATA%\Programs\taping`) are moved to `C:\taping` automatically when they run the 0.3.4 installer.

### Changed

- `install.ps1` now always installs into the fixed folder `C:\taping`, wherever the script itself was saved. If `C:\taping` cannot be created it falls back to `%LOCALAPPDATA%\Programs\taping` and says so.
- The user PATH is edited safely in the registry: `C:\taping` is put first exactly once (case and trailing-backslash duplicates are merged), entries such as `%USERPROFILE%\bin` stay unexpanded, the registry value stays `REG_EXPAND_SZ`, and Windows is notified so new windows see the change.
- The installer removes the PATH entry and files of an older per-user install, warns when another `taping.exe` would still run first (system PATH is searched before the user PATH), and gives a clear message when `taping.exe` is still running during an update or when the download is blocked.
- README: one set of commands that works in both CMD and PowerShell (no `$HOME`, no `cd`), with `C:\taping` as the documented location; `build-release.ps1`'s `README.txt` follows the same rule.

### Added

- `install.ps1 -Uninstall` removes TAPING's files and its PATH entry.

---

## 0.3.3 — 2026-12-01

Version 0.3.2 was prepared but never published as a GitHub Release, so everything listed under 0.3.2 below (including `taping trace`) reaches users for the first time in this release.

### Added

- ICMP trace prints a final `Destination reached.` / `Destination not confirmed` line, like the TCP trace.
- Single-host ICMP now retries lost echoes (up to 3 attempts) on the first check of a run, so a dropped first packet is no longer reported as `DOWN`. Later checks (`-t`, `-c`) send one echo, so real packet loss stays visible.
- TCP range checks (`range ... -p PORT`) now run in parallel.

### Changed

- Range ICMP scans run in passes: every pass probes all still-silent IPs in parallel, then pauses so ARP caches fill. Concurrency raised from 8 to 64. A fully empty /24 now takes about 30 seconds instead of several minutes.
- Every line of output is now colored, including help, about, statistics, trace output and error messages (stderr). Meaning: green = ok, red = failed, yellow = headings/closed port/warnings, cyan = measured values, magenta = TTL, blue = hop numbers, gray = labels. Colors also stay on when output is piped or redirected; only the standard `NO_COLOR` environment variable turns them off. A closed TCP port (host answered) is yellow instead of red.
- Range runs with `-c`/`-t` print a header and a summary per round, and the final summary states how many hosts answered in every round, in some rounds or never. `Attempted` now explains itself, e.g. `Attempted = 508 (254 hosts x 2 rounds)`.
- Windows ICMP status codes are shown as text (for example `Destination host unreachable (status 11003)`).

### Fixed

- Statistics no longer print made-up `0.00ms` times when nothing answered (`n/a`), and sub-millisecond replies are shown as `<1ms` consistently in result lines and statistics.

---

## 0.3.2 — Prepared 2026-11-23, never published (shipped in 0.3.3)

### Added

- `taping trace TARGET` for ICMP route tracing, and `taping trace TARGET -p PORT` for TCP route tracing.
- Smart ICMP range retries (up to four attempts per IP) and a maximum of eight concurrent range checks.
- Windows native `IcmpSendEcho` probing to avoid language-dependent `ping.exe` output parsing.
- Automated tests and cross-platform CI.
- Release archive checksum and installer checksum verification.

### Fixed

- IPv4 validation for Unicode digits and malformed addresses.
- Console color escapes leaking into redirected output.
- Errors go to stderr; invalid command-line arguments use exit code 1, not the unreachable exit code 2.
- ICMP traceroute no longer trusts the native `tracert` exit code alone to confirm reaching its destination.
- Duplicate ICMP traceroute heading removed.
- README, development guide and release package instructions aligned with the current command syntax.

### Changed

- Streamlined options: `-t`/`--loop`, `-w`, `-c`, `-p`, and help.
- Default Windows installer directory is now `%LOCALAPPDATA%\Programs\taping` for current-user installs.
- The package version is sourced from `taping/__init__.py`.

### Removed

- `--up`, `-i`/`--interval`, `--version`, and service shortcut flags (`--http`, `--https`, `--ssh`, `--rdp`, `--smb`, `--zebra`, `--winrm`, `--winrms`).

---

## [0.3.1] - 2026-07-16

### Added

- Added `-t` as the short option for continuous mode.
- Added `-w` as the short option for custom timeout values.

### Changed

- Continuous mode now behaves similarly to the Windows `ping -t` command.
- Kept `--loop` as the long form of `-t`.
- Kept `--timeout` as the long form of `-w`.
- Updated command examples and documentation.
- Standardized the default timeout for ICMP and TCP checks to 4000 milliseconds.

---

## [0.3.0] - 2026-07-16

### Added

- Added DNS hostname support.
- Added resolved IPv4 address display for hostnames.
- Added timestamps to ICMP and TCP result lines.
- Added configurable check intervals with `-i` and `--interval`.
- Added a standalone Windows executable.
- Added a PowerShell installer.
- Added service shortcuts for common TCP ports.

### Changed

- Improved ICMP ping reliability.
- Improved timeout behavior.
- Improved console output formatting.
- Expanded Windows installation and troubleshooting documentation.

---

## [0.2.2] - 2026-06-18

### Added

- Added standalone Windows release assets.
- Added the `taping-windows-x64.zip` package.
- Added the `install.ps1` PowerShell installer.

### Changed

- Improved the help output.
- Simplified installation for users without Python, pip, or Git.

---

## [0.2.1] - 2026-06-18

### Changed

- Improved TCP range output.
- TCP range results now display the target IP address and port more clearly.

---

## [0.2.0] - 2026-06-18

### Added

- Added colored console output.
- Added connection statistics.
- Added successful and failed connection counts.
- Added minimum, maximum, and average connection times.

---

## [0.1.0] - 2026-06-18

### Added

- Initial TAPING command-line application.
- Added single IPv4 ICMP checks.
- Added IPv4 range checks.
- Added TCP port checks.
- Added basic command-line options.

[Unreleased]: https://github.com/HilaliAhmer/taping/compare/v0.3.1...HEAD
[0.3.1]: https://github.com/HilaliAhmer/taping/compare/v0.3.0...v0.3.1
[0.3.0]: https://github.com/HilaliAhmer/taping/compare/v0.2.2...v0.3.0
[0.2.2]: https://github.com/HilaliAhmer/taping/compare/v0.2.1...v0.2.2
[0.2.1]: https://github.com/HilaliAhmer/taping/compare/v0.2.0...v0.2.1
[0.2.0]: https://github.com/HilaliAhmer/taping/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/HilaliAhmer/taping/releases/tag/v0.1.0
