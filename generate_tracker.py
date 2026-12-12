#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
GTA6 中文看板生成器（自包含单文件 · 可分享 · 15分钟自动更新 · 汉化按钮）
数据源：PortWatch（community/tracker/mods/pinned，每 3 小时 scout 刷新）
用法：python generate_tracker.py → 生成 gta6-port-tracker.html
生成的 HTML 内嵌全部数据快照（分享出去打开即看），前端每 15 分钟经多代理尝试更新，
失败则保留内嵌数据。汉化按钮使用生成时预翻译的中文（内嵌），手机端无需联网。
"""
import json, os, re, urllib.request, urllib.parse, datetime, time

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
REL_TTL = 900          # 缓存 15 分钟（与 Actions 周期对齐）
REL_MAX_BUILDS = 12    # 只抓排行榜前 12 名，控制 API 配额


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


def fetch_releases(community, token=None):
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

    # 排行榜前 N 名
    rows = []
    for k, v in (community.get("builds") or {}).items():
        score = (v.get("lab") or {}).get("score") or 0
        if score > 0:
            rows.append((k, v, score))
    rows.sort(key=lambda r: -r[2])

    out = {}
    calls = 0
    for k, v, score in rows[:REL_MAX_BUILDS]:
        repo = v.get("repo")
        if not repo or not repo.startswith("github.com") and "/" not in repo:
            continue
        if "github.com" in repo:
            repo = repo.split("github.com/")[-1].strip("/")
        out[repo] = cached_data.get(repo) or []
        # 缓存里已有就不重复请求
        if out[repo]:
            continue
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
            print(f"    [release] {repo} 失败: {str(ex)[:50]}")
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
<style>
:root{
  --bg:#070a12;--card:rgba(17,23,37,.62);--card2:rgba(13,19,32,.72);
  --line:rgba(120,150,205,.16);--line-hi:rgba(0,212,255,.42);
  --txt:#eaf0fa;--sub:#8b98b0;
  --amber:#ffb800;--cyan:#00d4ff;--red:#ff4757;--green:#2ed573;--purple:#a55bff;
  --glass:rgba(16,22,36,.58);--glass-hi:rgba(22,31,50,.72);
  --neon:rgba(0,212,255,.55);--neon2:rgba(255,184,0,.5);
}
*{box-sizing:border-box;margin:0;padding:0}
body{
  background:var(--bg);color:var(--txt);
  font-family:"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif;
  line-height:1.6;padding:22px 16px 50px;
  position:relative;min-height:100vh;overflow-x:hidden;
}
/* 背景图：模糊 + 压暗 */
body::before{
  content:"";position:fixed;inset:-4%;z-index:-3;
  background:url("assets/bg-vicecity.jpg") center 35%/cover no-repeat;
  filter:blur(5px) brightness(.68) saturate(1.05);
  transform:scale(1.04);pointer-events:none;
}
/* 半透明暗色遮罩，保证文字清晰 */
body::after{
  content:"";position:fixed;inset:0;z-index:-2;pointer-events:none;
  background:
    linear-gradient(180deg,rgba(6,9,17,.50) 0%,rgba(6,9,17,.64) 40%,rgba(6,9,17,.80) 100%),
    radial-gradient(900px 520px at 12% -8%,rgba(0,120,180,.20),transparent 62%),
    radial-gradient(760px 460px at 108% 4%,rgba(150,40,120,.18),transparent 58%);
}
/* 顶部霓虹光带 */
body>.wrap::before{
  content:"";display:block;height:2px;margin:0 0 16px;border-radius:2px;
  background:linear-gradient(90deg,transparent,rgba(0,212,255,.55),rgba(255,184,0,.5),rgba(165,91,255,.45),transparent);
  filter:blur(.4px);opacity:.85;
}
.wrap{max-width:1120px;margin:0 auto}
.hero{
  position:relative;border:1px solid var(--line);border-radius:18px;
  padding:22px 26px 20px;margin-bottom:14px;overflow:hidden;
  background:linear-gradient(135deg,rgba(0,212,255,.10),rgba(165,91,255,.05) 42%,rgba(255,184,0,.04) 72%,transparent),
             rgba(14,19,31,.86);
  box-shadow:0 10px 32px rgba(0,0,0,.38),inset 0 1px 0 rgba(255,255,255,.05);
}
/* ===== 主角人像装饰（不遮挡文字） ===== */
.hero-deco{
  position:absolute;right:0;top:0;bottom:0;
  width:min(640px,54%);height:100%;
  object-fit:cover;object-position:62% 34%;
  opacity:.96;pointer-events:none;z-index:0;
  border-radius:0 18px 18px 0;
}
.hero-deco-shade{
  position:absolute;right:0;top:0;bottom:0;
  width:min(640px,54%);pointer-events:none;z-index:0;
  background:linear-gradient(90deg,
    rgba(9,12,20,.97) 0%,
    rgba(9,12,20,.90) 10%,
    rgba(9,12,20,.68) 26%,
    rgba(9,12,20,.40) 42%,
    rgba(9,12,20,.16) 58%,
    rgba(9,12,20,.04) 72%,
    transparent 86%);
}
.hero>:not(.hero-deco):not(.hero-deco-shade){position:relative;z-index:1}
.hero-logo{
  display:block;width:150px;height:auto;
  margin:0 0 12px;position:relative;z-index:1;
}
@media(max-width:900px){
  /* 窄屏隐藏 hero 人像，避免挤压文字 */
  .hero-deco{display:none}
  .tail-deco{height:150px}
  .tail-deco .t1,.tail-deco .t2{opacity:.26}
}
@media(max-width:640px){
  .hero-logo{width:136px;max-width:52%}
  .tail-deco{height:110px;margin:16px 0 4px}
  /* 移动端：降低模糊开销，保证流畅 */
  body::before{filter:blur(4px) brightness(.36) saturate(.85)}
  .hero,.kpi,.card,.listbox,.voice,.board,.tabs{
    backdrop-filter:blur(8px) saturate(1.05);
    -webkit-backdrop-filter:blur(8px) saturate(1.05);
  }
  .hero{padding:18px 18px 16px}
  .kpi,.card,.voice{clip-path:polygon(8px 0,100% 0,100% calc(100% - 8px),calc(100% - 8px) 100%,0 100%,0 8px)}
}
/* 减少动态效果偏好 */
@media(prefers-reduced-motion:reduce){
  .kpi,.card,.voice,.listbox,.tabs,.hero{transition:none}
  .kpi:hover,.card:hover,.voice:hover,.listbox:hover,.tabs:hover{transform:none}
  .new-badge{animation:none}
}
.tag{font-size:11px;letter-spacing:2px;color:var(--cyan);border:1px solid rgba(0,212,255,.4);border-radius:20px;padding:2px 11px;display:inline-block;margin-bottom:8px}
h1{font-size:24px;margin-bottom:6px}h1 span{background:linear-gradient(90deg,var(--cyan),var(--purple));-webkit-background-clip:text;background-clip:text;color:transparent}
.hero p{color:var(--sub);font-size:12.5px;max-width:min(560px,56%)}.hero .stamp{font-size:11px;color:#6f7d96;margin-top:8px}.hero .stamp b{color:var(--cyan)}
.toolbar{display:flex;gap:9px;flex-wrap:wrap;align-items:center;margin-bottom:14px}
/* ===== 访问量观察（仅创作者版） ===== */
.visits{
  display:flex;gap:11px;flex-wrap:wrap;align-items:center;
  background:var(--glass);border:1px solid var(--line);border-radius:11px;
  padding:9px 15px;margin-bottom:14px;font-size:11px;color:var(--sub);
  backdrop-filter:blur(10px);-webkit-backdrop-filter:blur(10px);
}
.visits .vs-item{display:inline-flex;align-items:baseline;gap:4px;white-space:nowrap}
.visits .vs-item b{
  color:var(--cyan);font-size:14px;font-weight:800;
  font-variant-numeric:tabular-nums;letter-spacing:.3px;
}
.visits .vs-sep{color:#3a4761;font-size:12px}
.visits .vs-note{margin-left:auto;font-size:9.5px;color:#5f6c85;white-space:nowrap}
.visits .vs-note.ok{color:var(--green)}
.visits .vs-note.err{color:var(--amber)}
.visits .vs-badge{height:17px;vertical-align:-4px;margin-left:5px;border-radius:3px}
@media(max-width:640px){
  .visits{gap:8px;padding:8px 12px;font-size:10.5px}
  .visits .vs-item b{font-size:13px}
  .visits .vs-note{margin-left:0;width:100%}
}
.btn{font-size:12px;cursor:pointer;border:1px solid var(--line);background:var(--card);color:var(--txt);border-radius:9px;padding:8px 14px;transition:.2s}
.btn:hover{border-color:var(--cyan);color:var(--cyan)}
.btn.primary{background:linear-gradient(135deg,rgba(0,212,255,.16),rgba(165,91,255,.16));border-color:rgba(0,212,255,.4);color:var(--cyan);font-weight:600}
.btn.on{background:linear-gradient(135deg,rgba(46,213,115,.18),rgba(0,212,255,.12));border-color:var(--green);color:var(--green)}
.live-dot{width:8px;height:8px;border-radius:50%;background:var(--amber);display:inline-block;margin-right:6px;box-shadow:0 0 0 3px rgba(255,184,0,.12)}
.live-dot.ok{background:var(--green);box-shadow:0 0 0 3px rgba(46,213,115,.12)}
.live-dot.err{background:var(--red);box-shadow:0 0 0 3px rgba(255,71,87,.12)}
.sync{font-size:11px;color:var(--sub);margin-left:auto}
.notice{background:rgba(46,213,115,.07);border:1px solid rgba(46,213,115,.28);border-radius:10px;padding:10px 14px;font-size:11.5px;color:#a8d8bd;margin-bottom:14px}.notice b{color:var(--green)}
.pin{background:rgba(255,184,0,.08);border:1px solid rgba(255,184,0,.26);border-radius:10px;padding:9px 14px;font-size:11.5px;color:#e7c98a;margin-bottom:14px}.pin b{color:var(--amber)}
.sec{font-size:15px;margin:20px 0 9px;display:flex;align-items:center;gap:9px}.sec:before{content:"";width:4px;height:15px;border-radius:3px;background:linear-gradient(var(--cyan),var(--purple))}.sec small{font-size:10px;color:var(--sub);font-weight:400;margin-left:auto}
.kpis{display:grid;grid-template-columns:repeat(4,1fr);gap:10px}
.kpi{background:var(--glass);border:1px solid var(--line);border-radius:12px;padding:13px 15px}.kpi .v{font-size:22px;font-weight:700}.kpi .l{font-size:10.5px;color:var(--sub);margin-top:4px}
.cyan{color:var(--cyan)}.amber{color:var(--amber)}.green{color:var(--green)}.purple{color:var(--purple)}.red{color:var(--red)}
.board{
  background:var(--glass);border:1px solid var(--line);border-radius:14px;overflow:hidden;
  box-shadow:0 6px 22px rgba(0,0,0,.34),inset 0 1px 0 rgba(255,255,255,.045);
}
.board:hover{border-color:rgba(0,212,255,.26)}
.thead,.rrow{display:grid;grid-template-columns:26px 1.5fr 50px 1fr 48px 100px;align-items:center;gap:9px;padding:9px 14px}
.thead{font-size:10px;color:var(--sub);background:var(--card2);border-bottom:1px solid var(--line)}
.rrow{border-bottom:1px solid #1b2436;font-size:12px}.rrow:last-child{border-bottom:none}.rrow.top{background:linear-gradient(90deg,rgba(255,184,0,.06),transparent 60%)}
.rk{text-align:center;font-weight:800;color:#5f6c85}.rrow.top .rk{color:var(--amber)}
.rname{font-weight:700;font-size:12.5px}.rmeta{font-size:9.5px;color:var(--sub);font-weight:400}
.st{font-size:9px;padding:0 6px;border-radius:8px;margin-left:5px;vertical-align:middle}.st-test{background:rgba(46,213,115,.15);color:var(--green)}.st-old{background:rgba(139,152,176,.15);color:var(--sub)}
.rpct{font-weight:800;color:var(--amber);font-variant-numeric:tabular-nums}
.bar{height:7px;background:#1d2740;border-radius:4px;overflow:hidden}.bar i{display:block;height:100%;border-radius:4px}
.rfps{color:var(--cyan);font-weight:700;text-align:right;font-variant-numeric:tabular-nums}.rfps small{font-size:9px;color:var(--sub);font-weight:400}
.rlinks{display:flex;gap:5px;justify-content:flex-end;flex-wrap:wrap}.mini{font-size:9.5px;color:var(--cyan);text-decoration:none;border:1px solid rgba(0,212,255,.25);border-radius:5px;padding:1px 6px}.mini:hover{background:rgba(0,212,255,.1)}
.bfoot{font-size:10px;color:var(--sub);padding:9px 14px;background:var(--card2);border-top:1px solid var(--line)}
/* ===== 新版标识 / 版本列表 ===== */
.new-badge{display:inline-block;font-size:8.5px;font-weight:800;letter-spacing:.5px;
  background:linear-gradient(135deg,#ff4757,#ff8c00);color:#fff;border-radius:5px;
  padding:1px 6px;margin-left:5px;vertical-align:middle;animation:pulseNew 2s infinite}
@keyframes pulseNew{0%,100%{opacity:1}50%{opacity:.55}}
.newtip{font-size:9px;color:#ffb066;margin-top:3px;font-weight:600}
.vers{display:flex;gap:4px;flex-wrap:wrap;margin-top:5px}
.ver{font-size:8.5px;color:#9fb4d8;background:#16203a;border:1px solid #24314d;
  border-radius:5px;padding:1px 6px;text-decoration:none;display:inline-flex;align-items:center;gap:3px;
  transition:.15s;white-space:nowrap}
.ver:hover{border-color:var(--cyan);color:var(--cyan);background:rgba(0,212,255,.08)}
.ver.latest{color:var(--amber);border-color:rgba(255,184,0,.4);background:rgba(255,184,0,.08);font-weight:700}
.ver.latest:hover{background:rgba(255,184,0,.15)}
.ver i{font-style:normal;color:#6b7a94;font-size:7.5px}
.ver.none{color:#4f5b73;background:transparent;border-color:#1b2436;cursor:default}
/* 社区声音时间 */
.vtime{font-size:8.5px;color:#5f6c85;margin-left:auto;white-space:nowrap}
/* ===== 榜单切换标签 ===== */
.tabs{display:flex;gap:6px;margin-bottom:8px;flex-wrap:wrap}
.tab{font-size:11px;cursor:pointer;border:1px solid var(--line);background:var(--card);
  color:var(--sub);border-radius:8px;padding:5px 13px;transition:.18s;font-weight:600}
.tab:hover{border-color:#3f5070;color:var(--txt)}
.tab.on{background:linear-gradient(135deg,rgba(0,212,255,.16),rgba(165,91,255,.12));
  border-color:rgba(0,212,255,.5);color:var(--cyan)}
.tab .cnt{font-size:9px;opacity:.7;margin-left:3px}
/* 星标热度条 */
.star-bar{height:7px;background:#1d2740;border-radius:4px;overflow:hidden}
.star-bar i{display:block;height:100%;border-radius:4px;background:linear-gradient(90deg,#ffb800,#ff6b00)}
.ver-tag{font-size:8.5px;padding:1px 6px;border-radius:6px;margin-left:4px;white-space:nowrap;font-weight:600}
.bw-head{background:rgba(10,14,24,.55);border:1px solid var(--line);border-radius:12px;padding:14px 16px;margin-bottom:10px}
.bw-src{font-size:10.5px;color:var(--sub);margin-bottom:12px}
.bw-src a{color:var(--cyan);text-decoration:none}
.bw-row{display:grid;grid-template-columns:64px 1fr 56px;align-items:center;gap:10px;margin-bottom:9px}
.bw-tag{font-size:9px;font-weight:800;letter-spacing:.5px;border-radius:5px;padding:2px 0;text-align:center}
.bw-tag.nv{background:rgba(118,185,0,.16);color:#8fd10a;border:1px solid rgba(118,185,0,.35)}
.bw-tag.amd{background:rgba(237,28,36,.14);color:#ff6b72;border:1px solid rgba(237,28,36,.32)}
.bw-barwrap{position:relative}
.bw-bar{position:relative;height:9px;background:#1a2337;border-radius:5px;overflow:visible}
.bw-bar i{display:block;height:100%;border-radius:5px;transition:width .8s ease}
.bw-bar.nv i{background:linear-gradient(90deg,#76b900,#a8e01a)}
.bw-bar.amd i{background:linear-gradient(90deg,#ed1c24,#ff6b72)}
.bw-tick{position:absolute;top:-2px;width:2px;height:13px;background:rgba(255,255,255,.55);border-radius:1px;transform:translateX(-1px)}
.bw-avs{display:flex;gap:3px;margin-top:5px;height:18px}
.bw-av{width:18px;height:18px;border-radius:4px;object-fit:cover;background:#1a2337;border:1px solid rgba(255,255,255,.08)}
.bw-pct{font-size:15px;font-weight:800;text-align:right;font-variant-numeric:tabular-nums}
.bw-pct.nv{color:#a8e01a}
.bw-pct.amd{color:#ff6b72}
.bw-timers{display:flex;gap:10px;flex-wrap:wrap;margin:12px 0 10px;padding-top:12px;border-top:1px solid rgba(255,255,255,.06)}
.bw-timer{flex:1;min-width:150px;background:rgba(255,255,255,.03);border:1px solid var(--line);border-radius:9px;padding:8px 12px}
.bw-tl{display:block;font-size:9px;color:var(--sub);margin-bottom:3px}
.bw-timer b{font-size:15px;font-weight:800;color:var(--cyan);font-variant-numeric:tabular-nums;letter-spacing:.4px}
.bw-timer b i{font-style:normal;font-size:9px;color:var(--sub);font-weight:400;margin:0 1px}
.bw-timer b.hot{color:var(--amber)}
.bw-pred{font-size:9px;color:var(--sub);align-self:center}
.bw-filters{display:flex;gap:6px;flex-wrap:wrap}
.bw-f{font-size:10px;cursor:pointer;border:1px solid var(--line);background:transparent;color:var(--sub);border-radius:7px;padding:4px 11px;transition:.18s;font-weight:600}
.bw-f:hover{border-color:#3f5070;color:var(--txt)}
.bw-f.on{background:rgba(0,212,255,.14);border-color:rgba(0,212,255,.45);color:var(--cyan)}
.r-av{width:20px;height:20px;border-radius:5px;object-fit:cover;vertical-align:-5px;margin-right:6px;background:#1a2337;border:1px solid rgba(255,255,255,.08)}
@media(max-width:640px){
  .bw-row{grid-template-columns:52px 1fr 46px;gap:7px}
  .bw-timer{min-width:100%}
  .bw-timers{gap:7px}
}
.ver-tag.ok{background:rgba(46,213,115,.14);color:var(--green);border:1px solid rgba(46,213,115,.3)}
.ver-tag.est{background:rgba(255,184,0,.12);color:var(--amber);border:1px solid rgba(255,184,0,.28)}
.lang{font-size:9px;background:#1a2234;border:1px solid var(--line);border-radius:5px;
  padding:0 6px;color:#9fb4d8;margin-left:4px;white-space:nowrap}
.gh-head{font-size:11px;color:var(--sub);margin-bottom:10px;padding:9px 12px;
  background:rgba(0,212,255,.05);border:1px solid rgba(0,212,255,.18);border-radius:9px}
.gh-head b{color:var(--cyan)}
.gh-head a{color:var(--cyan);text-decoration:none}
.gh-head a:hover{text-decoration:underline}


.fb-grid{display:grid;grid-template-columns:repeat(3,1fr);gap:10px}
.fb{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:13px 15px;text-decoration:none;color:var(--txt);transition:.2s}.fb:hover{border-color:var(--cyan);transform:translateY(-2px)}
.fb b{display:block;font-size:12.5px;margin-bottom:3px}.fb span{font-size:10.5px;color:var(--sub)}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:10px}
/* 统一玻璃卡片基类 */
.kpi,.board,.card,.listbox,.voice,.hero,.frame-wrap,.tabs{
  backdrop-filter:blur(12px) saturate(1.12);
  -webkit-backdrop-filter:blur(12px) saturate(1.12);
}
.kpi,.card,.listbox,.voice,.tabs{
  background:var(--glass);
  border:1px solid var(--line);
  box-shadow:0 4px 16px rgba(0,0,0,.30),inset 0 1px 0 rgba(255,255,255,.045);
  transition:transform .22s ease,border-color .22s ease,box-shadow .22s ease,background .22s ease;
}
.kpi:hover,.card:hover,.voice:hover,.listbox:hover,.tabs:hover{
  transform:translateY(-2px);
  border-color:var(--line-hi);
  background:var(--glass-hi);
  box-shadow:0 8px 26px rgba(0,0,0,.42),0 0 0 1px rgba(0,212,255,.10),inset 0 1px 0 rgba(255,255,255,.06);
}
/* GTA 风格切角（左上 / 右下） */
.card,.kpi,.voice{
  position:relative;
  clip-path:polygon(16px 0,100% 0,100% calc(100% - 16px),calc(100% - 16px) 100%,0 100%,0 16px);
}
/* 切角处的霓虹斜边（左上：青色） */
.card::after,.kpi::after,.voice::after{
  content:"";position:absolute;pointer-events:none;
  left:0;top:0;width:23px;height:23px;
  background:linear-gradient(135deg,transparent calc(50% - 1.2px),var(--cyan) calc(50% - 1.2px) calc(50% + 0.4px),transparent calc(50% + 0.4px));
  opacity:.75;filter:drop-shadow(0 0 3px rgba(0,212,255,.55));
}
/* 切角处的霓虹斜边（右下：琥珀） */
.card::before,.kpi::before,.voice::before{
  content:"";position:absolute;pointer-events:none;
  right:0;bottom:0;width:23px;height:23px;
  background:linear-gradient(315deg,transparent calc(50% - 1.2px),var(--amber) calc(50% - 1.2px) calc(50% + 0.4px),transparent calc(50% + 0.4px));
  opacity:.62;filter:drop-shadow(0 0 3px rgba(255,184,0,.45));
}
.card{background:var(--glass);border:1px solid var(--line);border-radius:12px;padding:12px 14px}
.cname{font-size:12.5px;font-weight:700}.cmeta{font-size:10px;color:var(--sub);margin-top:2px}
.csum{font-size:10.8px;color:#aab5cb;margin:7px 0}
.bad{font-size:9px;padding:1px 6px;border-radius:8px;background:rgba(0,212,255,.12);color:var(--cyan);border:1px solid rgba(0,212,255,.3);margin-left:5px}
.bad.nuke{background:rgba(255,71,87,.12);color:var(--red);border-color:rgba(255,71,87,.3)}.bad.watch{background:rgba(139,152,176,.12);color:var(--sub);border-color:var(--line)}
/* 项目卡片折叠按钮 */
.proj-more{grid-column:1/-1;text-align:center;padding:10px 0 2px}
.proj-more .btn{font-size:11.5px;padding:9px 20px;border-radius:10px}
.proj-more .btn .rest{font-size:9.5px;color:var(--sub);margin-left:7px;font-weight:400}
.clinks{display:flex;gap:6px;flex-wrap:wrap}.lnk{font-size:10px;color:#b8c2d6;background:#1a2234;border:1px solid var(--line);border-radius:6px;padding:2px 8px;text-decoration:none}.lnk:hover{border-color:var(--cyan);color:var(--cyan)}
.lnk.gh{color:var(--green);border-color:rgba(46,213,115,.3)}.lnk.dm{color:var(--red);border-color:rgba(255,71,87,.3)}
.news{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:4px 17px}.news-item{padding:10px 0;border-bottom:1px solid #1b2436}.news-item:last-child{border-bottom:none}
.nd{font-size:10px;color:var(--sub)}.cat{color:var(--purple);margin-left:6px}.nt{font-size:12px;font-weight:600;margin:2px 0}.ndek{font-size:10.5px;color:#9faac0}
.nsrc{margin-top:4px;display:flex;gap:7px;flex-wrap:wrap}.nsrc a{font-size:9.5px;color:var(--cyan);text-decoration:none;border:1px solid rgba(0,212,255,.25);border-radius:5px;padding:1px 6px}.nsrc a:hover{background:rgba(0,212,255,.1)}
.two{display:grid;grid-template-columns:1fr 1fr;gap:12px}
.listbox{background:var(--glass);border:1px solid var(--line);border-radius:14px;padding:14px 17px}.listbox h3{font-size:12.5px;margin-bottom:8px}
.listbox ul{list-style:none}.listbox li{font-size:11px;padding:5px 0;border-bottom:1px dashed #202a3e;color:#aab5cb}.listbox li:last-child{border:none}
.listbox a{color:#cfe0ff;text-decoration:none}.listbox a:hover{color:var(--cyan);text-decoration:underline}.listbox li span{color:var(--sub);font-size:10px}
.src{font-size:10.5px;color:#7c8aa4;margin-top:15px}
/* 双模式：访客模式隐藏仅供本人查看的说明 */
body.share-mode .owner-only{display:none !important}
body:not(.share-mode) .share-only{display:none !important}
body.share-mode .hero .stamp{display:none !important}
.author{display:none;font-size:12px;color:var(--sub);margin-top:10px;padding-top:10px;border-top:1px solid rgba(255,255,255,.06)}
body.share-mode .author{display:block}
body.share-mode .hero .tag{display:none}.src a{color:#9fb4d8;text-decoration:none;margin-right:12px}.src a:hover{color:var(--cyan)}
/* ===== 页脚上方收尾人像 ===== */
.tail-deco{
  position:relative;height:210px;margin:26px 0 6px;
  pointer-events:none;overflow:hidden;
}
.tail-deco .t1{
  position:absolute;left:0;bottom:0;width:min(340px,34%);height:100%;
  background:url("assets/deco/jason.webp") left bottom/contain no-repeat;
  opacity:.34;filter:brightness(.8) saturate(.9);
}
.tail-deco .t2{
  position:absolute;right:0;bottom:0;width:min(330px,33%);height:100%;
  background:url("assets/deco/lucia.webp") right bottom/contain no-repeat;
  opacity:.34;filter:brightness(.8) saturate(.9);
}
.tail-deco::after{
  content:"";position:absolute;left:50%;top:50%;transform:translate(-50%,-50%);
  width:62%;height:1px;background:linear-gradient(90deg,transparent,rgba(0,212,255,.22),transparent);
}
footer{text-align:center;color:#4f5b73;font-size:10px;margin-top:20px}
/* ===== 双栏布局 + 右侧社区声音 ===== */
.layout{display:grid;grid-template-columns:minmax(0,1fr) 316px;gap:16px;align-items:start}
.main{min-width:0}
.sidebar{position:sticky;top:14px;display:flex;flex-direction:column;gap:9px;max-height:calc(100vh - 30px);overflow-y:auto;scrollbar-width:thin;padding-right:2px}
.sidebar::-webkit-scrollbar{width:5px}.sidebar::-webkit-scrollbar-thumb{background:#2a3549;border-radius:3px}
.sb-title{font-size:13px;font-weight:700;display:flex;align-items:center;gap:6px;position:sticky;top:0;background:var(--bg);padding:5px 0;z-index:2}
.sb-title small{font-size:9.5px;color:var(--sub);font-weight:400;margin-left:auto}
.voice{background:var(--glass);border:1px solid var(--line);border-radius:11px;padding:11px 13px}
.voice:hover{border-color:var(--line-hi)}
.vh{display:flex;align-items:center;gap:6px;margin-bottom:7px;flex-wrap:wrap}
.vt{font-size:9px;padding:1px 7px;border-radius:8px;font-weight:700;letter-spacing:.3px}
.vt-pin{background:rgba(255,184,0,.15);color:var(--amber);border:1px solid rgba(255,184,0,.32)}
.vt-test{background:rgba(0,212,255,.13);color:var(--cyan);border:1px solid rgba(0,212,255,.3)}
.vt-mod{background:rgba(46,213,115,.13);color:var(--green);border:1px solid rgba(46,213,115,.3)}
.vt-auth{background:rgba(165,91,255,.13);color:var(--purple);border:1px solid rgba(165,91,255,.3)}
.vname{font-size:10.5px;color:#cfd8e8;font-weight:600}
.vtext{font-size:11.3px;color:#b3bfd4;line-height:1.55}
.vsrc{font-size:9px;color:var(--sub);margin-top:8px;padding-top:7px;border-top:1px dashed #202a3e;line-height:1.5}
.vsrc b{color:#9fb0cc;font-weight:600}
.vsrc a{color:var(--cyan);text-decoration:none}
.vsrc a:hover{text-decoration:underline}
.vempty{font-size:10.5px;color:var(--sub);padding:14px;text-align:center}
@media(max-width:980px){
  .layout{grid-template-columns:1fr}
  .sidebar{position:static;max-height:none;overflow:visible;margin-top:4px}
  .sb-title{position:static}
}

@media(max-width:820px){.fb-grid,.grid,.two{grid-template-columns:1fr}.kpis{grid-template-columns:1fr 1fr}.thead{display:none}.rrow{grid-template-columns:22px 1fr 50px;grid-template-areas:"r n p" ". b b" ". f l"}.rk{grid-area:r}.rname{grid-area:n}.rpct{grid-area:p}.rbar{grid-area:b}.rfps{grid-area:f}.rlinks{grid-area:l;justify-content:flex-start}.sync{margin-left:0;width:100%}}
</style>
</head>
<body><div class="wrap">

<div class="hero">
  <img class="hero-deco" src="assets/deco/pair-club.webp" alt="" aria-hidden="true" loading="eager" decoding="async">
  <div class="hero-deco-shade" aria-hidden="true"></div>
  <img class="hero-logo" src="assets/logo.png" alt="Grand Theft Auto VI" loading="eager" decoding="async">
  <span class="tag">可分享 · 15 分钟自动更新 · 汉化按钮</span>
  <h1>GTA6 <span>PC 移植</span>中文实时看板</h1>
  <p class="owner-only">数据来自 PortWatch 社区实测（每 3 小时刷新）。本页已内嵌完整数据快照，分享出去打开即看中文；联网时每 15 分钟自动检测更新。</p>
  <div class="stamp owner-only">数据时间 <b id="stamp">—</b> · <span id="stamp2">—</span></div>
  <div class="author">整理分享 · <b style="color:var(--amber);font-weight:600">大白兔</b></div>
</div>

<div class="toolbar">
  <button class="btn primary on" id="btnTrans">🌐 中文（点此看原文）</button>
  <button class="btn" id="btnRefresh">🔄 立即更新</button>
  <span class="sync owner-only"><span class="live-dot" id="dot"></span><span id="syncTxt">等待更新…</span></span>
</div>

<div class="visits owner-only" id="visitsBox">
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

<div class="notice owner-only"><b>✅ 全中文内置：</b>无需网页嵌入，打开即见，不会白屏。<b>已默认中文显示</b>；点右上按钮可切换查看英文原文。</div>

<div class="layout">
<div class="main">

<div class="kpis" id="kpis"></div>

<div class="sec">实时排行榜 <small class="owner-only">社区实测分 · 每 15 分钟自动更新</small><small class="share-only">数据每 15 分钟更新</small></div>
<div class="tabs" id="boardTabs"></div>
<div class="board" id="board"></div>

<div class="sec">社区反馈与入口 <small>全部可点击</small></div>
<div class="fb-grid" id="fb"></div>

<div class="sec">项目仓库与实测证据 <small id="projCnt">—</small></div>
<div class="grid" id="projects"></div>

<div class="two">
  <div class="listbox"><h3>🔌 MOD 生态（标注实测可用构建）</h3><ul id="mods"></ul></div>
  <div class="listbox"><h3>📰 社区头条（自动聚合）</h3><ul id="headlines"></ul></div>
</div>

<div class="sec">最新新闻 <small class="owner-only">已自动翻译 · 附原始报道链接</small><small class="share-only">附原文链接</small></div>
<div class="news" id="news"></div>

</div><!-- /main -->

<aside class="sidebar">
  <div class="sb-title">📣 社区声音 <small>测试者 / 作者 / 热点</small></div>
  <div id="voices"></div>
</aside>

</div><!-- /layout -->

<div class="owner-only">
<div class="sec">说明 <small>分享与更新</small></div>
<div class="listbox"><ul>
  <li><b>分享：</b>把本 HTML 文件发给别人，双击打开即可看到完整中文数据（无需服务器）。</li>
  <li><b>自动更新：</b>页面每 15 分钟检测同源 version.json，发现新数据会自动刷新。</li>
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
<div class="tail-deco" aria-hidden="true"><div class="t1"></div><div class="t2"></div></div>
<footer class="owner-only">信息聚合可视化 · 非官方数据 · 内容勿用于非法用途</footer>
<footer class="share-only" style="display:none">大白兔 整理分享</footer>
</div>

<script>
/* ===== 内嵌数据快照（分享出去打开即看） ===== */
var SNAPSHOT = __SNAPSHOT__;
var DATA = JSON.parse(JSON.stringify(SNAPSHOT));
var RELEASES = __RELEASES__;
var GTAHUB = __GTAHUB__;
var TRAFFIC = __TRAFFIC__;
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
function renderKpis(){
  var d=DATA.community, builds=d.builds||{}, rows=[];
  for(var k in builds){var b=builds[k],lab=b.lab||{},s=lab.score||0;if(s>0)rows.push({k:k,v:b,s:s})}
  rows.sort(function(a,b){return b.s-a.s});
  var top=rows[0];
  var html='';
  html+='<div class="kpi"><div class="v cyan">'+(top?fnum(top.s):'—')+'%</div><div class="l">当前最高（'+(top?esc(top.v.name||top.k):'—')+'）</div></div>';
  html+='<div class="kpi"><div class="v green">'+(top?fnum((top.v.gta||{}).fps):'—')+'</div><div class="l">榜首帧率（1440p 升 4K）</div></div>';
  html+='<div class="kpi"><div class="v purple">'+((d.totals||{}).testers||0).toLocaleString()+'</div><div class="l">社区测试者</div></div>';
  html+='<div class="kpi"><div class="v amber">'+((d.totals||{}).reports||0).toLocaleString()+'</div><div class="l">累计实测报告</div></div>';
  document.getElementById('kpis').innerHTML=html;
}
function renderBoard(){
  renderBoardTabs();
  if(boardTab==='gtahub'){ renderHubBoard(); return; }
  if(boardTab==='buildwatch'){ renderBuildWatchBoard(); return; }
  var d=DATA.community, builds=d.builds||{}, rows=[];
  for(var k in builds){var b=builds[k],lab=b.lab||{},s=lab.score||0;if(s>0)rows.push({k:k,v:b,s:s})}
  rows.sort(function(a,b){return b.s-a.s});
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
    if(rels.length){
      var show=rels.slice(0,3);   /* 版本队列：最新优先，最多 3 个 */
      verHtml='<div class="vers">'+
        show.map(function(x,j){
          var label=(j===0?'★ ':'')+esc(x.tag||'版本');
          var when='';
          if(x.at){
            var dd=new Date(x.at);
            if(!isNaN(dd.getTime())){
              when=(''+dd.getMonth()+1).padStart(2,'0')+'-'+(''+dd.getDate()).padStart(2,'0');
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
       '<div class="rname">'+esc(v.name||k)+' '+newBadge+' <span class="st '+stCls+'">'+stTxt+'</span>'+
       (newTip?'<div class="newtip">🆕 '+newTip+'</div>':'')+
       '<div class="rmeta">显存 '+fnum(g.vramGb)+'G · 内存 '+fnum(g.ramGb,0)+'G · '+(v.testers||0)+' 名测试者</div>'+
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
function fmtMD(iso){
  if(!iso)return '';
  var d=new Date(iso);
  if(isNaN(d.getTime()))return '';
  function p(n){return (''+n).padStart(2,'0')}
  return p(d.getMonth()+1)+'-'+p(d.getDate());
}

function renderBoardTabs(){
  var pw=(DATA.community.builds?Object.keys(DATA.community.builds).length:0);
  var hub=((GTAHUB&&GTAHUB.repos)||[]).length;
  var el=document.getElementById('boardTabs');
  if(!el)return;
  var bw=((BUILDWATCH&&BUILDWATCH.projects)||[]).length;
  el.innerHTML=
    '<button class="tab '+(boardTab==='portwatch'?'on':'')+'" data-tab="portwatch">🏁 PortWatch 榜单<span class="cnt">'+pw+'</span></button>'+
    '<button class="tab '+(boardTab==='gtahub'?'on':'')+'" data-tab="gtahub">🌐 GTAHUB 仓库榜<span class="cnt">'+hub+'</span></button>'+
    '<button class="tab '+(boardTab==='buildwatch'?'on':'')+'" data-tab="buildwatch">📊 BuildWatch 榜<span class="cnt">'+bw+'</span></button>';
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
      '<div class="rname"><a href="'+esc(r.url)+'" target="_blank" rel="noopener" style="color:inherit;text-decoration:none">'+esc(r.name)+'</a> '+newBadge+
      (r.lang?'<span class="lang">'+esc(r.lang)+'</span>':'')+
      '<div class="rmeta">'+esc(fmtMD(r.updated)+' 更新')+' · '+esc(fmtAgo(r.updated))+' · 🍴 '+r.forks+desc+'</div>'+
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
}

function renderBuildWatchBoard(){
  var box=document.getElementById('board');
  var d=BUILDWATCH||{};
  var ps=d.projects||[];
  if(!ps.length){
    box.innerHTML='<div class="gh-head">⚠️ BuildWatch 数据暂未抓取到，稍后自动更新。</div>';
    return;
  }
  var nv=[], amd=[];
  ps.forEach(function(p){
    var v=p.vendor||[];
    if(v.indexOf('NVIDIA')>=0) nv.push(p);
    if(v.indexOf('AMD')>=0) amd.push(p);
  });
  /* 分组分数：优先用官方 vendorScores，没有则用总分 */
  function scoreOf(p,key){
    var vs=p.vendorScores||{};
    if(vs[key]!=null) return Number(vs[key])||0;
    return p.score||0;
  }
  var topAll=ps[0].score||100;
  var topNv=nv.length?Math.max.apply(null,nv.map(function(x){return scoreOf(x,'nvidia')})):0;
  var topAmd=amd.length?Math.max.apply(null,amd.map(function(x){return scoreOf(x,'amd')})):0;

  /* ---------- 头部：双分组进度条 + 倒计时 + 筛选 ---------- */
  var head='<div class="bw-head">';
  head+='<div class="bw-src">数据来自 <a href="https://buildwatch.online/" target="_blank" rel="noopener">buildwatch.online</a>'+
        ' · 共 '+ps.length+' 个构建 · 更新于 '+esc(fmtMD(d.updated)+' '+fmtAgo(d.updated))+'</div>';

  function bar(name,cls,top,list,filtKey){
    var pct=topAll>0?Math.round(top/topAll*100):0;
    var ticks=list.slice(0,12).map(function(p){
      var left=topAll>0?Math.round(scoreOf(p,filtKey)/topAll*100):0;
      return '<span class="bw-tick" style="left:'+left+'%" title="'+esc(p.name)+' '+scoreOf(p,filtKey)+'%"></span>';
    }).join('');
    var avatars=list.slice(0,8).map(function(p){
      if(!p.avatar) return '';
      return '<img class="bw-av" src="'+esc(p.avatar)+'" alt="'+esc(p.name)+'" loading="lazy" title="'+esc(p.name)+' '+scoreOf(p,filtKey)+'%">';
    }).join('');
    return '<div class="bw-row">'+
      '<div class="bw-tag '+cls+'">'+name+'</div>'+
      '<div class="bw-barwrap"><div class="bw-bar '+cls+'"><i style="width:'+pct+'%"></i>'+ticks+'</div>'+
      '<div class="bw-avs">'+avatars+'</div></div>'+
      '<div class="bw-pct '+cls+'">'+top+'%</div>'+
    '</div>';
  }
  head+=bar('NVIDIA','nv',topNv,nv,'nvidia');
  head+=bar('AMD','amd',topAmd,amd,'amd');

  /* 倒计时 */
  head+='<div class="bw-timers">'+
    '<div class="bw-timer"><span class="bw-tl">⏱ 自 EXE 发布</span><b id="bwExeTimer">—</b></div>'+
    '<div class="bw-timer"><span class="bw-tl">⏳ 预计可玩</span><b id="bwPredTimer" class="hot">—</b></div>'+
    (d.predictAt?('<div class="bw-pred">目标 '+esc(String(d.predictAt).slice(0,10))+'</div>'):'')+
  '</div>';

  /* 筛选 */
  head+='<div class="bw-filters">'+
    '<button class="bw-f '+(bwFilter==='all'?'on':'')+'" data-f="all">全部 '+ps.length+'</button>'+
    '<button class="bw-f '+(bwFilter==='nvidia'?'on':'')+'" data-f="nvidia">NVIDIA '+nv.length+'</button>'+
    '<button class="bw-f '+(bwFilter==='amd'?'on':'')+'" data-f="amd">AMD '+amd.length+'</button>'+
  '</div></div>';

  /* ---------- 列表 ---------- */
  var list = bwFilter==='nvidia'?nv : bwFilter==='amd'?amd : ps;
  var html=head+'<div class="thead"><span>#</span><span>项目 / 状态</span><span>分数</span><span>进度条</span><span>帧率</span><span style="text-align:right">链接</span></div>';

  var NOW=Date.now(), SIX_H=6*3600*1000;
  list.forEach(function(p,i){
    var updT=p.updated?new Date(p.updated).getTime():0;
    var isNew=updT && (NOW-updT)<SIX_H;
    var newBadge=isNew?'<span class="new-badge" title="近 6 小时有更新">new</span>':'';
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
      '<div class="rname">'+av+esc(p.name)+' '+newBadge+' '+verBadge+
      ' <span class="st '+stCls+'">'+stTxt+'</span>'+
      (vend?'<span class="lang">'+vend+'</span>':'')+
      '<div class="rmeta">'+esc(p.author||'')+(p.author?' · ':'')+esc(fmtMD(p.updated)+' 更新')+' · '+esc(fmtAgo(p.updated))+
      (mParts.length?(' · '+mParts.join(' · ')):'')+'</div>'+
      '</div>'+
      '<div class="rpct" style="color:var(--cyan)">'+score+'%</div>'+
      '<div class="rbar"><div class="bar"><i style="width:'+pct+'%;background:'+scoreColor(score)+'"></i></div></div>'+
      '<div class="rfps">'+(fps||'—')+'<small>fps</small></div>'+
      '<div class="rlinks">'+links+'</div></div>';
  });
  html+='<div class="bfoot">BuildWatch 评分 = 该站在统一 Xbox Series X 配置下实测的可玩度。'+
         '<span class="new-badge">new</span> = 近 6 小时有更新。✓ 已验证来自实测，~ 估算来自公开报告。</div>';
  box.innerHTML=html;

  /* 绑定筛选 + 启动倒计时 */
  box.querySelectorAll('.bw-f').forEach(function(b){
    b.onclick=function(){ bwSetFilter(b.getAttribute('data-f')); };
  });
  bwTick();
  if(!bwTimerStarted){
    bwTimerStarted=true;
    setInterval(bwTick, 1000);
  }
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

  /* ② 测试者实测反馈（取前3个构建的社区实测统计） */
  var builds=DATA.community.builds||{}, arr=[];
  for(var k in builds){var b=builds[k],lab=b.lab||{},s=lab.score||0;if(s>0)arr.push({k:k,b:b,s:s})}
  arr.sort(function(x,y){return y.s-x.s});
  arr.slice(0,3).forEach(function(it){
    var b=it.b, g=b.gta||{};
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
  renderKpis();renderBoard();renderProjects();renderMods();renderHeadlines();renderNews();renderPin();renderFb();renderVoices();
  var u=(DATA.community.updated||'');
  document.getElementById('stamp').textContent=u.slice(0,16).replace('T',' ')+' UTC';
  document.getElementById('stamp2').textContent=((DATA.community.totals||{}).testers||0).toLocaleString()+' 名测试者 · '+((DATA.community.totals||{}).reports||0).toLocaleString()+' 份报告';
}

/* ===== 自动更新：轮询同源 version.json（GitHub Pages 上 100% 可用） ===== */
/* 页面部署后，GitHub Actions 每 15 分钟重新生成 index.html 和 version.json。
   浏览器只需检测 version.json 里的 updated 是否变化，变了就自动刷新页面，
   这样无论手机还是电脑都能拿到最新数据，也不受任何跨域限制。 */
var PAGE_UPDATED=(DATA.community.updated||'');
var checking=false;
function checkVersion(manual){
  if(checking)return;checking=true;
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
    }else{
      setDot('ok','已是最新 · '+new Date().toLocaleTimeString('zh-CN'));
      if(manual)alert('当前已是最新数据（'+String(remote||PAGE_UPDATED).slice(0,16).replace('T',' ')+' UTC）');
    }
  }).catch(function(){
    checking=false;
    // 同源检测失败（例如 file:// 直接打开）时，退化为直接重载页面
    if(manual){
      if(location.protocol==='file:'){alert('本地文件模式下无法检测更新，请刷新页面或重新生成文件。');}
      else{setDot('ok','正在刷新页面…');setTimeout(function(){location.reload(true)},400);}
    }else{
      setDot('','检测更新失败，稍后重试');
    }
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
document.getElementById('btnRefresh').addEventListener('click',function(){checkVersion(true)});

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
setDot('','每 15 分钟自动检测更新');
setInterval(function(){checkVersion(false)},15*60*1000);
// 首次检测（延迟 2 秒，避免阻塞首屏）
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
        releases = fetch_releases(snap["community"], os.environ.get("GITHUB_TOKEN"))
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
    bw_payload = json.dumps(buildwatch, ensure_ascii=False, separators=(",", ":"))
    html = (TEMPLATE.replace("__SNAPSHOT__", payload)
                    .replace("__PRETRANS__", pretrans_payload)
                    .replace("__RELEASES__", rel_payload)
                    .replace("__GTAHUB__", hub_payload)
                    .replace("__TRAFFIC__", traffic_payload)
                    .replace("__BUILDWATCH__", bw_payload))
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

if __name__ == "__main__":
    main()
