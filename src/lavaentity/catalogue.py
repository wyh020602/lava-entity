"""The lava-plateau entity catalogue (paper table 1).

Every class carries the geometric evidence used to detect it, so the code and
the classification table in the thesis stay in sync: ``evidence`` is rendered
verbatim into the docs and the HTML report.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class EntityClass:
    idx: int
    code: str
    name_cn: str
    name_en: str
    color: str
    min_area: float
    evidence: str
    params: str


CLASSES: tuple[EntityClass, ...] = (
    EntityClass(0, "E00", "台地基底", "basalt pavement", "#9aa1a9", 0.0,
                "未被任何实体覆盖的平坦壳面（默认类）", "面积、坡度、粗糙度"),
    EntityClass(1, "E01", "熔岩管", "lava tube", "#5c3399", 2.0,
                "封闭负向槽体，长轴 >= 7 m，宽 1.2~6.5 m，深 >= 0.18 m", "管腔体积、宽深比、壁面倾角"),
    EntityClass(2, "E02", "裂隙", "fissure", "#de1f1f", 0.35,
                "窄而长的负向槽，短轴 <= 1.35 m，延伸率 >= 2.3", "长度、宽度、深度、走向"),
    EntityClass(3, "E03", "熔岩流锋面", "flow front", "#ff8c0d", 1.5,
                "坡度突变的陡坎条带，长 >= 3 m，坎高 >= 0.20 m", "陡坎高差、锋面坡度、流单元厚度"),
    EntityClass(4, "E04", "崩塌物", "collapse debris", "#8c5c29", 2.0,
                "粗糙度异常高、坡度 15~44°、位于坑槽 2.5 m 语境内的碎屑堆积", "堆积体积、休止角、块度"),
    EntityClass(5, "E05", "IMP 斑块", "irregular mare patch", "#1f9e6b", 2.5,
                "平滑低粗糙、低坡度、高反照率的不规则斑块", "面积、边界复杂度、粗糙度"),
    EntityClass(6, "E06", "塌陷坑", "collapse pit", "#1a6bff", 1.0,
                "闭合坑状负形，口径 1.2~9 m，深 >= 0.15 m，紧凑度 >= 0.20", "最大深度、口径、容积、宽深比"),
    EntityClass(7, "E07", "岩层结构", "bedrock strata", "#40ccf2", 1.5,
                "5 m 内 >= 3 条平行陡坎组成的阶地组", "层厚、产状、结构面间距"),
    EntityClass(8, "E08", "环形隆起", "ring ridge", "#f2d926", 8.0,
                "环形正形，环径 >= 6 m，中心/外缘隆起比 < 0.35", "环径、隆起高度、环宽"),
    EntityClass(9, "E09", "圆形鼓包", "lava tumulus", "#fa59b8", 0.4,
                "近圆形孤立正形，短轴 >= 0.7 m，延伸率 <= 2.2", "底径、高度、高径比"),
)

BY_CODE = {c.code: c for c in CLASSES}
BY_IDX = {c.idx: c for c in CLASSES}
NAMES = [c.code for c in CLASSES]


def class_of(code_or_idx) -> EntityClass:
    if isinstance(code_or_idx, str):
        return BY_CODE[code_or_idx]
    return BY_IDX[int(code_or_idx)]
