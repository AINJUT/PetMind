"""Visible facial action anchors shared by both inference adapters; not a diagnosis."""
RUBRIC_VERSION = "fgs-visible-anchors-v1"
MARKER_VERSION = "facial-signs-v1"


def compute_facial_marker(scores, *, usable=True):
    visible = [score for score in scores if score is not None]
    if not usable or len(visible) < 4:
        return "information_insufficient", "信息不足，无法汇总"
    if 2 in visible:
        return "marked_signs", "存在较明显相关表现"
    if 1 in visible:
        return "some_signs", "存在部分相关表现"
    return "no_visible_signs", "可见项目未见明显相关表现"


VISIBLE_RUBRIC = """逐项使用以下可见形态锚点，先写独立证据再评分，不能把一个部位的表现复制为其他项目的分数：
耳朵：0=朝前且自然；1=略向两侧分开；2=明显向外旋转、耳尖分离。观察两耳朝向，不能只凭耳朵大小或拍摄角度。
眼眶：0=自然睁开；1=部分收窄；2=明显眯紧。只评价眼睑收紧，不能用瞳孔大小代替；闭眼本身不证明疼痛，也不证明睡眠。
口鼻：0=放松、圆润；1=轻度紧张；2=明显变平、拉长或紧绷。依据实际轮廓，不能把鼻头颜色、虎斑纹路、短鼻外形当作紧张。
胡须：0=松弛弯曲；1=较直或部分改变；2=明显变直并向前突出。画面中横向铺开的胡须不等于前伸；模糊、暗毛背景、胡须被裁切或方向无法判断时为null。
头部：0=高于肩线；1=接近肩线；2=低于肩线或下倾。必须在完整照片看见头颈与肩线；只看到猫脸、相机俯拍或贴近下巴，不能补推肩线或给2分。
看不清、被遮挡或缺少参照时使用null，不用1分代替不可观察。眼眶及耳朵应同时核对左右侧；明显单侧异常要写出不对称，不能推断对侧相同。
进食、舔毛或发声等动作正在改变面部时，说明应等待自然静止后重拍；不将这些动作直接解释为疼痛。若无法评价对应项目则null。
睡眠、清醒不确定时按既定规则暂不评分；不要仅凭眯眼将awake_state设为asleep或uncertain，应结合其他可见姿态，确无依据时再保留不确定。
不要按整张图片的“痛苦印象”倒推五项分数；不要为迎合用户提供的预期分数而修改。单图无法区分全部非疼痛因素，需保留局限。"""
