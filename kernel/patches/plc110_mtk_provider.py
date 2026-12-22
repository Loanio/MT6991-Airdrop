"""Bind the pinned Wonder driver exclusively to the PLC110 MediaTek provider."""

from pathlib import Path
import sys


def replace_once(source: str, old: str, new: str) -> str:
    """Replace one pinned source fragment, rejecting unexpected revisions."""
    if source.count(old) != 1:
        raise ValueError(f"Expected one Wonder fragment: {old[:70]}")
    return source.replace(old, new, 1)


def replace_section(source: str, start: str, end: str, replacement: str) -> str:
    """Replace a uniquely bounded section of the pinned source."""
    if source.count(start) != 1 or source.count(end) != 1:
        raise ValueError(f"Expected unique Wonder section: {start[:70]}")
    begin = source.index(start)
    finish = source.index(end, begin)
    return source[:begin] + replacement + source[finish:]


def patch_main(source: str) -> str:
    """Use the MediaTek component and its exported operations for this device."""
    source = replace_section(
        source,
        "/*\n * No-DT product support.",
        "static int wonder_master_bind(struct device *dev)",
        """/* PLC110 uses the MediaTek provider registered by mtk_wonder_dev. */
#define WONDER_PROVIDER_DEV_NAME "mtk_airdrop_wonder_provider"

extern const struct wondertap_priv dhd_wonder_priv;
static char wonder_provider_name[] = WONDER_PROVIDER_DEV_NAME;

/**
 * @brief Match the exact MediaTek provider platform device name.
 * @param dev Platform device being considered.
 * @param data Expected provider name.
 * @return One when the names match.
 */
static int wonder_compare_dev(struct device *dev, void *data)
{
\tconst char *name = data;

\treturn dev_name(dev) && name && !strcmp(dev_name(dev), name);
}

/**
 * @brief Match the MediaTek provider during platform bus lookup.
 * @param dev Platform device being considered.
 * @param data Expected provider name.
 * @return One when the names match.
 */
static int wonder_bus_match_name(struct device *dev, const void *data)
{
\tconst char *name = data;

\treturn dev_name(dev) && name && !strcmp(dev_name(dev), name);
}

/**
 * @brief Find the MediaTek provider platform device.
 * @param name Exact platform device name.
 * @return A referenced platform device, or NULL when unavailable.
 */
static struct platform_device *wonder_find_provider_by_name(const char *name)
{
\tstruct device *dev;

\tdev = bus_find_device(&platform_bus_type, NULL, name, wonder_bus_match_name);
\treturn dev ? to_platform_device(dev) : NULL;
}

""",
    )
    source = replace_once(
        source,
        "\tstruct wondertap_priv *wlan_priv;",
        "\tconst struct wondertap_priv *wlan_priv;",
    )
    source = replace_section(
        source,
        "\t/*\n\t * DT product: the provider is the device referenced by the",
        "\tif (!wlan_pdev)",
        "\twlan_pdev = wonder_find_provider_by_name(WONDER_PROVIDER_DEV_NAME);\n",
    )
    source = replace_once(
        source,
        "\twlan_priv = platform_get_drvdata(wlan_pdev);",
        "\twlan_priv = &dhd_wonder_priv;",
    )
    source = replace_once(source, "\tstruct device_node *provider_node;\n", "")
    source = replace_section(
        source,
        "\t/*\n\t * Resolve the provider device this master will bind against.",
        "\t/* Assign wondertap interface version",
        """\t/* Match only the MediaTek provider component. */
\twondertap->wlan_node = NULL;

""",
    )
    source = replace_once(source, "\tof_node_put(provider_node);\n", "")
    source = replace_once(
        source,
        "\tif (!wlan_priv || !wlan_priv->wonder_ops)",
        "\tif (!wlan_priv->wonder_ops)",
    )
    source = replace_once(
        source, "wonder_compare_dev, &wonder_provider);",
        "wonder_compare_dev, wonder_provider_name);",
    )
    source = replace_section(
        source,
        "static const struct of_device_id wonder_dt_ids[] = {",
        "static struct platform_driver wonder_driver = {",
        "",
    )
    source = replace_once(source, "\t\t.of_match_table = wonder_dt_ids,\n", "")
    source = replace_once(
        source,
        """\tret = component_master_add_with_match(&pdev->dev, &wonder_comp_ops, match);
\tif (ret) {
\t\tdev_err(&pdev->dev, "%s(): Missing component\\n", __func__);
\t\treturn -ENODEV;
\t}
\treturn wonder_debugfs_init(wonder);""",
        """\tret = component_master_add_with_match(&pdev->dev, &wonder_comp_ops, match);
\tif (ret) {
\t\tdev_err(&pdev->dev, "%s(): Missing component\\n", __func__);
\t\twonder_mac80211_exit();
\t\treturn ret;
\t}
\tret = wonder_debugfs_init(wonder);
\tif (ret) {
\t\tcomponent_master_del(&pdev->dev, &wonder_comp_ops);
\t\twonder_mac80211_exit();
\t}
\treturn ret;""",
    )
    source = replace_section(
        source,
        "static int __init wonder_init(void)",
        "static void __exit wonder_exit(void)",
        """/**
 * @brief Register the PLC110 Wonder device and its platform driver.
 * @return Zero when both registrations succeed.
 */
static int __init wonder_init(void)
{
\tint ret;

\twonder_device = platform_device_alloc("wonder", PLATFORM_DEVID_NONE);
\tif (!wonder_device)
\t\treturn -ENOMEM;

\tret = platform_device_add(wonder_device);
\tif (ret) {
\t\tplatform_device_put(wonder_device);
\t\twonder_device = NULL;
\t\treturn ret;
\t}

\tret = platform_driver_register(&wonder_driver);
\tif (ret) {
\t\tplatform_device_unregister(wonder_device);
\t\twonder_device = NULL;
\t}
\treturn ret;
}

""",
    )
    return source


def main() -> None:
    """Patch the pinned Wonder main source before the kernel build."""
    path = Path(sys.argv[1])
    path.write_text(patch_main(path.read_text()))


if __name__ == "__main__":
    main()
