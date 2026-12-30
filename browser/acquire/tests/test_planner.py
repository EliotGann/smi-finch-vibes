import pytest

from acquire.planner import Coverage, Draft, catalog, coverage, preview


KNOWN = {
    ('pil2M', 'radial'): (0.001368287, 0.26284436),
    ('pil900KW', 'radial'): (0.025060081, 5.271532058),
    ('pil2M', 'qx'): (0.001368287, 0.173525368),
    ('pil2M', 'qy'): (0.001368287, 0.197518921),
    ('pil900KW', 'qx'): (0.0, 3.712636668),
    ('pil900KW', 'qy'): (0.0, 4.54739394),
}


def test_planning_geometry_and_recipe():
    near = coverage(Coverage(q='saxs', saxs_distance_m=1.6))
    far = coverage(Coverage(q='saxs', saxs_distance_m=9.3))
    assert near['rows'][0]['q_high'] > far['rows'][0]['q_high']
    assert [r['axis'] for r in near['rows']] == ['radial', 'qx', 'qy']
    axes = catalog()
    recipe = Draft(name='film', exposure=0.5, heater='lakeshore', axes=[
        {'type': 'temperature', 'params': axes['temperature']['defaults']},
        {'type': 'time', 'params': {'n_frames': 4, 'period': 2}},
    ])
    result = preview(recipe)
    assert result['events'] == 12
    temperature, frames = result['item']['args'][0]['axes']
    assert temperature['heater'] == 'lakeshore' and temperature['first_soak'] == 300
    assert frames == {'type':'time', 'n_frames':4, 'period':2}


def test_invalid_grids_and_excluded_arc_are_not_queueable():
    for axis in [dict(type='energy', params={'grid':{'boundaries':[2000,25000], 'steps':[1e-6]}}),
                 dict(type='motor', params={'device':'waxs.arc', 'values':[12]})]:
        with pytest.raises(ValueError):
            preview(Draft(name='film', exposure=1, axes=[axis]))


def test_known_values_from_the_original_planner():
    rows = coverage(Coverage(waxs_tiled=True))['rows']
    found = {(r['detector'], r['axis']): (r['q_low'], r['q_high']) for r in rows}
    for key, expected in KNOWN.items():
        assert found[key] == pytest.approx(expected, rel=1e-6)


def test_energy_regions_cycles_and_nesting():
    energy = dict(type='energy', params=dict(updown=True, flux_reseek=True, grid=dict(boundaries=[2470, 2471, 2473], steps=[0.5, 1])))
    warm = dict(type='temperature', params=dict(values=[30, 60]))
    result = preview(Draft(name='film', exposure=1, geometry='reflection', align='fast_align', axes=[energy, warm]))
    spec = result['item']['args'][0]
    assert spec['axes'][0]['values'] == [2470, 2470.5, 2471, 2472, 2473, 2473, 2472, 2471, 2470.5, 2470]  # with the last boundary
    assert spec['context'] == {'flux_signal': 'xbpm2.sumX'} and spec['align'] == 'fast_align'
    assert spec['scan_name'] == 'giwaxs_Tramp_NEXAFS' and result['events'] == 20
    assert result['warnings'] == ["slow axis 'temperature' is nested inside faster axis 'energy' — it will move 20× (put slower axes outermost)"]


def test_energy_scan_of_every_sample():
    from acquire.planner import Measurement, measure

    places = [dict(id=f's{i}', holder_id='h', updated=1.0, name=f'FePS-{i}') for i in range(3)]
    ask = dict(samples=places, q='saxs', exposure=1, energy=dict(boundaries=[7050, 7100, 7124, 7200], steps=[10, 3, 20]), open_shutter=True, close_shutter=True)
    plan = measure(Measurement(**ask), 1e4, energy_now=16100)
    assert [i['name'] for i in plan['items']] == ['shopen', *['load_sample', 'acquire_from_spec'] * 3, 'shclose', 'mv']
    scans = [i['args'][0] for i in plan['items'] if i['name'] == 'acquire_from_spec']
    assert [s['name'] for s in scans] == ['FePS-0', 'FePS-1', 'FePS-2'] and all(s['md']['sample_id'] for s in scans)
    up = scans[0]['axes'][0]['values']
    assert up[0] == 7050 and up[-1] == 7200 and 7112 in up and scans[1]['axes'][0]['values'] == up[::-1]
    assert plan['items'][-1]['args'] == ['energy', 16100] and 'Go back to 16100 eV' in plan['steps']
    assert plan['images'] == 3 * len(up) and plan['seconds'] == plan['images'] * 3
    stay = measure(Measurement(**dict(ask, energy_back=False, samples=places[:2])), 1e4, energy_now=16100)
    assert stay['items'][-1]['name'] == 'shclose' and any('stays at 7050 eV' in w for w in stay['warnings'])
    with pytest.raises(ValueError, match='at most 500'):
        measure(Measurement(**dict(ask, energy=dict(boundaries=[7000, 7200], steps=[0.1]))), 1e4, energy_now=16100)
