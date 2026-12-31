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

    plan, scans = energy_plan(spots=(40, 0))
    axis = scans[1]['spots']
    assert axis['x'] == [-20, -10, 0, 10, 20] and axis['y'] == [0] * 5 and axis['center'] == [100, 7]
    assert scans[1]['context'] == dict(piezo_x='piezo.x', piezo_y='piezo.y')
    plan, scans = energy_plan(spots=(40, 40), samples=[], here='x')
    assert scans[0]['spots']['center'] == [3, 4]
    assert plan['items'][-1]['args'] == [dict(piezo_x=3, piezo_y=4)]
    for count in (1, 2, 7, 80):
        if count > 1:
            spots, apart = spread(count, 200, 100)
            assert len(set(spots)) == count and max(abs(x) for x, _ in spots) <= 100 and max(abs(y) for _, y in spots) <= 50
            near = min((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 for a in spots for b in spots if a != b) ** 0.5
            assert near == pytest.approx(apart, abs=0.02)
    with pytest.raises(ValueError):
        energy_plan(spots=(0, 0))


def films(count=2, **more):
    from acquire.planner import Measurement, measure

    places = [dict(id=f's{i}', holder_id='h', updated=1.0, name=f'film{i}', at=(1000 * i, 7)) for i in range(count)]
    known = {k: more.pop(k) for k in ('aligned', 'phi_now', 'home', 'limits', 'used') if k in more}
    plan = measure(Measurement(**dict(dict(samples=places, exposure=1), **more)), 1e4, energy_now=16100, **known)
    return plan, [i['args'][0] for i in plan['items'] if i['name'] == 'acquire_from_spec']


def test_grazing_films_are_aligned_and_every_image_gets_a_spot():
    plan, scans = films(3, arc=[0, 20], incidence=[0.1, 0.2, 0.3], align=dict(when='missing', angle=0.12), spots=(1000, 0), aligned={'s1'})
    assert [i['name'] for i in plan['items']] == ['align_sample', 'acquire_from_spec', 'load_sample', 'acquire_from_spec', 'align_sample', 'acquire_from_spec']
    assert plan['items'][0]['args'] == ['h', 's0', 1.0, 1e4, 'alignment_gisaxs', 0.12, '', True, False]
    assert scans[0]['if_aligned'] is True and scans[0]['geometry'] == 'reflection' and [a['type'] for a in scans[0]['axes']] == ['motor', 'incidence']
    assert scans[2]['spots'] == dict(x=[-500, -300, -100, 100, 300, 500], center=[2000, 7]) and scans[2]['context'] == dict(piezo_x='piezo.x')
    assert plan['images'] == 18 and plan['seconds'] == 18 + 2 * 90
    hexa, scans = films(1, incidence=[0.1], align=dict(routine='alignement_gisaxs_hex'))
    assert scans[0]['context'] == dict(th_axis='stage.th')


def test_all_samples_at_one_arc_angle_and_temperature_before_the_next():
    plan, scans = films(2, arc=[0, 20], arc_last=True, temperatures=[30, 60, 30], incidence=[0.2], align=dict(when='temperature'))
    seen = [(s['axes'][0]['values'][0], s['axes'][1]['values'][0], s['name']) for s in scans]
    assert seen[:5] == [(30, 0, 'film0'), (30, 0, 'film1'), (30, 20, 'film1'), (30, 20, 'film0'), (60, 20, 'film0')] and len(seen) == 12
    assert [i['name'] for i in plan['items']].count('align_sample') == 6
    assert [s['axes'][0]['soak'] for s in scans] == [0] * 12  # the alignment waited already
    assert [i['args'][8:] for i in plan['items'] if i['name'] == 'align_sample'][:3] == [[False, 30, 60], [False], [False, 60, 60]]


def test_a_rotation_series_with_references_and_background():
    plan, scans = films(1, rotation=dict(start=-60, stop=60, step=1, reference=0), background=(0, 1000), phi_now=1.5, suffix='_run2')
    assert [s['name'] for s in scans] == ['film0_run2', 'film0_run2_bkg']
    phi = scans[0]['axes'][0]
    assert phi['device'] == 'stage.phi' and len(phi['values']) == 123 and phi['values'][:3] == [0, -60, -59] and phi['values'][-2:] == [60, 0]
    beside = scans[1]['axes'][1]
    assert (beside['x'], beside['y'], beside['center']) == ([0], [1007], [0, 7]) and scans[1]['md']['background'] is True
    assert plan['items'][-1] == dict(item_type='plan', name='move_stages', args=[dict(stage_phi=1.5)])


def test_maps_and_series_in_time():
    _, scans = films(2, pattern=dict(width=200, height=100, nx=3, ny=2), series=dict(count=10, every=5))
    grid, time = scans[1]['axes']
    assert (grid['x'], grid['y'], grid['center']) == ([900, 1000, 1100], [-43, 57], [1000, 7]) and time == dict(type='time', n_frames=10, period=0, every=5)


def test_energies_inside_other_changes_run_back_every_other_time():
    _, scans = films(2, arc=[0, 20], energy=dict(boundaries=[7100, 7102], steps=[1]), energy_back=False)
    assert scans[0]['axes'][1]['snake'] is True
    _, scans = films(1, energy=dict(boundaries=[7100, 7102], steps=[1]), energy_back=False)
    assert 'snake' not in scans[0]['axes'][0]


@pytest.mark.parametrize('more', [
    dict(samples=[], here='x', incidence=[0.1]), dict(pattern=dict(width=9, nx=3), spots=(9, 9)), dict(pattern=dict()),
    dict(rotation=dict(start=0, stop=90, step=1)), dict(rotation=dict(start=0, stop=180, step=0.01), phi_now=0),
    dict(series=dict(count=20000), pattern=dict(width=9, nx=3)), dict(suffix='a b'), dict(temperatures=[30, 30])])
def test_combinations_that_make_no_sense_are_refused(more):
    with pytest.raises(ValueError):
        films(**more)


def test_several_bars_one_after_the_other():
    from acquire.planner import Measurement, measure_bars

    places = [dict(id=f's{i}', holder_id='ab'[i % 2], updated=1.0, name=f'film{i}', at=(i, 7)) for i in range(4)]
    ask = Measurement(samples=places, exposure=1, open_shutter=True, close_shutter=True)
    known = dict(mounted='b', bars=dict(a='Bar A', b='Bar B'), energy_now=16100)
    plan = measure_bars(ask, 1e4, {'s1': 'pass-2'}, 'pass-1', **known)
    names = [i['name'] for i in plan['items']]
    one = ['shopen', 'load_sample', 'acquire_from_spec', 'load_sample', 'acquire_from_spec', 'shclose']
    assert names == [*one, 'queue_stop', *one] and [i['args'][1] for i in plan['items'] if i['name'] == 'load_sample'] == ['s1', 's3', 's0', 's2']
    assert plan['items'][6]['item_type'] == 'instruction' and any('Put Bar A on the stage' in s for s in plan['steps'])
    assert (plan['runs'], plan['images'], plan['bars']) == (4, 4, 2)
    plan = measure_bars(ask, 1e4, exchange=True, **known)
    assert plan['items'][6] == dict(item_type='plan', name='exchange_holder', args=['a'])
    alone = measure_bars(ask.model_copy(update=dict(samples=ask.samples[:1])), 1e4, **known)
    assert alone['items'][0]['name'] == 'queue_stop'
    assert 'bars' not in measure_bars(ask.model_copy(update=dict(samples=ask.samples[1:2])), 1e4, **known)


def test_a_queue_for_another_bar_does_not_start():
    from acquire.service import Acquisition

    holders = dict(mounted='b', names=dict(a='Bar A', b='Bar B'))
    go = lambda h: dict(name='load_sample', holder_id=h)
    assert 'on Bar A. Bar B is on the stage' in Acquisition.other_bar([dict(name='shopen'), go('a')], holders)
    for fine in ([go('b'), go('a')], [dict(name='queue_stop'), go('a')], [dict(name='exchange_holder'), go('a')], []):
        assert Acquisition.other_bar(fine, holders) == ''


def test_a_turned_plate_from_three_corners():
    from acquire.fill_bar import propose

    turn = lambda r, c: dict(frame='lab', piezo_x=100.0 + 4500 * c - 30 * r, piezo_y=7.0 + 30 * c + 4500 * r, piezo_z=5.0, stage_x=1.0, stage_y=2.0, stage_z=0.0)
    wells = [dict(id=f'{r}{c}', name=f'{"ABCD"[r]}{c + 1:02d}', md={}) for r in range(4) for c in range(6)]
    for s, at in ((wells[0], (0, 0)), (wells[5], (0, 5))):
        s['nominal'] = turn(*at)
    with pytest.raises(ValueError, match='not in one line'):
        propose(wells, slot='')
    wells[18]['nominal'] = turn(3, 0)
    plan = propose(wells, slot='', limits=dict(piezo_x=(-5000, 20000)))
    assert len(plan['rows']) == 21 and plan['pitch']['piezo_x'] == [4500, -30] and plan['miss'] == 0
    row = next(r for r in plan['rows'] if r['name'] == 'C04')
    assert (row['pose']['piezo_x'], row['pose']['piezo_y']) == (13540, 9097) and row['ok']
    assert sum(not r['ok'] for r in plan['rows']) == 3  # B6, C6 and D6 lie beyond the limit


def test_no_spot_twice_when_the_temperature_changes():
    plan, scans = films(2, temperatures=[30, 60], spots=(0, 300), series=dict(count=2), heater_off=True)
    ys = [y for s in scans if s['name'] == 'film0' for y in s['spots']['y']]
    assert len(set(ys)) == 4 and [i['name'] for i in plan['items']][-1] == 'linkam_off'
    _, scans = films(1, temperatures=[30, 60, 30], pattern=dict(height=90, ny=2), creep=(0, 20))
    assert [s['axes'][1]['y'] for s in scans] == [[-38, 52], [-18, 72], [2, 92]]
    _, scans = films(2, arc=[0, 20], arc_last=True, spots=(100, 0))
    assert sorted(s['spots']['x'][0] for s in scans if s['name'] == 'film1') == [-50, 50]


def test_the_other_way_round_is_said():
    plan, _ = films(2, arc=[20, 0])
    assert 'arc 20°, 0°' in plan['steps'][0] and '0°, 20° (the other way round)' in plan['steps'][1] and any('one order for all' in n for n in plan['notes'])


def test_no_saxs_in_the_shadow_when_every_angle_is_a_round_of_its_own():
    _, scans = films(1, arc=[0, 20], arc_last=True)
    assert [s['detectors'] for s in scans] == [['pil900KW'], ['pil2M', 'pil900KW']]
    plan, scans = films(1, arc=[0, 20])
    assert scans[0]['detectors'] == ['pil2M', 'pil900KW'] and any('larger angles' in n for n in plan['notes'])


def test_films_are_only_spread_along_the_surface():
    for more in (dict(offset=(0, 5)), dict(background=(0, 100)), dict(spots=(100, 100)), dict(pattern=dict(height=10, ny=2))):
        with pytest.raises(ValueError, match='only go along X'):
            films(1, incidence=[0.1], **more)


def test_a_scan_back_gets_spots_of_its_own():
    _, scans = films(2, energy=dict(boundaries=[7100, 7104], steps=[1]), energy_repeat=True, energy_back=False, spots=(900, 0))
    there, back = (s['spots']['x'] for s in scans[2:])
    assert len({*there, *back}) == 10 and there[0] == -450 and back[-1] == 450


def test_one_temperature_can_wait_longer_and_places_can_be_moved():
    plan, scans = films(1, temperatures=[25, 50, 38], soaks=[60, 1800, 60], offset=(30, 0))
    assert [s['axes'][0]['soak'] for s in scans] == [60, 1800, 60] and plan['seconds'] == 1923
    assert (scans[0]['axes'][1]['x'], scans[0]['axes'][1]['center']) == ([30], [30, 7])
    with pytest.raises(ValueError, match='each temperature'):
        films(1, temperatures=[25, 50], soaks=[60])


def test_each_fibre_has_its_own_line_and_each_die_its_own_zero():
    from acquire.planner import Measurement, measure

    places = [dict(id=f's{i}', holder_id='h', updated=1.0, name=f'F{i}', at=(0, 100), **own) for i, own in enumerate((dict(), dict(pattern=dict(height=100, ny=11), turn=-2, exposure=3)))]
    plan = measure(Measurement(samples=places, exposure=1, pattern=dict(height=20, ny=3), rotation=dict(start=-1, stop=1, step=1, reference=0)), 1e4, phi_now=0)
    a, b = (i['args'][0] for i in plan['items'] if i['name'] == 'acquire_from_spec')
    assert a['axes'][1]['y'] == [90, 100, 110] and len(b['axes'][1]['y']) == 11 and b['axes'][1]['y'][0] == 50 and b['exposure_s'] == 3
    assert a['axes'][0]['values'] == [0, -1, 0, 1, 0] and b['axes'][0]['values'] == [-2, -3, -2, -1, -2]
    assert plan['images'] == 15 + 55 and plan['seconds'] == 15 + 165 and any('1 of 2 samples have settings of their own' in n for n in plan['notes'])


def test_the_plan_shows_how_images_are_named():
    plan, _ = films(1, arc=[0, 20], incidence=[0.1, 0.2], pattern=dict(width=100, nx=3), suffix='_run2')
    assert 'The images are named like film0_run2_16100.00eV_wa00.0_ai0.100_x-50.' in plan['notes']


def test_a_line_can_start_at_the_saved_position_and_stays_within_reach():
    _, scans = films(1, pattern=dict(height=100, ny=3, start='down'))
    assert scans[0]['axes'][0]['y'] == [7, -43, -93]
    with pytest.raises(ValueError, match='film1 would be measured at X from 2000 to 2000'):
        films(2, offset=(1000, 0), limits=dict(piezo_x=(-65000, 1500)))
    films(2, limits=dict(piezo_x=(-65000, 1500)))
    plan, scans = films(2, samples=[dict(id='a', holder_id='h', updated=1.0, name='die', at=(0, 0), offset=(-1000, 0))])
    assert scans[0]['axes'][0]['x'] == [-1000] and '-1000 µm in X' in plan['steps'][0]


def test_new_spots_avoid_those_of_earlier_scans():
    from acquire.planner import used_places

    ask = dict(series=dict(count=5), spots=(400, 0), condition='-0.5 V')
    first, scans = films(1, **ask)
    used = used_places([*first['items'], dict(name='count', args=[['pil2M']]), {}])
    assert len(used['s0']) == 5 and scans[0]['md']['condition'] == '-0.5 V'
    plan, again = films(1, used=used, **ask)
    old, new = (s['spots']['center'][0] for s in (scans[0], again[0]))
    assert new - old == 50 and any('at least 50 µm from the earlier ones' in n for n in plan['notes'])
    third, last = films(1, used=used_places([*first['items'], *plan['items']]), **ask)
    assert last[0]['spots']['center'][0] - old in (25, 75) and not any('earlier ones' in n for n in first['notes'])


def test_a_picture_of_each_sample_and_saxs_only_where_asked():
    plan, scans = films(2, arc=[20, 40], arc_last=True, saxs_from=40, pictures=True)
    assert [i['name'] for i in plan['items']][:3] == ['load_sample', 'camera_snapshot', 'acquire_from_spec']
    shots = [i for i in plan['items'] if i['name'] == 'camera_snapshot']
    assert len(shots) == 2 and shots[1]['kwargs']['md']['sample_name'] == 'film1'
    assert [len(s['detectors']) for s in scans] == [1, 1, 2, 2]


def test_waiting_scans_follow_a_shifted_bar_and_a_confirmed_position():
    from acquire.planner import follow

    plan, scans = films(2, pattern=dict(width=20, nx=3), background=(0, 100))
    waiting = [dict(i, item_uid=str(n), user='x') for n, i in enumerate(plan['items'])]
    same = {f's{i}': ('h', 1.0, (1000 * i, 7)) for i in range(2)}
    assert follow(waiting, same)[1:] == (None, 0)
    fresh, first, changed = follow(waiting, {'s0': ('h', 1.0, (0, 7)), 's1': ('h', 2.0, (1300, 7))})
    assert (first, changed) == (3, 2) and fresh[3]['args'][:3] == ['h', 's1', 2.0] and 'item_uid' not in fresh[3]
    grid, beside = (fresh[n]['args'][0]['axes'][0] for n in (4, 5))
    assert (grid['x'], grid['center']) == ([1290, 1300, 1310], [1300, 7]) and (beside['x'][1], beside['y'] if 'y' in beside else None, beside['center']) == (1300, None, [1300, 107])
    assert waiting[4]['args'][0]['axes'][0]['center'] == [1000, 7]
    assert follow([dict(i, item_uid='0') for i in fresh], {'s0': ('h', 1.0, (0, 7)), 's1': ('h', 2.0, (1300, 7))})[1] is None
    assert follow(waiting, {'s1': ('other', 2.0, (1300, 7))})[0][3]['args'][2] == 1.0


def test_quick_scans_of_samples_follow_too():
    from acquire.planner import Quick, follow, quick

    sample = dict(id='s', holder_id='h', updated=1.0, name='film', at=(100, 7))
    for kind, args in (('grid', ['sample_piezo_y', 2, 12, 5, 'sample_piezo_x', 145, 155, 5]), ('line_x', ['sample_piezo_x', 145, 155, 'sample_piezo_y', 7, 7])):
        items = quick(Quick(kind=kind, where='samples', samples=[sample], width=10, height=10), 1e4)
        fresh, first, scans = follow(items, dict(s=('h', 2.0, (150, 7))))
        assert first == 0 and scans == 1 and fresh[1]['args'][1:] == args
