#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
memory_hub.py —— 免费记忆系统 · 分层记忆中枢 + 错题闭环 + 熟手子代花名册（社区版）

全本地、纯 Python 3.10+ 标准库、不联网。
数据目录：环境变量 MEMORY_HUB_HOME / MEMORY_GROUNDED_HOME / AI_MEMORY_HUB_HOME 任一指定，默认 ~/.memory-hub。
钩子隔离：global 直接存数据根，project 存 projects/<项目路径hash>/ 子目录（由 hook_bridge 管理）。

目录结构（所有文件均人类可读，供模型按需精准读取）：
  profile/user.md         用户画像/硬事实
  profile/preferences.md  偏好与沟通规矩
  profile/rules.md        行为红线/经验教训规则
  profile/projects.md     项目当前有效结论与指针
  INDEX.md                薄目录索引（平时只带它，细节用 recall 精准取）
  roster.md               团队子代花名册（同领域熟手复用/档案落点）
  roles/<角色>/archive.md 角色专属经验档案（防子代换沙箱失忆）
  store.json              结构化正本（脚本维护，配合文件锁与原子写）

Pro 边界：本社区版不做云端同步/跨设备团队上传/定时自动推送/辩论审计报告，仅预留 SYNC_HOOKS。
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path

LICENSE = "GPL-3.0"
AUTHOR = "韭菜超先生（gcy5）"

# 预留扩展钩子（Pro 边界）：第三方可在 import 本模块后 append 回调，参数为 store 快照；本包不联网。
SYNC_HOOKS = {"before_write": [], "after_write": []}

PROFILE_FILES = {
    "user": ("user.md", "用户画像/硬事实"),
    "preferences": ("preferences.md", "偏好与沟通规矩"),
    "rules": ("rules.md", "行为红线/经验教训"),
    "projects": ("projects.md", "项目有效结论"),
}
KIND_TO_FILE = {
    "user": "user", "profile": "user",
    "preference": "preferences", "preferences": "preferences",
    "redline": "rules", "rule": "rules", "rules": "rules", "experience": "rules",
    "project": "projects", "projects": "projects", "fact": "projects",
}
STOP_CHARS = set("的一是在了就都很和与及或你您我咱他她它这那之吗呢吧啊把被让给对为从到")
TOKEN_RE = re.compile(r"[A-Za-z0-9_]{2,}|[\u4e00-\u9fff]+")


# ---------- 基础工具：分词、评分、加锁、原子写 ----------

def tokens(text: str, keywords: list[str] | None = None) -> set[str]:
    out: set[str] = set(k.strip().lower() for k in (keywords or []) if k and k.strip())
    for m in TOKEN_RE.findall(text.lower()):
        if m.isascii():
            out.add(m)
            continue
        run = [ch for ch in m if ch not in STOP_CHARS]
        if len(run) == 1:
            out.add(run[0])
        elif len(run) >= 2:
            # 中文双字组 + 完整词，兼顾召回与精度
            out.add(m)
            for i in range(len(run) - 1):
                out.add(run[i] + run[i + 1])
    return out


def query_terms(text: str, keywords: list[str] | None = None) -> set[str]:
    """检索词：英文词 + 中文连续词按 2 字切片 + 显式关键词，避免整句切碎后单字乱撞。"""
    out = set(k.strip().lower() for k in (keywords or []) if k and k.strip())
    for m in re.findall(r"[A-Za-z0-9_]{2,}|[\u4e00-\u9fff]{1,}", text.lower()):
        if m.isascii():
            out.add(m)
        elif len(m) <= 4:
            out.add(m)
            for i in range(len(m) - 1):
                out.add(m[i:i + 2])
        else:
            for i in range(0, len(m) - 1):
                out.add(m[i:i + 2])
            # 保留常见完整词
            for w in re.split(r"[^\u4e00-\u9fff]+", m):
                if 2 <= len(w) <= 4:
                    out.add(w)
    return out


def score_text(q_terms: set[str], text: str, tags: list[str]) -> float:
    if not q_terms:
        return 0.0
    t = tokens(text, tags)
    hit = q_terms & t
    return len(hit) / max(4, min(len(q_terms), 8)) if hit else 0.0


def topic_overlap(a_text: str, a_kw: list[str], b_text: str, b_kw: list[str]) -> tuple[float, int, bool]:
    ta, tb = tokens(a_text, a_kw), tokens(b_text, b_kw)
    shared_kw = bool(set(k.lower() for k in a_kw) & set(k.lower() for k in b_kw)) and bool(a_kw and b_kw)
    shared = len(ta & tb)
    if shared < 3 and not shared_kw:
        return 0.0, shared, shared_kw
    ov = shared / max(1, min(len(ta), len(tb)))
    return ov, shared, shared_kw


def norm_source(s: str | None) -> str:
    s = (s or "inferred").lower()
    if s in ("user", "user_statement", "原话"):
        return "user"
    return "inferred"


def today() -> str:
    return _dt.date.today().isoformat()


def now_iso() -> str:
    return _dt.datetime.now().isoformat(timespec="seconds")


def home_dir() -> Path:
    p = os.environ.get("MEMORY_HUB_HOME") or os.environ.get("MEMORY_GROUNDED_HOME") or os.environ.get("AI_MEMORY_HUB_HOME")
    return Path(p).expanduser() if p else Path.home() / ".memory-hub"


class FileLock:
    """跨平台文件锁：POSIX 用 fcntl.flock；Windows 优先 msvcrt.locking，失败降级重试，不直接崩。"""

    def __init__(self, path: Path, timeout: float = 15.0):
        self.path = path
        self.timeout = timeout
        self.fh = None

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.fh = open(self.path, "a+", encoding="utf-8")
        deadline = time.time() + self.timeout
        if os.name == "nt":
            import msvcrt
            while True:
                try:
                    self.fh.seek(0)
                    msvcrt.locking(self.fh.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    if time.time() > deadline:
                        raise TimeoutError("lock wait timeout")
                    time.sleep(0.05)
            self._msvcrt = True
        else:
            import fcntl
            self._msvcrt = False
            fcntl.flock(self.fh.fileno(), fcntl.LOCK_EX)
        return self

    def __exit__(self, exc_type, exc, tb):
        try:
            if self._msvcrt:
                import msvcrt
                self.fh.seek(0)
                try:
                    msvcrt.locking(self.fh.fileno(), msvcrt.LK_UNLCK, 1)
                except OSError:
                    pass
            else:
                import fcntl
                fcntl.flock(self.fh.fileno(), fcntl.LOCK_UN)
        finally:
            self.fh.close()


def atomic_write(path: Path, data: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".tmp-", suffix=".json" if path.suffix == ".json" else ".md")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass


def empty_store() -> dict:
    return {"version": 2, "profile": [], "mistakes": [], "decisions": [], "conflicts": [], "roster": [], "skills_index": []}


def read_store_unlocked(home: Path) -> dict:
    p = home / "store.json"
    if not p.exists():
        return empty_store()
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        base = empty_store()
        base.update(d)
        return base
    except (json.JSONDecodeError, OSError):
        return empty_store()


def render_markdown_and_index(home: Path, st: dict) -> None:
    """每次原子写后同步刷新人类可读的 profile/*.md、INDEX.md、roster.md（保持薄目录与正文一致）。"""
    prof_dir = home / "profile"
    prof_dir.mkdir(parents=True, exist_ok=True)
    pending = [c for c in st["conflicts"] if c.get("status") == "pending"]

    for key, (fname, title) in PROFILE_FILES.items():
        items = [x for x in st["profile"] if x["file"] == key and not x.get("deleted")]
        lines = [f"# {title}", f"> 更新时间：{now_iso()}｜条目 {len(items)} 条｜[source:user] 为原话，[source:inferred] 为推断", ""]
        for x in sorted(items, key=lambda z: (z["source"] != "user", -z["updated_ts"])):
            tags = ",".join(x["tags"])
            lines.append(f"- [id:{x['id']}] [source:{x['source']}] [date:{x['date']}] [tags:{tags}] {x['text']}")
            if x.get("note"):
                lines.append(f"  - 备注：{x['note']}")
            for c in pending:
                if c["entry_id"] == x["id"]:
                    lines.append(f"  - ⚠️ 待决冲突（{c['id']}）：推断提出「{c['text']}」，已保留上方原话未改，待用户确认。")
        if not items:
            lines.append("（暂无条目）")
        atomic_write(prof_dir / fname, "\n".join(lines) + "\n")

    # 薄索引 INDEX.md：只放一行摘要 + 文件/角色档案指针 + 关键词，不塞长正文
    ilines = [
        "# INDEX · 记忆与团队薄目录",
        f"> 共享库：{home}｜条目：记忆 {sum(1 for x in st['profile'] if not x.get('deleted'))} / 错题 {len(st['mistakes'])} / 决策 {len(st['decisions'])} / 角色 {len(st['roster'])}",
        "> 用法：平时只读本文件；需要细节跑 `recall <关键词>`，不要整库倒出。",
        "",
        "## 分层记忆文件指针",
    ]
    for key, (fname, title) in PROFILE_FILES.items():
        items = [x for x in st["profile"] if x["file"] == key and not x.get("deleted")]
        tags = []
        for x in items:
            for t in x["tags"]:
                if t not in tags:
                    tags.append(t)
        ilines.append(f"- profile/{fname}｜{title}（{len(items)} 条）｜常用词：{('、'.join(tags[:10])) or '无'}")
    top_rules = [x for x in st["profile"] if x["file"] in ("rules", "preferences") and not x.get("deleted")][:8]
    if top_rules:
        ilines += ["", "## 重点规矩速览（各一句话）"]
        for x in top_rules:
            short = x["text"] if len(x["text"]) <= 36 else x["text"][:36] + "…"
            ilines.append(f"- [{x['source']}] {short} → profile/{PROFILE_FILES[x['file']][0]}")

    ilines += ["", "## 错题与技能回流", f"- 共享错题 {len(st['mistakes'])} 条：mistake 存于 store.json，用 recall/check 按关键词取"]
    if st["skills_index"]:
        for s in st["skills_index"][-15:]:
            ilines.append(f"- 技能经验：{s['category']}｜{s['summary']}（用 recall \"{s['kw']}\" 取详情）")

    ilines += ["", "## 团队子代花名册（详见 roster.md）"]
    if st["roster"]:
        for r in st["roster"]:
            duty = "｜定时专责" if r.get("scheduled_duty") else ""
            ilines.append(f"- {r['role']}（{r['domain']}）{duty}｜档案：{r['archive_dir']}/archive.md｜用满{MIN_ROSTER_MERGE}次或方向大变合并，当前{ r['reuse_count'] }次")
    else:
        ilines.append("- （空）派子代前跑 roster-assign 登记/查询熟手")
    atomic_write(home / "INDEX.md", "\n".join(ilines) + "\n")

    # 角色档案目录在 roles/<角色>/archive.md；roster.md 汇总
    rlines = ["# 团队子代花名册（roster）", "> 规则：同领域优先续派原熟手句柄；用满 5 次或方向大变合并旧项；带定时职责角色不塞杂活。", ""]
    if st["roster"]:
        rlines += ["| 角色 | 擅长领域 | 平台句柄 | 档案目录 | 本轮复用 | 累计派活 | 备注 |", "|---|---|---|---|---:|---:|---|"]
        for r in st["roster"]:
            rlines.append(f"| {r['role']} | {r['domain']} | {r['handle'] or '未填'} | {r['archive_dir']} | {r['reuse_count']} | {r['total_dispatches']} | {r['note']}{'（定时专责）' if r.get('scheduled_duty') else ''} |")
    else:
        rlines.append("（暂无登记角色）")
    atomic_write(home / "roster.md", "\n".join(rlines) + "\n")


MIN_ROSTER_MERGE = 5


def mutate_store(fn):
    home = home_dir()
    home.mkdir(parents=True, exist_ok=True)
    with FileLock(home / "store.lock"):
        st = read_store_unlocked(home)
        for cb in SYNC_HOOKS["before_write"]:
            cb(json.loads(json.dumps(st, ensure_ascii=False)))
        result = fn(st)
        st["skills_index"] = st.get("skills_index", [])
        atomic_write(home / "store.json", json.dumps(st, ensure_ascii=False, indent=2))
        render_markdown_and_index(home, st)
        for cb in SYNC_HOOKS["after_write"]:
            cb(json.loads(json.dumps(st, ensure_ascii=False)))
    return result


def read_only(fn):
    home = home_dir()
    with FileLock(home / "store.lock"):
        st = read_store_unlocked(home)
        return fn(st, home)


# ---------- 记忆层：写入合并、原话不被推断覆盖、召回片段 ----------

def add_profile_item(text: str, kind: str = "fact", source: str = "inferred", tags: list[str] | None = None,
                     file_key: str | None = None, note: str = "") -> dict:
    text = text.strip()
    tags = tags or []
    src = norm_source(source)
    fkey = file_key if file_key in PROFILE_FILES else KIND_TO_FILE.get(kind, "projects")

    def _op(st: dict):
        # 同文件下同内容/高度近似合并去重
        for x in st["profile"]:
            if x["file"] == fkey and not x.get("deleted"):
                ov, shared, skw = topic_overlap(text, tags, x["text"], x["tags"])
                exact = text == x["text"]
                if exact or (ov >= 0.85 and shared >= 5):
                    if src == "user" and x["source"] != "user":
                        x["source"] = "user"  # 用户亲口确认，升级为原话
                    elif x["source"] == "user" and src == "inferred":
                        for t in tags:
                            if t not in x["tags"]:
                                x["tags"].append(t)
                        x["updated_ts"] = time.time()
                        return {"action": "merged_keep_user", "id": x["id"], "source": x["source"]}
                    x["tags"] = list(dict.fromkeys(x["tags"] + tags))
                    if src == "user":
                        x["text"] = text  # 用户更新自己的原话允许刷新措辞
                    x["date"] = today()
                    x["updated_ts"] = time.time()
                    if note:
                        x["note"] = note
                    return {"action": "merged", "id": x["id"], "source": x["source"]}

                # 推断与原话主题冲突/高度相关但说法不同：原话绝不被覆盖
                if x["source"] == "user" and src == "inferred" and ((skw and shared >= 3 and ov >= 0.15) or (ov >= 0.3 and shared >= 4)):
                    cid = f"c{int(time.time() * 1000) % 100000000:x}"
                    if not any(c.get("status") == "pending" and c["entry_id"] == x["id"] and c["text"] == text for c in st["conflicts"]):
                        st["conflicts"].append({"id": cid, "entry_id": x["id"], "text": text, "status": "pending", "date": today()})
                    return {"action": "kept_user_statement", "id": x["id"], "conflict_pending": True,
                            "kept_text": x["text"], "rejected_inferred": text}
        eid = f"p{int(time.time() * 1000) % 100000000:x}{len(st['profile']) % 97}"
        st["profile"].append({
            "id": eid, "file": fkey, "text": text, "source": src, "tags": tags,
            "date": today(), "updated_ts": time.time(), "note": note,
        })
        return {"action": "added", "id": eid, "file": PROFILE_FILES[fkey][0], "source": src}

    return mutate_store(_op)


def recall_snippets(keywords_text: str, top: int = 5, role: str | None = None) -> dict:
    q = query_terms(keywords_text)
    def _op(st: dict, home: Path):
        mem_hits = []
        for x in st["profile"]:
            if x.get("deleted"):
                continue
            s = score_text(q, x["text"], x["tags"])
            if s > 0.15:
                mem_hits.append((s + (0.08 if x["source"] == "user" else 0.0), x))
        mem_hits.sort(key=lambda z: (-z[0], z[1]["source"] != "user", -z[1]["updated_ts"]))
        m_hits = []
        for m in st["mistakes"]:
            s = score_text(q, f"{m['category']} {m['mistake']} {m['correction']}", m.get("tags", []))
            if s > 0.12:
                m_hits.append((s, m))
        m_hits.sort(key=lambda z: -z[0])
        mems = []
        for _, x in mem_hits[:top]:
            item = {"id": x["id"], "source": x["source"], "file": PROFILE_FILES[x["file"]][0],
                    "file_path": f"profile/{PROFILE_FILES[x['file']][0]}", "text": x["text"], "date": x["date"]}
            pc = [c for c in st["conflicts"] if c.get("status") == "pending" and c["entry_id"] == x["id"]]
            if pc:
                item["conflict_hint"] = f"有 {len(pc)} 条待决推断冲突，当前仍以本条原话为准"
            mems.append(item)
        mistakes = []
        for _, m in m_hits[:top]:
            mistakes.append({"id": m["id"], "category": m["category"], "mistake": m["mistake"],
                             "correction": m["correction"], "origin": m.get("origin", "global")})
        role_archives = []
        rdir = home / "roles"
        if role and role != "global":
            ap = rdir / role / "archive.md"
            if ap.exists():
                matched = []
                for line in ap.read_text(encoding="utf-8").splitlines():
                    if line.startswith("- ") and score_text(q, line, []) > 0.1:
                        matched.append(line[2:].strip())
                role_archives.append({"role": role, "path": str(ap), "matched_notes": matched[:3]})
        return {"query": keywords_text, "memories": mems, "mistakes": mistakes, "role_archives": role_archives}
    return read_only(_op)


# ---------- 错题与决策 ----------

def add_mistake(category: str, mistake: str, correction: str, tags: list[str] | None = None,
                origin: str = "global") -> dict:
    tags = tags or []
    def _op(st: dict):
        for m in st["mistakes"]:
            if m["category"] == category and m["mistake"] == mistake:
                for t in tags:
                    if t not in m["tags"]:
                        m["tags"].append(t)
                m["count"] = m.get("count", 1) + 1
                m["last_seen"] = today()
                return {"action": "merged_mistake", "id": m["id"], "count": m["count"]}
        mid = f"m{int(time.time() * 1000) % 100000000:x}"
        m = {"id": mid, "category": category, "mistake": mistake, "correction": correction,
             "tags": tags, "origin": origin, "date": today(), "last_seen": today(), "count": 1}
        st["mistakes"].append(m)
        st.setdefault("skills_index", []).append({
            "category": category, "summary": mistake[:32], "kw": (tags[0] if tags else category), "ts": time.time(),
        })
        return {"action": "added_mistake", "id": mid, "origin": origin}
    return mutate_store(_op)


def learn(text: str, kind: str = "mistake", fix: str = "", category: str = "通用",
          source: str = "inferred", tags: list[str] | None = None, role: str = "global") -> dict:
    tags = tags or []
    if kind == "mistake":
        r = add_mistake(category, text, fix or "下次按已核实依据执行，禁止重犯（具体做法见本条上下文）", tags, origin=role)
        r["kind"] = "mistake"
        return r
    fkey = "rules" if kind == "rule" else ("preferences" if kind == "preference" else "projects")
    r = add_profile_item(text, kind=kind, source=source, tags=tags, file_key=fkey)
    r["kind"] = kind
    return r


def add_decision(statement: str, confidence: str = "", role: str = "global", tags: list[str] | None = None) -> dict:
    def _op(st: dict):
        did = f"d{int(time.time() * 1000) % 100000000:x}{len(st['decisions']) % 89}"
        st["decisions"].append({
            "id": did, "statement": statement, "confidence": confidence, "role": role,
            "tags": tags or [], "status": "pending", "outcome": "", "note": "", "date": today(),
        })
        return {"action": "added_decision", "id": did, "status": "pending"}
    return mutate_store(_op)


def resolve_decision(did: str, outcome: str, note: str = "") -> dict:
    out = outcome.lower()
    if out in ("hit", "命中", "对", "true", "1"):
        out = "hit"
    elif out in ("miss", "失误", "错", "false", "0"):
        out = "miss"
    else:
        raise ValueError("outcome 只能是 hit 或 miss")
    def _op(st: dict):
        for d in st["decisions"]:
            if d["id"] == did:
                d["status"] = "resolved"
                d["outcome"] = out
                d["note"] = note
                d["resolved_date"] = today()
                return {"action": "resolved", "id": did, "outcome": out}
        raise ValueError(f"未找到决策 id: {did}")
    return mutate_store(_op)


def compute_stats(st: dict) -> dict:
    ds = st["decisions"]
    resolved = [d for d in ds if d.get("status") == "resolved"]
    hits = sum(1 for d in resolved if d.get("outcome") == "hit")
    rate = round(hits * 100.0 / len(resolved), 1) if resolved else None
    return {
        "profile_items": sum(1 for x in st["profile"] if not x.get("deleted")),
        "user_statements": sum(1 for x in st["profile"] if x["source"] == "user" and not x.get("deleted")),
        "mistakes_total": len(st["mistakes"]),
        "decisions_total": len(ds),
        "decisions_resolved": len(resolved),
        "decisions_hit": hits,
        "decisions_miss": len(resolved) - hits,
        "hit_rate_percent": rate,
        "roster_roles": len(st["roster"]),
        "pending_conflicts": sum(1 for c in st["conflicts"] if c.get("status") == "pending"),
    }


# ---------- 团队子代花名册：熟手复用 / 5 次合并 / 定时专责保护 / 角色档案 ----------

def role_archive_path(home: Path, role: str) -> Path:
    safe = re.sub(r"[^\w\u4e00-\u9fff.-]", "_", role) or "default"
    return home / "roles" / safe / "archive.md"


def roster_save(role: str, domain: str, handle: str = "", note: str = "",
                scheduled_duty: bool = False, direction_change: bool = False) -> dict:
    def _op(st: dict):
        target = None
        for r in st["roster"]:
            if r["role"] == role:
                target = r
                break
        if target is None:
            for r in st["roster"]:
                if r["domain"] == domain and handle and r["handle"] == handle:
                    target = r
                    break
        merged = False
        merged_note = ""
        if target is None:
            target = {
                "role": role, "domain": domain, "handle": handle,
                "archive_dir": str(role_archive_path(home_dir(), role).parent.relative_to(home_dir())),
                "reuse_count": 1, "total_dispatches": 1, "note": note or "首次登记",
                "scheduled_duty": bool(scheduled_duty), "date": today(),
            }
            st["roster"].append(target)
            action = "created"
        else:
            target["reuse_count"] += 1
            target["total_dispatches"] += 1
            if handle:
                target["handle"] = handle
            if domain:
                target["domain"] = domain
            if note:
                target["note"] = (target["note"] + "；" + note)[:220]
            target["scheduled_duty"] = bool(target.get("scheduled_duty") or scheduled_duty)
            target["date"] = today()
            action = "updated"
            if target["reuse_count"] >= MIN_ROSTER_MERGE or direction_change:
                # 合并旧项：压缩备注，重置本轮复用计数，保留句柄与档案指针，不无限膨胀
                merged_note = f"已合并前 {target['reuse_count']} 次记录要点：{(target['note'] or '无')[:80]}；后续只留当前有效结论。"
                target["note"] = merged_note
                target["reuse_count"] = 1
                merged = True
        # 花名册容量控制：同领域只留最活跃条目，总量超 30 合并最久未用项
        if len(st["roster"]) > 30:
            st["roster"].sort(key=lambda r: (r["total_dispatches"], r["date"]), reverse=True)
            st["roster"] = st["roster"][:30]
        ap = home_dir() / target["archive_dir"] / "archive.md"
        if not ap.exists():
            atomic_write(ap, f"# {target['role']} · 角色专属档案\n> 领域：{target['domain']}｜档案目录用于跨会话/换沙箱还原熟手经验\n")
        return {"action": action, "merged": merged, "merge_note": merged_note,
                "role": target["role"], "handle": target["handle"], "reuse_count": target["reuse_count"],
                "archive_dir": target["archive_dir"]}
    return mutate_store(_op)


def roster_assign(task: str, domain: str = "", role: str = "") -> dict:
    """派活前先查花名册：同领域优先续派熟手；定时专责角色不派杂活；附带开工包。"""
    domain = (domain or task[:12]).strip()
    st = read_only(lambda s, h: s)
    chosen = None
    reason = ""
    mode = "new"
    if role:
        chosen = next((r for r in st["roster"] if r["role"] == role), None)
        if chosen:
            mode = "reuse"
            reason = "按指定角色名命中花名册，优先续派原熟手"
    if chosen is None:
        q = query_terms(task + " " + domain)
        best = 0.0
        for r in st["roster"]:
            s = score_text(q, r["domain"] + " " + r["note"], r["domain"].split())
            if r["domain"] in domain or domain in r["domain"]:
                s += 0.5
            if s > best and s >= 0.2:
                best, chosen = s, r
        if chosen:
            mode = "reuse"
            reason = f"同领域（{chosen['domain']}）命中原熟手，优先用平台发消息/续跑能力发回原句柄"
    if chosen and chosen.get("scheduled_duty"):
        # 定时专责保护：任务与专责领域不相关时，不把杂活塞给定时角色
        q = query_terms(task)
        s = score_text(q, chosen["domain"], [chosen["domain"]])
        if role != chosen["role"] and s < 0.2 and domain != chosen["domain"]:
            mode = "new"
            reason = f"「{chosen['role']}」承担定时职责（{chosen['domain']}），本任务属杂活，不塞给它，建议另建子代"
            chosen = None
    brief = build_context(task, role=chosen["role"] if chosen else role)
    result = {
        "mode": mode,
        "action": mode if mode == "reuse" else "spawn_new",
        "reason": reason or "无同领域熟手，新建子代并先登记进花名册",
        "role": chosen["role"] if chosen else (role or domain),
        "handle": chosen["handle"] if chosen else "",
        "archive_dir": chosen["archive_dir"] if chosen else f"roles/{role or domain}",
        "scheduled_duty": bool(chosen.get("scheduled_duty")) if chosen else False,
        "briefing": brief,
    }
    if chosen:
        # 续派计数（带自动合并规则）
        save_r = roster_save(chosen["role"], chosen["domain"], handle=chosen["handle"])
        result["merged"] = save_r["merged"]
        result["merge_note"] = save_r["merge_note"]
        result["reuse_count"] = save_r["reuse_count"]
    return result


def append_role_note(role: str, content: str) -> dict:
    home = home_dir()
    with FileLock(home / "store.lock"):
        ap = role_archive_path(home, role)
        old = ap.read_text(encoding="utf-8") if ap.exists() else f"# {role} · 角色专属档案\n"
        line = f"- [{today()}] {content.strip()}"
        if line not in old:
            if not old.endswith("\n"):
                old += "\n"
            atomic_write(ap, old + line + "\n")
        st = read_store_unlocked(home)
        if not any(r["role"] == role for r in st["roster"]):
            st["roster"].append({
                "role": role, "domain": role, "handle": "",
                "archive_dir": str(ap.parent.relative_to(home)), "reuse_count": 0, "total_dispatches": 0,
                "note": "由角色档案自动登记", "scheduled_duty": False, "date": today(),
            })
            atomic_write(home / "store.json", json.dumps(st, ensure_ascii=False, indent=2))
            render_markdown_and_index(home, st)
    return {"action": "role_note_saved", "role": role, "path": str(ap)}


# ---------- 开工包：薄索引 + 命中偏好/红线/画像片段 + 相关错题 ----------

def build_index_text(home: Path, st: dict) -> str:
    p = home / "INDEX.md"
    if p.exists():
        return p.read_text(encoding="utf-8").strip()
    render_markdown_and_index(home, st)
    return p.read_text(encoding="utf-8").strip()


def build_context(task: str, role: str | None = None, top: int = 4) -> str:
    res = recall_snippets(task, top=top, role=role)
    idx = read_only(lambda st, home: build_index_text(home, st))
    # 薄索引只保留指针主干（前 16 行左右），避免塞满上下文
    idx_lines = [ln for ln in idx.splitlines() if ln and not ln.startswith(">")][:16]
    lines = [f"【开工包｜任务：{task}】"]
    lines.append("一、记忆薄目录指针（详情按需 recall，勿整库搬）")
    lines += idx_lines
    lines.append("二、与任务相关的记忆/红线/偏好片段")
    if res["memories"]:
        for m in res["memories"]:
            tag = "原话" if m["source"] == "user" else "推断"
            extra = f"（提示：{m['conflict_hint']}）" if "conflict_hint" in m else ""
            lines.append(f"- [{tag}｜{m['file_path']}] {m['text']}{extra}")
    else:
        lines.append("- （本次未命中特定偏好/记忆，遵守通用红线：不杜撰、写操作先确认）")
    lines.append("三、相关历史错题（答前避开，别重犯）")
    if res["mistakes"]:
        for m in res["mistakes"]:
            lines.append(f"- [{m['category']}] 错：{m['mistake']} → 对：{m['correction']}")
    else:
        lines.append("- （暂无命中错题）")
    if res["role_archives"]:
        lines.append("四、本角色专属档案")
        for ra in res["role_archives"]:
            lines.append(f"- 档案路径：{ra['path']}")
            for n in ra["matched_notes"]:
                lines.append(f"  - {n}")
    lines.append("五、收工回流要求：踩坑/被纠正用 learn 写回共享错题/规则；关键结论用 role-note 写回本角色档案；重要判断用 decision-add 登记、事后 decision-resolve 回填。")
    return "\n".join(lines)


# ---------- CLI ----------

def split_csv(s: str | None) -> list[str]:
    if not s:
        return []
    return [x.strip() for x in re.split(r"[,，]", s) if x.strip()]


def emit(obj, as_json: bool, text_fn=None):
    if as_json:
        print(json.dumps(obj, ensure_ascii=False, indent=2))
    elif text_fn is not None:
        print(text_fn(obj))
    else:
        print(json.dumps(obj, ensure_ascii=False))


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="memory_hub.py", description="免费记忆系统 · 分层记忆中枢 + 错题闭环 + 熟手子代花名册")
    p.add_argument("--self-test", action="store_true", help="在临时目录执行自检，不动真实数据")
    sub = p.add_subparsers(dest="cmd")

    def add_common(sp):
        sp.add_argument("--json", action="store_true")

    sp = sub.add_parser("index", help="打印薄目录 INDEX.md")
    add_common(sp)

    sp = sub.add_parser("recall", help="按关键词只召回相关片段（不整库倒出）")
    sp.add_argument("keywords", nargs="+")
    sp.add_argument("--top", type=int, default=5)
    sp.add_argument("--role", default=None)
    add_common(sp)

    sp = sub.add_parser("context", help="生成开工包（薄索引+命中偏好/红线+相关错题+角色档案指针）")
    sp.add_argument("task")
    sp.add_argument("--role", default=None)
    sp.add_argument("--top", type=int, default=4)
    add_common(sp)

    sp = sub.add_parser("learn", help="收工回流：一条命令写错题/规则/项目结论并刷新薄索引")
    sp.add_argument("text")
    sp.add_argument("--kind", choices=["mistake", "rule", "preference", "fact"], default="mistake")
    sp.add_argument("--fix", default="")
    sp.add_argument("--category", default="通用")
    sp.add_argument("--source", default="inferred", help="user（用户原话）或 inferred（推断，默认）")
    sp.add_argument("--tags", default="")
    sp.add_argument("--role", default="global")
    add_common(sp)

    sp = sub.add_parser("mem-add", help="写入分层记忆（兼容 memory-grounded 命令）")
    sp.add_argument("text")
    sp.add_argument("--kind", default="fact")
    sp.add_argument("--file", choices=list(PROFILE_FILES.keys()), default=None)
    sp.add_argument("--scope", default=None, help="兼容旧参数，记录进标签")
    sp.add_argument("--source", default="inferred")
    sp.add_argument("--keywords", default="")
    sp.add_argument("--note", default="")
    sp.add_argument("--tags", default="")
    add_common(sp)

    sp = sub.add_parser("mem-search", help="检索分层记忆片段")
    sp.add_argument("query")
    sp.add_argument("--role", default=None)
    sp.add_argument("--top", type=int, default=5)
    add_common(sp)

    sp = sub.add_parser("add", help="记一条错题（跨角色共享）")
    sp.add_argument("category")
    sp.add_argument("mistake")
    sp.add_argument("correction")
    sp.add_argument("--tags", default="")
    sp.add_argument("--origin", default="global")
    add_common(sp)
    sp2 = sub.add_parser("mistake-add", help="同 add")
    for a in [
        ("category", {}), ("mistake", {}), ("correction", {}),
    ]:
        sp2.add_argument(a[0], **a[1])
    sp2.add_argument("--tags", default="")
    sp2.add_argument("--origin", default="global")
    add_common(sp2)

    for name in ("check", "mistake-check"):
        sp = sub.add_parser(name, help="答前查错题（check 同时带相关记忆）")
        sp.add_argument("query")
        sp.add_argument("--role", default="global")
        sp.add_argument("--top", type=int, default=5)
        add_common(sp)

    sp = sub.add_parser("list", help="列出错题")
    sp.add_argument("--limit", type=int, default=20)
    add_common(sp)

    for name in ("decision-add", "decision"):
        sp = sub.add_parser(name, help="登记一次判断与置信度")
        sp.add_argument("statement")
        sp.add_argument("--confidence", default="")
        sp.add_argument("--role", default="global")
        sp.add_argument("--tags", default="")
        add_common(sp)

    for name in ("decision-resolve", "resolve"):
        sp = sub.add_parser(name, help="回填决策结果 hit/miss")
        sp.add_argument("id")
        sp.add_argument("outcome")
        sp.add_argument("--note", default="")
        add_common(sp)

    sp = sub.add_parser("stats", help="统计本地命中率与库规模")
    sp.add_argument("--role", default=None)
    add_common(sp)

    sp = sub.add_parser("roster-assign", help="派活前查花名册：同领域续派熟手/定时专责保护/生成子代开工包")
    sp.add_argument("task")
    sp.add_argument("--domain", default="")
    sp.add_argument("--role", default="")
    add_common(sp)

    sp = sub.add_parser("roster-save", help="登记或更新花名册角色（满 5 次或方向大变自动合并备注）")
    sp.add_argument("--role", required=True)
    sp.add_argument("--domain", required=True)
    sp.add_argument("--handle", default="")
    sp.add_argument("--note", default="")
    sp.add_argument("--scheduled-duty", action="store_true")
    sp.add_argument("--direction-change", action="store_true")
    add_common(sp)

    sp = sub.add_parser("roster-list", help="打印花名册 roster.md")
    add_common(sp)

    sp = sub.add_parser("role-note", help="子代收工把关键结论/坑写回本角色专属档案")
    sp.add_argument("role")
    sp.add_argument("content")
    add_common(sp)

    sp = sub.add_parser("hooks", help="查看 Pro 边界与扩展 Hook 状态")
    add_common(sp)

    sp = sub.add_parser("export", help="导出本地 JSON 备份")
    sp.add_argument("path")
    add_common(sp)
    return p


def run_self_test() -> int:
    import subprocess
    checks = 0
    def ok(cond: bool, label: str):
        nonlocal checks
        if not cond:
            raise AssertionError(f"selftest failed at {label}")
        checks += 1

    old_env = os.environ.get("MEMORY_GROUNDED_HOME")
    with tempfile.TemporaryDirectory(prefix="mh-selftest-") as tmp:
        os.environ["MEMORY_GROUNDED_HOME"] = tmp
        home = Path(tmp)

        # 1. 分层记忆原话不被推断覆盖 + 冲突待决记录
        r1 = add_profile_item("回答先一句话给结论，闲聊不挂置信度尾巴", kind="preference", source="user", tags=["篇幅"])
        ok(r1["action"] == "added" and r1["source"] == "user", "user statement added")
        r2 = add_profile_item("用户喜欢长篇大论并附上详细置信度说明", kind="preference", source="inferred", tags=["篇幅"])
        ok(r2["action"] == "kept_user_statement" and r2["conflict_pending"], "inferred blocked by user")
        ok((home / "profile" / "preferences.md").exists(), "preferences.md created")
        pref_txt = (home / "profile" / "preferences.md").read_text(encoding="utf-8")
        ok("回答先一句话给结论" in pref_txt and "待决冲突" in pref_txt, "markdown mirror has user & conflict")
        r3 = add_profile_item("偏好补充：可以带一点表情", kind="preference", source="inferred", tags=["表情"])
        r3b = add_profile_item("偏好补充：可以带一点表情", kind="preference", source="inferred", tags=["表情", "轻松"])
        ok(r3["action"] == "added" and r3b["action"] == "merged" and r3b["id"] == r3["id"], "nonconflicting merge dedup")

        # 2. recall 只回命中片段，绝不整库倒出
        add_profile_item("项目密钥统一放进加密保险箱", kind="rule", source="user", tags=["密钥", "保险箱"])
        add_profile_item("家庭 NAS 放在客厅弱电箱第二格", kind="fact", source="user", tags=["NAS", "弱电箱"])
        rec = recall_snippets("篇幅 闲聊 置信度")
        joined = json.dumps(rec, ensure_ascii=False)
        ok(len(rec["memories"]) >= 1 and all("弱电箱" not in m["text"] for m in rec["memories"]), "recall only matched slices")
        ok("NAS" not in joined and "放在客厅" not in joined, "unrelated paragraph not dumped")

        # 3. 错题写入 + 跨角色共享 + context 开工包同时含偏好与相关错题 + recall 能召回错题
        m1 = add_mistake("DNS排查", "看到 8.8.8.8 就说是 DNS 污染，没查 noresolv", "先确认 noresolv 与实际上游解析链路", ["DNS", "noresolv"], origin="角色A")
        ok(m1["action"] == "added_mistake", "mistake learned")
        rec2 = recall_snippets("DNS noresolv", role="角色B")
        ok(any("noresolv" in m["correction"] for m in rec2["mistakes"]), "mistake recalled cross role")
        ctx = build_context("DNS 排查与回答篇幅", role="角色B")
        ok("先一句话给结论" in ctx and "noresolv 与实际上游" in ctx, "context pack has preference and mistake")

        # 4. learn 收工回流 + 规则原话保护
        lr = learn("派子代前先看花名册别每次新起", kind="rule", source="user", tags=["子代", "花名册"])
        ok(lr["action"] == "added", "learn rule")
        rec3 = recall_snippets("花名册 子代")
        ok(any("别每次新起" in m["text"] for m in rec3["memories"]), "learned rule recallable")

        # 5. 决策命中率统计
        d1 = add_decision("这个配置改完端口能通", "80%")
        d2 = add_decision("明天必下雨", "60%")
        resolve_decision(d1["id"], "hit", "实测通")
        resolve_decision(d2["id"], "miss", "没下")
        st_now = read_only(lambda s, h: compute_stats(s))
        ok(st_now["decisions_resolved"] == 2 and st_now["hit_rate_percent"] == 50.0, "decision hit rate 50%")

        # 6. 团队子代花名册：同领域续派熟手、5 次合并、定时专责不塞杂活、角色档案落盘
        rs1 = roster_save(role="网络熟手", domain="路由器与DNS排障", handle="task-111", note="熟悉 OpenClash")
        ok(rs1["action"] == "created", "roster create")
        append_role_note("网络熟手", "这台 JCG 路由器 noresolv=1，DNS 走 7874")
        asg = roster_assign("路由器 DNS 又解析异常了", domain="DNS排障")
        ok(asg["mode"] == "reuse" and asg["handle"] == "task-111" and "开工包" in asg["briefing"], "roster reuse handle + briefing")
        merged_seen = False
        for i in range(6):
            r = roster_save(role="网络熟手", domain="路由器与DNS排障", handle="task-111")
            if r["merged"]:
                merged_seen = True
                break
        ok(merged_seen and r["reuse_count"] == 1, "roster merges at 5 reuses")
        roster_save(role="定时晨报员", domain="每日晨报推送", handle="task-cron", scheduled_duty=True)
        off = roster_assign("帮我清理一下桌面安装包", domain="清理杂活")
        ok(not (off["mode"] == "reuse" and off["role"] == "定时晨报员"), "scheduled role protected from chores")
        ok((home / "roster.md").exists() and (home / "INDEX.md").exists(), "roster.md and INDEX.md exist")
        arch = list((home / "roles").glob("*/archive.md"))
        ok(len(arch) >= 2 and any("7874" in p.read_text(encoding="utf-8") for p in arch), "role archives persisted")

        # 7. 并发写不丢数据（4 个独立进程并发写不同主题）
        script = str(Path(__file__).resolve())
        facts_c = ["项目甲使用 PostgreSQL 存订单", "项目乙用 Go 编译单二进制部署", "项目丙机房位于法兰克福", "项目丁默认端口设为 18443"]
        procs = [
            subprocess.Popen([sys.executable, script, "mem-add", facts_c[i], "--file", "projects", "--tags", f"并发项{i}"],
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            for i in range(4)
        ] + [
            subprocess.Popen([sys.executable, script, "mem-add", "共同结论： nightly 备份保留 7 天", "--file", "projects", "--tags", "备份策略"],
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            for _ in range(3)
        ]
        for p in procs:
            p.wait(timeout=10)
        ok(all(p.returncode == 0 for p in procs), "concurrent writers exit 0")
        st_c = read_only(lambda s, h: s)
        texts = [x["text"] for x in st_c["profile"]]
        ok(all(any(fc in t for t in texts) for fc in facts_c), "no lost concurrent writes")
        ok(sum(1 for t in texts if "nightly 备份保留 7 天" in t) == 1, "concurrent identical merged once")

        # 8. index 与 export 正常
        idx_out = build_index_text(home, st_c)
        ok("INDEX · 记忆与团队薄目录" in idx_out and len(idx_out) < 8000, "thin index concise")
        exp_file = home / "backup.json"
        atomic_write(exp_file, json.dumps(st_c, ensure_ascii=False))
        ok(exp_file.exists() and json.loads(exp_file.read_text(encoding="utf-8"))["version"] == 2, "export json ok")

    if old_env is None:
        os.environ.pop("MEMORY_GROUNDED_HOME", None)
    else:
        os.environ["MEMORY_GROUNDED_HOME"] = old_env
    print(f"SELF-TEST OK ({checks} checks)")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.self_test:
        return run_self_test()
    if not args.cmd:
        build_parser().print_help()
        return 0
    c = args.cmd
    if c == "index":
        emit({}, args.json, text_fn=lambda _: read_only(lambda st, home: build_index_text(home, st)))
    elif c == "recall":
        r = recall_snippets(" ".join(args.keywords), top=args.top, role=args.role)
        def fmt_rec(d):
            ls = []
            for m in d["memories"]:
                tag = "原话" if m["source"] == "user" else "推断"
                ls.append(f"- [{tag}｜{m['file_path']}] {m['text']}")
                if "conflict_hint" in m:
                    ls.append(f"  提示：{m['conflict_hint']}")
            for m in d["mistakes"]:
                ls.append(f"- [错题·{m['category']}] 错：{m['mistake']} → 对：{m['correction']}")
            for ra in d["role_archives"]:
                ls.append(f"- [角色档案] {ra['path']}")
            return "\n".join(ls) if ls else "（未命中相关片段）"
        emit(r, args.json, fmt_rec)
    elif c == "context":
        emit({"context": build_context(args.task, role=args.role, top=args.top)}, args.json,
             text_fn=lambda d: d["context"])
    elif c == "learn":
        r = learn(args.text, kind=args.kind, fix=args.fix, category=args.category,
                  source=args.source, tags=split_csv(args.tags), role=args.role)
        emit(r, args.json, text_fn=lambda d: f"已回流到共享库（{d['kind']}，{d['action']}，id={d['id']}），薄索引已更新。")
    elif c == "mem-add":
        tags = split_csv(args.keywords) + split_csv(getattr(args, "tags", ""))
        if args.scope and args.scope != "global":
            tags.append(args.scope)
        r = add_profile_item(args.text, kind=args.kind, source=args.source, tags=tags, file_key=args.file, note=args.note)
        emit(r, args.json, text_fn=lambda d: f"已写入记忆（action={d['action']}, id={d['id']}, source={d['source']}）")
    elif c == "mem-search":
        r = recall_snippets(args.query, top=args.top, role=args.role)
        emit(r, args.json, text_fn=lambda d: "\n".join(f"- [{m['source']}] {m['text']}" for m in d["memories"]) or "（未命中）")
    elif c in ("add", "mistake-add"):
        r = add_mistake(args.category, args.mistake, args.correction, split_csv(args.tags), origin=args.origin)
        emit(r, args.json, text_fn=lambda d: f"已记录错题（同机共享库可查） id={d['id']}")
    elif c in ("check", "mistake-check"):
        r = recall_snippets(args.query, top=args.top, role=args.role)
        if c == "mistake-check":
            r["memories"] = []
        def fmt_chk(d):
            ls = []
            if d["memories"]:
                ls.append(f"[相关记忆/红线 {len(d['memories'])} 条]")
                for m in d["memories"]:
                    ls.append(f"- [{'原话' if m['source']=='user' else '推断'}] {m['text']}")
            if d["mistakes"]:
                ls.append(f"[历史错题 {len(d['mistakes'])} 条，回答前先避开]")
                for m in d["mistakes"]:
                    ls.append(f"- [{m['category']}] 错：{m['mistake']} → 对：{m['correction']}")
            return "\n".join(ls) if ls else "（未命中记忆与错题）"
        emit(r, args.json, fmt_chk)
    elif c == "list":
        ms = read_only(lambda st, h: st["mistakes"][-args.limit:])
        emit(ms, args.json, text_fn=lambda m: "\n".join(f"- [{x['category']}] 错：{x['mistake']} → 对：{x['correction']}" for x in m) or "（暂无错题）")
    elif c in ("decision-add", "decision"):
        r = add_decision(args.statement, args.confidence, args.role, split_csv(args.tags))
        emit(r, args.json, text_fn=lambda d: f"已登记决策 id={d['id']}（事后用 decision-resolve 回填）")
    elif c in ("decision-resolve", "resolve"):
        r = resolve_decision(args.id, args.outcome, args.note)
        emit(r, args.json, text_fn=lambda d: f"已回填决策 {d['id']} -> {d['outcome']}")
    elif c == "stats":
        s = read_only(lambda st, h: compute_stats(st))
        emit(s, args.json, text_fn=lambda d: (
            f"本地统计：记忆 {d['profile_items']} 条（原话 {d['user_statements']}），错题 {d['mistakes_total']} 条，"
            f"花名册角色 {d['roster_roles']} 个\n决策：共 {d['decisions_total']} 次，已复盘 {d['decisions_resolved']} 次"
            + (f"，本地命中率 {d['hit_rate_percent']}%" if d["hit_rate_percent"] is not None else "（暂无已回填结果）")
        ))
    elif c == "roster-assign":
        r = roster_assign(args.task, domain=args.domain, role=args.role)
        emit(r, args.json, text_fn=lambda d: (
            f"建议模式：{'续派熟手(reuse)' if d['mode']=='reuse' else '新建子代(new)'}\n角色：{d['role']}｜句柄：{d['handle'] or '待新建后回填'}\n"
            f"原因：{d['reason']}\n角色档案目录：{d['archive_dir']}\n\n{d['briefing']}"
        ))
    elif c == "roster-save":
        r = roster_save(args.role, args.domain, handle=args.handle, note=args.note,
                        scheduled_duty=args.scheduled_duty, direction_change=args.direction_change)
        emit(r, args.json, text_fn=lambda d: f"花名册已{d['action']}：{d['role']}（本轮复用 {d['reuse_count']}）" + ("｜已触发合并旧项" if d["merged"] else ""))
    elif c == "roster-list":
        emit({}, args.json, text_fn=lambda _: (home_dir() / "roster.md").read_text(encoding="utf-8") if (home_dir() / "roster.md").exists() else "# 团队子代花名册\n（空）")
    elif c == "role-note":
        r = append_role_note(args.role, args.content)
        emit(r, args.json, text_fn=lambda d: f"已写入角色档案：{d['path']}")
    elif c == "hooks":
        emit({"cloud_sync": False, "uploads": False, "hooks": list(SYNC_HOOKS.keys()),
              "pro_boundary": "云端同步、跨设备/团队共享、定时自动推送、辩论审计报告属于作者 Pro 方向，本包未实现。"},
             args.json)
    elif c == "export":
        st = read_only(lambda s, h: s)
        atomic_write(Path(args.path).expanduser(), json.dumps(st, ensure_ascii=False, indent=2))
        emit({"exported": str(args.path)}, args.json)
    return 0


if __name__ == "__main__":
    sys.exit(main())
