# GTA6 移植项目 · 中文实时看板

自动追踪 [PortWatch VI](https://portwatch-vi.xyz/) 社区实测数据，全中文展示。

## 访问

部署后通过 GitHub Pages 网址访问，任何人可看。

## 自动更新

`.github/workflows/update.yml` 每 15 分钟自动：
1. 拉取 PortWatch 最新数据（community/tracker/mods/pinned）
2. 重新生成 `index.html`
3. 自动提交并发布

## 本地使用

```bash
pip install  # 无需依赖，仅标准库
python generate_tracker.py
```

生成的 `gta6-port-tracker.html` 可直接双击用浏览器打开（文件已内嵌全部数据）。

## 功能

- 📊 实时排行榜（vodka、LarpCity 等构建的进度/帧率/测试者数）
- 📦 45 个项目仓库，一键跳转源码
- 📹 实测证据视频、⚖️ DMCA 记录链接
- 🔌 MOD 生态（标注实测可用构建）
- 🌐 汉化按钮：把英文新闻标题/描述翻译成中文
- 🔄 每 15 分钟自动更新

## 数据来源

全部数据来自 [PortWatch VI](https://portwatch-vi.xyz/)，非官方项目，仅供信息聚合。
