/* @brief Exercise the preinit boot guard with simulated syscalls. */
#include <assert.h>
#include <string.h>

typedef signed long slong;
static int failure;
static int opened;
static int closed;
static int synced;

/**
 * @brief Simulate opening the stage directory or its marker.
 * @param n System call number.
 * @param dir Directory descriptor.
 * @param path Path to open.
 * @param flags Open flags.
 * @param mode Creation permissions.
 * @return A simulated descriptor or negative error.
 */
static slong sc4(slong n, slong dir, slong path, slong flags, slong mode)
{
    assert(n == 56);
    if (dir == -100) {
        assert(strcmp((const char *)path, "/stage") == 0 && flags == (040000 | 0100000));
        if (failure == 1) return -1;
        ++opened;
        return 11;
    }
    assert(dir == 11 && strcmp((const char *)path, "boot-pending") == 0);
    assert(flags == (1 | 64 | 128 | 0100000) && mode == 0600);
    if (failure == 2) return -17;
    if (failure == 3) return -1;
    ++opened;
    return 12;
}

/**
 * @brief Simulate syncing or closing a descriptor.
 * @param n System call number.
 * @param fd Descriptor to sync or close.
 * @param unused Unused argument.
 * @return Zero on success or a negative error.
 */
static slong sc2(slong n, slong fd, slong unused)
{
    (void)unused;
    assert(fd == 11 || fd == 12);
    if (n == 82) {
        ++synced;
        if ((failure == 4 && fd == 12) || (failure == 6 && fd == 11)) return -1;
    } else {
        assert(n == 57);
        ++closed;
        if ((failure == 5 && fd == 12) || (failure == 7 && fd == 11)) return -1;
    }
    return 0;
}

#include "boot-guard.h"

/**
 * @brief Verify pending, failure and successful boot attempts.
 * @return Zero when all assertions pass.
 */
int main(void)
{
    assert(plc110_begin_boot_attempt("/stage") == 0);
    assert(opened == 2 && closed == 2 && synced == 2);
    for (failure = 1; failure <= 7; ++failure) {
        opened = closed = synced = 0;
        int result = plc110_begin_boot_attempt("/stage");
        assert(result == (failure == 2 ? 1 : -1));
        assert(opened == closed);
    }
    return 0;
}
