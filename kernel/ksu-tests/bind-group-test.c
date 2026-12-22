/**
 * @brief Exercise provider group rollback without mounting kernel modules.
 */
#include <assert.h>
#include <string.h>
#include "../../.github/ksu-module/preinit-src/bind-group.h"

static char events[64];
static unsigned position;
static int fail_bind;
static int fail_unbind;

/**
 * @brief Record a simulated provider operation.
 * @param action B for bind or U for unbind.
 * @param target Single-character provider index.
 */
static void record(char action, const char *target)
{
    assert(position + 2 < sizeof(events));
    events[position++] = action;
    events[position++] = target[0];
    events[position] = '\0';
}

/**
 * @brief Simulate binding a provider.
 * @param source Provider index.
 * @param target Target index.
 * @return Failure for the selected provider.
 */
static int bind_test(const char *source, const char *target)
{
    assert(strcmp(source, target) == 0);
    record('B', target);
    return target[0] - '0' == fail_bind ? -1 : 0;
}

/**
 * @brief Simulate removing a provider bind.
 * @param target Target index.
 * @return Failure for the selected provider.
 */
static int unbind_test(const char *target)
{
    record('U', target);
    return target[0] - '0' == fail_unbind ? -1 : 0;
}

/**
 * @brief Check the result and operation order for one scenario.
 * @param bind_failure Index to fail during binding, or -1.
 * @param unbind_failure Index to fail during rollback, or -1.
 * @param result Expected return value.
 * @param expected Expected operation sequence.
 */
static void check(int bind_failure, int unbind_failure, int result, const char *expected)
{
    const struct plc110_bind_pair pairs[] = {{"0", "0"}, {"1", "1"}, {"2", "2"}};
    position = 0;
    events[0] = '\0';
    fail_bind = bind_failure;
    fail_unbind = unbind_failure;
    assert(plc110_bind_group(pairs, 3, bind_test, unbind_test) == result);
    assert(strcmp(events, expected) == 0);
}

/**
 * @brief Verify successful binds and each rollback path.
 * @return Zero when every scenario passes.
 */
int main(void)
{
    check(-1, -1, 0, "B0B1B2");
    check(0, -1, -1, "B0");
    check(1, -1, -1, "B0B1U0");
    check(2, -1, -1, "B0B1B2U1U0");
    check(2, 1, -2, "B0B1B2U1U0");
    return 0;
}
