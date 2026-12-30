#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
web_check.py —— 免费一手官方源联网核查小工具（GPL-3.0，作者 gcy5 / 韭菜超先生）
纯 Python 3.10+ 标准库，零第三方依赖，不需要任何付费 API Key。

子命令（基于 2026-12-30 真实联网实测结论实现）：
  search "<关键词>" [--engine bing-rss]
      走 Bing RSS（cn.bing.com/search?...&format=rss，备用 www.bing.com），返回 XML 直链（非跳转链接）。
      严禁 site: 语法（实测 Bing RSS 会忽略 site:）；official 一手源排前，转载内容农场标低可信。
  github <owner/repo> [--limit 5] [--since YYYY-MM-DD]
      GitHub 官方 Releases 接口（免 key，60次/小时/IP），正文每条最多 1500 字。
  repo "<关键词>" [--source github|gitcode|gitee|all]
      github 走官方 api.github.com/search/repositories（免 Key，遇 403/429 明确返回 rate_limited）；
      gitcode / gitee 不做后台盲抓凑数，零网络请求直接返回 status="unsupported_in_free_search"
      与官方搜索页直链 official_search_url；--source all 只自动查 GitHub 官方接口并附两个国内平台官方搜索链接。
  fetch <url> [--max-chars 4000]
      抓取公开网页去 script/style/标签提取纯文本并截断（15 秒超时，仅 http/https）。

版权与合规：Bing RSS 返回的版权声明注明供个人非商业 RSS 聚合用途使用，本免费社区版按个人自用检索提供；
若后续 Pro 商用大规模对外提供搜索服务，应换正式商业搜索 API 或用户自备搜索 Key。
边界：本脚本只在用户/模型显式执行时联网；插件钩子与本地记忆引擎永不自动调用它、永不消耗大模型 API token。
"""
from __future__ import annotations

import argparse
import html
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date

BROWSER_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
API_UA = "memory-hub-web-check/0.3 (+https://gcy5.cn.mt)"
TIMEOUT = 15

BING_RSS_HOSTS = ["cn.bing.com", "www.bing.com"]
MAX_GH_LIMIT = 10
GH_BODY_MAX = 1500
GH_TOTAL_MAX = 9000
SEARCH_TOTAL_MAX = 3000
REPO_TOTAL_MAX = 3500
SNIPPET_MAX = 200
REPO_DESC_MAX = 120
FETCH_MAX_LIMIT = 20000

BUILTIN_OFFICIAL = [
    "github.com", "gitcode.com", "gitee.com", "anthropic.com", "claude.com", "openai.com",
    "docs.python.org", "python.org", "mozilla.org", "developer.mozilla.org",
    "kernel.org", "gnu.org", "apache.org", "npmjs.com", "pypi.org",
]
SECONDARY_LOW_TRUST = [
    "csdn.net", "toutiao.com", "toutiao.cn", "sohu.com", "baijiahao.baidu.com",
    "163.com", "zhihu.com", "jianshu.com", "cnblogs.com", "51cto.com",
]


def domain_matches(host: str, pattern: str) -> bool:
    host = (host or "").lower().rstrip(".")
    pattern = (pattern or "").strip().lower().rstrip(".")
    if pattern.startswith(("http://", "https://")):
        pattern = urllib.parse.urlparse(pattern).netloc.lower()
    if not pattern or not host:
        return False
    if pattern.startswith("*."):
        return host.endswith(pattern[1:]) or host == pattern[2:]
    return host == pattern or host.endswith("." + pattern)


def parse_official_domains(raw_list: list[str] | None) -> list[str]:
    out: list[str] = []
    for item in raw_list or []:
        for piece in str(item).split(","):
            piece = piece.strip()
            if piece and piece not in out:
                out.append(piece)
    return out


def host_of(url: str) -> str:
    try:
        h = urllib.parse.urlparse(url).netloc.lower()
        if "@" in h:
            h = h.split("@")[-1]
        return h.split(":")[0]
    except ValueError:
        return ""


def classify_domain(url: str, official_extra: list[str] | None = None) -> str:
    host = host_of(url)
    if not host:
        return "general"
    for d in (official_extra or []) + BUILTIN_OFFICIAL:
        if domain_matches(host, d):
            return "official"
    if host.startswith("docs.") and any(p in host for p in ("github", "anthropic", "claude", "python", "react", "microsoft", "apple", "android")):
        return "official"
    for d in SECONDARY_LOW_TRUST:
        if domain_matches(host, d):
            return "secondary_low_trust"
    return "general"


def strip_html(raw_html: str) -> str:
    s = re.sub(r"(?is)<!--.*?-->", " ", raw_html or "")
    s = re.sub(r"(?is)<(script|style|noscript|svg)\b[^>]*>.*?</\1\s*>", " ", s)
    s = re.sub(r"(?is)<br\s*/?>|</(p|div|li|h[1-6]|tr|pre|section|article)>", "\n", s)
    s = re.sub(r"(?s)<[^>]+>", "", s)
    s = html.unescape(s).replace("\xa0", " ")
    s = re.sub(r"[ \t\r\f\v]+", " ", s)
    s = re.sub(r"\n\s*\n+", "\n", s)
    return s.strip()


def clean_inline(s: str) -> str:
    return re.sub(r"\s+", " ", strip_html(s)).strip()


def valid_public_url(url: str) -> bool:
    try:
        p = urllib.parse.urlparse(url)
        return p.scheme in ("http", "https") and bool(p.netloc)
    except ValueError:
        return False


def http_get(url: str, browser: bool = True, accept: str | None = None) -> str:
    """唯一真实网络出口（离线单测在此打桩，确保 --self-test 零联网）。"""
    headers = {
        "User-Agent": BROWSER_UA if browser else API_UA,
        "Accept": accept or ("application/rss+xml,application/xml,text/xml,*/*;q=0.8" if browser else "application/vnd.github+json"),
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    }
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
        raw = resp.read(4 * 1024 * 1024)
        charset = resp.headers.get_content_charset() or "utf-8"
        return raw.decode(charset, errors="replace")


def classify_http_failure(exc: BaseException) -> tuple[str, str]:
    if isinstance(exc, urllib.error.HTTPError):
        if exc.code in (403, 429):
            return "rate_limited", f"触发公开接口限流（HTTP {exc.code}，请稍后再试或换网络）"
        if exc.code == 404:
            return "not_found", "地址不存在（HTTP 404）"
        return "http_error", f"远端返回 HTTP {exc.code}"
    if isinstance(exc, ET.ParseError):
        return "bad_xml", "RSS XML 解析失败（返回内容不是合法 RSS）"
    if isinstance(exc, (urllib.error.URLError, TimeoutError, OSError)):
        return "offline", "网络不可达或连接超时（当前环境无外网或该域名被拦截）"
    return "fetch_failed", type(exc).__name__


def build_bing_rss_url(query: str, host: str = "cn.bing.com") -> str:
    # 严禁 site: 语法（Bing RSS 实测会忽略）
    return f"https://{host}/search?q=" + urllib.parse.quote_plus(query) + "&format=rss"


def parse_bing_rss(xml_text: str) -> list[dict]:
    """用标准库 ElementTree 解析 Bing RSS channel/item，link 已是真实直链。"""
    root = ET.fromstring(xml_text)
    items = []
    for item in root.findall(".//channel/item"):
        title = clean_inline(item.findtext("title") or "")
        link = (item.findtext("link") or "").strip()
        desc = clean_inline(item.findtext("description") or "")[:SNIPPET_MAX]
        pub = (item.findtext("pubDate") or "").strip()
        if title and link.startswith(("http://", "https://")):
            items.append({"title": title, "url": link, "snippet": desc, "pubDate": pub})
    return items


def bing_rss_search(query: str) -> tuple[list[dict], str]:
    """依次尝试 cn.bing.com 与 www.bing.com RSS；全部失败时抛出最后一次异常。"""
    last_exc: BaseException | None = None
    for host in BING_RSS_HOSTS:
        url = build_bing_rss_url(query, host=host)
        try:
            items = parse_bing_rss(http_get(url, browser=True))
            if items:
                return items, url
            last_exc = RuntimeError("RSS feed returned zero items")
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
    raise RuntimeError(str(last_exc or "no rss result")) from last_exc


TIER_RANK = {"official": 0, "general": 1, "secondary_low_trust": 2}


def rank_results(items: list[dict], official_domains: list[str] | None = None) -> list[dict]:
    ranked = []
    for it in items:
        tier = classify_domain(it["url"], official_domains)
        row = {k: v for k, v in it.items() if k != "pubDate"}
        row["tier"] = tier
        row["note"] = ("一手官方源，优先采信" if tier == "official"
                       else ("低可信转载/内容农场源，需回官方源交叉核对" if tier == "secondary_low_trust" else "一般网络来源，重要事实建议核对官方源"))
        ranked.append(row)
    ranked.sort(key=lambda r: TIER_RANK.get(r["tier"], 1))
    return ranked


def cap_json_size(obj: dict, max_chars: int, list_key: str) -> str:
    text = json.dumps(obj, ensure_ascii=False, indent=2)
    while len(text) > max_chars and obj.get(list_key):
        obj[list_key].pop()
        text = json.dumps(obj, ensure_ascii=False, indent=2)
    return text[:max_chars]


def format_releases(raw_list: list[dict], limit: int = 5, since: str | None = None) -> list[dict]:
    limit = max(1, min(int(limit), MAX_GH_LIMIT))
    out = []
    for r in raw_list or []:
        if not isinstance(r, dict):
            continue
        pub = str(r.get("published_at") or "")
        if since and (not pub or pub[:10] < since):
            continue
        body = str(r.get("body") or "")
        if len(body) > GH_BODY_MAX:
            body = body[:GH_BODY_MAX] + "\n…（正文已按 1500 字符截断，可用 fetch 抓 html_url 看全文）"
        out.append({"tag_name": r.get("tag_name", ""), "name": r.get("name") or "",
                    "published_at": pub, "html_url": r.get("html_url") or "", "body": body})
        if len(out) >= limit:
            break
    return out


def official_search_url(platform: str, query: str) -> str:
    base = "https://gitcode.com/search?q=" if platform == "gitcode" else "https://gitee.com/search?q="
    return base + urllib.parse.quote_plus(query)


def search_github_repos(query: str) -> dict:
    api_url = "https://api.github.com/search/repositories?q=" + urllib.parse.quote_plus(query) + "&per_page=5"
    try:
        data = json.loads(http_get(api_url, browser=False))
        items = data.get("items") if isinstance(data, dict) else None
        if not isinstance(items, list):
            return {"platform": "github", "ok": False, "status": "bad_response", "message": "GitHub 接口返回非预期 JSON", "repos": []}
        repos = []
        for it in items[:5]:
            fn = str(it.get("full_name") or "")
            repos.append({"platform": "github", "full_name": fn,
                          "description": str(it.get("description") or "")[:REPO_DESC_MAX],
                          "url": it.get("html_url") or f"https://github.com/{fn}"})
        return {"platform": "github", "ok": True, "source": "github-official-api", "count": len(repos), "repos": repos}
    except Exception as exc:  # noqa: BLE001
        st, msg = classify_http_failure(exc)
        note = "GitHub 未登录搜索约 10 次/分钟，触发限流后请 1 分钟后再试" if st == "rate_limited" else msg
        return {"platform": "github", "ok": False, "status": st, "message": note, "count": 0, "repos": []}


def unsupported_domestic_repo(query: str, platform: str) -> dict:
    """诚实边界：免费版不对 GitCode/Gitee 做后台盲搜过滤，直接给官方搜索页直链。"""
    return {
        "platform": platform,
        "ok": False,
        "status": "unsupported_in_free_search",
        "message": f"免费社区版不提供 {platform} 仓库后台自动搜索，为避免返回 0 条或无关链接凑数，请打开下方官方搜索页人工查看",
        "count": 0,
        "repos": [],
        "official_search_url": official_search_url(platform, query),
    }


def cmd_repo(query: str, source: str) -> tuple[int, str]:
    q = (query or "").strip()
    if not q:
        return 1, json.dumps({"ok": False, "status": "bad_args", "message": "搜索关键词不能为空"}, ensure_ascii=False)
    if source == "gitcode" or source == "gitee":
        # 零网络请求：直接返回明确不支持说明与官方搜索直链
        out = dict(unsupported_domestic_repo(q, source))
        out["query"] = q
        return 1, json.dumps(out, ensure_ascii=False)

    results = {}
    if source == "all":
        # all 只跑 GitHub 官方接口，并附 GitCode / Gitee 官方搜索页链接
        results["github"] = search_github_repos(q)
        for p in ("gitcode", "gitee"):
            results[p] = unsupported_domestic_repo(q, p)
    else:
        results["github"] = search_github_repos(q)

    gh = results["github"]
    flat = list(gh.get("repos", []))
    out = {
        "ok": bool(gh.get("ok")),
        "query": q,
        "source": source,
        "scope_note": "repo 自动检索仅覆盖 GitHub 官方接口；GitCode / Gitee 请用附带的官方搜索页链接打开查看。",
        "count": len(flat),
        "by_platform": results,
        "all_repos": flat,
    }
    text = cap_json_size(out, REPO_TOTAL_MAX, "all_repos")
    if len(text) > REPO_TOTAL_MAX:
        out["all_repos"] = []
        out["by_platform"]["github"]["repos"] = []
        out["by_platform"]["github"]["trimmed"] = True
        text = json.dumps(out, ensure_ascii=False)[:REPO_TOTAL_MAX]
    return (0 if out["ok"] else 1), text


def cmd_search(query: str, engine: str = "bing-rss", official_domains: list[str] | None = None) -> tuple[int, str]:
    q = (query or "").strip()
    if not q:
        return 1, json.dumps({"ok": False, "status": "bad_args", "message": "关键词不能为空"}, ensure_ascii=False)
    try:
        raw_items, used_url = bing_rss_search(q)
    except Exception as exc:  # noqa: BLE001
        st, msg = classify_http_failure(exc)
        return 1, json.dumps({
            "ok": False, "status": "search_unavailable", "engine": engine,
            "message": msg, "detail_status": st,
            "suggestion": "Bing RSS 暂时不可用（限流/超时/非 RSS 响应）；可改用 github 直查官方 releases，或手动打开官网后用 fetch 读取。",
        }, ensure_ascii=False)
    ranked = rank_results(raw_items, official_domains)[:8]
    has_low = any(r["tier"] == "secondary_low_trust" for r in ranked)
    out = {
        "ok": True, "engine": "bing-rss", "feed_url": used_url, "query": q, "count": len(ranked),
        "ranking_rule": "official（一手官方）优先 → general → secondary_low_trust（转载站，需回官方源核对）",
        "note": "Bing RSS 为语义近似召回，冷门词可能混入同名相近站点；引用前请核对标题与链接是否确实对应你要查的问题。",
        "warning": "结果中含转载/内容农场来源，涉及新功能与版本号必须回 official 链接交叉核对。" if has_low else "",
        "results": ranked,
    }
    return 0, cap_json_size(out, SEARCH_TOTAL_MAX, "results")


def cmd_github(repo: str, limit: int, since: str | None) -> tuple[int, str]:
    if not re.match(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$", repo or ""):
        return 1, json.dumps({"ok": False, "status": "bad_args", "message": "owner/repo 格式不正确，例如 anthropics/claude-code"}, ensure_ascii=False)
    if since:
        try:
            date.fromisoformat(since)
        except ValueError:
            return 1, json.dumps({"ok": False, "status": "bad_args", "message": "--since 需为 YYYY-MM-DD"}, ensure_ascii=False)
    limit = max(1, min(int(limit), MAX_GH_LIMIT))
    url = f"https://api.github.com/repos/{repo}/releases?per_page={min(max(limit * 2, limit), 30)}"
    try:
        data = json.loads(http_get(url, browser=False))
        if not isinstance(data, list):
            raise ValueError("unexpected GitHub payload")
    except Exception as exc:  # noqa: BLE001
        st, msg = classify_http_failure(exc)
        return 1, json.dumps({
            "ok": False, "status": st, "message": msg,
            "suggestion": "限流/网络受限时可稍后重试，或用 fetch 读取 fallback_url 指定的官方 releases 页面。",
            "fallback_url": f"https://github.com/{repo}/releases",
        }, ensure_ascii=False)
    releases = format_releases(data, limit=limit, since=since)
    out = {"ok": True, "source": "github-official-api", "tier": "official", "repo": repo, "count": len(releases), "releases": releases}
    return 0, cap_json_size(out, GH_TOTAL_MAX, "releases")


def cmd_fetch(url: str, max_chars: int) -> tuple[int, str]:
    if not valid_public_url(url):
        return 1, json.dumps({"ok": False, "status": "bad_url", "message": "只接受合法的 http:// 或 https:// 公开网址"}, ensure_ascii=False)
    max_chars = max(200, min(int(max_chars), FETCH_MAX_LIMIT))
    try:
        raw = http_get(url, browser=True)
    except Exception as exc:  # noqa: BLE001
        st, msg = classify_http_failure(exc)
        return 1, json.dumps({"ok": False, "status": st, "message": msg, "url": url}, ensure_ascii=False)
    text = strip_html(raw)
    out = {"ok": True, "url": url, "chars_total": len(text), "truncated": len(text) > max_chars, "text": text[:max_chars]}
    return 0, json.dumps(out, ensure_ascii=False)


def run_self_test() -> int:
    """纯离线单测：所有 http_get 全部打桩，零真实网络请求，毫秒级完成。"""
    checks = 0

    def ok(cond: bool, label: str):
        nonlocal checks
        if not cond:
            raise AssertionError(label)
        checks += 1

    # 1. HTML 清洗工具
    clean = strip_html("<style>x{}</style><script>bad()</script><h1>标题</h1><p>A&nbsp;&amp;&nbsp;B</p>")
    ok("bad()" not in clean and "x{}" not in clean and "A & B" in clean and "标题" in clean, "HTML 去标签/实体解码/nbsp 归一")

    # 2. Bing RSS ElementTree 解析、直链保留与 200 字截断
    sample_xml = """<?xml version="1.0" encoding="utf-8"?>
    <rss version="2.0"><channel><title>Bing: test</title>
    <item><title>CSDN 教程</title><link>https://blog.csdn.net/a/article/1</link><description><![CDATA[长摘要]]></description><pubDate>Mon, 29 Dec 2026</pubDate></item>
    <item><title>GitHub 官方仓库</title><link>https://github.com/anthropics/claude-code/releases</link><description><![CDATA[官方发布说明]]></description></item>
    <item><title>GitCode 仓库</title><link>https://gitcode.com/gcy5/CDesk</link><description><![CDATA[车机桌面]]></description></item>
    <item><title>GitCode 博客</title><link>https://gitcode.com/blog/post1</link><description><![CDATA[文章]]></description></item>
    </channel></rss>"""
    rss_items = parse_bing_rss(sample_xml)
    ok(len(rss_items) == 4 and rss_items[1]["url"] == "https://github.com/anthropics/claude-code/releases", "RSS XML 解析与直链保留")
    long_xml = sample_xml.replace("长摘要", "摘" * 500)
    ok(len(parse_bing_rss(long_xml)[0]["snippet"]) == 200, "RSS 摘要截断 200 字符")

    # 3. Bing RSS URL 构造（严禁出现 site:）
    rss_url = build_bing_rss_url("测试关键词")
    ok("format=rss" in rss_url and "site:" not in rss_url and "site%3A" not in rss_url, "Bing RSS URL 带 format=rss 且绝不含 site:")

    # 4. 排序与 URL 拼接（严禁出现 site:）
    ranked = rank_results(rss_items)
    ok(ranked[0]["tier"] == "official" and ranked[-1]["tier"] == "secondary_low_trust", "official 排前，CSDN 降权")
    rss_url = build_bing_rss_url("gitcode CDesk")
    ok("format=rss" in rss_url and "site:" not in rss_url and "site%3A" not in rss_url, "Bing RSS URL 带 format=rss 且绝不含 site:")

    # 5. http_get 打桩：超时 / 坏 XML / 备用 www.bing.com 切换
    orig_get = globals()["http_get"]
    def stub_all_fail(url, browser=True, accept=None):
        raise TimeoutError("simulated timeout")
    globals()["http_get"] = stub_all_fail
    try:
        rc1, txt1 = cmd_search("测试关键词")
        ok(rc1 == 1 and json.loads(txt1)["status"] == "search_unavailable", "全部超时返回 search_unavailable 不崩溃不伪造")

        def stub_bad_xml(url, browser=True, accept=None):
            return "<html><body>not xml</body></html>"
        globals()["http_get"] = stub_bad_xml
        rc2, txt2 = cmd_search("测试关键词")
        ok(rc2 == 1 and json.loads(txt2)["status"] == "search_unavailable", "坏 XML 返回 search_unavailable")

        def stub_backup(url, browser=True, accept=None):
            if "cn.bing.com" in url:
                raise urllib.error.URLError("cn host unreachable")
            return sample_xml
        globals()["http_get"] = stub_backup
        rc3, txt3 = cmd_search("测试关键词")
        ok(rc3 == 0 and json.loads(txt3)["ok"] is True and "www.bing.com" in json.loads(txt3)["feed_url"], "cn 主站失败自动切备用 www.bing.com 成功")
    finally:
        globals()["http_get"] = orig_get

    # 6. repo 范围收敛：gitcode/gitee 零网络请求返回 unsupported_in_free_search；all 只打 GitHub API
    def forbid_network(url, browser=True, accept=None):
        raise AssertionError("unexpected network call for unsupported platform: " + url)
    globals()["http_get"] = forbid_network
    try:
        rc_gc, txt_gc = cmd_repo("linux", "gitcode")
        rc_gy, txt_gy = cmd_repo("linux", "gitee")
        ok(rc_gc == 1 and json.loads(txt_gc)["status"] == "unsupported_in_free_search", "gitcode 返回 unsupported_in_free_search")
        ok(json.loads(txt_gc)["official_search_url"].startswith("https://gitcode.com/search?q="), "gitcode 附官方搜索直链")
        ok(rc_gy == 1 and json.loads(txt_gy)["status"] == "unsupported_in_free_search", "gitee 返回 unsupported_in_free_search")
        ok(json.loads(txt_gy)["official_search_url"].startswith("https://gitee.com/search?q="), "gitee 附官方搜索直链")
    finally:
        globals()["http_get"] = orig_get

    called_urls = []
    def stub_github_only(url, browser=True, accept=None):
        called_urls.append(url)
        if "api.github.com/search/repositories" in url:
            return json.dumps({"items": [{"full_name": "gcy529/CDesk", "description": "车机桌面", "html_url": "https://github.com/gcy529/CDesk"}]})
        raise AssertionError("all mode must not query non-GitHub API: " + url)
    globals()["http_get"] = stub_github_only
    try:
        rc_all, txt_all = cmd_repo("CDesk", "all")
        d_all = json.loads(txt_all)
        ok(rc_all == 0 and d_all["count"] == 1 and d_all["all_repos"][0]["full_name"] == "gcy529/CDesk", "all 模式返回 GitHub 官方仓库")
        ok(len(called_urls) == 1 and "api.github.com" in called_urls[0], "all 模式只请求 GitHub 官方接口、不盲抓网页")
        ok(d_all["by_platform"]["gitcode"]["status"] == "unsupported_in_free_search" and d_all["by_platform"]["gitee"]["official_search_url"].startswith("https://gitee.com/"), "all 模式附两个国内平台官方搜索链接")
        ok(len(txt_all) <= REPO_TOTAL_MAX, "repo 总输出不超过 3500 字符")
    finally:
        globals()["http_get"] = orig_get

    # 7. 安全参数校验与 releases 格式化
    ok(not valid_public_url("file:///nonexistent-test-local.txt") and valid_public_url("https://example.com"), "非 http/https 协议拒绝")
    rc_f, out_f = cmd_fetch("file:///nonexistent-test-local.txt", 500)
    ok(rc_f == 1 and "bad_url" in out_f, "fetch 拒绝 file:// 不发请求")
    rc_g, _ = cmd_github("bad repo", 5, None)
    ok(rc_g == 1, "github 仓库名参数校验")
    rel = format_releases([{"tag_name": "v2", "name": "v2", "published_at": "2026-12-05", "html_url": "https://github.com/a/b", "body": "x" * 3000},
                           {"tag_name": "v1", "published_at": "2026-12-01", "body": "old"}], limit=5, since="2026-12-04")
    ok(len(rel) == 1 and rel[0]["tag_name"] == "v2" and len(rel[0]["body"]) <= 1560, "release since 过滤与 1500 字截断")

    print(f"SELF-TEST OK ({checks} checks)")
    return 0


def main(argv: list[str] | None = None) -> int:
    if argv is None:
        argv = sys.argv[1:]
    if "--self-test" in argv:
        return run_self_test()
    p = argparse.ArgumentParser(prog="web_check.py", description="免费一手源核查（Bing RSS 网页搜索 + GitHub 官方 Releases/仓库接口，纯标准库免 Key）")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("search", help="Bing RSS 轻量搜索（直链、official 优先、低可信转载降权）")
    s.add_argument("query")
    s.add_argument("--engine", choices=["bing-rss"], default="bing-rss")
    s.add_argument("--official-domain", action="append", default=[], help="追加官方域名，可多次或逗号分隔")

    g = sub.add_parser("github", help="直查 GitHub 官方 releases")
    g.add_argument("repo", help="owner/repo")
    g.add_argument("--limit", type=int, default=5)
    g.add_argument("--since", default=None, help="YYYY-MM-DD")

    r = sub.add_parser("repo", help="GitHub 官方接口搜仓库（GitCode/Gitee 仅返回官方搜索页直链，不后台盲抓）")
    r.add_argument("query")
    r.add_argument("--source", choices=["github", "gitcode", "gitee", "all"], default="all")

    f = sub.add_parser("fetch", help="抓取网页纯文本并截断")
    f.add_argument("url")
    f.add_argument("--max-chars", type=int, default=4000)

    a = p.parse_args(argv)
    if a.cmd == "search":
        rc, text = cmd_search(a.query, a.engine, parse_official_domains(a.official_domain))
    elif a.cmd == "github":
        rc, text = cmd_github(a.repo, a.limit, a.since)
    elif a.cmd == "repo":
        rc, text = cmd_repo(a.query, a.source)
    else:
        rc, text = cmd_fetch(a.url, a.max_chars)
    print(text)
    return rc


if __name__ == "__main__":
    sys.exit(main())
