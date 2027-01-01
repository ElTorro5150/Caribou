"""Offline portal regressions, no systemd, browser, network or display required."""
from contextlib import nullcontext
import importlib.util
import ipaddress
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

HERE = Path(__file__).resolve().parent


def load(name):
    spec = importlib.util.spec_from_file_location(name, HERE / (name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, {"fcntl": Mock(), "pwd": Mock()}):
        spec.loader.exec_module(mod)
    return mod


class BrowserTests(unittest.TestCase):
    def setUp(self):
        self.browser = load("steveos-portal-browser")
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.session = Path(root.name)
        self.browser.SESSION = self.session
        self.browser.POLICY = self.browser.DISTRIBUTION_POLICY = HERE / "portal-firefox-policy.json"
        (self.session / "home").mkdir()
        (self.session / "gateway").write_text("192.0.2.1\n", encoding="ascii")

    def test_launch_esr_private_profile_once_and_keep_origin_visible(self):
        with patch.object(self.browser, "sign_in_url", return_value="http://network-test.debian.org/nm"):
            self.assertEqual(self.browser.firefox_argv(), [
                "/usr/bin/firefox-esr", "-profile", str(self.session / "home" / "firefox"),
                "-private-window", "http://network-test.debian.org/nm",
            ])
            with self.assertRaises(FileExistsError):
                self.browser.firefox_argv()

    def test_wrong_distribution_policy_fails_closed(self):
        self.browser.DISTRIBUTION_POLICY = self.session / "gateway"
        with self.assertRaises(RuntimeError):
            self.browser.firefox_argv()

    def test_starting_url_uses_real_network_and_never_old_test_address(self):
        (self.session / "ssid").write_text("Steve-Test-WiFi", encoding="ascii")
        with patch.object(subprocess, "run", return_value=Mock(returncode=0)):
            self.assertEqual(self.browser.sign_in_url(), "http://network-test.debian.org/nm")
        with patch.object(subprocess, "run", side_effect=subprocess.TimeoutExpired("getent", 4)):
            self.assertEqual(self.browser.sign_in_url(), "http://192.0.2.1/")
        (self.session / "gateway").write_text("192.0.2.1/path\n", encoding="ascii")
        with patch.object(subprocess, "run", return_value=Mock(returncode=2)):
            with self.assertRaises(ValueError):
                self.browser.sign_in_url()

    def test_online_requires_verified_https_and_204_without_following_redirects(self):
        for status in (200, 204, 301, 302, 403, 511, None):
            with patch.object(self.browser.http.client, "HTTPSConnection") as https:
                conn = https.return_value
                if status:
                    conn.getresponse.return_value = nullcontext(Mock(status=status))
                else:
                    conn.getresponse.side_effect = OSError
                self.assertIs(self.browser.online(), status == 204)
                https.assert_called_once_with("connectivitycheck.gstatic.com", timeout=3)
                conn.request.assert_called_once_with("GET", "/generate_204", headers={"Connection": "close"})
                conn.close.assert_called_once_with()

    def test_close_only_on_recovery_after_two_consecutive_successes(self):
        close = self.browser.Event()
        checks = [True, True, False, True, False, True, True]
        with patch.object(close, "wait"), patch.object(self.browser, "online", side_effect=checks) as probe:
            self.browser.watch_sign_in(close)
            self.assertEqual(probe.call_count, len(checks))
            self.assertTrue(close.is_set())

    def test_manual_close_stops_checking_even_if_wifi_never_recovers(self):
        close = self.browser.Event()
        with patch.object(close, "wait", side_effect=lambda _: close.set()), \
                patch.object(self.browser, "online", return_value=False) as probe:
            self.browser.watch_sign_in(close)
            probe.assert_called_once()

    def test_browser_exit_terminates_both_keyboard_and_window_manager(self):
        manager, keyboard, firefox = Mock(), Mock(), Mock()
        manager.poll.return_value = keyboard.poll.return_value = None
        firefox.poll.return_value = firefox.returncode = 0

        def launch(**kw):
            stub = Mock()
            if kw["target"] is self.browser.keyboard_controls:
                stub.start.side_effect = kw["args"][0].set
            return stub

        with patch.object(self.browser, "Thread", side_effect=launch), \
                patch.object(subprocess, "Popen", side_effect=[manager, keyboard, firefox]) as start, \
                patch.object(subprocess, "run", return_value=Mock(stdout="window id #")):
            self.assertEqual(self.browser.main(), 0)
            self.assertEqual(start.call_args_list[1].args[0][0], "/usr/bin/matchbox-keyboard")
            self.assertEqual(start.call_args_list[2].args[0][0], "/usr/bin/firefox-esr")
            self.assertEqual(start.call_args_list[2].kwargs["stderr"], subprocess.DEVNULL)
            manager.terminate.assert_called_once()
            keyboard.terminate.assert_called_once()

    def test_policy_and_unit_isolation(self):
        policy = json.loads(self.browser.POLICY.read_bytes())["policies"]
        self.assertTrue(policy["DisableSecurityBypass"]["InvalidCertificate"])
        self.assertEqual(policy["PrivateBrowsingModeAvailability"], 2)
        self.assertEqual(policy["DNSOverHTTPS"], {"Enabled": False, "Locked": True})
        self.assertEqual(policy["Proxy"], {"Mode": "none", "Locked": True})
        self.assertIn("file:///*", policy["WebsiteFilter"]["Block"])
        self.assertTrue(policy["DisableDeveloperTools"])
        for key in ("AllowFileSelectionDialogs", "PasswordManagerEnabled", "OfferToSaveLogins", "PrintingEnabled"):
            self.assertFalse(policy[key])
        unit = (HERE / "steveos-portal-browser.service").read_text()
        for expected in ("User=steve-portal", "NoNewPrivileges=yes", "ProtectSystem=strict",
                         "ProtectHome=tmpfs", "PrivateDevices=yes", "LimitCORE=0",
                         "ReadOnlyPaths=" + policy["DownloadDirectory"],
                         "ConditionPathExists=/run/steveos-portal/firewall-created",
                         "ConditionPathExists=/run/steveos-portal/routing-created",
                         "BindReadOnlyPaths=/run/steveos-portal/resolv.conf:/etc/resolv.conf"):
            self.assertIn(expected, unit.splitlines())
        self.assertNotIn("DISABLE_CONTENT_SANDBOX", unit)


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.portal = load("steveos-portal")
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.portal.RUN = Path(root.name)
        self.portal.CLAIM = self.portal.RUN / "display-claimed"
        self.portal.INSTALLING = self.portal.RUN / "installing"
        self.portal.TERMINAL = self.portal.RUN / "terminal"

    def test_block_busy_update_and_terminal(self):
        p = self.portal
        with patch.object(p.runpy, "run_path", return_value={"transaction": nullcontext}):
            for marker in (p.INSTALLING, p.TERMINAL):
                marker.touch()
                self.assertFalse(p.claim_display())
                self.assertFalse(p.CLAIM.exists())
                marker.unlink()
            self.assertTrue(p.claim_display())
            self.assertTrue(p.CLAIM.exists())

    def test_busy_transaction_never_stops_frame(self):
        p = self.portal
        lock = Mock(side_effect=BlockingIOError)
        with patch.object(p.runpy, "run_path", return_value={"transaction": lock}):
            self.assertFalse(p.claim_display())
            self.assertFalse(p.CLAIM.exists())

    def test_portal_traffic_bound_to_wifi_and_filtered(self):
        p = self.portal
        with patch.object(p, "call", return_value="") as call, \
                patch.object(Path, "read_text", return_value="hosts: files dns\n"):
            p.configure_network(999, ipaddress.IPv4Interface("192.0.2.25/24"),
                                ipaddress.IPv4Address("192.0.2.1"), [ipaddress.IPv4Address("192.0.2.2")])
            rules, = [c.kwargs["input"] for c in call.call_args_list if c.kwargs.get("input")]
            self.assertIn('meta skuid 999 oifname != "wlan0" drop', rules)
            self.assertIn("meta skuid 999 meta nfproto ipv6 drop", rules)
            self.assertIn("ip daddr { 192.0.2.2 } udp dport 53 accept", rules)
            self.assertIn("tcp dport { 80, 443, 2050, 8080, 8443 } accept", rules)
            self.assertIn("meta skuid 999 drop", rules)
            self.assertNotIn("5150", rules)
            self.assertIn("999-999", call.call_args_list[-1].args)
        self.assertEqual((p.RUN / "resolv.conf").read_text(), "nameserver 192.0.2.2\n")

    def test_cleanup_stops_browser_before_removing_routes_and_restarts_frame(self):
        p = self.portal
        for path in (p.CLAIM, p.RUN / "firewall-created", p.RUN / "routing-created"):
            path.touch()
        with patch.object(p, "call", return_value="running") as call, \
                patch("builtins.open", return_value=nullcontext(Mock())), patch.object(p, "fcntl"):
            p.cleanup()
            self.assertEqual(call.call_args_list[0].args, ("/usr/bin/systemctl", "stop", p.BROWSER))
            self.assertEqual(call.call_args_list[-1].args, ("/usr/bin/systemctl", "--no-block", "start", p.FRAME))
        self.assertEqual(list(p.RUN.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
