# TAPING

[![Latest Release](https://img.shields.io/github/v/release/HilaliAhmer/taping)](https://github.com/HilaliAhmer/taping/releases/latest)
[![License](https://img.shields.io/github/license/HilaliAhmer/taping)](LICENSE)

**TAPING** is a small command-line network diagnostic tool for Windows and Linux. It checks IPv4 reachability, TCP ports, IPv4 ranges, and network routes — without a long list of special-purpose switches.

**Website:** <https://hilaliahmer.github.io/taping/> (English) · <https://hilaliahmer.github.io/taping/tr/> (Türkçe)

> **Version note:** This README describes **v0.3.4**, the latest release. If `taping about` shows an older version, see *Updating and troubleshooting* below (v0.3.3 installed into `%LOCALAPPDATA%\Programs\taping` instead of `C:\taping`; v0.3.1 has no `trace` command and none of the retry, range and color improvements).

## Quick start

| Task | Command |
| --- | --- |
| Ping an IP | `taping 8.8.8.8` |
| Ping a hostname | `taping google.com` |
| Ping continuously | `taping 8.8.8.8 -t` |
| Ping 5 times | `taping 8.8.8.8 -c 5` |
| Custom timeout | `taping 8.8.8.8 -w 2000` |
| Test TCP port 443 | `taping google.com -p 443` |
| Scan an IPv4 range | `taping range 192.168.1.10-20` |
| Check TCP 3389 across a range | `taping range 192.168.1.10-20 -p 3389` |
| Trace ICMP route | `taping trace 8.8.8.8` |
| Trace route using TCP/443 | `taping trace google.com -p 443` |

Run `taping help` for the short built-in help screen, or `taping about` to see the version. Stop continuous mode with `Ctrl+C`.

## Options

| Option | Purpose |
| --- | --- |
| `-p PORT`, `--port PORT` | TCP port check, or TCP traceroute when used with `trace` |
| `-t`, `--loop` | Run ping/port checks continuously until `Ctrl+C` |
| `-w MS`, `--timeout MS` | Per-attempt timeout in milliseconds (default **4000**) |
| `-c COUNT`, `--count COUNT` | Number of ping/port check rounds (default **1**) |
| `-?`, `-h`, `--help` | Show help |

The interval between check **rounds** is fixed at approximately **1000 ms** (measured from the start of each round). `-t` and `-c` do **not** apply to `trace`.

**Removed in v0.3.2:** `--up`, `-i`/`--interval`, `--version`, and service shortcuts such as `--https`, `--rdp`, and `--ssh`. Use `-p` with a port number instead (for example `-p 3389`). Use `taping about` instead of `--version`.

## Smart IPv4 range scans

A range changes only the final octet:

```powershell
taping range 192.168.1.10-20
```

The full-address form `192.168.1.10-192.168.1.20` is **not** supported.

Range ICMP checks are fast when a device answers immediately, but cautious about reporting `DOWN`:

1. First echo: up to **800 ms**.
2. If unanswered, retry after 250 ms with up to **1200 ms**.
3. If still unanswered, retry after 350 ms with up to **2000 ms**.
4. If still unanswered, retry after 500 ms with the full timeout (**4000 ms** by default).

The first successful response marks the host `UP`; no more attempts are sent to it. An initially missed reply that later succeeds appears as `recovered on attempt 2/4`, for example. The scan runs in passes: each pass probes all still-silent IPs in parallel (at most **64** at a time), then pauses briefly so ARP caches can fill. Output is printed in IP order once the scan finishes. A completely empty `/24` takes about 30 seconds. `range ... -p PORT` (TCP) is also parallel, without retries.

A single host (`taping 8.8.8.8`) uses the same idea on its first check: a lost first echo is retried (up to 3 attempts) instead of being reported as `DOWN`. Later checks with `-t` or `-c` send one echo each, so real packet loss stays visible.

A custom `-w` limits **each** retry's timeout. When `-c` or `-t` is used with a range, every round repeats the range checks. Each IP counts **once per round** in the final connection statistics, regardless of retries.

A `DOWN` result means there was no ICMP reply to the attempted checks; it does **not** prove that the device is powered off. Firewalls may block ICMP.

## ICMP, TCP and traceroute

Without `-p`, TAPING checks **ICMP Echo**. The `-p` option checks **TCP**, not UDP or SNMP:

```powershell
taping example.com
taping example.com -p 443
```

An ICMP-blocked website can still have an open TCP port.

Route tracing:

```powershell
taping trace 10.6.106.50
taping trace 10.6.106.50 -p 443
```

- **ICMP trace** runs the system's `tracert` (Windows) or `traceroute -I` (Linux). On Linux, install `traceroute` separately if needed (`sudo apt install traceroute`).
- **TCP trace** uses TTL-limited TCP connections and captures ICMP replies. It generally requires an **Administrator** terminal on Windows or **root/CAP_NET_RAW** on Linux. Some routers do not return their hop information, so `*`/`TIMEOUT` is not necessarily a broken route.
- TAPING uses **IPv4 only**.

On Windows, TAPING uses the native `IcmpSendEcho` API for ICMP ping, avoiding language-dependent parsing of `ping.exe` output. On Linux, it uses the system `ping` command.

## Installation

### Windows standalone (no Python needed)

TAPING always lives in the folder **`C:\taping`**. The installer puts it there and adds it to your user PATH (no administrator rights needed), so you can type `taping` in any CMD or PowerShell window. The commands below are identical in **CMD and PowerShell**; use whichever you like.

**1. Create the folder** `C:\taping` (File Explorer: open `C:`, *New folder*, name it `taping`), or run:

```
mkdir C:\taping
```

**2. Download `install.ps1`** from the [GitHub Releases page](https://github.com/HilaliAhmer/taping/releases/latest) (under *Assets*) and save it **in `C:\taping`**. You only need this one file; the installer downloads `taping-windows-x64.zip` and `SHA256SUMS` itself and checks the archive's SHA-256 hash before installing. Nothing is installed if the hash does not match. You can open `install.ps1` in Notepad first to read it.

**3. Run it:**

```
powershell -NoProfile -ExecutionPolicy Bypass -File C:\taping\install.ps1
```

If you saved `install.ps1` somewhere else, put its full path (in quotes) after `-File`, for example `-File "C:\Users\YourName\Downloads\install.ps1"`. TAPING is installed into `C:\taping` either way.

**4. Open a NEW CMD or PowerShell window** (windows that were already open do not see the new PATH) and run:

```
taping about
taping help
```

What the installer does besides copying `taping.exe`:

- Adds `C:\taping` to the front of your user PATH exactly once, without damaging the other entries, and tells Windows about the change.
- Removes the PATH entry and files of an older per-user install under `%LOCALAPPDATA%\Programs\taping`, if present.
- Warns you if another `taping.exe` (for example an old copy in another folder or a Python `Scripts` folder) would still run first. Check with `where.exe taping`.
- If `C:\taping` cannot be created on your PC (locked-down systems), it installs to `%LOCALAPPDATA%\Programs\taping` instead and says so.

**Updating:** run step 3 again. It replaces the old files with the newest release (close any running `taping` first). The installer cannot update to a release that has not been published yet.

For a **manual installation**, extract the ZIP so that `taping.exe` ends up at `C:\taping\taping.exe` (the ZIP contains a `taping` folder, so extracting it into `C:\` is enough) and add `C:\taping` to your PATH yourself.

### Python development install

Python **3.11+ is recommended** (the package still permits Python 3.9+, but older Python versions are no longer security-supported). Clone the repository, create a virtual environment and install the editable project:

```powershell
git clone https://github.com/HilaliAhmer/taping.git
cd taping
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e .
python -m taping.cli about
```

On Linux, create the environment with `python3 -m venv .venv`, activate with `source .venv/bin/activate` and run the same pip command. In source checkout, `python -m taping.cli ...` runs the modified `cli.py` directly.

## Updating and troubleshooting

- **Update standalone:** run the installer again (see *Windows standalone*, step 3).
- **Command not found:** open a **new** terminal window, then run `where.exe taping` (Windows) or `command -v taping` (Linux). Windows that were open during the installation do not see the new PATH.
- **Old version runs:** `where.exe taping` lists every `taping.exe` on your PATH in the order Windows uses them; the first one wins. The installer warns about this too. Delete or rename the old `taping.exe` that comes first (for example one in a Python `Scripts` folder). A standalone executable is independent of the Python source files you just edited.
- **The installer says it cannot copy files:** `taping` is still running (for example `taping 8.8.8.8 -t`). Close it and run the installer again.
- **TCP trace reports permission denied:** run an elevated Windows terminal or use root/CAP_NET_RAW on Linux. Network policy may still block raw socket capture.
- **ICMP says DOWN but TCP works:** try `taping example.com -p 443`; some destinations block ICMP.
- **Security software blocks the installer:** do not disable endpoint protections. Download the official release manually and request your security team's review.

## Exit codes

| Exit code | Meaning |
| ---: | --- |
| `0` | At least one check succeeded, or traced destination was confirmed |
| `1` | Invalid command, DNS/configuration issue, or execution failure |
| `2` | No checks succeeded, or trace could not confirm the destination |

## Uninstall

For the Windows standalone installation, run the installer with `-Uninstall`. It removes TAPING's files and its PATH entry (only TAPING's own files; `install.ps1` itself stays in `C:\taping` until you delete the folder):

```
powershell -NoProfile -ExecutionPolicy Bypass -File C:\taping\install.ps1 -Uninstall
```

For pip installs:

```powershell
python -m pip uninstall taping
```

## Acknowledgements

The TCP port ping mode (`taping HOST -p PORT`) was inspired by [paping](https://code.google.com/archive/p/paping/) by Mike Lovell (MIT License), a small tool that tests TCP ports the way `ping` tests hosts. TAPING is an independent project that goes further: ICMP ping, IPv4 range scans, and ICMP/TCP traceroute in one command.

## Project

- [Website](https://hilaliahmer.github.io/taping/) ([Türkçe](https://hilaliahmer.github.io/taping/tr/))
- [Development Guide](DEVELOPMENT.md)
- [Contributing](CONTRIBUTING.md)
- [Changelog](CHANGELOG.md)
- [License](LICENSE)

TAPING is developed by Selahattin Açıkgöz / HilaliAhmer. Copyright © 2026 Selahattin Açıkgöz. MIT License.
