#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
GTA6 中文看板生成器（自包含单文件 · 可分享 · 15分钟自动更新 · 汉化按钮）
数据源：PortWatch（community/tracker/mods/pinned，每 3 小时 scout 刷新）
用法：python generate_tracker.py → 生成 gta6-port-tracker.html
生成的 HTML 内嵌全部数据快照（分享出去打开即看），前端每 15 分钟经多代理尝试更新，
失败则保留内嵌数据。汉化按钮用 MyMemory API 把剩余英文翻译为中文。
"""
import json, os, urllib.request, datetime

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
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        raw = urllib.request.urlopen(req, timeout=30).read().decode("utf-8")
        open(os.path.join(HERE, name + ".json"), "w", encoding="utf-8").write(raw)
        out[name] = json.loads(raw)
        print(f"  [下载] {name}.json ({len(raw)} bytes)")
    return out

# 生成 HTML 模板，数据稍后以 JSON 注入（避免 f-string 与 JS 大括号冲突）
TEMPLATE = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1.0">
<title>GTA6 移植项目 · 中文实时看板</title>
<style>
:root{--bg:#080b12;--card:#111725;--card2:#0d1320;--line:#232d42;--txt:#e8edf7;--sub:#8b98b0;--amber:#ffb800;--cyan:#00d4ff;--red:#ff4757;--green:#2ed573;--purple:#a55bff}
*{box-sizing:border-box;margin:0;padding:0}
body{background:radial-gradient(1000px 520px at 12% -10%,#1b2440 0%,transparent 60%),radial-gradient(850px 480px at 110% 5%,#2a1630 0%,transparent 55%),var(--bg);color:var(--txt);font-family:"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif;line-height:1.6;padding:22px 16px 50px}
.wrap{max-width:1120px;margin:0 auto}
.hero{border:1px solid var(--line);border-radius:18px;padding:22px 26px;margin-bottom:14px;background:linear-gradient(135deg,rgba(0,212,255,.09),rgba(255,184,0,.04) 55%,transparent)}
.tag{font-size:11px;letter-spacing:2px;color:var(--cyan);border:1px solid rgba(0,212,255,.4);border-radius:20px;padding:2px 11px;display:inline-block;margin-bottom:8px}
h1{font-size:24px;margin-bottom:6px}h1 span{background:linear-gradient(90deg,var(--cyan),var(--purple));-webkit-background-clip:text;background-clip:text;color:transparent}
.hero p{color:var(--sub);font-size:12.5px;max-width:820px}.hero .stamp{font-size:11px;color:#6f7d96;margin-top:8px}.hero .stamp b{color:var(--cyan)}
.toolbar{display:flex;gap:9px;flex-wrap:wrap;align-items:center;margin-bottom:14px}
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
.kpi{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:13px 15px}.kpi .v{font-size:22px;font-weight:700}.kpi .l{font-size:10.5px;color:var(--sub);margin-top:4px}
.cyan{color:var(--cyan)}.amber{color:var(--amber)}.green{color:var(--green)}.purple{color:var(--purple)}.red{color:var(--red)}
.board{background:var(--card);border:1px solid var(--line);border-radius:14px;overflow:hidden}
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
.fb-grid{display:grid;grid-template-columns:repeat(3,1fr);gap:10px}
.fb{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:13px 15px;text-decoration:none;color:var(--txt);transition:.2s}.fb:hover{border-color:var(--cyan);transform:translateY(-2px)}
.fb b{display:block;font-size:12.5px;margin-bottom:3px}.fb span{font-size:10.5px;color:var(--sub)}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:10px}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:12px 14px}
.cname{font-size:12.5px;font-weight:700}.cmeta{font-size:10px;color:var(--sub);margin-top:2px}
.csum{font-size:10.8px;color:#aab5cb;margin:7px 0}
.bad{font-size:9px;padding:1px 6px;border-radius:8px;background:rgba(0,212,255,.12);color:var(--cyan);border:1px solid rgba(0,212,255,.3);margin-left:5px}
.bad.nuke{background:rgba(255,71,87,.12);color:var(--red);border-color:rgba(255,71,87,.3)}.bad.watch{background:rgba(139,152,176,.12);color:var(--sub);border-color:var(--line)}
.clinks{display:flex;gap:6px;flex-wrap:wrap}.lnk{font-size:10px;color:#b8c2d6;background:#1a2234;border:1px solid var(--line);border-radius:6px;padding:2px 8px;text-decoration:none}.lnk:hover{border-color:var(--cyan);color:var(--cyan)}
.lnk.gh{color:var(--green);border-color:rgba(46,213,115,.3)}.lnk.dm{color:var(--red);border-color:rgba(255,71,87,.3)}
.news{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:4px 17px}.news-item{padding:10px 0;border-bottom:1px solid #1b2436}.news-item:last-child{border-bottom:none}
.nd{font-size:10px;color:var(--sub)}.cat{color:var(--purple);margin-left:6px}.nt{font-size:12px;font-weight:600;margin:2px 0}.ndek{font-size:10.5px;color:#9faac0}
.nsrc{margin-top:4px;display:flex;gap:7px;flex-wrap:wrap}.nsrc a{font-size:9.5px;color:var(--cyan);text-decoration:none;border:1px solid rgba(0,212,255,.25);border-radius:5px;padding:1px 6px}.nsrc a:hover{background:rgba(0,212,255,.1)}
.two{display:grid;grid-template-columns:1fr 1fr;gap:12px}
.listbox{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:14px 17px}.listbox h3{font-size:12.5px;margin-bottom:8px}
.listbox ul{list-style:none}.listbox li{font-size:11px;padding:5px 0;border-bottom:1px dashed #202a3e;color:#aab5cb}.listbox li:last-child{border:none}
.listbox a{color:#cfe0ff;text-decoration:none}.listbox a:hover{color:var(--cyan);text-decoration:underline}.listbox li span{color:var(--sub);font-size:10px}
.src{font-size:10.5px;color:#7c8aa4;margin-top:15px}.src a{color:#9fb4d8;text-decoration:none;margin-right:12px}.src a:hover{color:var(--cyan)}
footer{text-align:center;color:#4f5b73;font-size:10px;margin-top:20px}
@media(max-width:820px){.fb-grid,.grid,.two{grid-template-columns:1fr}.kpis{grid-template-columns:1fr 1fr}.thead{display:none}.rrow{grid-template-columns:22px 1fr 50px;grid-template-areas:"r n p" ". b b" ". f l"}.rk{grid-area:r}.rname{grid-area:n}.rpct{grid-area:p}.rbar{grid-area:b}.rfps{grid-area:f}.rlinks{grid-area:l;justify-content:flex-start}.sync{margin-left:0;width:100%}}
</style>
</head>
<body><div class="wrap">

<div class="hero">
  <span class="tag">可分享 · 15 分钟自动更新 · 汉化按钮</span>
  <h1>GTA6 <span>PC 移植</span>中文实时看板</h1>
  <p>数据来自 PortWatch 社区实测（每 3 小时刷新）。本页已内嵌完整数据快照，分享出去打开即看中文；联网时每 15 分钟自动尝试更新，失败则保留当前数据。</p>
  <div class="stamp">数据时间 <b id="stamp">—</b> · <span id="stamp2">—</span></div>
</div>

<div class="toolbar">
  <button class="btn primary" id="btnTrans">🌐 汉化按钮（翻译英文内容）</button>
  <button class="btn" id="btnRefresh">🔄 立即更新</button>
  <span class="sync"><span class="live-dot" id="dot"></span><span id="syncTxt">等待更新…</span></span>
</div>

<div class="notice"><b>✅ 全中文内置：</b>无需网页嵌入，打开即见，不会白屏。<b>点「汉化按钮」</b>可把新闻标题、项目描述等英文内容翻译成中文，再点一次恢复原文。</div>
<div class="pin" id="pin" style="display:none"></div>

<div class="kpis" id="kpis"></div>

<div class="sec">实时排行榜 <small>社区实测分 · 每 15 分钟自动更新</small></div>
<div class="board" id="board"></div>

<div class="sec">社区反馈与入口 <small>全部可点击</small></div>
<div class="fb-grid" id="fb"></div>

<div class="sec">项目仓库与实测证据 <small id="projCnt">—</small></div>
<div class="grid" id="projects"></div>

<div class="two">
  <div class="listbox"><h3>🔌 MOD 生态（标注实测可用构建）</h3><ul id="mods"></ul></div>
  <div class="listbox"><h3>📰 社区头条（自动聚合）</h3><ul id="headlines"></ul></div>
</div>

<div class="sec">最新新闻 <small>点「汉化按钮」翻译标题 · 附原始报道链接</small></div>
<div class="news" id="news"></div>

<div class="sec">说明 <small>分享与更新</small></div>
<div class="listbox"><ul>
  <li><b>分享：</b>把本 HTML 文件发给别人，双击打开即可看到完整中文数据（无需服务器）。</li>
  <li><b>自动更新：</b>打开的浏览器联网时，每 15 分钟尝试从多个公共代理拉取最新数据，成功即刷新，失败保留当前数据。</li>
  <li><b>强制刷新数据文件：</b>在生成端运行 <code>python generate_tracker.py</code> 重新生成带最新快照的 HTML。</li>
</ul></div>

<div class="src">数据源：
  <a href="https://portwatch-vi.xyz/data/community.json" target="_blank">community.json（榜单）</a>
  <a href="https://portwatch-vi.xyz/data/tracker.json" target="_blank">tracker.json（项目/新闻）</a>
  <a href="https://portwatch-vi.xyz/data/mods.json" target="_blank">mods.json（MOD）</a>
  <a href="https://portwatch-vi.xyz/" target="_blank">PortWatch 官网</a>
</div>
<footer>信息聚合可视化 · 非官方数据 · 内容勿用于非法用途</footer>
</div>

<script>
/* ===== 内嵌数据快照（分享出去打开即看） ===== */
var SNAPSHOT = __SNAPSHOT__;
var DATA = JSON.parse(JSON.stringify(SNAPSHOT));

/* ===== 工具函数 ===== */
function esc(s){return String(s==null?'':s).replace(/[&<>"]/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]})}
function repoUrl(r){if(!r)return null;return r.indexOf('http')===0?r:'https://github.com/'+r}
function fnum(v,n){n=n==null?1:n;return (typeof v==='number')?v.toFixed(n):'—'}
function scoreColor(s){return s>=90?'linear-gradient(90deg,#ffb800,#ff4757)':s>=85?'linear-gradient(90deg,#00d4ff,#4a7bff)':'linear-gradient(90deg,#2ed573,#00d4ff)'}

/* ===== 翻译：本地词典 + MyMemory API ===== */
var DICT={
 'playable':'可玩','retired':'已归档','testing':'测试中','nuked':'已下架','watchlist':'观察中','tracked':'追踪中',
 'compatibility layer':'兼容层','emulator':'模拟器','static recompilation':'静态重编译','relinker + shader recompiler':'重链接器+着色器重编译',
 'high-level emulation':'高级模拟','first act':'第一幕','not playable':'尚不可玩','crashes':'崩溃','rarely crashes':'很少崩溃',
 'mod menu':'MOD菜单','launcher':'启动器','trainer':'修改器','script hooks':'脚本钩子','performance fix':'性能优化'
};
function localTrans(t){
  var s=t, keys=Object.keys(DICT);
  keys.sort(function(a,b){return b.length-a.length});
  keys.forEach(function(k){
    var re=new RegExp('\\b'+k.replace(/[.*+?^${}()|[\]\\]/g,'\\$&')+'\\b','gi');
    s=s.replace(re,DICT[k]);
  });
  return s;
}
var transCache={};
function cacheKey(t){return t.slice(0,120)}
/* 用 MyMemory 翻译数组，用 ||| 分隔一次请求 */
function apiTranslate(texts,cb){
  var uniq=[], seen={};
  texts.forEach(function(t){var k=cacheKey(t);if(t && !seen[k]){seen[k]=1;uniq.push(t)}});
  if(!uniq.length){cb();return}
  var need=uniq.filter(function(t){return transCache[cacheKey(t)]===undefined});
  if(!need.length){cb();return}
  var sep=' ||| ';
  var batch=need.slice(0,40); // 控制长度
  var q=batch.join(sep);
  var url='https://api.mymemory.translated.net/get?q='+encodeURIComponent(q)+'&langpair=en|zh-CN';
  fetch(url).then(function(r){return r.json()}).then(function(j){
    var out=(j.responseData&&j.responseData.translatedText)||'';
    var parts=out.split(sep);
    batch.forEach(function(t,i){transCache[cacheKey(t)]=parts[i]||localTrans(t)});
    cb();
  }).catch(function(){batch.forEach(function(t){transCache[cacheKey(t)]=localTrans(t)});cb()});
}

/* ===== 汉化状态 ===== */
var cnMode=false;
function displayText(t){
  if(!t)return '';
  if(!cnMode)return esc(t);
  var c=transCache[cacheKey(t)];
  return esc(c!==undefined?c:localTrans(t));
}
function applyTranslation(){
  // 重新渲染，翻译模式从 transCache 取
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
  var d=DATA.community, builds=d.builds||{}, rows=[];
  for(var k in builds){var b=builds[k],lab=b.lab||{},s=lab.score||0;if(s>0)rows.push({k:k,v:b,s:s})}
  rows.sort(function(a,b){return b.s-a.s});
  var h='<div class="thead"><span>#</span><span>项目 / 状态</span><span>进度</span><span>进度条</span><span>帧率</span><span style="text-align:right">链接</span></div>';
  rows.slice(0,12).forEach(function(r,i){
    var v=r.v,k=r.k,g=v.gta||{},repo=repoUrl(v.repo);
    var st=v.status, stTxt=({'testing':'测试中','retired':'已归档','nuked':'已下架'})[st]||(displayText(st||''));
    var stCls=st==='testing'?'st-test':'st-old';
    var links='';
    if(repo)links+='<a class="mini" href="'+esc(repo)+'" target="_blank" rel="noopener">GitHub↗</a>';
    links+='<a class="mini" href="https://portwatch-vi.xyz/#lab-'+esc(k)+'" target="_blank" rel="noopener">报告↗</a>';
    h+='<div class="rrow '+(i<3?'top':'')+'">'+
       '<div class="rk">'+(i+1)+'</div>'+
       '<div class="rname">'+esc(v.name||k)+' <span class="st '+stCls+'">'+stTxt+'</span>'+
       '<div class="rmeta">显存 '+fnum(g.vramGb)+'G · 内存 '+fnum(g.ramGb,0)+'G · '+(v.testers||0)+' 名测试者</div></div>'+
       '<div class="rpct">'+fnum(r.s)+'%</div>'+
       '<div class="rbar"><div class="bar"><i style="width:'+r.s+'%;background:'+scoreColor(r.s)+'"></i></div></div>'+
       '<div class="rfps">'+fnum(g.fps)+'<small>fps</small></div>'+
       '<div class="rlinks">'+links+'</div></div>';
  });
  h+='<div class="bfoot">进度 = 社区实测综合分（帧率28 + 画质28 + 内存14 + 启动阶段30）。100% = 中端 PC 上主机画质 30fps。分数每 2 天衰减一半权重，故持续小幅波动。</div>';
  document.getElementById('board').innerHTML=h;
}
function renderProjects(){
  var eff=DATA.tracker.efforts||[], order={tracked:0,watchlist:1};
  eff.sort(function(a,b){return (order[a.tier]||2)-(order[b.tier]||2)||((b.stats||{}).stars||0)-((a.stats||{}).stars||0)});
  var h='';
  eff.forEach(function(x){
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
  document.getElementById('projects').innerHTML=h;
  document.getElementById('projCnt').textContent=eff.length+' 个 · 源码/视频/DMCA 一键跳转';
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
  var p=DATA.pinned;
  if(p&&p.show){var el=document.getElementById('pin');el.style.display='block';el.innerHTML='<b>📌 '+esc(p.name)+' 置顶：</b> '+displayText(p.text)}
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
  renderKpis();renderBoard();renderProjects();renderMods();renderHeadlines();renderNews();renderPin();renderFb();
  var u=(DATA.community.updated||'');
  document.getElementById('stamp').textContent=u.slice(0,16).replace('T',' ')+' UTC';
  document.getElementById('stamp2').textContent=((DATA.community.totals||{}).testers||0).toLocaleString()+' 名测试者 · '+((DATA.community.totals||{}).reports||0).toLocaleString()+' 份报告';
}

/* ===== 每 15 分钟自动更新（多代理竞速，失败保留内嵌数据） ===== */
var PROXIES=[
  function(u){return 'https://api.allorigins.win/raw?url='+encodeURIComponent(u)},
  function(u){return 'https://api.codetabs.com/v1/proxy?quest='+encodeURIComponent(u)},
  function(u){return 'https://corsproxy.io/?url='+encodeURIComponent(u)},
  function(u){return u} // 万一站点加了 CORS
];
var FILES={community:'https://portwatch-vi.xyz/data/community.json',tracker:'https://portwatch-vi.xyz/data/tracker.json',mods:'https://portwatch-vi.xyz/data/mods.json',pinned:'https://portwatch-vi.xyz/data/pinned.json'};
function tryFetchJson(name,url){
  return new Promise(function(resolve,reject){
    // 1) 若通过本地/公网服务器打开，优先用同源 /api/ 接口（最可靠，无跨域问题）
    var chain=[];
    if(location.protocol==='http:'||location.protocol==='https:'){
      chain.push(function(){return location.origin+'/api/'+name});
    }
    // 2) 否则依次尝试公共 CORS 代理（分享出去 file:// 打开时的降级方案）
    PROXIES.forEach(function(p){chain.push(function(){return p(url)})});
    var i=0;
    function next(){
      if(i>=chain.length){reject(new Error('all sources failed'));return}
      var pu=chain[i++]();
      var timer=setTimeout(function(){reject(new Error('timeout'))},8000);
      fetch(pu,{cache:'no-store'}).then(function(r){return r.json()}).then(function(j){
        clearTimeout(timer);
        if(j&&(j.builds||j.efforts||j.mods||j.updated||j.show!=null))resolve(j);else next();
      }).catch(function(){clearTimeout(timer);next()});
    }
    next();
  });
}
function setDot(state,txt){
  var d=document.getElementById('dot');d.className='live-dot '+(state||'');
  document.getElementById('syncTxt').textContent=txt;
}
var updating=false;
function updateNow(manual){
  if(updating)return;updating=true;
  setDot('','更新中…');
  var keys=Object.keys(FILES), results={};
  var jobs=keys.map(function(k){return tryFetchJson(k,FILES[k]).then(function(j){results[k]=j}).catch(function(){})});
  Promise.all(jobs).then(function(){
    var got=0;
    keys.forEach(function(k){if(results[k]){DATA[k]=results[k];got++}});
    if(got>0){
      // 更新后重新翻译已有缓存
      renderAll();
      setDot('ok','已更新 '+got+'/'+keys.length+' 项 · '+new Date().toLocaleTimeString('zh-CN'));
      if(manual)alert('数据已更新（'+got+'/'+keys.length+' 项）');
    }else{
      setDot('err','联网更新失败，显示内嵌数据');
      if(manual)alert('更新失败（可能是网络或跨域限制），当前显示的是内嵌数据快照。');
    }
    updating=false;
  });
}

/* ===== 事件绑定 ===== */
var transLoading=false;
document.getElementById('btnTrans').addEventListener('click',function(){
  if(transLoading)return;
  var btn=this;
  if(!cnMode){
    // 打开汉化：先翻译，再切换
    transLoading=true;btn.textContent='🌐 翻译中…';
    var texts=collectEnglish();
    apiTranslate(texts,function(){
      cnMode=true;btn.classList.add('on');btn.textContent='🌐 恢复原文';
      applyTranslation();transLoading=false;
    });
  }else{
    cnMode=false;btn.classList.remove('on');btn.textContent='🌐 汉化按钮（翻译英文内容）';
    applyTranslation();
  }
});
document.getElementById('btnRefresh').addEventListener('click',function(){updateNow(true)});

/* ===== 初始化 ===== */
renderAll();
setDot('','每 15 分钟自动更新');
setInterval(function(){updateNow(false)},15*60*1000);
// 首次尝试更新（延迟 1.5 秒，避免阻塞首屏）
setTimeout(function(){updateNow(false)},1500);
</script>
</body></html>"""

def main():
    print("[1/2] 下载数据...")
    d = fetch_all()
    print("[2/2] 生成自包含中文看板...")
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
        "mods": {"mods": d["mods"].get("mods")},
        "pinned": d["pinned"],
    }
    payload = json.dumps(snap, ensure_ascii=False, separators=(",", ":"))
    html = TEMPLATE.replace("__SNAPSHOT__", payload)
    open(OUT, "w", encoding="utf-8").write(html)
    print(f"[OK] {OUT} ({len(html)} 字符)")

if __name__ == "__main__":
    main()
