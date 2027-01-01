#!/usr/bin/env python3
"""Prepare SukiSU Nova 3.0.1 (UAPI 7) builtin source for the alioth 4.19 kernel.

This runs after the OnePlus 8T 4.19 source patches
(sukisu-builtin-4.19-compat.patch, selinux-hide-sukisu-builtin-4.19.patch) and
after the two kernel-tree patches.  Every edit is anchored and asserts the
expected match count, so source drift fails the build loudly.
"""
import sys
from pathlib import Path

ROOT = Path(sys.argv[1]).resolve()
KSU = ROOT / 'KernelSU' / 'kernel'


def sub(path, old, new, count=1):
    text = path.read_text(encoding='utf-8')
    found = text.count(old)
    if found != count:
        raise SystemExit(f'{path}: expected {count} match(es), found {found}:\n{old[:200]}')
    path.write_text(text.replace(old, new), encoding='utf-8', newline='\n')
    print(f'patched {path.relative_to(ROOT)} ({count})')


# 1. Deterministic version: the source is a tar without .git.  35203 is the
#    official SukiSU Nova 3.0.1 manager versionCode, so the manager does not
#    report a kernel/manager version mismatch.
sub(KSU / 'kbuild-config' / 'version.mk',
    '''KSU_VERSION ?= 35204
KSU_SOURCE_SHA := $(shell git -C "$(MDIR)" rev-parse --short=8 HEAD)
KSU_VERSION_FULL := v3.0.1-$(KSU_SOURCE_SHA)@builtin''',
    '''KSU_VERSION ?= 35203
KSU_VERSION_FULL := v3.0.1-alioth-v7.2''')

# 2. Missing SECctx names are common on newer ROM policies; do not spam errors.
sub(KSU / 'selinux' / 'selinux.c',
    '''\terr = security_secctx_to_secid(secctx_name, strlen(secctx_name), out_sid);
\tif (err) {
\t\tpr_err("failed setting sid for '%s', err: %d\\n", secctx_name, err);
\t\treturn;
\t}''',
    '''\terr = security_secctx_to_secid(secctx_name, strlen(secctx_name), out_sid);
\tif (err) {
\t\tpr_debug("secctx '%s' not present in this policy, skipping (%d)\\n", secctx_name, err);
\t\treturn;
\t}''')

sub(KSU / 'selinux' / 'selinux.c',
    '''\terr = security_secctx_to_secid(secctx_name, strlen(secctx_name), &out_sid);
\tif (err) {
\t\tpr_err("failed getting sid from secctx_name: %s, err: %d\\n", secctx_name, err);
\t\treturn 0;
\t}''',
    '''\terr = security_secctx_to_secid(secctx_name, strlen(secctx_name), &out_sid);
\tif (err) {
\t\tpr_debug("secctx '%s' not present in this policy (%d)\\n", secctx_name, err);
\t\treturn 0;
\t}''')

# 3. The generic SELinux hide path fills the type/rule filter lists and installs
#    the slow_avc_audit hook from its init thread.  The 4.19 branch
#    (CONFIG_KSU_SELINUX_HIDE_4_19) replaces that thread with a plain feature
#    registration, so on 4.19 those lists would stay empty.  Fill them from the
#    4.19 second stage, which runs right after apply_kernelsu_rules().
#    Also expose the query filter that the 4.19 selinuxfs patch calls for the
#    /context and /access transaction writes (the 4.19 branch has no
#    selinux_transaction_write wrapper of its own).
sub(KSU / 'feature' / 'selinux_hide.c',
    '''void ksu_selinux_hide_handle_second_stage()
{
    initialize_fake_status();''',
    '''static void ksu_selinux_hide_init_4_19_filters(void)
{
    static bool done;
    static const char *const types[] = {
        KERNEL_SU_DOMAIN, KERNEL_SU_FILE,
        "adbroot", "adbroot_exec", "adbroot_service", "adbroot_data_file",
        "lsposed", "lsposed_file", "magisk", "apatch",
    };
    const char *init_adb_args[] = { "init", "adb_data_file", NULL };
    size_t i;

    if (done)
        return;
    done = true;

    for (i = 0; i < ARRAY_SIZE(types); i++) {
        const char *type_args[] = { types[i], NULL };

        ksu_add_shit_to_list(KSU_SEPOLICY_CMD_TYPE, type_args);
    }
    ksu_add_shit_to_list(KSU_SEPOLICY_CMD_NORMAL_PERM, init_adb_args);
}

/*
 * Called from the 4.19 selinuxfs transaction write before the stock
 * handler parses the kernel transaction buffer.  Modes are chosen by the
 * kernel patch from the inode number: 1 = /context, 2 = /access,
 * 3 = /create, /relabel, /user, /member (pair queries).
 * The matching hidden type/rule token is rewritten in place, so the stock
 * handler fails with its own -EINVAL exactly like an unknown type.
 */
bool ksu_selinux_hide_4_19_filter(int mode, char *buf, size_t size)
{
    enum ksu_hide_query_mode qmode;

    if (!READ_ONCE(ksu_selinux_hide_enabled))
        return false;
    if (!ksu_is_seccomp_enabled())
        return false;
    if (current_uid().val < 10000)
        return false;
    if (!buf || !size)
        return false;

    switch (mode) {
    case 1:
        qmode = KSU_HIDE_QUERY_LABEL_STRICT;
        break;
    case 2:
        qmode = KSU_HIDE_QUERY_ACCESS;
        break;
    case 3:
        qmode = KSU_HIDE_QUERY_PAIR;
        break;
    default:
        return false;
    }

    return ksu_hide_filter(buf, size, qmode, true);
}

void ksu_selinux_hide_handle_second_stage()
{
    initialize_fake_status();
    ksu_selinux_hide_init_4_19_filters();
    pr_info("selinux_hide: 4.19 query filter active");''')

# 4. v7 exposed block_modules with perm 0440 so ksud could read it back.  A
#    built-in param with a non-zero perm makes 4.19 create /sys/module/kernelsu,
#    which is a root tell (v6 used perm 0).  The kernel still parses
#    block_modules= from ksu_config / cmdline with perm 0.
sub(KSU / 'feature' / 'module_blacklist.c',
    'module_param_cb(block_modules, &block_modules_param_ops, NULL, 0440);',
    'module_param_cb(block_modules, &block_modules_param_ops, NULL, 0);')

print('all SukiSU source patches applied')
