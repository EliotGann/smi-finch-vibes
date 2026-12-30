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


def energy_plan(**more):
    from acquire.planner import Measurement, measure

    places = [dict(id=f's{i}', holder_id='h', updated=1.0, name=f'FePS-{i}', at=(100 * i, 7)) for i in range(2)]
    ask = dict(samples=places, exposure=1, energy=dict(boundaries=[7100, 7104], steps=[1]), energy_back=False)
    plan = measure(Measurement(**dict(ask, **more)), 1e4, energy_now=7000, home=(3, 4))
    return plan, [i['args'][0] for i in plan['items'] if i['name'] == 'acquire_from_spec']


def test_energy_scans_in_one_direction_or_repeated_backwards():
    up = [7100, 7101, 7102, 7103, 7104]
    _, scans = energy_plan(energy_order='same')
    assert [s['axes'][0]['values'] for s in scans] == [up, up]
    plan, scans = energy_plan(energy_repeat=True)
    assert [s['axes'][0]['values'] for s in scans] == [up, up[::-1]] * 2
    assert [s['scan_name'] for s in scans] == ['energy_scan', 'energy_scan_back'] * 2
    assert (plan['runs'], plan['images']) == (4, 20) and any('stays at 7100 eV' in w for w in plan['warnings'])


def test_every_energy_gets_its_own_spot():
    from acquire.planner import spread

    plan, scans = energy_plan(spots=(40, 0), energy_repeat=True)
    axis, back = scans[2]['axes'][0], scans[3]['axes'][0]
    assert axis['type'] == 'energy_path' and axis['x'] == [-20, -10, 0, 10, 20] and axis['y'] == [0] * 5 and axis['center'] == [100, 7]
    assert back['x'] == axis['x'][::-1] and scans[2]['context'] == dict(piezo_x='piezo.x', piezo_y='piezo.y')
    plan, scans = energy_plan(spots=(40, 40), samples=[], here='x')
    assert scans[0]['axes'][0]['center'] == [3, 4]
    assert plan['items'][-1]['args'] == ['sample_piezo_x', 3, 'sample_piezo_y', 4]
    for count in (1, 2, 7, 80):
        if count > 1:
            spots, apart = spread(count, 200, 100)
            assert len(set(spots)) == count and max(abs(x) for x, _ in spots) <= 100 and max(abs(y) for _, y in spots) <= 50
            near = min((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 for a in spots for b in spots if a != b) ** 0.5
            assert near == pytest.approx(apart, abs=0.02)
    with pytest.raises(ValueError):
        energy_plan(spots=(0, 0))
