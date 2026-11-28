"""Select and export a flip-averaged score ensemble on SSD crops."""
import argparse
from itertools import product
import json
from pathlib import Path

import numpy as np
import torch
from PIL import Image
from torchvision.models import MobileNet_V3_Small_Weights
from features import grouped_records
from train_auto import select_crops

here = Path(__file__).resolve().parent
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('dataset', type=Path)
parser.add_argument('--spatial', action='store_true')
parser.add_argument('--diverse', action='store_true')
parser.add_argument('--dedup', action='store_true')
parser.add_argument('--seed-blend', action='store_true')
parser.add_argument('--compare-depths', action='store_true')
parser.add_argument('--include-gray', action='store_true')
parser.add_argument('--include-landmarks', action='store_true')
parser.add_argument('--include-efficientnet', action='store_true')
parser.add_argument('--include-focal', action='store_true')
parser.add_argument('--include-focal-sampler', action='store_true')
parser.add_argument('--include-resnet18', action='store_true')
parser.add_argument('--resnet18-variants', action='store_true')
parser.add_argument('--resnet18-heads', action='store_true')
parser.add_argument('--resnet18-light', action='store_true')
parser.add_argument('--resnet18-stages2', action='store_true')
parser.add_argument('--stages2-flip-kernels', action='store_true')
parser.add_argument('--center-average', action='store_true')
args = parser.parse_args()
if args.stages2_flip_kernels and not args.resnet18_stages2:
    parser.error('--stages2-flip-kernels requires --resnet18-stages2')
if args.resnet18_stages2 and not args.resnet18_light:
    parser.error("--resnet18-stages2 requires --resnet18-light")
if args.resnet18_light and not args.resnet18_heads:
    parser.error("--resnet18-light requires --resnet18-heads")
if args.seed_blend and (not args.dedup or args.compare_depths):
    parser.error("--seed-blend requires --dedup without --compare-depths")
if args.include_gray and not args.compare_depths:
    parser.error("--include-gray requires --compare-depths")
if args.include_landmarks and not args.compare_depths:
    parser.error("--include-landmarks requires --compare-depths")
if args.include_efficientnet and not args.compare_depths:
    parser.error("--include-efficientnet requires --compare-depths")
if args.include_focal and not args.compare_depths:
    parser.error("--include-focal requires --compare-depths")
if args.include_focal_sampler and not args.compare_depths:
    parser.error("--include-focal-sampler requires --compare-depths")
if args.include_resnet18 and not args.compare_depths:
    parser.error("--include-resnet18 requires --compare-depths")
if args.resnet18_variants and (not args.dedup or args.compare_depths or args.seed_blend):
    parser.error("--resnet18-variants requires --dedup without depth or seed comparison")
if args.resnet18_heads and (
    not args.dedup or args.compare_depths or args.seed_blend or args.resnet18_variants
):
    parser.error("--resnet18-heads requires --dedup without another model comparison")
if args.compare_depths and not args.dedup:
    parser.error("--compare-depths requires --dedup")
if args.dedup and (args.diverse or args.spatial):
    parser.error('--dedup uses only models trained after duplicate-group exclusion')
root = args.dataset
suffix = ('_spatial' if args.spatial else '') + ('_diverse' if args.diverse else '') + ('_dedup' if args.dedup else '') + ('_depths' if args.compare_depths else '') + ('_gray' if args.include_gray else '')
torch.set_num_threads(4)
records, _, labels, groups, test = grouped_records(root)
order = np.random.default_rng(19).permutation(np.unique(groups[~test]))
validation = np.isin(groups, order[:round(.2*len(order))])
boxes = json.loads((here/'ssd_boxes.json').read_text())
crops = select_crops(records, validation, boxes, root)
truth = np.array([label == 'pain' for _, _, label in crops])
transform = MobileNet_V3_Small_Weights.DEFAULT.transforms()
names = ['face_crop_round5.pt', 'face_crop_loop80.pt', 'face_crop_loop80_finetuned.pt']
if args.diverse:
    names = ['face_crop_loop80_dual.pt', 'face_crop_loop80_landmarks.pt',
             'face_crop_loop80_flip.pt', 'face_crop_ssd_robust.pt']
if args.spatial:
    names.append('face_crop_loop80_spatial.pt')
if args.dedup:
    names = ['face_crop_loop80_finetuned_dedup_epochs8_mixup.pt',
             'face_crop_loop80_group_dedup_mixup_groupstats_soft2.pt',
             'face_crop_loop80_group_dedup_finetuned_groupstats_soft2.pt']
if args.compare_depths:
    names = ['face_crop_loop80_group_dedup_mixup_groupstats_soft2.pt',
             'face_crop_loop80_group_full_dedup_mixup_blocks4_groupstats_soft2.pt',
             'face_crop_loop80_finetuned_dedup_epochs6_mixup_blocks4.pt']
if args.include_gray:
    names.append('face_crop_loop80_group_full_dedup_mixup_gray_groupstats_soft2.pt')
if args.include_landmarks:
    suffix += '_landmarks'
    names.append('face_crop_loop80_landmarks_group_full_dedup_mixup_groupstats_soft2.pt')
if args.include_efficientnet:
    suffix += '_efficientnet'
    names.append('face_crop_loop80_group_full_dedup_mixup_efficientnet_groupstats_soft2.pt')
if args.include_focal:
    suffix += '_focal'
    names.append('face_crop_loop80_finetuned_dedup_epochs4_mixup_blocks3_focal.pt')
if args.include_focal_sampler:
    suffix += '_focal_sampler'
    names.append('face_crop_loop80_finetuned_dedup_epochs4_mixup_blocks3_focal_sampler.pt')
if args.include_resnet18:
    suffix += '_resnet18'
    names.append('face_crop_loop80_finetuned_dedup_resnet18_epochs4_mixup_focal_sampler.pt')
if args.seed_blend:
    suffix += '_seeds'
    names = ['face_crop_loop80_group_dedup_mixup_groupstats_soft2.pt',
             'face_crop_loop80_group_full_dedup_mixup_seed413_groupstats_soft2.pt',
             'face_crop_loop80_finetuned_dedup_epochs8_mixup_seed413.pt']
if args.resnet18_variants:
    suffix += '_resnet18_variants'
    names = [
        'face_crop_loop80_finetuned_dedup_resnet18_epochs4_mixup_focal_sampler.pt',
        'face_crop_loop80_finetuned_dedup_resnet18_epochs4_mixup_seed413_focal_sampler.pt',
        'face_crop_loop80_finetuned_dedup_resnet18_epochs4_focal_sampler.pt',
        'face_crop_loop80_finetuned_dedup_resnet18_epochs4_mixup_sampler.pt',
    ]
if args.resnet18_heads:
    suffix += '_resnet18_heads'
    names = [
        'face_crop_loop80_finetuned_dedup_resnet18_epochs4_mixup_focal_sampler.pt',
        'face_crop_loop80_group_full_dedup_resnet18_finetuned_groupstats_soft2.pt',
    ]
if args.resnet18_light:
    suffix += '_light'
    names = [
        'face_crop_loop80_group_power1_full_dedup_resnet18_finetuned_groupstats_soft2.pt',
        'face_crop_loop80_group_power1_full_dedup_resnet18_finetuned_light_groupstats_soft2.pt',
    ]
if args.resnet18_stages2:
    suffix += '_stages2'
    names = [
        'face_crop_loop80_group_power1_full_dedup_resnet18_finetuned_stages2_groupstats_soft2.pt',
        'face_crop_loop80_group_power1_full_dedup_resnet18_finetuned_stages2_light_groupstats_soft2.pt',
    ]
if args.stages2_flip_kernels:
    suffix += '_flip_kernels'
    names = [
        'face_crop_loop80_group_power1_full_dedup_resnet18_finetuned_stages2_flip_light_groupstats_soft2.pt',
        'face_crop_loop80_group_power1_full_dedup_resnet18_finetuned_stages2_flip_light_multiscale_groupstats_soft2.pt',
    ]
if args.center_average:
    suffix += '_centeravg'
models = torch.nn.ModuleList([torch.jit.load(str(here/name)).eval() for name in names])


class Ensemble(torch.nn.Module):
    def __init__(self, weights, threshold):
        super().__init__()
        selected = [index for index, weight in enumerate(weights) if weight != 0]
        self.models = torch.nn.ModuleList([models[index] for index in selected])
        self.register_buffer('weights', torch.tensor([weights[index] for index in selected], dtype=torch.float32))
        self.threshold = threshold

    def forward(self, images):
        scores = score_batch(self.models, images)
        return (scores @ self.weights).unsqueeze(1)-self.threshold


def score_batch(members, images):
    scores = score_view(members, images)
    if args.center_average:
        center = torch.nn.functional.interpolate(
            images[..., 8:-8, 8:-8], size=(224, 224), mode='bilinear', align_corners=False
        )
        scores = (scores + score_view(members, center)) / 2
    return scores


def score_view(members, images):
    if args.dedup:
        return torch.cat([model(images) for model in members], dim=1)
    flipped = images.flip((-1,))
    return torch.cat([(model(images)+model(flipped))/2 for model in members], dim=1)


batches = []
with torch.inference_mode():
    for start in range(0, len(crops), 32):
        images = []
        for path, box, _ in crops[start:start+32]:
            with Image.open(path) as image:
                images.append(transform(image.convert('RGB').crop(box)))
        batch = torch.stack(images)
        batches.append(score_batch(models, batch).numpy())
scores = np.concatenate(batches)
scale = scores.std(axis=0).clip(.001)
history = []
for parts in product(range(9), repeat=len(models)):
    if sum(parts) != 8:
        continue
    weights = np.array(parts)/8/scale
    margins = scores@weights
    thresholds = np.unique(margins)
    pred = margins[:,None]>=thresholds
    recall = (pred & truth[:,None]).sum(0)/labels[validation].sum()
    specificity = (~pred & ~truth[:,None]).sum(0)/(~labels[validation]).sum()
    balanced = (recall+specificity)/2
    idx = int(balanced.argmax())
    history.append(dict(balanced=float(balanced[idx]), recall=float(recall[idx]),
                        specificity=float(specificity[idx]), weights=weights.tolist(),
                        threshold=float(thresholds[idx])))
best = max(history,key=lambda row:row['balanced'])
artifact = here/f'face_crop_loop80_ensemble{suffix}.pt'
torch.jit.trace(Ensemble(best['weights'],best['threshold']).eval(),torch.zeros(1,3,224,224)).save(str(artifact))
(here/f'loop80_ensemble{suffix}_validation.json').write_text(json.dumps(dict(models=names,best=best,rounds=history),indent=2))
print(best,flush=True)
