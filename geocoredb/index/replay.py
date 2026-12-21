"""Capture small isolated index builds, without mutating live database indexes."""
from geocoredb.index.bplus_tree import BPlusTreeIndex
from geocoredb.index.hash_index import DynamicHashIndex
from geocoredb.index.quadtree import QuadTreeIndex
from geocoredb.index.rtree_index import RTreeIndex
from geocoredb.spatial.sdo_geometry import BoundingBox, SDOGeometry


def _tree(node):
    return {'keys': list(node.keys), 'children': [] if node.is_leaf else [_tree(c) for c in node.children]}


def _boxes(node, quad=False, depth=0):
    bounds = node.bounds if quad else node.compute_mbr()
    children = (node.children or []) if quad else [e.child for e in node.entries if e.child]
    yield [bounds.min_x, bounds.min_y, bounds.max_x, bounds.max_y, depth, len(children)]
    for child in children:
        yield from _boxes(child, quad, depth + 1)


def capture(rows):
    # Alternate key ranges so insertions visit both sides of the tree.
    order = [7, 3, 11, 1, 5, 9, 13, 0, 2, 4, 6, 8, 10, 12, 14, 15]
    samples = sorted(rows, key=lambda r: r['COMPANY_ID'])[:16]
    points = [SDOGeometry.from_any(r['GEOM']).get_points()[0] for r in samples]
    if not points:
        return {'steps': []}
    xs, ys = zip(*points)
    pad = max(.001, max(max(xs)-min(xs), max(ys)-min(ys))*.09)
    bounds = BoundingBox(min(xs)-pad, min(ys)-pad, max(xs)+pad, max(ys)+pad)
    b = BPlusTreeIndex(order=4)
    h = DynamicHashIndex(initial_buckets=4)
    r = RTreeIndex(max_entries=4, min_entries=2, strategy='rstar')
    q = QuadTreeIndex(bounds=bounds, capacity=3)
    steps = []
    for idx in order:
        if idx >= len(samples):
            continue
        sample = samples[idx]
        key = sample['COMPANY_ID']
        b.insert(key, idx)
        h.insert(key, idx)
        r.insert(sample['GEOM'], idx)
        q.insert(sample['GEOM'], idx)
        steps.append({
            'id': key, 'name': sample['COMPANY_NAME'], 'point': points[idx],
            'tree': _tree(b.root), 'bSplits': b.split_count,
            'buckets': [[k for k, _ in bucket] for bucket in h.buckets],
            'rehashes': h.rehash_count, 'bucket': h._bucket_idx(key),
            'rtree': list(_boxes(r.root)), 'rSplits': r.split_count, 'reinserts': r.reinsert_count,
            'quad': list(_boxes(q.root, True)), 'qSplits': q.split_count,
        })
    return {'steps': steps, 'bounds': steps[-1]['quad'][0][:4]}
