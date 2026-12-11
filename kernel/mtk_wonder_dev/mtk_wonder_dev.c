// SPDX-License-Identifier: GPL-2.0
#include <linux/module.h>
#include <linux/platform_device.h>
#include <linux/export.h>
#include <wonder/wondertap.h>

#define WONDER_DEV_NAME "vendor_wonder_dev"

extern const struct wondertap_priv dhd_wonder_priv;

static struct platform_device *wonder_pdev;
static unsigned long long wonder_priv;

void cnss_set_vendor_wonder_priv_data(void *priv)
{
	wonder_priv = (unsigned long long)(unsigned long)priv;
	pr_info("mtk_wonder_dev: vendor published priv %llx\\n", wonder_priv);
}
EXPORT_SYMBOL_GPL(cnss_set_vendor_wonder_priv_data);

static int __init mtk_wonder_dev_init(void)
{
	int ret;

	wonder_priv = (unsigned long long)(unsigned long)&dhd_wonder_priv;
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

	pr_info("mtk_wonder_dev: %s up, provider=%px\\n", WONDER_DEV_NAME, &dhd_wonder_priv);
	return 0;
}

static void __exit mtk_wonder_dev_exit(void)
{
	if (wonder_pdev) {
		platform_set_drvdata(wonder_pdev, NULL);
		platform_device_unregister(wonder_pdev);
		wonder_pdev = NULL;
	}
	pr_info("mtk_wonder_dev: removed\\n");
}

module_init(mtk_wonder_dev_init);
module_exit(mtk_wonder_dev_exit);

MODULE_LICENSE("GPL");
MODULE_DESCRIPTION("Platform device with a module-pinned MediaTek WonderTap provider");
