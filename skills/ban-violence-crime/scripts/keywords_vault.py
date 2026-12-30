import hashlib
import json
import os
import sys
from functools import lru_cache

VAULT_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "keywords_vault.json")


def digest(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@lru_cache(maxsize=8)
def load_vault(path=VAULT_PATH):
    with open(path, encoding="utf-8") as fp:
        return json.load(fp)


def scan_text(text, vault):
    if not text:
        return 0
    # 按长度分组，对每组缓存子串哈希，避免同一长度下重复计算 digest
    cache = {}

    def digest_sub(i, length):
        key = (length, i)
        if key in cache:
            return cache[key]
        h = digest(text[i:i + length])
        cache[key] = h
        return h

    hits = 0
    for length_str, hashes in (vault.get("hashes") or {}).items():
        size = int(length_str)
        if len(text) < size:
            continue
        table = set(hashes)
        for i in range(len(text) - size + 1):
            if digest_sub(i, size) in table:
                hits += 1
    return hits


def init_vault(words, path=VAULT_PATH):
    grouped = {}
    for word in words:
        grouped.setdefault(str(len(word)), set()).add(digest(word))
    data = {
        "algorithm": "sha256",
        "plaintext": False,
        "hashes": {key: sorted(value) for key, value in grouped.items()},
    }
    with open(path, "w", encoding="utf-8") as fp:
        json.dump(data, fp, ensure_ascii=False, indent=2)
    load_vault.cache_clear()
    return data


def self_test():
    vault = {"hashes": {"4": [digest("demo")], "6": [digest("hit-me")]}}
    assert scan_text("a demo here", vault) == 1
    assert scan_text("hit-me please", vault) == 1
    assert scan_text("clean text", vault) == 0
    assert scan_text("demodemo", vault) == 2
    assert scan_text("", vault) == 0
    assert scan_text("de", vault) == 0
    print("VAULT_SELF_TEST_OK")


if __name__ == "__main__":
    args = sys.argv[1:]
    if args and args[0] == "--self-test":
        self_test()
    elif args and args[0] == "init":
        init_vault(args[1:])
        print(f"VAULT_INIT_OK words={len(args) - 1}")
    elif args and args[0] == "scan":
        print(scan_text(args[1], load_vault()))
    else:
        print("usage: init <words...> | scan <text> | --self-test")
