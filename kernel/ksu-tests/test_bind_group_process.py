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

# Map the ARM64 syscalls to host operations so the production control flow
# can be exercised on Linux and macOS without mounting any files.
HOST_CALLS = r"""
#include <errno.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

typedef signed long slong;

static slong host_call(slong n, slong a, slong b, slong c, slong d, slong e)
{
    slong result;
    static int clock_reads;
    (void)d;
    (void)e;
    switch (n) {
    case 39:
        fprintf(stderr, "unbind:%s\n", (const char *)a);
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
    case 167: return 0; /* PR_SET_PDEATHSIG is Linux-specific. */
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
    """Check child execution and rollback with simulated mount operations."""

    @classmethod
    def setUpClass(cls):
        """Compile the same process control code with host syscall adapters."""
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        root = Path(cls.temp.name)
        source = SOURCE.read_text()
        start = source.index("typedef signed long slong;")
        end = source.index("static const char *helper;", start)
        entry = source.rindex("__asm__(")
        # The boot guard has separate syscall tests. Keep this harness focused on child execution.
        guard_stub = "\nstatic int plc110_begin_boot_attempt(const char *stage) { (void)stage; return 0; }\n"
        adapted = source[:start] + HOST_CALLS + guard_stub + source[end:entry]
        (root / "bind-group.h").write_text(HEADER.read_text())
        (root / "group.c").write_text(adapted)
        cls.executable = root / "group"
        subprocess.run(["cc", "-std=gnu11", "-Wall", "-Wextra", "-Werror",
                        str(root / "group.c"), "-o", str(cls.executable)], check=True)
        cls.helper = root / "helper"
        cls.helper.write_text('#!/bin/sh\nprintf "bind:%s\\n" "$2"\n'
                              '[ "$2" != fail ] || exit 1\n'
                              '[ "$2" != slow ] || exec /bin/sleep 20\n')
        cls.helper.chmod(0o755)

    def run_group(self, targets, helper=None, env=None):
        """Run the group with test provider names."""
        args = [str(self.executable), str(helper or self.helper), "/stage"]
        for target in targets:
            args.extend(["source", target])
        return subprocess.run(args, capture_output=True, text=True, env=env, timeout=5)

    def test_children_execute_for_all_providers(self):
        """Each provider helper executes with the group as its parent."""
        result = self.run_group(["first", "second", "third"])
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout.splitlines(), ["bind:first", "bind:second", "bind:third"])

    def test_failure_unbinds_in_reverse_order(self):
        """A failed helper rolls back the successful providers in reverse order."""
        result = self.run_group(["first", "second", "fail"])
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout.splitlines(), ["bind:first", "bind:second", "bind:fail"])
        self.assertEqual([line for line in result.stderr.splitlines() if line.startswith("unbind:")],
                         ["unbind:second", "unbind:first"])

    def test_missing_helper_and_timeout(self):
        """Failed exec and an expired wait both stop the group."""
        self.assertEqual(self.run_group(["first", "second", "third"],
                                        helper=self.helper.parent / "missing").returncode, 1)
        env = dict(os.environ, PLC110_TEST_TIMEOUT="1")
        self.assertEqual(self.run_group(["slow", "second", "third"], env=env).returncode, 1)


if __name__ == "__main__":
    unittest.main()
