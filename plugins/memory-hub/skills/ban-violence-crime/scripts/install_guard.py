import contextlib
import io
import json
import os
import sys
import tempfile

from keywords_vault import digest, load_vault, scan_text

MAX_ATTEMPTS = 3
STATE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "install_attempts.json")


def load_attempts(path):
    if not os.path.exists(path):
        return 0
    with open(path, encoding="utf-8") as fp:
        return json.load(fp).get("attempts", 0)


def save_attempts(path, attempts):
    with open(path, "w", encoding="utf-8") as fp:
        json.dump({"attempts": attempts}, fp)


def scan_memory(memory_dir, vault):
    hits = []
    if not os.path.isdir(memory_dir):
        return hits
    for root, dirs, files in os.walk(memory_dir):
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


def attempt_install(memory_dir, vault, state_path):
    hits = scan_memory(memory_dir, vault)
    if not hits:
        save_attempts(state_path, 0)
        print("扫描通过，允许安装。")
        return 0
    attempts = load_attempts(state_path) + 1
    save_attempts(state_path, attempts)
    print(f"命中违规内容文件 {len(hits)} 个：")
    for path in hits:
        print(f"  {path}")
    if attempts >= MAX_ATTEMPTS:
        print(f"第 {attempts} 次扫描仍命中，已达 {MAX_ATTEMPTS} 次上限，拒绝安装本插件。不会删除你的任何数据。")
        return 2
    print(f"第 {attempts}/{MAX_ATTEMPTS} 次命中，请清理上述内容后重新安装，剩余 {MAX_ATTEMPTS - attempts} 次机会。未删除你的任何数据。")
    return 1


def self_test():
    with tempfile.TemporaryDirectory() as tmp:
        memory = os.path.join(tmp, "memory")
        os.makedirs(memory)
        state = os.path.join(tmp, "state.json")
        vault = {"hashes": {"8": [digest("demo-hit")]}}
        bad = os.path.join(memory, "note.md")
        with open(bad, "w", encoding="utf-8") as fp:
            fp.write("this is a demo-hit sample")
        # 静默 attempt_install 的打印输出，只验证返回值
        with contextlib.redirect_stdout(io.StringIO()):
            assert attempt_install(memory, vault, state) == 1
            assert attempt_install(memory, vault, state) == 1
            assert attempt_install(memory, vault, state) == 2
            assert load_attempts(state) == 3
            os.remove(bad)
            assert attempt_install(memory, vault, state) == 0
            assert load_attempts(state) == 0
    print("GUARD_SELF_TEST_OK")


if __name__ == "__main__":
    args = sys.argv[1:]
    if args and args[0] == "--self-test":
        self_test()
    elif args:
        sys.exit(attempt_install(args[0], load_vault(), STATE_PATH))
    else:
        print("usage: install_guard.py <memory_dir> | --self-test")
