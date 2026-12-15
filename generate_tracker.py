#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
GTA6 中文看板生成器（自包含单文件 · 可分享 · 访问时更新 · 汉化按钮）
数据源：PortWatch（community/tracker/mods/pinned，每 3 小时 scout 刷新）
用法：python generate_tracker.py → 生成 gta6-port-tracker.html
生成的 HTML 内嵌全部数据快照（分享出去打开即看），后台定时重建、前端每次访问检测一次，
失败则保留内嵌数据。汉化按钮使用生成时预翻译的中文（内嵌），手机端无需联网。
"""
import json, os, re, math, urllib.request, urllib.parse, datetime, time

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "gta6-port-tracker.html")
BASE = "https://portwatch-vi.xyz/data/"
SOURCES = {
    "community": BASE + "community.json",
    "tracker": BASE + "tracker.json",
    "mods": BASE + "mods.json",
    "pinned": BASE + "pinned.json",
}

def fetch_all():
    out = {}
    for name, url in SOURCES.items():
        local = os.path.join(HERE, name + ".json")
        raw = None
        last_err = None
        for attempt in range(3):
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
                raw = urllib.request.urlopen(req, timeout=25).read().decode("utf-8")
                json.loads(raw)          # 校验完整性
                break
            except Exception as ex:
                last_err = ex
                raw = None
                time.sleep(1.5 + attempt)
        if raw is None:
            # 网络失败时回退到本地缓存
            if os.path.exists(local):
                raw = open(local, encoding="utf-8").read()
                print(f"  [缓存] {name}.json（网络失败，用本地缓存）")
            else:
                print(f"  [跳过] {name}.json 下载失败: {str(last_err)[:50]}")
                out[name] = {}
                continue
        else:
            with open(local, "w", encoding="utf-8") as f:
                f.write(raw)
            print(f"  [下载] {name}.json ({len(raw)} bytes)")
        try:
            out[name] = json.loads(raw)
        except Exception:
            out[name] = {}
    return out


def gtranslate_batch(texts, chunk=10, maxlen=3000, budget_sec=90):
    """用 Google 翻译接口批量翻译（生成时执行，非浏览器端）。
    返回 {原文: 译文} 字典。失败条目自动跳过。
    带总时间预算：超过 budget_sec 立即停止，确保生成不被阻塞。"""
    result = {}
    pending = [t for t in texts if t and t.strip()]
    deadline = time.time() + budget_sec

    def translate_group(group):
        SEP = " ||| "
        q = SEP.join(g.strip().replace("\n", " ") for g in group)
        url = ("https://translate.googleapis.com/translate_a/single"
               "?client=gtx&sl=en&tl=zh-CN&dt=t&q=" + urllib.parse.quote(q))
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        raw = json.loads(urllib.request.urlopen(req, timeout=30).read().decode("utf-8"))
        out = "".join(seg[0] for seg in raw[0] if seg and seg[0])
        parts = out.split("|||")
        if len(parts) == len(group):
            for src, dst in zip(group, parts):
                d = dst.strip()
                if d:
                    result[src] = d
        else:
            for g in group:
                try:
                    translate_group([g])
                except Exception:
                    pass

    i = 0
    fail_streak = 0
    while i < len(pending):
        if time.time() > deadline:
            print("  [翻译] 超出时间预算，跳过剩余条目")
            break
        group = []
        length = 0
        while i < len(pending) and len(group) < chunk and length + len(pending[i]) < maxlen:
            group.append(pending[i])
            length += len(pending[i]) + 5
            i += 1
        if not group:
            group = [pending[i]]
            i += 1
        ok = False
        for attempt in range(2):
            try:
                before = len(result)
                translate_group(group)
                if len(result) > before or attempt >= 0:
                    ok = True
                break
            except Exception:
                time.sleep(1 + attempt)
        if ok:
            fail_streak = 0
            time.sleep(0.3)      # 批间间隔
        else:
            fail_streak += 1
            time.sleep(1)
            if fail_streak >= 3:  # 连续失败说明被限流，停止本轮
                print("  [翻译] 连续失败，本轮中止（保留已翻译部分）")
                break
    return result


REL_CACHE = os.path.join(HERE, "releases.json")
REL_TTL = 180          # 缓存 3 分钟：版本变化快，短缓存避免显示旧版本
REL_MAX_BUILDS = 12    # 只抓排行榜前 12 名，控制 API 配额

# PortWatch 官网主榜口径（与 portwatch-vi.xyz 的 app.js/lab-engine.js 保持一致）：
# - 只收 status=testing 的构建，且不在 tracker.json 的 nukedBuilds 名单里（labBuilds）
# - 某 RT 模式要计入主榜，必须有 >=25 名测试者，且该模式可玩三部分都有实测
#   （perf=fps、render=render、memory=vramGb/ramGb，或对应 need=0）（modeCounts）
PW_LAB_MIN_TESTERS = 25
PW_LADDER_SHARE = 30
PW_PART_FIELDS = {"perf": ["fps"], "render": ["render"], "memory": ["vramGb", "ramGb"]}


def _pw_num(v):
    if v is None or v == "":
        return False
    try:
        float(v)
        return True
    except Exception:
        return False


def _pw_mode_entry(build, mode):
    m = (build.get("modes") or {}).get(mode)
    if m and m.get("lab"):
        return m
    if build.get("rt") == mode and build.get("lab"):
        return build
    if m:
        return {"lab": {"playable": (m.get("score") or 0) >= PW_LADDER_SHARE},
                "gta": {"fps": m.get("fps"), "render": m.get("render")}}
    return None


def _pw_mode_testers(build, mode):
    m = (build.get("modes") or {}).get(mode)
    if build.get("rt") == mode:
        v = (m.get("testers") if m else None)
        if v is None:
            v = build.get("testers")
        return v or 0
    return (m.get("testers") if m else 0) or 0


def _pw_mode_missing(build, mode):
    m = _pw_mode_entry(build, mode)
    if not m or not ((m.get("lab") or {}).get("playable")):
        return []
    out = []
    for part, fields in PW_PART_FIELDS.items():
        gta = m.get("gta") or {}
        present = any(_pw_num(gta.get(f)) for f in fields)
        need = (m.get("need") or {}).get(part)
        if not (present or need == 0):
            out.append(part)
    return out


def _pw_mode_counts(build, mode):
    if mode not in ("on", "off"):
        return _pw_mode_counts(build, "on") or _pw_mode_counts(build, "off")
    return _pw_mode_testers(build, mode) >= PW_LAB_MIN_TESTERS and not _pw_mode_missing(build, mode)


def pw_official_rows(community, tracker=None):
    """按官网 labViews 口径返回 [(id, build, 分数, 模式, 分模式测试人数), ...]，按分数降序。

    与官方法一致性：每个构建取计入主榜的模式中分数最高的一个；同分看测试人数。
    modeCounts 判定通过的模式才入榜；status 非 testing 或被 nuked 的构建不入榜。
    """
    nuked = set()
    if tracker:
        for n in tracker.get("nukedBuilds") or []:
            if isinstance(n, dict) and n.get("lab"):
                nuked.add(n["lab"])
    ranked = []
    for bid, b in (community.get("builds") or {}).items():
        if (b.get("status") or "testing") != "testing" or bid in nuked:
            continue
        candidates = []
        for mode in ("on", "off"):
            m = (b.get("modes") or {}).get(mode)
            if b.get("rt") == mode:
                view = b
                score = (view.get("lab") or {}).get("score")
            elif m and (m.get("testers") or 0) > 0:
                if m.get("lab"):
                    view = {**b, **m, "rt": mode}
                    score = (m.get("lab") or {}).get("score")
                else:
                    # 官网 short 视图：只有 score/testers/fps/render，memory未知
                    view = {**b, "rt": mode, "testers": m.get("testers"),
                            "gta": {"fps": m.get("fps"), "render": m.get("render")},
                            "lab": {"score": m.get("score"),
                                    "playable": (m.get("score") or 0) >= PW_LADDER_SHARE}}
                    score = m.get("score")
            else:
                continue
            if score is None:
                continue
            candidates.append((mode, score, _pw_mode_testers(b, mode), view))
        counts = [c for c in candidates if _pw_mode_counts(b, c[0])]
        if not counts:
            continue
        counts.sort(key=lambda c: (-c[1], -c[2]))
        mode, score, testers, view = counts[0]
        ranked.append((bid, view, score, mode, testers))
    ranked.sort(key=lambda x: (-x[2], -x[4]))
    if ranked:
        return ranked
    # 旧数据兜底：没有 modes 时按原 lab.score 排序（仅在官网口径为空时启用）
    legacy = []
    for bid, b in (community.get("builds") or {}).items():
        s = (b.get("lab") or {}).get("score") or 0
        if s > 0:
            legacy.append((bid, b, s, b.get("rt") or "", b.get("testers") or 0))
    legacy.sort(key=lambda x: (-x[2], -x[4]))
    return legacy


def _gh_api(url, token=None):
    req = urllib.request.Request(url, headers={
        "User-Agent": "gta6-dashboard",
        "Accept": "application/vnd.github+json",
    })
    if token:
        req.add_header("Authorization", "Bearer " + token)
    return json.loads(urllib.request.urlopen(req, timeout=12).read().decode("utf-8"))


def fetch_traffic(token=None, owner="gu1921859237-commits", repo="gta6-port-cn"):
    """读取仓库热度指标。
    - Star / Fork / Watch：任意 token 或匿名均可读
    - 浏览 / 访客 / 克隆：需要 push 权限 token（Traffic API），无权限时留空
    """
    out = {"days": 14}
    # 基础热度（无需特权）
    try:
        info = _gh_api(f"https://api.github.com/repos/{owner}/{repo}", token)
        out["stars"] = info.get("stargazers_count", 0)
        out["forks"] = info.get("forks_count", 0)
        out["watchers"] = info.get("subscribers_count", 0)
        out["repoUpdated"] = (info.get("pushed_at") or "")[:10]
    except Exception as ex:
        print(f"    [traffic] repo 信息失败: {str(ex)[:50]}")
    # 流量（需要特权，失败不影响）
    if token:
        try:
            v = _gh_api(f"https://api.github.com/repos/{owner}/{repo}/traffic/views", token)
            out["views"] = v.get("count", 0)
            out["uniques"] = v.get("uniques", 0)
        except Exception as ex:
            print(f"    [traffic] views 无权限: {str(ex)[:40]}")
        try:
            c = _gh_api(f"https://api.github.com/repos/{owner}/{repo}/traffic/clones", token)
            out["clones"] = c.get("count", 0)
        except Exception as ex:
            print(f"    [traffic] clones 无权限: {str(ex)[:40]}")
    return out


BUILDWATCH_CACHE_DATA = {}


def fetch_releases(community, token=None, tracker=None):
    """抓取排行榜前 N 个项目的 GitHub Releases（最多保留最新 3 个）。
    返回 {repo: [{tag, at, url}, ...]}，按发布时间倒序。
    带 15 分钟缓存，避免超 GitHub API 限流。"""
    # 载入缓存
    cache = {}
    if os.path.exists(REL_CACHE):
        try:
            cache = json.load(open(REL_CACHE, encoding="utf-8"))
        except Exception:
            cache = {}
    cached_data = cache.get("data") or {}
    # 读取 BuildWatch 缓存，供扩展抓取范围使用
    global BUILDWATCH_CACHE_DATA
    BUILDWATCH_CACHE_DATA = {}
    try:
        if os.path.exists(BUILDWATCH_CACHE):
            BUILDWATCH_CACHE_DATA = (json.load(open(BUILDWATCH_CACHE, encoding="utf-8")) or {}).get("data") or {}
    except Exception:
        BUILDWATCH_CACHE_DATA = {}
    fetched_at = cache.get("fetchedAt", "")
    # 缓存仍新鲜则直接返回
    try:
        fresh = fetched_at and (time.time() - datetime.datetime.fromisoformat(
            fetched_at.replace("Z", "+00:00")).timestamp()) < REL_TTL
    except Exception:
        fresh = False
    if fresh and cached_data:
        print(f"  [release] 缓存命中（{len(cached_data)} 个仓库）")
        return cached_data

    # 收集要抓版本的仓库：PortWatch 榜前 N 名 + BuildWatch 榜的 GitHub 项目
    repos = []
    seen = set()

    def add_repo(raw):
        if not raw:
            return
        r = raw
        if "github.com/" in r:
            r = r.split("github.com/")[-1]
            # 去掉 /releases、/tags 之类的尾部路径
            for suffix in ("/releases", "/tags", "/tree"):
                if suffix in r:
                    r = r.split(suffix)[0]
            r = r.strip("/")
        # 只处理 owner/repo 形式的 GitHub 仓库
        if r.count("/") == 1 and not r.startswith("git.") and not r.startswith("www."):
            if r not in seen:
                seen.add(r)
                repos.append(r)

    for bid, view, score, mode, testers in pw_official_rows(community, tracker)[:REL_MAX_BUILDS]:
        add_repo(view.get("repo"))

    # BuildWatch 榜：按分数排序，取前 12 个有 GitHub 仓库的项目
    bw = BUILDWATCH_CACHE_DATA.get("projects") if isinstance(BUILDWATCH_CACHE_DATA, dict) else None
    if bw:
        for proj in sorted(bw, key=lambda x: -(x.get("score") or 0))[:12]:
            add_repo(proj.get("url"))

    print(f"  [release] 待抓取 {len(repos)} 个仓库")

    out = {}
    calls = 0
    for repo in repos:
        # 不再"有缓存就跳过"：每次都重新请求，保证版本是最新的
        out[repo] = cached_data.get(repo) or []
        try:
            items = _gh_api(f"https://api.github.com/repos/{repo}/releases?per_page=10", token)
            rels = []
            for x in items:
                at = x.get("published_at") or x.get("created_at")
                if not at:
                    continue
                rels.append({
                    "tag": x.get("tag_name") or "",
                    "at": at,
                    "url": x.get("html_url") or "",
                })
            rels.sort(key=lambda r: r["at"], reverse=True)   # 最新优先
            out[repo] = rels[:3]                              # 只留最新 3 个
            calls += 1
            print(f"    [release] {repo}: {len(rels)} 个版本")
        except Exception as ex:
            msg = str(ex)[:50]
            # 仓库 404 说明已被删除或下架，标记出来让前端显示原因
            if "404" in msg:
                out[repo] = [{"tag": "__gone__", "at": "", "url": ""}]
                print(f"    [release] {repo} 仓库不存在（可能已下架）")
            else:
                print(f"    [release] {repo} 失败: {msg}")
                out[repo] = out[repo] or []
        time.sleep(0.25)

    # 写缓存
    try:
        json.dump({
            "fetchedAt": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "data": out,
        }, open(REL_CACHE, "w", encoding="utf-8"), ensure_ascii=False, indent=0)
    except Exception:
        pass
    print(f"  [release] 本次请求 {calls} 次，覆盖 {len(out)} 个仓库")
    return out


GTAHUB_CACHE = os.path.join(HERE, "gtahub.json")
GTAHUB_TTL = 900
GTAHUB_BASE = "https://git.gtahub.st/api/v1"
GTAHUB_TOP = 24          # 抓前 24 名
GTAHUB_PINNED = ["Nerr/larp-nerr"]   # 置顶项目（永远排最前）
GTAHUB_REL_LIMIT = 12    # 只为前 12 名抓 releases


def _gtahub_get(url):
    req = urllib.request.Request(url, headers={
        "User-Agent": "gta6-dashboard",
        "Accept": "application/json",
    })
    return json.loads(urllib.request.urlopen(req, timeout=15).read().decode("utf-8"))


BUILDWATCH_CACHE = os.path.join(HERE, "buildwatch.json")
BUILDWATCH_TTL = 900
BUILDWATCH_URL = "https://buildwatch.online/builds.js"


def fetch_buildwatch():
    """抓取 BuildWatch 榜单（builds.js 里的 window.BUILDWATCH_DATA）。
    返回 {updated, projects:[{name,author,score,status,verified,vendor,url,updated,metrics,desc}]}"""
    cache = {}
    if os.path.exists(BUILDWATCH_CACHE):
        try:
            cache = json.load(open(BUILDWATCH_CACHE, encoding="utf-8"))
        except Exception:
            cache = {}
    try:
        fresh = cache.get("fetchedAt") and (time.time() - datetime.datetime.fromisoformat(
            cache["fetchedAt"].replace("Z", "+00:00")).timestamp()) < BUILDWATCH_TTL
    except Exception:
        fresh = False
    if fresh and cache.get("data"):
        print(f"  [buildwatch] 缓存命中（{len(cache['data'].get('projects') or [])} 个项目）")
        return cache["data"]

    try:
        req = urllib.request.Request(BUILDWATCH_URL, headers={"User-Agent": "Mozilla/5.0"})
        raw = urllib.request.urlopen(req, timeout=25).read().decode("utf-8", "ignore")
        # 提取 window.BUILDWATCH_DATA = {...};
        idx = raw.index("window.BUILDWATCH_DATA")
        brace = raw.index("{", idx)
        depth = 0
        end = brace
        for i in range(brace, len(raw)):
            c = raw[i]
            if c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    end = i + 1
                    break
        data = json.loads(raw[brace:end])
    except Exception as ex:
        print(f"  [buildwatch] 抓取失败: {str(ex)[:60]}")
        return cache.get("data") or {}

    projects = []
    for p in data.get("projects") or []:
        # vendor 归一化：可能是 ["nvidia","amd"]，也可能是被拆成字母的 ["n","v","i","d","i","a"]
        raw = [str(x).lower().strip() for x in (p.get("vendor") or [])]
        joined = "".join(raw)
        rawset = set(raw)
        vs = []
        if "nvidia" in joined or rawset >= {"n", "v", "d"}:
            vs.append("NVIDIA")
        if "amd" in joined or rawset >= {"a", "m"}:
            vs.append("AMD")
        projects.append({
            "name": p.get("name") or "",
            "author": p.get("author") or "",
            "avatar": p.get("avatar") or "",
            "score": p.get("score"),
            "status": p.get("status") or "",
            "verified": bool(p.get("verified")),
            "comingSoon": bool(p.get("comingSoon")),
            "vendor": vs,
            "os": p.get("os") or "",
            "url": p.get("url") or "",
            "updated": p.get("updated") or "",
            "desc": (p.get("desc") or "")[:240],
            "metrics": p.get("metrics") or {},
            "vendorScores": p.get("vendorScores") or {},
        })
    projects.sort(key=lambda x: -(x.get("score") or 0))

    # 抓取倒计时时间点（预测可玩时间 / EXE 发布时间）
    timers = {}
    try:
        js = urllib.request.urlopen(urllib.request.Request(
            "https://buildwatch.online/script.js", headers={"User-Agent": "Mozilla/5.0"}),
            timeout=15).read().decode("utf-8", "ignore")
        m1 = re.search(r"predTarget\s*=\s*new Date\(\"([^\"]+)\"\)", js)
        m2 = re.search(r"exeStart\s*=\s*new Date\(\"([^\"]+)\"\)", js)
        if m1:
            timers["predictAt"] = m1.group(1)
        if m2:
            timers["exeAt"] = m2.group(1)
    except Exception as ex:
        print(f"  [buildwatch] 时间点抓取失败: {str(ex)[:40]}")

    out = {
        "updated": data.get("updated") or "",
        "source": "buildwatch.online",
        "predictAt": timers.get("predictAt") or "",
        "exeAt": timers.get("exeAt") or "",
        "projects": projects,
    }
    try:
        json.dump({
            "fetchedAt": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "data": out,
        }, open(BUILDWATCH_CACHE, "w", encoding="utf-8"), ensure_ascii=False, indent=0)
    except Exception:
        pass
    print(f"  [buildwatch] 抓到 {len(projects)} 个项目")
    return out


CONFIG_TIERS = [
    {"key": "low", "label": "低配",
     "example": "i5-12400F + RTX 3060 12GB + 16GB",
     "desc": "1080p 中等画质能跑起来就算赢",
     "gpus": ["RTX 3060 12GB", "RTX 4060", "RTX 2060", "GTX 1660 Ti",
              "RX 6600", "RX 6600 XT", "RX 5700 XT"]},
    {"key": "mid", "label": "中配",
     "example": "i5-14600KF + RTX 5060 Ti 16GB + 32GB",
     "desc": "1440p 流畅，主流玩家主力档",
     "gpus": ["RTX 5060 Ti 16GB", "RTX 5060", "RTX 3070", "RTX 4070",
              "RX 9060 XT 16GB", "RX 7800 XT", "RX 6700 XT"]},
    {"key": "high", "label": "高配",
     "example": "R7 9800X3D + RTX 5080 + 32GB",
     "desc": "4K / 1440p 高帧，追求极致",
     "gpus": ["RTX 5080", "RTX 5070 Ti", "RTX 5070", "RTX 4090", "RTX 4080",
              "RTX 3080", "RX 9070 XT", "RX 7900 XTX", "RX 9070"]},
]
SAMPLES_CACHE = os.path.join(HERE, "lab_samples.json")
REC_CACHE = os.path.join(HERE, "config_recommend.json")
SAMPLES_URL = "https://portwatch-vi.xyz/api/lab/samples"


def _norm_hw(s):
    return (s or "").strip().lower().replace("geforce ", "").replace("radeon ", "")


def fetch_config_recommend():
    """抓 PortWatch Lab 原始样本，按三档配置重算推荐。
    每次都重新抓取，保证推荐跟得上数据变化。"""
    raw = None
    for attempt in range(3):
        try:
            req = urllib.request.Request(SAMPLES_URL, headers={
                "User-Agent": "Mozilla/5.0", "Accept": "application/json"})
            raw = urllib.request.urlopen(req, timeout=120).read()
            json.loads(raw)          # 校验完整性
            break
        except Exception as ex:
            raw = None
            print(f"    [config] 第 {attempt+1} 次抓取失败: {str(ex)[:60]}")
            time.sleep(3 + attempt * 3)
    if raw is None:
        # 退回本地缓存，但必须告警：旧样本会让新项目进不来
        if os.path.exists(SAMPLES_CACHE):
            raw = open(SAMPLES_CACHE, "rb").read()
            print("    [config] ⚠️ 抓取失败，使用本地旧样本（新项目可能缺失）")
        else:
            print("    [config] 无可用样本，跳过推荐")
            return None

    open(SAMPLES_CACHE, "wb").write(raw)
    d = json.loads(raw)
    gpus, cpus = d["gpus"], d["cpus"]

    rows = []
    for b in d["builds"]:
        for mode, arr in (b.get("modes") or {}).items():
            for x in arr:
                if len(x) < 6 or x[5] is None:
                    continue
                if not (0 <= x[0] < len(gpus) and 0 <= x[1] < len(cpus)):
                    continue
                rows.append({
                    "build": b["name"], "gpu": gpus[x[0]], "cpu": cpus[x[1]],
                    "ram": x[2], "fps": float(x[5]),
                    "low": (float(x[6]) if x[6] is not None else None),
                })

    out = {"updated": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
           "samples": len(rows), "tiers": []}

    for tier in CONFIG_TIERS:
        gset = set(_norm_hw(g) for g in tier["gpus"])
        agg = {}
        for r in rows:
            if _norm_hw(r["gpu"]) in gset:
                agg.setdefault(r["build"], []).append(r)

        scored = []
        for build, rs in agg.items():
            fps_list = sorted(x["fps"] for x in rs)
            n = len(fps_list)
            if n < 5:
                continue
            med = fps_list[n // 2]
            lows = [x["low"] for x in rs if x["low"]]
            stab = (sorted(lows)[len(lows) // 2] / med) if lows and med else 0.7
            stab = min(1.0, max(0.0, stab))
            trust = min(1.0, math.log(n + 1) / math.log(101))
            scored.append({
                "build": build, "med": round(med, 1), "lo": round(fps_list[0], 1),
                "n": n, "stab": round(stab * 100),
                "score": round(med * 0.45 + stab * 30 * 0.25 + trust * 30 * 0.30, 1),
            })
        scored.sort(key=lambda x: -x["score"])
        covered = [g for g in tier["gpus"]
                   if any(_norm_hw(r["gpu"]) == _norm_hw(g) for r in rows)]
        out["tiers"].append({
            "key": tier["key"], "label": tier["label"], "example": tier["example"],
            "desc": tier["desc"], "covered": covered, "top": scored[:3],
        })
        print(f"    [config] {tier['label']}: " +
              " / ".join(f"{s['build']} {s['med']}fps" for s in scored[:3]))

    try:
        json.dump(out, open(REC_CACHE, "w", encoding="utf-8"), ensure_ascii=False, indent=0)
    except Exception:
        pass
    print(f"    [config] 共 {len(rows)} 条样本，已重算三档推荐")
    return out


def fetch_gtahub():
    """抓取 GTAHUB（Gitea 实例）的仓库榜单，按 stars 排序。
    返回 {updated, repos:[{name,url,desc,stars,forks,lang,updated,new,versions[]}]}"""
    # 缓存
    cache = {}
    if os.path.exists(GTAHUB_CACHE):
        try:
            cache = json.load(open(GTAHUB_CACHE, encoding="utf-8"))
        except Exception:
            cache = {}
    try:
        fresh = cache.get("fetchedAt") and (
            time.time() - datetime.datetime.fromisoformat(
                cache["fetchedAt"].replace("Z", "+00:00")).timestamp()) < GTAHUB_TTL
    except Exception:
        fresh = False
    if fresh and cache.get("data"):
        print(f"  [gtahub] 缓存命中（{len(cache['data'].get('repos') or [])} 个仓库）")
        return cache["data"]

    repos = []
    per_page = 12
    for page in range(1, 4):
        try:
            d = _gtahub_get(f"{GTAHUB_BASE}/repos/search?limit={per_page}&page={page}&sort=stars&order=desc")
        except Exception as ex:
            print(f"  [gtahub] page{page} 失败: {str(ex)[:50]}")
            break
        rows = d.get("data") or []
        if not rows:
            break
        for r in rows:
            if len(repos) >= GTAHUB_TOP:
                break
            repos.append({
                "name": r.get("full_name") or "",
                "url": r.get("html_url") or "",
                "desc": (r.get("description") or "").strip(),
                "stars": r.get("stars_count") or 0,
                "forks": r.get("forks_count") or 0,
                "lang": r.get("language") or "",
                "updated": r.get("updated_at") or "",
                "archived": bool(r.get("archived")),
                "versions": [],
            })
        if len(repos) >= GTAHUB_TOP:
            break
        time.sleep(0.3)

    # 为前 N 名 + 置顶项目抓 releases（最多 3 个）
    rel_targets = list(repos[:GTAHUB_REL_LIMIT])
    for pname in GTAHUB_PINNED:
        for r in repos:
            if r["name"] == pname and r not in rel_targets:
                rel_targets.append(r)
    for r in rel_targets:
        try:
            rel = _gtahub_get(f"{GTAHUB_BASE}/repos/{r['name']}/releases?limit=5")
            vs = []
            for x in rel:
                at = x.get("created_at") or x.get("published_at")
                if at:
                    vs.append({
                        "tag": x.get("tag_name") or x.get("name") or "",
                        "at": at,
                        "url": x.get("html_url") or r["url"],
                    })
            vs.sort(key=lambda z: z["at"], reverse=True)
            r["versions"] = vs[:3]
        except Exception:
            pass
        time.sleep(0.2)

    # 置顶：把指定项目移到最前（保持内部顺序）
    pinned_rows, others = [], []
    for r in repos:
        (pinned_rows if r["name"] in GTAHUB_PINNED else others).append(r)
    if pinned_rows:
        repos = pinned_rows + others
        print(f"  [gtahub] 置顶 {len(pinned_rows)} 个项目：{[x['name'] for x in pinned_rows]}")

    data = {
        "updated": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": "git.gtahub.st",
        "pinned": GTAHUB_PINNED,
        "repos": repos,
    }
    try:
        json.dump({
            "fetchedAt": data["updated"],
            "data": data,
        }, open(GTAHUB_CACHE, "w", encoding="utf-8"), ensure_ascii=False, indent=0)
    except Exception:
        pass
    print(f"  [gtahub] 抓到 {len(repos)} 个仓库，{sum(1 for r in repos if r['versions'])} 个有版本")
    return data


def collect_english(snap):
    """收集需要翻译的英文文本"""
    arr = []
    for n in snap["tracker"].get("news") or []:
        if n.get("title"):
            arr.append(n["title"])
        if n.get("dek"):
            arr.append(n["dek"])
    for h in snap["tracker"].get("headlines") or []:
        if h.get("title"):
            arr.append(h["title"])
    for x in snap["tracker"].get("efforts") or []:
        if x.get("summary"):
            arr.append(x["summary"])
        for h in (x.get("highlights") or []):
            if h:
                arr.append(h)
        for b in (x.get("blockers") or []):
            if b:
                arr.append(b)
    for m in snap["mods"].get("mods") or []:
        d = (m.get("gh") or {}).get("description")
        if d:
            arr.append(str(d)[:200])
    p = snap.get("pinned") or {}
    if p.get("text"):
        arr.append(p["text"])
    # 去重
    seen, uniq = set(), []
    for t in arr:
        t = str(t).strip()
        if t and t not in seen:
            seen.add(t)
            uniq.append(t)
    return uniq

# 生成 HTML 模板，数据稍后以 JSON 注入（避免 f-string 与 JS 大括号冲突）
TEMPLATE = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1.0">
<title>GTA6 移植项目 · 中文实时看板</title>
<style>:root{color-scheme:dark;--bg:#0d0e19;--txt:#f6f5fc;--sub:#b3b5cc;--line:#ffffff17;--cyan:#65e4df;--amber:#ffbe83;--green:#83eaa9;--purple:#c2adff;--red:#ff819e;--pink:#ff8cac;--paper:rgba(25,26,45,.94);--edge:18px;--space:20px;--mast:65px}
*{box-sizing:border-box;margin:0;padding:0}
html{scroll-padding-top:calc(var(--mast) + 14px);scroll-behavior:smooth;background:var(--bg)}
body{color:var(--txt);font:14px/1.6 'Segoe UI','PingFang SC','Microsoft YaHei',sans-serif;font-variant-numeric:tabular-nums;overflow-wrap:anywhere;isolation:isolate}
body:before,body:after{content:'';position:fixed;pointer-events:none;z-index:-2;inset:-10px}
body:before{background:url('assets/bg-vicecity.jpg') center 30%/cover;filter:blur(5px) brightness(.78)}
body:after{background:linear-gradient(180deg,#110f23a6,#0e1020e6 70%),linear-gradient(105deg,#481c4866,#0d31464d);z-index:-1}
a{color:var(--cyan);text-decoration:none}button,summary{font:inherit;color:inherit;cursor:pointer}button{background:none;border:0}a,button,summary,.card,.voice,.rrow{transition:background-color .18s,border-color .18s,color .18s,box-shadow .18s}a:focus-visible,button:focus-visible,summary:focus-visible{outline:3px solid var(--amber);outline-offset:2px}a:hover{color:white}::selection{background:#974963;color:white}
body.share-mode .owner-only,body:not(.share-mode) .share-only,[hidden]{display:none!important}
.wrap{width:min(1320px,94%);margin-inline:auto}.mast{position:sticky;top:0;z-index:20;background:#10111fee;backdrop-filter:blur(18px);border-bottom:1px solid var(--line)}.mast-inner,.tools,nav,.brand{display:flex;align-items:center}.mast-inner{height:calc(var(--mast) - 1px);gap:34px}.brand img{object-fit:contain;width:63px;height:44px}.tools{margin-left:auto;gap:8px}.tools button,.proj-more button{display:inline-flex;align-items:center;justify-content:center;gap:6px;padding:0 14px;border:1px solid #ffffff26;background:#ffffff08;border-radius:10px;min-height:36px;font-size:13px;font-weight:600}.tools #btnRefresh{background:var(--amber);color:#241722;border-color:transparent}.tools #btnRefresh:hover{background:#ffcfaa}nav{height:100%;gap:clamp(15px,2.4vw,34px)}nav a{position:relative;color:var(--sub);font-weight:600;display:flex;align-items:center;height:100%;white-space:nowrap}nav a[aria-current]{color:#fff}nav a[aria-current]:after{content:'';position:absolute;inset:auto 0 -1px;height:3px;background:linear-gradient(90deg,var(--amber),var(--pink));border-radius:3px}
main{padding:22px 0 40px}.feature,.overview:not(:empty),.block,.src-decl,.admin-body{border:1px solid var(--line);border-radius:var(--edge);background:var(--paper);box-shadow:0 8px 28px #05051726;min-width:0}.feature{overflow:hidden;background:#19172a}.hero{position:relative;display:flex;align-items:center;min-height:184px;isolation:isolate;background:radial-gradient(ellipse 74% 160% at 0% 100%,#582745 0%,#271f3a 50%,#171a31 100%)}.hero-deco{position:absolute;right:0;top:0;width:55%;height:100%;object-fit:cover;object-position:62% 34%;z-index:-2}.hero:after{content:'';position:absolute;inset:0;z-index:-1;background:linear-gradient(90deg,transparent 34%,#231f3800 39%,#211e36 45%,#211e36c4 50%,#211e363b 64%,transparent 73%);pointer-events:none}.hero-copy{padding:24px 32px;max-width:63%}.eyebrow,.shortcuts,.stamp{display:flex;gap:10px;align-items:center;font-weight:600;color:#ffe0ce;font-size:13px;letter-spacing:1px}h1{font-size:clamp(28px,3.3vw,46px);font-weight:850;letter-spacing:-1.4px;margin:10px 0;line-height:1.22;text-shadow:0 3px 20px #08081d4d}h1 span{color:#ffb08c;margin-right:.24em}.phone{display:none}.stamp{color:#ddd7ea;font-size:12px;letter-spacing:.2px;font-weight:400}.stamp b{font-weight:500}.shortcuts{gap:20px;letter-spacing:0}.shortcuts a{color:#ffe1cb;border-bottom:1px solid #ffbc9066}.shortcuts a:hover{color:white}
.kpis{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));border-top:1px solid #ffffff20;background:linear-gradient(115deg,#27213a,#191d31 85%)}.kpi{position:relative;padding:15px 10%;display:grid;align-content:start;gap:1px}.kpi+.kpi:before{content:'';position:absolute;left:0;top:21px;bottom:21px;border-left:1px solid var(--line)}.kpi .l{order:-1;font-size:13px;color:#d3d1e4;font-weight:500}.v{font-size:clamp(26px,2.6vw,34px);font-weight:750;line-height:1.3;letter-spacing:-.5px}.cyan{color:var(--cyan)}.green{color:var(--green)}.purple{color:var(--purple)}.amber{color:var(--amber)}.kpi-src{font-size:12px;color:var(--sub)}.kpi-live:before,.live-dot{content:'';display:inline-block;background:var(--green);width:6px;height:6px;margin-right:7px;border-radius:50%;vertical-align:2px}.live-dot:not(.ok){background:var(--amber)}.live-dot.err{background:var(--red)}
.admin-line{display:flex;justify-content:space-between;font-size:13px;color:#d1cce1;position:relative;padding:12px 3px}.admin-line details{flex:1}.admin-line summary{width:fit-content}.admin-line summary:hover,.admin-line details[open] summary{color:var(--amber)}.sync{position:absolute;right:4px;top:12px;font-size:12px}.admin-body{padding:18px 22px;margin:10px -3px 4px;line-height:1.9}.admin-body ul{list-style:none}.admin-body .sec{font-weight:700;border-top:1px solid var(--line);margin-top:12px;padding-top:10px}.admin-body .src a{display:inline-block;margin-right:15px}.visits{display:flex;gap:10px;flex-wrap:wrap;align-items:center;border-bottom:1px solid var(--line);padding-bottom:10px;margin-bottom:10px}.vs-badge{vertical-align:middle;height:19px}.vs-item b{color:var(--cyan)}.vs-note{margin-left:auto}.share-mode .feature{margin-bottom:var(--space)}
.overview:not(:empty){margin-bottom:var(--space);background:linear-gradient(100deg,#1e2337eb,#191a2df2)}.ov-card{display:grid;grid-template-columns:minmax(0,1.12fr) minmax(340px,1fr);gap:12px 30px;align-items:center;padding:18px 24px}.ov-title,.bw-row,.ov-unrel{grid-column:1}.ov-title{display:flex;align-items:baseline;gap:12px;font-size:16px;font-weight:700}.ov-sub,.ov-unrel,.bw-pred,.bw-tl{font-size:12px;font-weight:400;color:var(--sub)}.ov-unrel b{color:var(--amber)}.bw-row{display:grid;grid-template-columns:63px minmax(40px,1fr) 47px;gap:8px;align-items:center}.bw-tag{font-weight:700;font-size:12px}.nv{color:#b0e776}.amd{color:#ff8a99}.bw-barwrap{display:flex;align-items:center;gap:12px;min-width:0}.bw-bar,.star-bar,.bar,.rec-bar{height:7px;background:#ffffff13;border-radius:5px;position:relative;flex:1}.bw-bar i,.bar i,.star-bar i,.rec-bar i{display:block;height:100%;border-radius:inherit;max-width:100%}.bw-bar i{background:currentColor}.bw-tick{position:absolute;width:1px;height:11px;top:-2px;background:#fff9}.bw-avs{display:flex;align-items:center;padding-left:6px}.bw-av,.r-av{height:24px;width:24px;object-fit:cover;background:#30344d;border-radius:50%;border:2px solid #202338;font-size:0}.bw-av{margin-left:-6px}.bw-av:hover{z-index:1;border-color:#fff}.r-av{vertical-align:middle;margin-right:6px}.bw-pct{text-align:right;font-weight:750;font-size:17px}.bw-timers{grid-area:1/2/5/3;display:grid;grid-template-columns:1fr 1fr;gap:10px;align-items:stretch}.bw-timer{padding:14px 8px;background:#0c10205c;border-radius:12px;display:grid;justify-items:center;gap:5px;border:1px solid var(--line)}.bw-timer b{font-size:clamp(16px,1.65vw,23px);line-height:1.3;color:var(--cyan);white-space:nowrap}.bw-timer i{font-size:12px;font-weight:500;font-style:normal;margin:0 3px}.bw-timer .hot{color:var(--amber)}.bw-pred{grid-column:2;text-align:center}
.layout{display:grid;grid-template-columns:minmax(0,1fr) clamp(315px,27vw,370px);gap:var(--space);align-items:start}.stack{display:grid;grid-template-columns:minmax(0,1fr);gap:var(--space);min-width:0}.block,.src-decl{padding:20px;position:relative}.block:after{content:'';position:absolute;right:12px;top:11px;width:23px;height:14px;pointer-events:none;background:center/contain no-repeat url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 23 14'%3E%3Cpath d='M1 1H22V13M11 4H19V8' fill='none' stroke='%23ffac92' opacity='.65'/%3E%3C/svg%3E")}
h2,.sd-head{font-size:18px;letter-spacing:.2px;line-height:1.4;font-weight:720;display:flex;gap:6px 12px;align-items:center;flex-wrap:wrap;margin:0 10px 16px 0}h2:before,.sd-head:before{content:'';height:17px;width:4px;transform:skewX(-13deg);border-radius:1px;background:linear-gradient(var(--amber),var(--pink))}h2 small,.sd-head small{font-size:12px;font-weight:400;color:var(--sub)}.race{padding-bottom:0}.tabs,.rec-tabs,.bw-filters{display:flex;gap:4px;flex-wrap:wrap;background:#0e1021b8;padding:4px;border-radius:12px;margin-bottom:14px}.tab,.rec-tab,.bw-f{min-height:38px;padding:6px 8px;border-radius:9px;color:#c4c5d6;font-weight:600;font-size:13px;flex:auto}.cnt{display:inline-block;font-size:11px;margin-left:6px;font-weight:600;opacity:.82}.tab.on,.rec-tab.on,.bw-f.on{color:#fff;background:#39324e;box-shadow:inset 0 0 0 1px #ffb6a058}.tab.on .cnt{color:var(--amber)}.tab:not(.on):hover,.rec-tab:not(.on):hover,.bw-f:not(.on):hover,.btn:hover{background-color:#ffffff12;color:#fff}.bw-filters{max-width:440px;margin:10px 0;background:#ffffff06}.bw-f{font-size:12px;min-height:32px}.gh-head,.bw-src,.bfoot,.rec-foot,.rec-desc,.rec-cov,.nd,.vsrc,.cmeta,.rmeta{font-size:12px;color:var(--sub);font-weight:400;line-height:1.7}.gh-head,.bw-src{margin-bottom:10px}
.thead,.rrow{display:grid;grid-template-columns:30px minmax(0,1fr) 68px minmax(54px,.29fr) 64px 82px;align-items:center;gap:10px}.thead{padding:7px 4px;color:#c6c5d9;font-size:12px}.thead span:nth-child(3),.thead span:nth-child(5){text-align:right}.thead span:first-child{text-align:center}.rrow{border-top:1px solid var(--line);padding:15px 4px}.rrow.top{background:linear-gradient(90deg,#ffb98609,transparent 58%)}.rrow:hover,.voice:hover,.news-item:hover{background-color:#ffffff06}.rk{color:#a8acc5;text-align:center;font-size:15px;font-weight:700}.top .rk{color:var(--amber)}.rname{font-size:15px;font-weight:700;min-width:0}
.rname .plink{color:inherit;text-decoration:none;border-bottom:1px solid transparent;transition:.15s}
.rname .plink:hover{color:var(--amber);border-bottom-color:#ffbe8366}.rmeta{margin-top:4px}.rname a:hover{text-decoration:underline}.rpct,.rfps{font-size:16px;font-weight:730;text-align:right}.rpct{color:var(--amber)}.rfps{color:var(--cyan)}.rfps small{font-size:11px;color:var(--sub);font-weight:500;display:block}.star-bar i{background:var(--amber)}.rlinks{display:grid;justify-items:stretch;gap:5px}.mini,.ver,.lnk,.nsrc a,.vsrc a{color:#b9eee9;display:inline-flex;justify-content:center;align-items:center;border-radius:7px;min-height:29px;padding:4px 8px;font-size:12px;line-height:1.4;font-weight:550;background:#67ddd610;border:1px solid #67ddd629;text-align:center;max-width:100%}.mini:hover,.ver:hover,.lnk:hover,.nsrc a:hover,.vsrc a:hover{color:white;background-color:#48caca26;border-color:#74ece987}.vers,.clinks,.nsrc{display:flex;gap:6px;flex-wrap:wrap;margin-top:7px}.ver{color:#d7d7eb;background:#ffffff04;border-color:#ffffff1c;gap:6px;flex-wrap:wrap}.ver.latest{color:#ffca99;background:#fcad6b10;border-color:#ffba763d}.ver i{font-style:normal;color:#afb1c8;font-size:11px}.ver.none{border:0;background:none;font-weight:400;color:var(--sub);padding:0;min-height:0}.ver.gone{color:#ffa7b8;background:#ff819e12;border-color:#ff819e3d;font-weight:600}.st,.ver-tag,.bad,.vt,.lang,.new-badge,.rec-chip{font-size:11px;padding:2px 6px;line-height:1.5;display:inline-block;font-weight:600;color:#c5cadc;border-radius:5px;background:#ffffff0c;vertical-align:1px;margin:2px 2px 2px 4px}.st-test,.ok,.vt-mod,.bad{color:var(--green);background:#82eaaa13}.est,.vt-pin{color:var(--amber);background:#ffbe8317}.vt-auth,.watch{color:#cebbff;background:#c2adff14}.vt-test{color:var(--cyan);background:#65e4df16}.priv,.nuke,.lnk.dm{color:#ffa7b8;background:#ff819e12}.new-badge{background:linear-gradient(100deg,#ff9975,#ff81a5);color:#281425;text-transform:uppercase;font-weight:800;letter-spacing:.4px;padding:1px 6px}.newtip{font-size:12px;color:var(--amber)}.upd{display:inline-block;color:#b9c6eb}.bfoot{padding:14px 0 18px;border-top:1px solid var(--line)}
.rec-tabs{margin-bottom:12px}.rec-tab{flex:1}.rec-cfg{font-weight:700;line-height:1.55;font-size:14px;color:#fff0e1}.rec-desc{margin:4px 0 12px}.rec-item{border-top:1px solid var(--line);padding:13px 0}.rec-top,.vh{display:flex;align-items:center;gap:7px}.rec-name,.vname{font-weight:700}.rec-fps{font-size:17px;color:var(--cyan);font-weight:700;margin-left:auto;white-space:nowrap}.rec-fps i{font-size:11px;font-weight:500;font-style:normal;margin-left:3px}.rec-bar{margin:7px 0;height:5px}.rec-meta,.rec-foot,.vtime{color:#b1b4cc;font-size:12px}.rec-cov{border-top:1px dashed #ffffff20;padding:10px 0}.rec-chip{margin-left:0;font-weight:400}.rec-foot{font-size:11.5px}.vh{flex-wrap:wrap}.vt{margin-left:0}.vtime{margin-left:auto;white-space:nowrap}.vtext,.csum,.ndek{margin-top:7px;color:#d4d6e6;line-height:1.8;font-size:14px}.vsrc b{font-weight:400;margin-right:6px}.vsrc{margin-top:8px}.voice{padding:14px 0;border-top:1px solid var(--line)}.voice:first-child{padding-top:0;border:0}.voice:last-child{padding-bottom:0}.fb-grid,.grid,.two,.news,.sd-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}.fb-grid{grid-template-columns:repeat(3,minmax(0,1fr))}.card,.fb,.sd-item{display:flex;flex-direction:column;gap:5px;padding:15px;background:#ffffff04;border:1px solid var(--line);border-radius:12px;min-width:0}.card:hover,.fb:hover,.sd-item:hover{background:#ffffff09;border-color:#6cddd65e}.fb span,.sd-desc,.sd-host{font-size:12px;color:var(--sub)}.cname,.nt{font-size:15px;font-weight:700}.csum{margin:0 0 8px}.clinks{margin-top:auto}.proj-more{grid-column:1/-1;text-align:center}.rest{font-size:12px;color:var(--sub)}.two,.news-panel{gap:var(--space);margin-top:var(--space)}.listbox li{list-style:none;padding:12px 0;border-top:1px solid var(--line);font-size:13px;color:#c2c3da;line-height:1.75}.listbox li a{font-size:14px;font-weight:600}.listbox li:last-child{padding-bottom:0}#headlines a{color:var(--txt)}#headlines a:hover{color:var(--amber)}.news{gap:0 28px}.news-item{border-top:1px solid var(--line);padding:15px 0}.cat{margin-left:8px;color:var(--amber)}.nt{margin:5px 0}.nsrc{margin-top:10px}.tail-deco{display:flex;height:160px;justify-content:space-between;position:relative;margin:14px auto 0}.tail-deco:before{content:'';position:absolute;inset:50% 25% auto;border-top:1px solid #ffffff2b}.t1,.t2{width:40%;opacity:.78}.t1{background:url('assets/deco/jason.webp') left bottom/contain no-repeat}.t2{background:url('assets/deco/lucia.webp') right bottom/contain no-repeat}.sd-grid{grid-template-columns:repeat(4,minmax(0,1fr))}.sd-name{font-weight:700}.sd-note,.sd-foot,footer{color:var(--sub);font-size:12px;line-height:1.85;margin-top:15px}.sd-note b{color:#d8daec}.sd-foot,footer{text-align:center}.back{position:fixed;bottom:calc(18px + env(safe-area-inset-bottom));right:14px;background:#29273df2;border:1px solid #ffffff30;border-radius:50%;color:var(--txt);padding:11px;line-height:0;z-index:10;box-shadow:0 4px 20px #06081355}
@media(max-width:1199px){:root{--space:14px}.wrap{width:96%}.block{padding:16px}.race{padding-bottom:0}.thead,.rrow{grid-template-columns:24px minmax(0,1fr) 62px 54px 54px 76px;gap:6px}.mast-inner{gap:22px}.fb-grid{grid-template-columns:repeat(2,minmax(0,1fr))}.tabs{display:grid;grid-template-columns:1fr 1fr}.hero-copy{padding-left:24px}.kpi{padding:14px 8%}.rmeta{font-size:12px}.bw-avs{gap:0}.bw-av{width:20px;height:20px}.ov-card{gap:10px 16px;padding:16px}}
@media(max-width:959px){.layout{grid-template-columns:1fr}.stack{display:contents}.race{order:1}.gear{order:2}.talk{order:3}.entry{order:4}.library{order:5}.rec-list{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:15px}#voices{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}.voice{padding:10px 0}.voice:first-child{padding-top:10px}.tabs{display:flex}.tools button{padding-inline:10px}.mast-inner{gap:14px}.mast nav{gap:14px}.mast nav a{font-size:13px}.ov-card{grid-template-columns:1fr}.bw-timers{grid-area:auto;grid-column:1;grid-template-columns:1fr 1fr}.bw-pred{grid-column:2}.bw-timer{padding:8px}.bw-av{height:24px;width:24px}.sd-grid{grid-template-columns:1fr 1fr}}
@media(max-width:780px){:root{--mast:99px;--edge:15px}.mast-inner{flex-wrap:wrap;gap:0;align-content:center}.mast nav{width:100%;order:3;justify-content:space-between;gap:8px;height:40px;overflow-x:auto;scrollbar-width:none}.mast nav a{font-size:13px}.mast nav a[aria-current]:after{bottom:0}.brand img{width:56px;height:42px}.mast .brand,.tools{height:55px}.tools button{min-height:38px}.hero-copy{padding:20px;max-width:58%}h1{font-size:clamp(23px,4.8vw,33px);letter-spacing:-.5px}.hero{min-height:158px}.phone{display:block}.stamp,.shortcuts{display:block;line-height:1.6}.stamp b,.shortcuts a{display:inline-block;margin-right:8px}.kpis{grid-template-columns:repeat(2,minmax(0,1fr))}.kpi:nth-child(3):before{display:none}.kpi:nth-child(n+3){border-top:1px solid var(--line)}.kpi{padding:12px 16px}.kpi .l{font-size:12px}.kpi-src{font-size:11px}.kpi .v{font-size:25px}.wrap{width:calc(100% - 24px)}main{padding-top:12px}.hero-deco{width:59%;object-position:63% center}.hero:after{background:linear-gradient(90deg,transparent 22%,#2e213e 41%,#211e3666 57%,transparent 72%)}.tabs{display:grid;grid-template-columns:1fr 1fr}.tab,.rec-tab,.bw-f{min-height:42px}.thead{display:none}.rrow{grid-template-columns:23px minmax(0,1fr) max-content;grid-template-areas:'r n p' 'r n f' '. b b' '. l l';gap:5px 8px;padding:14px 0}.rk{grid-area:r;align-self:start;margin-top:1px}.rname{grid-area:n}.rpct{grid-area:p;align-self:start}.rbar{grid-area:b;margin:6px 0}.rfps{grid-area:f;align-self:start}.rlinks{display:flex;gap:8px;grid-area:l;flex-wrap:wrap}.mini,.ver,.lnk,.nsrc a,.vsrc a{min-height:36px}.mini{flex:1}.ver{padding:4px 7px}.ver.none{min-height:0}.rmeta{line-height:1.8}.rfps small{display:inline;margin-left:3px}.ver i{font-size:11px}.rrow:first-child{border:0}.grid,.news,.two{grid-template-columns:1fr}.rec-list{display:block}.sd-grid{gap:7px}.sd-item{padding:10px}.tools .btn{font-size:12px}.ov-title{flex-wrap:wrap;gap:4px 10px}.ov-sub{font-size:11px}.ov-unrel,.rec-meta{font-size:12px}.bw-avs{margin-top:6px;flex-wrap:wrap}.bw-barwrap{display:block}.bw-av{width:19px;height:19px;margin-left:-3px}.bw-row{grid-template-columns:52px minmax(0,1fr) 43px;align-items:start}.bw-bar{margin-top:6px}.bw-pct{font-size:15px}.bw-timer b{font-size:clamp(14px,4vw,18px)}.bw-timer{padding-inline:2px}.bw-timers{gap:6px}.tail-deco{height:110px}.fb{padding:12px}.proj-more button{min-height:44px}.admin-line{font-size:12px}.sync{font-size:11px}.admin-body{padding:14px}.back{right:8px}.ov-card{gap:7px;padding:14px}.bw-tl,.bw-pred{font-size:11px}}
@media(max-width:560px){#voices{display:block}.voice:first-child{padding-top:0}.voice{padding:16px 0}.mast nav a{font-size:12px}.block{padding:14px}.race{padding-bottom:0}.hero-copy{padding:15px 14px;max-width:61%}.hero{min-height:164px}.eyebrow{font-size:11px;letter-spacing:0;gap:5px}.eyebrow svg{width:26px}.shortcuts{font-size:11px}.stamp{font-size:11px}.kpi{padding:11px 13px}.kpi .l{min-height:20px}.kpi-src{font-size:11px}.tab{padding:4px;font-size:12px}.sd-grid{grid-template-columns:1fr 1fr}.sd-desc,.sd-host{font-size:11px}h2{font-size:16px;margin-bottom:12px}h2 small{font-size:11px}.rrow{grid-template-columns:minmax(0,1fr) auto;grid-template-areas:'n p' 'n f' 'b b' 'l l';position:relative}.rk{position:absolute;grid-area:auto;left:0;top:14px;width:21px;border-radius:5px;font-size:12px;background:#ffffff0e}.rname{text-indent:28px}.rname>*{text-indent:0}.rmeta,.vers,.newtip{margin-left:0}.rname{font-size:14px}.rpct,.rfps{font-size:15px}.st,.bad,.ver-tag,.lang{margin-left:2px}.ver{min-height:36px}.vtext,.csum,.ndek{font-size:13.5px}.sd-note{font-size:12px}.src-decl{padding:14px}.tools{gap:6px}}
@media(max-width:374px){.hero-copy{max-width:65%}.kpi{padding:9px}.kpi .l{font-size:11px}.tabs{gap:3px}.tab{font-size:11px}.cnt{margin-left:3px}.mast nav{gap:12px}.admin-line{flex-wrap:wrap;gap:4px}.sync{position:static}.sd-grid{grid-template-columns:1fr}.bw-timer b{font-size:13px}.bw-timers{grid-template-columns:1fr}.bw-pred{grid-column:1}.rec-meta{font-size:11px}.fb-grid{grid-template-columns:1fr}}
@media(prefers-reduced-motion:reduce){html{scroll-behavior:auto}*{transition:none!important}}
</style>
</head>
<body id="top">
<header class="mast"><div class="wrap mast-inner">
<a class="brand" href="#top" aria-label="GTA VI 返回顶部"><img src="assets/logo.png" alt="Grand Theft Auto VI" width="72" height="48"></a>
<nav aria-label="板块导航"><a href="#top" aria-current="location">总览</a><a href="#race">排行榜</a><a href="#gear">配置推荐</a><a href="#talk">社区声音</a><a href="#library">项目仓库</a><a href="#press">资讯</a></nav>
<div class="tools"><button id="btnTrans" class="btn primary on">查看原文</button><button class="btn" id="btnRefresh"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M21 4v6h-6M3 20v-6h6M4 9a8.5 8.5 0 0 1 15-3l2 4M20 15a8.5 8.5 0 0 1-15 3l-2-4"/></svg>立即更新</button></div>
</div></header>
<main class="wrap">
<section class="feature" aria-labelledby="main-title">
<div class="hero">
<img class="hero-deco" src="assets/deco/pair-club.webp" alt="" fetchpriority="high">
<div class="hero-copy">
<div class="eyebrow"><svg width="41" height="12" viewBox="0 0 41 12" aria-hidden="true"><path d="M0 12L7 0H23L16 12Z" fill="#ffad72"/><path d="M19 12L26 0H33L26 12Z" fill="#ff7998"/><path d="M29 12L36 0H41L34 12Z" fill="#bc91ff"/></svg><span class="owner-only">创作者版</span><span class="share-only">大白兔 · 整理分享</span></div>
<h1 id="main-title">GTA6 <span>PC 移植</span><br class="phone">中文实时看板</h1>
<div class="stamp owner-only">数据时间 <b id="stamp">—</b></div>
<div class="share-only shortcuts"><a href="#race">查看排行榜 ↓</a><a href="#gear">按配置选启动器 ↓</a></div>
</div></div>
<div class="kpis" id="kpis"></div>
</section>
<div class="admin-line owner-only"><details id="admin"><summary>访问统计与使用说明</summary>
<div class="admin-body"><div class="visits owner-only" id="visitsBox">
  <span class="vs-item">👁 页面访问
    <img class="vs-badge" src="https://hits.sh/gu1921859237-commits.github.io/gta6-port-cn.svg?label=views&color=00d4ff" alt="页面访问量" loading="lazy">
  </span>
  <span class="vs-sep">·</span>
  <span class="vs-item">⭐ Star <b id="vsStars">—</b></span>
  <span class="vs-sep">·</span>
  <span class="vs-item">🍴 Fork <b id="vsForks">—</b></span>
  <span class="vs-sep">·</span>
  <span class="vs-item">👀 关注 <b id="vsWatch">—</b></span>
  <span class="vs-sep">·</span>
  <span class="vs-item">📦 仓库浏览 <b id="vsRepoViews">—</b></span>
  <span class="vs-note" id="vsNote">数据加载中…</span>
</div>

<p class="owner-only">数据来自 PortWatch 社区实测（每 3 小时刷新）。本页已内嵌完整数据快照，分享出去打开即看中文；数据后台定时构建，每次打开页面自动取最新版。</p>
<p id="stamp2">—</p><div class="notice owner-only"><b>全中文内置</b> · 无需网页嵌入，打开即见，不会白屏。已默认中文显示，点右上按钮可切换查看英文原文。</div>
<div class="owner-only">
<div class="sec">说明 <small>分享与更新</small></div>
<div class="listbox"><ul>
  <li><b>分享：</b>把本 HTML 文件发给别人，双击打开即可看到完整中文数据（无需服务器）。</li>
  <li><b>数据更新：</b>后台定时构建最新数据；每次访问页面时检测一次 version.json，有新版会自动刷新。</li>
  <li><b>强制刷新：</b>在生成端运行 <code>python generate_tracker.py</code> 重新生成。</li>
  <li><b>两种模式：</b>本页为自己看版本；在网址后加 <code>?share=1</code> 即为访客版（署名大白兔，隐藏说明）。</li>
</ul></div>
<div class="src">数据源：
  <a href="https://portwatch-vi.xyz/data/community.json" target="_blank">community.json（榜单）</a>
  <a href="https://portwatch-vi.xyz/data/tracker.json" target="_blank">tracker.json（项目/新闻）</a>
  <a href="https://portwatch-vi.xyz/data/mods.json" target="_blank">mods.json（MOD）</a>
  <a href="https://portwatch-vi.xyz/" target="_blank">PortWatch 官网</a>
</div>
</div>
</div></details><span class="sync"><span class="live-dot" id="dot"></span><span id="syncTxt">等待更新…</span></span></div>
<section aria-label="可玩度与倒计时" class="overview" id="overview"></section>
<div class="layout"><div class="stack feed">
<section id="race" class="race block">
<h2>实时排行榜 <small class="owner-only">社区实测分 · 每次访问取最新</small><small class="share-only">每次访问取最新数据</small></h2>
<div class="tabs" id="boardTabs" role="group" aria-label="切换榜单"></div>
<div class="board" id="board"></div>
</section>
<section id="entry" class="entry block"><h2>社区反馈与入口 <small>全部可点击</small></h2><div class="fb-grid" id="fb"></div></section>
<section id="library" class="library block"><h2>项目仓库与实测证据 <small id="projCnt">—</small></h2><div class="grid" id="projects"></div></section>
</div><div class="stack rail"><aside id="gear" class="gear block"><h2>配置推荐 <small>按你的硬件选启动器</small></h2><div id="configRec"></div></aside>
<aside id="talk" class="talk block"><h2>社区声音 <small>测试者 / 作者 / 热点</small></h2><div id="voices"></div></aside>
</div></div>
<section id="press" class="press"><div class="two"><section class="listbox block"><h2>MOD 生态 <small>标注实测可用构建</small></h2><ul id="mods"></ul></section><section class="listbox block"><h2>社区头条 <small>自动聚合</small></h2><ul id="headlines"></ul></section></div>
<section class="block news-panel"><h2>最新新闻 <small class="owner-only">已自动翻译 · 附原始报道链接</small><small class="share-only">附原文链接</small></h2><div class="news" id="news"></div></section></section>
<div class="tail-deco" aria-hidden="true"><div class="t1"></div><div class="t2"></div></div>

<!-- ===== 数据来源声明 ===== -->
<section class="src-decl">
  <div class="sd-head">📚 数据来源与声明</div>

  <div class="sd-grid">
    <a class="sd-item" href="https://portwatch-vi.xyz/" target="_blank" rel="noopener">
      <span class="sd-name">PortWatch VI</span>
      <span class="sd-desc">社区实测分数 · Lab 原始样本 · 版本追踪</span>
      <span class="sd-host">portwatch-vi.xyz</span>
    </a>
    <a class="sd-item" href="https://git.gtahub.st/explore/repos" target="_blank" rel="noopener">
      <span class="sd-name">GTA HUB</span>
      <span class="sd-desc">代码仓库榜 · Star 热度 · 版本记录</span>
      <span class="sd-host">git.gtahub.st</span>
    </a>
    <a class="sd-item" href="https://buildwatch.online/" target="_blank" rel="noopener">
      <span class="sd-name">BuildWatch</span>
      <span class="sd-desc">可玩度评分 · 预测倒计时 · 双平台进度</span>
      <span class="sd-host">buildwatch.online</span>
    </a>
    <a class="sd-item" href="https://www.rockstargames.com/VI/media" target="_blank" rel="noopener">
      <span class="sd-name">Rockstar Games</span>
      <span class="sd-desc">官方 Logo 与壁纸素材（版权归原权利人）</span>
      <span class="sd-host">rockstargames.com</span>
    </a>
  </div>

  <div class="sd-note">
    <p><b>本站性质</b>：非官方信息聚合站，收集整理公开可访问的第三方数据，供中文玩家参考。</p>
    <p><b>版权归属</b>：Grand Theft Auto、GTA VI 及相关标识为 Rockstar Games / Take-Two Interactive 的商标或注册商标。本站与二者无隶属、赞助或背书关系。</p>
    <p><b>不提供下载</b>：本站不托管、不镜像、不提供任何游戏文件、可执行程序或下载链接，仅展示公开信息与指向原始出处的链接。</p>
    <p><b>数据准确性</b>：所有分数与统计均来自上述第三方站点的公开数据，本站不做独立验证，可能存在延迟或误差，请以原始来源为准。</p>
    <p><b>素材来源</b>：页面使用的 Logo 与背景图取自 Rockstar 官方媒体页公开素材，仅用于非商业性信息展示。</p>
  </div>

  <div class="sd-foot">
    内容勿用于非法用途 · 如有侵权请联系删除 · 数据更新于 <span id="srcUpdated">—</span>
  </div>
</section>

<footer class="owner-only">信息聚合可视化 · 非官方数据 · 内容勿用于非法用途</footer>
<footer class="share-only" style="display:none">大白兔 整理分享</footer>

<a href="#top" class="back" aria-label="返回顶部" title="返回顶部" hidden><svg width="22" height="22" viewBox="0 0 24 24" stroke="currentColor" stroke-width="2" fill="none" aria-hidden="true"><path d="M5 13l7-7 7 7M12 6v15M4 3h16"/></svg></a>
</main>

<!-- 访问量观察：仅创作者版显示（访客版自动跳过） -->
<script>
(function(){
  try{
    if(document.body.classList.contains('share-mode')) return;   /* 访客版不显示 */
    var note=document.getElementById('vsNote');
    var T=(typeof TRAFFIC==='object'&&TRAFFIC)?TRAFFIC:null;
    function setNum(id,v){
      var el=document.getElementById(id);
      if(!el) return;
      if(v==null || v===''){ el.textContent='—'; return; }
      el.textContent=Number(v).toLocaleString();
    }
    if(!T){ if(note){note.textContent='暂无统计';note.className='vs-note';} return; }
    setNum('vsStars',T.stars);
    setNum('vsForks',T.forks);
    setNum('vsWatch',T.watchers);
    setNum('vsRepoViews',T.views);
    var parts=[];
    if(T.repoUpdated) parts.push('仓库更新 '+T.repoUpdated);
    if(T.views!=null) parts.push('近 '+T.days+' 天流量');
    else parts.push('仓库流量需 PAT 权限');
    if(note){
      note.textContent=parts.join(' · ');
      note.className='vs-note'+(T.views!=null?' ok':'');
    }
  }catch(e){}
})();
</script>

<script>
// 导航只改变阅读位置，数据和交互沿用原版。
(function(){
 const links=[...document.querySelectorAll('nav a')],back=document.querySelector('.back');
 const nav=document.querySelector('nav');
 let pending=false;
 function mark(){
   pending=false; back.hidden=window.scrollY<600;
   const y=document.querySelector('.mast').offsetHeight+60;
   const narrow=matchMedia('(max-width: 959px)').matches;
   const options=links.filter(a=>narrow||!['#gear','#talk'].includes(a.hash));
   const pos=a=>document.querySelector(a.hash).getBoundingClientRect().top;
   let current=options.filter(a=>pos(a)<=y).sort((a,b)=>pos(b)-pos(a))[0]||links[0];
   const selected=links.find(a=>a.hash===location.hash);
   if(selected&&Math.abs(pos(selected)-y)<75)current=selected;
   links.forEach(a=>{if(a===current)a.setAttribute('aria-current','location');else a.removeAttribute('aria-current')});
 }
 function schedule(){if(!pending){pending=true;requestAnimationFrame(mark)}}
 addEventListener('scroll',schedule,{passive:true}); addEventListener('resize',schedule);mark();
 nav.addEventListener('click',e=>{const a=e.target.closest('a');if(!a)return;links.forEach(l=>l.removeAttribute('aria-current'));a.setAttribute('aria-current','location')});
 document.addEventListener('click',e=>{if(e.target.closest('#projToggleBtn')&&!projExpanded){document.getElementById('library').scrollIntoView({block:'start'})}});
})();
</script>
<script>
/* ===== 内嵌数据快照（分享出去打开即看） ===== */
var SNAPSHOT = __SNAPSHOT__;
var DATA = JSON.parse(JSON.stringify(SNAPSHOT));
var RELEASES = __RELEASES__;
var GTAHUB = __GTAHUB__;
var TRAFFIC = __TRAFFIC__;
var CONFIG = __CONFIG__;
var BUILDWATCH = __BUILDWATCH__;
DATA.releases = RELEASES;

/* ===== 工具函数 ===== */
function esc(s){return String(s==null?'':s).replace(/[&<>"]/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]})}
function repoUrl(r){if(!r)return null;return r.indexOf('http')===0?r:'https://github.com/'+r}
function fnum(v,n){n=n==null?1:n;return (typeof v==='number')?v.toFixed(n):'—'}
function scoreColor(s){return s>=90?'linear-gradient(90deg,#ffb800,#ff4757)':s>=85?'linear-gradient(90deg,#00d4ff,#4a7bff)':'linear-gradient(90deg,#2ed573,#00d4ff)'}

/* ===== 翻译：内嵌预翻译（主）+ 本地词典（兜底） ===== */
/* 生成时已在 Python 端调用翻译接口，把结果内嵌为 PRETRANS。
   浏览器不需联网，手机端也能 100% 显示中文。 */
var PRETRANS = __PRETRANS__;
var DICT={
 'playable':'可玩','retired':'已归档','testing':'测试中','nuked':'已下架','watchlist':'观察中','tracked':'追踪中',
 'compatibility layer':'兼容层','emulator':'模拟器','static recompilation':'静态重编译','relinker + shader recompiler':'重链接器+着色器重编译',
 'high-level emulation':'高级模拟','first act':'第一幕','not playable':'尚不可玩','crashes':'崩溃','rarely crashes':'很少崩溃',
 'mod menu':'MOD菜单','launcher':'启动器','trainer':'修改器','script hooks':'脚本钩子','performance fix':'性能优化'
};
function localTrans(t){
  var s=String(t), keys=Object.keys(DICT);
  keys.sort(function(a,b){return b.length-a.length});
  keys.forEach(function(k){
    var re=new RegExp('\\b'+k.replace(/[.*+?^${}()|[\]\\]/g,'\\$&')+'\\b','gi');
    s=s.replace(re,DICT[k]);
  });
  return s;
}
/* 取译文：先查预翻译表，再查本地词典，最后原样返回 */
function translateOf(t){
  if(!t)return '';
  var k=String(t).trim();
  if(PRETRANS[k])return PRETRANS[k];
  var k2=k.slice(0,200);
  if(PRETRANS[k2])return PRETRANS[k2];
  return localTrans(k);
}

/* ===== 汉化状态 ===== */
var cnMode=true;   /* 默认中文（预翻译已内嵌，无需点击） */
function displayText(t){
  if(!t)return '';
  if(!cnMode)return esc(t);
  return esc(translateOf(t));
}
function applyTranslation(){
  renderAll();
}

/* ===== 渲染 ===== */
/* PortWatch 官网主榜口径（与官网 app.js/lab-engine.js 一致）：
   只收 status=testing、未被 nuked 的构建；某 RT 模式须 >=25 名测试者且
   fps/render/显存内存三项测全（或对应 need=0）才计入主榜。 */
var PW_MIN_TESTERS=25, PW_LADDER_SHARE=30;
var PW_PART_FIELDS={perf:['fps'],render:['render'],memory:['vramGb','ramGb']};
function pwHasNum(v){if(v==null||v==='')return false;return isFinite(Number(v));}
function pwModeEntry(b,mode){
  var m=(b.modes||{})[mode];
  if(m&&m.lab)return m;
  if(b.rt===mode&&b.lab)return b;
  if(m)return {lab:{playable:(m.score||0)>=PW_LADDER_SHARE},gta:{fps:m.fps,render:m.render}};
  return null;
}
function pwModeTesters(b,mode){
  var m=(b.modes||{})[mode];
  if(b.rt===mode){
    var v=(m&&m.testers!=null)?m.testers:b.testers;
    return v||0;
  }
  return (m&&m.testers)||0;
}
function pwModeMissing(b,mode){
  var m=pwModeEntry(b,mode);
  if(!m||!(m.lab&&m.lab.playable))return [];
  var out=[];
  for(var part in PW_PART_FIELDS){
    var fields=PW_PART_FIELDS[part],gta=m.gta||{},present=false;
    for(var i=0;i<fields.length;i++){if(pwHasNum(gta[fields[i]])){present=true;break;}}
    if(!present&&!((m.need||{})[part]===0))out.push(part);
  }
  return out;
}
function pwModeCounts(b,mode){
  if(mode!=='on'&&mode!=='off')return pwModeCounts(b,'on')||pwModeCounts(b,'off');
  return pwModeTesters(b,mode)>=PW_MIN_TESTERS&&pwModeMissing(b,mode).length===0;
}
function pwOfficialRows(){
  var nuked={};
  ((DATA.tracker&&DATA.tracker.nukedBuilds)||[]).forEach(function(n){if(n&&n.lab)nuked[n.lab]=1;});
  var builds=DATA.community.builds||{},ranked=[];
  for(var k in builds){
    var b=builds[k];
    if(((b.status||'testing')!=='testing')||nuked[k])continue;
    var cands=[];
    ['on','off'].forEach(function(mode){
      var m=(b.modes||{})[mode],view=null,score=null;
      if(b.rt===mode){
        view=Object.assign({},b,{testers:(m&&m.testers!=null)?m.testers:b.testers});
        score=(view.lab||{}).score;
      }else if(m&&(m.testers>0)){
        if(m.lab){
          view=Object.assign({},b,m,{rt:mode});
          score=(m.lab||{}).score;
        }else{
          view=Object.assign({},b,{rt:mode,testers:m.testers,
            gta:{fps:m.fps,render:m.render},
            lab:{score:m.score,playable:(m.score||0)>=PW_LADDER_SHARE}});
          score=m.score;
        }
      }
      if(view&&score!=null)cands.push({mode:mode,score:score,testers:pwModeTesters(b,mode),view:view});
    });
    var counts=cands.filter(function(c){return pwModeCounts(b,c.mode);});
    if(!counts.length)continue;
    counts.sort(function(a,b2){return b2.score-a.score||b2.testers-a.testers;});
    ranked.push({k:k,v:counts[0].view,s:counts[0].score,mode:counts[0].mode,testers:counts[0].testers});
  }
  ranked.sort(function(a,b){return b.s-a.s||b.testers-a.testers;});
  if(ranked.length)return ranked;
  var legacy=[];
  for(var k2 in builds){
    var b2=builds[k2],s2=((b2.lab||{}).score)||0;
    if(s2>0)legacy.push({k:k2,v:b2,s:s2,mode:b2.rt||'',testers:b2.testers||0});
  }
  legacy.sort(function(a,b){return b.s-a.s||b.testers-a.testers;});
  return legacy;
}

function renderKpis(){
  var d=DATA.community, rows=pwOfficialRows();
  var top=rows[0];

  /* 各来源更新时间 */
  var pwTime = (d.updated)||'';
  var bw=(typeof BUILDWATCH!=='undefined'&&BUILDWATCH)?BUILDWATCH:null;
  var hub=(typeof GTAHUB!=='undefined'&&GTAHUB)?GTAHUB:null;
  var bwTime = bw&&bw.updated ? bw.updated : '';
  var hubTime = hub&&hub.updated ? hub.updated : '';
  /* 三个榜单里最新的那个时间 */
  var allTimes=[pwTime,bwTime,hubTime].filter(function(x){return !!x}).map(function(x){return new Date(x).getTime()}).filter(function(x){return !isNaN(x)});
  var newest = allTimes.length ? new Date(Math.max.apply(null,allTimes)).toISOString() : '';

  function srcTag(name,iso){
    if(!iso) return '';
    return '<span class="kpi-src" title="来源：'+esc(name)+' · 更新时间 '+esc(iso)+'">'+esc(name)+' · <span data-ago="'+esc(iso)+'">'+fmtAgo(iso)+'</span></span>';
  }

  var html='';
  /* 卡1：最高分 —— 来自 PortWatch */
  html+='<div class="kpi"><div class="v cyan">'+(top?fnum(top.s):'—')+'%</div>'+
        '<div class="l">当前最高（'+(top?esc(top.v.name||top.k):'—')+'）</div>'+
        srcTag('PortWatch', pwTime)+'</div>';
  /* 卡2：榜首帧率 —— 来自 PortWatch */
  html+='<div class="kpi"><div class="v green">'+(top?fnum((top.v.gta||{}).fps):'—')+'</div>'+
        '<div class="l">榜首帧率（1440p 升 4K）</div>'+
        srcTag('PortWatch', pwTime)+'</div>';
  /* 卡3：社区测试者 —— 不标来源（按需求） */
  html+='<div class="kpi"><div class="v purple">'+((d.totals||{}).testers||0).toLocaleString()+'</div>'+
        '<div class="l">社区测试者</div>'+
        '<span class="kpi-src kpi-live">实时统计</span></div>';
  /* 卡4：累计实测报告 —— 不标来源（按需求） */
  html+='<div class="kpi"><div class="v amber">'+((d.totals||{}).reports||0).toLocaleString()+'</div>'+
        '<div class="l">累计实测报告</div>'+
        '<span class="kpi-src kpi-live">实时统计</span></div>';

  document.getElementById('kpis').innerHTML=html;
}

/* ===== 总览卡片：NVIDIA / AMD 双进度条 + 倒计时 ===== */
function renderOverview(){
  var el=document.getElementById('overview');
  if(!el) return;
  var d=BUILDWATCH||{};
  var ps=d.projects||[];
  if(!ps.length){
    el.innerHTML='';
    return;
  }
  /* 只统计「已发布可下载」的项目，闭源未发布的不计入排名 */
  function isReleased(p){
    return !p.comingSoon && (p.status||'') !== 'Private';
  }
  var released = ps.filter(isReleased);
  var unreleased = ps.filter(function(p){ return !isReleased(p); });

  var nv=[], amd=[];
  released.forEach(function(p){
    var v=p.vendor||[];
    if(v.indexOf('NVIDIA')>=0) nv.push(p);
    if(v.indexOf('AMD')>=0) amd.push(p);
  });
  function scoreOf(p,key){
    var vs=p.vendorScores||{};
    if(vs[key]!=null) return Number(vs[key])||0;
    return p.score||0;
  }
  var topAll = released.length ? (released[0].score||100) : 100;
  var topNv=nv.length?Math.max.apply(null,nv.map(function(x){return scoreOf(x,'nvidia')})):0;
  var topAmd=amd.length?Math.max.apply(null,amd.map(function(x){return scoreOf(x,'amd')})):0;

  function bar(name,cls,top,list,key){
    var pct=topAll>0?Math.round(top/topAll*100):0;
    var ticks=list.slice(0,14).map(function(p){
      var left=topAll>0?Math.round(scoreOf(p,key)/topAll*100):0;
      return '<span class="bw-tick" style="left:'+left+'%" title="'+esc(p.name)+' '+scoreOf(p,key)+'%"></span>';
    }).join('');
    var avatars=list.slice(0,9).map(function(p){
      if(!p.avatar) return '';
      return '<img class="bw-av" src="'+esc(p.avatar)+'" alt="'+esc(p.name)+'" loading="lazy" title="'+esc(p.name)+' '+scoreOf(p,key)+'%">';
    }).join('');
    return '<div class="bw-row">'+
      '<div class="bw-tag '+cls+'">'+name+'</div>'+
      '<div class="bw-barwrap"><div class="bw-bar '+cls+'"><i style="width:'+pct+'%"></i>'+ticks+'</div>'+
      (avatars?'<div class="bw-avs">'+avatars+'</div>':'')+'</div>'+
      '<div class="bw-pct '+cls+'">'+top+'%</div>'+
    '</div>';
  }

  var h='<div class="ov-card">';
  h+='<div class="ov-title">🎯 总览 <span class="ov-sub">BuildWatch 可玩度 · 更新于 '+esc(fmtAgo(d.updated))+'</span></div>';
  h+=bar('NVIDIA','nv',topNv,nv,'nvidia');
  h+=bar('AMD','amd',topAmd,amd,'amd');
  /* 闭源未发布项目提示 */
  if(unreleased.length){
    h+='<div class="ov-unrel">🔒 另有 <b>'+unreleased.length+'</b> 个闭源未发布项目（'+
       unreleased.map(function(p){return esc(p.name)}).join('、')+
       '），不计入排名 —— 目前无法下载</div>';
  }
  h+='<div class="bw-timers">'+
    '<div class="bw-timer"><span class="bw-tl">⏱ 自 EXE 发布</span><b id="bwExeTimer">—</b></div>'+
    '<div class="bw-timer"><span class="bw-tl">⏳ 预计可玩</span><b id="bwPredTimer" class="hot">—</b></div>'+
    (d.predictAt?('<div class="bw-pred">目标 '+esc(String(d.predictAt).slice(0,10))+'</div>'):'')+
  '</div>';
  h+='</div>';
  el.innerHTML=h;
  bwTick();
  if(!bwTimerStarted){
    bwTimerStarted=true;
    setInterval(bwTick, 1000);
  }
}

function renderBoard(){
  renderBoardTabs();
  if(boardTab==='gtahub'){ renderHubBoard(); return; }
  if(boardTab==='buildwatch'){ renderBuildWatchBoard(); return; }
  if(boardTab==='private'){ renderPrivateBoard(); return; }
  var rows=pwOfficialRows();
  var h='<div class="thead"><span>#</span><span>项目 / 状态</span><span>进度</span><span>进度条</span><span>帧率</span><span style="text-align:right">链接</span></div>';

  var NOW=Date.now();
  var SIX_H=6*3600*1000;   /* 6 小时 */

  rows.slice(0,12).forEach(function(r,i){
    var v=r.v,k=r.k,g=v.gta||{},repo=repoUrl(v.repo);
    var st=v.status, stTxt=({'testing':'测试中','retired':'已归档','nuked':'已下架'})[st]||(displayText(st||''));
    var stCls=st==='testing'?'st-test':'st-old';

    /* ----- 版本信息（按 repo 查 releases 表） ----- */
    var rels=[];
    if(v.repo){
      var rk=v.repo.indexOf('github.com')>=0?v.repo.split('github.com/').pop().replace(/^\/+|\/+$/g,''):v.repo;
      rels=(DATA.releases&&DATA.releases[rk])||[];
    }
    /* 最新版本时间 -> 是否 6 小时内更新 */
    var latestAt=null;
    if(rels.length){ latestAt=rels[0].at; }
    var isNew=false, newTip='';
    if(latestAt){
      var t=new Date(latestAt).getTime();
      if(!isNaN(t) && NOW-t < SIX_H){ isNew=true; }
    }
    /* 版本更新提示文案 */
    if(isNew){
      var mins=Math.max(1,Math.round((NOW-new Date(latestAt).getTime())/60000));
      var agoTxt = mins<60 ? (mins+' 分钟前') : (Math.round(mins/60)+' 小时前');
      newTip='版本 '+esc(rels[0].tag||'')+' · '+agoTxt+'更新';
    }

    /* ----- new 标识 ----- */
    var newBadge = isNew ? ('<span class="new-badge" title="'+newTip+'">new</span>') : '';

    /* ----- 版本跳转列表（最多 3 个，已倒序） ----- */
    var verHtml='';
    /* 仓库已下架：明确提示，不显示空版本 */
    if(rels.length===1 && rels[0].tag==='__gone__'){
      verHtml='<div class="vers"><span class="ver gone">⚠️ 仓库已不可访问</span></div>';
    }else if(rels.length && rels[0].tag!=='__gone__'){
      var show=rels.slice(0,3);   /* 版本队列：最新优先，最多 3 个 */
      verHtml='<div class="vers">'+
        show.map(function(x,j){
          var label=(j===0?'★ ':'')+esc(x.tag||'版本');
          var when='';
          if(x.at){
            var dd=new Date(x.at);
            if(!isNaN(dd.getTime())){
              when=String(dd.getMonth()+1).padStart(2,'0')+'-'+String(dd.getDate()).padStart(2,'0');
            }
          }
          var href=x.url||repo||'#';
          return '<a class="ver'+(j===0?' latest':'')+'" href="'+esc(href)+'" target="_blank" rel="noopener" title="'+esc(x.tag||'')+' · '+(x.at||'')+'">'+
                 label+(when?('<i>'+when+'</i>'):'')+'</a>';
        }).join('')+
      '</div>';
    }else{
      verHtml='<div class="vers"><span class="ver none">暂无版本记录</span></div>';
    }

    var links='';
    if(repo)links+='<a class="mini" href="'+esc(repo)+'" target="_blank" rel="noopener">GitHub↗</a>';
    links+='<a class="mini" href="https://portwatch-vi.xyz/#lab-'+esc(k)+'" target="_blank" rel="noopener">报告↗</a>';

    h+='<div class="rrow '+(i<3?'top':'')+'">'+
       '<div class="rk">'+(i+1)+'</div>'+
       '<div class="rname">'+(repo
          ? '<a class="plink" href="'+esc(repo)+'" target="_blank" rel="noopener" title="打开仓库">'+esc(v.name||k)+'</a>'
          : esc(v.name||k))+' '+newBadge+' <span class="st '+stCls+'">'+stTxt+'</span>'+
       (newTip?'<div class="newtip">🆕 '+newTip+'</div>':'')+
       '<div class="rmeta">显存 '+fnum(g.vramGb)+'G · 内存 '+fnum(g.ramGb,0)+'G · '+(v.testers||0)+' 名测试者 · '+fmtUpd(latestAt)+'</div>'+
       verHtml+'</div>'+
       '<div class="rpct">'+fnum(r.s)+'%</div>'+
       '<div class="rbar"><div class="bar"><i style="width:'+r.s+'%;background:'+scoreColor(r.s)+'"></i></div></div>'+
       '<div class="rfps">'+fnum(g.fps)+'<small>fps</small></div>'+
       '<div class="rlinks">'+links+'</div></div>';
  });
  h+='<div class="bfoot">进度 = 社区实测综合分（帧率28 + 画质28 + 内存14 + 启动阶段30）。100% = 中端 PC 上主机画质 30fps。'+
     '<span class="new-badge">new</span> = 该启动器近 6 小时内发布过新版本；版本列表按更新时间倒序，最多显示最新 3 个。</div>';
  document.getElementById('board').innerHTML=h;
}
/* ===== 榜单切换 ===== */
var boardTab='portwatch';

function fmtAgo(iso){
  if(!iso)return '';
  var t=new Date(iso).getTime();
  if(isNaN(t))return '';
  var m=Math.round((Date.now()-t)/60000);
  if(m<1)return '刚刚';
  if(m<60)return m+' 分钟前';
  if(m<1440)return Math.round(m/60)+' 小时前';
  return Math.round(m/1440)+' 天前';
}
/* 上次更新徽章：优先相对时间（x 小时前），title 里给完整时间 */
function fmtUpd(iso){
  if(!iso) return '<span class="upd" title="无更新时间">🕒 —</span>';
  var dt=new Date(iso);
  if(isNaN(dt.getTime())) return '<span class="upd" title="无更新时间">🕒 —</span>';
  function p(n){return (n<10?'0':'')+n;}
  var full=p(dt.getMonth()+1)+'-'+p(dt.getDate())+' '+p(dt.getHours())+':'+p(dt.getMinutes());
  var ago=fmtAgo(iso);
  return '<span class="upd" title="上次更新：'+full+'">🕒 <span data-ago="'+iso+'">'+(ago||full)+'</span></span>';
}
function fmtMD(iso){
  if(!iso)return '';
  var d=new Date(iso);
  if(isNaN(d.getTime()))return '';
  function p(n){return (''+n).padStart(2,'0')}
  return p(d.getMonth()+1)+'-'+p(d.getDate());
}

function renderBoardTabs(){
  var pw=pwOfficialRows().length;
  var hub=((GTAHUB&&GTAHUB.repos)||[]).length;
  var el=document.getElementById('boardTabs');
  if(!el)return;
  var bw=((BUILDWATCH&&BUILDWATCH.projects)||[]).length;
  var unrel=0;
  if(BUILDWATCH&&BUILDWATCH.projects){
    unrel=BUILDWATCH.projects.filter(function(p){
      return p.comingSoon || (p.status||'')==='Private';
    }).length;
  }
  var bwRel = bw - unrel;
  el.innerHTML=
    '<button class="tab '+(boardTab==='portwatch'?'on':'')+'" data-tab="portwatch">🏁 PortWatch 榜单<span class="cnt">'+pw+'</span></button>'+
    '<button class="tab '+(boardTab==='gtahub'?'on':'')+'" data-tab="gtahub">🌐 GTAHUB 仓库榜<span class="cnt">'+hub+'</span></button>'+
    '<button class="tab '+(boardTab==='buildwatch'?'on':'')+'" data-tab="buildwatch">📊 BuildWatch 榜<span class="cnt">'+bwRel+'</span></button>'+
    (unrel?'<button class="tab '+(boardTab==='private'?'on':'')+'" data-tab="private">🔒 闭源/即将发布<span class="cnt">'+unrel+'</span></button>':'');
  el.querySelectorAll('.tab').forEach(function(b){
    b.onclick=function(){
      boardTab=b.getAttribute('data-tab');
      renderBoard();
    };
  });
}

function renderHubBoard(){
  var box=document.getElementById('board');
  var h=GTAHUB||{};
  var repos=h.repos||[];
  if(!repos.length){
    box.innerHTML='<div class="gh-head">⚠️ GTAHUB 数据暂未抓取到，稍后自动更新。</div>';
    return;
  }
  var maxStar=repos[0].stars||1;
  var html='<div class="gh-head">数据来自 <a href="https://git.gtahub.st/explore/repos" target="_blank" rel="noopener">git.gtahub.st</a>'+
    ' · 按 ⭐ star 热度排序 · 共 '+repos.length+' 个仓库 · 更新于 '+esc(fmtMD(h.updated)+' '+fmtAgo(h.updated))+
    ' · 该站为代码托管平台，<b>无进度/帧率数据</b>，故以热度与版本展示。</div>';
  html+='<div class="thead"><span>#</span><span>仓库 / 描述</span><span>热度</span><span>热度条</span><span>⭐</span><span style="text-align:right">链接</span></div>';

  var NOW=Date.now(), SIX_H=6*3600*1000;
  repos.forEach(function(r,i){
    var updT=r.updated?new Date(r.updated).getTime():0;
    var isNew=updT && (NOW-updT)<SIX_H;
    var newBadge=isNew?'<span class="new-badge" title="近 6 小时有更新">new</span>':'';
    var pct=maxStar>0?Math.round((r.stars||0)/maxStar*100):0;

    var vers='';
    if(r.versions&&r.versions.length){
      vers='<div class="vers">'+r.versions.map(function(x,j){
        var lab=(j===0?'★ ':'')+esc(x.tag||'版本');
        var md=fmtMD(x.at);
        return '<a class="ver'+(j===0?' latest':'')+'" href="'+esc(x.url||r.url)+'" target="_blank" rel="noopener" title="'+esc(x.tag||'')+'">'+
               lab+(md?'<i>'+md+'</i>':'')+'</a>';
      }).join('')+'</div>';
    }

    var desc=r.desc?(' · '+displayText(String(r.desc).slice(0,70))):'';
    html+='<div class="rrow '+(i<3?'top':'')+'">'+
      '<div class="rk">'+(i+1)+'</div>'+
      '<div class="rname"><a class="plink" href="'+esc(r.url)+'" target="_blank" rel="noopener" title="打开仓库">'+esc(r.name)+'</a> '+newBadge+
      (r.lang?'<span class="lang">'+esc(r.lang)+'</span>':'')+
      '<div class="rmeta">'+fmtUpd(r.updated)+' · '+esc(fmtAgo(r.updated))+' · 🍴 '+r.forks+desc+'</div>'+
      vers+'</div>'+
      '<div class="rpct" style="color:var(--amber)">'+(r.stars||0)+'</div>'+
      '<div class="rbar"><div class="star-bar"><i style="width:'+pct+'%"></i></div></div>'+
      '<div class="rfps" style="color:var(--amber)">'+(r.stars||0)+'<small>star</small></div>'+
      '<div class="rlinks"><a class="mini" href="'+esc(r.url)+'" target="_blank" rel="noopener">仓库↗</a></div></div>';
  });
  html+='<div class="bfoot">GTAHUB 为 Gitea 代码托管实例，榜单按 star 数排序；new 标识 = 该仓库近 6 小时有更新。版本列表按发布时间倒序，最多显示最新 3 个。</div>';
  box.innerHTML=html;
}

var PROJ_LIMIT = 10;
var projExpanded = false;

function projToggle(){
  projExpanded = !projExpanded;
  renderProjects();
}

var bwFilter='all';
var bwTimerStarted=false;

function bwSetFilter(f){
  bwFilter=f;
  renderBuildWatchBoard();
}

function bwPad(n){return (n<10?'0':'')+n;}
function bwFmtDur(ms){
  if(!ms || ms<0) return '—';
  var s=Math.floor(ms/1000);
  var d=Math.floor(s/86400); s%=86400;
  var h=Math.floor(s/3600);  s%=3600;
  var m=Math.floor(s/60);    var sec=s%60;
  return d+'<i>天</i> '+bwPad(h)+':'+bwPad(m)+':'+bwPad(sec);
}

function bwTick(){
  var d=BUILDWATCH||{};
  var now=Date.now();
  var exeEl=document.getElementById('bwExeTimer');
  var predEl=document.getElementById('bwPredTimer');
  if(exeEl && d.exeAt){
    var t=new Date(d.exeAt).getTime();
    if(!isNaN(t)) exeEl.innerHTML=bwFmtDur(now-t);
  }
  if(predEl && d.predictAt){
    var p=new Date(d.predictAt).getTime();
    if(!isNaN(p)) predEl.innerHTML=bwFmtDur(p-now);
  }
  /* 同步刷新所有"x小时前"相对时间（全局） */
  var nodes=document.querySelectorAll('[data-ago]');
  for(var i=0;i<nodes.length;i++){
    var iso=nodes[i].getAttribute('data-ago');
    var a=fmtAgo(iso);
    if(a && nodes[i].textContent!==a) nodes[i].textContent=a;
  }
}

function renderBuildWatchBoard(){
  var box=document.getElementById('board');
  var d=BUILDWATCH||{};
  var ps=d.projects||[];
  if(!ps.length){
    box.innerHTML='<div class="gh-head">⚠️ BuildWatch 数据暂未抓取到，稍后自动更新。</div>';
    return;
  }
  /* 分离：已发布 vs 闭源未发布（闭源不参与排名，也不计入按钮数量） */
  function isReleased(p){
    return !p.comingSoon && (p.status||'') !== 'Private';
  }
  var releasedPs = ps.filter(isReleased);
  var unrelPs = ps.filter(function(p){ return !isReleased(p); });

  var nv=[], amd=[];
  releasedPs.forEach(function(p){
    var v=p.vendor||[];
    if(v.indexOf('NVIDIA')>=0) nv.push(p);
    if(v.indexOf('AMD')>=0) amd.push(p);
  });
  var topAll = releasedPs.length ? Math.max.apply(null, releasedPs.map(function(x){return x.score||0;})) : 100;

  /* 只保留筛选 + 来源说明 */
  var head='<div class="bw-head">';
  head+='<div class="bw-src">数据来自 <a href="https://buildwatch.online/" target="_blank" rel="noopener">buildwatch.online</a>'+
        ' · 共 '+releasedPs.length+' 个构建 · 更新于 '+esc(fmtMD(d.updated)+' '+fmtAgo(d.updated))+'</div>';
  head+='<div class="bw-filters">'+
    '<button class="bw-f '+(bwFilter==='all'?'on':'')+'" data-f="all">全部 '+releasedPs.length+'</button>'+
    '<button class="bw-f '+(bwFilter==='nvidia'?'on':'')+'" data-f="nvidia">NVIDIA '+nv.length+'</button>'+
    '<button class="bw-f '+(bwFilter==='amd'?'on':'')+'" data-f="amd">AMD '+amd.length+'</button>'+
  '</div></div>';

  var srcList = bwFilter==='nvidia'?nv : bwFilter==='amd'?amd : releasedPs;
  var list = srcList;

  var html=head+'<div class="thead"><span>#</span><span>项目 / 状态</span><span>分数</span><span>进度条</span><span>帧率</span><span style="text-align:right">链接</span></div>';

  var NOW=Date.now(), SIX_H=6*3600*1000;
  list.forEach(function(p,i){   /* 只对已发布项目编号 */
    /* 版本：从 p.url 里取出 GitHub 仓库名再查 releases */
    var rels=[];
    if(p.url && p.url.indexOf('github.com')>=0){
      var rk=p.url.split('github.com/').pop().split('/releases')[0].split('/tags')[0].replace(/^\/+|\/+$/g,'');
      if(rk.split('/').length===2) rels=(DATA.releases&&DATA.releases[rk])||[];
    }
    /* 用最新版本时间优先，退回 BuildWatch 的 updated */
    var newestAt = rels.length&&rels[0].at ? rels[0].at : p.updated;
    var updT=newestAt?new Date(newestAt).getTime():0;
    var isNew=updT && (NOW-updT)<SIX_H;
    var newBadge=isNew?'<span class="new-badge" title="近 6 小时有更新">new</span>':'';
    var updBadge=fmtUpd(newestAt);
    /* 版本标签（最多 3 个） */
    var verHtml='';
    if(rels.length){
      verHtml='<div class="vers">'+rels.slice(0,3).map(function(x,j){
        var md='';
        if(x.at){var dd=new Date(x.at);if(!isNaN(dd.getTime()))md=String(dd.getMonth()+1).padStart(2,'0')+'-'+String(dd.getDate()).padStart(2,'0');}
        return '<a class="ver'+(j===0?' latest':'')+'" href="'+esc(x.url||p.url)+'" target="_blank" rel="noopener">'+
               (j===0?'★ ':'')+esc(x.tag||'版本')+(md?'<i>'+md+'</i>':'')+'</a>';
      }).join('')+'</div>';
    }
    var score=p.score||0;
    var pct=topAll>0?Math.round(score/topAll*100):score;

    var stCls = p.comingSoon ? 'st-old' : (p.status==='Playable'?'st-test':'st-old');
    var stTxt = esc(p.status||'—');
    var verBadge = p.verified
      ? '<span class="ver-tag ok">✓ 已验证</span>'
      : '<span class="ver-tag est">~ 估算</span>';
    var vend=(p.vendor||[]).map(function(v){return v==='AMD'?'A卡':'N卡'}).join('/');
    var m=p.metrics||{};
    var mParts=[];
    if(m.story && m.story!=='N/A' && m.story!=='—') mParts.push('剧情 '+m.story);
    if(m.stability && m.stability!=='N/A' && m.stability!=='—') mParts.push('稳定 '+m.stability);
    if(m.graphics && m.graphics!=='N/A' && m.graphics!=='—') mParts.push('画质 '+m.graphics);
    var fps=m.fps && m.fps!=='N/A' && m.fps!=='—' ? m.fps : '';

    var links='';
    if(p.url) links+='<a class="mini" href="'+esc(p.url)+'" target="_blank" rel="noopener">官网↗</a>';
    links+='<a class="mini" href="https://buildwatch.online/" target="_blank" rel="noopener">BuildWatch↗</a>';

    var av = p.avatar
      ? '<img class="r-av" src="'+esc(p.avatar)+'" alt="" loading="lazy" onerror="this.style.display=\'none\'">'
      : '';

    html+='<div class="rrow '+(i<3?'top':'')+'">'+
      '<div class="rk">'+(i+1)+'</div>'+
      '<div class="rname">'+av+(p.url
        ? '<a class="plink" href="'+esc(p.url)+'" target="_blank" rel="noopener" title="打开项目页">'+esc(p.name)+'</a>'
        : esc(p.name))+' '+newBadge+' '+verBadge+
      ' <span class="st '+stCls+'">'+stTxt+'</span>'+
      (vend?'<span class="lang">'+vend+'</span>':'')+
      '<div class="rmeta">'+esc(p.author||'')+(p.author?' · ':'')+updBadge+
      (mParts.length?(' · '+mParts.join(' · ')):'')+'</div>'+verHtml+
      '</div>'+
      '<div class="rpct" style="color:var(--cyan)">'+score+'%</div>'+
      '<div class="rbar"><div class="bar"><i style="width:'+pct+'%;background:'+scoreColor(score)+'"></i></div></div>'+
      '<div class="rfps">'+(fps||'—')+'<small>fps</small></div>'+
      '<div class="rlinks">'+links+'</div></div>';
  });
  html+='<div class="bfoot">BuildWatch 评分 = 该站在统一 Xbox Series X 配置下实测的可玩度。'+
         '<span class="new-badge">new</span> = 近 6 小时有更新。✓ 已验证来自实测，~ 估算来自公开报告。'+
         '🔒 = 闭源未发布，不参与排名。</div>';
  box.innerHTML=html;

  box.querySelectorAll('.bw-f').forEach(function(b){
    b.onclick=function(){ bwSetFilter(b.getAttribute('data-f')); };
  });
}

/* ===== 闭源 / 即将发布 榜单 ===== */
function renderPrivateBoard(){
  var box=document.getElementById('board');
  var d=BUILDWATCH||{};
  var ps=d.projects||[];
  var unrel = ps.filter(function(p){
    return p.comingSoon || (p.status||'')==='Private';
  });
  if(!unrel.length){
    box.innerHTML='<div class="gh-head">✅ 目前没有闭源未发布的项目。</div>';
    return;
  }
  unrel.sort(function(a,b){ return (b.score||0)-(a.score||0); });

  var html='<div class="gh-head">'+
    '<b>🔒 闭源 / 即将发布</b> · 共 '+unrel.length+' 个项目 · 数据来自 '+
    '<a href="https://buildwatch.online/" target="_blank" rel="noopener">buildwatch.online</a>'+
    '<br><span style="color:var(--sub);font-size:10px">这些项目尚未开源或未开放下载，'+
    '分数来自开发者自报或第三方转述，仅供参考。不计入正式排名。</span></div>';

  html+='<div class="thead"><span>#</span><span>项目 / 状态</span><span>分数</span><span>进度条</span><span>帧率</span><span style="text-align:right">链接</span></div>';

  unrel.forEach(function(p,i){
    var score=p.score||0;
    var vend=(p.vendor||[]).map(function(v){return v==='AMD'?'A卡':'N卡'}).join('/');
    var m=p.metrics||{};
    var mParts=[];
    if(m.story && m.story!=='N/A' && m.story!=='—') mParts.push('剧情 '+m.story);
    if(m.stability && m.stability!=='N/A' && m.stability!=='—') mParts.push('稳定 '+m.stability);
    if(m.graphics && m.graphics!=='N/A' && m.graphics!=='—') mParts.push('画质 '+m.graphics);
    var av = p.avatar ? '<img class="r-av" src="'+esc(p.avatar)+'" alt="" loading="lazy" onerror="this.style.display=\'none\'">' : '';
    var links='';
    if(p.url) links+='<a class="mini" href="'+esc(p.url)+'" target="_blank" rel="noopener">官网↗</a>';
    links+='<a class="mini" href="https://buildwatch.online/" target="_blank" rel="noopener">BuildWatch↗</a>';

    html+='<div class="rrow unrel-row">'+
      '<div class="rk">'+(i+1)+'</div>'+
      '<div class="rname">'+av+(p.url
        ? '<a class="plink" href="'+esc(p.url)+'" target="_blank" rel="noopener" title="打开项目页">'+esc(p.name)+'</a>'
        : esc(p.name))+
      ' <span class="st st-old">'+esc(p.status||'闭源')+'</span>'+
      (vend?'<span class="lang">'+vend+'</span>':'')+
      ' <span class="ver-tag priv">🔒 未开放下载</span>'+
      '<div class="rmeta">'+esc(p.author||'')+(p.author?' · ':'')+fmtUpd(p.updated)+
      (mParts.length?(' · '+mParts.join(' · ')):'')+'</div>'+
      '</div>'+
      '<div class="rpct" style="color:#8b9ab3">'+score+'%</div>'+
      '<div class="rbar"><div class="bar"><i style="width:'+score+'%;background:linear-gradient(90deg,#3a4761,#5a6a89)"></i></div></div>'+
      '<div class="rfps">—<small>fps</small></div>'+
      '<div class="rlinks">'+links+'</div></div>';
  });

  html+='<div class="bfoot">🔒 闭源项目无公开版本可供实测，帧率列不显示。'+
         '分数若标注来源为开发者自报，可信度低于已验证项目。</div>';
  box.innerHTML=html;
}

function renderProjects(){
  var eff=DATA.tracker.efforts||[], order={tracked:0,watchlist:1};
  eff.sort(function(a,b){return (order[a.tier]||2)-(order[b.tier]||2)||((b.stats||{}).stars||0)-((a.stats||{}).stars||0)});
  var total = eff.length;
  var show = projExpanded ? total : Math.min(PROJ_LIMIT, total);
  var h='';
  eff.slice(0, show).forEach(function(x){
    var repo=repoUrl(x.repo),proof=x.proof||{},st=x.stats||{},gta=x.gta||{};
    var links='';
    if(repo)links+='<a class="lnk gh" href="'+esc(repo)+'" target="_blank" rel="noopener">📦 源码仓库</a>';
    if(proof.url)links+='<a class="lnk" href="'+esc(proof.url)+'" target="_blank" rel="noopener">📹 '+esc(proof.label||'实测证据')+'</a>';
    if(st.dmca&&st.dmca.url)links+='<a class="lnk dm" href="'+esc(st.dmca.url)+'" target="_blank" rel="noopener">⚖️ DMCA</a>';
    var badge=x.nuked?'<span class="bad nuke">已下架</span>':(x.tier==='tracked'?'<span class="bad">追踪中</span>':'<span class="bad watch">观察中</span>');
    var meta=[];(x.gpu||[]).forEach(function(a){meta.push(a==='AMD'?'A卡':a==='NVIDIA'?'N卡':a)});
    if(st.stars!=null)meta.push('⭐ '+Number(st.stars).toLocaleString());
    if(gta.fps)meta.push('🎮 '+gta.fps+'fps');
    h+='<div class="card"><div class="cname">'+esc(x.name||x.id)+badge+'</div>'+
       '<div class="cmeta">'+meta.map(esc).join(' · ')+'</div>'+
       '<div class="csum">'+displayText(x.summary||'')+'</div>'+
       '<div class="clinks">'+links+'</div></div>';
  });
  /* 折叠按钮 */
  if(total > PROJ_LIMIT){
    var hiddenN = total - show;
    h+='<div class="proj-more">'+
       (projExpanded
         ? '<button class="btn" id="projToggleBtn">收起 ▲（仅看前 '+PROJ_LIMIT+' 个）</button>'
         : '<button class="btn" id="projToggleBtn">展开全部 '+total+' 个 ▼<span class="rest">还有 '+hiddenN+' 个</span></button>')+
       '</div>';
  }
  document.getElementById('projects').innerHTML=h;
  var btn=document.getElementById('projToggleBtn');
  if(btn) btn.onclick=projToggle;
  document.getElementById('projCnt').textContent = projExpanded
    ? (total+' 个 · 已全部展开')
    : (total+' 个 · 显示前 '+Math.min(PROJ_LIMIT,total)+' 个');
}

function renderMods(){
  var mods=DATA.mods.mods||[],h='';
  mods.slice(0,14).forEach(function(m){
    var repo=repoUrl(m.repo),works=m.works||[],gh=m.gh||{};
    var wnames=works.slice(0,3).map(function(w){return esc(w.name)}).join('、')||'待测';
    var desc=gh.description||m.name;
    var link=repo?'<a href="'+esc(repo)+'" target="_blank" rel="noopener">'+esc(m.name)+'↗</a>':esc(m.name);
    h+='<li>'+link+' <span>— '+displayText(String(desc).slice(0,60))+'（适用：'+wnames+'）</span></li>';
  });
  document.getElementById('mods').innerHTML=h;
}
function renderHeadlines(){
  var hs=DATA.tracker.headlines||[],h='';
  hs.slice(0,12).forEach(function(x){
    h+='<li><a href="'+esc(x.link)+'" target="_blank" rel="noopener">'+displayText(x.title)+'↗</a> <span>— '+esc(x.outlet)+'</span></li>';
  });
  document.getElementById('headlines').innerHTML=h;
}
function renderNews(){
  var ns=DATA.tracker.news||[],h='';
  ns.slice(0,10).forEach(function(n){
    var srcs=n.sources||[],sl='';
    srcs.forEach(function(s){if(s.url)sl+='<a href="'+esc(s.url)+'" target="_blank" rel="noopener">'+esc(s.outlet)+'↗</a>'});
    h+='<div class="news-item"><div class="nd">'+esc(n.date)+' <span class="cat">'+esc(n.category)+'</span></div>'+
       '<div class="nt">'+displayText(n.title)+'</div>'+
       '<div class="ndek">'+displayText(n.dek||'')+'</div>'+
       '<div class="nsrc">'+sl+'</div></div>';
  });
  document.getElementById('news').innerHTML=h;
}
function renderPin(){
  var el=document.getElementById('pin');
  if(!el)return;   /* 顶部置顶条已整合进右侧「社区声音」 */
  var p=DATA.pinned;
  if(p&&p.show){el.style.display='block';el.innerHTML='<b>📌 '+esc(p.name)+' 置顶：</b> '+displayText(p.text)}
}
function renderFb(){
  var S='https://portwatch-vi.xyz';
  var items=[
    [S+'/lab/','🧪 Lab 测试反馈','自己跑构建、上报帧率/截图，生成社区分数'],
    [S+'/fps/','📊 FPS 估算器','按你的显卡/CPU 估算每个构建的帧率'],
    [S+'/mods/','🔌 MOD 目录','联机菜单/脚本框架，标注在哪些构建实测可用'],
    ['https://fluxer.gg/OnlxqoHf','💬 Fluxer 社区','测试者服务器：反馈/答疑/新构建通知'],
    ['https://github.com/4lwayz/portwatch-vi','⭐ 追踪器源码','提 issue 上报新构建（需附录像/直播链接）'],
    ['https://www.reddit.com/r/FitGirlRepack/','📉 Reddit 讨论','实机视频、多人联机演示与玩家反馈']
  ];
  document.getElementById('fb').innerHTML=items.map(function(i){return '<a class="fb" href="'+i[0]+'" target="_blank" rel="noopener"><b>'+i[1]+'</b><span>'+i[2]+'</span></a>'}).join('');
}
/* 时间格式化：显示 日期+时间（本地时区） */
function fmtWhen(iso){
  if(!iso)return '';
  var d=new Date(iso);
  if(isNaN(d.getTime()))return '';
  function p(n){return (''+n).padStart(2,'0')}
  return (d.getMonth()+1)+'-'+p(d.getDate())+' '+p(d.getHours())+':'+p(d.getMinutes());
}

/* ===== 右侧栏：配置推荐 ===== */
var recTier='mid';

function recSetTier(k){
  recTier=k;
  renderConfigRec();
}

function renderConfigRec(){
  var el=document.getElementById('configRec');
  if(!el) return;
  var C=(typeof CONFIG==='object'&&CONFIG)?CONFIG:null;
  if(!C||!C.tiers||!C.tiers.length){
    el.innerHTML='<div class="vempty">配置数据加载中…</div>';
    return;
  }
  var cur=null;
  for(var i=0;i<C.tiers.length;i++){
    if(C.tiers[i].key===recTier) cur=C.tiers[i];
  }
  if(!cur) cur=C.tiers[0];

  var h='<div class="rec-card">';
  h+='<div class="rec-tabs">';
  C.tiers.forEach(function(t){
    h+='<button class="rec-tab '+(t.key===cur.key?'on':'')+'" data-t="'+t.key+'">'+esc(t.label)+'</button>';
  });
  h+='</div>';

  h+='<div class="rec-cfg">'+esc(cur.example)+'</div>';
  h+='<div class="rec-desc">'+esc(cur.desc)+'</div>';

  h+='<div class="rec-list">';
  cur.top.forEach(function(s,i){
    var medal = i===0?'🥇':(i===1?'🥈':'🥉');
    var barCol = i===0?'linear-gradient(90deg,#ffb800,#ff6b00)':(i===1?'linear-gradient(90deg,#00d4ff,#4a7bff)':'linear-gradient(90deg,#2ed573,#00d4ff)');
    var pct = Math.min(100, Math.round(s.med/35*100));
    h+='<div class="rec-item">'+
      '<div class="rec-top">'+
        '<span class="rec-medal">'+medal+'</span>'+
        '<span class="rec-name">'+esc(s.build)+'</span>'+
        '<span class="rec-fps">'+s.med+'<i>fps</i></span>'+
      '</div>'+
      '<div class="rec-bar"><i style="width:'+pct+'%;background:'+barCol+'"></i></div>'+
      '<div class="rec-meta">样本 '+s.n+' 条 · 最低 '+s.lo+' fps · 稳定性 '+s.stab+'%</div>'+
    '</div>';
  });
  h+='</div>';

  if(cur.covered&&cur.covered.length){
    h+='<div class="rec-cov">覆盖显卡：'+cur.covered.slice(0,4).map(function(g){
      return '<span class="rec-chip">'+esc(g)+'</span>';
    }).join('')+(cur.covered.length>4?'<span class="rec-chip">+'+(cur.covered.length-4)+'</span>':'')+'</div>';
  }

  h+='<div class="rec-foot">基于 '+C.samples+' 条真实实测样本 · 1440p→4K 统一测试</div>';
  h+='</div>';
  el.innerHTML=h;

  el.querySelectorAll('.rec-tab').forEach(function(b){
    b.onclick=function(){ recSetTier(b.getAttribute('data-t')); };
  });
}

function renderVoices(){
  var S='https://portwatch-vi.xyz';
  var V=[];

  /* ① 置顶评论（PortWatch 官方置顶） */
  var p=DATA.pinned;
  if(p&&p.show&&p.text){
    V.push({t:'pin',tag:'📌 置顶评论',name:p.name||'PortWatch',
      text:p.text,srcLabel:'来源：PortWatch 置顶评论',srcUrl:S+'/',
      when:p.updated||''});
  }

  /* ② 测试者实测反馈（与主榜同口径的前 3 名） */
  pwOfficialRows().slice(0,3).forEach(function(it){
    var b=it.v, g=b.gta||{};
    var parts=[];
    if(b.worksShare!=null)parts.push('可用率 '+Math.round(b.worksShare*100)+'%');
    if(b.crashesPerHour!=null){
      var c=b.crashesPerHour;
      parts.push(c<0.1?'几乎不崩溃':(c.toFixed(2)+' 次崩溃/时'));
    }
    if(b.testers)parts.push(b.testers+' 名测试者');
    if(b.reports)parts.push(b.reports+' 份报告');
    var vend=Object.keys(b.byVendor||{}).map(function(x){return x==='AMD'?'A卡':x==='NVIDIA'?'N卡':x}).join(' / ');
    var txt=parts.join(' · ')+(vend?(' · 平台：'+vend):'');
    V.push({t:'test',tag:'🧪 测试者实测',name:b.name||it.k,
      text:txt,srcLabel:'来源：PortWatch Lab 社区实测',
      srcUrl:S+'/#lab-'+it.k,repo:b.repo,
      when:(DATA.community||{}).updated||''});
  });

  /* ③ MOD 测试者投票（在哪些构建上实测通过） */
  var mods=(DATA.mods.mods||[]).filter(function(m){
    var w=(m.works||[]);
    return w.length>0 && w[0].n>=2;
  });
  mods.slice(0,3).forEach(function(m){
    var w=m.works[0];
    var pct=Math.round(w.yes/w.n*100);
    var gh=m.gh||{};
    V.push({t:'mod',tag:'🔌 MOD 实测',name:m.name,
      text:'在「'+(w.name||w.build)+'」上 '+w.yes+'/'+w.n+' 测试通过（'+pct+'%）'+(gh.stars?(' · ⭐ '+gh.stars):''),
      srcLabel:'来源：MOD 实测投票',srcUrl:S+'/mods/',repo:m.repo,
      when:(DATA.mods||{}).updated||(DATA.community||{}).updated||''});
  });

  /* ④ 作者自述（项目 README 要点） */
  var effs=(DATA.tracker.efforts||[]).filter(function(x){return (x.highlights||[]).length>0});
  effs.slice(0,3).forEach(function(x){
    var h=(x.highlights||[])[0]||'';
    V.push({t:'auth',tag:'💬 作者说明',name:x.name||x.id,
      text:h,srcLabel:'来源：项目作者自述',
      srcUrl:repoUrl(x.repo)||S+'/',repo:x.repo,
      when:(x.stats&&x.stats.pushedAt)||x.readmeChangedAt||x.assessedAt||''});
  });

  var cls={pin:'vt-pin',test:'vt-test',mod:'vt-mod',auth:'vt-auth'};
  var html=V.map(function(o){
    var repoLink=o.repo?(' · <a href="'+esc(repoUrl(o.repo))+'" target="_blank" rel="noopener">仓库↗</a>'):'';
    var whenTxt = o.when ? fmtWhen(o.when) : '';
    return '<div class="voice">'+
      '<div class="vh"><span class="vt '+cls[o.t]+'">'+o.tag+'</span>'+
      '<span class="vname">'+esc(o.name)+'</span>'+
      (whenTxt?'<span class="vtime">'+whenTxt+'</span>':'')+'</div>'+
      '<div class="vtext">'+displayText(String(o.text||''))+'</div>'+
      '<div class="vsrc"><b>'+esc(o.srcLabel)+'</b><a href="'+esc(o.srcUrl)+'" target="_blank" rel="noopener">查看↗</a>'+repoLink+'</div>'+
      '</div>';
  }).join('');
  document.getElementById('voices').innerHTML=html||'<div class="vempty">暂无社区反馈数据</div>';
}

function collectEnglish(){
  var arr=[];
  (DATA.tracker.news||[]).forEach(function(n){arr.push(n.title);if(n.dek)arr.push(n.dek)});
  (DATA.tracker.headlines||[]).forEach(function(x){arr.push(x.title)});
  (DATA.tracker.efforts||[]).forEach(function(x){if(x.summary)arr.push(x.summary)});
  (DATA.mods.mods||[]).forEach(function(m){var d=(m.gh||{}).description;if(d)arr.push(String(d).slice(0,60))});
  if(DATA.pinned&&DATA.pinned.text)arr.push(DATA.pinned.text);
  return arr;
}
function renderAll(){
  renderKpis();renderOverview();renderBoard();renderProjects();renderMods();renderHeadlines();renderNews();renderPin();renderFb();renderConfigRec();renderVoices();
  var u=(DATA.community.updated||'');
  var su=document.getElementById('srcUpdated');
  if(su){ su.textContent = u ? (u.slice(0,16).replace('T',' ')+' UTC') : '—'; }
  document.getElementById('stamp').textContent=u.slice(0,16).replace('T',' ')+' UTC';
  document.getElementById('stamp2').textContent=((DATA.community.totals||{}).testers||0).toLocaleString()+' 名测试者 · '+((DATA.community.totals||{}).reports||0).toLocaleString()+' 份报告';
}

/* ===== 自动更新：轮询同源 version.json（GitHub Pages 上 100% 可用） ===== */
/* 页面部署后，GitHub Actions 每 15 分钟重新生成 index.html 和 version.json。
   浏览器只需检测 version.json 里的 updated 是否变化，变了就自动刷新页面，
   这样无论手机还是电脑都能拿到最新数据，也不受任何跨域限制。 */
var PAGE_UPDATED=(DATA.community.updated||'');
var checking=false;
/* ===== 数据新鲜度：页面自带更新时间，过期就把状态标黄 ===== */
var FRESH_WARN_MIN = 45;      /* 超过 45 分钟视为偏旧，提醒用户 */
var STALE_MIN = 180;          /* 超过 3 小时视为过期 */

function dataAgeMinutes(iso){
  if(!iso) return null;
  var t=new Date(iso).getTime();
  if(isNaN(t)) return null;
  return Math.max(0, Math.round((Date.now()-t)/60000));
}

function humanAge(min){
  if(min==null) return '—';
  if(min<1) return '刚刚';
  if(min<60) return min+' 分钟前';
  if(min<1440) return Math.round(min/60)+' 小时前';
  return Math.round(min/1440)+' 天前';
}

/* 用页面自带的数据时间判断新鲜度（不是靠版本文件） */
function checkFreshness(){
  var age=dataAgeMinutes(DATA.community.updated);
  var stamp=document.getElementById('stamp');
  if(stamp){
    stamp.textContent=(DATA.community.updated||'').slice(0,16).replace('T',' ')+' UTC'
      +(age!=null?(' · '+humanAge(age)):'');
  }
  if(age==null) return;
  if(age>STALE_MIN){
    setDot('err','数据偏旧（'+humanAge(age)+'），后台更新可能被延迟');
  }else if(age>FRESH_WARN_MIN){
    setDot('','数据 '+humanAge(age)+' · 后台按计划更新');
  }
}

/* ===== 数据新鲜度提示 =====
   页面不在后台轮询，也不在网页里放 token（不安全）。
   加载/点刷新时读取 version.json 与数据时间，告诉你数据有多旧。 */

function checkVersion(manual){
  if(checking)return;checking=true;
  checkFreshness();
  var url='./version.json?t='+Date.now();
  fetch(url,{cache:'no-store'}).then(function(r){
    if(!r.ok) throw new Error('HTTP '+r.status);
    return r.json();
  }).then(function(j){
    checking=false;
    var remote=(j&&j.updated)||'';
    if(remote && remote!==PAGE_UPDATED){
      setDot('ok','发现新数据，正在刷新…');
      if(manual)alert('发现新数据，即将自动刷新页面。');
      setTimeout(function(){location.reload(true)},600);
      return;
    }
    /* 同版本：用数据时间告诉你这份数据有多旧 */
    var age=dataAgeMinutes(remote||PAGE_UPDATED);
    if(age!=null && age>STALE_MIN){
      setDot('err','数据 '+humanAge(age)+' · 后台更新延迟中');
      if(manual)alert('数据已 '+humanAge(age)+'。GitHub 定时任务可能被延迟，稍后会自动补上。');
    }else{
      setDot('ok','数据 '+humanAge(age)+' · 已是最新');
      if(manual)alert('当前数据更新于 '+humanAge(age)+'。');
    }
  }).catch(function(){
    checking=false;
    var age=dataAgeMinutes(DATA.community.updated);
    if(manual){
      if(location.protocol==='file:'){alert('本地文件模式下无法检测更新，请刷新页面或重新生成文件。');}
      else{setDot('ok','正在刷新页面…');setTimeout(function(){location.reload(true)},400);}
    }else{
      setDot('','数据 '+(age!=null?humanAge(age):'未知')+' · 每次访问检测一次');
    }
  });
}

/* ===== 主动更新：点击「立即更新」直接拉官网最新三源并原地重渲染 =====
   优先级：官网直连 -> Jina 网关 -> 同源已发布 JSON。
   官网接口无 CORS 时，前两条会被浏览器拦截，但不会影响同源兜底。 */
var LIVE_SOURCES=['community.json','tracker.json','mods.json','pinned.json'];
var LIVE_ORIGIN='https://portwatch-vi.xyz/data/';
function liveParse(text){
  var s=String(text||'');
  var i=s.indexOf('{');
  if(i<0)throw new Error('未找到 JSON');
  return JSON.parse(s.slice(i));
}
function fetchLiveJson(url){
  var routes=[
    {name:'官网直连',url:url},
    {name:'网关',url:'https://r.jina.ai/'+url},
    {name:'同源文件',url:'./'+url.split('/').pop()+'?t='+Date.now()}
  ];
  function tryRoute(i){
    if(i>=routes.length)return Promise.reject(new Error(url+' 全部路线失败'));
    return fetch(routes[i].url,{cache:'no-store',mode:'cors'})
      .then(function(r){if(!r.ok)throw new Error('HTTP '+r.status);return r.text();})
      .then(function(t){return liveParse(t);})
      .catch(function(){return tryRoute(i+1);});
  }
  return tryRoute(0);
}
var liveUpdating=false;
function liveRefresh(manual){
  if(liveUpdating)return Promise.resolve(false);
  liveUpdating=true;
  var btn=document.getElementById('btnRefresh');
  var oldText=btn?btn.textContent:'';
  function restore(){ liveUpdating=false; if(btn)btn.textContent=oldText||'立即更新'; }
  if(btn)btn.textContent='更新中…';
  setDot('','正在拉取官网最新数据…');
  return Promise.all(LIVE_SOURCES.map(function(name){
    return fetchLiveJson(LIVE_ORIGIN+name);
  })).then(function(list){
    var fresh={
      community:{updated:list[0].updated,totals:list[0].totals,builds:list[0].builds},
      tracker:{efforts:list[1].efforts,news:list[1].news,headlines:list[1].headlines,nukedBuilds:list[1].nukedBuilds},
      mods:{mods:list[2].mods,updated:list[2].updated},
      pinned:list[3]
    };
    var oldUpdated=DATA.community.updated||'';
    DATA.community=fresh.community;
    DATA.tracker=fresh.tracker;
    DATA.mods=fresh.mods;
    DATA.pinned=fresh.pinned;
    PAGE_UPDATED=DATA.community.updated||PAGE_UPDATED;
    renderAll();
    checkFreshness();
    var changed=(DATA.community.updated||'')!==oldUpdated;
    var age=humanAge(dataAgeMinutes(DATA.community.updated));
    setDot('ok','已更新 · 数据 '+age);
    if(manual)alert(changed?('已拉取官网最新数据（更新于 '+age+'），页面已刷新。'):('官网数据没有变化，当前数据更新于 '+age+'。'));
    restore();
    return true;
  }).catch(function(err){
    restore();
    setDot('err','官网直拉失败，继续显示当前页内数据');
    if(manual)alert('官网直拉失败，已保留当前页内数据，请稍后再试。');
    return false;
  });
}

function setDot(state,txt){
  var d=document.getElementById('dot');d.className='live-dot '+(state||'');
  document.getElementById('syncTxt').textContent=txt;
}
/* ===== 事件绑定 ===== */
var transLoading=false;
document.getElementById('btnTrans').addEventListener('click',function(){
  var btn=this;
  if(cnMode){
    cnMode=false;btn.classList.remove('on');btn.textContent='🌐 查看中文';
    applyTranslation();
  }else{
    cnMode=true;btn.classList.add('on');btn.textContent='🌐 中文（点此看原文）';
    applyTranslation();
  }
});
document.getElementById('btnRefresh').addEventListener('click',function(){liveRefresh(true);});

/* ===== 双模式判定（本人 / 访客） ===== */
function applyMode(){
  var q=(location.search||'');
  var isShare=/(^|[?&])share=(1|true|yes)(&|$)/.test(q) ||
              /(^|[?&])mode=(share|public|guest)(&|$)/.test(q);
  if(isShare){document.body.classList.add('share-mode')}
  var f=document.querySelector('footer.share-only');
  if(f){f.style.display=isShare?'block':'none'}
}

/* ===== 初始化 ===== */
applyMode();
renderAll();
setDot('','每次访问检测一次');
// 页面加载时检测一次：既比对版本，也显示数据新鲜度
setTimeout(function(){checkVersion(false)},2000);
</script>
<!-- 访问量观察：仅创作者版显示（访客版自动跳过） -->
<script>
(function(){
  try{
    if(document.body.classList.contains('share-mode')) return;   /* 访客版不显示 */
    var note=document.getElementById('vsNote');
    var T=(typeof TRAFFIC==='object'&&TRAFFIC)?TRAFFIC:null;
    function setNum(id,v){
      var el=document.getElementById(id);
      if(!el) return;
      if(v==null || v===''){ el.textContent='—'; return; }
      el.textContent=Number(v).toLocaleString();
    }
    if(!T){ if(note){note.textContent='暂无统计';note.className='vs-note';} return; }
    setNum('vsStars',T.stars);
    setNum('vsForks',T.forks);
    setNum('vsWatch',T.watchers);
    setNum('vsRepoViews',T.views);
    var parts=[];
    if(T.repoUpdated) parts.push('仓库更新 '+T.repoUpdated);
    if(T.views!=null) parts.push('近 '+T.days+' 天流量');
    else parts.push('仓库流量需 PAT 权限');
    if(note){
      note.textContent=parts.join(' · ');
      note.className='vs-note'+(T.views!=null?' ok':'');
    }
  }catch(e){}
})();
</script>
</body></html>"""

def main():
    print("[1/3] 下载数据...")
    d = fetch_all()
    print("[2/3] 生成自包含中文看板...")
    # 只保留前端渲染需要的字段，减小体积
    snap = {
        "community": {
            "updated": d["community"].get("updated"),
            "totals": d["community"].get("totals"),
            "builds": d["community"].get("builds"),
        },
        "tracker": {
            "efforts": d["tracker"].get("efforts"),
            "news": d["tracker"].get("news"),
            "headlines": d["tracker"].get("headlines"),
            "nukedBuilds": d["tracker"].get("nukedBuilds"),
        },
        "mods": {"mods": d["mods"].get("mods"), "updated": d["mods"].get("updated")},
        "pinned": d["pinned"],
    }

    # 读取翻译缓存（增量翻译：只翻新出现的文本）
    cache_path = os.path.join(HERE, "translations.json")
    trans = {}
    if os.path.exists(cache_path):
        try:
            with open(cache_path, encoding="utf-8") as f:
                trans = json.load(f)
            print(f"  [缓存] 已有 {len(trans)} 条译文")
        except Exception:
            trans = {}

    text_list = collect_english(snap)
    missing = [t for t in text_list if t not in trans]
    if missing:
        print(f"[3/3] 需新翻译 {len(missing)} 条（共 {len(text_list)} 条英文）...")
        try:
            new = gtranslate_batch(missing)
            trans.update(new)
            with open(cache_path, "w", encoding="utf-8") as f:
                json.dump(trans, f, ensure_ascii=False, indent=0)
            print(f"  [翻译] 新增 {len(new)} 条，缓存共 {len(trans)} 条")
        except Exception as ex:
            # 翻译失败绝不能影响页面生成：保存已有缓存并继续
            print(f"  [警告] 翻译中断（保留已翻译部分）: {type(ex).__name__}: {str(ex)[:80]}")
            try:
                with open(cache_path, "w", encoding="utf-8") as f:
                    json.dump(trans, f, ensure_ascii=False, indent=0)
            except Exception:
                pass
    else:
        print("[3/3] 翻译缓存已覆盖全部文本，无需新翻译")

    # 抓取排行榜项目的版本列表（带缓存）
    print("  [release] 抓取版本信息...")
    try:
        releases = fetch_releases(snap["community"], os.environ.get("GITHUB_TOKEN"), snap["tracker"])
    except Exception as ex:
        print(f"  [警告] 版本抓取失败: {str(ex)[:60]}")
        releases = {}

    # 抓取 GTAHUB 榜单
    print("  [gtahub] 抓取 GTAHUB 榜单...")
    try:
        gtahub = fetch_gtahub()
    except Exception as ex:
        print(f"  [警告] GTAHUB 抓取失败: {str(ex)[:60]}")
        gtahub = {"updated": "", "repos": []}

    # 抓取 BuildWatch 榜单
    print("  [buildwatch] 抓取 BuildWatch 榜单...")
    try:
        buildwatch = fetch_buildwatch()
    except Exception as ex:
        print(f"  [警告] BuildWatch 抓取失败: {str(ex)[:60]}")
        buildwatch = {"updated": "", "projects": []}

    # 访问量观察：GitHub 仓库流量（需要 GITHUB_TOKEN）
    print("  [traffic] 读取访问统计...")
    try:
        traffic = fetch_traffic(os.environ.get("GITHUB_TOKEN"))
        if traffic.get("views") is not None:
            print(f"    [traffic] 浏览 {traffic.get('views')} / 访客 {traffic.get('uniques')} / 克隆 {traffic.get('clones')}")
        else:
            print("    [traffic] 无 token 或无权限，跳过")
    except Exception as ex:
        print(f"  [警告] 流量读取失败: {str(ex)[:60]}")
        traffic = {}

    payload = json.dumps(snap, ensure_ascii=False, separators=(",", ":"))
    pretrans_payload = json.dumps(trans, ensure_ascii=False, separators=(",", ":"))
    rel_payload = json.dumps(releases, ensure_ascii=False, separators=(",", ":"))
    hub_payload = json.dumps(gtahub, ensure_ascii=False, separators=(",", ":"))
    traffic_payload = json.dumps(traffic, ensure_ascii=False, separators=(",", ":"))
    # 配置推荐：每次生成都重新抓样本并重算，保证推荐跟着数据更新
    print("  [config] 重算配置推荐...")
    try:
        rec = fetch_config_recommend()
        if rec:
            config_payload = json.dumps(rec, ensure_ascii=False, separators=(",", ":"))
        else:
            cfg_path = os.path.join(HERE, "config_recommend.json")
            config_payload = (open(cfg_path, encoding="utf-8").read().strip()
                              if os.path.exists(cfg_path) else '{"tiers":[],"samples":0}')
    except Exception as ex:
        print(f"  [警告] 推荐计算失败: {str(ex)[:60]}")
        cfg_path = os.path.join(HERE, "config_recommend.json")
        config_payload = (open(cfg_path, encoding="utf-8").read().strip()
                          if os.path.exists(cfg_path) else '{"tiers":[],"samples":0}')
    bw_payload = json.dumps(buildwatch, ensure_ascii=False, separators=(",", ":"))
    html = (TEMPLATE.replace("__SNAPSHOT__", payload)
                    .replace("__PRETRANS__", pretrans_payload)
                    .replace("__RELEASES__", rel_payload)
                    .replace("__GTAHUB__", hub_payload)
                    .replace("__TRAFFIC__", traffic_payload)
                    .replace("__BUILDWATCH__", bw_payload)
                    .replace("__CONFIG__", config_payload))
    open(OUT, "w", encoding="utf-8").write(html)
    print(f"[OK] {OUT} ({len(html)} 字符)")

    # 额外输出 version.json：供页面轮询检测是否有新数据（同源，无跨域问题）
    ver = {
        "updated": snap["community"].get("updated") or datetime.datetime.now(
            datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z"),
        "builds": len(snap["community"].get("builds") or {}),
        "efforts": len(snap["tracker"].get("efforts") or []),
        "generatedAt": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    ver_path = os.path.join(HERE, "version.json")
    with open(ver_path, "w", encoding="utf-8") as f:
        json.dump(ver, f, ensure_ascii=False)
    print(f"[OK] {ver_path} (updated={ver['updated']})")

    # 同源发布官网原始四源，供网页主动更新时的兜底拉取（避免只靠内嵌死数据）
    for _name in ("community.json", "tracker.json", "mods.json", "pinned.json"):
        _src = os.path.join(HERE, _name)
        _dst = os.path.join(HERE, _name)
        if os.path.exists(_src):
            try:
                import shutil as _sh
                _sh.copyfile(_src, _dst)
            except Exception:
                pass

if __name__ == "__main__":
    main()
