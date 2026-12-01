"""TAPING command-line interface: ICMP, TCP port checks and traceroute.

Copyright (c) 2026 Selahattin Açıkgöz. MIT License.
"""

import argparse
import ctypes
from ctypes import wintypes
from functools import lru_cache
import ipaddress
from concurrent.futures import ThreadPoolExecutor
import errno
from datetime import datetime
import os
import re
import select
import socket
import struct
import subprocess
import sys
import time

from taping import __version__


VERSION = __version__
AUTHOR = "Selahattin Acikgoz / HilaliAhmer"
REPOSITORY = "https://github.com/HilaliAhmer/taping"
DEFAULT_TIMEOUT_MS = 4000
DEFAULT_INTERVAL_MS = 1000
MAX_TRACE_HOPS = 30
MAX_TCP_PORT = 65535
MIN_TIMEOUT_MS = 100

# Retries exist because the first echo to a "cold" host is often lost (ARP
# resolution, rate limiting). A longer timeout cannot recover a lost packet,
# a retry can. Hosts that answer are never retried. The last probe gets the
# full -w timeout; None means "use -w".
#
# Single host: retried only on the first check of a run (warm-up). Later
# checks send one echo so real packet loss stays visible with -t / -c.
SINGLE_PROBE_TIMEOUTS_MS = (1000, 2000, None)
SINGLE_RETRY_DELAYS_MS = (250, 500)

# Range ICMP: probes run in whole passes. Pass 1 hits every IP in parallel,
# later passes only re-probe the IPs that stayed silent. The pause between
# passes lets ARP caches fill.
RANGE_PROBE_TIMEOUTS_MS = (800, 1200, 2000, None)
RANGE_RETRY_DELAYS_MS = (250, 350, 500)
RANGE_MAX_WORKERS = 64


class Colors:
    """Meaning of each color (used consistently in every output):

    GREEN   success / reachable / open       RED     failure / no reply / error
    YELLOW  headings, targets, warnings,     CYAN    measured values (times, counts)
            closed port (host answered)      MAGENTA TTL values
    BLUE    hop numbers                      GRAY    labels, timestamps, hints
    WHITE   descriptive text
    """
    RESET = "\033[0m"
    RED = "\033[91m"
    GREEN = "\033[92m"
    YELLOW = "\033[93m"
    BLUE = "\033[94m"
    MAGENTA = "\033[95m"
    CYAN = "\033[96m"
    WHITE = "\033[97m"
    GRAY = "\033[90m"


_WINDOWS_ANSI_ENABLED = False


def enable_console_colors():
    """Enable ANSI colors on Windows consoles without launching a shell.

    Colors are on by default, also when output is piped or redirected. Only if a
    real console refuses ANSI mode (very old Windows) are they switched off.
    """
    global _WINDOWS_ANSI_ENABLED
    if os.name != "nt":
        return
    try:
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.GetStdHandle.argtypes = [wintypes.DWORD]
        kernel.GetStdHandle.restype = wintypes.HANDLE
        kernel.GetConsoleMode.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        kernel.GetConsoleMode.restype = wintypes.BOOL
        kernel.SetConsoleMode.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel.SetConsoleMode.restype = wintypes.BOOL
        saw_console = enabled = False
        for std_handle in (-11, -12):  # STD_OUTPUT_HANDLE, STD_ERROR_HANDLE
            handle = kernel.GetStdHandle(std_handle & 0xFFFFFFFF)
            mode = wintypes.DWORD()
            if kernel.GetConsoleMode(handle, ctypes.byref(mode)):
                saw_console = True
                if kernel.SetConsoleMode(handle, mode.value | 0x0004):
                    enabled = True
        # No console at all (pipe/file): keep colors, the viewer decides.
        _WINDOWS_ANSI_ENABLED = enabled or not saw_console
    except (OSError, AttributeError):
        _WINDOWS_ANSI_ENABLED = False


def supports_color():
    if os.environ.get("NO_COLOR"):  # standard opt-out, set by the user only
        return False
    return os.name != "nt" or _WINDOWS_ANSI_ENABLED


def color(text, code):
    if not supports_color():
        return str(text)
    return f"{code}{text}{Colors.RESET}"


def print_error(message):
    print(color(message, Colors.RED), file=sys.stderr)


def print_warning(message):
    print(color(message, Colors.YELLOW), file=sys.stderr)


def timestamp_now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]


def show_about():
    def row(label, value, value_color=Colors.WHITE):
        return f"{color(f'{label}:', Colors.GRAY)} {color(value, value_color)}"

    print(f"{color('TAPING', Colors.GREEN)} {color(f'v{VERSION}', Colors.YELLOW)}")
    print(color("ICMP ping, TCP port test and traceroute.", Colors.CYAN))
    print()
    print(row("Author", AUTHOR))
    print(row("Project", REPOSITORY, Colors.CYAN))
    print(row("License", "MIT"))
    print(color("Copyright (c) 2026 Selahattin Acikgoz", Colors.GRAY))


def show_help():
    def heading(text):
        return color(text, Colors.YELLOW)

    def command(text):
        return "  " + color(text, Colors.GREEN)

    def option(flag, description):
        return f"  {color(f'{flag:<19}', Colors.CYAN)} {color(description, Colors.WHITE)}"

    def note(text):
        return "  " + color(text, Colors.GRAY)

    lines = [
        f"{color(f'taping v{VERSION}', Colors.GREEN)} "
        f"{color('- Ping, TCP port test and traceroute', Colors.CYAN)}",
        "",
        heading("Usage:"),
        command("taping <ip-or-hostname> [options]"),
        command("taping range <start-end> [options]"),
        command("taping trace <ip-or-hostname> [-p PORT] [-w MS]"),
        command("taping about"),
        "",
        heading("Options:"),
        option("-p, --port PORT", "Test a TCP port instead of ICMP (1-65535)"),
        option("-t, --loop", "Repeat until CTRL+C"),
        option("-w, --timeout MS", f"Timeout in milliseconds (default: {DEFAULT_TIMEOUT_MS})"),
        option("-c, --count COUNT", "Number of checks (default: 1)"),
        option("-?, -h, --help", "Show this help"),
        "",
        heading("Examples:"),
        command("taping 8.8.8.8"),
        command("taping google.com -t"),
        command("taping 8.8.8.8 -c 5 -w 2000"),
        command("taping google.com -p 443"),
        command("taping range 192.168.1.10-20"),
        command("taping range 192.168.1.10-20 -p 3389"),
        command("taping trace 8.8.8.8"),
        command("taping trace 10.6.106.50 -p 443"),
        "",
        heading("Notes:"),
        note("-p checks TCP (not UDP). Without -p, ping uses ICMP."),
        note("Lost echoes are retried: range ICMP up to 4 attempts per IP, a single host"),
        note("up to 3 attempts on its first check."),
        note("With -c/-t on a range, every round scans all IPs again; the final summary"),
        note("shows how many hosts answered in every round, in some rounds or never."),
        note("TCP traceroute requires Administrator on Windows (root/CAP_NET_RAW on Linux)."),
        note("IPv4 only. CTRL+C stops continuous ping."),
        note("Colors: green = ok, red = failed, yellow = closed/warning, cyan = values."),
    ]
    print("\n".join(lines))


def is_valid_ip(ip):
    try:
        ipaddress.IPv4Address(ip)
    except (ipaddress.AddressValueError, ValueError, TypeError):
        return False
    return True


def resolve_target(target):
    target = target.strip()
    if not target:
        raise ValueError("Target cannot be empty.")
    if is_valid_ip(target):
        return target
    if all(char.isdigit() or char == "." for char in target):
        raise ValueError(f"Invalid IPv4 address: {target}")
    try:
        results = socket.getaddrinfo(target, None, family=socket.AF_INET,
                                      type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise ValueError(f"Could not resolve hostname: {target}") from exc
    for result in results:
        ip = result[4][0]
        if is_valid_ip(ip):
            return ip
    raise ValueError(f"No IPv4 address found for hostname: {target}")


def format_target_display(target, ip):
    return target if target == ip else f"{target} [{ip}]"


def parse_range(value):
    match = re.fullmatch(r"([0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3})\.([0-9]{1,3})-([0-9]{1,3})", value)
    if not match:
        raise ValueError("Invalid range format. Example: taping range 192.168.1.10-20")
    prefix, start_text, end_text = match.groups()
    start, end = int(start_text), int(end_text)
    if start > end:
        raise ValueError("Range start cannot be greater than range end.")
    if start < 0 or end > 255:
        raise ValueError("Last octet must be between 0 and 255.")
    result = [f"{prefix}.{last}" for last in range(start, end + 1)]
    if not all(is_valid_ip(ip) for ip in result):
        raise ValueError("Invalid IP address in range.")
    return result


def parse_ttl(output):
    match = re.search(r"ttl[=\s:]+(\d+)", output, re.IGNORECASE)
    return int(match.group(1)) if match else None


def parse_time_ms(output):
    for pattern in (
        r"time[=<]\s*(\d+(?:\.\d+)?)\s*ms",
        r"süre[=<]\s*(\d+(?:\.\d+)?)\s*ms",
        r"temps[=<]\s*(\d+(?:\.\d+)?)\s*ms",
        r"zeit[=<]\s*(\d+(?:\.\d+)?)\s*ms",
        r"tiempo[=<]\s*(\d+(?:\.\d+)?)\s*ms",
        r"tempo[=<]\s*(\d+(?:\.\d+)?)\s*ms",
    ):
        match = re.search(pattern, output, re.IGNORECASE)
        if match:
            return float(match.group(1))
    if re.search(r"(?:time|süre|temps|zeit|tiempo|tempo)\s*<\s*1\s*ms", output, re.IGNORECASE):
        return 0.0
    return None


def format_ms(value):
    """Windows reports whole milliseconds, so an exact 0 means "under 1 ms"."""
    if value is None:
        return "n/a"
    return "<1ms" if value == 0 else f"{value:.2f}ms"


def new_stats():
    # "hosts" maps each range IP to [checks attempted, checks answered].
    return {"attempted": 0, "connected": 0, "failed": 0, "times": [], "hosts": {}}


def add_stats(stats, success, duration_ms, host=None):
    stats["attempted"] += 1
    if host is not None:
        entry = stats["hosts"].setdefault(host, [0, 0])
        entry[0] += 1
        entry[1] += 1 if success else 0
    if success:
        stats["connected"] += 1
        if duration_ms is not None:
            stats["times"].append(float(duration_ms))
    else:
        stats["failed"] += 1


def _label(text):
    return color(text, Colors.GRAY)


def _count_color(count, good_when_nonzero):
    """Green if the number is good news, red if bad, gray if zero."""
    if count == 0:
        return Colors.GRAY
    return Colors.GREEN if good_when_nonzero else Colors.RED


def print_range_summary(stats):
    """Range with several rounds: say how many *hosts* answered, not just checks."""
    hosts = stats["hosts"]
    if not hosts or max(entry[0] for entry in hosts.values()) < 2:
        return
    rounds = {entry[0] for entry in hosts.values()}
    always = sum(1 for tried, up in hosts.values() if up == tried)
    never = sum(1 for tried, up in hosts.values() if up == 0)
    sometimes = len(hosts) - always - never
    scope = f"{len(hosts)} hosts, {rounds.pop()} rounds" if len(rounds) == 1 else f"{len(hosts)} hosts"
    print()
    print(color(f"Range summary ({scope}):", Colors.YELLOW))
    print(f"        {_label('Answered in every round =')} "
          f"{color(always, _count_color(always, True))}, "
          f"{_label('In some rounds =')} "
          f"{color(sometimes, Colors.YELLOW if sometimes else Colors.GRAY)}, "
          f"{_label('Never =')} {color(never, _count_color(never, False))}")


def print_connection_statistics(stats):
    attempted, connected, failed = (stats[k] for k in ("attempted", "connected", "failed"))
    fail_percent = failed / attempted * 100 if attempted else 0
    times = stats["times"]
    hosts = stats["hosts"]
    print_range_summary(stats)
    attempts_hint = ""
    if hosts and max(entry[0] for entry in hosts.values()) > 1:
        rounds = {entry[0] for entry in hosts.values()}
        if len(rounds) == 1:
            attempts_hint = " " + color(f"({len(hosts)} hosts x {rounds.pop()} rounds)", Colors.GRAY)
    print()
    print(color("Connection statistics:", Colors.YELLOW))
    print(f"        {_label('Attempted =')} {color(attempted, Colors.CYAN)}{attempts_hint}, "
          f"{_label('Connected =')} {color(connected, _count_color(connected, True))}, "
          f"{_label('Failed =')} {color(failed, _count_color(failed, False))} "
          f"{color(f'({fail_percent:.2f}%)', _count_color(failed, False))}")
    print(color("Approximate connection times:", Colors.YELLOW))
    if times:
        low, high, mean = min(times), max(times), sum(times) / len(times)
        print(f"        {_label('Minimum =')} {color(format_ms(low), Colors.CYAN)}, "
              f"{_label('Maximum =')} {color(format_ms(high), Colors.CYAN)}, "
              f"{_label('Average =')} {color(format_ms(mean), Colors.CYAN)}")
    else:
        # No successful check: never print made-up zeros.
        print(f"        {_label('Minimum =')} {color('n/a', Colors.GRAY)}, "
              f"{_label('Maximum =')} {color('n/a', Colors.GRAY)}, "
              f"{_label('Average =')} {color('n/a', Colors.GRAY)}")


def status_color(status):
    """UP/OPEN green, CLOSED yellow (host answered, port closed), anything else red."""
    if status in ("UP", "OPEN"):
        return Colors.GREEN
    if status == "CLOSED":
        return Colors.YELLOW
    return Colors.RED


def print_result(target, status, message, successful=False):
    display_color = Colors.GREEN if successful else status_color(status)
    print(f"{color(timestamp_now(), Colors.GRAY)}  "
          f"{color(f'{target:<42}', display_color)} "
          f"{color(f'{status:<10}', display_color)} {message}")


ICMP_STATUS_TEXT = {
    11002: "Destination network unreachable",
    11003: "Destination host unreachable",
    11004: "Destination protocol unreachable",
    11005: "Destination port unreachable",
    11012: "Bad route",
    11013: "TTL expired in transit",
}


def icmp_status_text(code):
    """Readable text for a Windows IP_STATUS code, keeping the raw code visible."""
    return f"{ICMP_STATUS_TEXT.get(code, 'ICMP error')} (status {code})"


class _IpOptionInformation(ctypes.Structure):
    _fields_ = [
        ("Ttl", ctypes.c_ubyte),
        ("Tos", ctypes.c_ubyte),
        ("Flags", ctypes.c_ubyte),
        ("OptionsSize", ctypes.c_ubyte),
        ("OptionsData", ctypes.c_void_p),
    ]


class _IcmpEchoReply(ctypes.Structure):
    _fields_ = [
        ("Address", wintypes.ULONG),
        ("Status", wintypes.ULONG),
        ("RoundTripTime", wintypes.ULONG),
        ("DataSize", wintypes.USHORT),
        ("Reserved", wintypes.USHORT),
        ("Data", ctypes.c_void_p),
        ("Options", _IpOptionInformation),
    ]


@lru_cache(maxsize=1)
def _windows_icmp_api():
    """Load built-in Windows ICMP API (no external Python packages)."""
    library = ctypes.WinDLL("iphlpapi.dll", use_last_error=True)
    create = library.IcmpCreateFile
    create.restype = wintypes.HANDLE
    send = library.IcmpSendEcho
    send.argtypes = [
        wintypes.HANDLE, wintypes.ULONG, ctypes.c_void_p, wintypes.WORD,
        ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD,
    ]
    send.restype = wintypes.DWORD
    close = library.IcmpCloseHandle
    close.argtypes = [wintypes.HANDLE]
    close.restype = wintypes.BOOL
    return create, send, close


def _probe_icmp_windows(ip, timeout_ms):
    """ICMP via IcmpSendEcho: independent of Windows UI language/code page."""
    create, send, close = _windows_icmp_api()
    handle = create()
    if handle in (None, ctypes.c_void_p(-1).value):
        return "ERROR", None, None, "IcmpCreateFile failed"
    payload = ctypes.create_string_buffer(b"taping-ping")
    buffer = ctypes.create_string_buffer(
        ctypes.sizeof(_IcmpEchoReply) + len(payload) + 32
    )
    destination = int.from_bytes(socket.inet_aton(ip), sys.byteorder)
    try:
        count = send(
            handle, destination, ctypes.cast(payload, ctypes.c_void_p),
            len(payload) - 1, None, ctypes.cast(buffer, ctypes.c_void_p),
            len(buffer), timeout_ms,
        )
        if count:
            reply = ctypes.cast(buffer, ctypes.POINTER(_IcmpEchoReply)).contents
            if reply.Status == 0:  # IP_SUCCESS
                return "UP", float(reply.RoundTripTime), int(reply.Options.Ttl), ""
            return "DOWN", None, None, icmp_status_text(reply.Status)
        error = ctypes.get_last_error()
        if error in (0, 11010):  # IP_REQ_TIMED_OUT
            return "DOWN", None, None, "No reply"
        if error in ICMP_STATUS_TEXT:
            return "DOWN", None, None, icmp_status_text(error)
        return "ERROR", None, None, f"IcmpSendEcho failed (error {error})"
    finally:
        close(handle)


def probe_icmp(ip, timeout_ms):
    """Return (status, latency_ms, ttl, message), without printing."""
    if os.name == "nt":
        try:
            return _probe_icmp_windows(ip, timeout_ms)
        except (OSError, AttributeError) as exc:
            return "ERROR", None, None, f"Windows ICMP API error: {exc}"

    # Linux/other: rely on ping's exit status, not translated output strings.
    command = [
        "ping", "-4", "-n", "-c", "1", "-W",
        f"{timeout_ms / 1000:g}", ip,
    ]
    started = time.perf_counter()
    try:
        result = subprocess.run(
            command, capture_output=True, text=True, errors="replace",
            timeout=(timeout_ms / 1000) + 3,
        )
    except subprocess.TimeoutExpired:
        return "TIMEOUT", None, None, "Ping process timeout"
    except OSError as exc:
        return "ERROR", None, None, str(exc)
    if result.returncode == 0:
        output = result.stdout or ""
        latency = parse_time_ms(output)
        if latency is None:
            latency = round((time.perf_counter() - started) * 1000, 2)
        return "UP", latency, parse_ttl(output), ""
    return "DOWN", None, None, "No reply"


def show_icmp_probe_result(display_target, status, duration, ttl, message,
                           attempts=1, max_attempts=1):
    if status == "UP":
        detail = f"{_label('time=')}{color(format_ms(duration), Colors.CYAN)}"
        if ttl is not None:
            detail += f" {_label('TTL=')}{color(ttl, Colors.MAGENTA)}"
        if attempts > 1:
            note = f"(recovered on attempt {attempts}/{max_attempts})"
            detail += " " + color(note, Colors.YELLOW)
        print_result(display_target, "UP", detail, successful=True)
    else:
        detail = color(message, Colors.RED)
        if attempts > 1:
            detail += " " + color(f"(after {attempts} attempts)", Colors.GRAY)
        print_result(display_target, status, detail)


def _attempt_timeout(short_timeout, timeout_ms):
    return min(timeout_ms, short_timeout) if short_timeout else timeout_ms


def probe_icmp_with_retries(ip, timeout_ms, timeouts=SINGLE_PROBE_TIMEOUTS_MS,
                            delays=SINGLE_RETRY_DELAYS_MS):
    """Probe one IP up to len(timeouts) times, stopping at the first Echo Reply.

    Returns (status, latency_ms, ttl, message, attempts_used). Only failed
    attempts incur the small delay; an answering host returns immediately.
    """
    for index, short_timeout in enumerate(timeouts):
        if index:
            time.sleep(delays[index - 1] / 1000)
        status, duration, ttl, message = probe_icmp(ip, _attempt_timeout(short_timeout, timeout_ms))
        if status in ("UP", "ERROR"):
            return status, duration, ttl, message, index + 1
    return status, duration, ttl, message, len(timeouts)


def icmp_ping(ip, display_target, timeout_ms, retry=False):
    """One echo per ping; with retry=True, lost echoes are retried (warm-up)."""
    if retry:
        status, duration, ttl, message, attempts = probe_icmp_with_retries(ip, timeout_ms)
    else:
        status, duration, ttl, message = probe_icmp(ip, timeout_ms)
        attempts = 1
    show_icmp_probe_result(display_target, status, duration, ttl, message,
                           attempts, len(SINGLE_PROBE_TIMEOUTS_MS))
    return status == "UP", duration


def scan_icmp_range(ips, timeout_ms, workers=RANGE_MAX_WORKERS):
    """Probe many IPs in passes; return {ip: (status, ms, ttl, message, attempts)}.

    Every pass probes all still-silent IPs in parallel, then pauses so ARP
    caches can fill. UP/ERROR results are final immediately; whatever is
    still silent after the last pass is reported as is.
    """
    results = {}
    pending = list(ips)
    if not pending:
        return results
    last_pass = len(RANGE_PROBE_TIMEOUTS_MS) - 1
    with ThreadPoolExecutor(max_workers=max(1, min(workers, len(pending)))) as pool:
        for index, short_timeout in enumerate(RANGE_PROBE_TIMEOUTS_MS):
            if not pending:
                break
            if index:
                time.sleep(RANGE_RETRY_DELAYS_MS[index - 1] / 1000)
            effective = _attempt_timeout(short_timeout, timeout_ms)
            probes = list(pool.map(lambda ip: probe_icmp(ip, effective), pending))
            silent = []
            for ip, probe in zip(pending, probes):
                if probe[0] in ("UP", "ERROR") or index == last_pass:
                    results[ip] = (*probe, index + 1)
                else:
                    silent.append(ip)
            pending = silent
    return results


def probe_tcp(ip, port, timeout_ms):
    """Return (status, latency_ms, message) for one TCP connect, without printing."""
    started = time.perf_counter()
    try:
        with socket.create_connection((ip, port), timeout=timeout_ms / 1000):
            return "OPEN", round((time.perf_counter() - started) * 1000, 2), ""
    except socket.timeout:
        return "TIMEOUT", None, "Connection timed out"
    except ConnectionRefusedError:
        return "CLOSED", round((time.perf_counter() - started) * 1000, 2), ""
    except OSError as exc:
        return "ERROR", None, str(exc)


def show_tcp_probe_result(display_target, port, status, duration, message):
    """Print a TCP result; return (success, duration) for the statistics."""
    target = f"{display_target}:{port}"
    if status == "OPEN":
        detail = (f"{_label('time=')}{color(format_ms(duration), Colors.CYAN)} "
                  f"{_label('protocol=')}{color('TCP', Colors.GREEN)} "
                  f"{_label('port=')}{color(port, Colors.GREEN)}")
        print_result(target, "OPEN", detail, successful=True)
    elif status == "CLOSED":
        detail = (f"{color('Connection refused', Colors.YELLOW)} "
                  f"{_label('time=')}{color(format_ms(duration), Colors.CYAN)}")
        print_result(target, "CLOSED", detail)
    else:
        print_result(target, status, color(message, Colors.RED))
    return status == "OPEN", duration


def tcp_ping(ip, display_target, port, timeout_ms):
    status, duration, message = probe_tcp(ip, port, timeout_ms)
    return show_tcp_probe_result(display_target, port, status, duration, message)


def print_header(target_text, port):
    if port is None:
        print(f"{color('Pinging', Colors.CYAN)} {color(target_text, Colors.YELLOW)} "
              f"{color('using', Colors.CYAN)} {color('ICMP', Colors.GREEN)}{color(':', Colors.CYAN)}\n")
    else:
        print(f"{color('Connecting to', Colors.CYAN)} {color(target_text, Colors.YELLOW)} "
              f"{color('on', Colors.CYAN)} {color('TCP', Colors.GREEN)} "
              f"{color(port, Colors.GREEN)}{color(':', Colors.CYAN)}\n")



def trace_route(ip, display_target, port, timeout_ms):
    """Run native ICMP trace or TCP trace, returning a command success flag."""
    if port is None:
        return icmp_trace(ip, display_target, timeout_ms)
    return tcp_trace(ip, display_target, port, timeout_ms)


def icmp_trace(ip, display_target, timeout_ms):
    """Stream native traceroute; confirm the destination appears in a hop line."""
    if os.name == "nt":
        command = ["tracert", "-4", "-d", "-h", str(MAX_TRACE_HOPS),
                   "-w", str(timeout_ms), ip]
    else:
        command = ["traceroute", "-4", "-n", "-I", "-m", str(MAX_TRACE_HOPS),
                   "-w", str(timeout_ms / 1000), ip]
    try:
        found_destination = False
        seen_hop = False
        with subprocess.Popen(
            command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, errors="replace",
        ) as process:
            for line in process.stdout:
                is_hop = bool(re.match(r"^\s*\d+\s+", line))
                seen_hop = seen_hop or is_hop
                print(color_trace_line(line.rstrip("\r\n"), ip, is_hop, seen_hop), flush=True)
                # Do not count the command's heading (which contains the target).
                if is_hop and re.search(r"(?<![\d.])" + re.escape(ip) + r"(?![\d.])", line):
                    found_destination = True
            return_code = process.wait()
        if return_code != 0:
            print_error(f"Traceroute failed (exit code {return_code}).")
            return 1  # traceroute executable reported an execution error
        if found_destination:
            print(color("\nDestination reached.", Colors.GREEN))
            return 0
        print(color("\nDestination not confirmed in the trace output.", Colors.RED))
        return 2
    except FileNotFoundError:
        print_error("Traceroute command not found. Install the system traceroute utility.")
    except KeyboardInterrupt:
        print_warning("\nTrace interrupted.")
    except OSError as exc:
        print_error(f"Traceroute error: {exc}")
    return 1


def color_trace_line(line, destination_ip, is_hop, seen_hop):
    """Color one line of native tracert/traceroute output without changing its text.

    Hop lines: timeouts red, times green, the destination green, other routers cyan.
    Lines before the first hop (heading) are cyan; lines after it (summary) green.
    Decided by position, not by wording, so it works on any Windows language.
    """
    if not line.strip():
        return line
    if not is_hop:
        return color(line, Colors.GREEN if seen_hop else Colors.CYAN)
    line = re.sub(r"Request timed out\.?|\*", lambda m: color(m.group(0), Colors.RED), line)
    line = re.sub(r"<?\d+\s*ms", lambda m: color(m.group(0), Colors.GREEN), line)
    line = re.sub(
        r"(?<![\d.])(\d{1,3}(?:\.\d{1,3}){3})(?![\d.])",
        lambda m: color(m.group(1), Colors.GREEN if m.group(1) == destination_ip else Colors.CYAN),
        line,
    )
    return re.sub(r"^(\s*)(\d+)", lambda m: m.group(1) + color(m.group(2), Colors.BLUE), line, count=1)


def local_ipv4_for_destination(ip, port):
    """Find the local IPv4 chosen by the routing table (UDP connect sends no data)."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.connect((ip, port))
        return sock.getsockname()[0]


def open_icmp_receiver(local_ip):
    """Start capturing ICMP on Windows and Linux; caller must close receiver."""
    receiver = None
    try:
        if os.name == "nt":
            # A plain IPPROTO_ICMP receiver can miss Windows TTL-exceeded replies.
            # RCVALL captures the reply's IPv4 packet for strict probe matching.
            receiver = socket.socket(socket.AF_INET, socket.SOCK_RAW, socket.IPPROTO_IP)
            receiver.bind((local_ip, 0))
            receiver.ioctl(socket.SIO_RCVALL, socket.RCVALL_ON)
        else:
            receiver = socket.socket(socket.AF_INET, socket.SOCK_RAW, socket.IPPROTO_ICMP)
            receiver.bind((local_ip, 0))
        receiver.setblocking(False)
        return receiver
    except OSError:
        if receiver is not None:
            receiver.close()
        raise


def close_icmp_receiver(receiver):
    if receiver is None:
        return
    try:
        if os.name == "nt":
            receiver.ioctl(socket.SIO_RCVALL, socket.RCVALL_OFF)
    except OSError:
        pass
    finally:
        receiver.close()


def decode_icmp_reply(packet, destination_ip, source_port, destination_port):
    """Parse only ICMP errors containing *this exact TCP probe*.

    Returns (kind, code) or None. Verify IPv4 headers, protocol, destination,
    and embedded TCP ports to reject unrelated network traffic.
    """
    if len(packet) < 20 or packet[0] >> 4 != 4:
        return None
    outer_len = (packet[0] & 0x0F) * 4
    if outer_len < 20 or len(packet) < outer_len + 8 + 20 + 8:
        return None
    if packet[9] != socket.IPPROTO_ICMP:
        return None
    icmp_type, icmp_code = packet[outer_len], packet[outer_len + 1]
    if icmp_type not in (3, 11):
        return None
    embedded_start = outer_len + 8
    if packet[embedded_start] >> 4 != 4:
        return None
    embedded_len = (packet[embedded_start] & 0x0F) * 4
    if embedded_len < 20 or len(packet) < embedded_start + embedded_len + 4:
        return None
    if packet[embedded_start + 9] != socket.IPPROTO_TCP:
        return None
    if socket.inet_ntoa(packet[embedded_start + 16: embedded_start + 20]) != destination_ip:
        return None
    offset = embedded_start + embedded_len
    probe_source_port, probe_dest_port = struct.unpack_from("!HH", packet, offset)
    if probe_source_port != source_port or probe_dest_port != destination_port:
        return None
    if icmp_type == 11 and icmp_code == 0:
        return "TTL_EXCEEDED", icmp_code
    if icmp_type == 3:
        return "UNREACHABLE", icmp_code
    return None


def probe_tcp_hop(receiver, local_ip, destination_ip, destination_port, ttl, timeout_seconds):
    """One TCP connection attempt with a low TTL.

    Returns (hop_ip or None, rtt_ms or None, status).
    A TCP connection or refusal from the target means the target was reached.
    """
    start = time.perf_counter()
    deadline = start + timeout_seconds
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP) as probe:
        probe.setsockopt(socket.IPPROTO_IP, socket.IP_TTL, ttl)
        probe.bind((local_ip, 0))
        source_port = probe.getsockname()[1]
        probe.setblocking(False)
        result = probe.connect_ex((destination_ip, destination_port))
        if result == 0:
            return destination_ip, (time.perf_counter() - start) * 1000, "OPEN"
        if result in (errno.ECONNREFUSED, 10061):
            return destination_ip, (time.perf_counter() - start) * 1000, "CLOSED"
        in_progress = {errno.EINPROGRESS, errno.EWOULDBLOCK, errno.EALREADY, 10035, 10036, 10037}
        if result not in in_progress:
            return None, None, f"SOCKET_ERROR:{result}"

        watch_write = True
        while True:
            remaining = deadline - time.perf_counter()
            if remaining <= 0:
                return None, None, "TIMEOUT"
            # The TCP socket may be writable before a router's ICMP reply arrives.
            # For non-terminal SO_ERROR values, keep listening until timeout.
            readable, writable, _ = select.select(
                [receiver], [probe] if watch_write else [], [], remaining
            )
            if readable:
                try:
                    payload, sender = receiver.recvfrom(65535)
                except BlockingIOError:
                    continue
                decoded = decode_icmp_reply(payload, destination_ip, source_port, destination_port)
                if decoded is not None:
                    elapsed = round((time.perf_counter() - start) * 1000, 2)
                    kind, code = decoded
                    return sender[0], elapsed, kind if kind == "TTL_EXCEEDED" else f"UNREACHABLE:{code}"
            if writable:
                err = probe.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR)
                if err == 0:
                    elapsed = round((time.perf_counter() - start) * 1000, 2)
                    return destination_ip, elapsed, "OPEN"
                if err in (errno.ECONNREFUSED, 10061):
                    elapsed = round((time.perf_counter() - start) * 1000, 2)
                    return destination_ip, elapsed, "CLOSED"
                watch_write = False


def tcp_trace(ip, display_target, port, timeout_ms):
    print(f"{color('Tracing route to', Colors.CYAN)} {color(display_target, Colors.YELLOW)} "
          f"{color('using', Colors.CYAN)} {color(f'TCP/{port}', Colors.GREEN)} "
          f"{color(f'(max {MAX_TRACE_HOPS} hops):', Colors.CYAN)}\n")
    print(color("Hop  IP address          Time       Status", Colors.YELLOW))
    receiver = None
    try:
        local_ip = local_ipv4_for_destination(ip, port)
        receiver = open_icmp_receiver(local_ip)
        for hop in range(1, MAX_TRACE_HOPS + 1):
            address, rtt_ms, status = probe_tcp_hop(
                receiver, local_ip, ip, port, hop, timeout_ms / 1000
            )
            if status.startswith("SOCKET_ERROR:"):
                print_trace_hop(hop, None, None, status)
                return 1
            print_trace_hop(hop, address, rtt_ms, status)
            if status in ("OPEN", "CLOSED"):
                print(color(f"\nDestination reached (TCP/{port}: {status}).", Colors.GREEN))
                return 0
            if status.startswith("UNREACHABLE:"):
                print(color("\nNetwork reported destination unreachable.", Colors.RED))
                return 2
        print(color(f"\nDestination not confirmed within {MAX_TRACE_HOPS} hops.", Colors.RED))
        return 2
    except PermissionError:
        if os.name == "nt":
            print_error("TCP traceroute requires an Administrator terminal on Windows.")
        else:
            print_error("TCP traceroute requires root or CAP_NET_RAW on Linux.")
    except KeyboardInterrupt:
        print_warning("Trace interrupted.")
    except OSError as exc:
        print_error(f"TCP traceroute error: {exc}")
        if os.name == "nt":
            print_warning("Raw socket capture may be blocked by Windows or security policy.")
    finally:
        close_icmp_receiver(receiver)
    return 1


def print_trace_hop(hop, address, rtt_ms, status):
    """One TCP-trace row. Widths are padded before coloring so columns stay aligned."""
    if status == "TTL_EXCEEDED":
        status_code = Colors.CYAN  # a router on the way answered
    elif status == "OPEN":
        status_code = Colors.GREEN
    elif status == "CLOSED":
        status_code = Colors.YELLOW  # destination answered, port closed
    else:
        status_code = Colors.RED  # timeout, unreachable, socket error
    latency = f"{rtt_ms:.2f}ms" if rtt_ms is not None else "*"
    print(f"{color(f'{hop:<4}', Colors.BLUE)} "
          f"{color(f'{address or chr(42):<19}', Colors.CYAN if address else Colors.RED)} "
          f"{color(f'{latency:<10}', Colors.GREEN if rtt_ms is not None else Colors.RED)} "
          f"{color(status, status_code)}", flush=True)


class _TapingArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        print(color(self.format_usage().rstrip(), Colors.YELLOW), file=sys.stderr)
        print_error(f"taping: error: {message}")
        self.exit(1)


def build_parser():
    parser = _TapingArgumentParser(prog="taping", add_help=False, allow_abbrev=False)
    parser.add_argument("target", nargs="?")
    parser.add_argument("value", nargs="?")
    parser.add_argument("-?", "-h", "-help", "--help", action="store_true", dest="help_flag")
    parser.add_argument("-p", "--port", type=int)
    parser.add_argument("-w", "--timeout", type=int)
    parser.add_argument("-c", "--count", type=int, default=1)
    parser.add_argument("-t", "--loop", action="store_true")
    return parser


def wait_for_next_round(started_at):
    remaining = DEFAULT_INTERVAL_MS / 1000 - (time.perf_counter() - started_at)
    if remaining > 0:
        time.sleep(remaining)


def main(argv=None):
    enable_console_colors()
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code)

    if args.help_flag or args.target is None or args.target.lower() in ("help", "/?"):
        show_help()
        return 0
    if args.target.lower() == "about":
        if args.value:
            print_error(f"Unexpected value: {args.value}")
            return 1
        show_about()
        return 0
    if args.timeout is not None and args.timeout < MIN_TIMEOUT_MS:
        print_error("Timeout must be at least 100 ms.")
        return 1
    if args.count < 1:
        print_error("Count must be at least 1.")
        return 1
    if args.port is not None and not (1 <= args.port <= MAX_TCP_PORT):
        print_error("Port must be between 1 and 65535.")
        return 1
    timeout_ms = args.timeout if args.timeout is not None else DEFAULT_TIMEOUT_MS

    if args.target.lower() == "trace":
        if not args.value:
            print_error("Trace target is missing. Example: taping trace google.com -p 443")
            return 1
        if args.loop or args.count != 1:
            print_error("-t/--loop and -c are not supported in trace mode.")
            return 1
        try:
            ip = resolve_target(args.value)
        except ValueError as exc:
            print_error(f"DNS_FAILED: {exc}")
            return 1
        label = format_target_display(args.value, ip)
        return trace_route(ip, label, args.port, timeout_ms)

    is_range = args.target.lower() == "range"
    if is_range:
        if not args.value:
            print_error("Range is missing. Example: taping range 192.168.1.10-20")
            return 1
        try:
            raw_targets = parse_range(args.value)
        except ValueError as exc:
            print_error(str(exc))
            return 1
        header = args.value
    else:
        if args.value:
            print_error(f"Unexpected value: {args.value}")
            return 1
        raw_targets = [args.target]
        header = args.target

    stats = new_stats()
    resolved_targets = []
    try:
        for target in raw_targets:
            ip = resolve_target(target)
            resolved_targets.append((ip, format_target_display(target, ip)))
    except ValueError as exc:
        print_error(f"DNS_FAILED: {exc}")
        return 1

    if not is_range:
        header = resolved_targets[0][1]
    print_header(header, args.port)

    warmed_up = set()  # single hosts already checked once (retry only the first time)
    show_rounds = is_range and (args.loop or args.count > 1)
    round_number = 0

    def print_round_header():
        total = "" if args.loop else f"/{args.count}"
        if round_number > 1:
            print()
        print(color(f"Round {round_number}{total}", Colors.YELLOW))

    def print_round_summary(answered):
        down = len(resolved_targets) - answered
        print(f"{_label(f'Round {round_number}:')} "
              f"{_label('answered =')} {color(answered, _count_color(answered, True))}, "
              f"{_label('no answer =')} {color(down, _count_color(down, False))} "
              f"{_label(f'(of {len(resolved_targets)} hosts)')}")

    def run_round():
        nonlocal round_number
        round_number += 1
        if show_rounds:
            print_round_header()
        answered = 0

        if is_range and args.port is None:
            # Pass-based parallel scan; output stays in numeric IP order.
            results = scan_icmp_range([ip for ip, _ in resolved_targets], timeout_ms)
            for ip, label in resolved_targets:
                status, duration, ttl, message, attempts = results[ip]
                show_icmp_probe_result(label, status, duration, ttl, message,
                                       attempts, len(RANGE_PROBE_TIMEOUTS_MS))
                add_stats(stats, status == "UP", duration, host=ip)
                answered += status == "UP"
            if show_rounds:
                print_round_summary(answered)
            return

        if is_range:
            # TCP range: parallel connects; pool.map preserves IP order in output.
            workers = max(1, min(RANGE_MAX_WORKERS, len(resolved_targets)))
            with ThreadPoolExecutor(max_workers=workers) as pool:
                probes = pool.map(
                    lambda target: probe_tcp(target[0], args.port, timeout_ms),
                    resolved_targets,
                )
                for (ip, label), probe in zip(resolved_targets, probes):
                    success, duration = show_tcp_probe_result(label, args.port, *probe)
                    add_stats(stats, success, duration, host=ip)
                    answered += success
            if show_rounds:
                print_round_summary(answered)
            return

        for ip, label in resolved_targets:
            if args.port is None:
                success, duration = icmp_ping(ip, label, timeout_ms, retry=ip not in warmed_up)
                warmed_up.add(ip)
            else:
                success, duration = tcp_ping(ip, label, args.port, timeout_ms)
            add_stats(stats, success, duration)

    try:
        if args.loop:
            while True:
                round_started = time.perf_counter()
                run_round()
                wait_for_next_round(round_started)
        else:
            for index in range(args.count):
                round_started = time.perf_counter()
                run_round()
                if index < args.count - 1:
                    wait_for_next_round(round_started)
    except KeyboardInterrupt:
        print(f"\n{color('Break received. Stopping...', Colors.YELLOW)}")
    finally:
        print_connection_statistics(stats)
    return 0 if stats["connected"] else 2


if __name__ == "__main__":
    sys.exit(main())
