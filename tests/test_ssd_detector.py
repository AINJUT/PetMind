import numpy as np
import pytest
from ml.ssd_detector import filter_detections, normalized_target

def test_face_box_threshold_and_clipping():
 boxes=np.array([[-10,5,110,90],[1,1,2,2],[5,5,40,40]])
 scores=np.array([.9,.95,.2]); labels=np.array([1,1,1])
 assert filter_detections(boxes,scores,labels,(100,100),.5)==[[0,5,100,90]]
 assert filter_detections(boxes,scores,labels,(100,100),.99)==[]

def test_targets_follow_flip_without_touching_original():
 row={'bbox':[10,20,50,80],'width':100,'height':100}
 assert normalized_target(row,flip=True)==pytest.approx([.5,.2,.9,.8])
 assert row['bbox']==[10,20,50,80]

def test_explicit_missing_ssd_never_silently_uses_old_detector(tmp_path):
 from ml.detection import CatFaceDetector
 with pytest.raises(FileNotFoundError):
  CatFaceDetector(backend='ssd',checkpoint=tmp_path/'missing.pt')

def test_invalid_score_threshold_rejected(tmp_path):
 import torch
 from ml.ssd_detector import ARCHITECTURE,SSDCatFaceDetector
 path=tmp_path/'invalid.pt'
 torch.save({'architecture':ARCHITECTURE,'threshold':float('nan')},path)
 with pytest.raises(ValueError,match='threshold'):SSDCatFaceDetector(path)

def test_detector_dataset_excludes_test_and_checks_annotation_hash(tmp_path):
 import hashlib,json
 from PIL import Image
 from ml.train_detector import Faces
 image=tmp_path/'cat.png';Image.new('RGB',(100,100),'gray').save(image)
 label=tmp_path/'cat.json';label.write_text('{}')
 row={'image':'cat.png','label':'cat.json','sha256':hashlib.sha256(image.read_bytes()).hexdigest(),
      'label_sha256':hashlib.sha256(label.read_bytes()).hexdigest(),'bbox':[10,20,50,80],
      'width':100,'height':100,'split':'train'}
 manifest={'data_root':str(tmp_path),'records':[row,{**row,'split':'test'}]}
 data=Faces(manifest,'train');assert len(data)==1
 tensor,target=data[0];assert tensor.shape==(3,320,320)
 assert target['boxes'].shape==(1,4)
 label.write_text('{"changed":true}')
 with pytest.raises(ValueError,match='Label changed'):data[0]

def test_verifier_rejects_noncat_without_changing_accepted_box():
 import torch
 from torch import nn
 from PIL import Image
 from ml.ssd_detector import SSDCatFaceDetector
 class Prediction(nn.Module):
  def forward(self,images):
   return [{'boxes':torch.tensor([[10.,10.,90.,90.]]),'scores':torch.tensor([.9]),'labels':torch.tensor([1])}]
 class Verification(nn.Module):
  def __init__(self,index):super().__init__();self.index=index
  def forward(self,images):
   logits=torch.zeros(len(images),1000);logits[:,self.index]=10;return logits
 d=object.__new__(SSDCatFaceDetector);d.device='cpu';d.model=Prediction();d.threshold=.4;d.verifier_threshold=.03
 d.verifier_preprocess=lambda image:torch.zeros(3,224,224)
 d.verifier=Verification(281)
 assert d.detect(Image.new('RGB',(100,100)))==[[10,10,90,90]]
 d.verifier=Verification(235)
 assert d.detect(Image.new('RGB',(100,100)))==[]

def test_trained_detector_recovers_former_haar_miss_when_artifacts_available():
 import json,torch
 from pathlib import Path
 from PIL import Image
 from ml.ssd_detector import SSDCatFaceDetector
 from ml.acceptance import box_iou
 path=Path('artifacts/catflw/ssd-detector/selected-gated.pt');manifest=Path('artifacts/catflw/manifest.json')
 if not path.is_file() or not manifest.is_file():pytest.skip('Requires locally trained face detector and original data')
 m=json.loads(manifest.read_text());row=next(r for r in m['records'] if r['id']=='00000003_020')
 source=Path(m['data_root'])/row['image']
 if not source.is_file():pytest.skip('Original image unavailable')
 torch.set_num_threads(4);boxes=SSDCatFaceDetector(path).detect(Image.open(source).convert('RGB'))
 assert len(boxes)==1
 assert box_iou(boxes[0],row['bbox'])>=.75
