"""Design 09: surface paint colours regions of a part without new geometry."""

import numpy as np
import pytest

from spritekiln import pipeline
from spritekiln import spec as S
from spritekiln.pixelize import hx
from spritekiln.rig import rest_env

SPEC = """spritekiln: 1
name: painted
kind: character
size: 48
directions: 8
camera: {pitch: 38, scale: 0.05, center: [0, 0.7, 0]}
shadow: null
ramps:
  stone: ["#14121c", "#3a3f52", "#6b7390", "#a7b0c8", "#e6ebf5"]
  red: ["#2a0a10", "#7a1a28", "#c0303a", "#f06070"]
  glow: ["#2a0a00", "#ff5a1f", "#ffb070"]
materials:
  stone: {ramp: stone}
  red: {ramp: red}
  glow: {ramp: glow, emissive: true, band: 2}
bones:
  hips: {parent: root, pos: [0, 0.5, 0]}
  shoulder_L: {parent: hips, pos: [0.3, 0.3, 0]}
parts:
  column:
    material: stone
    space: hips
    prims: [{cylinder: {a: [0, -0.4, 0], b: [0, 0.6, 0], r: 0.18}}]
    paint:
%s
  arm_L:
    material: stone
    space: shoulder_L
    prims: [{sphere: {c: [0, 0, 0], r: 0.14}}]
    paint:
      - material: red
        prims: [{box: {c: [0.1, 0, 0], half: [0.06, 0.2, 0.2]}}]
"""
BANDS = """      - material: red
        stripes: {axis: y, at: [-0.1, 0.3], width: 0.1}"""


def _spec(tmp_path, layers=BANDS):
    p = tmp_path / 'painted.yaml'
    p.write_text(SPEC % layers, encoding='utf-8')
    return S.load(str(p))


def _frame(spec, yaw):
    return pipeline.render_frame(spec, rest_env(spec, yaw), yaw)


def _color_rows(spec, img, material):
    cols = {tuple(hx(c)) for c in spec['materials'][material]['colors']}
    m = np.array([[tuple(px[:3]) in cols and px[3] == 255 for px in row] for row in img])
    return m


def test_bands_stay_at_the_same_height_in_every_direction(tmp_path):
    spec = _spec(tmp_path)
    rows = []
    for _, yaw in spec['directions']:
        gb = pipeline.render_buffers(spec, rest_env(spec, yaw), yaw)[0]
        rows.append(set(np.nonzero((gb.paint == 0).any(1))[0]))  # layer 0: the column's bands
    assert rows[0] and all(r == rows[0] for r in rows)  # a band around a vertical column: same rows from all sides


def test_painting_adds_no_part(tmp_path):
    spec = _spec(tmp_path)
    assert {g.name for g in pipeline.render_buffers(spec, rest_env(spec, 0.0), 0.0)[1]} == {'column', 'arm_L', 'arm_R'}
    assert _frame(spec, 0.0).materials.get('red', 0) > 10


def test_paint_on_a_mirrored_part_is_mirrored(tmp_path):
    spec = _spec(tmp_path)
    gb = pipeline.render_buffers(spec, rest_env(spec, 0.0), 0.0)[0]
    painted_arms = gb.paint >= 1  # layer 0 is the column's, 1 and 2 the arms'
    assert painted_arms.any() and np.array_equal(painted_arms, painted_arms[:, ::-1])


@pytest.mark.parametrize(
    'layers',
    [
        '      - material: red\n        grid: {axes: [x, y], spacing: [0.12, 0.12], r: 0.03}',
        '      - material: red\n        spots: {scale: 0.08, density: 0.4, seed: 3}',
        '      - material: red\n        checker: {size: 0.12}',
        '      - material: red\n        rings: {axis: z, period: 0.2, width: 0.08}',
        '      - material: red\n        stripes: {axis: y, period: 0.2, width: 0.08}\n        edge: true',
    ],
    ids=['grid', 'spots', 'checker', 'rings', 'stripes with edge'],
)
def test_patterns_paint_part_of_the_surface(tmp_path, layers):
    spec = _spec(tmp_path, layers)
    counts = _frame(spec, 0.0).materials
    assert counts.get('red', 0) > 10 and counts.get('stone', 0) > 10


def test_emissive_paint_glows_in_the_emissive_map(tmp_path):
    spec = _spec(tmp_path, '      - material: glow\n        stripes: {axis: y, at: [0.1], width: 0.1}')
    assert (_frame(spec, 0.0).emissive[..., 3] > 0).sum() > 5


BAND = '  band:\n    material: red\n    space: hips\n    prims: [{box: {c: [0, 0.1, 0], half: [0.4, 0.15, 0.4]}}]\n'
BAND_C, BAND_HALF = np.array([0.0, 0.1, 0.0]), np.array([0.4, 0.15, 0.4])  # in the column's space (hips)


def _within_spec(tmp_path, pattern, within='[band]'):
    layer = f'      - material: red\n        {pattern}\n'
    if within is not None:
        layer += f'        within: {within}\n'
    p = tmp_path / 'within.yaml'
    p.write_text((SPEC % layer.rstrip('\n')) + BAND, encoding='utf-8')
    return S.load(str(p))


def _column_points(spec):
    """Random model-space points and their coordinates in the column's space, plus the column's first layer."""
    from spritekiln.rig import build

    g = next(g for g in build(spec, rest_env(spec, 0.0))[0] if g.name == 'column')
    o, R, s = g.frame
    P = np.random.default_rng(0).uniform(-0.7, 0.7, (6000, 3))
    return P, ((P - o) @ R) / s, g.paint[0]


def _assert_limited_to_band(tmp_path, pattern):
    spec = _within_spec(tmp_path, pattern)
    P, q, limited = _column_points(spec)
    plain = _column_points(_within_spec(tmp_path, pattern, None))[2].mask(P, q)
    inside = (np.abs(q - BAND_C) <= BAND_HALF).all(1)
    got = limited.mask(P, q)
    assert plain[inside].any() and plain[~inside].any()  # the pattern alone covers both sides of the border
    assert got[inside].any()  # still painted inside
    assert not got[~inside].any()  # and nothing outside the parts named in `within`
    assert np.array_equal(got, plain & inside)  # cut at the border, not shifted


def test_within_prims_layer(tmp_path):
    _assert_limited_to_band(tmp_path, 'prims: [{sphere: {c: [0, 0.1, 0], r: 0.45}}]')


def test_within_stripes(tmp_path):
    _assert_limited_to_band(tmp_path, 'stripes: {axis: y, period: 0.1, width: 0.05}')


def test_within_rings(tmp_path):
    _assert_limited_to_band(tmp_path, 'rings: {axis: y, period: 0.2, width: 0.1}')


def test_within_grid(tmp_path):
    _assert_limited_to_band(tmp_path, 'grid: {axes: [x, z], spacing: [0.12, 0.12], r: 0.04}')


def test_within_spots(tmp_path):
    _assert_limited_to_band(tmp_path, 'spots: {scale: 0.1, density: 0.5, seed: 2}')


def test_within_checker(tmp_path):
    _assert_limited_to_band(tmp_path, 'checker: {size: 0.1}')


def test_no_within_is_the_bare_pattern(tmp_path, monkeypatch):
    from spritekiln import paint, rig

    calls = []
    real = rig._within
    monkeypatch.setattr(rig, '_within', lambda *a, **k: calls.append(1) or real(*a, **k))
    P, q, layer = _column_points(_within_spec(tmp_path, 'checker: {size: 0.1}', None))
    assert not calls  # a layer without `within` never builds a volume
    assert np.array_equal(layer.mask(P, q), paint.checker(0.1)(P, q))


BOX = '{box: {c: [0, 0.1, 0], half: [0.4, 0.15, 0.4]}}'  # the BAND part's box, in the column's space
BOX_UP = '{box: {c: [0, -0.3, 0], half: [0.4, 0.1, 0.4]}}'  # disjoint from BOX, still on the column


def test_within_inline_box_equals_a_volume_only_part(tmp_path):
    pattern = 'checker: {size: 0.1}'
    P, q, got = _column_points(_within_spec(tmp_path, pattern, f'[{BOX}]'))
    by_part = _column_points(_within_spec(tmp_path, pattern, '[band]'))[2].mask(P, q)
    plain = _column_points(_within_spec(tmp_path, pattern, None))[2].mask(P, q)
    inside = (np.abs(q - BAND_C) <= BAND_HALF).all(1)
    got = got.mask(P, q)
    assert plain[inside].any() and plain[~inside].any()
    assert got[inside].any()  # the inline volume is not dropped
    assert not got[~inside].any()
    assert np.array_equal(got, by_part)


def test_within_mixes_part_names_and_inline_prims_as_a_union(tmp_path):
    spec_text = SPEC % '      - material: red\n        checker: {size: 0.1}\n        within: [band, %s]' % BOX_UP
    p = tmp_path / 'union.yaml'
    p.write_text(spec_text + BAND, encoding='utf-8')
    P, q, layer = _column_points(S.load(str(p)))
    got = layer.mask(P, q)
    plain = _column_points(_within_spec(tmp_path, 'checker: {size: 0.1}', None))[2].mask(P, q)
    in_part = (np.abs(q - BAND_C) <= BAND_HALF).all(1)
    in_box = (np.abs(q - np.array([0.0, -0.3, 0.0])) <= np.array([0.4, 0.1, 0.4])).all(1)
    assert not (in_part & in_box).any()  # the two volumes are disjoint
    assert (plain & in_part).any() and (plain & in_box).any()
    assert got[in_part].any() and got[in_box].any()  # one item alone would not paint both
    assert np.array_equal(got, plain & (in_part | in_box))


def _layers_spec(tmp_path, withins, band=BAND, channels=None):
    """The column painted by one checker layer per `within` list, plus a `band` volume-only part."""
    layers = '\n'.join(f'      - material: red\n        checker: {{size: 0.1}}\n        within: {w}' for w in withins)
    text = SPEC % layers + band
    if channels:
        text = text.replace('shadow: null', f'shadow: null\nchannels: {channels}')
    p = tmp_path / 'layers.yaml'
    p.write_text(text, encoding='utf-8')
    return S.load(str(p))


def _column_layers(spec, env=None):
    from spritekiln.rig import build

    g = next(g for g in build(spec, env or rest_env(spec, 0.0))[0] if g.name == 'column')
    o, R, s = g.frame
    P = np.random.default_rng(0).uniform(-0.7, 0.7, (6000, 3))
    q = ((P - o) @ R) / s
    return P, q, g.paint


def test_two_layers_citing_a_part_build_its_prims_once_per_pose(tmp_path, monkeypatch):
    from spritekiln import rig
    from spritekiln.rig import build

    spec = _layers_spec(tmp_path, ['[band]', f'[band, {BOX_UP}]'])
    real = rig._prims
    built = []

    def counting(ctx, part_name, part, space, m, prim_list, where_base):
        if '.within[band].prims' in where_base:
            built.append(where_base)
        return real(ctx, part_name, part, space, m, prim_list, where_base)

    monkeypatch.setattr(rig, '_prims', counting)
    build(spec, rest_env(spec, 0.0))
    assert len(built) == 1


def test_a_cached_part_volume_still_limits_every_layer_that_cites_it(tmp_path):
    spec = _layers_spec(tmp_path, ['[band]', '[band]'])
    P, q, layers = _column_layers(spec)
    inside = (np.abs(q - BAND_C) <= BAND_HALF).all(1)
    first, second = layers[0].mask(P, q), layers[1].mask(P, q)
    assert first[inside].any()
    assert not first[~inside].any() and not second[~inside].any()
    assert np.array_equal(first, second)


def test_each_pose_builds_its_own_within_volume(tmp_path):
    from spritekiln import paint

    band = (
        '  band:\n    material: red\n    space: hips\n    prims: [{box: {c: [0, "lift", 0], half: [0.4, 0.1, 0.4]}}]\n'
    )
    spec = _layers_spec(tmp_path, ['[band]', '[band]'], band=band, channels='{lift: 0}')
    for lift in (0.1, -0.3, 0.1):  # the 3rd pose runs after the others: it must not inherit their volumes
        env = dict(rest_env(spec, 0.0), lift=lift)
        P, q, layers = _column_layers(spec, env)
        plain = paint.checker(0.1)(P, q)
        inside = (np.abs(q - np.array([0.0, lift, 0.0])) <= np.array([0.4, 0.1, 0.4])).all(1)
        assert (plain & inside).any()
        for layer in layers:
            assert np.array_equal(layer.mask(P, q), plain & inside), lift


def test_inline_within_prims_are_not_shared_between_layers(tmp_path):
    from spritekiln import paint

    low = '{box: {c: [0, -0.15, 0], half: [0.4, 0.04, 0.4]}}'  # between BOX_UP and the band
    spec = _layers_spec(tmp_path, [f'[band, {BOX_UP}]', f'[band, {low}]'])
    P, q, layers = _column_layers(spec)
    plain = paint.checker(0.1)(P, q)
    in_part = (np.abs(q - BAND_C) <= BAND_HALF).all(1)
    in_up = (np.abs(q - np.array([0.0, -0.3, 0.0])) <= np.array([0.4, 0.1, 0.4])).all(1)
    in_low = (np.abs(q - np.array([0.0, -0.15, 0.0])) <= np.array([0.4, 0.04, 0.4])).all(1)
    assert (plain & in_up).any() and (plain & in_low).any()
    assert np.array_equal(layers[0].mask(P, q), plain & (in_part | in_up))
    assert np.array_equal(layers[1].mask(P, q), plain & (in_part | in_low))


ARM_PRIMS = '        prims: [{box: {c: [0.1, 0, 0], half: [0.06, 0.2, 0.2]}}]'


def _arm_spec(tmp_path, layer):
    p = tmp_path / 'arm.yaml'
    p.write_text((SPEC % BANDS).replace(ARM_PRIMS, layer) + BAND, encoding='utf-8')
    return S.load(str(p))


def _group_mask(spec, name, P):
    from spritekiln.rig import build

    g = next(g for g in build(spec, rest_env(spec, 0.0))[0] if g.name == name)
    o, R, s = g.frame
    return g.paint[0].mask(P, ((P - o) @ R) / s)


def test_within_inline_prim_is_in_the_painted_parts_space_and_mirrored(tmp_path):
    # shoulder_L sits at x = 0.3: the box (x 0.05..0.35 in the part's space) is at model x 0.35..0.65 on the left
    layer = '        checker: {size: 0.05}\n        within: [{box: {c: [0.2, 0, 0], half: [0.15, 0.3, 0.3]}}]'
    spec = _arm_spec(tmp_path, layer)
    # sample around the shoulders (y 0.8 in model space), where both boxes are
    P = np.random.default_rng(0).uniform([-0.7, 0.5, -0.3], [0.7, 1.1, 0.3], (6000, 3))
    left, right = (_group_mask(spec, n, P) for n in ('arm_L', 'arm_R'))
    assert left[P[:, 0] > 0].any() and not left[P[:, 0] <= 0].any()
    assert right[P[:, 0] < 0].any() and not right[P[:, 0] >= 0].any()


def test_within_inline_prim_uses_the_space_of_its_own_part(tmp_path):
    # the column is painted in the hips space (0.5 above the model origin): the box is read there, so reading it
    # in model space would put the cut elsewhere
    spec = _within_spec(tmp_path, 'checker: {size: 0.1}', '[{box: {c: [0, 0.1, 0], half: [0.4, 0.15, 0.4]}}]')
    P, q, layer = _column_points(spec)
    got = layer.mask(P, q)
    in_hips = (np.abs(q - BAND_C) <= BAND_HALF).all(1)
    in_root = (np.abs(P - BAND_C) <= BAND_HALF).all(1)
    assert (in_hips != in_root).any()  # the two readings differ on the sample
    assert got[in_hips].any() and not got[~in_hips].any()


@pytest.mark.parametrize('within', [f'[far, {BOX}]', f'[{BOX}, far]'], ids=['after the part', 'before the part'])
def test_within_inline_prim_keeps_its_space_next_to_a_part_of_another_space(tmp_path, within):
    # `far` hangs from the root and touches nothing here: the box alone decides, in the hips space of the column
    far = '  far:\n    material: red\n    when: false\n    prims: [{sphere: {c: [0, 9, 0], r: 0.1}}]\n'
    P, q, layers = _column_layers(_layers_spec(tmp_path, [f'[{BOX}]', within], band=far))
    alone, mixed = layers[0].mask(P, q), layers[1].mask(P, q)
    assert alone.any()
    assert np.array_equal(mixed, alone)


def test_within_inline_prim_under_a_pixel_is_noted_at_its_item(tmp_path):
    from spritekiln.rig import build

    slab = '{extrude: {profile: {rect: [0.8, 0.8]}, depth: 0.01}}'
    spec = _within_spec(tmp_path, 'checker: {size: 0.1}', f'[{BOX}, {slab}]')
    notes = []
    build(spec, rest_env(spec, 0.0), notes)
    assert any('parts.column.paint[0].within[1]' in n and 'depth 0.010' in n for n in notes), notes


def _errors(tmp_path, within, pattern='checker: {size: 0.1}'):
    return S.check(_within_spec(tmp_path, pattern, within))[0]


def test_within_the_part_itself_is_an_error(tmp_path):
    errors = _errors(tmp_path, '[column]')
    assert any(
        'parts.column.paint[0].within' in e
        and 'part "column"' in e
        and '"red" layer' in e
        and 'prims' in e
        and 'when: false' in e
        for e in errors
    ), errors


def test_within_the_twin_that_resolves_to_the_part_itself_is_an_error(tmp_path):
    from spritekiln import rig
    from spritekiln.expr import ExprError

    spec = _arm_spec(tmp_path, '        checker: {size: 0.05}\n        within: [column]')
    ctx = rig.Ctx(spec, rest_env(spec, 0.0))
    arm_r = spec['parts']['arm_R']
    space = ctx.frame(arm_r['space'], 'parts.arm_R.space')
    # the mirrored twin reads `arm_L` as `arm_R`, which is the part being painted
    with pytest.raises(ExprError, match=r'parts\.arm_R\.paint\[0\]\.within: part "arm_R"'):
        rig._within(ctx, ['arm_L'], True, 'parts.arm_R.paint[0]', 'arm_R', arm_r, space, 'red')
    assert rig._within(ctx, ['column'], True, 'parts.arm_R.paint[0]', 'arm_R', arm_r, space, 'red') is not None


def test_within_inline_prims_validate_without_warnings(tmp_path):
    for within in ('[band]', f'[{BOX}]', f'[band, {BOX_UP}]'):
        errors, warnings = S.check(_within_spec(tmp_path, 'checker: {size: 0.1}', within))
        assert errors == [] and not [w for w in warnings if 'within' in w], (within, errors, warnings)
    spec = _arm_spec(
        tmp_path, '        checker: {size: 0.05}\n        within: [{box: {c: [0.2, 0, 0], half: [0.15, 0.3, 0.3]}}]'
    )
    errors, warnings = S.check(spec)
    assert errors == [] and not [w for w in warnings if 'within' in w], (errors, warnings)


def test_within_inline_arc_is_an_error_naming_the_item(tmp_path):
    errors = _errors(tmp_path, '[band, {arc: {a0: 0, a1: 1, r: 0.3}}]')
    assert any('parts.column.paint[0].within[1]' in e and 'has no volume' in e for e in errors), errors


def test_within_inline_plane_is_an_error_naming_the_item(tmp_path):
    errors = _errors(tmp_path, '[band, {plane: {n: [0, 1, 0]}}]')
    assert any('parts.column.paint[0].within[1]' in e and 'plane' in e for e in errors), errors


def test_within_inline_unknown_type_is_an_error_naming_the_item(tmp_path):
    errors = _errors(tmp_path, '[band, {blob: {}}]')
    assert any('parts.column.paint[0].within[1]' in e and 'unknown prim type "blob"' in e for e in errors), errors


@pytest.mark.parametrize('item', ['3', '{box: {c: [0, 0, 0], half: [1, 1, 1]}, sphere: {c: [0, 0, 0], r: 1}}'])
def test_within_item_that_is_not_a_name_or_a_prim_is_an_error_naming_the_item(tmp_path, item):
    errors = _errors(tmp_path, f'[band, {item}]')
    assert any('parts.column.paint[0].within[1]' in e for e in errors), errors


def test_within_empty_or_not_a_list_keeps_its_message(tmp_path):
    for within in ('[]', 'band', '{band: 1}'):
        errors = _errors(tmp_path, within)
        assert any('a non-empty list of part names' in e for e in errors), within


def test_within_unknown_part_is_named(tmp_path):
    errors, _ = S.check(_within_spec(tmp_path, 'checker: {size: 0.1}', '[band, ghost]'))
    assert any('parts.column.paint[0].within' in e and '"ghost"' in e for e in errors)


def test_within_empty_or_not_a_list(tmp_path):
    for within in ('[]', 'band', '{band: 1}', '[3]'):
        errors, _ = S.check(_within_spec(tmp_path, 'checker: {size: 0.1}', within))
        assert any('parts.column.paint[0].within' in e for e in errors), within


def test_within_one_pattern_still_required(tmp_path):
    pattern = 'checker: {size: 0.1}\n        stripes: {axis: y, period: 0.1, width: 0.05}'
    errors, _ = S.check(_within_spec(tmp_path, pattern))
    assert any('parts.column.paint[0]: a paint layer is a material plus one of' in e for e in errors)


def test_paint_mistakes(tmp_path):
    errors, _ = S.check(_spec(tmp_path, '      - material: gold\n        rings: {axis: y, at: [0.1], width: 0.1}'))
    assert any('parts.column.paint[0].material: unknown material "gold"' in e for e in errors)
    _, warnings = S.check(
        _spec(tmp_path, '      - material: red\n        stripes: {axis: y, period: 0.2, width: 0.02}')
    )
    assert any('parts.column.paint[0].stripes: width 0.020' in w for w in warnings)
