/* @brief Exercise preinit label handling with simulated syscalls. */
#include <assert.h>
#include <stddef.h>
#include <string.h>

typedef unsigned long ulong;
typedef signed long slong;

static const char original[] = "u:object_r:vendor_file:s0";
static char stored[256];
static ulong stored_size;
static int failure;
static int mode_set;

/**
 * @brief Simulate changing file permissions.
 * @param n System call number.
 * @param fd File descriptor.
 * @param mode Requested permissions.
 * @return Zero on success or a negative error.
 */
static slong sc2(slong n, slong fd, slong mode)
{
    assert(n == 52 && fd == 2 && mode == 0644);
    if (failure == 1) return -1;
    mode_set = 1;
    return 0;
}

/**
 * @brief Simulate reading a security label.
 * @param n System call number.
 * @param fd File descriptor.
 * @param name Attribute name.
 * @param buffer Output buffer.
 * @param size Buffer capacity.
 * @return Attribute size or a negative error.
 */
static slong sc4(slong n, slong fd, slong name, slong buffer, slong size)
{
    assert(n == 10 && strcmp((const char *)name, "security.selinux") == 0);
    assert(fd == 1 || fd == 2);
    if (failure == 3) return -1;
    if (failure == 5) return size + 1;
    if (failure == 6) return 0;
    const char *value = fd == 1 ? original : stored;
    ulong length = fd == 1 ? sizeof(original) : stored_size;
    if (failure == 7 && fd == 2) --length;
    assert(length <= (ulong)size);
    memcpy((void *)buffer, value, length);
    if (failure == 4 && fd == 2) ((char *)buffer)[0] = 'X';
    return (slong)length;
}

/**
 * @brief Simulate writing a security label.
 * @param n System call number.
 * @param fd File descriptor.
 * @param name Attribute name.
 * @param buffer Attribute contents.
 * @param size Attribute size.
 * @param flags Write flags.
 * @return Zero on success or a negative error.
 */
static slong sc5(slong n, slong fd, slong name, slong buffer, slong size, slong flags)
{
    assert(n == 7 && fd == 2 && flags == 0);
    assert(strcmp((const char *)name, "security.selinux") == 0);
    if (failure == 2) return -1;
    assert(size > 0 && (ulong)size <= sizeof(stored));
    memcpy(stored, (const void *)buffer, (ulong)size);
    stored_size = (ulong)size;
    return 0;
}

#include "provider-label.h"

/**
 * @brief Verify success and each rejected metadata operation.
 * @return Zero when all assertions pass.
 */
int main(void)
{
    struct plc110_provider_label label;
    assert(plc110_read_provider_label(1, &label) == 0);
    assert(label.size == sizeof(original));
    assert(plc110_apply_provider_label(2, &label) == 0);
    assert(mode_set && stored_size == sizeof(original));
    assert(memcmp(stored, original, sizeof(original)) == 0);
    for (failure = 1; failure <= 7; ++failure) {
        if (failure == 3 || failure == 5 || failure == 6) {
            assert(plc110_read_provider_label(1, &label) != 0);
            assert(label.size == 0);
        } else {
            assert(plc110_apply_provider_label(2, &label) != 0);
        }
        if (failure == 3 || failure == 5 || failure == 6) {
            int saved = failure;
            failure = 0;
            assert(plc110_read_provider_label(1, &label) == 0);
            failure = saved;
        }
    }
    failure = 0;
    label.size = 0;
    assert(plc110_apply_provider_label(2, &label) != 0);
    label.size = sizeof(label.value) + 1;
    assert(plc110_apply_provider_label(2, &label) != 0);
    return 0;
}
