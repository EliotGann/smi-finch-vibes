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
    assert spec['axes'][0]['values'] == [2470, 2470.5, 2471, 2472, 2472, 2471, 2470.5, 2470]
    assert spec['context'] == {'flux_signal': 'xbpm2.sumX'} and spec['align'] == 'fast_align'
    assert spec['scan_name'] == 'giwaxs_Tramp_NEXAFS' and result['events'] == 16
    assert result['warnings'] == ["slow axis 'temperature' is nested inside faster axis 'energy' — it will move 16× (put slower axes outermost)"]
