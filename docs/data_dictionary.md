# 数据字典

## 1. 实体属性字段（`entities.csv` / GeoJSON `properties` / SQLite `entities` 表）

| 字段 | 中文 | 单位 | 说明 |
|---|---|---|---|
| `id` | 编号 | — | 运行内唯一，按「类别 → 面积降序」分配 |
| `code` | 实体编码 | — | `LT-<类别>-<序号>`，同一数据重跑稳定 |
| `cls` | 类别编码 | — | `E01`…`E09` |
| `name_cn` / `name_en` | 名称 | — | 中文 / 英文类别名 |
| `area_m2` | 投影面积 | m² | 0.1 m 栅格像元计数 |
| `perimeter_m` | 周长 | m | 4 邻域边界像元 × 格网尺寸 |
| `length_m` / `width_m` | 长轴 / 短轴 | m | 像元坐标二阶矩，`4·sqrt(λ)` |
| `elongation` | 延伸率 | — | `L / W` |
| `compactness` | 紧凑度 | — | `4πA / P²`，1 = 圆 |
| `orientation_deg` | 走向 | ° | 长轴方向，0–180 |
| `cx` / `cy` / `cz` | 质心 | m | ENU 坐标 |
| `minx`…`maxy` | 包围框 | m | 栅格外接框 |
| `bbox_w` / `bbox_h` | 框宽 / 框高 | m | |
| `depth_m` | 最大深度 | m | `dep8` 最大值（负向实体） |
| `height_m` | 隆起高度 | m | `bmp8` 最大值（正向实体） |
| `relief_m` | 平均相对起伏 | m | `z2 - z8` 均值 |
| `slope_deg` | 平均坡度 | ° | 2 格平滑面 |
| `slope_fine_deg` | 细尺度平均坡度 | ° | 1 格平滑面 |
| `roughness_m` | 平均粗糙度 | m | 残差局部 RMS |
| `convexity_1m` | 平均凸度 | 1/m | `-∇²z` |
| `n_points` | 点云数 | 个 | 落在此实体栅格内的点数 |
| `px_count` | 像元数 | 个 | |
| `valid_fraction` | 有效数据占比 | — | 实体范围内有 DSM 的像元比例 |
| `gap_fraction` | 空洞邻接比例 | — | 膨胀 3 格后与无数据区重叠比例 |
| `quality` | 数据质量等级 | — | A / B / C（见 method.md） |
| `volume_m3` | 体积 | m³ | 相对外环基准面的积分 |
| `width_depth_ratio` | 宽深比 | — | `W / depth` |
| `flat_fraction` | 平底占比 | — | 横剖面坡度 < 12° 的像元比例 |
| `form` | 剖面形态 | — | `U` / `V` / `U/V过渡` |

## 2. 拓扑关系（`relations` 表 / `topology` in `scene.json`）

| 字段 | 说明 |
|---|---|
| `src_id` / `src_code` | 主体 |
| `relation` | `adjacent` / `contains` / `cuts` |
| `relation_zh` | 相邻 / 包含 / 切割 |
| `dst_id` / `dst_code` | 客体 |

`contains` 的方向是「大实体包含小实体」，`cuts` 的方向是「裂隙切割其他实体」。

## 3. 场景二进制 `scene/points.bin`

单文件，四个块依次排列，块起点按 4 字节对齐；具体偏移以 `scene.json` 的 `offsets` 为准。

| 块 | dtype | 长度 | 含义 |
|---|---|---|---|
| `positions` | `<u2` | `n × 3` | `(xyz − origin) / quant`，`quant = 0.002 m` |
| `colors` | `u1` | `n × 3` | 原始 3DGS 颜色 |
| `class` | `u1` | `n` | 0 = E00，1–9 = E01–E09 |
| `entity` | `<u2` | `n` | 0 = 无实体，其余 = `entities.id` |

`scene.json` 关键字段：`n_points`、`quant`、`origin`、`bounds`、`offsets`、`classes[]`、
`entities[]`、`topology[]`、`stats[]`、`base_area_m2`、`grid`、`layers.hillshade`。

坐标还原：`x = origin[0] + pos[3i] · quant`，依此类推；查看器再把 ENU 的 `y` 映射到
three.js 的 `-z`，`z` 映射到 `y`（three.js 是 Y-up）。

## 4. SQLite 模型

```sql
meta(key, value)                       -- 运行元数据（JSON 值）
classes(cls, name_cn, name_en, color, evidence, params,
        n_entities, area_m2, area_share)
entities(id, code, cls, name_cn, name_en, area_m2, …, geometry_wkt)
relations(id, src_id, relation, relation_zh, dst_id, src_code, dst_code)
class_summary                          -- 视图：每类数量/面积/均坡度/均深度
```

`entities.geometry_wkt` 存 OGC WKT（`POLYGON` / `MULTIPOLYGON`），可直接灌进 PostGIS：
`SELECT ST_GeomFromText(geometry_wkt, 0) FROM entities;`

## 5. 栅格成果

| 文件 | 格式约定 |
|---|---|
| `dsm.asc` / `slope.asc` | ESRI ASCII Grid，北向行在前，`NODATA_value -9999`，`cellsize 0.1` |
| `hillshade.png` | 8 位灰度，方位角 315°、高度角 40°，`0.10 + 0.90·hs^0.75` |
| `hillshade.pgw` | 世界文件：`cs, 0, 0, -cs, xmin+cs/2, ymax-cs/2` |
| `classes.png` | 语义专题图，类色 × 山体阴影 |

## 6. 分类体系（`classes` 表 / `lava-entity classes`）

| 编码 | 中文 | 英文 | 最小面积 m² |
|---|---|---|---|
| E00 | 台地基底 | basalt pavement | — |
| E01 | 熔岩管 | lava tube | 2.0 |
| E02 | 裂隙 | fissure | 0.35 |
| E03 | 熔岩流锋面 | flow front | 1.5 |
| E04 | 崩塌物 | collapse debris | 2.0 |
| E05 | IMP 斑块 | irregular mare patch | 2.5 |
| E06 | 塌陷坑 | collapse pit | 1.0 |
| E07 | 岩层结构 | bedrock strata | 1.5 |
| E08 | 环形隆起 | ring ridge | 8.0 |
| E09 | 圆形鼓包 | lava tumulus | 0.4 |

## 7. 评价结果 `evaluation.json`（`lava-entity evaluate`）

| 字段 | 说明 |
|---|---|
| `surface_consistency.n` | 参与比对的点数 |
| `surface_consistency.bias_m` | 点高程减 DSM 面高的均值（m） |
| `surface_consistency.mad_m` | 残差中位绝对偏差（m） |
| `surface_consistency.rms_m` | 残差均方根（m） |
| `surface_consistency.p95_m` | 残差绝对值 95 分位（m） |
| `threshold_perturbation[]` | 每组扰动一行：`parameter`（单参数模式）、`scale`、`mean_iou`、`min_iou`、`iou_by_class`、`n_entities_by_class` |
| `summary` | 汇总：协议说明、参数个数、IoU 中位数/下界、最敏感参数（单参数模式）或区间（全局模式） |
| `notes` | 口径说明：无真值时 IoU 衡量的是「相对基线的稳定性」，不是分割精度 |

单参数模式写 `evaluation.json`，全局压力测试写 `evaluation_global.json`。
