#!/usr/bin/env python3
"""Guard the Wonder SSR notifier when its virtual netdev is absent."""
from pathlib import Path
import sys

path = Path(sys.argv[1])
source = path.read_text()
old = "\t\t\tnetif_stop_queue(wonder->vdev);\n\t\t\tschedule_work(&wonder->pdev_down_work);"
new = (
    "\t\t\t{\n"
    "\t\t\t\tstruct net_device *vdev = READ_ONCE(wonder->vdev);\n"
    "\t\t\t\tif (vdev)\n"
    "\t\t\t\t\tnetif_stop_queue(vdev);\n"
    "\t\t\t\telse\n"
    "\t\t\t\t\twonder_info(\"Virtual device is absent during physical down; continuing recovery.\\n\");\n"
    "\t\t\t}\n"
    "\t\t\tschedule_work(&wonder->pdev_down_work);"
)
if source.count(old) != 1:
    raise SystemExit(f"Expected exactly one SSR queue-stop anchor in {path}")
path.write_text(source.replace(old, new, 1))
