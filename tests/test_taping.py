"""Offline regression tests for TAPING v0.3.4."""

import contextlib
import ctypes
import io
import re
import socket
import struct
import sys

import pytest

from taping import cli


@pytest.fixture(autouse=True)
def _color_env_does_not_leak_into_tests(monkeypatch):
    """A NO_COLOR set in the developer's shell must not change what these tests see."""
    monkeypatch.delenv("NO_COLOR", raising=False)


ANSI = re.compile(r"\x1b\[[0-9;]*m")


def strip_ansi(text):
    return ANSI.sub("", text)


def invoke_raw(*args):
    """Run main() and return the raw output, color codes included."""
    stdout, stderr = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
        code = cli.main(list(args))
    return code, stdout.getvalue(), stderr.getvalue()


def invoke(*args):
    """Same as invoke_raw, but with color codes removed so text can be compared."""
    code, out, err = invoke_raw(*args)
    return code, strip_ansi(out), strip_ansi(err)


def assert_every_line_colored(text):
    for line in text.splitlines():
        if line.strip():
            assert ANSI.search(line), f"uncolored output line: {line!r}"


@pytest.mark.parametrize("address", ["127.0.0.1", "8.8.8.8", "192.168.100.254"])
def test_valid_ipv4(address):
    assert cli.is_valid_ip(address)


@pytest.mark.parametrize("address", [
    "1.2.3.²", "١.٢.٣.٤", "01.002.3.4", "256.1.1.1", "1.2.3", "a.b.c.d", "",
])
def test_invalid_ipv4(address):
    assert not cli.is_valid_ip(address)


def test_unicode_numeric_target_returns_input_error():
    code, output, error = invoke("1.2.3.²")
    assert code == 1
    assert output == ""
    assert "Invalid IPv4 address" in error


@pytest.mark.parametrize("value, expected", [
    ("192.168.1.10-12", ["192.168.1.10", "192.168.1.11", "192.168.1.12"]),
    ("10.138.70.151-151", ["10.138.70.151"]),
])
def test_range(value, expected):
    assert cli.parse_range(value) == expected


@pytest.mark.parametrize("value", [
    "192.168.1.20-10", "192.168.1.254-256", "192.168.333.1-3", "01.002.3.4-9",
    "192.168.1.10-192.168.1.20", "1.2.3.²-5",
])
def test_bad_range(value):
    with pytest.raises(ValueError):
        cli.parse_range(value)


@pytest.mark.parametrize("args", [
    ("127.0.0.1", "--https"), ("127.0.0.1", "--up"),
    ("127.0.0.1", "-i", "100"), ("--version",),
    ("127.0.0.1", "-c", "0"), ("127.0.0.1", "-p", "65536"),
    ("127.0.0.1", "-w", "50"),
])
def test_invalid_args_are_stderr_and_exit_one(args):
    code, out, err = invoke(*args)
    assert code == 1
    assert out == ""
    assert err.strip()


REPO_ROOT = __import__("pathlib").Path(__file__).resolve().parents[1]
INSTALLER = REPO_ROOT / "scripts" / "install.ps1"


def test_installer_uses_fixed_folder_and_safe_path_editing():
    text = INSTALLER.read_text(encoding="utf-8")
    assert text.isascii(), "keep install.ps1 ASCII-only: Windows PowerShell 5.1 reads BOM-less files as ANSI"
    assert "$PreferredDir = 'C:\\taping'" in text
    assert "param([switch]$Uninstall)" in text
    # PATH is written to the registry as REG_EXPAND_SZ; SetEnvironmentVariable would flatten %VARS%.
    assert "RegistryValueKind]::ExpandString" in text
    assert "SetEnvironmentVariable(" not in text  # (the comment explaining why is fine)
    assert "DoNotExpandEnvironmentNames" in text
    assert "SendMessageTimeout" in text  # broadcasts the environment change


def test_readme_install_steps_work_in_cmd_and_powershell():
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    section = readme.split("## Installation", 1)[1].split("### Python development install", 1)[0]
    assert "C:\\taping" in section
    assert "-File C:\\taping\\install.ps1" in section
    assert "$HOME" not in section and "cd " not in section, "PowerShell-only syntax breaks in cmd.exe"


@pytest.mark.skipif(sys.platform != "win32", reason="needs Windows PowerShell")
def test_installer_parses_in_windows_powershell():
    import subprocess
    command = (
        "$e = $null; [void][System.Management.Automation.Language.Parser]::ParseFile("
        f"'{INSTALLER}', [ref]$null, [ref]$e); if ($e.Count) {{ $e | ForEach-Object Message; exit 1 }}"
    )
    result = subprocess.run(["powershell.exe", "-NoProfile", "-Command", command],
                            capture_output=True, text=True, errors="replace")
    assert result.returncode == 0, result.stdout + result.stderr


DOCS = REPO_ROOT / "docs"
INSTALL_COMMAND = "powershell -NoProfile -ExecutionPolicy Bypass -File C:\\taping\\install.ps1"


PAGES = {"en": DOCS / "index.html", "tr": DOCS / "tr" / "index.html"}


def _site(lang="en"):
    from html.parser import HTMLParser

    class Collect(HTMLParser):
        def __init__(self):
            super().__init__()
            self.ids, self.anchors, self.resources = set(), [], []
            self.alternates, self.copy_commands, self.html_lang = {}, [], None

        def handle_starttag(self, tag, attrs):
            attrs = dict(attrs)
            if tag == "html":
                self.html_lang = attrs.get("lang")
            if "id" in attrs:
                self.ids.add(attrs["id"])
            if tag == "a" and attrs.get("href", "").startswith("#"):
                self.anchors.append(attrs["href"][1:])
            if tag == "button" and "data-copy" in attrs:
                self.copy_commands.append(attrs["data-copy"])
            if tag == "link" and attrs.get("rel") == "alternate" and attrs.get("hreflang"):
                self.alternates[attrs["hreflang"]] = attrs["href"]
            # Only links that make the browser LOAD something (not rel="canonical"/"alternate").
            if tag == "link" and attrs.get("href") and attrs.get("rel") in ("stylesheet", "preload", "icon"):
                self.resources.append(attrs["href"])
            if tag in ("script", "img") and attrs.get("src"):
                self.resources.append(attrs["src"])

    page = PAGES[lang].read_text(encoding="utf-8")
    parser = Collect()
    parser.feed(page)
    return page, parser


@pytest.mark.parametrize("lang", ["en", "tr"])
def test_website_files_exist_and_load_nothing_from_other_sites(lang):
    page, parsed = _site(lang)
    for name in ("index.html", "style.css", "app.js", "favicon.svg", ".nojekyll"):
        assert (DOCS / name).is_file(), name
    assert parsed.resources, "page should load its stylesheet and script"
    for resource in parsed.resources:
        assert "://" not in resource and not resource.startswith("//"), f"external resource: {resource}"
        assert (PAGES[lang].parent / resource).resolve().is_file(), f"missing file: {resource}"
    css = (DOCS / "style.css").read_text(encoding="utf-8")
    for font in re.findall(r'url\("([^"]+\.woff2)"\)', css):
        assert (DOCS / font).is_file(), f"missing font: {font}"
    assert "fonts.googleapis.com" not in page + css
    # The script may only talk to GitHub's public release API.
    script = (DOCS / "app.js").read_text(encoding="utf-8")
    assert set(re.findall(r"https?://([\w.-]+)", script)) <= {"api.github.com"}


def _covers(unicode_range, codepoint):
    for part in unicode_range.split(","):
        part = part.strip().upper().removeprefix("U+")
        low, _, high = part.partition("-")
        if int(low, 16) <= codepoint <= int(high or low, 16):
            return True
    return False


@pytest.mark.parametrize("lang", ["en", "tr"])
def test_website_has_a_social_preview_image(lang):
    import struct
    page, _ = _site(lang)
    site = "https://hilaliahmer.github.io/taping/"
    image = re.search(r'property="og:image" content="([^"]+)"', page).group(1)
    assert image.startswith(site), "og:image must be an absolute URL on the site"
    png = DOCS / image.removeprefix(site)
    assert png.is_file(), png
    data = png.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    width, height = struct.unpack(">II", data[16:24])
    assert (width, height) == (1200, 630), "social cards use 1200x630"
    assert len(data) < 1_000_000, "keep the preview image under 1 MB"
    assert f'content="{width}"' in page and f'content="{height}"' in page
    assert 'name="twitter:card" content="summary_large_image"' in page
    assert re.search(r'property="og:image:alt" content="[^"]{20,}"', page)
    # LinkedIn's Post Inspector warns about descriptions under 100 characters and about a missing author.
    description = re.search(r'property="og:description" content="([^"]+)"', page).group(1)
    assert 100 <= len(description) <= 300, len(description)
    assert 'name="author" content="Selahattin Açıkgöz"' in page


def test_website_fonts_cover_turkish_letters():
    css = (DOCS / "style.css").read_text(encoding="utf-8")
    turkish = [ord(ch) for ch in "ğĞşŞİıçÇöÖüÜ"]
    for family in ("Instrument Serif", "Instrument Sans", "IBM Plex Mono"):
        ranges = [
            re.search(r"unicode-range: ([^;]+);", line).group(1)
            for line in css.splitlines()
            if line.startswith("@font-face") and f'"{family}"' in line and "unicode-range" in line
        ]
        assert ranges, family
        for codepoint in turkish:
            assert any(_covers(r, codepoint) for r in ranges), f"{family} has no font file for {chr(codepoint)}"


@pytest.mark.parametrize("lang", ["en", "tr"])
def test_website_anchor_links_point_to_real_sections(lang):
    _, parsed = _site(lang)
    for anchor in parsed.anchors:
        assert anchor == "top" or anchor in parsed.ids, f"#{anchor} has no target"


@pytest.mark.parametrize("lang", ["en", "tr"])
def test_website_matches_the_current_release_and_readme(lang):
    page, _ = _site(lang)
    assert f"v{cli.VERSION}" in page, "update the version label (and hash) in docs/index.html and docs/tr/index.html"
    assert re.search(r'id="sha">[0-9a-f]{64}<', page)
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    assert INSTALL_COMMAND in page and INSTALL_COMMAND in readme, "install command must be identical everywhere"
    assert "paping" in page and "paping" in readme


def test_website_languages_are_consistent():
    en_page, en = _site("en")
    tr_page, tr = _site("tr")
    assert (en.html_lang, tr.html_lang) == ("en", "tr")
    # Same sections, same commands (commands are never translated), same hash.
    assert en.ids == tr.ids
    assert en.copy_commands == tr.copy_commands and en.copy_commands
    assert re.search(r'id="sha">([0-9a-f]{64})<', en_page).group(1) == re.search(r'id="sha">([0-9a-f]{64})<', tr_page).group(1)
    # hreflang pairs point at each other and at themselves.
    base = "https://hilaliahmer.github.io/taping/"
    for parsed in (en, tr):
        assert parsed.alternates == {"en": base, "tr": base + "tr/", "x-default": base}
    # Each page links to the other language by FILE name: a folder link ("tr/") shows a directory
    # listing when the page is opened straight from disk instead of through a web server.
    assert 'href="tr/index.html"' in en_page and 'href="../index.html"' in tr_page
    for page, parsed in ((en_page, en), (tr_page, tr)):
        assert not re.search(r'<a [^>]*href="(?:tr/|\.\./)"', page), "language links must name index.html"
    # The Turkish page really is Turkish (not an untranslated copy).
    for word in ("Kurulum", "Komutlar", "Nasıl çalışır", "Çıkış kodları", "Kopyala"):
        assert word in tr_page, word
    assert "Install" not in tr_page.split("<main", 1)[1].split("<script", 1)[0].replace("install.ps1", "")
    # The script knows both languages.
    script = (DOCS / "app.js").read_text(encoding="utf-8")
    assert "en: {" in script and "tr: {" in script and "Kopyalandı" in script


def test_website_script_is_valid_javascript():
    import shutil
    import subprocess
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    result = subprocess.run([node, "--check", str(DOCS / "app.js")], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_help_has_only_supported_flags():
    code, out, _ = invoke("help")
    assert code == 0
    for option in ("--loop", "--timeout", "--count", "--port"):
        assert option in out
    for removed in ("--rdp", "--up", "--interval", "--version"):
        assert removed not in out


def test_colors_stay_on_when_output_is_redirected(monkeypatch):
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.setattr(cli, "_WINDOWS_ANSI_ENABLED", True)
    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        cli.print_result("127.0.0.1", "UP", cli.color("1.00ms", cli.Colors.CYAN), True)
    assert "\x1b[" in output.getvalue()
    assert cli.supports_color() is True


def test_no_color_env_is_the_only_opt_out(monkeypatch):
    monkeypatch.setenv("NO_COLOR", "1")
    assert cli.supports_color() is False
    assert cli.color("x", cli.Colors.RED) == "x"


@pytest.mark.parametrize("args", [("help",), ("about",)])
def test_help_and_about_are_fully_colored(args):
    code, out, _ = invoke_raw(*args)
    assert code == 0
    assert_every_line_colored(out)


@pytest.mark.parametrize("args", [
    ("127.0.0.1", "-c", "0"), ("127.0.0.1", "--https"), ("range",),
    ("range", "10.0.0.9-1"), ("trace",), ("127.0.0.1", "-p", "70000"),
])
def test_error_messages_are_colored(args):
    code, out, err = invoke_raw(*args)
    assert code == 1
    assert_every_line_colored(err)


def test_range_run_output_is_fully_colored(monkeypatch):
    monkeypatch.setattr(cli, "probe_icmp", lambda ip, timeout: (
        ("UP", 0.0, 64, "") if ip.endswith((".10", ".11")) else DOWN))
    monkeypatch.setattr(cli.time, "sleep", lambda _: None)
    code, out, _ = invoke_raw("range", "192.168.1.10-13", "-c", "2")
    assert code == 0
    assert_every_line_colored(out)


def test_tcp_range_output_is_fully_colored(monkeypatch):
    monkeypatch.setattr(cli, "probe_tcp", lambda ip, port, timeout: (
        ("OPEN", 1.5, "") if ip.endswith(".10") else
        ("CLOSED", 2.0, "") if ip.endswith(".11") else ("TIMEOUT", None, "Connection timed out")))
    code, out, _ = invoke_raw("range", "192.168.1.10-12", "-p", "22")
    assert code == 0
    assert_every_line_colored(out)


def test_status_colors_are_logical():
    assert cli.status_color("UP") == cli.Colors.GREEN
    assert cli.status_color("OPEN") == cli.Colors.GREEN
    assert cli.status_color("CLOSED") == cli.Colors.YELLOW  # host answered
    for failed in ("DOWN", "TIMEOUT", "ERROR"):
        assert cli.status_color(failed) == cli.Colors.RED


def test_multi_round_range_explains_attempt_count(monkeypatch):
    monkeypatch.setattr(cli, "probe_icmp", lambda ip, timeout: (
        ("UP", 1.0, 64, "") if ip.endswith((".10", ".11")) else DOWN))
    monkeypatch.setattr(cli.time, "sleep", lambda _: None)
    code, out, _ = invoke("range", "192.168.1.10-13", "-c", "2")
    assert code == 0
    assert "Round 1/2" in out and "Round 2/2" in out
    assert "Round 1: answered = 2, no answer = 2 (of 4 hosts)" in out
    assert "Range summary (4 hosts, 2 rounds):" in out
    assert "Answered in every round = 2, In some rounds = 0, Never = 2" in out
    assert "Attempted = 8 (4 hosts x 2 rounds), Connected = 4, Failed = 4 (50.00%)" in out


def test_range_summary_counts_intermittent_hosts():
    stats = cli.new_stats()
    for ok in (True, True):
        cli.add_stats(stats, ok, 1.0, host="10.0.0.1")
    for ok in (True, False):
        cli.add_stats(stats, ok, 1.0, host="10.0.0.2")
    for ok in (False, False):
        cli.add_stats(stats, ok, None, host="10.0.0.3")
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        cli.print_connection_statistics(stats)
    text = strip_ansi(out.getvalue())
    assert "Answered in every round = 1, In some rounds = 1, Never = 1" in text
    assert "Attempted = 6 (3 hosts x 2 rounds), Connected = 3, Failed = 3" in text


def test_single_round_range_has_no_round_noise(monkeypatch):
    monkeypatch.setattr(cli, "probe_icmp", lambda ip, timeout: ("UP", 1.0, 64, ""))
    _, out, _ = invoke("range", "192.168.1.10-12")
    assert "Round" not in out and "Range summary" not in out
    assert "Attempted = 3, Connected = 3, Failed = 0 (0.00%)" in out


def test_statistics_show_na_instead_of_fake_zero_times(monkeypatch):
    monkeypatch.setattr(cli, "probe_icmp", lambda ip, timeout: DOWN)
    monkeypatch.setattr(cli.time, "sleep", lambda _: None)
    code, out, _ = invoke("10.0.0.5", "-w", "100")
    assert code == 2
    assert "Minimum = n/a, Maximum = n/a, Average = n/a" in out
    assert "0.00ms" not in out


def test_sub_millisecond_reply_is_shown_as_under_one_ms():
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        cli.show_icmp_probe_result("127.0.0.1", "UP", 0.0, 128, "")
    assert "time=<1ms" in strip_ansi(out.getvalue())


def test_icmp_status_codes_are_readable():
    assert cli.icmp_status_text(11003) == "Destination host unreachable (status 11003)"
    assert cli.icmp_status_text(99999) == "ICMP error (status 99999)"


def test_trace_hop_lines_are_colored_without_changing_text():
    hop = "  2    <1 ms    <1 ms    <1 ms  10.0.0.1"
    timeout = "  3     *        *        *     Request timed out."
    last = "  4    12 ms    11 ms    12 ms  8.8.8.8"
    for line in (hop, timeout, last):
        colored = cli.color_trace_line(line, "8.8.8.8", True, True)
        assert colored != line and strip_ansi(colored) == line
    assert cli.Colors.RED in cli.color_trace_line(timeout, "8.8.8.8", True, True)
    # destination is green, an intermediate router cyan
    assert f"{cli.Colors.GREEN}8.8.8.8" in cli.color_trace_line(last, "8.8.8.8", True, True)
    assert f"{cli.Colors.CYAN}10.0.0.1" in cli.color_trace_line(hop, "8.8.8.8", True, True)
    # heading before the first hop is cyan, summary after the last hop green
    assert cli.color_trace_line("Tracing route to x", "8.8.8.8", False, False).startswith(cli.Colors.CYAN)
    assert cli.color_trace_line("Trace complete.", "8.8.8.8", False, True).startswith(cli.Colors.GREEN)
    assert cli.color_trace_line("", "8.8.8.8", False, False) == ""


def test_tcp_trace_hop_row_is_colored_and_aligned():
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        cli.print_trace_hop(1, "10.0.0.1", 1.25, "TTL_EXCEEDED")
        cli.print_trace_hop(2, None, None, "TIMEOUT")
    first, second = out.getvalue().splitlines()
    assert_every_line_colored(first + "\n" + second)
    assert strip_ansi(first).startswith("1    10.0.0.1")
    assert len(strip_ansi(first).split("TTL_EXCEEDED")[0]) == len(strip_ansi(second).split("TIMEOUT")[0])


def test_native_icmp_reply_parsed_without_locale(monkeypatch):
    def fake_create():
        return 1

    def fake_send(handle, dst, payload, payload_len, opts, buffer, buffer_len, timeout):
        assert timeout == 4000
        reply = ctypes.cast(buffer, ctypes.POINTER(cli._IcmpEchoReply)).contents
        reply.Status = 0
        reply.RoundTripTime = 16
        reply.Options.Ttl = 116
        return 1

    closed = []
    monkeypatch.setattr(cli, "_windows_icmp_api", lambda: (fake_create, fake_send, closed.append))
    assert cli._probe_icmp_windows("8.8.8.8", 4000) == ("UP", 16.0, 116, "")
    assert closed == [1]


def test_native_icmp_host_unreachable_is_down_not_runtime_error(monkeypatch):
    def fake_send(*args):
        return 0
    monkeypatch.setattr(cli, "_windows_icmp_api", lambda: (lambda: 1, fake_send, lambda handle: None))
    monkeypatch.setattr(cli.ctypes, "get_last_error", lambda: 11003, raising=False)
    assert cli._probe_icmp_windows("8.8.8.8", 800)[0] == "DOWN"


DOWN = ("DOWN", None, None, "No reply")


def test_single_host_retry_recovers_and_stops_after_success(monkeypatch):
    tries = []
    answers = [DOWN, ("UP", 1.0, 126, "")]

    def fake_probe(ip, timeout):
        tries.append(timeout)
        return answers[len(tries) - 1]

    monkeypatch.setattr(cli, "probe_icmp", fake_probe)
    monkeypatch.setattr(cli.time, "sleep", lambda _: None)
    assert cli.probe_icmp_with_retries("10.0.0.5", 4000) == (*answers[-1], 2)
    assert tries == [1000, 2000]


def test_single_host_down_after_all_attempts(monkeypatch):
    tries = []
    monkeypatch.setattr(cli, "probe_icmp", lambda ip, timeout: (tries.append(timeout), DOWN)[1])
    monkeypatch.setattr(cli.time, "sleep", lambda _: None)
    assert cli.probe_icmp_with_retries("10.0.0.5", 4000) == (*DOWN, 3)
    assert tries == [1000, 2000, 4000]


def test_timeout_override_is_cap(monkeypatch):
    tries = []
    monkeypatch.setattr(cli, "probe_icmp", lambda ip, timeout: (tries.append(timeout), DOWN)[1])
    monkeypatch.setattr(cli.time, "sleep", lambda _: None)
    cli.probe_icmp_with_retries("127.0.0.1", 500)
    assert tries == [500, 500, 500]


def test_single_host_only_first_round_retries(monkeypatch):
    calls = []
    answers = iter([DOWN, ("UP", 1.0, 64, ""), DOWN])

    def fake_probe(ip, timeout):
        calls.append(timeout)
        return next(answers)

    monkeypatch.setattr(cli, "probe_icmp", fake_probe)
    monkeypatch.setattr(cli.time, "sleep", lambda _: None)
    code, out, _ = invoke("10.0.0.5", "-c", "2")
    assert code == 0
    assert "recovered on attempt 2/3" in out
    # Round 1: retried (1000, 2000). Round 2: exactly one echo with the full timeout.
    assert calls == [1000, 2000, 4000]
    assert "Attempted = 2, Connected = 1, Failed = 1" in out


def test_range_scan_retries_only_silent_hosts_in_passes(monkeypatch):
    seen = []  # (ip, timeout) in call order

    def fake_probe(ip, timeout):
        seen.append((ip, timeout))
        if ip.endswith(".10"):
            return "UP", 1.0, 64, ""
        if ip.endswith(".11") and timeout >= 1200:
            return "UP", 2.0, 64, ""  # answers on the second pass
        return DOWN

    monkeypatch.setattr(cli, "probe_icmp", fake_probe)
    monkeypatch.setattr(cli.time, "sleep", lambda _: None)
    ips = ["192.168.1.10", "192.168.1.11", "192.168.1.12"]
    results = cli.scan_icmp_range(ips, 4000, workers=1)
    assert results["192.168.1.10"] == ("UP", 1.0, 64, "", 1)
    assert results["192.168.1.11"] == ("UP", 2.0, 64, "", 2)
    assert results["192.168.1.12"] == (*DOWN, 4)
    assert [t for ip, t in seen if ip.endswith(".10")] == [800]
    assert [t for ip, t in seen if ip.endswith(".11")] == [800, 1200]
    assert [t for ip, t in seen if ip.endswith(".12")] == [800, 1200, 2000, 4000]


def test_range_scan_timeout_override_is_cap(monkeypatch):
    seen = []
    monkeypatch.setattr(cli, "probe_icmp", lambda ip, timeout: (seen.append(timeout), DOWN)[1])
    monkeypatch.setattr(cli.time, "sleep", lambda _: None)
    cli.scan_icmp_range(["127.0.0.1"], 500)
    assert seen == [500, 500, 500, 500]


def test_range_scan_error_is_final(monkeypatch):
    seen = []
    monkeypatch.setattr(cli, "probe_icmp", lambda ip, timeout: (
        seen.append(timeout), ("ERROR", None, None, "boom"))[1])
    monkeypatch.setattr(cli.time, "sleep", lambda _: None)
    assert cli.scan_icmp_range(["127.0.0.1"], 4000)["127.0.0.1"] == ("ERROR", None, None, "boom", 1)
    assert seen == [800]


def test_range_scan_empty():
    assert cli.scan_icmp_range([], 4000) == {}


def test_range_concurrency_preserves_output_order(monkeypatch):
    observed = []

    def fake_probe(ip, timeout):
        observed.append(ip)
        return "UP", 2.0, 64, ""

    monkeypatch.setattr(cli, "probe_icmp", fake_probe)
    code, out, _ = invoke("range", "192.168.1.10-13")
    assert code == 0
    positions = [out.index(f"192.168.1.{n}") for n in (10, 11, 12, 13)]
    assert positions == sorted(positions)
    assert "Attempted = 4" in out
    assert len(observed) == 4


def test_tcp_range_is_parallel_and_ordered(monkeypatch):
    def fake_probe(ip, port, timeout):
        if ip.endswith(".11"):
            return "CLOSED", 3.0, ""
        if ip.endswith(".12"):
            return "TIMEOUT", None, "Connection timed out"
        return "OPEN", 1.5, ""

    monkeypatch.setattr(cli, "probe_tcp", fake_probe)
    code, out, _ = invoke("range", "192.168.1.10-13", "-p", "3389")
    assert code == 0
    positions = [out.index(f"192.168.1.{n}:3389") for n in (10, 11, 12, 13)]
    assert positions == sorted(positions)
    assert "OPEN" in out and "CLOSED" in out and "TIMEOUT" in out
    assert "Attempted = 4, Connected = 2, Failed = 2" in out


def test_retry_notes_keep_colors(monkeypatch):
    monkeypatch.setattr(cli, "supports_color", lambda: True)
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        cli.show_icmp_probe_result("10.0.0.5", "UP", 1.0, 64, "", attempts=2, max_attempts=3)
    text = out.getvalue()
    assert cli.Colors.GREEN in text and cli.Colors.CYAN in text
    assert cli.Colors.YELLOW in text and "recovered on attempt 2/3" in text


def test_dns_failure_exit_one(monkeypatch):
    monkeypatch.setattr(cli.socket, "getaddrinfo", lambda *a, **k: (
        (_ for _ in ()).throw(socket.gaierror("not found"))
    ))
    code, out, err = invoke("invalidhost.example.invalid")
    assert code == 1
    assert out == ""
    assert "DNS_FAILED" in err


def test_trace_uses_status_from_handler(monkeypatch):
    args = []

    def fake_trace(*values):
        args.extend(values)
        return 2

    monkeypatch.setattr(cli, "trace_route", fake_trace)
    assert invoke("trace", "127.0.0.1", "-p", "443")[0] == 2
    assert args == ["127.0.0.1", "127.0.0.1", 443, 4000]


def _ipv4_header(proto, dest="127.0.0.1"):
    return (
        bytes([0x45, 0, 0, 0, 0, 0, 0, 0, 64, proto, 0, 0])
        + socket.inet_aton("192.168.1.1") + socket.inet_aton(dest)
    )


def test_tcp_icmp_reply_matches_ports_and_address():
    data = (
        _ipv4_header(socket.IPPROTO_ICMP)
        + struct.pack("!BBHI", 11, 0, 0, 0)
        + _ipv4_header(socket.IPPROTO_TCP, "10.6.106.50")
        + struct.pack("!HHI", 55555, 443, 0)
    )
    assert cli.decode_icmp_reply(data, "10.6.106.50", 55555, 443) == ("TTL_EXCEEDED", 0)
    assert cli.decode_icmp_reply(data, "10.6.106.51", 55555, 443) is None
    assert cli.decode_icmp_reply(data, "10.6.106.50", 55556, 443) is None
    assert cli.decode_icmp_reply(data[:30], "10.6.106.50", 55555, 443) is None


def test_icmp_trace_does_not_trust_zero_return_code_alone(monkeypatch):
    class FakeProcess:
        stdout = [
            "Tracing route to 10.6.106.50 using ICMP\n",
            " 1  10.138.100.254  1ms\n",
            "Trace complete\n",
        ]

        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def wait(self):
            return 0

    monkeypatch.setattr(cli.subprocess, "Popen", lambda *a, **kw: FakeProcess())
    assert cli.icmp_trace("10.6.106.50", "10.6.106.50", 4000) == 2


@pytest.mark.skipif(sys.platform != "linux", reason="Linux only smoke test")
def test_linux_ping_subprocess_error_is_clean(monkeypatch):
    def broken(*args, **kwargs):
        raise FileNotFoundError("ping not available")
    monkeypatch.setattr(cli.subprocess, "run", broken)
    assert cli.probe_icmp("127.0.0.1", 500)[0] == "ERROR"
