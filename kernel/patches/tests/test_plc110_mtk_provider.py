"""Check the PLC110 provider patch against a minimal pinned-source layout."""

import importlib.util
from pathlib import Path
import unittest

PATCH = Path(__file__).resolve().parents[1] / "plc110_mtk_provider.py"
spec = importlib.util.spec_from_file_location("plc110_mtk_provider", PATCH)
provider = importlib.util.module_from_spec(spec)
spec.loader.exec_module(provider)

SOURCE = r"""/*
 * No-DT product support.
 */
#define WONDER_PROVIDER_DEV_NAME "qcom,cnss-vendor-wlan-wonder"
static int wonder_master_bind(struct device *dev)
{
    struct wondertap_priv *wlan_priv;
    /*
     * DT product: the provider is the device referenced by the
     */
    if (!wlan_pdev)
        return -ENODEV;
    wlan_priv = platform_get_drvdata(wlan_pdev);
    if (!wlan_priv || !wlan_priv->wonder_ops)
        return -EINVAL;
}
static int wonder_probe(struct platform_device *pdev)
{
    struct device_node *provider_node;
    /*
     * Resolve the provider device this master will bind against.
     */
    /* Assign wondertap interface version */
    wonder_compare_dev, &wonder_provider);
    of_node_put(provider_node);
    ret = component_master_add_with_match(&pdev->dev, &wonder_comp_ops, match);
    if (ret) {
        dev_err(&pdev->dev, "%s(): Missing component\n", __func__);
        return -ENODEV;
    }
    return wonder_debugfs_init(wonder);
}
static const struct of_device_id wonder_dt_ids[] = {
};
static struct platform_driver wonder_driver = {
        .of_match_table = wonder_dt_ids,
};
static int __init wonder_init(void)
{
}
static void __exit wonder_exit(void)
{
}
""".replace("    ", "\t")


class MediaTekProviderTest(unittest.TestCase):
    """Verify exact provider selection and failure cleanup."""

    def test_media_tek_binding(self):
        """Select the exported MTK operations and omit device-tree matching."""
        result = provider.patch_main(SOURCE)
        self.assertIn('"mtk_airdrop_wonder_provider"', result)
        self.assertIn("wlan_priv = &dhd_wonder_priv;", result)
        self.assertIn("wonder_compare_dev, wonder_provider_name", result)
        self.assertIn("!strcmp(dev_name(dev), name)", result)
        for obsolete in ("qcom", "cnss", "of_match_table", "provider_node",
                         "platform_get_drvdata(wlan_pdev)"):
            self.assertNotIn(obsolete, result)

    def test_registration_failure_cleanup(self):
        """Release owned resources when registration or debugfs setup fails."""
        result = provider.patch_main(SOURCE)
        self.assertIn("platform_device_put(wonder_device);", result)
        self.assertIn("platform_device_unregister(wonder_device);", result)
        self.assertIn("component_master_del(&pdev->dev, &wonder_comp_ops);", result)
        self.assertIn("wonder_mac80211_exit();", result)

    def test_rejects_changed_upstream_layout(self):
        """Reject missing or ambiguous anchors before writing a source file."""
        for source in (SOURCE.replace("static int wonder_master_bind", "changed"),
                       SOURCE + "\nstatic void __exit wonder_exit(void)"):
            with self.subTest(source=source):
                with self.assertRaises(ValueError):
                    provider.patch_main(source)


if __name__ == "__main__":
    unittest.main()
