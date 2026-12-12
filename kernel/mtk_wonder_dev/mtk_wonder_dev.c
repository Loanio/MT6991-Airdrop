// SPDX-License-Identifier: GPL-2.0
#include <linux/module.h>
#include <linux/platform_device.h>
#include <linux/component.h>
#include <linux/export.h>
#include <wonder/wondertap.h>

#define WONDER_DEV_NAME "mtk_airdrop_wonder_provider"

extern const struct wondertap_priv dhd_wonder_priv;

static struct platform_device *wonder_pdev;

static int wonder_provider_bind(struct device *master, struct device *parent, void *data)
{
	return 0;
}

static void wonder_provider_unbind(struct device *master, struct device *parent, void *data)
{
}

static const struct component_ops wonder_provider_component_ops = {
	.bind = wonder_provider_bind,
	.unbind = wonder_provider_unbind,
};

static int __init mtk_wonder_dev_init(void)
{
	int ret;

	wonder_pdev = platform_device_alloc(WONDER_DEV_NAME, PLATFORM_DEVID_NONE);
	if (!wonder_pdev)
		return -ENOMEM;

	ret = platform_device_add(wonder_pdev);
	if (ret) {
		platform_device_put(wonder_pdev);
		wonder_pdev = NULL;
		return ret;
	}

	platform_set_drvdata(wonder_pdev, (void *)&dhd_wonder_priv);

	/*
	 * The MTK vendor registers its WonderTap platform driver only after WON
	 * mode is enabled. Register the provider component here so Wonder can
	 * bind to the already-exported provider before starting its mac80211 HW.
	 */
	ret = component_add(&wonder_pdev->dev, &wonder_provider_component_ops);
	if (ret) {
		platform_device_unregister(wonder_pdev);
		wonder_pdev = NULL;
		return ret;
	}

	pr_info("mtk_wonder_dev: %s provider component ready, provider=%px\n",
		WONDER_DEV_NAME, &dhd_wonder_priv);
	return 0;
}

static void __exit mtk_wonder_dev_exit(void)
{
	if (wonder_pdev) {
		component_del(&wonder_pdev->dev, &wonder_provider_component_ops);
		platform_set_drvdata(wonder_pdev, NULL);
		platform_device_unregister(wonder_pdev);
		wonder_pdev = NULL;
	}
	pr_info("mtk_wonder_dev: removed\n");
}

module_init(mtk_wonder_dev_init);
module_exit(mtk_wonder_dev_exit);

MODULE_LICENSE("GPL");
MODULE_DESCRIPTION("MediaTek WonderTap provider component for Google Wonder");
