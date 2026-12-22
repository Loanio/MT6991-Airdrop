#ifndef PLC110_BOOT_GUARD_H
#define PLC110_BOOT_GUARD_H

/**
 * @brief Record an unconfirmed WLAN boot attempt in the provider stage.
 *
 * @param stage_directory Versioned metadata directory containing the payloads.
 * @return Zero after a durable marker is created, one for an existing marker,
 *         or minus one if the marker cannot be created safely.
 */
static int plc110_begin_boot_attempt(const char *stage_directory)
{
    static const char marker[] = "boot-pending";
    const slong at_fdcwd = -100;
    /* AArch64 Linux uses architecture-specific directory and no-follow flags. */
    const slong directory_flags = 040000 | 0100000; /* O_DIRECTORY | O_NOFOLLOW */
    const slong marker_flags = 1 | 64 | 128 | 0100000; /* O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW */
    slong directory = sc4(56, at_fdcwd, (slong)stage_directory, directory_flags, 0);
    if (directory < 0)
        return -1;
    slong fd = sc4(56, directory, (slong)marker, marker_flags, 0600);
    if (fd < 0) {
        sc2(57, directory, 0);
        return fd == -17 ? 1 : -1; /* EEXIST */
    }
    int result = 0;
    if (sc2(82, fd, 0) < 0)
        result = -1;
    if (sc2(57, fd, 0) < 0)
        result = -1;
    if (sc2(82, directory, 0) < 0)
        result = -1;
    if (sc2(57, directory, 0) < 0)
        result = -1;
    return result;
}

#endif
