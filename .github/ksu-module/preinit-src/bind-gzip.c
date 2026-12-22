typedef unsigned long ulong;
typedef signed long slong;
typedef unsigned char u8;
typedef unsigned int u32;
#define AT_FDCWD (-100)
#define O_RDONLY 0
#define O_WRONLY 1
#define O_CREAT 64
#define O_TRUNC 512
#define SEEK_SET 0
#define SEEK_END 2
#define PROT_READ 1
#define PROT_WRITE 2
#define MAP_PRIVATE 2
#define MAP_ANONYMOUS 32
#define MS_BIND 4096
#define MAX_INPUT (16UL * 1024UL * 1024UL)
#define MAX_OUTPUT (32UL * 1024UL * 1024UL)
static inline slong sc1(slong n, slong a) {
    register slong x0 __asm__("x0") = a;
    register slong x8 __asm__("x8") = n;
    __asm__ volatile("svc 0" : "+r"(x0) : "r"(x8) : "memory");
    return x0;
}
static inline slong sc2(slong n, slong a, slong b) {
    register slong x0 __asm__("x0") = a;
    register slong x1 __asm__("x1") = b;
    register slong x8 __asm__("x8") = n;
    __asm__ volatile("svc 0" : "+r"(x0) : "r"(x1), "r"(x8) : "memory");
    return x0;
}
static inline slong sc3(slong n, slong a, slong b, slong c) {
    register slong x0 __asm__("x0") = a;
    register slong x1 __asm__("x1") = b;
    register slong x2 __asm__("x2") = c;
    register slong x8 __asm__("x8") = n;
    __asm__ volatile("svc 0" : "+r"(x0) : "r"(x1), "r"(x2), "r"(x8) : "memory");
    return x0;
}
static inline slong sc4(slong n, slong a, slong b, slong c, slong d) {
    register slong x0 __asm__("x0") = a;
    register slong x1 __asm__("x1") = b;
    register slong x2 __asm__("x2") = c;
    register slong x3 __asm__("x3") = d;
    register slong x8 __asm__("x8") = n;
    __asm__ volatile("svc 0" : "+r"(x0) : "r"(x1), "r"(x2), "r"(x3), "r"(x8) : "memory");
    return x0;
}
static inline slong sc5(slong n, slong a, slong b, slong c, slong d, slong e) {
    register slong x0 __asm__("x0") = a;
    register slong x1 __asm__("x1") = b;
    register slong x2 __asm__("x2") = c;
    register slong x3 __asm__("x3") = d;
    register slong x4 __asm__("x4") = e;
    register slong x8 __asm__("x8") = n;
    __asm__ volatile("svc 0" : "+r"(x0) : "r"(x1), "r"(x2), "r"(x3), "r"(x4), "r"(x8) : "memory");
    return x0;
}
static inline slong sc6(slong n, slong a, slong b, slong c, slong d, slong e, slong f) {
    register slong x0 __asm__("x0") = a;
    register slong x1 __asm__("x1") = b;
    register slong x2 __asm__("x2") = c;
    register slong x3 __asm__("x3") = d;
    register slong x4 __asm__("x4") = e;
    register slong x5 __asm__("x5") = f;
    register slong x8 __asm__("x8") = n;
    __asm__ volatile("svc 0" : "+r"(x0) : "r"(x1), "r"(x2), "r"(x3), "r"(x4), "r"(x5), "r"(x8) : "memory");
    return x0;
}
static ulong slen(const char *s) {
    ulong n = 0;
    while (s[n]) n++;
    return n;
}
static void write_text(slong fd, const char *s) {
    ulong left = slen(s);
    while (left) {
        slong n = sc3(64, fd, (slong)s, left);
        if (n <= 0) return;
        s += n;
        left -= (ulong)n;
    }
}
static __attribute__((noreturn)) void stop(const char *message) {
    if (message) write_text(2, message);
    sc1(93, 1);
    __builtin_unreachable();
}
static void *map_rw(ulong size) {
    slong p = sc6(222, 0, size, PROT_READ | PROT_WRITE,
                  MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    return p < 0 ? (void *)0 : (void *)p;
}
static int read_exact(slong fd, u8 *buf, ulong size) {
    while (size) {
        slong n = sc3(63, fd, (slong)buf, size);
        if (n == -4) continue;
        if (n <= 0) return -1;
        buf += n;
        size -= (ulong)n;
    }
    return 0;
}
static int write_exact(slong fd, const u8 *buf, ulong size) {
    while (size) {
        slong n = sc3(64, fd, (slong)buf, size);
        if (n == -4) continue;
        if (n <= 0) return -1;
        buf += n;
        size -= (ulong)n;
    }
    return 0;
}
static u32 little32(const u8 *p) {
    return (u32)p[0] | ((u32)p[1] << 8) |
           ((u32)p[2] << 16) | ((u32)p[3] << 24);
}
static int ccci_ready(void) {
    static const char path[] = "/sys/module/ccci_md_all/parameters/airdrop_ccci_fix_ready";
    slong fd = sc4(56, AT_FDCWD, (slong)path, O_RDONLY, 0);
    if (fd < 0) return 0;
    char value[4] = {0};
    slong n = sc3(63, fd, (slong)value, sizeof(value));
    sc1(57, fd);
    return n > 0 && value[0] == 'Y';
}
static u32 crc_table[256];
static void make_crc_table(void) {
    for (u32 i = 0; i < 256; i++) {
        u32 c = i;
        for (u32 bit = 0; bit < 8; bit++)
            c = (c >> 1) ^ ((c & 1) ? 0xedb88320U : 0);
        crc_table[i] = c;
    }
}
static u32 crc32_bytes(const u8 *data, ulong size) {
    u32 crc = 0xffffffffU;
    for (ulong i = 0; i < size; i++)
        crc = crc_table[(crc ^ data[i]) & 255U] ^ (crc >> 8);
    return crc ^ 0xffffffffU;
}
int preinit_setjmp(int env[1]) {
    (void)env;
    return 0;
}
__attribute__((noreturn)) void preinit_longjmp(int env[1], int value) {
    (void)env;
    (void)value;
    stop("bind-gzip: invalid gzip deflate stream\n");
}
#include "puff.h"
static int text_equal(const char *a, const char *b) {
    while (*a && *b && *a == *b) {
        ++a;
        ++b;
    }
    return *a == 0 && *b == 0;
}
/**
 * @brief Select a temporary file for an allowed boot provider.
 *
 * @param target The vendor module path.
 * @return A temporary path, or null for an unsupported target.
 */
static const char *target_temp_path(const char *target) {
    const char *base = target;
    for (const char *p = target; *p; ++p)
        if (*p == '/') base = p + 1;
    if (text_equal(target, "/vendor_dlkm/lib/modules/ccci_md_all.ko"))
        return "/dev/airdrop-ccci-md-all.ko";
    if (text_equal(base, "cfg80211.ko"))
        return "/dev/airdrop-wondertap-cfg80211.ko";
    if (text_equal(base, "mac80211.ko"))
        return "/dev/airdrop-wondertap-mac80211.ko";
    if (text_equal(base, "wlan_drv_gen4m_6991_6653.ko"))
        return "/dev/airdrop-wondertap-wlan.ko";
    return 0;
}
/**
 * @brief Check whether this boot has bound the project CCCI provider.
 * @return One when the preinit marker exists.
 */
static int ccci_bound(void)
{
    slong fd = sc4(56, AT_FDCWD, (slong)"/dev/airdrop-ccci-bound-v104", O_RDONLY, 0);
    if (fd < 0)
        return 0;
    sc1(57, fd);
    return 1;
}

/**
 * @brief Mark the bound CCCI provider for the WLAN preinit check.
 * @return One when the marker was created.
 */
static int mark_ccci_bound(void)
{
    slong fd = sc4(56, AT_FDCWD, (slong)"/dev/airdrop-ccci-bound-v104",
                   O_WRONLY | O_CREAT | O_TRUNC, 0600);
    if (fd < 0)
        return 0;
    return sc1(57, fd) == 0;
}

/**
 * @brief Remove a failed CCCI bind so vendor init can use its original module.
 *
 * @param target Vendor module path.
 * @param temporary Decompressed module path.
 */
static void rollback_ccci_bind(const char *target, const char *temporary)
{
    if (sc2(39, (slong)target, 2) < 0)
        write_text(2, "bind-gzip: could not remove failed CCCI bind\n");
    sc3(35, AT_FDCWD, (slong)temporary, 0);
}
/**
 * @brief Bind a compressed project provider for the vendor boot loader.
 *
 * @param argc Argument count.
 * @param argv Source gzip and target module paths.
 * @return Zero after a successful bind or when the fixed CCCI provider is already loaded.
 */
int main(int argc, char **argv) {
    if (argc != 3)
        stop("bind-gzip: expected source.gz and target.ko\n");
    const char *temp_path = target_temp_path(argv[2]);
    if (!temp_path)
        stop("bind-gzip: unsupported WLAN provider target\n");
    int is_ccci = text_equal(argv[2], "/vendor_dlkm/lib/modules/ccci_md_all.ko");
    if (is_ccci) {
        /* Never replace the file behind a CCCI module that is already running. */
        slong loaded = sc4(56, AT_FDCWD, (slong)"/sys/module/ccci_md_all", O_RDONLY, 0);
        if (loaded >= 0) {
            sc1(57, loaded);
            if (ccci_ready())
                return 0;
            stop("bind-gzip: stock CCCI is already loaded; leaving it untouched\n");
        }
    }
    if (!is_ccci && !ccci_ready() && !ccci_bound())
        stop("bind-gzip: CCCI callback fix is not bound or ready\n");
    slong target = sc4(56, AT_FDCWD, (slong)argv[2], O_RDONLY, 0);
    if (target < 0)
        stop("bind-gzip: WLAN target path is unavailable\n");
    sc1(57, target);
    slong in_fd = sc4(56, AT_FDCWD, (slong)argv[1], O_RDONLY, 0);
    if (in_fd < 0)
        stop("bind-gzip: compressed WLAN payload is unavailable\n");
    slong end = sc3(62, in_fd, 0, SEEK_END);
    if (end < 18 || (ulong)end > MAX_INPUT || sc3(62, in_fd, 0, SEEK_SET) < 0)
        stop("bind-gzip: invalid compressed WLAN size\n");
    ulong input_size = (ulong)end;
    u8 *input = map_rw(input_size);
    if (!input || read_exact(in_fd, input, input_size))
        stop("bind-gzip: could not read compressed WLAN payload\n");
    sc1(57, in_fd);
    if (input[0] != 0x1f || input[1] != 0x8b || input[2] != 8 || input[3] != 0)
        stop("bind-gzip: unsupported gzip header\n");
    ulong deflate_size = input_size - 18;
    ulong output_size = little32(input + input_size - 4);
    if (!output_size || output_size > MAX_OUTPUT)
        stop("bind-gzip: invalid WLAN module size\n");
    u8 *output = map_rw(output_size);
    if (!output)
        stop("bind-gzip: could not allocate WLAN module buffer\n");
    make_crc_table();
    ulong actual_output = output_size;
    ulong actual_input = deflate_size;
    int result = puff(output, &actual_output, input + 10, &actual_input);
    if (result != 0 || actual_output != output_size || actual_input != deflate_size)
        stop("bind-gzip: WLAN inflate verification failed\n");
    if (crc32_bytes(output, output_size) != little32(input + input_size - 8))
        stop("bind-gzip: WLAN gzip CRC mismatch\n");
    slong out_fd = sc4(56, AT_FDCWD, (slong)temp_path,
                       O_WRONLY | O_CREAT | O_TRUNC, 0600);
    if (out_fd < 0 || write_exact(out_fd, output, output_size) ||
        sc1(82, out_fd) < 0 || sc1(57, out_fd) < 0) {
        if (out_fd >= 0) {
            sc1(57, out_fd);
            sc3(35, AT_FDCWD, (slong)temp_path, 0);
        }
        stop("bind-gzip: could not write decompressed WLAN module\n");
    }
    slong mounted = sc5(40, (slong)temp_path, (slong)argv[2],
                        (slong)"", MS_BIND, 0);
    if (mounted < 0) {
        sc3(35, AT_FDCWD, (slong)temp_path, 0);
        stop("bind-gzip: WLAN bind mount failed\n");
    }
    if (is_ccci) {
        /* Vendor init loads CCCI after its normal dependency sequence. */
        if (!mark_ccci_bound()) {
            rollback_ccci_bind(argv[2], temp_path);
            stop("bind-gzip: could not mark the bound CCCI provider\n");
        }
        write_text(1, "bind-gzip: CCCI provider bound for vendor loading\n");
    } else {
        write_text(1, "bind-gzip: A15 WLAN provider bound after CCCI binding check\n");
    }
    return 0;
}
__asm__(
    ".global _start\n"
    "_start:\n"
    "  ldr x0, [sp]\n"
    "  add x1, sp, #8\n"
    "  bl main\n"
    "  mov x8, #93\n"
    "  svc #0\n"
);
