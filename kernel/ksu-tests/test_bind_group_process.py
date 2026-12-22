"""Exercise the preinit group process control with host POSIX calls."""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / ".github/ksu-module/preinit-src/bind-group.c"
HEADER = SOURCE.with_suffix(".h")
TARGET_HEADER = SOURCE.parent / "provider-target.h"
TARGETS = [
    "/vendor_dlkm/lib/modules/cfg80211.ko",
    "/vendor_dlkm/lib/modules/mac80211.ko",
    "/vendor_dlkm/lib/modules/wlan_drv_gen4m_6991_6653.ko",
]

# Map the ARM64 syscalls to host operations without mounting any files.
HOST_CALLS = r"""
#include <errno.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

typedef signed long slong;

static slong host_call(slong n, slong a, slong b, slong c, slong d, slong e)
{
    slong result;
    static int clock_reads;
    (void)e;
    switch (n) {
    case 35:
        fprintf(stderr, "unlink:%s\n", (const char *)b);
        return 0;
    case 39:
        fprintf(stderr, "unbind:%s\n", (const char *)a);
        return getenv("PLC110_TEST_UNBIND_FAIL") ? -EIO : 0;
    case 40:
        if (d != 4096) return -EINVAL;
        fprintf(stderr, "mount:%s\n", (const char *)b);
        if (getenv("PLC110_TEST_MOUNT_FAIL") &&
            !strcmp((const char *)b, getenv("PLC110_TEST_MOUNT_FAIL"))) return -EIO;
        return 0;
    case 64: result = write(a, (const void *)b, c); break;
    case 93: _exit(a);
    case 101: result = nanosleep((const struct timespec *)a, (struct timespec *)b); break;
    case 113:
        result = clock_gettime(CLOCK_MONOTONIC, (struct timespec *)b);
        if (!result && getenv("PLC110_TEST_TIMEOUT") && clock_reads++)
            ((struct timespec *)b)->tv_sec += 7;
        break;
    case 129: result = kill(a, b); break;
    case 167: return 0;
    case 172: return getpid();
    case 173: return getppid();
    case 220: result = fork(); break;
    case 221: result = execve((const char *)a, (char *const *)b, (char *const *)c); break;
    case 260: result = waitpid(a, (int *)b, c); break;
    default: return -ENOSYS;
    }
    return result == -1 ? -errno : result;
}

static slong sc2(slong n, slong a, slong b) { return host_call(n, a, b, 0, 0, 0); }
static slong sc3(slong n, slong a, slong b, slong c) { return host_call(n, a, b, c, 0, 0); }
static slong sc4(slong n, slong a, slong b, slong c, slong d) { return host_call(n, a, b, c, d, 0); }
static slong sc5(slong n, slong a, slong b, slong c, slong d, slong e) { return host_call(n, a, b, c, d, e); }

"""


@unittest.skipUnless(shutil.which("cc") and os.name == "posix", "requires a POSIX C compiler")
class BindGroupProcessTests(unittest.TestCase):
    """Check child preparation and parent-owned mount rollback."""

    @classmethod
    def setUpClass(cls):
        """Compile the same process control code with host syscall adapters."""
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        root = Path(cls.temp.name)
        source = SOURCE.read_text()
        start = source.index("typedef signed long slong;")
        end = source.index('#include "boot-guard.h"', start)
        entry = source.rindex("__asm__(")
        guard_stub = ("\nstatic int plc110_begin_boot_attempt(const char *stage) "
                      "{ (void)stage; return 0; }\n")
        remainder = source[end:entry].replace('#include "boot-guard.h"', "")
        adapted = source[:start] + HOST_CALLS + guard_stub + remainder
        (root / "bind-group.h").write_text(HEADER.read_text())
        (root / "provider-target.h").write_text(TARGET_HEADER.read_text())
        (root / "group.c").write_text(adapted)
        cls.executable = root / "group"
        subprocess.run(["cc", "-std=gnu11", "-Wall", "-Wextra", "-Werror",
                        str(root / "group.c"), "-o", str(cls.executable)], check=True)
        cls.helper = root / "helper"
        cls.helper.write_text('#!/bin/sh\n'
                              '[ "$1" = --prepare ] || exit 2\n'
                              'printf "prepare:%s\\n" "$3"\n'
                              '[ "$2" != fail ] || exit 1\n'
                              '[ "$2" != slow ] || exec /bin/sleep 20\n')
        cls.helper.chmod(0o755)

    def run_group(self, targets=None, helper=None, **variables):
        """Run the group against a simulated helper and mount syscalls."""
        args = [str(self.executable), str(helper or self.helper), "/stage"]
        for target in TARGETS if targets is None else targets:
            source = "source"
            if target == variables.get("PLC110_TEST_PREPARE_FAIL"):
                source = "fail"
            if variables.get("PLC110_TEST_SLOW") and target == TARGETS[0]:
                source = "slow"
            args.extend([source, target])
        return subprocess.run(args, capture_output=True, text=True,
                              env=dict(os.environ, **variables), timeout=5)

    def test_parent_mounts_after_preparation(self):
        """The helper prepares each file and only the group mounts it."""
        result = self.run_group()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), ["prepare:" + t for t in TARGETS])
        self.assertEqual(result.stderr.splitlines(), ["mount:" + t for t in TARGETS])

    def test_preparation_failure_never_mounts(self):
        """Every preparation failure leaves all vendor mounts untouched."""
        temporary = ["cfg80211", "mac80211", "wlan"]
        for index, target in enumerate(TARGETS):
            with self.subTest(target=target):
                result = self.run_group(PLC110_TEST_PREPARE_FAIL=target)
                self.assertEqual(result.returncode, 1)
                self.assertNotIn("mount:", result.stderr)
                self.assertNotIn("unbind:", result.stderr)
                self.assertEqual([line for line in result.stderr.splitlines() if line.startswith("unlink:")],
                                 ["unlink:/dev/airdrop-wondertap-" + name + ".ko"
                                  for name in reversed(temporary[:index])])

    def test_mount_failure_cleans_and_rolls_back(self):
        """Every failed mount reverses earlier mounts and removes prepared files."""
        for index, target in enumerate(TARGETS):
            with self.subTest(target=target):
                result = self.run_group(PLC110_TEST_MOUNT_FAIL=target)
                self.assertEqual(result.returncode, 1)
                lines = result.stderr.splitlines()
                self.assertEqual([line for line in lines if line.startswith("mount:")],
                                 ["mount:" + t for t in TARGETS[:index + 1]])
                self.assertEqual([line for line in lines if line.startswith("unbind:")],
                                 ["unbind:" + t for t in reversed(TARGETS[:index])])
                self.assertEqual(len([line for line in lines if line.startswith("unlink:")]), 3)

    def test_failed_unmount_reports_incomplete_rollback(self):
        """Report a failed rollback without deleting its still-mounted file."""
        result = self.run_group(PLC110_TEST_MOUNT_FAIL=TARGETS[1],
                                PLC110_TEST_UNBIND_FAIL="1")
        self.assertEqual(result.returncode, 1)
        self.assertIn("WLAN rollback failed", result.stderr)
        self.assertNotIn("unlink:/dev/airdrop-wondertap-cfg80211.ko", result.stderr)

    def test_missing_helper_and_timeout_never_mount(self):
        """A missing or timed-out helper cannot leave a mount behind."""
        for result in (self.run_group(helper=self.helper.parent / "missing"),
                       self.run_group(PLC110_TEST_TIMEOUT="1", PLC110_TEST_SLOW="1")):
            self.assertEqual(result.returncode, 1)
            self.assertNotIn("mount:", result.stderr)

    def test_rejects_ccci_and_unknown_targets(self):
        """The WLAN group cannot bind a CCCI or unrecognized provider."""
        for target in ("/vendor_dlkm/lib/modules/ccci_md_all.ko", "/unknown.ko"):
            result = self.run_group([target, *TARGETS[1:]])
            self.assertEqual(result.returncode, 1)
            self.assertNotIn("prepare:", result.stdout)
            self.assertNotIn("mount:", result.stderr)

    def test_prepare_mode_cannot_mount(self):
        """Keep the helper's preparation return ahead of its standalone mount."""
        source = (SOURCE.parent / "bind-gzip.c").read_text()
        self.assertLess(source.index("if (prepare_only)\n        return 0;"),
                        source.index("slong mounted = sc5(40"))
        self.assertIn("prepare_only && !plc110_wlan_temp_path(target_path)", source)


if __name__ == "__main__":
    unittest.main()
