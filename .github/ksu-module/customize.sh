#!/system/bin/sh

set_perm "$MODPATH/preinit/bin/bindmods" 0 0 0755 || abort "Could not set the preinit binder executable mode"
