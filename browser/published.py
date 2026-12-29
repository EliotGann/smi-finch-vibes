"""Browse only committed SMI publications, using the workstation user's catalog."""

from time import sleep

import numpy as np
import science
from tiled.queries import Key


def _snapshots(scan, uid):
    """A revision is published only if it was once the active revision."""
    metadata = scan.metadata
    if metadata.get('source_uid') != uid or metadata.get('source_catalog') != 'smi/migration':
        return []
    snapshots = [metadata]
    if len(scan) > 1:
        history = sorted(scan.metadata_revisions[:], key=lambda r: r['revision_number'], reverse=True)
        snapshots.extend(entry['attributes']['metadata'] for entry in history)
    seen = set()
    published = []
    for snapshot in snapshots:
        revision = snapshot.get('active_revision')
        if revision and revision not in seen and snapshot.get('source_uid') == uid:
            published.append(snapshot)
            seen.add(revision)
    return published


def revisions(catalog, uid):
    processed = catalog.parent['processed']
    rows = []
    matches = processed.search_deep(Key('source_uid') == uid, max_depth=2)
    for i, (path, scan) in enumerate(matches.items()):
        if i:
            sleep(0.1)
        if path[-1] == uid:
            for meta in _snapshots(scan, uid):
                rows.append(dict(group=list(path[:-1]), revision=meta['active_revision'], timestamp=meta['upload_timestamp']))
    return sorted(rows, key=lambda row: row['timestamp'], reverse=True)


def _revision(catalog, uid, group, revision):
    if not isinstance(group, list) or len(group) > 1:
        raise ValueError('Invalid processed group')
    group = [science.key(part) for part in group]
    scan = catalog.parent[('processed', *group, uid)]
    meta = next((m for m in _snapshots(scan, uid) if m['active_revision'] == revision), None)
    if meta is None:
        raise ValueError('Revision was not published for this scan')
    return scan[revision], meta


def _frames(ds, field):
    array = ds[field]
    return array.shape[array.dims.index('frame')]


def _read(ds, field, axes, frame=None, strides=None):
    """Slice the stored frame dimension before transfer; return named axes in viewer order."""
    array = ds[field]
    dims = list(array.dims)
    index = [slice(None, None, (strides or {}).get(dim)) for dim in dims]
    if frame is not None:
        pos = dims.index('frame')
        index[pos] = frame
        dims.pop(pos)
    if sorted(dims) != sorted(axes):
        raise ValueError(f'Unexpected dimensions for published {field}: {dims}')
    return np.asarray(array.read(slice=tuple(index))).transpose([dims.index(d) for d in axes])


def _map(ds, name, frame, preview):
    field, vertical = ('I', 'frame') if name == 'q / frame' else ('intensity', 'chi')
    array = ds[field]
    sizes = dict(zip(array.dims, array.shape))
    strides = {d: max(1, (sizes[d] + limit - 1) // limit)
               for d, limit in [('q', 512), (vertical, 384)]} if preview else {}
    image = _read(ds, field, (vertical, 'q'), frame, strides)
    def coord(dim):
        step = slice(None, None, strides.get(dim))
        if dim == 'frame' and dim not in ds:
            return np.arange(0, sizes[dim], step.step or 1)
        return ds[dim].read(slice=step)
    return image, coord('q'), coord(vertical)


def _maps(node, stack, detectors, frame):
    if frame is not None and detectors:
        return {name: (ds, frame) for name, ds in detectors.items()}
    maps = {}
    if 'merged_qchi' in node:
        maps['q / chi'] = (node['merged_qchi'], None)
    if stack is not None:
        maps['q / frame'] = (stack, None)
    return maps


def _selection(node, frame):
    stack = node['per_frame_iq'] if 'per_frame_iq' in node else None
    detectors = dict(node['per_frame_qchi'].items()) if 'per_frame_qchi' in node else {}
    lengths = [_frames(ds, 'intensity') for ds in detectors.values()]
    if stack is not None:
        lengths.append(_frames(stack, 'I'))
    frames = min(lengths, default=0)
    if frame is not None and (type(frame) is not int or not 0 <= frame < frames):
        raise ValueError('Frame outside this revision')
    return stack, detectors, frames


def profile(catalog, uid, data):
    node, _ = _revision(catalog, uid, data['group'], data['revision'])
    frame, name = data.get('frame'), data['name']
    stack, detectors, _ = _selection(node, frame)
    maps = _maps(node, stack, detectors, frame)
    if name not in maps:
        raise ValueError('Map unavailable in this revision')
    ds, index = maps[name]
    return science.map_profile(*_map(ds, name, index, preview=False), data)


def products(catalog, uid, group, revision, frame):
    node, meta = _revision(catalog, uid, group, revision)
    keys = list(node)
    stack, detectors, frames = _selection(node, frame)
    iq = node['merged_iq'] if frame is None else stack
    curves = {}
    if iq is not None:
        q = iq['q'].read()
        curves = {k: dict(x=q, y=_read(iq, k, ('q',), frame)) for k in ('I', 'saxs_I', 'waxs_I') if k in iq}
    maps = {name: science.image_data(*_map(ds, name, index, preview=True))
            for name, (ds, index) in _maps(node, stack, detectors, frame).items()}
    return dict(curves=curves, maps=maps, derived={}, frames=frames, map_frames=bool(detectors),
                products=keys, metadata=dict(meta))
