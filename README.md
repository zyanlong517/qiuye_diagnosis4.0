# 秋拾·短片诊断 Skill V4.0｜环境说明

唯一交付为 `秋拾短片诊断.html`，含原片截图、看片地图、四个分析板块、可点击时间码、配乐搜索词；曲目可核验时提供五首试听参考，无法核验时说明限制。Skill 不处理原片音轨，不转写对白，不诊断音效或配乐质量。

## 生成环境

Python 3.10+。安装截图依赖：

```bash
python -m pip install -r requirements.txt
```

抽帧、验证和生成：

```bash
python3 scripts/prepare_video_review.py <用户视频路径> --output <证据目录>
python3 scripts/validate_editing_guide_plan.py <剪辑指导计划.json> --evidence-dir <证据目录>
python3 scripts/build_html_delivery.py <剪辑指导计划.json> --evidence-dir <证据目录> --output-dir <新交付目录>
```

五首曲目来自当时可访问的境内曲库页面并链接到试听/授权说明。不同工作台、登录账号和授权条件可能影响访问；不能核实的链接或授权不得编造，应给可复制搜索词并注明未能核验。生成后检查四个板块、曲库链接、时间点、截图和页面自包含。
