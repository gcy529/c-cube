# 安装前置安全审查：扫描记忆上下文与技能自身文件，一次性审查
# 命中即禁止安装（退出码 1），只读不删除任何数据
import os
import sys

from keywords_vault import load_vault, scan_text


def scan_directory(dir_path, vault):
    """递归扫描目录中所有文本文件，返回命中文件路径列表"""
    hits = []
    if not os.path.isdir(dir_path):
        return hits
    for root, dirs, files in os.walk(dir_path):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for name in files:
            if name.startswith("."):
                continue
            path = os.path.join(root, name)
            try:
                with open(path, encoding="utf-8") as fp:
                    content = fp.read()
            except (UnicodeDecodeError, OSError):
                continue
            if scan_text(content, vault) > 0:
                hits.append(path)
    return hits


def review(memory_dir, skill_dir=None, vault=None):
    """
    执行安装前置安全审查。
    扫描记忆上下文 + 技能自身文件（可选）。
    返回 (是否通过, 命中文件列表)
    """
    if vault is None:
        vault = load_vault()

    all_hits = scan_directory(memory_dir, vault)
    if skill_dir:
        all_hits.extend(scan_directory(skill_dir, vault))

    return (len(all_hits) == 0, all_hits)


def main():
    if len(sys.argv) >= 2 and sys.argv[1] == "--self-test":
        self_test()
        return

    if len(sys.argv) < 2:
        print("usage: install_review.py <memory_dir> [skill_dir]")
        return

    memory_dir = sys.argv[1]
    skill_dir = sys.argv[2] if len(sys.argv) > 2 else None

    passed, hits = review(memory_dir, skill_dir)

    if passed:
        print("安装安全审查通过，未发现违规内容。")
    else:
        print(f"安装安全审查未通过，发现 {len(hits)} 个违规文件：")
        for h in hits:
            print(f"  {h}")
        print("禁止安装。请清理上述内容后重新执行审查。未删除任何数据。")
        sys.exit(1)


def self_test():
    import tempfile
    from keywords_vault import digest

    with tempfile.TemporaryDirectory() as tmp:
        memory = os.path.join(tmp, "memory")
        skill = os.path.join(tmp, "skill")
        os.makedirs(memory)
        os.makedirs(skill)

        vault = {"hashes": {"8": [digest("demo-hit")]}}

        # 1. 空目录 → 通过
        passed, hits = review(memory, skill, vault)
        assert passed and len(hits) == 0, "空目录应通过审查"

        # 2. 记忆目录含违规 → 不通过
        bad = os.path.join(memory, "note.md")
        with open(bad, "w", encoding="utf-8") as fp:
            fp.write("this contains demo-hit content")
        passed, hits = review(memory, skill, vault)
        assert not passed and len(hits) == 1, "记忆目录含违规应不通过"

        # 3. 清理后 → 通过
        os.remove(bad)
        passed, hits = review(memory, skill, vault)
        assert passed and len(hits) == 0, "清理后应通过"

        # 4. 技能目录含违规 → 不通过
        bad_skill = os.path.join(skill, "module.py")
        with open(bad_skill, "w", encoding="utf-8") as fp:
            fp.write("import x; # demo-hit")
        passed, hits = review(memory, skill, vault)
        assert not passed and len(hits) == 1, "技能目录含违规应不通过"

        # 5. 只扫记忆目录（不传 skill_dir）→ 通过
        passed, hits = review(memory, None, vault)
        assert passed and len(hits) == 0, "不扫技能目录时应通过"

    print("REVIEW_SELF_TEST_OK")


if __name__ == "__main__":
    main()
