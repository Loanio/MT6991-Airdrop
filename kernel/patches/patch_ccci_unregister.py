#!/usr/bin/env python3
from pathlib import Path
import sys


path = Path(sys.argv[1])
source = path.read_text()


def replace_once(old: str, new: str) -> None:
    global source
    count = source.count(old)
    if count != 1:
        raise SystemExit(f"Expected one patch anchor, found {count}: {old[:80]!r}")
    source = source.replace(old, new, 1)


replace_once(
    "#include <linux/module.h>\n",
    "#include <linux/module.h>\n#include <linux/srcu.h>\n",
)
replace_once(
    "\tvoid (*callback)(enum MD_STATE old_state, enum MD_STATE new_state);",
    "\tvoid (__rcu *callback)(enum MD_STATE old_state, enum MD_STATE new_state);",
)
replace_once(
    "static spinlock_t state_broadcase_lock;\n",
    "static spinlock_t state_broadcase_lock;\n"
    "DEFINE_SRCU(md_state_callback_srcu);\n",
)
replace_once(
    "DEFINE_SRCU(md_state_callback_srcu);\n",
    "DEFINE_SRCU(md_state_callback_srcu);\n"
    "static bool airdrop_ccci_fix_ready = true;\n"
    "module_param(airdrop_ccci_fix_ready, bool, 0444);\n"
    "MODULE_PARM_DESC(airdrop_ccci_fix_ready, \"SRCU-safe CCCI callback unregister is active\");\n",
)

start = source.index("int ccci_register_md_state_receiver(")
end_marker = "EXPORT_SYMBOL(ccci_register_md_state_receiver);"
end = source.index(end_marker, start) + len(end_marker)
source = source[:start] + '''int ccci_register_md_state_receiver(unsigned char ch_id,
	void (*callback)(enum MD_STATE, enum MD_STATE))
{
	unsigned int i;
	int found = 0;
	unsigned long flags;

	if (ch_id >= KERN_MD_STAT_RCV_MAX || ch_id <= KERN_MD_STAT_RCV_NONE) {
		CCCI_ERROR_LOG(0, FSM, "ch_id(%d) out-of-range\\n", ch_id);
		return -1;
	}

	if (!callback) {
		spin_lock_irqsave(&state_broadcase_lock, flags);
		for (i = 0; i < KERN_MD_STAT_RCV_MAX; i++) {
			if (READ_ONCE(md_state_callbacks[i].ch_id) == ch_id &&
			    rcu_access_pointer(md_state_callbacks[i].callback)) {
				kern_reg_cb_bitmap &= ~(1U << i);
				RCU_INIT_POINTER(md_state_callbacks[i].callback, NULL);
				found = 1;
				break;
			}
		}
		spin_unlock_irqrestore(&state_broadcase_lock, flags);

		if (!found)
			return -1;

		/* Wait for broadcasts that already captured this callback. */
		synchronize_srcu(&md_state_callback_srcu);
		return 0;
	}

	if (!get_modem_is_enabled()) {
		CCCI_ERROR_LOG(0, FSM, "%s:MD not exist,exit\\n", __func__);
		return -2;
	}

	spin_lock_irqsave(&state_broadcase_lock, flags);

	for (i = 0; i < KERN_MD_STAT_RCV_MAX; i++) {
		if (READ_ONCE(md_state_callbacks[i].ch_id) == ch_id &&
		    rcu_access_pointer(md_state_callbacks[i].callback)) {
			spin_unlock_irqrestore(&state_broadcase_lock, flags);
			CCCI_NORMAL_LOG(0, FSM,
				"%s: %d, %p already registered %d\\n", __func__,
				ch_id, callback, i);
			return 1;
		}
		if (!rcu_access_pointer(md_state_callbacks[i].callback)) {
			WRITE_ONCE(md_state_callbacks[i].host_id, 0);
			WRITE_ONCE(md_state_callbacks[i].ch_id, ch_id);
			rcu_assign_pointer(md_state_callbacks[i].callback, callback);
			kern_reg_cb_bitmap |= (1U << i);
			spin_unlock_irqrestore(&state_broadcase_lock, flags);
			CCCI_NORMAL_LOG(0, FSM,
				"%s: to %d: <%p> for user%d successfully\\n", __func__,
				i, callback, ch_id);
			return 0;
		}
	}
	spin_unlock_irqrestore(&state_broadcase_lock, flags);
	CCCI_NORMAL_LOG(0, FSM, "register_md_state_receiver: %d, %p fail\\n",
		ch_id, callback);
	return -1;
}
EXPORT_SYMBOL(ccci_register_md_state_receiver);''' + source[end:]

start = source.index("static void broadcast_md_state_kernel(")
end_marker = "static void (*s_dpmaif_debug_push_data_to_stack)(void);"
end = source.index(end_marker, start)
source = source[:start] + '''static void broadcast_md_state_kernel(int old_stat, int new_stat)
{
	unsigned long i, bitmap, flags;
	void (*callback)(enum MD_STATE, enum MD_STATE);
	unsigned char ch_id;
	int srcu_index;
#define KERN_MD_STAT_BD_DEBUG
#ifdef KERN_MD_STAT_BD_DEBUG
	u64 ts_nsec;

	CCCI_NORMAL_LOG(0, FSM, "kern_broadcast_md_sate: %d start\\n", new_stat);
#endif

	spin_lock_irqsave(&state_broadcase_lock, flags);
	bitmap = kern_reg_cb_bitmap;
	spin_unlock_irqrestore(&state_broadcase_lock, flags);

	for (i = 0; i < KERN_MD_STAT_RCV_MAX; i++) {
		if (!(bitmap & (1UL << i)))
			continue;

		srcu_index = srcu_read_lock(&md_state_callback_srcu);
#ifdef KERN_MD_STAT_BD_DEBUG
		ts_nsec = local_clock();
#endif
		callback = srcu_dereference(md_state_callbacks[i].callback,
					    &md_state_callback_srcu);
		if (callback) {
			ch_id = READ_ONCE(md_state_callbacks[i].ch_id);
			callback(old_stat, new_stat);
#ifdef KERN_MD_STAT_BD_DEBUG
			ts_nsec = local_clock() - ts_nsec;
			CCCI_NORMAL_LOG(0, FSM,
				"broadcast %d to <%lu/user%d>%p cost %lld ns\\n",
				new_stat, i, ch_id, callback, ts_nsec);
#endif
		}
		srcu_read_unlock(&md_state_callback_srcu, srcu_index);
	}

	CCCI_NORMAL_LOG(0, FSM, "kern_broadcast_md_sate: %d/0x%lx end\\n",
		new_stat, bitmap);
}

''' + source[end:]

path.write_text(source)

mdee_path = path.with_name("mdee_dumper_v5.c")
mdee_source = mdee_path.read_text()


def replace_mdee_once(old: str, new: str) -> None:
    global mdee_source
    count = mdee_source.count(old)
    if count != 1:
        raise SystemExit(f"Expected one minidump patch anchor, found {count}: {old[:80]!r}")
    mdee_source = mdee_source.replace(old, new, 1)


replace_mdee_once(
    "\t//#ifdef OPLUS_FEATURE_MODEM_MINIDUMP\n\taed_str_for_hash = aed_str;",
    "\t#if IS_ENABLED(CONFIG_MTK_AEE_FEATURE)\n\taed_str_for_hash = aed_str;",
)
replace_mdee_once(
    "\tvfree(logBuf);\n\t}\n//#endif /*OPLUS_FEATURE_MODEM_MINIDUMP*/\n"
    "\t/* MD ID must sync with aee_dump_ccci_debug_info() */",
    "\tvfree(logBuf);\n\t}\n#endif\n"
    "\t/* MD ID must sync with aee_dump_ccci_debug_info() */",
)
mdee_path.write_text(mdee_source)

