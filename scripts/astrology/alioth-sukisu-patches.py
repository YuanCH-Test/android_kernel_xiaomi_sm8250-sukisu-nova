#!/usr/bin/env python3
"""Prepare SukiSU Nova 4.19 source for the alioth 4.19 kernel.

Every edit is anchored and asserts the expected match count, so a source
drift fails the build loudly instead of silently producing a broken kernel.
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


# 1. Compile KPM code on 4.19 (the 5.10 API guards in the KPM sources already
#    carry explicit <5.0 branches; the only hard gate is this capability check).
sub(KSU / 'kernel_compat.h',
    '#if LINUX_VERSION_CODE >= KERNEL_VERSION(5, 10, 0)\n#define KSU_CAN_USE_KPM\n#endif',
    '#if LINUX_VERSION_CODE >= KERNEL_VERSION(4, 19, 0)\n#define KSU_CAN_USE_KPM\n#endif')

# 2. alioth fs/read_write.c calls the three-argument variant.
sub(KSU / 'runtime' / 'ksud_integration.c',
    'void ksu_handle_sys_read(unsigned int fd)\n{\n\tif (likely(!ksu_init_rc_hook_active()))\n\t\treturn;\n\n\tksu_handle_sys_read_fd(fd);\n}',
    'int ksu_handle_sys_read(unsigned int fd, char __user **buf_ptr, size_t *count_ptr)\n{\n\t(void)buf_ptr;\n\t(void)count_ptr;\n\tif (likely(!ksu_init_rc_hook_active()))\n\t\treturn 0;\n\n\tksu_handle_sys_read_fd(fd);\n\treturn 0;\n}')

# 3. Deterministic version: no git or network needed; matches official 3.0.0
#    manager (versionCode 35000).
sub(KSU / 'Makefile',
    '''VERSION_BASE    := 30000
VERSION_OFFSET  := 996

GIT_BIN  := /usr/bin/env PATH="$$PATH":/usr/bin:/usr/local/bin git
CURL_BIN := /usr/bin/env PATH="$$PATH":/usr/bin:/usr/local/bin curl

KSU_SRC := $(if $(filter $(srctree),$(src)),$(src),$(srctree)/$(src))
KSU_SRC := $(if $(wildcard $(KSU_SRC)/../.git),$(KSU_SRC),$(MDIR))

git_short_sha    = $(shell cd $(KSU_SRC) && $(GIT_BIN) rev-parse --short=8 HEAD 2>/dev/null)
# CI checks out a detached commit, where `rev-parse --abbrev-ref HEAD` reports
# the literal "HEAD". Fall back to the ref the runner was triggered for, then to
# any local/remote-tracking branch pointing at the checked-out commit.
git_branch       = $(if $(strip $(KSU_BUILD_REF)),$(KSU_BUILD_REF),$(shell cd $(KSU_SRC) && b=$$($(GIT_BIN) rev-parse --abbrev-ref HEAD 2>/dev/null) || b=; if [ -z "$$b" ] || [ "$$b" = HEAD ]; then b=$${GITHUB_HEAD_REF:-$${GITHUB_REF_NAME:-$${CI_COMMIT_REF_NAME:-$${BRANCH_NAME:-}}}}; fi; if [ -z "$$b" ] || [ "$$b" = HEAD ]; then b=$$($(GIT_BIN) for-each-ref --points-at HEAD --format='%(refname:short)' refs/heads refs/remotes/origin 2>/dev/null | sed 's|^origin/||' | grep -v '^HEAD$$' | head -n1); fi; printf '%s' "$${b:-unknown}"))
git_commit_count = $(shell cd $(KSU_SRC) && { $(GIT_BIN) rev-list --count $(REPO_BRANCH) 2>/dev/null || $(GIT_BIN) rev-list --count origin/$(REPO_BRANCH) 2>/dev/null; })
git_latest_tag   = $(shell cd $(KSU_SRC) && $(GIT_BIN) describe --tags --abbrev=0 --match 'v[0-9]*' 2>/dev/null | sed 's/^v//')

$(shell cd $(KSU_SRC) 2>/dev/null && [ -f ../.git/shallow ] && $(GIT_BIN) fetch --unshallow 2>/dev/null)

RELEASE_API_BASE := https://git.zako.shirkneko.top:20004/api/v1/repos/$(REPO_OWNER)/$(REPO_NAME)
KSU_RELEASE_VER  := $(shell $(CURL_BIN) -s "$(RELEASE_API_BASE)/releases/latest" 2>/dev/null | grep -o '"tag_name":"[^"]*"' | head -1 | cut -d'"' -f4 | sed 's/^v//')
RELEASE_COMMITS  := $(shell $(CURL_BIN) -s -D - -o /dev/null "$(RELEASE_API_BASE)/commits?sha=$(REPO_BRANCH)&limit=1" 2>/dev/null | tr -d '\\r' | sed -n 's/^[Xx]-[Tt]otal-[Cc]ount:[[:space:]]*\\([0-9]*\\).*/\\1/p')
LOCAL_COUNT     := $(if $(RELEASE_COMMITS),$(RELEASE_COMMITS),$(git_commit_count))
KSU_VERSION     := $(if $(LOCAL_COUNT),$(shell expr $(VERSION_BASE) + $(LOCAL_COUNT) + $(VERSION_OFFSET)),$(VERSION_BASE))
VERSION_TAG     := $(or $(KSU_RELEASE_VER),$(git_latest_tag),3.0.0)
KSU_VERSION_FULL := $(if $(call git_short_sha),v$(VERSION_TAG)-$(call git_short_sha)@$(call git_branch),v$(VERSION_TAG)-$(REPO_NAME)-unknown@unknown)''',
    '''# alioth: deterministic version, no git history or network access needed.
# 35000 matches the official SukiSU Nova v3.0.0 manager (versionCode 35000).
KSU_VERSION := 35000
KSU_VERSION_FULL := v3.0.0-alioth-sel1''')

# 4. KPM build log no longer claims Linux 5.10+ is required.
sub(KSU / 'Makefile',
    '''# KPM is only built on 5.10+; older kernels compile it out regardless of
# CONFIG_KPM (see KSU_CAN_USE_KPM in kernel_compat.h).
ifeq ($(CONFIG_KPM), y)
ifeq ($(KERNEL_TYPE), GKI 2.0)
$(info -- KPM is enabled)
else
$(info -- KPM is disabled: requires Linux 5.10+)
endif
else
$(info -- KPM is disabled)
endif''',
    '''ifeq ($(CONFIG_KPM), y)
$(info -- KPM is enabled)
else
$(info -- KPM is disabled)
endif''')

# 5. Missing SELinux types/classes/perms in the ROM policy are skipped, as in
#    the shipped 4.19 SukiSU port (the desktop legacy parser continues on a
#    failed rule, the newer one reports each failure and carries on too).
#    Only the five "does not exist" lookups in rule-building helpers change.
sepolicy = KSU / 'selinux' / 'sepolicy.c'
text = sepolicy.read_text(encoding='utf-8')
total = 0
for label in (
        'source type %s does not exist\\n", s',
        'target type %s does not exist\\n", t',
        'class %s does not exist\\n", c',
        'perm %s does not exist in class %s\\n", p, c',
        'default type %s does not exist\\n", d'):
    for indent in ('\t\t\t', '\t\t', '\t'):
        needle = indent + 'pr_info("' + label + ');\n' + indent + 'return false;'
        warn = indent + 'pr_warn("' + label + ');\n' + indent + 'return false;'
        repl = indent + 'pr_debug("' + label + ');\n' + indent + 'return true;'
        done = 0
        while needle in text:
            text = text.replace(needle, repl, 1)
            done += 1
        while warn in text:
            text = text.replace(warn, repl, 1)
            done += 1
        if done:
            print(f'sepolicy.c: {done} x {indent!r} {label}')
        total += done
if total < 15:
    raise SystemExit(f'sepolicy.c: expected at least 15 fixes, got {total}')
sepolicy.write_text(text, encoding='utf-8', newline='\n')

# 6. Missing SECctx names are common on newer ROM policies; do not spam errors.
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



# 7. alioth's SUSFS 2.4 port has no selinuxfs status/context/access spoof
#    hooks, so use SukiSU's own arm64 branch-patch implementation instead of
#    the SUSFS-only fake-status shortcut.
sub(KSU / 'feature' / 'selinux_hide.c',
    """page_ok:
#if defined(KSU_HAS_ARM64_SELINUX_HIDE)
#ifdef CONFIG_KSU_SUSFS
	// the kernel patch serves fake_status itself, no fops hijack needed
	initialize_fake_status();
	if (fake_status) {
		if (ksu_fake_status_init_pending())
			ksu_fake_status_init_stop();
		if (ksu_selinux_hide_enabled)
			ksu_selinux_hide_running = true;
	} else {
		pr_warn("selinux_hide: fake status not ready, SUSFS status spoof disabled\\n");
	}
#else
	init_arm64_selinux_hide();
#endif
#else
	ksu_init_hook_sel_handle_status_ops_open();
	ksu_init_hook_transaction_ops_write();
#endif""",
    """page_ok:
#if defined(KSU_HAS_ARM64_SELINUX_HIDE)
	/* alioth: SUSFS 2.4 does not provide the selinuxfs status/context/
	 * access hooks, so always use the arm64 branch-patch implementation. */
	init_arm64_selinux_hide();
#else
	ksu_init_hook_sel_handle_status_ops_open();
	ksu_init_hook_transaction_ops_write();
#endif""")

# 8. Also filter the policy type names that third-party modules inject into
#    the live policy (LSPosed, adbroot helpers, etc.).
sub(KSU / 'feature' / 'selinux_hide.h',
    """		offset = offset + src_sz + tgt_sz;
	}
} // scope--
	return false;
}""",
    """		offset = offset + src_sz + tgt_sz;
	}
} // scope--

	static const char * const extra_types[] = {
		":ksu:", ":ksu_file:", ":lsposed:", ":lsposed_file:",
		":adbroot:", ":magisk:", ":apatch:",
	};
	size_t i;

	for (i = 0; i < ARRAY_SIZE(extra_types); i++)
		if (strnstr(str, extra_types[i], limit))
			return true;

	return false;
}""")



# 9. Also hide the stock/Module-provided adbroot policy types (adbroot,
#    adbroot_exec, adbroot_service, adbroot_data_file) from app policy
#    queries. The `adbroot` context is part of this ROM's odm precompiled
#    policy, not injected by KSU, but it is still a root-related tell.
sub(KSU / 'feature' / 'selinux_hide.h',
    """\tstatic const char * const extra_types[] = {
\t\t":ksu:", ":ksu_file:", ":lsposed:", ":lsposed_file:",
\t\t":adbroot:", ":magisk:", ":apatch:",
\t};""",
    """\tstatic const char * const extra_types[] = {
\t\t":ksu:", ":ksu_file:", ":lsposed:", ":lsposed_file:",
\t\t":adbroot:", ":adbroot_exec:", ":adbroot_service:",
\t\t":adbroot_data_file:", ":magisk:", ":apatch:",
\t};""")


# 10. Test backport of upstream #4128 ("Restore locking when opening SELinux
#     status file"): the 4.19 status hook is a branch patch on
#     selinux_kernel_status_page() called from sel_open_handle_status(). Call
#     the original first so status_lock is taken and the real status page is
#     initialised before serving the fake page.
sub(KSU / 'feature' / 'selinux_hide_arm64.c',
    '#if LINUX_VERSION_CODE < KERNEL_VERSION(6, 4, 0) && defined(KSU_COMPAT_HAS_SELINUX_STATE)\n__attribute__((used)) struct page *sh_selinux_kernel_status_page(struct selinux_state *state)\n#else\n__attribute__((used)) struct page *sh_selinux_kernel_status_page(void)\n#endif\n{\n\tif (unlikely(!ksu_selinux_hide_enabled))\n\t\tgoto orig_page;\n\n\tif (!ksu_is_seccomp_enabled())\n\t\tgoto orig_page;\n\n\tif (current_uid().val < 10000)\n\t\tgoto orig_page;\n\n\tassume(!!ksu_fake_status_page);\n\tif (unlikely(!ksu_fake_status_page))\n\t\tgoto orig_page;\n\n\tpr_info("selinux_hide: selinux_kernel_status_page: served fake_page\\n");\n\treturn ksu_fake_status_page;\n\norig_page:\n#if LINUX_VERSION_CODE < KERNEL_VERSION(6, 4, 0) && defined(KSU_COMPAT_HAS_SELINUX_STATE)\n\treturn selinux_kernel_status_page(&selinux_state);\n#else\n\treturn selinux_kernel_status_page();\n#endif\n}',
    '#if LINUX_VERSION_CODE < KERNEL_VERSION(6, 4, 0) && defined(KSU_COMPAT_HAS_SELINUX_STATE)\n__attribute__((used)) struct page *sh_selinux_kernel_status_page(struct selinux_state *state)\n#else\n__attribute__((used)) struct page *sh_selinux_kernel_status_page(void)\n#endif\n{\n\tstruct page *real_page;\n\n#if LINUX_VERSION_CODE < KERNEL_VERSION(6, 4, 0) && defined(KSU_COMPAT_HAS_SELINUX_STATE)\n\treal_page = selinux_kernel_status_page(&selinux_state);\n#else\n\treal_page = selinux_kernel_status_page();\n#endif\n\t/* Always call the original first (upstream #4128): that takes\n\t * status_lock and initialises the real status page before we may\n\t * substitute the fake one. */\n\tpr_info_once("selinux_hide: selinux status lock backport (test sel1)\\n");\n\tif (unlikely(!real_page))\n\t\treturn NULL;\n\n\tif (unlikely(!ksu_selinux_hide_enabled))\n\t\treturn real_page;\n\n\tif (!ksu_is_seccomp_enabled())\n\t\treturn real_page;\n\n\tif (current_uid().val < 10000)\n\t\treturn real_page;\n\n\tassume(!!ksu_fake_status_page);\n\tif (unlikely(!ksu_fake_status_page))\n\t\treturn real_page;\n\n\tpr_info("selinux_hide: selinux_kernel_status_page: served fake_page\\n");\n\treturn ksu_fake_status_page;\n}')

print('all SukiSU source patches applied')
