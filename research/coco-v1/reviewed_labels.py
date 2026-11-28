"""Apply human review decisions to exact training crops."""
import hashlib
import json


def apply_reviews(path, root, crops):
    raw = path.read_bytes()
    rows = json.loads(raw)
    if not isinstance(rows, list) or not rows:
        raise ValueError('The review export must contain at least one decision')
    allowed = {(image.relative_to(root).as_posix(), tuple(box)): label
               for image, box, label in crops}
    reviews = {}
    for row in rows:
        image, box, label = row['image'], row['box'], row['label']
        key = image, tuple(box)
        if key not in allowed or key in reviews:
            raise ValueError(f'Unknown or repeated training crop: {key}')
        if label not in {'pain', 'no_pain', 'uncertain'}:
            raise ValueError(f'Invalid reviewed label: {label}')
        reviews[key] = label

    result = []
    changed = excluded = 0
    for image, box, label in crops:
        key = image.relative_to(root).as_posix(), tuple(box)
        reviewed = reviews.get(key, label)
        if reviewed == 'uncertain':
            excluded += 1
            continue
        changed += reviewed != label
        result.append((image, box, reviewed))
    return result, dict(review_sha256=hashlib.sha256(raw).hexdigest(),
                        reviewed=len(reviews), changed=changed, excluded=excluded)
