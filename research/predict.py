"""Offline research inference after training on real FGS annotations."""
import argparse
import json
from pathlib import Path

from .pain_training import predict_research


def main():
    parser = argparse.ArgumentParser(description='Offline FGS research prediction, never deployed to the webpage')
    parser.add_argument('--model',required=True)
    parser.add_argument('--landmarks',required=True,help='JSON output of ml.cli predict')
    parser.add_argument('--out',default='artifacts/pain-research/prediction.json')
    args = parser.parse_args()
    try:
        payload = json.loads(Path(args.landmarks).read_text())
        result = predict_research(args.model,payload['landmarks'],payload['bbox'])
        out = Path(args.out); out.parent.mkdir(parents=True,exist_ok=True)
        out.write_text(json.dumps(result,ensure_ascii=False,indent=2))
        print(json.dumps(result,ensure_ascii=False,indent=2))
    except (ValueError,KeyError,OSError) as exc:
        parser.exit(2,f'No clinical pain assessment produced: {exc}\n')


if __name__ == '__main__':
    main()
