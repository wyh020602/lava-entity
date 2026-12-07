# 架构

## 分层

```
┌──────────────────────────────────────────────────────────────────────┐
│ 接口层   cli.py        server.py (stdlib http + sqlite)   web/ (three)│
├──────────────────────────────────────────────────────────────────────┤
│ 编排层   pipeline.py   config.py (TOML)                               │
├──────────────────────────────────────────────────────────────────────┤
│ 领域层   detect.py  entities.py  params.py  scene.py  export.py       │
├──────────────────────────────────────────────────────────────────────┤
│ 几何层   features.py  surface.py  components.py                       │
├──────────────────────────────────────────────────────────────────────┤
│ 基础层   raster.py   plyio.py   palette.py   catalogue.py             │
└──────────────────────────────────────────────────────────────────────┘
```

依赖只有一个方向：上层可以调用下层，下层不知道上层存在。`raster.py` 不 import 任何同包模块，
`detect.py` 只依赖几何层和 `catalogue`，`export.py` 只依赖几何层与实体结果。

## 数据契约

整条流水线只有四种数据在流动，都是普通的 dataclass，方便单测直接构造：

| 类型 | 定义 | 关键字段 |
|---|---|---|
| `PointCloud` | `plyio.py` | `xyz`、`rgb`、`opacity`、`kind`（gaussian / points） |
| `PointSet` | `features.py` | 清洗后的 `xyz` + 9 个逐点标量（法向、坡度、曲率、粗糙度、邻域数） |
| `Surface` | `surface.py` | 0.1 m 栅格 + 20 余个地貌计量层（`dep4`、`bmp15`、`open_p` …） |
| `EntityResult` | `entities.py` | `entities[]`（属性字典）、`raster`（实体 id 栅格）、`topology[]`、`stats[]` |

`Detection`（`detect.py`）是中间产物：类别栅格 + 原始对象列表，用来调试规则命中情况。

## 一次运行的时序

```
load_cloud            读 PLY（memmap），归一化 3DGS / 普通点云
  └─ features.build   清洗（不透明度→壳层→漂浮点→主连通区）+ 邻域 PCA
       └─ surface.build  0.1 m DSM + 20 层形态学（开闭运算、Priority-Flood、Openness）
            └─ detect    6 组规则 → 类别栅格
                 └─ entities.build  编码、属性、拓扑、分类统计
                      └─ params.enrich  体积 / 宽深比 / 剖面形态
                           └─ export / scene   GIS 成果与查看器场景
```

每个阶段把中间结果落到 `results/<site>/work/`：

- `points.npz`：清洗后的点 + 标量场
- `surface.npz`：DSM 与全部地貌计量层

因此可以只改检测阈值重跑后段，不必重新做 PCA（这几分钟是最贵的）。

## 为什么不用 GDAL / Open3D / SciPy

目标机器（Windows + 校园网 + 无 GPU 工作站）装不上这些库，而数据处理必须能跑。
所以：

- 形态学：灰度膨胀/腐蚀用「倍增步长 + 八方向平移」，开闭运算在 NaN 感知的栅格上做；
- 连通域：按行 run + 并查集，避免逐像素 BFS；
- 洼地填充：`heapq` 实现 Priority-Flood；
- Openness、坡度、山体阴影：差分 + 卷积核手写；
- 多边形追踪：栅格缝隙（crack）有向边 + 环追踪 + RDP 简化，不依赖 shapely。

代价是代码量，收益是**零安装、零编译、任何 Python 3.10+ 都能跑**。

## 查看器

```
browser ── GET / ─────────▶ web/index.html  (ES module, importmap)
        ── GET /scene/* ──▶ results/<site>/scene/{scene.json, points.bin, hillshade.png}
        ── GET /api/* ────▶ server.py ──▶ lava_entities.sqlite
```

- `points.bin` 是单文件四个数组：`uint16` 位置（2 mm 量化）、`uint8` 颜色、`uint8` 类别、
  `uint16` 实体 id；偏移写在 `scene.json` 的 `offsets` 里。
- 拾取走 GPU：把实体 id 编码成颜色渲染到 1×1 的 render target，`readPixels` 一个像素。
- 前端无构建步骤：`three.module.js` 与 `OrbitControls.js` 直接 vendored 在仓库里，
  用 import map 解析裸模块名，双击 `index.html` 之外不需要 Node。

## 错误处理与可观测性

- 所有阶段通过 `Timer` 打印带时间戳的进度，`metrics.json` 汇总耗时、规模、配置快照、库版本。
- 配置键写错会在 `Config.load` 里直接报错（不接受静默忽略）。
- CLI 把 `ValueError` / `FileNotFoundError` 转成友好的错误信息与退出码 2。
- 单元测试不依赖真实数据：`Surface` 可以直接用零数组构造，`EntityResult` 可以用 24×24 的
  假栅格构造。
