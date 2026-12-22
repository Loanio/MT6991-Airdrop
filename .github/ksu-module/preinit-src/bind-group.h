#ifndef PLC110_BIND_GROUP_H
#define PLC110_BIND_GROUP_H

/**
 * @brief A compressed provider and its vendor module target.
 */
struct plc110_bind_pair {
    const char *source;
    const char *target;
};

/**
 * @brief Bind a group, undoing completed binds in reverse order on failure.
 *
 * @param pairs Source and target paths.
 * @param count Number of pairs.
 * @param bind_provider Function that binds one provider.
 * @param unbind_provider Function that removes one bind.
 * @return Zero on success, -1 on bind failure, or -2 if rollback also fails.
 */
static int plc110_bind_group(const struct plc110_bind_pair *pairs, unsigned count,
                             int (*bind_provider)(const char *, const char *),
                             int (*unbind_provider)(const char *))
{
    unsigned done = 0;
    while (done < count) {
        if (bind_provider(pairs[done].source, pairs[done].target) != 0) {
            int result = -1;
            while (done) {
                --done;
                if (unbind_provider(pairs[done].target) != 0)
                    result = -2;
            }
            return result;
        }
        ++done;
    }
    return 0;
}

#endif
