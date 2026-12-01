# TAPING Development Guide

This document describes the **v0.3.4 source code**. The latest public GitHub Release can still be an earlier version until v0.3.4 is published.

## Setup

Use Python 3.11 or later for new development environments (the package retains 3.9+ metadata compatibility). On Windows (PowerShell):

```powershell
git clone https://github.com/HilaliAhmer/taping.git
cd taping
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e .
python -m pip install -e '.[dev]'
```

Run the source checkout with `python -m taping.cli ...`. All ping, TCP and traceroute application logic lives in `taping/cli.py`. `scripts/entrypoint.py` is only a tiny PyInstaller launcher.

## Quick checks

```powershell
python -m taping.cli about
python -m taping.cli help
python -m taping.cli 8.8.8.8 -c 3
python -m taping.cli google.com -p 443
python -m taping.cli range 192.168.1.1-10
python -m taping.cli range 192.168.1.1-10 -p 3389
python -m taping.cli trace 8.8.8.8
python -m taping.cli trace google.com -p 443
```

`-t` runs continuously until Ctrl+C; `-c` sets rounds; `-w` sets the per-attempt timeout. TCP traceroute requires elevated privileges on Windows or root/CAP_NET_RAW on Linux. On Linux, install `ping` and `traceroute` if not present.

Invalid input should return 1, unreachable/no successful checks 2, success 0. Example validation:

```powershell
python -m taping.cli 8.8.8.8 -c 0
python -m taping.cli 8.8.8.8 -w 50
python -m taping.cli 8.8.8.8 -p 70000
python -m taping.cli range 192.168.1.20-10
```

## Automated tests and style

```powershell
python -m pytest -q
python -m ruff check taping tests scripts/entrypoint.py
python -m compileall -q taping scripts/entrypoint.py
```

CI runs these on Windows and Ubuntu. Synthetic tests cover range retries, argument/exit codes, route reply parsing, Unicode IPv4 validation, and stdout color behavior. Network and raw-socket tests still need manual validation on real Windows machines.

## Build a standalone Windows executable

```powershell
python -m pip install -r .\requirements-build.txt
powershell -ExecutionPolicy Bypass -File .\scripts\build-release.ps1
```

The script builds **onefile without UPX**, tests `taping.exe about`, creates a ZIP using `/` separators, and writes a SHA-256 checksum. Release assets:

```text
release/
  taping/
    taping.exe
    README.md
    README.txt
    LICENSE
    NOTICE
  taping-windows-x64.zip
  SHA256SUMS
  install.ps1
```

To test the packaged application:

```powershell
.\release\taping\taping.exe about
.\release\taping\taping.exe help
.\release\taping\taping.exe 8.8.8.8 -c 3
.\release\taping\taping.exe trace 8.8.8.8
```

Test TCP traceroute separately using an Administrator terminal. Windows EXE build and installer cannot be fully verified on Linux; test both before publishing.

## Publishing

Update `taping/__init__.py` to change the version; setuptools reads it dynamically. Update `CHANGELOG.md`, README's version note and the version label in **both** `docs/index.html` and `docs/tr/index.html` (a test fails if a page still shows the old version). Only after testing and building should you commit, tag and publish a GitHub Release. After the release is published, put the new ZIP hash from `release/SHA256SUMS` into the `id="sha"` element of both pages; the pages also read the newest version and hash from GitHub's API at runtime, so the static values only matter when that request fails.

Upload **all three** files from `release/`: `taping-windows-x64.zip`, `SHA256SUMS`, and `install.ps1`. The installer verifies the downloaded ZIP against `SHA256SUMS`. Since both are published from the same release, this protects against accidental corruption but is not an independent signature.

Do not publish or push untested changes to `main`. Check `git status` and use a separate branch if desired.

## Website

The project website lives in `docs/` and is served by GitHub Pages at <https://hilaliahmer.github.io/taping/> (repository *Settings → Pages → Deploy from a branch → `main` / `/docs`*). It is plain HTML, CSS and JavaScript with no build step and no third-party requests: the fonts are self-hosted in `docs/fonts/` (licenses in `docs/fonts/LICENSES.txt`), and the only network call is an optional read of GitHub's public release API. Preview it locally:

```powershell
python -m http.server 8801 --directory docs
```

then open <http://127.0.0.1:8801/> (English) or <http://127.0.0.1:8801/tr/> (Turkish). The social preview card (`docs/og.png`, 1200x630, shown when a link is shared on LinkedIn, WhatsApp, X and similar) is generated from `scripts/og-image.html`, which reuses the site's fonts and the same seeded subnet map; regenerate it after a redesign with headless Chrome (or Edge), then re-scrape the link with LinkedIn's [Post Inspector](https://www.linkedin.com/post-inspector/) because platforms cache previews:

```powershell
& "C:\Program Files\Google\Chrome\Application\chrome.exe" --headless=new --disable-gpu --hide-scrollbars --force-device-scale-factor=1 --window-size=1200,630 --virtual-time-budget=6000 --screenshot="$PWD\docs\og.png" ([System.Uri](Resolve-Path scripts\og-image.html).Path).AbsoluteUri
```

The two pages are separate static files with the same structure, so search engines can index both. When you change one, change the other: tests check that both have the same sections, the same copy-able commands and the same hash, that the `hreflang` links point at each other, and that the Turkish page is really Turkish. The few strings the script writes itself live in the `STRINGS` table at the top of `docs/app.js` (the language comes from `<html lang>`); to add a language, add a page under `docs/<code>/`, an entry in that table and, if the language needs more than Latin and Latin Extended letters, matching font subsets. Tests in `tests/test_taping.py` also check that every local link and font exists, that nothing is loaded from other sites, that the install command is identical to the README's, and that the version label matches `taping/__init__.py`.
