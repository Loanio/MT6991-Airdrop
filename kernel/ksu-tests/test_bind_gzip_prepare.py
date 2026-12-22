"""Run the real gzip preparation code with host syscall adapters and no mounts."""

import gzip
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / ".github/ksu-module/preinit-src"

# Translate the small Linux AArch64 syscall interface to host calls. Mounts and
# SELinux labels are simulated, so this test never modifies system paths.
PRELUDE = r"""
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>
enum { host_create = O_CREAT, host_excl = O_EXCL, host_trunc = O_TRUNC,
       host_nofollow = O_NOFOLLOW };
#undef O_RDONLY
#undef O_WRONLY
#undef O_CREAT
#undef O_EXCL
#undef O_NOFOLLOW
#undef O_TRUNC
#undef AT_FDCWD
#undef PROT_READ
#undef PROT_WRITE
#undef MAP_PRIVATE
#undef MAP_ANONYMOUS
#undef MAX_INPUT
#undef MAX_OUTPUT
"""

HOST = r"""
/**
 * @brief Redirect vendor and temporary paths into the test directory.
 * @param path Requested device path.
 * @param buffer Output path buffer.
 * @param size Capacity of the output buffer.
 * @return The redirected or original path.
 */
static const char *host_path(const char *path, char *buffer, size_t size)
{
    const char *root = getenv("PLC110_TEST_DIR");
    if (!root) return path;
    if (!strncmp(path, "/vendor_dlkm/lib/modules/", 25)) {
        snprintf(buffer, size, "%s/vendor.ko", root);
        return buffer;
    }
    if (!strncmp(path, "/dev/airdrop-", 13)) {
        snprintf(buffer, size, "%s/%s", root, strrchr(path, '/') + 1);
        return buffer;
    }
    return path;
}

/**
 * @brief Translate a preinit syscall into an isolated host operation.
 * @param n AArch64 syscall number.
 * @param a First argument.
 * @param b Second argument.
 * @param c Third argument.
 * @param d Fourth argument.
 * @param e Fifth argument.
 * @param f Sixth argument.
 * @return The result or a negative error number.
 */
static slong host_call(slong n, slong a, slong b, slong c, slong d, slong e, slong f)
{
    char path_buffer[1024];
    slong result;
    (void)e;
    (void)f;
    switch (n) {
    case 56: {
        const char *path = (const char *)b;
        if (!strcmp(path, "/sys/module/ccci_md_all")) return -ENOENT;
        path = host_path(path, path_buffer, sizeof(path_buffer));
        int flags = (c & 1) ? O_WRONLY : O_RDONLY;
        if (c & 64) flags |= host_create;
        if (c & 128) flags |= host_excl;
        if (c & 512) flags |= host_trunc;
        if (c & 0100000) flags |= host_nofollow;
        result = open(path, flags, (mode_t)d);
        break;
    }
    case 57: result = close(a); break;
    case 62: result = lseek(a, b, c); break;
    case 63: result = read(a, (void *)b, c); break;
    case 64: result = write(a, (const void *)b, c); break;
    case 10: {
        static const char label[] = "u:object_r:vendor_file:s0";
        if (d < (slong)sizeof(label)) return -ERANGE;
        memcpy((void *)c, label, sizeof(label));
        return sizeof(label);
    }
    case 7: return 0; /* simulated SELinux attribute */
    case 52: result = fchmod(a, b); break;
    case 82: result = fsync(a); break;
    case 35: {
        const char *path = host_path((const char *)b, path_buffer, sizeof(path_buffer));
        result = unlink(path);
        break;
    }
    case 40: {
        const char *root = getenv("PLC110_TEST_DIR");
        snprintf(path_buffer, sizeof(path_buffer), "%s/mounted", root);
        FILE *log = fopen(path_buffer, "w");
        if (!log) return -errno;
        fclose(log);
        return 0; /* Never issue a real mount. */
    }
    case 39: return 0;
    case 222: {
        void *p = mmap(NULL, b, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON, -1, 0);
        return p == MAP_FAILED ? -errno : (slong)p;
    }
    case 93: _exit(a);
    default: return -ENOSYS;
    }
    return result == -1 ? -errno : result;
}

/** @brief Forward a 1-argument syscall to the host adapter. */
static slong sc1(slong n, slong a) { return host_call(n, a, 0, 0, 0, 0, 0); }
/** @brief Forward a 2-argument syscall to the host adapter. */
static slong sc2(slong n, slong a, slong b) { return host_call(n, a, b, 0, 0, 0, 0); }
/** @brief Forward a 3-argument syscall to the host adapter. */
static slong sc3(slong n, slong a, slong b, slong c) { return host_call(n, a, b, c, 0, 0, 0); }
/** @brief Forward a 4-argument syscall to the host adapter. */
static slong sc4(slong n, slong a, slong b, slong c, slong d) { return host_call(n, a, b, c, d, 0, 0); }
/** @brief Forward a 5-argument syscall to the host adapter. */
static slong sc5(slong n, slong a, slong b, slong c, slong d, slong e) { return host_call(n, a, b, c, d, e, 0); }
/** @brief Forward a 6-argument syscall to the host adapter. */
static slong sc6(slong n, slong a, slong b, slong c, slong d, slong e, slong f) { return host_call(n, a, b, c, d, e, f); }
"""


@unittest.skipUnless(shutil.which("cc") and os.name == "posix", "requires a POSIX C compiler")
class BindGzipPrepareTest(unittest.TestCase):
    """Exercise actual inflate and preparation with isolated files."""

    @classmethod
    def setUpClass(cls):
        """Compile production preparation code with host syscall adapters."""
        cls.build = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.build.cleanup)
        root = Path(cls.build.name)
        source = (SRC / "bind-gzip.c").read_text()
        start = source.index("static inline slong sc1(")
        end = source.index("static ulong slen(", start)
        entry = source.rindex("__asm__(")
        (root / "helper.c").write_text(PRELUDE + source[:start] + HOST + source[end:entry])
        cls.executable = root / "helper"
        subprocess.run(["cc", "-std=gnu11", "-I", str(SRC), str(root / "helper.c"),
                        str(SRC / "puff.c"), "-o", str(cls.executable)], check=True)

    def setUp(self):
        """Create a vendor file and compressed payload in a temporary directory."""
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / "vendor.ko").write_bytes(b"stock")
        self.payload = bytes(range(256)) * 32
        self.compressed = self.root / "payload.gz"
        self.compressed.write_bytes(gzip.compress(self.payload, mtime=0))
        self.target = "/vendor_dlkm/lib/modules/cfg80211.ko"
        self.output = self.root / "airdrop-wondertap-cfg80211.ko"

    def run_helper(self, *args):
        """Run against the simulated filesystem and mount operation."""
        return subprocess.run([str(self.executable), *map(str, args)],
                              env=dict(os.environ, PLC110_TEST_DIR=str(self.root)),
                              capture_output=True, text=True, check=False)

    def test_prepare_writes_without_mounting(self):
        """The group can prepare a complete file without changing the mount."""
        result = self.run_helper("--prepare", self.compressed, self.target)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.output.read_bytes(), self.payload)
        self.assertFalse((self.root / "mounted").exists())
        self.assertEqual((self.root / "vendor.ko").read_bytes(), b"stock")

    def test_standalone_still_mounts(self):
        """The standalone helper retains its original binding behavior."""
        result = self.run_helper(self.compressed, self.target)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.root / "mounted").exists())

    def test_rejects_corruption_and_existing_output(self):
        """Reject bad payloads and preserve an existing temporary file."""
        self.compressed.write_bytes(b"bad gzip")
        self.assertNotEqual(self.run_helper("--prepare", self.compressed, self.target).returncode, 0)
        self.assertFalse(self.output.exists())
        self.compressed.write_bytes(gzip.compress(self.payload, mtime=0))
        self.output.write_bytes(b"existing")
        self.assertNotEqual(self.run_helper("--prepare", self.compressed, self.target).returncode, 0)
        self.assertEqual(self.output.read_bytes(), b"existing")
        self.assertFalse((self.root / "mounted").exists())

    def test_prepare_rejects_ccci(self):
        """The grouped preparation interface cannot prepare a CCCI provider."""
        result = self.run_helper("--prepare", self.compressed,
                                 "/vendor_dlkm/lib/modules/ccci_md_all.ko")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("restricted to WLAN", result.stderr)
        self.assertFalse((self.root / "mounted").exists())


if __name__ == "__main__":
    unittest.main()
