# lava-entity

[![ci](https://github.com/wyh020602/lava-entity/actions/workflows/ci.yml/badge.svg)](https://github.com/wyh020602/lava-entity/actions/workflows/ci.yml)
[![python](https://img.shields.io/badge/python-3.10%20%7C%203.12-3776ab)](pyproject.toml)
[![license](https://img.shields.io/badge/license-MIT-green)](LICENSE)

**从无人机 / LiDAR 点云到「可查询的地理实体」——一套可直接交付的语义化实景三维工具链。**

点云本身只是一堆坐标。地质、测绘、规划真正要用的是**对象**：这是一个塌陷坑还是一条裂隙？它有多深、体积多大？和旁边的熔岩管是什么关系？本仓库把研究代码整理成一条可复现的工程流水线：

```
PLY 点云 ─▶ 几何标量场 ─▶ DSM 地貌计量层 ─▶ 规则实体检测 ─▶ 实体编码/属性/拓扑
                                                              ├─▶ GeoJSON（QGIS 打开）
                                                              ├─▶ SQLite 属性库（SQL 查询 + REST API）
                                                              ├─▶ ESRI ASCII/PNG+PGW（GIS 图层）
                                                              └─▶ WebGL 交互查看器
```

> 以熔岩台地（月球火山地貌的地球类比场）为研究对象：63 × 62 m 测区、148.8 万个 3DGS 高斯、
> 9 类地貌单元、48 个语义实体。

---

## 目录

- [一分钟上手](#一分钟上手)
- [成果截图](#成果截图)
- [它解决什么问题](#它解决什么问题)
- [流水线](#流水线)
- [交付成果](#交付成果)
- [分类体系与判别规则](#分类体系与判别规则)
- [交互查看器](#交互查看器)
- [性能与精度](#性能与精度)
- [工程要点](#工程要点)
- [项目结构](#项目结构)
- [开发](#开发)
- [局限与后续](#局限与后续)

---

## 一分钟上手

```bash
# 1. 环境（Python >= 3.10，只依赖 numpy / pandas / openpyxl / pillow）
python -m pip install -e .

# 2. 跑一遍流水线（把 configs/site01.toml 里的 [input] path 指向你的点云）
lava-entity run -c configs/site01.toml

# 3. 打开交互查看器（自带 REST API）
lava-entity serve -r results/site01
```

浏览器会自动打开 <http://127.0.0.1:8765/>。终端里同时得到实体属性表、GeoJSON、SQLite 属性库和
图件——全部在 `results/site01/` 下。

**不想跑全量？** 仓库自带一份已计算好的演示成果，直接看：

```bash
lava-entity serve -r demo/site01
```

Windows 上也可以直接双击仓库根目录的 **`demo.cmd`**（只用标准库，装个 Python 就能演示，
不需要 numpy / pandas）。

**验证安装 / 快速冒烟（不需要真实数据）：**

```bash
python tools/smoke.py              # 合成一块 40x40 m 台地，20 秒跑完整个流程
python -m unittest discover -s tests
```

---

## 成果截图

| 三维语义视图 | 真彩色渲染 |
|---|---|
| ![overview](docs/images/viewer-3d.png) | ![rgb](docs/images/viewer-rgb.png) |

| 属性库 SQL 控制台 | 剖切查看内部形态 |
|---|---|
| ![sql](docs/images/viewer-sql.png) | ![clip](docs/images/viewer-clip.png) |

---

## 它解决什么问题

熔岩台地上有熔岩管、裂隙、塌陷坑、崩塌堆、熔岩流锋面、鼓包等地貌单元。传统成果是
**剖面图 + 等值线 + 统计表**：地貌单元没有被组织成对象，于是

- 想知道「研究区所有塌陷坑的平均宽深比」，只能逐个量取再手工统计；
- 想查「这个崩塌物属于哪个塌陷坑、那个坑又连着哪段熔岩管」，没有数据结构可以表达；
- 成果跨数据集、跨时期无法对齐，换个测区又要重来一遍。

本项目的做法是把连续点云转换成**有边界、有编码、有属性、有关系**的实体，并落成 GIS 能吃、
数据库能查、浏览器能看的标准交付物。分类体系与判别规则见
[方法文档](docs/method.md)，代码里每个阈值都能在 `[detect.*]` 配置段里看到和改掉。

---

## 流水线

```
                     ┌──────────────────────────────────────────────────────────┐
  point_cloud.ply ──▶ │ 1. 点云清洗       opacity / 壳层滤波 / 漂浮高斯剔除        │
                     │ 2. 几何标量场     r=0.22 m 邻域 PCA：法向 坡度 曲率 粗糙度  │
                     │ 3. DSM 地貌层     0.10 m 栅格 + 闭/开运算多尺度凹陷与隆起   │
                     │ 4. 实体检测       9 类 × 6 组几何判别规则（表 1）           │
                     │ 5. 实体装配       编码 LT-EXX-NNN / 属性 / 拓扑三元组       │
                     │ 6. 定量参数       体积 宽深比 剖面形态(U/V) 功率谱指数      │
                     └──────────────────────────────────────────────────────────┘
                                     │
        ┌────────────────────┬───────┴────────┬────────────────────┬───────────────┐
        ▼                    ▼                ▼                    ▼               ▼
   entities.geojson   lava_entities.sqlite  dsm.asc / *.png     points_classified   scene/
   (QGIS / PostGIS)   (SQL + REST API)      (+ .pgw 世界文件)    .ply (CloudCompare) (WebGL)
```

每个阶段都会把中间结果写进 `results/<site>/work/`（`points.npz` / `surface.npz`），
可以单独重跑后段，也可以拿去做别的分析。

---

## 交付成果

`lava-entity run` 在 `results/<site>/` 下产出：

| 文件 | 格式 | 用途 |
|---|---|---|
| `entities.geojson` | GeoJSON (`MultiPolygon` + 属性) | 拖进 QGIS / ArcGIS / kepler.gl 直接看；可入库 PostGIS |
| `lava_entities.sqlite` | SQLite（`entities` / `relations` / `classes` / `class_summary` 视图） | SQL 查询、REST API 后端、跨成果关联 |
| `entities.csv` | UTF-8-SIG CSV | Excel 直接打开（中文不乱码） |
| `attribute_table.xlsx` | 5 个工作表 | 实体属性 / 分类统计 / 拓扑关系 / 字段说明 / 判别阈值 |
| `dsm.asc`、`slope.asc` | ESRI ASCII Grid | QGIS 原生栅格，可继续做地形分析 |
| `hillshade.png` + `hillshade.pgw` | PNG + ESRI World File | 带地理参考的山体阴影底图 |
| `classes.png` | PNG | 语义分类专题图 |
| `points_classified.ply` | 二进制 PLY（逐点 `class_id` / `entity_id`） | CloudCompare 按标量场着色 |
| `scene/` | `scene.json` + `points.bin` | 交互查看器（2 mm 量化，4 字节/点级） |
| `metrics.json` | JSON | 运行指标：点数、面积、耗时、配置快照、版本 |

GeoJSON 的每个 feature 除了几何，还带 `neighbours`（拓扑邻居编码），因此在前端/数据库里都能
一条语句追溯实体关系。

---

## 分类体系与判别规则

9 类语义实体（`lava-entity classes` 可打印）：

| 编码 | 类别 | 几何判据（可配置） | 主要参数 |
|---|---|---|---|
| E01 | 熔岩管 | 封闭负向槽，长轴 ≥ 7 m，宽 1.2–6.5 m，深 ≥ 0.18 m | 管腔体积、宽深比、壁面倾角 |
| E02 | 裂隙 | 窄长负槽，短轴 ≤ 1.35 m，延伸率 ≥ 2.3 | 长/宽/深、走向 |
| E03 | 熔岩流锋面 | 坡度突变陡坎，长 ≥ 3 m，坎高 ≥ 0.20 m | 高差、锋面坡度、流单元厚度 |
| E04 | 崩塌物 | 粗糙度异常 + 坡度 15–44° + 坑槽 2.5 m 语境 | 堆积体积、休止角 |
| E05 | IMP 斑块 | 低粗糙、低坡度、高反照率斑块 | 面积、边界复杂度 |
| E06 | 塌陷坑 | 闭合坑状负形，口径 1.2–9 m，深 ≥ 0.15 m | 深度、口径、容积、宽深比 |
| E07 | 岩层结构 | 6 m 内 ≥ 3 条平行陡坎组成的阶地 | 层厚、产状 |
| E08 | 环形隆起 | 环状正形，环径 ≥ 6 m，中心/外缘比 < 0.35 | 环径、隆起高度 |
| E09 | 圆形鼓包 | 近圆孤立正形，短轴 ≥ 0.7 m，延伸率 ≤ 2.2 | 底径、高径比 |

阈值全部在 `configs/site01.toml` 的 `[detect.depression]`、`[detect.scarp]` 等段里，
改完重跑即可；`attribute_table.xlsx` 的「判别阈值」工作表会记录本次运行用的完整参数快照。

---

## 交互查看器

`lava-entity serve` 起一个**零第三方依赖**的本地服务（`http.server` + `sqlite3`），前端是
three.js（已 vendored，无 CDN、无构建步骤）：

- **三维点云**：75.2 万点实时渲染，语义色 / 真彩 / 高程 / 单实体着色
- **图层开关**：按类别显隐，点大小与透明度可调
- **实体拾取**：GPU 拾取（1×1 离屏渲染 + 实体 ID 编码），鼠标悬停即出提示，点击弹出属性卡
- **属性面板**：面积、深度、体积、宽深比、剖面形态、数据质量等级
- **拓扑关系**：`相邻 / 包含 / 切割` 关系标签，点一下跳到关联实体并把镜头推过去
- **实体列表**：搜索、排序、按面积/深度筛选
- **剖切**：东西 / 南北 / 水平剖切面，看熔岩管腔与坑体内部
- **正射小地图**：山体阴影 + 实体包围框 + 相机位置，点击可跳转
- **SQL 控制台**：内置 5 条常用查询，直接查属性库；等价于 `lava-entity query`
- **截图**：一键导出当前视图 PNG

### REST API

| 端点 | 说明 |
|---|---|
| `GET /api/summary` | 实体数、面积、关系数、最大实体 |
| `GET /api/classes` | 分类统计视图 |
| `GET /api/entities?cls=E06&min_area=1&order=area_m2 DESC` | 条件查询（参数化 SQL） |
| `GET /api/entities/{id}` | 单实体全部属性 + 关系 |
| `GET /api/sql?q=SELECT …` | 只读 SQL（拒绝 DML/DDL） |
| `GET /api/geojson` | 导出 GeoJSON |

### 命令行

```bash
lava-entity run -c configs/site01.toml          # 全流程
lava-entity serve -r results/site01 --port 8765 # 查看器 + API
lava-entity query -r results/site01 --cls E06 --min-depth 0.2
lava-entity query -r results/site01 --sql "SELECT cls, COUNT(*) n FROM entities GROUP BY cls"
lava-entity info -r results/site01              # 运行摘要
lava-entity evaluate -r results/site01          # 阈值敏感性 + 点云-DSM 一致性
lava-entity classes                             # 分类体系
lava-entity ply-info data/site01/cloud.ply      # 点云体检
```

---

## 性能与精度

| 项 | 值 |
|---|---|
| 输入 | 1,487,663 个 3DGS 高斯，351 MB PLY |
| 清洗后 | 756,615 点，0.22 m 邻域均值 284 点/m² |
| 有效区 | 1,798.9 m²，划分 48 个实体（覆盖 150.4 m²，占 8.4%） |
| 运行环境 | Windows 11 / Python 3.12 / 纯 numpy（无 open3d、无 GDAL、无 scipy） |
| 端到端耗时 | **99.9 s**（消费级笔记本，单进程） |
| 查看器 | 75.2 万点，单文件 9.0 MB，GPU 拾取 |

### 可复现的精度检查

```bash
lava-entity evaluate -r results/site01                 # 单参数敏感性（默认）
lava-entity evaluate -r results/site01 --mode global   # 全参数同时扰动（压力测试）
```

输出 `evaluation.json` / `evaluation_global.json`，两块指标都能一键复算：

**点云 ↔ DSM 一致性**（模型自洽，756,615 点）：
bias **+3.2 mm**，MAD 18.5 mm，RMS 62.9 mm，P95 108 mm。

**阈值敏感性**（±15%，逐类 IoU 相对基线）：

| 协议 | 结果 | 含义 |
|---|---|---|
| 单参数（6 个关键判据逐个扰动） | 中位数 **1.000**，最差 **0.843**（E09 紧凑度） | 结果对单个阈值不敏感 |
| 全参数同时扰动（24 个浮点阈值同向） | 0.31–0.34 | 最坏情况压力测试，不作为精度结论 |

> 这是**无真值**的稳定性检查：IoU 衡量的是「相对基线跑了多远」，不是分割精度。与人工解译
> 真值比对的 IoU 需要逐实体标注，不在本命令范围内——这正是后续接监督学习的动机。

> 本次开源的是**几何规则**方法：可解释、可复现、无需训练数据，但弱纹理区
> （如 E07 岩层结构）会漏检。

---

## 工程要点

选型上有几个刻意的决定，都是工程约束推出来的：

1. **零重依赖**：只用 numpy + Pillow + pandas。形态学（膨胀/腐蚀/开闭运算）、连通域标记、
   Priority-Flood 洼地填充、Openness、区域增长全部自己实现——因为目标机器上装不上
   GDAL/Open3D，而「能跑」比「用了什么库」更重要。
2. **内存映射读 PLY**：351 MB 的高斯点云不整体读入内存，`read_ply` 用 `np.memmap` 解析
   任意 PLY（ASCII / 二进制 / 大小端 / 各标量类型），只复制真正需要的列。
3. **单次遍历的连通域**：按行 run + 并查集，避免逐像素 BFS 的 Python 开销。
4. **bbox 裁剪的连通域统计**：`comp_table` 只在每个标签的外接框内做滚动窗口运算，
   结果等价但复杂度从 O(标签数 × 全图) 降到 O(标签面积)。
5. **成对栅格化 + 量化**：查看器把坐标量化成 2 mm 的 `uint16`，位置/颜色/类别/实体四个
   数组拼成单个 `points.bin`，75.2 万点只有 9.0 MB，加载一次即可。
6. **GPU 拾取**：不去 CPU 遍历 75 万点做 raycast，而是把实体 ID 编码进颜色渲染到 1×1
   离屏目标，读一个像素就完成拾取。
7. **属性即数据库**：SQLite 同时充当「属性库 + API 后端」，`relations` 表存三元组，
   `class_summary` 视图给统计，避免 CSV/Excel 之外再写一份查询逻辑。

---

## 项目结构

```
lava-entity/
├── src/lavaentity/
│   ├── plyio.py          PLY 读写（memmap、3DGS/普通点云归一化）
│   ├── raster.py         栅格 / 形态学 / 连通域 / 洼地填充（numpy only）
│   ├── components.py     连通域几何量、多边形追踪（栅格边界 → GeoJSON 环）
│   ├── features.py       点云清洗 + 邻域 PCA 标量场
│   ├── surface.py        DSM 与 20+ 个地貌计量层
│   ├── detect.py         6 组判别规则（阈值可配置）
│   ├── entities.py       实体编码、属性表、拓扑三元组、分类统计
│   ├── params.py         体积 / 宽深比 / 剖面形态 / 功率谱
│   ├── export.py         GeoJSON / SQLite / CSV / XLSX / ASC / PGW / PLY
│   ├── scene.py          查看器二进制场景导出
│   ├── server.py         本地服务 + REST API（stdlib）
│   ├── pipeline.py       流程编排与指标汇总
│   ├── cli.py            命令行
│   └── web/              three.js 查看器（无构建步骤）
├── configs/              站点配置（TOML，阈值即配置）
├── demo/site01/          预计算演示成果（14 MB，可直接 serve）
├── demo.cmd              Windows 双击启动查看器（零依赖）
├── tests/                35 个单元测试（unittest，无外部数据）
├── tools/                smoke 合成数据、无头截图脚本、demo 打包
├── docs/                 架构、方法、字段字典、面经、截图
└── .github/workflows/    CI（单测 + 冒烟 + lint）
```

---

## 开发

```bash
python -m pip install -e ".[dev]"
python -m unittest discover -s tests     # 35 tests, < 1 s
python tools/smoke.py                    # 端到端冒烟（合成数据）
ruff check src tests                     # 代码风格
```

CI（GitHub Actions）在 Python 3.10 / 3.12 上跑单测 + 冒烟 + 构建检查。

### 发布到 GitHub

```bash
cd lava-entity
git init && git add . && git commit -m "lava-entity: point cloud to geo-entities"
git branch -M main
git remote add origin https://github.com/<user>/lava-entity.git
git push -u origin main
```

仓库里已提交的 `demo/site01` 只有 14 MB（不含 `work/` 中间结果与 20 MB 语义点云），
可以直接推；`configs/site01.local.toml`、`results/`、`build/` 已在 `.gitignore` 里。

---

## 局限与后续

- **规则方法的边界**：E07（岩层结构）需要多组平行结构面，2.5D 点云上本来就难辨识；
  弱纹理区域会漏检。路线图上是用现在这套规则产出伪标签，再训练点云分割网络。
- **单期次假设**：现有规则把台地当作单期溢流面，多期次叠加地区需要先做流单元划分。
- **2.5D 限制**：熔岩管腔的悬垂部分需要真三维分割（邻域法向 + 区域增长），当前用
  凹陷深度近似。
- **坐标参考**：示例数据是局部 ENU 米制坐标，GeoJSON 里标注为 `local-enu`；接入真实
  测绘成果时在配置里给出原点经纬度即可转 UTM。

---

## 许可

MIT。研究数据（无人机点云）版权归采集方所有，仓库内只放降采样演示成果。
查看器使用的 three.js 许可见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
