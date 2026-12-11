# 2dLive-fix_edges (`nb3-live2d-studio` Skill & Universal Rig Slicer)

一套端到端的 **零 SDK WebGL2 Live2D 角色制作技能 (`SKILL.md`)** 与 **配置驱动通用拆件工具 (`scripts/rig_slicer/`)**，内置 **`fix_edges`（Alpha 出血 + 半透明边缘取内部实心色）**，彻底消除 WebGL 双线性采样下的白边/薄荷绿边与图层错位问题。

---

## 目录结构

```text
.
├── SKILL.md                              # Agent 技能主入口（6 阶段完整生产流程与防坑规范）
├── references/
│   ├── nb3-part-decomposition.md         # 47 零件拆分规格与提示词规范
│   ├── rig-slicer-toolkit.md             # 通用拆件工具完整说明与算子文档
│   ├── webgl2-rig-physics-anime.md       # 零 SDK WebGL2 蒙皮、Stencil 遮罩与 Physics3 物理
│   ├── studio-ui-tracking-mobile.md      # 桌面/移动端 Studio UI 与本地 MediaPipe 面捕
│   └── packaging-qa-cloudflare.md        # Playwright 视觉验收、打包与 Cloudflare 静态部署
└── scripts/
    └── rig_slicer/
        ├── asuka_slicer.py               # 配置驱动 5 阶段通用拆件 CLI（输出 rig.json schema 2）
        ├── asuka_lib.py                  # 去底、消绿边、NCC/Mask 配准与 fix_edges 图像处理库
        └── config.example.json           # 完整的 rig_config.json 配置范本
```

---

## 完整制作流程（6 步）

1. **生成正面标准主图 (`master`)**
   - 直接画图阶段调用 **Krea Image**（`gpt-image-2.5-sunburst`，medium 1K，3:4 比例）或其他立绘模型，生成对称正面 A-pose 标准主图，存入 `<project>/raw_sheets/`。
2. **AI 图像编辑拆分基础层 + 口型/表情差分**
   - 基于 `master` 并行调用 **Nano Banana (`image-generator`)** 做像素锁定编辑：
     - 拆分基础层（后发、无头身体、空白脸底、前发、眼罩/眼镜等配饰）；
     - 生成 5 组 **AIUEO 原画口型差分**（`A/I/U/E/O`）；
     - 生成 7–8 组 **AI 原画表情差分**（开心、专注、害羞、惊喜、坏笑或角色专属表情）。
3. **运行配置驱动通用拆件工具 (`asuka_slicer.py`)**
   - 编写一份 `rig_config.json` 并执行：
     ```bash
     python scripts/rig_slicer/asuka_slicer.py path/to/rig_config.json --debug path/to/debug_dir
     ```
   - 工具自动完成：薄荷绿去底与消绿边 → `ncc` / `mask` 缩放平移配准 → 多边形/HSV/部件布尔裁切 → AIUEO 口型与全脸表情层提取 → **`fix_edges` Alpha 出血与边缘取色** → 输出 `parts/*.png`、`rig.json`（Schema 2）、`avatar.png` 与验收对比图 `verify_composite.png`。
4. **视觉验收与防坑检查**
   - 检查 `verify_composite.png`、`parts_contact.png` 与对齐叠加图：
     - 表情层 `face_base` 内缩 `4–5px` + 下巴平滑淡出（防双下巴）；暖色瞳孔加眼球保护区（防抠空）；去除表情层里重复的眼罩/眼镜（防 3D 视差重影）；
     - 耳后长鬓发放耳后层级（`body_inner < z < ear`）并向上延展发根（防转头断口）；
     - 袖子内侧留 `10–12px` 重叠区（防腋下白缝）；高光发卡与白色铭牌关闭 `holes`（防抠穿）。
5. **接入 WebGL2 工作室 + Playwright 视觉 QA**
   - 将生成的 `parts/`、`rig.json`、`avatar.png` 接入 WebGL2 Live2D Studio，构建并校验 **0 缺图**，用 Playwright 在桌面端（`1440×900`，含表情切换与转头特写）和移动端（`390×844`）截屏复查。
6. **打包与静态部署**
   - 产出纯静态零外部 CDN 依赖的 `dist/`，可直接部署到 Cloudflare Workers Static Assets 或任意静态托管平台。

---

## `fix_edges` 边缘去白边说明

`asuka_lib.py` 内置 `fix_edges(rgba, edge_color=True, trim=0, solid=230)`，`asuka_slicer.py` 导出每个部件时默认调用：

- **Alpha 出血 (`bleed_from_solid`)**：把所有完全透明 (`alpha = 0`) 像素的 RGB 扩散填充为最近实心像素的颜色，防止 WebGL 双线性采样混入底色/白边/黑边。
- **半透明边缘取内部色 (`edge_color=True`)**：将抗锯齿过渡像素的 RGB 替换为邻近实心像素颜色（保留原 alpha 透明度），消除薄荷绿与浅色残留。
- **远端碎点清理 (`fringe`)**：自动清理实心描边外围游离的半透明碎点（红晕、高光等柔边部件自动跳过），消除脖子/轮廓外侧灰线。
- **浅色光晕剔除与重抗锯齿 (`halo` + `aa`)**：按部件开启，专治薄荷绿底去底后衣服/手臂外轮廓的 1px 阶梯虚线。
- **精准垫底算子 (`growInto`)**：切掉手臂后只在身体紧贴手臂的接缝处向内补几像素垫底，既无缝隙也不在手臂外侧残留轮廓。
- **可选收边 (`trim`)**：可在 `rig_config.json` 全局或单个部件通过 `"edgeFix"` 调整，或设 `"edgeFix": false` 关闭。

---

## 快速安装为 Agent Skill

将本仓库内容放入你的全局技能目录即可生效，例如：

```text
~/.gemini/config/skills/nb3-live2d-studio/
```

Python 运行依赖：

```bash
pip install numpy opencv-python pillow
```
