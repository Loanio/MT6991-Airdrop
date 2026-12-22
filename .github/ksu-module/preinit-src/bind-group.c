/*
 * @brief Bind the PLC110 WLAN provider set and roll back partial binds.
 *
 * This helper runs before Android userspace is available.
 */
#include "bind-group.h"

typedef signed long slong;

static inline slong sc2(slong n, slong a, slong b)
{
    register slong x0 __asm__("x0") = a;
    register slong x1 __asm__("x1") = b;
    register slong x8 __asm__("x8") = n;
    __asm__ volatile("svc 0" : "+r"(x0) : "r"(x1), "r"(x8) : "memory");
    return x0;
}

static inline slong sc3(slong n, slong a, slong b, slong c)
{
    register slong x0 __asm__("x0") = a;
    register slong x1 __asm__("x1") = b;
    register slong x2 __asm__("x2") = c;
    register slong x8 __asm__("x8") = n;
    __asm__ volatile("svc 0" : "+r"(x0) : "r"(x1), "r"(x2), "r"(x8) : "memory");
    return x0;
}

static inline slong sc4(slong n, slong a, slong b, slong c, slong d)
{
    register slong x0 __asm__("x0") = a;
    register slong x1 __asm__("x1") = b;
    register slong x2 __asm__("x2") = c;
    register slong x3 __asm__("x3") = d;
    register slong x8 __asm__("x8") = n;
    __asm__ volatile("svc 0" : "+r"(x0) : "r"(x1), "r"(x2), "r"(x3), "r"(x8) : "memory");
    return x0;
}

static inline slong sc5(slong n, slong a, slong b, slong c, slong d, slong e)
{
    register slong x0 __asm__("x0") = a;
    register slong x1 __asm__("x1") = b;
    register slong x2 __asm__("x2") = c;
    register slong x3 __asm__("x3") = d;
    register slong x4 __asm__("x4") = e;
    register slong x8 __asm__("x8") = n;
    __asm__ volatile("svc 0" : "+r"(x0) : "r"(x1), "r"(x2), "r"(x3), "r"(x4), "r"(x8) : "memory");
    return x0;
}

#include "boot-guard.h"
#include "provider-target.h"

#define PLC110_AT_FDCWD (-100)
#define PLC110_MS_BIND 4096

static const char *helper;

/**
 * @brief Prepare a WLAN provider with a bounded child wait.
 * @param source Compressed module path.
 * @param target Vendor module path.
 * @return Zero on success.
 */
static int prepare_provider(const char *source, const char *target)
{
    if (!plc110_wlan_temp_path(target))
        return -1;
    slong parent = sc2(172, 0, 0); /* getpid */
    slong pid = sc5(220, 17, 0, 0, 0, 0); /* clone with SIGCHLD */
    if (pid < 0)
        return -1;
    if (pid == 0) {
        char *args[] = {(char *)helper, (char *)"--prepare", (char *)source, (char *)target, 0};
        char *env[] = {0};
        sc2(167, 1, 9); /* prctl PR_SET_PDEATHSIG, SIGKILL */
        if (sc2(173, 0, 0) != parent)
            sc2(93, 1, 0);
        sc3(221, (slong)helper, (slong)args, (slong)env); /* execve */
        sc2(93, 127, 0);
        __builtin_unreachable();
    }
    struct { slong sec; slong nsec; } start, now, pause = {0, 50000000};
    int status = 0;
    if (sc2(113, 1, (slong)&start) < 0) {
        sc2(129, pid, 9);
        sc4(260, pid, (slong)&status, 0, 0);
        return -1;
    }
    for (;;) {
        slong result = sc4(260, pid, (slong)&status, 1, 0); /* wait4 WNOHANG */
        if (result == pid)
            return status == 0 ? 0 : -1;
        if (result < 0 && result != -4)
            return -1;
        if (sc2(113, 1, (slong)&now) < 0 || now.sec - start.sec >= 6) {
            sc2(129, pid, 9); /* kill */
            while (sc4(260, pid, (slong)&status, 0, 0) == -4) {}
            return -1;
        }
        sc2(101, (slong)&pause, 0); /* nanosleep */
    }
}

/**
 * @brief Bind a previously prepared WLAN provider.
 * @param source Compressed source path, already consumed during preparation.
 * @param target Vendor module path.
 * @return Zero when the bind succeeds.
 */
static int bind_provider(const char *source, const char *target)
{
    (void)source;
    const char *temporary = plc110_wlan_temp_path(target);
    if (!temporary)
        return -1;
    return sc5(40, (slong)temporary, (slong)target, (slong)"", PLC110_MS_BIND, 0) < 0 ? -1 : 0;
}

/**
 * @brief Remove an unmounted temporary WLAN provider.
 * @param target Vendor module path.
 */
static void discard_provider(const char *target)
{
    const char *temporary = plc110_wlan_temp_path(target);
    if (temporary)
        sc3(35, PLC110_AT_FDCWD, (slong)temporary, 0);
}

/**
 * @brief Remove a bind created by the group.
 * @param target Vendor module path.
 * @return Zero when the bind was removed.
 */
static int unbind_provider(const char *target)
{
    return sc2(39, (slong)target, 2) < 0 ? -1 : 0;
}

/**
 * @brief Bind the three requested WLAN modules.
 * @param argc Argument count.
 * @param argv Helper path, stage directory and three source and target pairs.
 * @return Zero after all binds succeed.
 */
int main(int argc, char **argv)
{
    if (argc != 9)
        return 2;
    helper = argv[1];
    int attempt = plc110_begin_boot_attempt(argv[2]);
    if (attempt != 0) {
        static const char pending[] = "bind-group: previous boot unconfirmed; leaving stock WLAN\n";
        static const char failed[] = "bind-group: could not record boot attempt; leaving stock WLAN\n";
        sc3(64, 2, (slong)(attempt > 0 ? pending : failed),
            attempt > 0 ? sizeof(pending) - 1 : sizeof(failed) - 1);
        return 1;
    }
    struct plc110_bind_pair pairs[] = {
        {argv[3], argv[4]}, {argv[5], argv[6]}, {argv[7], argv[8]}
    };
    /* Complete all potentially slow child work before changing any mount. */
    unsigned prepared = 0;
    while (prepared < 3) {
        if (prepare_provider(pairs[prepared].source, pairs[prepared].target) != 0) {
            static const char failed[] = "bind-group: WLAN preparation failed; no mounts made\n";
            while (prepared)
                discard_provider(pairs[--prepared].target);
            sc3(64, 2, (slong)failed, sizeof(failed) - 1);
            return 1;
        }
        ++prepared;
    }
    int result = plc110_bind_group(pairs, 3, bind_provider, unbind_provider);
    /* Keep files belonging to any mounts whose rollback failed. */
    if (result == -1)
        for (unsigned i = 0; i < prepared; ++i)
            discard_provider(pairs[i].target);
    if (result != 0) {
        static const char failed[] = "bind-group: WLAN binding failed; rollback completed\n";
        static const char rollback_failed[] = "bind-group: WLAN rollback failed; stock fallback requires reboot\n";
        if (result == -2)
            sc3(64, 2, (slong)rollback_failed, sizeof(rollback_failed) - 1);
        else
            sc3(64, 2, (slong)failed, sizeof(failed) - 1);
    }
    return result == 0 ? 0 : 1;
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
