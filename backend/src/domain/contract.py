"""Input contract for 运动地垫底纹分级."""
from pydantic import BaseModel, ConfigDict, Field


SLUG = 'yangyang-mat-lot-fuzzy'
TITLE = '运动地垫底纹分级'
METHOD = '模糊 C 均值'
TEAM = '弈田体育地材厂两条覆纹线的来料实验室'
WORKFLOW = '每班从底纹卷材上裁片并在三个档位量摩擦、凸纹深度和压回量。原先把三读数换算成一个等级，双纹过渡片易碰到切线，返样又不能看见两种相邻等级的隶属差。'
DOWNSTREAM = '向裁片复核台交接有序纹组、次选等级和两组隶属度，过渡片可两档对照复测。'
RESOURCE = 'mat-underside-coupons'
SAMPLE_FILE = 'mat-grip-crossline-Q8.csv'
MIN_ROWS = 35

# 复核台湿摩擦签收限界上下文：校差链、分档签收、晚到作废与复检。
SIGNOFF_WORKFLOW = (
    '复核台按已获批的分档签收裁片：同一裁片在两台仪器上量湿摩擦，读数之差叠加允差形成校差区间；'
    '有效比对构成以基准仪为根的图，只有连得到基准仪、各路径累计区间有公共交集且唯一指向原判档的裁片才交接。'
    '晚到的作废记录撤掉对应比对并重评，连不到基准仪、跨档或无解即停交；已签收单据保留原档，'
    '原档失去依据则补派复检且重试不重复派单，可凭签收单回读原判与复检状态。'
)
SIGNOFF_BASE_PATH = '/api/calibration'


PRIMARY_OUTPUT = 'texture_grade'


class Observation(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False, strict=True)
    id: str = Field(min_length=1, max_length=48, pattern=r"^[A-Za-z0-9._-]+$")
    dry_grip: float = Field(ge=0.05, le=2)
    wet_grip: float = Field(ge=0.02, le=1.6)
    relief_mm: float = Field(ge=0.03, le=5)
    recovery_pct: float = Field(ge=0, le=100)


class Parameters(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, strict=True)
    fuzziness: float = Field(2, ge=1.4, le=2.8)


def normalize(rows):
    identifiers = {row["id"] for row in rows}
    if len(identifiers) != len(rows):
        raise ValueError("Observation IDs must be unique within a batch.")
    return rows
