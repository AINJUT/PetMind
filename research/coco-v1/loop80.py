"""Train nonlinear SSD-crop classifiers and select on training-side groups."""
import argparse
import csv
from collections import Counter
import json
from pathlib import Path

import numpy as np
from PIL import Image
import torch
from torch import nn
from torchvision.models import convnext_tiny, efficientnet_b0, mobilenet_v3_small, resnet18, resnet50, MobileNet_V3_Small_Weights

from features import grouped_records
from train_auto import encode, select_crops
from reviewed_labels import apply_reviews
from expansion import load_expansion
from crop_preprocessing import crop_transform

here = Path(__file__).resolve().parent
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('dataset', type=Path)
parser.add_argument('--spatial', action='store_true')
parser.add_argument('--vit-patch-pool', action='store_true')
kernel_options = parser.add_mutually_exclusive_group()
kernel_options.add_argument('--laplace', action='store_true')
kernel_options.add_argument('--multiscale', action='store_true')
kernel_options.add_argument('--polynomial', action='store_true')
parser.add_argument('--flip-average', action='store_true')
color_options = parser.add_mutually_exclusive_group()
color_options.add_argument('--grayscale', action='store_true')
color_options.add_argument('--rgb-and-gray', action='store_true')
parser.add_argument('--unit-features', action='store_true')
parser.add_argument('--pca', type=int, choices=(32,64,128,256))
parser.add_argument('--pca-whiten', action='store_true')
parser.add_argument('--select-features', type=int, choices=(64,128,256))
parser.add_argument('--soft-feature-weight', type=float, choices=(.5,1.,2.,3.,4.))
parser.add_argument('--include-manual', action='store_true')
parser.add_argument('--review-json', type=Path)
parser.add_argument('--expansion-coco', type=Path)
parser.add_argument('--jitter', action='store_true')
parser.add_argument('--pretrained', type=Path)
initializer = parser.add_mutually_exclusive_group()
initializer.add_argument('--fresh-backbone', type=Path)
initializer.add_argument('--resnet18', type=Path)
initializer.add_argument('--convnext-tiny', type=Path)
initializer.add_argument('--dino-resnet50', type=Path)
initializer.add_argument('--dino-vit-small', type=Path)
initializer.add_argument('--dinov2-vit-small', type=Path)
initializer.add_argument('--dedup-resnet18', action='store_true')
resnet_variants = parser.add_mutually_exclusive_group()
resnet_variants.add_argument('--resnet18-no-mixup', action='store_true')
resnet_variants.add_argument('--resnet18-stages2', action='store_true')
initializer.add_argument('--dedup-finetuned', action='store_true')
initializer.add_argument('--dedup-mixup', action='store_true')
parser.add_argument('--mixup-seed413', action='store_true')
parser.add_argument('--mixup-backbone-blocks', type=int, choices=(2,3,4), default=2)
parser.add_argument('--exclude-duplicate-groups', type=Path)
parser.add_argument('--efficientnet', type=Path)
parser.add_argument('--landmarks', type=Path)
parser.add_argument('--landmark-distances', action='store_true', help='Encode rotation-invariant distances among facial landmarks')
parser.add_argument('--group-weight', action='store_true')
parser.add_argument('--within-group-loss', action='store_true', help='Also fit within-group label contrasts in mixed training groups')
parser.add_argument('--group-power', type=float, default=.5, choices=(.5,1.))
parser.add_argument('--full-grid', action='store_true')
parser.add_argument('--stable-selection', action='store_true')
parser.add_argument('--hinge', action='store_true')
parser.add_argument('--group-feature-stats', action='store_true')
parser.add_argument('--center-view', action='store_true')
shape = parser.add_mutually_exclusive_group()
shape.add_argument('--stretch', action='store_true')
shape.add_argument('--letterbox', action='store_true')
parser.add_argument('--normalize-light', action='store_true')
parser.add_argument('--accuracy-floor', type=float, choices=(.8,.85,.9))
parser.add_argument('--maximize-accuracy', action='store_true', help='Rank by correct validation targets, breaking ties by balanced accuracy')
args = parser.parse_args()
vit_weights = args.dino_vit_small or args.dinov2_vit_small
if args.vit_patch_pool and not vit_weights:
    parser.error('--vit-patch-pool requires --dino-vit-small')
if args.within_group_loss and args.hinge:
    parser.error('--within-group-loss requires the ridge objective')
if args.landmark_distances and not args.landmarks:
    parser.error('--landmark-distances requires --landmarks')
if args.maximize_accuracy and args.stable_selection:
    parser.error('Choose one validation ranking method')
if args.resnet18_no_mixup and not args.dedup_resnet18:
    parser.error('--resnet18-no-mixup requires --dedup-resnet18')
if args.resnet18_stages2 and not args.dedup_resnet18:
    parser.error('--resnet18-stages2 requires --dedup-resnet18')
uses_resnet = args.resnet18 is not None or args.dedup_resnet18
if (args.convnext_tiny or vit_weights) and args.spatial:
    parser.error('--spatial is supported for MobileNet and ResNet backbones')
if args.pca_whiten and not args.pca:
    parser.error("--pca-whiten requires --pca")
if args.soft_feature_weight and (args.pca or args.select_features):
    parser.error("--soft-feature-weight cannot be combined with projection options")
if args.pca and args.select_features:
    parser.error('--select-features and --pca are mutually exclusive')
if args.group_power != .5 and not args.group_weight:
    parser.error("--group-power requires --group-weight")
if args.mixup_backbone_blocks != 2 and not args.dedup_mixup:
    parser.error("--mixup-backbone-blocks requires --dedup-mixup")
if args.mixup_seed413 and (not args.dedup_mixup or args.mixup_backbone_blocks != 2):
    parser.error("--mixup-seed413 requires the two-block --dedup-mixup backbone")
root = args.dataset
suffix = ('_spatial' if args.spatial else '') + ('_jitter' if args.jitter else '') + ('_dual' if args.pretrained else '') + ('_landmarks' if args.landmarks else '') + ('_group' if args.group_weight else '')
if args.group_power != .5:
    suffix += f"_power{args.group_power:g}"
if args.within_group_loss:
    suffix += '_within'
if args.full_grid:
    suffix += "_full"
if args.hinge:
    suffix += "_hinge"
if args.stable_selection:
    suffix += "_stable"
if args.maximize_accuracy:
    suffix += '_maxaccuracy'
if args.accuracy_floor:
    suffix += f"_acc{round(100 * args.accuracy_floor)}"
torch.set_num_threads(4)
records, _, labels, groups, holdout = grouped_records(root)
order = np.random.default_rng(19).permutation(np.unique(groups[~holdout]))
validation = np.isin(groups, order[:round(.2*len(order))])
training = ~(validation | holdout)
if (args.dedup_finetuned or args.dedup_mixup or args.dedup_resnet18) and (not args.exclude_duplicate_groups or
                            args.exclude_duplicate_groups.read_bytes() != (here/'possible_cross_split_duplicates.csv').read_bytes()):
    parser.error('--dedup-finetuned requires the original duplicate exclusion manifest')
if args.exclude_duplicate_groups:
    if not (vit_weights or args.dino_resnet50 or args.convnext_tiny or args.fresh_backbone or uses_resnet or args.dedup_finetuned or args.dedup_mixup):
        parser.error("--exclude-duplicate-groups requires a compatible backbone")
    with args.exclude_duplicate_groups.open() as stream:
        excluded_paths = {row['training_image'] for row in csv.DictReader(stream)}
    excluded_groups = {group for record, group in zip(records, groups)
                       if record[0].relative_to(root).as_posix() in excluded_paths}
    excluded = np.isin(groups, list(excluded_groups))
    print(f'Excluded {int((training & excluded).sum())} fit and '
          f'{int((validation & excluded).sum())} validation boxes', flush=True)
    training &= ~excluded
    validation &= ~excluded
    suffix += '_dedup' 
boxes = json.loads((here/'ssd_boxes.json').read_text())
net = resnet18() if uses_resnet else mobilenet_v3_small()
if uses_resnet:
    if args.dedup_resnet18:
        net.fc = nn.Linear(net.fc.in_features, 1)
        checkpoint = here / 'face_crop_loop80_finetuned_dedup_resnet18_epochs4_mixup_focal_sampler.pt'
        if args.resnet18_no_mixup:
            checkpoint = here / 'face_crop_loop80_finetuned_dedup_resnet18_epochs4_focal_sampler.pt'
        if args.resnet18_stages2:
            checkpoint = here / 'face_crop_loop80_finetuned_dedup_resnet18_stages2_epochs4_mixup_focal_sampler.pt'
        net.load_state_dict(torch.jit.load(str(checkpoint), map_location='cpu').state_dict())
    else:
        net.load_state_dict(torch.load(args.resnet18, weights_only=True, map_location='cpu'))
    net.fc = nn.Identity()
    suffix += '_resnet18_finetuned' if args.dedup_resnet18 else '_resnet18'
    if args.resnet18_no_mixup:
        suffix += '_nomixup'
    if args.resnet18_stages2:
        suffix += '_stages2'
elif vit_weights:
    from torchvision.models.vision_transformer import VisionTransformer

    net = VisionTransformer(image_size=224, patch_size=14 if args.dinov2_vit_small else 16, num_layers=12,
                            num_heads=6, hidden_dim=384, mlp_dim=1536)
    net.heads = nn.Identity()
    names = {'cls_token': 'class_token', 'pos_embed': 'encoder.pos_embedding'}
    for attr in ('weight', 'bias'):
        names['patch_embed.proj.' + attr] = 'conv_proj.' + attr
        names['norm.' + attr] = 'encoder.ln.' + attr
        for index in range(12):
            parts = {'norm1.': 'ln_1.', 'norm2.': 'ln_2.',
                     'attn.qkv.': 'self_attention.in_proj_', 'attn.proj.': 'self_attention.out_proj.',
                     'mlp.fc1.': 'mlp.0.', 'mlp.fc2.': 'mlp.3.'}
            for source, dest in parts.items():
                names[f'blocks.{index}.{source}{attr}'] = f'encoder.layers.encoder_layer_{index}.{dest}{attr}'
    state = torch.load(vit_weights, weights_only=True, map_location='cpu')
    if args.dinov2_vit_small:
        # LayerScale follows each residual projection; fold its per-channel multiplier into the linear layer.
        state.pop('mask_token')
        for layer in range(12):
            for scale_name, projection in [('ls1', 'attn.proj'), ('ls2', 'mlp.fc2')]:
                base = f'blocks.{layer}.'
                gamma = state.pop(base + scale_name + '.gamma')
                state[base + projection + '.weight'] *= gamma[:, None]
                state[base + projection + '.bias'] *= gamma
        positions = state['pos_embed']
        side = int((positions.shape[1] - 1)**0.5)
        grid = positions[:, 1:].reshape(1, side, side, 384).permute(0, 3, 1, 2)
        grid = nn.functional.interpolate(grid, scale_factor=(16.1/side, 16.1/side), mode='bicubic', align_corners=False)
        state['pos_embed'] = torch.cat((positions[:, :1], grid.flatten(2).transpose(1, 2)), dim=1)
    net.load_state_dict({names[key]: value for key, value in state.items()})
    torch.backends.mha.set_fastpath_enabled(False)
    suffix += '_dinov2_vits14' if args.dinov2_vit_small else '_dino_vits16'
    if args.vit_patch_pool:
        class PatchPool(nn.Module):
            def __init__(self, vit):
                super().__init__()
                self.vit = vit
                self.side = vit.image_size // vit.patch_size

            def forward(self, images):
                patches = self.vit._process_input(images)
                cls = self.vit.class_token.expand(images.shape[0], -1, -1)
                tokens = self.vit.encoder(torch.cat((cls, patches), dim=1))
                grid = tokens[:, 1:].transpose(1, 2).reshape(images.shape[0], 384, self.side, self.side)
                pooled = nn.functional.adaptive_avg_pool2d(grid, (2, 2)).flatten(1)
                return torch.cat((tokens[:, 0], pooled), dim=1)

        net = PatchPool(net)
        suffix += '_patchpool'
elif args.dino_resnet50:
    net = resnet50()
    net.fc = nn.Identity()
    net.load_state_dict(torch.load(args.dino_resnet50, weights_only=True, map_location='cpu'))
    suffix += '_dino_resnet50'
elif args.convnext_tiny:
    net = convnext_tiny()
    net.load_state_dict(torch.load(args.convnext_tiny, weights_only=True, map_location='cpu'))
    net.classifier[-1] = nn.Identity()
    suffix += '_convnext_tiny'
elif args.fresh_backbone:
    net.load_state_dict(torch.load(args.fresh_backbone, weights_only=True, map_location='cpu'))
    suffix += '_fresh'
else:
    net.classifier = nn.Linear(576, 1)
    checkpoint = 'face_crop_round5.pt'
    if args.dedup_finetuned:
        checkpoint = 'face_crop_loop80_finetuned_dedup_epochs8.pt'
        suffix += '_finetuned'
    if args.dedup_mixup:
        checkpoint = 'face_crop_loop80_finetuned_dedup_epochs8_mixup.pt'
        suffix += '_mixup'
        if args.mixup_seed413:
            checkpoint = 'face_crop_loop80_finetuned_dedup_epochs8_mixup_seed413.pt'
            suffix += '_seed413'
        if args.mixup_backbone_blocks != 2:
            blocks = args.mixup_backbone_blocks
            checkpoint = f'face_crop_loop80_finetuned_dedup_epochs6_mixup_blocks{blocks}.pt'
            suffix += f'_blocks{blocks}'
    net.load_state_dict(torch.jit.load(str(here/checkpoint)).state_dict())
if not (vit_weights or uses_resnet or args.convnext_tiny or args.dino_resnet50):
    net.classifier = nn.Identity()
net.eval()
transform = crop_transform(args.stretch, args.letterbox)
if args.stretch:
    suffix += '_stretch'
if args.letterbox:
    suffix += '_letterbox' 
class SpatialEncoder(nn.Module):
    def __init__(self, features):
        super().__init__()
        self.features = features
        self.pool = nn.AdaptiveAvgPool2d((2, 2))

    def forward(self, images):
        return self.pool(self.features(images)).flatten(1)


encoder = net
if args.spatial:
    feature_maps = nn.Sequential(*list(net.children())[:-2]) if uses_resnet or args.dino_resnet50 else net.features
    encoder = SpatialEncoder(feature_maps).eval()
class CombinedEncoder(nn.Module):
    def __init__(self, first, second):
        super().__init__()
        self.first = first
        self.second = second

    def forward(self, images):
        return torch.cat((self.first(images), self.second(images)), dim=1)


if args.pretrained:
    original = mobilenet_v3_small()
    original.load_state_dict(torch.load(args.pretrained, weights_only=True, map_location='cpu'))
    original.classifier = nn.Identity()
    encoder = CombinedEncoder(encoder, original).eval()

if args.efficientnet:
    secondary = efficientnet_b0()
    secondary.load_state_dict(torch.load(args.efficientnet, weights_only=True, map_location='cpu'))
    secondary.classifier = nn.Identity()
    encoder = CombinedEncoder(encoder, secondary).eval()
    suffix += '_efficientnet'


class LandmarkEncoder(nn.Module):
    def __init__(self, predictor):
        super().__init__()
        self.model = predictor.model
        self.size = predictor.image_size
        self.use_distances = args.landmark_distances
        if self.use_distances:
            self.register_buffer('pairs', torch.triu_indices(48, 48, offset=1))

    def forward(self, images):
        resized = nn.functional.interpolate(images, size=(self.size, self.size),
                                            mode='bilinear', align_corners=False, antialias=True)
        points = self.model(resized).sigmoid().reshape(-1, 48, 2)
        points = points - points.mean(dim=1, keepdim=True)
        normalized = points / points.square().mean(dim=(1,2), keepdim=True).sqrt().clamp_min(.001)
        if self.use_distances:
            delta = normalized[:, self.pairs[0]] - normalized[:, self.pairs[1]]
            return delta.square().sum(dim=2).clamp_min(1e-12).sqrt()
        return normalized.flatten(1)


if args.landmarks:
    from petmind.ai.catflw_inference import CatFLWLandmarks

    if args.landmark_distances:
        suffix += '_pointdist'
    landmark_encoder = LandmarkEncoder(CatFLWLandmarks(args.landmarks))
    encoder = CombinedEncoder(encoder, landmark_encoder).eval()

class FlipAverageEncoder(nn.Module):
    def __init__(self, encoder):
        super().__init__()
        self.encoder = encoder

    def forward(self, images):
        return (self.encoder(images) + self.encoder(images.flip((-1,)))) / 2


if args.flip_average:
    encoder = FlipAverageEncoder(encoder).eval()
    suffix += '_flip'

class GrayscaleEncoder(nn.Module):
    def __init__(self, encoder):
        super().__init__()
        self.encoder = encoder
        self.register_buffer('rgb_mean', torch.tensor([.485,.456,.406]).view(1,3,1,1))
        self.register_buffer('rgb_std', torch.tensor([.229,.224,.225]).view(1,3,1,1))
        self.register_buffer('luminance', torch.tensor([.299,.587,.114]).view(1,3,1,1))

    def forward(self, images):
        raw = images*self.rgb_std + self.rgb_mean
        gray = (raw*self.luminance).sum(dim=1, keepdim=True)
        return self.encoder((gray-self.rgb_mean)/self.rgb_std)


if args.grayscale:
    encoder = GrayscaleEncoder(encoder).eval()
    suffix += '_gray'
elif args.rgb_and_gray:
    encoder = CombinedEncoder(encoder, GrayscaleEncoder(encoder)).eval()
    suffix += '_rgbgray'

class UnitFeatureEncoder(nn.Module):
    def __init__(self, encoder):
        super().__init__()
        self.encoder = encoder

    def forward(self, images):
        return nn.functional.normalize(self.encoder(images), dim=1)


if args.unit_features:
    encoder = UnitFeatureEncoder(encoder).eval()
    suffix += '_unit'

class CenterViewEncoder(nn.Module):
    def __init__(self, encoder):
        super().__init__()
        self.encoder = encoder

    def forward(self, images):
        center = images[:, :, 16:208, 16:208]
        zoom = nn.functional.interpolate(center, size=(224, 224), mode='bilinear', align_corners=False)
        return torch.cat((self.encoder(images), self.encoder(zoom)), dim=1)


if args.center_view:
    encoder = CenterViewEncoder(encoder).eval()
    suffix += '_center'

class LightingEncoder(nn.Module):
    def __init__(self, encoder):
        super().__init__()
        self.encoder = encoder
        self.register_buffer('mean', torch.tensor([.485, .456, .406]).view(1,3,1,1))
        self.register_buffer('std', torch.tensor([.229, .224, .225]).view(1,3,1,1))
        self.register_buffer('luma', torch.tensor([.299, .587, .114]).view(1,3,1,1))

    def forward(self, images):
        rgb = images * self.std + self.mean
        luma = (rgb * self.luma).sum(dim=1, keepdim=True)
        average = luma.mean(dim=(2,3), keepdim=True)
        contrast = (luma-average).square().mean(dim=(2,3), keepdim=True).sqrt()
        gain = (.22 / contrast.clamp_min(.01)).clamp(.7, 1.5)
        corrected = ((rgb-average)*gain + .5).clamp(0, 1)
        return self.encoder((corrected-self.mean)/self.std)


if args.normalize_light:
    encoder = LightingEncoder(encoder).eval()
    suffix += '_light'

training_crops = select_crops(records, training, boxes, root)
review_report = {}
if args.review_json:
    if args.include_manual:
        parser.error('--review-json applies to SSD crops; omit --include-manual')
    training_crops, review_report = apply_reviews(args.review_json, root, training_crops)
    suffix += '_review_' + review_report['review_sha256'][:12]
if args.include_manual:
    manual_crops = [(path, box, label) for (path, _, box, label), selected
                    in zip(records, training) if selected]
    training_crops = list(dict.fromkeys(
        (path, tuple(box), label) for path, box, label in training_crops + manual_crops
    ))
    suffix += '_manual'
if args.jitter:
    rng = np.random.default_rng(402)
    perturbed = []
    for path, box, label in training_crops:
        with Image.open(path) as image:
            width, height = image.size
        left, top, right, bottom = box
        size = np.array([right-left, bottom-top], dtype=float)
        center = np.array([(left+right)/2, (top+bottom)/2])
        shifted = center + rng.uniform(-.08, .08, 2)*size
        radius = size*rng.uniform(.9, 1.15)/2
        lo = np.maximum(0, np.floor(shifted-radius)).astype(int)
        hi = np.minimum([width,height], np.ceil(shifted+radius)).astype(int)
        if (hi > lo).all():
            perturbed.append((path, (*lo, *hi), label))
    training_crops += perturbed
expansion_report = {}
expansion_groups = {}
if args.expansion_coco:
    extra, expansion_report, expansion_groups = load_expansion(args.expansion_coco, [record[0] for record in records])
    if not extra:
        raise ValueError(f'Expansion added no eligible boxes: {expansion_report}')
    training_crops += extra
    suffix += '_expanded_' + expansion_report['fingerprint'][:12]
x, y = encode(training_crops, encoder, transform)
validation_crops = select_crops(records, validation, boxes, root)
v, t = encode(validation_crops, encoder, transform)
mean = x.mean(0)
scale = x.std(0).clip(.001 if args.unit_features else .01)
x = ((x-mean)/scale).astype(float)
v = ((v-mean)/scale).astype(float)


if args.laplace:
    suffix += "_laplace"

if args.group_feature_stats and not args.soft_feature_weight:
    parser.error("--group-feature-stats requires --soft-feature-weight")

group_by_path = {record[0]: group for record, group in zip(records, groups)}
group_by_path.update(expansion_groups)
crop_groups = [group_by_path[path] for path, _, _ in training_crops]
group_counts = Counter(crop_groups)

if args.polynomial:
    suffix += "_poly"
if args.multiscale:
    suffix += "_multiscale"

projection = None
if args.soft_feature_weight:
    stat_weights = np.array([1/group_counts[group] for group in crop_groups]) if args.group_feature_stats else np.ones(len(y))
    class_means = [np.average(x[mask], axis=0, weights=stat_weights[mask]) for mask in (y, ~y)]
    class_variances = [np.average((x[mask]-center)**2, axis=0, weights=stat_weights[mask])
                       for mask, center in zip((y, ~y), class_means)]
    separation = np.abs(class_means[0] - class_means[1])
    variance = (class_variances[0] + class_variances[1])/2
    if args.group_feature_stats:
        suffix += '_groupstats' 
    weights = (separation / np.sqrt(variance.clip(.001)) + .05) ** args.soft_feature_weight
    weights /= np.sqrt(np.mean(weights**2))
    projection = np.diag(weights)
    x = x * weights
    v = v * weights
    suffix += f'_soft{args.soft_feature_weight:g}'

if args.select_features:
    separation = np.abs(x[y].mean(axis=0) - x[~y].mean(axis=0))
    variance = (x[y].var(axis=0) + x[~y].var(axis=0))/2
    ranked = np.argsort(separation / np.sqrt(variance.clip(.001)))
    indices = ranked[-args.select_features:]
    projection = np.eye(x.shape[1], dtype=np.float32)[:, indices]
    x = x[:, indices]
    v = v[:, indices]
    suffix += f'_selected{args.select_features}'

if args.pca:
    covariance = x.T @ x
    eigenvalues, directions = np.linalg.eigh(covariance)
    projection = directions[:, -args.pca:].copy()
    if args.pca_whiten:
        variances = eigenvalues[-args.pca:] / len(x)
        projection *= np.maximum(variances, .001) ** -.25
        suffix += '_whiten'
    x = x @ projection
    v = v @ projection
    suffix += f'_pca{args.pca}'


def distance(left, right):
    return np.maximum(0, (left**2).sum(1)[:,None] + (right**2).sum(1) - 2*left@right.T)/x.shape[1]


class KernelHead(nn.Module):
    def __init__(self, width, coefficients, offset):
        super().__init__()
        for name, value in dict(mean=mean, scale=scale, support=x, coefficients=coefficients).items():
            self.register_buffer(name, torch.as_tensor(value, dtype=torch.float32))
        transform = None if projection is None else torch.as_tensor(projection, dtype=torch.float32)
        self.register_buffer('projection', transform)
        self.width = width
        self.dimension = x.shape[1]
        self.laplace = args.laplace
        self.multiscale = args.multiscale
        self.polynomial = args.polynomial
        self.offset = offset

    def forward(self, features):
        z = (features-self.mean)/self.scale
        if self.projection is not None:
            z = z @ self.projection
        if self.polynomial:
            normalized = nn.functional.normalize(z, dim=1)
            support = nn.functional.normalize(self.support, dim=1)
            kernel = (1 + normalized @ support.T / self.width).square()
            return (kernel @ self.coefficients + self.offset).unsqueeze(1)
        d = (z.square().sum(1)[:,None]+self.support.square().sum(1)-2*z@self.support.T).clamp_min(0)
        distance = d / self.dimension
        if self.laplace:
            distance = distance.sqrt()
        scaled = distance / self.width
        kernel = torch.exp(-scaled)
        if self.multiscale:
            kernel = (kernel + torch.exp(-scaled*4) + torch.exp(-scaled/4))/3
        return (kernel @ self.coefficients + self.offset).unsqueeze(1)


train_dist = distance(x,x)
val_dist = distance(v,x)
if args.laplace:
    train_dist = np.sqrt(train_dist)
    val_dist = np.sqrt(val_dist)
weight = np.ones(len(y))
if args.group_weight:
    weight = np.array([group_counts[group] ** -args.group_power for group in crop_groups])
for class_mask in (y, ~y):
    weight[class_mask] *= .5 * len(y) / weight[class_mask].sum()
target = 2*y.astype(float)-1
mixed_indices = []
if args.within_group_loss:
    group_array = np.asarray(crop_groups)
    for group in np.unique(group_array):
        indices = np.flatnonzero(group_array == group)
        if y[indices].any() and not y[indices].all():
            mixed_indices.append(indices)

def add_group_contrasts(values):
    adjusted = values.copy()
    for indices in mixed_indices:
        block = values[indices]
        adjusted[indices] += block - np.average(block, axis=0, weights=weight[indices])
    return adjusted

best = -1
winner = None
history = []
if args.polynomial:
    train_unit = x / np.linalg.norm(x, axis=1, keepdims=True).clip(.001)
    val_unit = v / np.linalg.norm(v, axis=1, keepdims=True).clip(.001)
    train_cosine = train_unit @ train_unit.T
    val_cosine = val_unit @ train_unit.T
if args.stable_selection:
    validation_groups = np.unique(groups[validation])
    group_index = {group: i for i, group in enumerate(validation_groups)}
    totals = np.zeros((len(validation_groups), 2))
    for group, label in zip(groups[validation], labels[validation]):
        totals[group_index[group], int(label)] += 1
    membership = np.eye(len(validation_groups))[
        [group_index[group_by_path[path]] for path, _, _ in validation_crops]
    ].T
    draws = np.random.default_rng(413).multinomial(
        len(validation_groups), np.ones(len(validation_groups))/len(validation_groups), size=512
    )
    sampled_totals = draws @ totals
    usable = (sampled_totals > 0).all(axis=1)
    draws = draws[usable]
    sampled_totals = sampled_totals[usable]


def fit_hinge(kernel, regularization):
    matrix = torch.as_tensor(kernel, dtype=torch.float64)
    targets = torch.as_tensor(target)
    weights = torch.as_tensor(weight)
    coeffs = torch.zeros(len(target), dtype=torch.float64, requires_grad=True)
    optimizer = torch.optim.LBFGS([coeffs], max_iter=45, line_search_fn='strong_wolfe')

    def objective():
        optimizer.zero_grad()
        fitted = matrix @ coeffs
        loss = (weights*(1-targets*fitted).clamp_min(0).square()).mean()
        loss = loss + regularization*(coeffs @ fitted)/len(target)
        loss.backward()
        return loss

    optimizer.step(objective)
    return coeffs.detach().numpy()


def radial_kernel(distances, width):
    scaled = distances / width
    kernel = np.exp(-scaled)
    if args.multiscale:
        kernel = (kernel + np.exp(-scaled*4) + np.exp(-scaled/4))/3
    return kernel


for width in (.25,.5,1.,2.,4.,8.):
    if args.polynomial:
        kernel = (1 + train_cosine/width)**2
        val_kernel = (1 + val_cosine/width)**2
    else:
        kernel = radial_kernel(train_dist, width)
        val_kernel = radial_kernel(val_dist, width)
    ridge_kernel = add_group_contrasts(kernel) if mixed_indices else kernel
    ridge_target = add_group_contrasts(target) if mixed_indices else target
    for penalty in (.01,.1,1.,10.):
        coef = fit_hinge(kernel, penalty) if args.hinge else np.linalg.solve(ridge_kernel+np.diag(penalty/weight),ridge_target)
        margins = val_kernel@coef
        thresholds = np.r_[np.nextafter(margins.max(),np.inf),np.unique(margins)]
        positive = margins[:,None]>=thresholds
        recall = (positive&t[:,None]).sum(0)/labels[validation].sum()
        specificity = (~positive&~t[:,None]).sum(0)/(~labels[validation]).sum()
        balanced = (recall+specificity)/2
        ranking = balanced
        if args.stable_selection:
            correct_pain = draws @ (membership @ (positive & t[:,None]))
            correct_no_pain = draws @ (membership @ (~positive & ~t[:,None]))
            boot = (correct_pain/sampled_totals[:,1,None] + correct_no_pain/sampled_totals[:,0,None])/2
            ranking = np.quantile(boot, .2, axis=0)
        raw_accuracy = (positive == t[:, None]).sum(axis=0) / validation.sum()
        if args.maximize_accuracy:
            ranking = raw_accuracy + balanced / (2 * validation.sum())
        if args.accuracy_floor:
            ranking = np.where(raw_accuracy >= args.accuracy_floor, ranking, -np.inf)
            if not np.isfinite(ranking).any():
                continue
        idx = int(np.argmax(ranking))
        score = float(ranking[idx])
        row = dict(width=width, penalty=penalty, validation_balanced_accuracy=float(balanced[idx]), selection_score=score, validation_accuracy=float(raw_accuracy[idx]),
                   recall=float(recall[idx]), specificity=float(specificity[idx]))
        history.append(row)
        if score > best:
            best = score
            winner = row
            model = nn.Sequential(encoder, KernelHead(width,coef,-float(thresholds[idx])))
            artifact = here/f'face_crop_loop80{suffix}.pt'
            temp = artifact.with_suffix('.tmp')
            torch.jit.trace(model.eval(),torch.zeros(1,3,224,224)).save(str(temp))
            torch.jit.load(str(temp))
            temp.replace(artifact)
        print(json.dumps(row),flush=True)
    (here/f'loop80{suffix}_validation.json').write_text(json.dumps(dict(best=winner,rounds=history,review=review_report,expansion=expansion_report),indent=2))
    if not args.full_grid and best >= .8:
        break
