# AI猫咪疼痛 / 健康观察助手 PRD

> **产品代号**：CatPain AI / 猫咪健康观察助手  
> **文档版本**：V1.0  
> **产品阶段**：MVP  
> **目标周期**：12周  
> **团队规模**：6人  
> **第一阶段对象**：猫  
> **第一阶段核心能力**：基于猫脸照片辅助识别急性疼痛风险  
> **核心原则**：猫优先、疼痛优先、照片优先、可解释、允许拒识、长期趋势优先

---

## 1. 产品背景

猫具有较强的隐藏疼痛本能，普通宠物主人往往难以及时发现猫咪的疼痛和身体异常。

Feline Grimace Scale（FGS，猫面部表情疼痛量表）通过观察以下五个动作单元辅助评估猫咪急性疼痛：

1. 耳朵位置（Ear Position）
2. 眼眶收缩（Orbital Tightening）
3. 口鼻紧张（Muzzle Tension）
4. 胡须变化（Whisker Change）
5. 头部位置（Head Position）

已有研究验证了如下技术路线的可行性：

```text
猫脸图像
  ↓
猫脸检测
  ↓
面部关键点 Landmark
  ↓
FGS动作单元识别
  ↓
疼痛风险评估
```

因此第一版产品不定位为“宠物情绪翻译器”，而定位为：

> **利用AI帮助猫主人发现猫咪可能隐藏的疼痛和异常状态，并形成长期健康观察记录。**

---

## 2. 产品定位

### 2.1 一句话定位

> **拍一张猫脸，让AI帮助主人发现猫咪可能隐藏的疼痛迹象。**

### 2.2 长期定位

> **猫咪个人AI健康观察助手。**

### 2.3 产品边界

产品不替代兽医，也不承担疾病诊断功能。

产品不回答：

> “你的猫得了什么病？”

而回答：

> “这只猫今天是否表现出了值得关注的异常？”

长期演进路径：

```text
一次疼痛识别
    ↓
连续健康观察
    ↓
建立个体健康基线
    ↓
识别异常变化
    ↓
辅助主人判断是否需要进一步就医
```

---

## 3. 核心产品原则

### 3.1 Pain First

第一版只重点解决：

- 猫咪急性疼痛风险识别
- FGS五项动作单元分析
- 单次风险评估
- 长期趋势记录

第一版暂不解决：

- 开心
- 难过
- 孤独
- 嫉妒
- 想主人
- 爱主人
- 其他无法稳定获得 Ground Truth 的复杂情绪

---

### 3.2 Explainable AI

禁止只输出：

> 疼痛概率：83%

必须同时输出可解释结果，例如：

| FGS项目 | AI评分 |
|---|---:|
| 耳朵 | 1 |
| 眼睛 | 2 |
| 口鼻 | 1 |
| 胡须 | 0 |
| 头部 | 1 |

并进一步生成自然语言解释：

> 当前照片中眼睛收紧较明显，耳朵和口鼻区域存在轻度异常。

---

### 3.3 允许AI说“不知道”

以下情况禁止强行输出疼痛结论：

- 图片模糊
- 光线不足
- 猫背对镜头
- 五官遮挡
- 耳朵不可见
- 双眼不可见
- Landmark置信度过低
- 模型置信度过低
- 输入明显超出模型训练分布

输出：

> 当前照片不足以进行可靠判断，请重新拍摄。

---

### 3.4 辅助判断，不做医疗诊断

禁止出现：

> 你的猫患有XX疾病。

允许出现：

> 当前观察到较明显的疼痛相关面部特征。如状态持续，或同时出现食欲下降、活动减少、排泄异常等情况，建议咨询兽医。

---

### 3.5 长期趋势优于单次判断

长期核心价值不是：

> Pain Score = 0.63

而是：

> “这只猫过去30天通常处于较低风险水平，今天明显偏离个人正常状态。”

---

## 4. MVP目标

### 4.1 12周目标

完成一个可以供真实测试用户使用的猫咪疼痛识别MVP，形成完整闭环：

```text
注册 / 登录
    ↓
创建猫咪档案
    ↓
拍照 / 上传
    ↓
图片质量检测
    ↓
猫脸检测
    ↓
Facial Landmark
    ↓
FGS五项评分
    ↓
疼痛风险
    ↓
结果解释
    ↓
保存记录
    ↓
查看历史趋势
    ↓
用户反馈
```

---

## 5. 第一版非目标

V1.0明确不做：

- 狗识别
- 猫叫声分析
- 宠物智能项圈
- 步态识别
- 实时视频识别
- 疾病诊断
- 在线问诊
- 宠物医院SaaS
- 宠物社区
- 商城
- 宠物保险
- 泛化宠物情绪翻译
- AI陪聊

以上均进入后续版本。

---

## 6. 目标用户

### 6.1 普通养猫用户

典型需求：

> “我的猫今天和平时不太一样，它是不是哪里不舒服？”

主要痛点：

- 缺少专业知识
- 不知道何时应该就医
- 难以识别猫咪的轻度疼痛
- 不知道如何系统记录长期变化

---

### 6.2 多猫家庭

痛点：

- 难以持续观察每只猫
- 容易忽略单只猫的渐进变化

产品价值：

```text
Cat A → 正常基线
Cat B → 正常基线
Cat C → 正常基线
          ↓
发现偏离
```

---

### 6.3 慢性病 / 术后猫主人

适用场景：

- 术后恢复
- 老年猫
- 慢性疼痛
- 长期疾病管理

核心价值：

> 连续记录与趋势变化，而非单次判断。

---

## 7. 核心场景

### 场景1：主人怀疑猫咪不舒服

```text
打开APP
  ↓
拍摄猫脸
  ↓
AI分析
  ↓
输出疼痛风险
  ↓
解释异常区域
```

示例输出：

> 当前检测到较明显疼痛相关面部表现。  
> 眼睛收紧较明显，耳朵位置存在变化，口鼻区域有轻度紧张。

---

### 场景2：日常健康观察

连续记录：

```text
7月1日   8%
7月2日  11%
7月3日   9%
7月4日  13%
7月5日  47%
```

系统提示：

> 今天的状态明显偏离“小橘”近期个人基线。

---

## 8. 用户完整流程

```text
启动APP
  ↓
登录 / 游客体验
  ↓
创建猫咪档案
  ↓
选择“开始观察”
  ↓
拍摄猫脸
  ↓
图片质量检测
  ↓
┌────────────────┐
│ 质量不合格？   │
└──────┬─────────┘
       │
   是  │  否
   ↓   │   ↓
重新拍摄   AI分析
              ↓
         FGS五项评分
              ↓
          Pain Risk
              ↓
          结果解释
              ↓
           保存记录
              ↓
           历史趋势
              ↓
          用户反馈
```

---

## 9. 产品信息架构

第一版控制为五个一级模块：

```text
首页
│
├── 开始观察
├── 猫咪档案
├── 历史记录
├── 健康趋势
└── 我的
```

---

## 10. 功能优先级

### 10.1 P0：MVP必须完成

| 模块 | 功能 |
|---|---|
| 用户 | 登录 / 游客模式 |
| 猫咪 | 创建猫咪档案 |
| 拍摄 | 拍照 / 上传 |
| AI | 猫脸检测 |
| AI | 图片质量检测 |
| AI | Landmark检测 |
| AI | FGS五项输出 |
| AI | 疼痛风险输出 |
| AI | Confidence输出 |
| AI | 无法判断机制 |
| 产品 | 结果解释 |
| 产品 | 历史记录 |
| 数据 | 用户反馈 |
| 系统 | 模型版本记录 |
| 隐私 | 删除数据 |

---

### 10.2 P1：MVP稳定后

- 多猫管理
- 趋势分析
- 个体Baseline
- 5秒短视频
- 主动健康观察提醒
- 品种差异适配
- 数据标注后台
- 专家复核后台

---

### 10.3 P2：后续能力

- 视频时序模型
- 行为识别
- 步态识别
- 饮食记录
- 饮水记录
- 排便记录
- 睡眠分析
- 声音分析
- 智能项圈接入
- 多模态宠物健康模型

---

## 11. 首页需求

首页主要回答：

> 今天是否需要观察猫咪状态？

### 页面内容

- 当前猫咪头像
- 猫咪名称
- 今日是否已观察
- 今日风险状态
- 最近一次观察时间
- “开始观察”主按钮
- 近7日趋势缩略图

未观察：

> 今天还没有进行健康观察。

已观察：

> 今日疼痛风险：低  
> 最近分析时间：08:35

---

## 12. 猫咪档案

### 12.1 字段

| 字段 | 必填 |
|---|---|
| 名称 | 是 |
| 性别 | 是 |
| 年龄 / 出生日期 | 是 |
| 品种 | 建议 |
| 毛色 | 建议 |
| 长毛 / 短毛 | 建议 |
| 是否绝育 | 否 |
| 体重 | 否 |
| 慢性疾病 | 否 |
| 近期手术 | 否 |

### 12.2 核心主键

每只猫必须拥有：

```text
cat_id
```

所有：

- 训练数据
- 测试数据
- 历史记录
- 趋势分析
- 个体Baseline

均围绕 `cat_id` 管理。

---

## 13. 拍摄页面

页面应显示猫脸轮廓引导框。

### 实时提示

- 是否检测到猫
- 是否正脸
- 双眼是否可见
- 双耳是否可见
- 口鼻是否可见
- 图片是否清晰
- 光照是否合理

满足条件后：

> 可以拍摄

支持：

- 手动拍照
- 后续可考虑自动抓拍

---

## 14. 图片质量检测 Quality Gate

疼痛模型前必须经过质量门控。

### 14.1 检测维度

```text
Face Present
Face Angle
Blur
Brightness
Occlusion
Eyes Visible
Ears Visible
Muzzle Visible
```

### 14.2 Quality Score

范围：

```text
0 – 100
```

建议策略：

| 分数 | 行为 |
|---:|---|
| ≥80 | 直接分析 |
| 60–79 | 允许分析，同时提示可信度可能下降 |
| <60 | 拒绝分析，要求重新拍摄 |

---

## 15. AI技术架构

```text
Image
  ↓
Cat Detection
  ↓
Cat Face Detection
  ↓
Quality Gate
  ↓
Face Alignment
  ↓
48 Facial Landmarks
  ↓
ROI Extraction
  ↓
┌────────────────────┐
│ CNN Visual Branch  │
│ Landmark Branch    │
└──────────┬─────────┘
           ↓
      Feature Fusion
           ↓
   5 FGS Action Units
           ↓
    FGS Pain Prediction
           ↓
 Confidence Calibration
           ↓
       Pain Risk
```

---

## 16. Landmark方案

V1建议采用：

> **48点 Facial Landmark**

主要覆盖：

- 双耳
- 双眼
- 鼻部
- 口鼻
- 面部轮廓

用途：

- 标准化猫脸
- 提取FGS ROI
- 建立几何特征
- 提升可解释性
- 帮助质量检测

第一阶段可使用 CatFLW 等公开数据进行PoC和预训练。

---

## 17. FGS识别模块

分别预测：

### 17.1 Ear Position

```text
0 / 1 / 2
```

### 17.2 Orbital Tightening

```text
0 / 1 / 2
```

### 17.3 Muzzle Tension

```text
0 / 1 / 2
```

### 17.4 Whisker Change

```text
0 / 1 / 2
```

### 17.5 Head Position

```text
0 / 1 / 2
```

---

## 18. 最终结果页

禁止只显示：

> 疼痛概率：76%

推荐结构：

### 当前疼痛风险

> **中等**

### AI可信度

> **86%**

### 五项FGS解释

| 部位 | 状态 |
|---|---|
| 眼睛 | 明显异常 |
| 耳朵 | 轻度异常 |
| 口鼻 | 轻度异常 |
| 胡须 | 未发现明显异常 |
| 头部 | 轻度异常 |

### 自然语言解释

> 与典型低疼痛状态相比，本次照片中眼睛收紧程度较明显。

---

## 19. 风险分层

建议产品层使用四状态：

### Low

> 未发现明显疼痛相关迹象。

### Medium

> 检测到部分疼痛相关面部表现，建议继续观察。

### High

> 检测到较明显疼痛相关表现。

### Unable to Determine

> 当前照片不足以进行可靠分析。

注意：

> 风险阈值必须基于真实验证集和校准结果确定，PRD不硬编码医学阈值。

---

## 20. 无法判断机制

触发条件：

- 图片质量低
- Landmark置信度低
- 模型置信度低
- 五官严重遮挡
- 输入超出模型分布
- 非猫输入
- 猫脸姿态异常

用户提示：

> 当前照片不足以进行可靠分析。请重新拍摄清晰、正面、光线充足的猫脸照片。

---

## 21. 历史记录

每次分析至少保存：

```text
analysis_id
cat_id
timestamp
image_url
quality_score

ear_score
orbital_score
muzzle_score
whisker_score
head_score

pain_score
risk_level
confidence

model_version
dataset_version
user_feedback
```

---

## 22. 健康趋势

时间范围：

- 7日
- 30日
- 90日

展示：

```text
Pain Risk
│
│          ●
│       ●
│   ●
│●
└────────────── 时间
```

长期目标：

> 从“绝对风险判断”转向“个体变化判断”。

---

## 23. 个体Baseline

P1阶段建立每只猫自己的正常状态基线。

### 建议条件

至少获得：

> 10次高质量、低风险有效记录

示例：

```text
豆包历史正常平均 Pain Score：0.08

今天 Pain Score：0.31
```

提示：

> 今天的面部状态明显高于豆包近期正常水平。

---

## 24. 用户反馈

分析后询问：

> 这个结果符合你的观察吗？

选项：

- 基本符合
- 不符合
- 不确定

进一步可选：

> 之后是否前往医院？

选项：

- 没有
- 是
- 暂不填写

后续可支持：

- 上传兽医检查结果
- 上传诊疗记录
- 专家复核

---

## 25. 数据飞轮

```text
用户上传
    ↓
模型预测
    ↓
低置信度 / 错误样本
    ↓
筛选
    ↓
人工 / 兽医复核
    ↓
Gold Data
    ↓
模型重新训练
    ↓
模型升级
    ↓
更多真实用户数据
```

长期护城河不是模型结构，而是：

> **独立猫个体 + 高质量FGS/疼痛标签 + 真实家庭/临床场景数据。**

---

## 26. 数据来源策略

### A类：普通猫脸数据

用途：

- Detection
- Face Alignment
- Quality Gate
- 图像表征预训练

来源可考虑：

- CAT Dataset
- Oxford-IIIT Pet
- AFHQ

---

### B类：Landmark数据

用途：

- 48点 Landmark
- 猫脸几何特征
- ROI定位

来源：

- CatFLW
- 其他合法猫脸 Landmark 数据

---

### C类：疼痛研究数据

重点争取：

- FGS相关研究数据
- 猫疼痛识别论文数据
- 临床猫数据

---

### D类：自建数据

建议目标：

| 阶段 | 独立猫数量 |
|---|---:|
| P0 | 100–200 |
| MVP | 300–500 |
| Beta | 1000+ |

---

## 27. 数据管理字段

建议每张图片记录：

```text
image_id
cat_id
source_dataset
source_url
original_image_id

license
commercial_use

pain_label

FGS_ear
FGS_eye
FGS_muzzle
FGS_whisker
FGS_head

landmark_type

breed
coat_color
coat_length
head_type

quality_score
duplicate_group_id
annotation_source
annotation_version
```

---

## 28. 数据拆分规范

### 强制要求

禁止：

```text
Random Image Split
```

错误示例：

```text
Cat001_photo01 → Train
Cat001_photo02 → Test
```

必须：

```text
Train Cat IDs
Validation Cat IDs
Test Cat IDs
```

即：

> **Cat-Level Split**

同一只猫只能存在于一个数据分区。

---

## 29. Gold Test Set

独立建立：

> **Gold Test Set**

要求：

- 永不进入训练
- 标签可靠
- 尽可能由兽医或FGS专家确认
- 多品种
- 多毛色
- 多年龄
- 多拍摄设备
- 多环境
- 多头型
- 多疾病背景

所有模型版本必须在固定Gold Test Set上复测。

---

## 30. Hard Negative数据

必须主动收集：

- 睡觉
- 半眯眼
- 刚醒
- 打哈欠
- 吃东西
- 洗脸
- 飞机耳
- 恐惧
- 紧张
- 生气
- 强光眯眼
- 天生小眼
- 扁脸猫
- 单眼异常

目的：

> 降低“看起来像疼但实际不是疼”的误报。

---

## 31. 数据去重

公开数据来源可能存在重叠。

建议建立三层去重：

```text
pHash
  +
dHash
  +
Embedding Similarity
```

所有重复或近似重复图片进入：

```text
duplicate_group_id
```

避免：

> 原图进入Train，裁剪版进入Test。

---

## 32. 数据分层评估

禁止只看 Overall Accuracy。

至少按以下维度输出指标：

### 品种

不同breed分别统计。

### 头型

- 短头型
- 中头型
- 长头型

### 毛色

- 黑
- 白
- 橘
- 灰
- 花色

### 毛长

- 长毛
- 短毛

### 年龄

- 幼猫
- 成年猫
- 老年猫

### 场景

- 家庭
- 医院
- 宠物店 / 其他

---

## 33. AI核心指标

优先级：

1. **Sensitivity / Recall**
2. AUROC
3. Specificity
4. F1
5. Calibration
6. Accuracy

原因：

> 对疼痛辅助筛查而言，漏掉真正存在疼痛风险的猫通常比轻度误报更危险。

---

## 34. MVP AI验收标准

| 指标 | P0目标 | MVP目标 |
|---|---:|---:|
| Cat Face Detection Recall | ≥95% | ≥97% |
| Landmark成功率 | ≥90% | ≥95% |
| Pain Recall | ≥80% | ≥85% |
| AUROC | ≥0.80 | ≥0.85 |
| OOD / 低质量拒绝能力 | 有 | 完整 |
| Cat-ID独立测试 | 必须 | 必须 |

> 注：以上为内部研发目标，不构成医疗性能声明。

---

## 35. 产品核心指标

### North Star Metric

> **Weekly Valid Health Observations**

即：

> 每周完成的有效猫咪健康观察次数。

相比 DAU，该指标更能反映用户是否真正获得产品价值。

---

## 36. 辅助指标

### 产品指标

```text
注册转化率
创建猫档案率
首次检测完成率
有效拍摄率
7日复测率
30日留存率
每猫月均检测次数
```

### AI指标

```text
Quality Gate Reject Rate
Landmark Failure Rate
Low Confidence Rate
Pain Recall
False Positive Rate
Calibration Error
```

---

## 37. 埋点设计

建议至少包含：

```text
app_open
create_cat
start_scan
take_photo
quality_fail
quality_pass
analysis_start
analysis_success
analysis_uncertain
risk_low
risk_medium
risk_high
result_feedback_agree
result_feedback_disagree
open_history
open_trend
```

---

## 38. 隐私与授权

猫咪照片可能意外包含：

- 家庭环境
- 用户本人
- 门牌 / 地址信息
- 其他隐私内容

因此必须：

- 明确隐私政策
- 用户主动授权
- HTTPS
- 对象存储权限隔离
- 支持删除单张图片
- 支持删除猫咪档案
- 支持删除账号
- 支持删除全部个人数据
- 训练数据与业务数据逻辑隔离

---

## 39. AI训练授权

上传分析与允许训练必须分开：

```text
仅用于完成此次分析

允许匿名用于改善AI
```

禁止默认：

> 用户上传 = 自动同意用于训练。

建议增加明确授权文案：

> 是否愿意匿名贡献猫咪照片，以帮助改善猫咪健康AI？

---

## 40. 医疗免责声明

结果页固定显示：

> 本产品通过人工智能分析猫咪面部特征，为健康观察提供辅助信息。分析结果不能替代专业兽医检查、诊断或治疗。如果猫咪持续出现疼痛、食欲下降、活动减少、异常排泄、呼吸异常等情况，请及时咨询兽医。

---

## 41. 技术架构概览

```text
Mobile App
    │
    ▼
API Gateway
    │
┌───┴────────────┐
│                │
▼                ▼
User Service     AI Service
│                │
▼                ▼
PostgreSQL       Python / PyTorch
                 │
                 ├─ Detection
                 ├─ Quality Gate
                 ├─ Landmark
                 ├─ FGS
                 └─ Pain Model
                      │
                      ▼
                 Model Registry
```

图片存储：

```text
Object Storage
```

模型元数据：

```text
model_version
training_dataset_version
deployment_time
metric_report
```

---

## 42. 推荐技术栈

### AI

- Python
- PyTorch
- OpenCV
- Albumentations
- ONNX
- XGBoost

候选模型：

- YOLO轻量模型：猫脸检测
- MobileNet / EfficientNet：视觉分支
- HRNet / MobileNet Landmark Head：关键点
- XGBoost：第一版特征融合与基线模型

第一版不主动引入过度复杂的大模型架构。

---

### Backend

推荐：

```text
FastAPI
PostgreSQL
Redis
Object Storage
Docker
```

---

### App

推荐优先选择：

- Flutter

备选：

- React Native

原则：

> 以团队熟悉度优先，不为了技术潮流重构团队能力。

---

## 43. MVP页面

第一版建议控制在10个核心页面以内：

1. 启动 / 登录
2. 创建猫咪档案
3. 首页
4. 拍摄
5. 图片质量提示
6. AI分析中
7. 分析结果
8. 历史记录
9. 趋势详情
10. 设置 / 隐私

---

## 44. 6人团队角色

| 人员 | Owner方向 |
|---|---|
| A | 产品负责人 / PM |
| B | AI负责人 |
| C | CV / 数据工程 |
| D | Backend |
| E | App前端 |
| F | QA + 数据运营 |

---

## 45. PM负责人

负责：

- PRD
- 用户流程
- 原型
- 用户访谈
- 需求优先级
- 项目管理
- FGS资料研究
- 兽医合作
- 产品测试

核心责任：

> **控制MVP范围，避免需求膨胀。**

---

## 46. AI负责人

负责：

```text
FGS Model
Pain Model
Feature Fusion
Confidence Calibration
Metrics
Model Evaluation
Model Registry
```

核心交付：

> 一个可复现、可测试、可版本化的AI Pipeline。

---

## 47. CV / 数据负责人

负责：

```text
Dataset
Data Cleaning
Dedup
Cat Face Detection
Landmark
Image Quality
Data Augmentation
Annotation Pipeline
Dataset Versioning
```

核心指标：

> 数据质量、数据覆盖和模型输入稳定性。

---

## 48. Backend负责人

负责：

```text
用户
猫档案
分析任务
AI API
历史记录
数据库
对象存储
认证
日志
部署
```

---

## 49. App负责人

负责：

```text
拍摄体验
页面实现
API接入
结果展示
历史记录
趋势页面
异常状态
```

---

## 50. QA / 数据运营负责人

负责：

- 测试用例
- AI错误案例
- 数据审核
- Hard Negative管理
- 用户反馈
- 标注管理
- Bug管理
- 模型错误分类
- Beta用户运营

长期可转型：

> Data Operations / Model QA

---

## 51. 12周开发计划

### Week 1–2：技术PoC

完成：

- 数据下载
- License登记
- 数据去重
- CAT Dataset整理
- CatFLW整理
- Oxford-IIIT整理
- 猫脸Detection baseline
- Landmark baseline
- UI原型
- API设计
- 数据库设计

阶段目标：

```text
Image
  ↓
Cat Face
  ↓
Landmark
```

---

### Week 3–4：视觉Pipeline

完成：

```text
Image
  ↓
Cat Face
  ↓
Quality Gate
  ↓
Landmark
  ↓
FGS ROI
```

同时完成：

- App拍照
- 猫档案
- 图片上传
- AI API基础能力

---

### Week 5–6：FGS模型

分别训练：

```text
Ear
Eye
Muzzle
Whisker
Head
```

建立：

- 模型训练Pipeline
- Evaluation Pipeline
- Cat-Level Split
- Gold Test Set雏形

---

### Week 7–8：完整闭环

完成：

```text
FGS
  ↓
Pain Risk
```

App端打通：

```text
拍照
  ↓
上传
  ↓
分析
  ↓
结果
  ↓
历史
```

启动20–30人内部测试。

---

### Week 9–10：错误分析

重点分析：

```text
False Positive
False Negative
Landmark Failure
Quality Failure
Breed Failure
Black Cat Failure
Long-hair Failure
Flat-face Failure
```

禁止在此阶段大量增加新功能。

---

### Week 11：Beta

目标：

> 50–100名测试用户

重点验证：

- 性能
- 崩溃
- 上传稳定性
- 拍照成功率
- 模型泛化
- 用户理解
- 结果解释性

---

### Week 12：MVP Release

输出：

- MVP版本
- 模型评估报告
- 产品测试报告
- Bug报告
- 用户反馈报告
- 数据覆盖报告
- 下一阶段Roadmap

---

## 52. MVP验收标准

### 产品闭环

必须完整完成：

```text
创建猫咪
  ↓
拍照
  ↓
分析
  ↓
结果
  ↓
历史记录
```

### AI

必须：

- Cat-ID Independent Test
- Gold Test Set评估
- Confidence Calibration
- 无法判断能力
- Hard Negative测试

### 数据

必须：

- Dataset Versioning
- License登记
- Duplicate管理
- cat_id主键体系

### 系统

每次预测必须可追踪：

```text
image
model_version
dataset_version
prediction
confidence
timestamp
```

---

## 53. MVP成功判断

### 53.1 拍照成功率

目标：

> 有效照片率 ≥70%

---

### 53.2 陌生猫泛化

内部研发目标：

> Pain Recall ≥85%

前提：

> 测试猫与训练猫完全隔离。

---

### 53.3 用户复用

重点观察：

> 用户是否会在30天内再次检测同一只猫。

如果用户只测试一次后不再使用，说明产品可能只是“AI玩具”而非健康工具。

---

## 54. 核心风险

### 风险1：Pain Ground Truth不足

这是项目最大风险。

猫脸检测和Landmark相对容易，但：

> 模型是否真正学会疼痛，取决于高质量标签。

建议：

> 至少30%–40%的项目精力投入数据、标注和专家合作。

---

### 风险2：Dataset Leakage

禁止同一只猫进入：

```text
Train + Validation
Train + Test
Validation + Test
```

否则指标可能严重虚高。

---

### 风险3：公开数据商业授权

每个数据源必须记录：

```text
license
commercial_use
source
permission_status
```

PoC可用不等于商业模型可直接使用。

---

### 风险4：不同品种 / 毛色泛化

重点关注：

- 短头猫
- 黑猫
- 长毛猫
- 小眼猫
- 老年猫
- 医院场景
- 家庭弱光场景

---

### 风险5：宣传过度

禁止宣传：

> AI诊断猫咪疾病。

建议宣传：

- AI猫咪健康观察
- AI疼痛风险辅助识别
- 发现猫咪不容易表达的异常变化

---

## 55. 版本路线图

### V1.0

> 猫脸疼痛识别

能力：

- 照片
- FGS
- Pain Risk
- 历史记录

---

### V1.5

> 个体健康Baseline

能力：

- 长期趋势
- 与自己比较
- 异常偏离检测

---

### V2.0

> 视频动态疼痛识别

能力：

- 5–10秒视频
- 多帧筛选
- 时序特征
- 稳定FGS

---

### V2.5

> 行为异常识别

加入：

- 活动
- 躲藏
- 行为变化
- 步态

---

### V3.0

> 多模态健康观察

加入：

- 饮食
- 饮水
- 排便
- 睡眠

---

### V4.0

> 设备数据接入

加入：

- 声音
- 视频
- 项圈
- 活动传感器

---

### V5.0

> AI Pet Health Model

最终从：

> “识别猫是否疼”

升级为：

> **“豆包今天和它平时不太一样。”**

---

## 56. 当前必须冻结的5项交付物

正式开发前必须冻结：

1. **PRD V1.0**
2. **AI模型技术架构文档**
3. **数据采集与FGS标注规范**
4. **数据库 / API设计文档**
5. **12周Sprint任务拆解**

---

## 57. 下一阶段建议

PRD冻结后，立即拆成：

```text
产品功能
   ↓
技术模块
   ↓
Git仓库 / Module
   ↓
具体Task
   ↓
负责人
   ↓
Deadline
   ↓
验收标准
```

目标不是继续讨论概念，而是做到：

> **6个人每个人打开任务系统，都能明确知道本周应该开发什么、交付什么、怎样才算完成。**
