"""Faceted primitives: `sides` on cone, cylinder and chain (flat faces, flat caps, pyramids)."""

import os

import jsonschema
import numpy as np
import pytest

from spritekiln import schema, sdf
from spritekiln import spec as S
from spritekiln.cli import main
from spritekiln.rig import build, rest_env

from conftest import FIXTURES, assert_image_matches, stage_spec

SIDES = os.path.join(FIXTURES, 'sides', 'sides.yaml')
UP, ALT = np.array([0.0, 1.0, 0.0]), np.array([0.0, 0.0, 1.0])
FACING = (np.array([0.2, 0.9, -0.3]), np.array([0.1, 0.2, 0.9]))  # a tilted "up" for the parity tests
TOL = 1e-9


def _fast():
    return pytest.importorskip('spritekiln.fast', reason='the fast extra (numba) is not installed')


def _cones(rng, n):
    v = lambda: rng.uniform(-0.6, 0.6, 3)  # noqa: E731
    return [
        sdf.round_cone(v(), v(), 0.3, 0.1, n, FACING),
        sdf.round_cone(v(), v(), 0.05, 0.3, n, None),  # r2 > r1, the default orientation
        sdf.round_cone(v(), v(), 0.25, 0.0, n, FACING),  # a pyramid
    ]


def test_cone_with_sides_matches_between_numpy_and_numba():
    fast = _fast()
    rng = np.random.default_rng(13)
    pts = rng.uniform(-1.2, 1.2, (3000, 3))
    for n in (3, 4, 5, 6, 8):
        for prim in _cones(rng, n):
            np.testing.assert_allclose(fast.distances(prim, pts), prim(pts), rtol=0, atol=TOL, err_msg=f'sides {n}')


def test_cylinder_with_sides_matches_between_numpy_and_numba():
    fast = _fast()
    rng = np.random.default_rng(17)
    pts = rng.uniform(-1.2, 1.2, (3000, 3))
    v = lambda: rng.uniform(-0.6, 0.6, 3)  # noqa: E731
    for n in (3, 4, 5, 6, 8):
        for rd in (0.0, 0.03):
            for facing in (FACING, None):
                prim = sdf.cylinder(v(), v(), 0.25, rd, n, facing)
                np.testing.assert_allclose(
                    fast.distances(prim, pts), prim(pts), rtol=0, atol=TOL, err_msg=f'sides {n}, round {rd}'
                )


def test_chain_with_sides_matches_between_numpy_and_numba_at_the_joints(tmp_path):
    fast = _fast()
    _a_chain_in_a_spec_hands_its_sides_to_every_segment(tmp_path)  # defined below: the rig passes `sides` on
    from spritekiln.render import Scene
    from spritekiln.scene_ir import compile_scene

    rng = np.random.default_rng(5)
    path = np.array([[-0.5, -0.3, 0.1], [-0.1, 0.2, -0.2], [0.3, 0.1, 0.25], [0.45, 0.5, 0.0]])
    radii = [0.14, 0.2, 0.08, 0.02]
    for n in (3, 4, 5, 6, 8):
        segments = [sdf.round_cone(path[i], path[i + 1], radii[i], radii[i + 1], n, FACING) for i in range(3)]
        group = sdf.Group('chain', 'm', segments)
        ir = compile_scene(Scene([group], 0.0))
        near = path[rng.integers(0, len(path), 150)] + rng.normal(0, 0.12, (150, 3))  # around the joints
        pts = np.vstack([near, rng.uniform(-1, 1, (150, 3))])
        for p in pts:
            want = group(p[None, :], exact_within=1e9)[0]
            got = fast.group(
                0, p[0], p[1], p[2], 1e9, ir.codes, ir.offs, ir.data, ir.gp, ir.gc, ir.gblend, ir.gb, ir.glip
            )
            assert abs(got - want) < TOL, f'sides {n} at {p}'


def _spec_group(tmp_path, name, options):
    """The group of a one-chain part, as the rig builds it from the spec."""
    folder = tmp_path / name
    folder.mkdir()
    chain = '{chain: {pts: [[0, 0, 0], [0, 0.3, 0], [0.1, 0.6, 0]], r: [0.15, 0.12, 0.05]' + options + '}}'
    spec = S.load(_write(folder, f'  a:\n    material: steel\n    prims:\n      - {chain}\n'))
    return build(spec, rest_env(spec, 0.0))[0][0]


def _a_chain_in_a_spec_hands_its_sides_to_every_segment(tmp_path):
    fast = _fast()
    from spritekiln.render import Scene
    from spritekiln.scene_ir import compile_scene

    faceted = _spec_group(tmp_path, 'faceted', ', sides: 4')
    round_ = _spec_group(tmp_path, 'round', '')
    pts = np.random.default_rng(9).uniform(-0.4, 0.6, (300, 3))

    def both(group):
        ir = compile_scene(Scene([group], 0.0))
        numba = [
            fast.group(0, *p, 1e9, ir.codes, ir.offs, ir.data, ir.gp, ir.gc, ir.gblend, ir.gb, ir.glip) for p in pts
        ]
        return group(pts, exact_within=1e9), np.array(numba)

    numpy_f, numba_f = both(faceted)
    numpy_r, numba_r = both(round_)
    np.testing.assert_allclose(numba_f, numpy_f, rtol=0, atol=TOL)
    assert np.abs(numpy_f - numpy_r).max() > 0.01  # between facets a faceted chain is not the round one
    assert np.abs(numba_f - numba_r).max() > 0.01


def _surface(a, b, r1, r2, n, u, v, m=24):
    """Points on the surface of a frustum of n faces, from its corners: the circumradius r at each end, corners
    at angles (2k + 1) pi / n from u (faces at 2 pi k / n)."""
    ang = (2 * np.arange(n) + 1) * np.pi / n
    ring = lambda c, r: c + r * (np.cos(ang)[:, None] * u + np.sin(ang)[:, None] * v)  # noqa: E731
    ra, rb = ring(a, r1), ring(b, r2)
    t = np.linspace(0, 1, m)
    s, w = (g.ravel()[:, None] for g in np.meshgrid(t, t))
    out = []
    for j in range(n):
        k = (j + 1) % n
        out.append((1 - s) * ((1 - w) * ra[j] + w * ra[k]) + s * ((1 - w) * rb[j] + w * rb[k]))
        for c, rg in ((a, ra), (b, rb)):  # a cap, as a fan of triangles from its centre
            out.append(c + s * ((1 - w) * (rg[j] - c) + w * (rg[k] - c)))
    return np.vstack(out)


@pytest.mark.parametrize('n', [3, 4, 5])
def test_faceted_distance_never_exceeds_the_dense_sampling(n):
    """Outside, the distance is a lower bound: no point is farther from the shape than from a sample of its
    surface (a raymarch step of that size can never cross it)."""
    rng = np.random.default_rng(n)
    a, b = np.zeros(3), np.array([0.9, 0.0, 0.0])
    u, v = UP, ALT  # an axis along +x with up = +y: u = y, v = x cross y = z
    pts = rng.uniform(-0.8, 1.7, (400, 3))
    shapes = {
        'cone': (sdf.round_cone(a, b, 0.45, 0.1, n), 0.45, 0.1),  # a strong taper: planes need normalising
        'prism': (sdf.cylinder(a, b, 0.3, 0.0, n), 0.3, 0.3),
    }
    for name, (prim, r1, r2) in shapes.items():
        surface = _surface(a, b, r1, r2, n, u, v)
        dense = np.sqrt(((pts[:, None, :] - surface[None]) ** 2).sum(-1)).min(1)
        d = prim(pts)
        out = d > 0
        assert out.sum() > 100
        assert (d[out] <= dense[out] + TOL).all(), f'{name} with {n} sides overestimates the distance'
        far = out & (dense > 0.15)  # and it is not a trivial bound: well within a factor of the sampled distance
        assert (d[far] >= 0.25 * dense[far]).all(), f'{name} with {n} sides is too loose'


def test_cone_with_zero_second_radius_is_a_pyramid():
    a, b = np.zeros(3), np.array([0.0, 1.0, 0.0])  # an axis along up: the polygon faces along z (u) and x (v)
    pyramid = sdf.round_cone(a, b, 0.5, 0.0, 4)
    at = lambda *xyz: pyramid(np.array([xyz], float))[0]  # noqa: E731
    assert at(0.0, 0.99, 0.0) < 0 < at(0.0, 1.01, 0.0)  # just under the apex is inside, just above it is outside
    assert at(0.0, 1.0, 0.0) == pytest.approx(0.0, abs=1e-9)
    assert at(0.0, 0.02, 0.0) == pytest.approx(-0.02)  # the flat base is the plane through a
    assert at(0.0, -0.02, 0.0) == pytest.approx(0.02)
    diag = np.array([1.0, 0.0, 1.0]) / np.sqrt(2)  # a base corner is at the circumradius, towards a diagonal
    assert at(*(diag * 0.49 + [0, 0.001, 0])) < 0 < at(*(diag * 0.51 + [0, 0.001, 0]))
    face = 0.25 * np.cos(np.pi / 4)  # half way up the circumradius is 0.25, and its face is that times cos(pi / 4) out
    assert at(0.0, 0.5, face) == pytest.approx(0.0, abs=1e-9)
    assert at(0.0, 0.5, face - 0.03) < 0 < at(0.0, 0.5, face + 0.03)
    frustum = sdf.round_cone(a, b, 0.5, 0.2, 4)  # with a second radius the top is a flat cap too
    top = lambda y: frustum(np.array([[0.0, y, 0.0]]))[0]  # noqa: E731
    assert top(1.02) == pytest.approx(0.02) and top(0.98) == pytest.approx(-0.02)
    assert top(-0.02) == pytest.approx(0.02) and top(0.02) == pytest.approx(-0.02)


def test_a_round_prism_rounds_the_rims_of_its_caps():
    a, b = np.zeros(3), np.array([0.0, 1.0, 0.0])
    r = 0.5 * np.sqrt(2)  # a square prism with faces 0.5 from the axis
    sharp, rounded = sdf.cylinder(a, b, r, 0.0, 4), sdf.cylinder(a, b, r, 0.1, 4)
    rim = np.array([[0.0, 0.001, 0.499]])  # inside the sharp prism, at the rim of a cap
    assert sharp(rim)[0] < 0 < rounded(rim)[0]
    inside, outside = np.array([[0.495, 0.5, 0.495]]), np.array([[0.51, 0.5, 0.51]])  # a vertical edge stays sharp
    assert sharp(inside)[0] < 0 and rounded(inside)[0] < 0
    assert sharp(outside)[0] > 0 and rounded(outside)[0] > 0


def _write(tmp_path, parts):
    text = open(SIDES, encoding='utf-8').read().split('parts:\n')[0] + 'parts:\n' + parts
    p = tmp_path / 'variant.yaml'
    p.write_text(text + 'animations:\n  idle: {frames: 1, ms: 100}\n', encoding='utf-8')
    return str(p)


PRIMS = {
    'cone': '{cone: {a: [0, 0, 0], b: [0, 0.5, 0], r: 0.1, %s}}',
    'cylinder': '{cylinder: {a: [0, 0, 0], b: [0, 0.5, 0], r: 0.1, %s}}',
    'chain': '{chain: {pts: [[0, 0, 0], [0, 0.5, 0]], r: [0.1, 0.1], %s}}',
}


def test_sides_below_three_or_not_whole_are_rejected(tmp_path):
    for kind, body in PRIMS.items():
        for bad in ('2', '1', '0', '-3', '3.5', '"4"', 'true'):
            path = _write(tmp_path, f'  a:\n    material: steel\n    prims:\n      - {body % f"sides: {bad}"}\n')
            errors, _ = S.check(S.load(path))
            assert any(f'{kind}.sides' in e and 'at least 3' in e for e in errors), (kind, bad, errors)
        ok = _write(tmp_path, f'  a:\n    material: steel\n    prims:\n      - {body % "sides: 3"}\n')
        assert S.check(S.load(ok))[0] == []
    for bad in (2, 0, -1, 3.5, '4'):
        with pytest.raises(jsonschema.ValidationError):
            jsonschema.validate(bad, schema.schema()['$defs']['sides'])
    jsonschema.validate(3, schema.schema()['$defs']['sides'])


def test_sides_on_a_box_is_an_error_that_names_the_box(tmp_path):
    path = _write(
        tmp_path,
        '  a:\n    material: steel\n    prims:\n      - box: {c: [0, 0, 0], half: [0.1, 0.1, 0.1], sides: 4}\n',
    )
    errors, _ = S.check(S.load(path))
    assert any('box.sides' in e and 'a box has no sides' in e for e in errors), errors


OTHERS = {
    'tri': '{tri: {a: [0, 0, 0], b: [0.1, 0, 0], c: [0, 0.1, 0], sides: 4}}',
    'extrude': '{extrude: {profile: {circle: 0.1}, depth: 0.1, sides: 4}}',
    'membrane': '{membrane: {hub: [0, 0, 0], ring: [[0.1, 0, 0], [0, 0.1, 0], [-0.1, 0, 0]], sides: 4}}',
    'plane': '{plane: {n: [0, 1, 0], sides: 4}}',
    'tube': '{tube: {pts: [[0, 0, 0], [0.1, 0.2, 0], [0, 0.4, 0]], r: 0.05, sides: 4}}',
}


@pytest.mark.parametrize('kind', list(OTHERS))
def test_sides_on_a_primitive_that_has_no_sides_is_an_error(tmp_path, kind):
    path = _write(tmp_path, f'  a:\n    material: steel\n    prims:\n      - {OTHERS[kind]}\n')
    errors, _ = S.check(S.load(path))
    assert any(f'{kind}.sides' in e and f'a {kind} has no sides' in e for e in errors), errors


def test_sides_with_a_smooth_blend_warns_and_blend_zero_does_not(tmp_path, capsys):
    cone = '      - cone: {a: [0, 0, 0], b: [0, 0.5, 0], r: [0.1, 0], sides: 4}\n'
    blended = _write(tmp_path, f'  a:\n    material: steel\n    blend: 0.05\n    prims:\n{cone}')
    errors, warnings = S.check(S.load(blended))
    assert errors == []
    assert any('sides' in w and 'blend 0.05' in w and 'blend: 0' in w for w in warnings), warnings
    main(['validate', blended])  # a warning, not an error: it returns instead of exiting
    assert 'OK: sides' in capsys.readouterr().out
    sharp = _write(tmp_path, f'  a:\n    material: steel\n    blend: 0\n    prims:\n{cone}')
    errors, warnings = S.check(S.load(sharp))
    assert errors == [] and not [w for w in warnings if 'sides' in w]
    plain = _write(
        tmp_path, '  a:\n    material: steel\n    blend: 0.05\n    prims:\n      - sphere: {c: [0, 0, 0], r: 0.2}\n'
    )
    assert not [w for w in S.check(S.load(plain))[1] if 'sides' in w]


def test_the_fixture_conforms_to_the_schema_and_validates_clean():
    import json

    with open(SIDES, encoding='utf-8') as fh:
        doc = json.loads(json.dumps(S.yload(fh), default=str))
    assert not list(jsonschema.Draft202012Validator(schema.schema()).iter_errors(doc))
    assert S.check(S.load(SIDES)) == ([], [])


@pytest.mark.parametrize('left', ['fin_L', 'post_L'])
def test_mirrored_faceted_twins_are_mirror_images(tmp_path, left):
    """An _R twin of a faceted part on a tilted axis (3 and 5 sides) is the mirror image of its _L source."""
    spec = S.load(stage_spec(tmp_path, SIDES))
    groups = {g.name: g for g in build(spec, rest_env(spec, 0.0))[0]}
    gl, gr = groups[left], groups[left.replace('_L', '_R')]
    p = gl.bc + np.random.default_rng(3).uniform(-1, 1, (3000, 3)) * gl.br
    np.testing.assert_allclose(gr(p * [-1, 1, 1], exact_within=10), gl(p, exact_within=10), atol=TOL)


def test_faceted_primitives_pose_golden(tmp_path, update_golden):
    out = str(tmp_path / 'sides.png')
    main(['pose', stage_spec(tmp_path, SIDES), '--dirs', 'all', '--scale', '1', '--no-crop', '-o', out])
    assert_image_matches(out, 'sides_pose_rest.png', update_golden)
