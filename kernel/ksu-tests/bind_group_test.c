/* @brief Verify the provider group rolls back in reverse order. */
#include <assert.h>
#include <string.h>
#include "bind-group.h"

static const struct plc110_bind_pair pairs[] = {
    {"a.gz", "a"}, {"b.gz", "b"}, {"c.gz", "c"}
};
static unsigned bound;
static unsigned unbound;
static unsigned fail_at;
static int fail_rollback;

/**
 * @brief Simulate binding a provider.
 * @param source Compressed source name.
 * @param target Vendor target name.
 * @return Zero unless the selected bind fails.
 */
static int bind_one(const char *source, const char *target)
{
    assert(strcmp(source, pairs[bound].source) == 0);
    assert(strcmp(target, pairs[bound].target) == 0);
    if (bound == fail_at) return -1;
    ++bound;
    return 0;
}

/**
 * @brief Verify reverse-order rollback.
 * @param target Vendor target being restored.
 * @return Zero unless rollback failure is requested.
 */
static int unbind_one(const char *target)
{
    assert(bound > unbound);
    assert(strcmp(target, pairs[bound - 1 - unbound].target) == 0);
    ++unbound;
    return fail_rollback ? -1 : 0;
}

/**
 * @brief Exercise complete binding and all rollback positions.
 * @return Zero when all assertions pass.
 */
int main(void)
{
    fail_at = 3;
    assert(plc110_bind_group(pairs, 3, bind_one, unbind_one) == 0);
    assert(bound == 3 && unbound == 0);
    for (fail_at = 0; fail_at < 3; ++fail_at) {
        bound = unbound = 0;
        fail_rollback = 0;
        assert(plc110_bind_group(pairs, 3, bind_one, unbind_one) == -1);
        assert(bound == fail_at && unbound == fail_at);
        if (fail_at) {
            bound = unbound = 0;
            fail_rollback = 1;
            assert(plc110_bind_group(pairs, 3, bind_one, unbind_one) == -2);
            assert(bound == fail_at && unbound == fail_at);
        }
    }
    assert(plc110_bind_group(pairs, 0, bind_one, unbind_one) == 0);
    return 0;
}
