import fs from "node:fs/promises";
import path from "node:path";
import { pathToFileURL } from "node:url";
import { Presentation, PresentationFile } from "@oai/artifact-tool";

const root = "/Users/dhs/Documents/app/PetMind/deliverables/petmind-intro";
const skill = "/Users/dhs/.codex/plugins/cache/openai-primary-runtime/presentations/26.909.12148/skills/presentations";
const draft = path.join(root, "build", "candidate.pptx");
const final = path.join(root, "output", "PetMind_项目介绍_含界面截图.pptx");
const font = "Heiti SC";
const green = "#253B34";
const moss = "#547461";
const paper = "#F7F6F0";
const ink = "#20312D";
const muted = "#587068";

const presentation = Presentation.create({ slideSize: { width: 1280, height: 720 } });

function text(slide, value, x, y, w, h, size, color = ink, bold = false) {
  const shape = slide.shapes.add({
    geometry: "textbox",
    position: { left: x, top: y, width: w, height: h },
    fill: "none",
    line: { fill: "none", width: 0 },
  });
  shape.text = value;
  shape.text.style = { typeface: font, fontSize: size, color, bold, autoFit: "none" };
  return shape;
}

function slideBase(title, number) {
  const slide = presentation.slides.add();
  slide.background.fill = paper;
  text(slide, title, 74, 58, 1130, 76, 43, ink, true);
  text(slide, `PetMind  ·  ${number}`, 76, 659, 350, 30, 16, muted);
  return slide;
}

async function screenshot(slide, filename, alt, position) {
  slide.images.add({
    blob: new Uint8Array(await fs.readFile(path.join(root, "assets", filename))),
    contentType: "image/png", alt, fit: "contain", position,
  });
}

{
  const slide = presentation.slides.add();
  slide.images.add({
    blob: new Uint8Array(await fs.readFile(path.join(root, "assets", "cover-cat.png"))),
    contentType: "image/png", alt: "家中的虎斑猫", fit: "cover",
    position: { left: 0, top: 0, width: 1280, height: 720 },
  });
  text(slide, "PetMind", 78, 177, 600, 82, 63, "#FFFFFF", true);
  text(slide, "猫咪健康观察助手", 80, 280, 590, 76, 45, "#FFFFFF", true);
  text(slide, "项目基本情况与目标", 82, 387, 500, 48, 27, "#E8EBE5");
  slide.speakerNotes.textFrame.setText("内容依据项目 PRD V1.0 与仓库 README。封面图片为生成素材，不代表真实用户或真实测试场景。");
}

{
  const slide = slideBase("为什么做 PetMind", "02");
  text(slide, "猫咪可能隐藏疼痛和身体异常，主人很难仅凭一次观察判断变化。", 75, 170, 635, 180, 34, ink, true);
  text(slide, "通过持续记录，帮助主人发现值得关注的变化。", 75, 407, 615, 150, 28, moss);
  slide.images.add({
    blob: new Uint8Array(await fs.readFile(path.join(root, "assets", "owner-cat.png"))),
    contentType: "image/png", alt: "主人在家观察猫咪", fit: "cover",
    position: { left: 756, top: 165, width: 445, height: 420 },
  });
  slide.speakerNotes.textFrame.setText("项目背景与定位来自《AI猫咪疼痛健康观察助手 PRD V1.0》第 1、2、6 节。配图为生成素材。");
}

{
  const slide = slideBase("当前产品已经具备什么", "03");
  text(slide, "账户与猫档案", 76, 165, 355, 62, 32, moss, true);
  text(slide, "支持游客体验、邮箱登录和猫咪档案管理", 76, 233, 1020, 52, 27);
  text(slide, "照片与观察记录", 76, 327, 450, 62, 32, moss, true);
  text(slide, "完成上传、任务排队、结果记录、历史查看与反馈", 76, 395, 1070, 52, 27);
  text(slide, "当前演示结果由合约模拟服务提供，不分析图片内容。", 76, 548, 1090, 52, 23, muted);
  slide.speakerNotes.textFrame.setText("当前实现依据 PetMind 仓库 dev 分支 README（提交 c31e8a9）。合约模拟 Provider 仅验证软件闭环，不提供真实识别结论。");
}

{
  const slide = slideBase("产品界面：健康概览", "04");
  await screenshot(slide, "ui-home.png", "PetMind 健康概览页面截图", { left: 350, top: 142, width: 580, height: 493 });
  slide.speakerNotes.textFrame.setText("用户提供的产品截图：游客账户的健康概览空状态。截图展示页面设计，不代表已产生真实观察记录。");
}

{
  const slide = slideBase("产品界面：档案与观察", "05");
  text(slide, "猫咪档案", 106, 143, 440, 36, 23, moss, true);
  text(slide, "开始观察", 733, 143, 440, 36, 23, moss, true);
  await screenshot(slide, "ui-profile.png", "PetMind 猫咪档案页面截图", { left: 68, top: 187, width: 540, height: 447 });
  await screenshot(slide, "ui-scan.png", "PetMind 开始观察页面截图", { left: 672, top: 187, width: 540, height: 447 });
  slide.speakerNotes.textFrame.setText("用户提供的产品截图：猫咪档案填写页面，以及尚未创建档案时的开始观察页面。");
}

{
  const slide = slideBase("产品界面：历史与趋势", "06");
  text(slide, "历史记录", 106, 143, 440, 36, 23, moss, true);
  text(slide, "健康趋势", 733, 143, 440, 36, 23, moss, true);
  await screenshot(slide, "ui-history.png", "PetMind 历史记录页面截图", { left: 68, top: 187, width: 540, height: 447 });
  await screenshot(slide, "ui-trend.png", "PetMind 健康趋势页面截图", { left: 672, top: 187, width: 540, height: 447 });
  slide.speakerNotes.textFrame.setText("用户提供的产品截图：历史记录和健康趋势的空状态。真实趋势需积累观察记录后展示。");
}

{
  const slide = slideBase("项目目标", "07");
  text(slide, "近期目标", 76, 174, 360, 64, 34, moss, true);
  text(slide, "接入猫脸、图像质量和疼痛相关模型，验证真实用户观察流程。", 76, 247, 1060, 134, 29);
  text(slide, "长期目标", 76, 416, 360, 64, 34, moss, true);
  text(slide, "建立每只猫的个人基线，帮助主人发现长期变化。", 76, 489, 1060, 130, 29);
  slide.speakerNotes.textFrame.setText("目标来自 PRD V1.0 第 2、4 节。猫脸、图像质量与疼痛相关模型均属于待接入和待验证目标，当前产品未实现真实识别能力。");
}

{
  const slide = slideBase("产品边界与下一步", "08");
  text(slide, "辅助观察", 76, 170, 390, 58, 34, moss, true);
  text(slide, "结果用于提醒主人关注变化，不能替代兽医检查、诊断或治疗。", 76, 242, 1080, 110, 30);
  text(slide, "下一步重点", 76, 410, 390, 58, 34, moss, true);
  text(slide, "验证模型可靠性、无法判断时的拒识机制，以及不同猫咪场景下的表现。", 76, 482, 1080, 105, 30);
  slide.speakerNotes.textFrame.setText("产品边界依据 PRD V1.0 第 2.3、3.3、3.4 节；下一步为 PRD 目标，不表示已经达到临床或实际模型性能要求。");
}

for (let i = 0; i < presentation.slides.length; i++) {
  const slide = presentation.slides.get(i);
  const png = await presentation.export({ slide, format: "png", scale: 1 });
  await fs.writeFile(path.join(root, "build", `slide-${i + 1}.png`), new Uint8Array(await png.arrayBuffer()));
}

await (await PresentationFile.exportPptx(presentation)).save(draft);
const { finalizePresentation } = await import(pathToFileURL(path.join(skill, "container_tools/artifact_tool_utils.mjs")).href);
const result = await finalizePresentation({
  workspaceDir: root,
  candidatePath: draft,
  finalPath: final,
  pythonExecutable: "/Users/dhs/.cache/codex-runtimes/codex-primary-runtime/dependencies/python/bin/python3",
  integrityValidatorPath: path.join(skill, "container_tools/inspect_presentation_package_integrity.py"),
  layoutValidatorPath: path.join(skill, "container_tools/inspect_presentation_layout_geometry.py"),
  layoutArgs: ["--expected-slide-size-emu", "12192000,6858000", "--validate-heading-fit"],
  explicitTotalSlideCount: 8,
  requiredNativeTableOwnerSlides: [],
  requiredNativeChartOwnerSlides: [],
  fontPolicy: { basis: "design", families: [font] },
  verifyArtifactToolImport: true,
  receiptPath: path.join(root, "build", "validation-screenshots.json"),
});
console.log(JSON.stringify({ final, result }));
