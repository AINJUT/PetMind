"""Usage: python -m ml.cli {audit,train,evaluate,predict} --help."""
import argparse
import json
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description='CatFLW research landmark model (no pain inference)')
    sub = parser.add_subparsers(dest='command', required=True)
    audit = sub.add_parser('audit')
    audit.add_argument('--data', required=True)
    audit.add_argument('--out', default='artifacts/catflw')
    audit.add_argument('--seed', type=int, default=42)
    train = sub.add_parser('train')
    train.add_argument('--manifest', required=True)
    train.add_argument('--out', default='artifacts/catflw/run')
    train.add_argument('--multiscale', action='store_true', help='Use spatial multi-scale v2 features (recommended with --image-size 224)')
    train.add_argument('--epochs', type=int, default=100)
    train.add_argument('--device', default='auto', choices=['auto', 'cpu', 'mps', 'cuda'])
    train.add_argument('--batch-size', type=int, default=32)
    train.add_argument('--image-size', type=int, default=160)
    train.add_argument('--lr', type=float, default=.0002)
    train.add_argument('--patience', type=int, default=15)
    train.add_argument('--threads', type=int, default=4)
    train.add_argument('--solver', choices=['ridge','adam'], default='ridge')
    train.add_argument('--no-pretrained', action='store_true', help='Smoke test only: random frozen features')
    evaluate = sub.add_parser('evaluate')
    evaluate.add_argument('--manifest', required=True)
    evaluate.add_argument('--checkpoint', required=True)
    evaluate.add_argument('--split', choices=['val', 'test'], default='test')
    evaluate.add_argument('--device', default='cpu')
    predict = sub.add_parser('predict')
    predict.add_argument('--checkpoint', required=True)
    predict.add_argument('--image', required=True)
    predict.add_argument('--bbox', type=float, nargs=4, required=True, metavar=('X1', 'Y1', 'X2', 'Y2'))
    predict.add_argument('--out', default='artifacts/prediction.json')
    predict.add_argument('--device', default='cpu')
    args = parser.parse_args()
    if args.command == 'audit':
        from .data import audit_dataset
        result = audit_dataset(args.data, args.out, args.seed)['audit']
    elif args.command == 'train':
        from .train import train as run_train
        from .model import ARCHITECTURE, MULTISCALE_ARCHITECTURE
        result = run_train(args.manifest, args.out, args.epochs, args.device, args.batch_size,
                           args.image_size, args.lr, args.patience, args.threads, not args.no_pretrained, args.solver, MULTISCALE_ARCHITECTURE if args.multiscale else ARCHITECTURE)
    elif args.command == 'evaluate':
        from .train import evaluate as run_evaluate
        result = run_evaluate(args.manifest, args.checkpoint, args.split, args.device)
    else:
        from .data import read_image
        from .inference import LandmarkPredictor
        result = LandmarkPredictor(args.checkpoint, args.device).predict(read_image(args.image), args.bbox)
        path = Path(args.out)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(result, indent=2))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
