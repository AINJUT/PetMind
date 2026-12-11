"""Automatic remote face localization followed by the local 48-point regressor."""
from io import BytesIO
from PIL import Image, ImageOps
from .landmark_preview import get_preview_model, preview_capability, _model_lock
from .observation import AutomaticLocalization


def localize_observation(raw, report):
    with Image.open(BytesIO(raw)) as source:
        image = ImageOps.exif_transpose(source).convert('RGB')
    common = dict(image_width=image.width, image_height=image.height)
    detection = report.face_detection
    if detection is None:
        return AutomaticLocalization(status='detection_unavailable', note='旧记录未包含自动定位信息', **common)
    boxes = [(x1*image.width/1000, y1*image.height/1000,
              x2*image.width/1000, y2*image.height/1000) for x1,y1,x2,y2 in detection.boxes]
    common['boxes'] = boxes
    if not boxes:
        return AutomaticLocalization(status='no_face', note='未检测到清晰猫脸，请重新拍摄', **common)
    if len(boxes) != 1:
        return AutomaticLocalization(status='multiple_faces', note='检测到多只猫，请仅拍摄当前猫咪', **common)
    if not report.image_usable:
        return AutomaticLocalization(status='unusable_image', note='照片不适合观察，请改善光线和拍摄角度', **common)
    box = boxes[0]
    if min(box[2]-box[0], box[3]-box[1]) < 24:
        return AutomaticLocalization(status='face_located', box=box, note='猫脸在照片中过小，未定位关键点；建议靠近拍摄', **common)
    if not preview_capability()['available']:
        return AutomaticLocalization(status='face_located', box=box, note='已自动定位猫脸；本地关键点模型暂不可用', **common)
    try:
        with _model_lock:
            points = get_preview_model().predict_points(image, box)
        if len(points) != 48:
            raise ValueError('expected 48 points')
        return AutomaticLocalization(status='landmarks_ready', box=box, points=points,
            landmark_source='local_catflw_48', note='已自动定位猫脸及 48 个关键点；位置仅为模型估计', **common)
    except (ImportError, OSError, ValueError, RuntimeError, KeyError):
        return AutomaticLocalization(status='face_located', box=box, note='已自动定位猫脸，关键点定位未成功；观察结果仍可查看', **common)
