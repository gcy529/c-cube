# 社区版运行时拦截：检测到违法关键词 → 拒绝执行（不自毁，可修正词库后继续使用）
# 与 Pro 版区别：Pro 触发自毁，社区版仅拒绝本次请求
import os
import sys

from keywords_vault import load_vault, scan_text, digest


def detect_violation(text: str) -> bool:
    """检测文本是否含违法关键词（词库为 SHA256 哈希存储，无明文）"""
    if not text:
        return False
    return scan_text(text, load_vault()) > 0


def self_test() -> None:
    """自测：验证基础设施可用（vault 加载、哈希机制、detect_violation 正常返回）"""
    # 1. vault 能正常加载且结构正确
    vault = load_vault()
    assert "hashes" in vault, "vault 缺少 hashes 字段"
    assert vault.get("algorithm") == "sha256", "vault 算法应为 sha256"
    assert isinstance(vault["hashes"], dict), "hashes 应为 dict"
    for length_str, hashes in vault["hashes"].items():
        assert isinstance(length_str, str), "长度键应为字符串"
        assert isinstance(hashes, list), "每个长度的哈希应为列表"
        for h in hashes:
            assert len(h) == 64, f"SHA256 哈希长度应为 64，实际 {len(h)}"

    # 2. detect_violation 对空文本返回 False
    assert detect_violation("") is False, "空文本应返回 False"

    # 3. detect_violation 对纯 ASCII 正常文本返回 False（不命中任何中文词）
    assert detect_violation("hello world this is a normal sentence") is False, \
        "正常 ASCII 文本不应命中中文词库"

    # 4. 哈希机制正确：用已知文本验证 digest 一致性
    known = "selftest"
    assert digest(known) == digest(known), "digest 应确定性"
    assert len(digest(known)) == 64, "SHA256 哈希长度应为 64"

    # 5. scan_text 对空文本返回 0
    assert scan_text("", vault) == 0, "空文本应返回 0 命中"

    print("BAN_DETECT_SELF_TEST_OK")


def main() -> int:
    # 自测模式
    if len(sys.argv) >= 2 and sys.argv[1] == "--self-test":
        self_test()
        return 0

    # 获取输入（提示词/输入内容，由调用侧传入为参数）
    if len(sys.argv) < 2:
        # 无输入时不做检测（按边界，不强制检测无内容场景）
        return 0
    text = sys.argv[1]
    if detect_violation(text):
        # 触发：运行时拒绝执行（社区版不自毁，可修正词库后继续使用）
        msg = "检测到违法关键词，运行时拦截：拒绝执行（社区版不自毁，可修正词库后继续使用）。请求已拒绝。"
        print(msg)
        return 1  # 拒绝执行
    return 0


if __name__ == "__main__":
    sys.exit(main())
