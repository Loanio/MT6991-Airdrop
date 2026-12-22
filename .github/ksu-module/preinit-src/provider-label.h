#ifndef PLC110_PROVIDER_LABEL_H
#define PLC110_PROVIDER_LABEL_H

/**
 * @brief SELinux label copied from a vendor module before policy loading.
 */
struct plc110_provider_label {
    char value[256]; ///< Raw security.selinux attribute.
    ulong size; ///< Number of attribute bytes returned by the kernel.
};

/**
 * @brief Read the original vendor module's security label.
 *
 * @param fd Open vendor module.
 * @param label Destination for the label.
 * @return Zero when a nonempty label fits in the buffer.
 */
static int plc110_read_provider_label(slong fd, struct plc110_provider_label *label)
{
    static const char attribute[] = "security.selinux";
    slong size = sc4(10, fd, (slong)attribute, (slong)label->value, sizeof(label->value));
    if (size <= 0 || (ulong)size > sizeof(label->value)) {
        label->size = 0;
        return -1;
    }
    label->size = (ulong)size;
    return 0;
}

/**
 * @brief Apply and verify vendor module permissions and security label.
 *
 * @param fd Open temporary module.
 * @param label Label read from the original module.
 * @return Zero when the file is ready for binding.
 */
static int plc110_apply_provider_label(slong fd, const struct plc110_provider_label *label)
{
    static const char attribute[] = "security.selinux";
    struct plc110_provider_label actual;
    if (!label->size || label->size > sizeof(label->value))
        return -1;
    if (sc2(52, fd, 0644) < 0 ||
        sc5(7, fd, (slong)attribute, (slong)label->value, label->size, 0) < 0 ||
        plc110_read_provider_label(fd, &actual) != 0 ||
        actual.size != label->size)
        return -1;
    for (ulong i = 0; i < label->size; ++i)
        if (actual.value[i] != label->value[i])
            return -1;
    return 0;
}

#endif
