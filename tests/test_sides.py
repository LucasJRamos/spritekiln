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
    'torus': '{torus: {c: [0, 0, 0], R: 0.3, r: 0.05, %s}}',
    'revolve': '{revolve: {profile: {circle: 0.05}, offset: 0.3, %s}}',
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
    assert any('box.sides' in e and 'torus, revolve' in e for e in errors), errors  # the list names every primitive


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


# ---------------------------------------------------------------- sphere and ellipsoid (`sides: N` or `[N, rings]`)

ROUND = os.path.join(FIXTURES, 'sides', 'sides_round.yaml')
TILT = sdf.rot_y(0.5) @ sdf.rot_x(-0.3)


def test_sphere_with_sides_matches_between_numpy_and_numba():
    fast = _fast()
    rng = np.random.default_rng(23)
    pts = rng.uniform(-1.2, 1.2, (3000, 3))
    c = rng.uniform(-0.3, 0.3, 3)
    for n in (3, 4, 5, 6, 8, 12):
        for rings in (0, 2, 3, 5):
            for R in (None, TILT):
                prim = sdf.sphere(c, 0.4, n, rings, R)
                np.testing.assert_allclose(
                    fast.distances(prim, pts), prim(pts), rtol=0, atol=TOL, err_msg=f'sides {n}, rings {rings}'
                )
    for n in (3, 4, 5, 6, 8, 9):  # the default is n // 2 rings, at least 2: the same shape as writing it out
        implicit, explicit = sdf.sphere(c, 0.4, n), sdf.sphere(c, 0.4, n, 0, TILT)
        written = sdf.sphere(c, 0.4, n, max(2, n // 2))
        np.testing.assert_array_equal(implicit(pts), written(pts))
        np.testing.assert_array_equal(fast.distances(implicit, pts), fast.distances(written, pts))
        assert explicit.ir[1][15:17] == (float(n), float(max(2, n // 2)))  # n and rings, after c, r, R
    assert np.abs(sdf.sphere(c, 0.4, 8)(pts) - sdf.sphere(c, 0.4, 8, 2)(pts)).max() > 0.01  # rings matter
    smooth = sdf.sphere(c, 0.4)  # without sides it is still the round ball
    np.testing.assert_allclose(fast.distances(smooth, pts), smooth(pts), rtol=0, atol=TOL)


def test_ellipsoid_with_sides_and_anisotropic_radii_matches_between_numpy_and_numba():
    fast = _fast()
    rng = np.random.default_rng(29)
    pts = rng.uniform(-1.2, 1.2, (3000, 3))
    for r in ((0.1, 0.3, 0.2), (0.45, 0.15, 0.3), (0.12, 0.12, 0.36)):
        for n in (3, 4, 5, 7, 8):
            for rings in (0, 2, 4):
                c = rng.uniform(-0.3, 0.3, 3)
                for R in (None, TILT):
                    prim = sdf.ellipsoid(c, r, R, n, rings)
                    np.testing.assert_allclose(
                        fast.distances(prim, pts), prim(pts), rtol=0, atol=TOL, err_msg=f'r {r}, sides {n}, {rings}'
                    )
    smooth = sdf.ellipsoid(np.zeros(3), (0.1, 0.3, 0.2), TILT)  # without sides it is still the smooth ellipsoid
    np.testing.assert_allclose(fast.distances(smooth, pts), smooth(pts), rtol=0, atol=TOL)


def _round_surface(c, r, R, n, rings, m=16):
    """Points on the surface of the polyhedron with its corners on the ellipsoid, from the corners (latitude bands
    and longitudes (2k + 1) pi / n): a face is the quad of two adjacent corners of a ring and of the next one."""
    phi = -np.pi / 2 + np.pi * np.arange(rings + 1) / rings
    lam = (2 * np.arange(n + 1) + 1) * np.pi / n
    corner = lambda a, lo: np.array([np.cos(a) * np.sin(lo), np.sin(a), np.cos(a) * np.cos(lo)])  # noqa: E731
    t = np.linspace(0, 1, m)
    s, w = (g.ravel()[:, None] for g in np.meshgrid(t, t))
    out = []
    for j in range(rings):
        for k in range(n):
            a, b = corner(phi[j], lam[k]), corner(phi[j], lam[k + 1])
            d, e = corner(phi[j + 1], lam[k]), corner(phi[j + 1], lam[k + 1])
            out.append((1 - s) * ((1 - w) * a + w * b) + s * ((1 - w) * d + w * e))
    return c + (np.vstack(out) * r) @ R.T


@pytest.mark.parametrize('n,rings', [(3, 0), (4, 0), (5, 3), (8, 0), (6, 4)])
def test_faceted_sphere_and_ellipsoid_distance_never_exceeds_the_dense_sampling(n, rings):
    """Outside, the distance is a lower bound: no point is farther from the shape than from a sample of its surface,
    also for a stretch of 1:3 (every plane's distance is measured in the stretched space)."""
    rng = np.random.default_rng(100 + n)
    c = np.array([0.1, -0.05, 0.2])
    pts = c + rng.uniform(-1.3, 1.3, (400, 3))
    real = rings or max(2, n // 2)
    shapes = {
        'sphere': (sdf.sphere(c, 0.4, n, rings, TILT), (0.4, 0.4, 0.4)),
        'flat ellipsoid': (sdf.ellipsoid(c, (0.4, 0.13, 0.2), TILT, n, rings), (0.4, 0.13, 0.2)),
        'tall ellipsoid': (sdf.ellipsoid(c, (0.12, 0.36, 0.2), TILT, n, rings), (0.12, 0.36, 0.2)),
        'unrotated 1:3': (sdf.ellipsoid(c, (0.4, 0.4 / 3, 0.2), None, n, rings), (0.4, 0.4 / 3, 0.2)),
    }
    for name, (prim, r) in shapes.items():
        R = np.eye(3) if name.startswith('unrotated') else TILT
        surface = _round_surface(c, np.asarray(r), R, n, real)
        dense = np.sqrt(((pts[:, None, :] - surface[None]) ** 2).sum(-1)).min(1)
        d = prim(pts)
        out = d > 0
        assert out.sum() > 100
        assert (d[out] <= dense[out] + TOL).all(), f'{name} with {n} sides overestimates the distance'
        far = out & (dense > 0.15)
        assert far.sum() > 20
        assert (d[far] >= 0.25 * dense[far]).all(), f'{name} with {n} sides is too loose'
        assert getattr(prim, 'lipschitz', 1.0) == 1.0  # no glip needed: the planes are measured in the real space
        assert (d[~out] <= 0).all() and (d[~out] >= -max(r)).all()  # inside, between the surface and the centre


def test_a_four_sided_sphere_is_a_square_bipyramid():
    r = 0.5
    shape = sdf.sphere(np.zeros(3), r, 4)  # 2 rings by default: the poles and 4 corners on the equator
    at = lambda *xyz: shape(np.array([xyz], float))[0]  # noqa: E731
    inradius = r / np.sqrt(3)
    assert at(0.0, 0.0, 0.0) == pytest.approx(-inradius)
    assert at(0.0, r, 0.0) == pytest.approx(0.0, abs=1e-9)  # a pole
    corner = r * np.sqrt(0.5)  # the equator corners sit at 45 degrees from the faces' centres (z, x, -z, -x)
    assert at(corner, 0.0, corner) == pytest.approx(0.0, abs=1e-9)
    face = np.array([0.0, 1.0, np.sqrt(2.0)]) / np.sqrt(3.0)  # the upper face towards +z
    assert at(*(face * (inradius + 0.02))) == pytest.approx(0.02)
    assert at(*(face * (inradius - 0.02))) == pytest.approx(-0.02)
    tall = sdf.ellipsoid(np.zeros(3), (0.5, 1.5, 0.5), None, 4)  # stretched along y: poles at +-1.5
    assert tall(np.array([[0.0, 1.5, 0.0]]))[0] == pytest.approx(0.0, abs=1e-9)
    assert tall(np.array([[0.0, 1.51, 0.0]]))[0] > 0 > tall(np.array([[0.0, 1.49, 0.0]]))[0]


ROUNDS = {
    'sphere': '{sphere: {c: [0, 0, 0], r: 0.1, %s}}',
    'ellipsoid': '{ellipsoid: {c: [0, 0, 0], r: [0.1, 0.2, 0.1], %s}}',
}


def test_sphere_and_ellipsoid_sides_are_validated(tmp_path):
    def errors_of(body, sides):
        path = _write(tmp_path, f'  a:\n    material: steel\n    prims:\n      - {body % f"sides: {sides}"}\n')
        return S.check(S.load(path))[0]

    for kind, body in ROUNDS.items():
        for bad in ('2', '0', '-3', '3.5', '"4"', 'true', '[2, 3]', '[4.5, 3]'):
            assert any(f'{kind}.sides' in e and 'at least 3' in e for e in errors_of(body, bad)), (kind, bad)
        for bad in ('[4]', '[]', '[4, 3, 2]'):
            assert any(f'{kind}.sides' in e and 'exactly 2' in e for e in errors_of(body, bad)), (kind, bad)
        for bad in ('[4, 1]', '[4, 0]', '[4, 2.5]', '[4, "3"]', '[4, true]'):
            assert any(f'{kind}.sides' in e and 'rings' in e and 'at least 2' in e for e in errors_of(body, bad)), bad
        for ok in ('3', '8', '[3, 2]', '[8, 5]'):
            assert errors_of(body, ok) == [], (kind, ok)
    cone = '{cone: {a: [0, 0, 0], b: [0, 0.5, 0], r: 0.1, %s}}'  # rings are for round shapes only
    assert any('cone.sides' in e for e in errors_of(cone, '[4, 2]'))
    sides_round = {'$defs': schema.schema()['$defs'], '$ref': '#/$defs/sides_round'}
    for ok in (3, 8, [3, 2], [8, 5]):
        jsonschema.validate(ok, sides_round)
    for bad in (2, 3.5, '4', [2, 2], [3, 1], [3], [3, 2, 1], [3.5, 2]):
        with pytest.raises(jsonschema.ValidationError):
            jsonschema.validate(bad, sides_round)
    warned = _write(
        tmp_path,
        '  a:\n    material: steel\n    blend: 0.05\n    prims:\n      - sphere: {c: [0, 0, 0], r: 0.1, sides: 6}\n',
    )
    assert any('sides' in w and 'blend: 0' in w for w in S.check(S.load(warned))[1])


def test_the_round_fixture_conforms_to_the_schema_and_validates_clean():
    import json

    with open(ROUND, encoding='utf-8') as fh:
        doc = json.loads(json.dumps(S.yload(fh), default=str))
    assert not list(jsonschema.Draft202012Validator(schema.schema()).iter_errors(doc))
    assert S.check(S.load(ROUND)) == ([], [])


def test_the_groups_of_a_spec_with_round_sides_match_between_numpy_and_numba(tmp_path):
    fast = _fast()
    from spritekiln.render import Scene
    from spritekiln.scene_ir import compile_scene

    spec = S.load(stage_spec(tmp_path, ROUND))
    groups = {g.name: g for g in build(spec, rest_env(spec, 0.0))[0]}
    assert {'ball', 'gem', 'stone_L', 'stone_R', 'pebble_L', 'pebble_R'} <= set(groups)
    pts = np.random.default_rng(31).uniform(-0.7, 0.7, (400, 3))
    for name, group in groups.items():
        ir = compile_scene(Scene([group], 0.0))
        numba = [
            fast.group(0, *p, 1e9, ir.codes, ir.offs, ir.data, ir.gp, ir.gc, ir.gblend, ir.gb, ir.glip) for p in pts
        ]
        np.testing.assert_allclose(numba, group(pts, exact_within=1e9), rtol=0, atol=TOL, err_msg=name)
    ball = groups['ball']  # 8 longitudes: between facets it is not the round ball of the same radius
    assert np.abs(ball(pts, exact_within=1e9) - (np.linalg.norm(pts - [0, 0.55, 0], axis=1) - 0.22)).max() > 0.01


@pytest.mark.parametrize('left', ['stone_L', 'pebble_L'])
def test_mirrored_faceted_round_twins_are_mirror_images(tmp_path, left):
    spec = S.load(stage_spec(tmp_path, ROUND))
    groups = {g.name: g for g in build(spec, rest_env(spec, 0.0))[0]}
    gl, gr = groups[left], groups[left.replace('_L', '_R')]
    p = gl.bc + np.random.default_rng(3).uniform(-1, 1, (3000, 3)) * gl.br
    np.testing.assert_allclose(gr(p * [-1, 1, 1], exact_within=10), gl(p, exact_within=10), atol=TOL)


def test_faceted_round_primitives_pose_golden(tmp_path, update_golden):
    out = str(tmp_path / 'sides_round.png')
    main(['pose', stage_spec(tmp_path, ROUND), '--dirs', 'all', '--scale', '1', '--no-crop', '-o', out])
    assert_image_matches(out, 'sides_round_pose_rest.png', update_golden)


RING = os.path.join(FIXTURES, 'sides', 'sides_ring.yaml')


def test_the_ring_fixture_conforms_to_the_schema_and_validates_clean():
    import json

    with open(RING, encoding='utf-8') as fh:
        doc = json.loads(json.dumps(S.yload(fh), default=str))
    assert not list(jsonschema.Draft202012Validator(schema.schema()).iter_errors(doc))
    assert S.check(S.load(RING)) == ([], [])


def test_faceted_rings_and_revolves_pose_golden(tmp_path, update_golden):
    out = str(tmp_path / 'sides_ring.png')
    main(['pose', stage_spec(tmp_path, RING), '--dirs', 'all', '--scale', '1', '--no-crop', '-o', out])
    assert_image_matches(out, 'sides_ring_pose_rest.png', update_golden)


# ---------------------------------------------------------------- torus (`sides` round the ring, `tube_sides` across)


def _torus_surface(c, R, big, r, n, m, steps=24):
    """Points on the surface of the faceted torus, from its corners: the ring's corners at angles (2k + 1) pi / n
    from +z towards +x carry a cross-section of circumradius r (a circle, or m corners at (2j + 1) pi / m from the
    outward radius); between two corners a face is the segment between their homologous section points."""
    lam = (2 * np.arange(n + 1) + 1) * np.pi / n
    out_ = np.stack([np.sin(lam), np.zeros(n + 1), np.cos(lam)], -1)

    def corner(phi):  # the section point at `phi` (out, up) of every ring corner: (n + 1, 3)
        return (big + r * np.cos(phi)) * out_ + r * np.sin(phi) * np.array([0.0, 1.0, 0.0])

    t = np.linspace(0, 1, steps)
    if m:
        phis = (2 * np.arange(m + 1) + 1) * np.pi / m
        s, w = (g.ravel()[:, None] for g in np.meshgrid(t, t))
        patches = []
        for j in range(m):
            a, b = corner(phis[j]), corner(phis[j + 1])
            for k in range(n):
                patches.append((1 - s) * ((1 - w) * a[k] + w * a[k + 1]) + s * ((1 - w) * b[k] + w * b[k + 1]))
        local = np.vstack(patches)
    else:
        phis = np.linspace(0, 2 * np.pi, 8 * steps, endpoint=False)
        w = t[:, None]
        local = np.vstack([(1 - w) * corner(phi)[k] + w * corner(phi)[k + 1] for phi in phis for k in range(n)])
    return c + local @ R.T


def _nearest(pts, samples, chunk=20):
    return np.concatenate(
        [
            np.sqrt(((pts[i : i + chunk, None, :] - samples[None]) ** 2).sum(-1)).min(1)
            for i in range(0, len(pts), chunk)
        ]
    )


TORUS_C = np.array([0.1, -0.05, 0.15])


@pytest.mark.parametrize('n', [3, 4, 5])
def test_faceted_torus_distance_never_exceeds_the_dense_sampling(n):
    """Outside, the distance over its `lipschitz` is a lower bound: no point is farther from the ring than from a
    sample of its surface."""
    rng = np.random.default_rng(200 + n)
    pts = TORUS_C + rng.uniform(-1.1, 1.1, (300, 3))
    prim = sdf.torus(TORUS_C, 0.5, 0.15, TILT, n)
    dense = _nearest(pts, _torus_surface(TORUS_C, TILT, 0.5, 0.15, n, 0))
    d = prim(pts) / prim.lipschitz
    out = prim(pts) > 0
    assert out.sum() > 100
    assert (d[out] <= dense[out] + TOL).all(), f'a torus with {n} sides overestimates the distance'


@pytest.mark.parametrize('n,m', [(3, 3), (5, 4)])
def test_faceted_torus_with_a_faceted_section_never_exceeds_the_dense_sampling(n, m):
    rng = np.random.default_rng(300 + n)
    pts = TORUS_C + rng.uniform(-1.1, 1.1, (300, 3))
    prim = sdf.torus(TORUS_C, 0.5, 0.15, TILT, n, m)
    dense = _nearest(pts, _torus_surface(TORUS_C, TILT, 0.5, 0.15, n, m))
    d = prim(pts) / prim.lipschitz
    out = prim(pts) > 0
    assert out.sum() > 100
    assert (d[out] <= dense[out] + TOL).all(), f'a torus of {n} sides and a {m}-sided section overestimates'


def test_the_raw_faceted_torus_distance_overestimates_so_the_lipschitz_factor_is_needed():
    rng = np.random.default_rng(7)
    pts = TORUS_C + rng.uniform(-1.1, 1.1, (400, 3))
    prim = sdf.torus(TORUS_C, 0.5, 0.15, TILT, 3)
    dense = _nearest(pts, _torus_surface(TORUS_C, TILT, 0.5, 0.15, 3, 0))
    raw = prim(pts)
    out = raw > 0
    assert (raw[out] > dense[out] + TOL).any()


@pytest.mark.parametrize('n', [3, 4, 5])
def test_faceted_torus_distance_is_not_a_trivial_bound(n):
    rng = np.random.default_rng(400 + n)
    pts = TORUS_C + rng.uniform(-1.1, 1.1, (300, 3))
    prim = sdf.torus(TORUS_C, 0.5, 0.15, TILT, n)
    dense = _nearest(pts, _torus_surface(TORUS_C, TILT, 0.5, 0.15, n, 0))
    d = prim(pts) / prim.lipschitz
    far = (prim(pts) > 0) & (dense > 0.15)
    assert far.sum() > 20
    assert (d[far] >= 0.25 * dense[far]).all(), f'a torus with {n} sides is too loose'


def test_faceted_torus_matches_between_numpy_and_numba():
    fast = _fast()
    from spritekiln.render import Scene
    from spritekiln.scene_ir import compile_scene

    rng = np.random.default_rng(41)
    pts = rng.uniform(-1.0, 1.0, (1500, 3))
    for n in (3, 4, 5, 8):
        for m in (0, 3, 4, 6):
            prim = sdf.torus(TORUS_C, 0.5, 0.15, TILT, n, m)
            np.testing.assert_allclose(
                fast.distances(prim, pts), prim(pts), rtol=0, atol=TOL, err_msg=f'sides {n}, tube {m}'
            )
            group = sdf.Group('ring', 'm', [prim])
            ir = compile_scene(Scene([group], 0.0))
            assert group.lipschitz == pytest.approx(prim.lipschitz)
            for p in pts[:40]:
                want = group(p[None, :], exact_within=1e9)[0]
                got = fast.group(
                    0, p[0], p[1], p[2], 1e9, ir.codes, ir.offs, ir.data, ir.gp, ir.gc, ir.gblend, ir.gb, ir.glip
                )
                assert abs(got - want) < TOL, f'sides {n}, tube {m} at {p}'
    tube_only = sdf.torus(TORUS_C, 0.5, 0.15, TILT, 0, 5)  # a faceted section on a round ring
    np.testing.assert_allclose(fast.distances(tube_only, pts), tube_only(pts), rtol=0, atol=TOL)


@pytest.mark.parametrize('n', [3, 4, 5, 8])
def test_a_faceted_torus_has_its_ring_corners_on_the_circumradius(n):
    big, r = 0.5, 0.12
    prim = sdf.torus(np.zeros(3), big, r, None, n)
    at = lambda rad, theta: prim(np.array([[rad * np.sin(theta), 0.0, rad * np.cos(theta)]]))[0]  # noqa: E731
    for k in range(n):
        corner, middle = (2 * k + 1) * np.pi / n, 2 * k * np.pi / n
        assert abs(at(big + r, corner)) < 1e-9
        assert at(big + r, middle) > 0  # a face is closer to the axis than its corners, at (R + r) cos(pi / n)
        assert abs(at((big + r) * np.cos(np.pi / n), middle)) < 1e-9


@pytest.mark.parametrize('n', [3, 4, 5, 8])
def test_the_hole_of_a_faceted_torus_is_a_polygon_of_circumradius_the_major_minus_the_minor_radius(n):
    big, r = 0.5, 0.2
    prim = sdf.torus(np.zeros(3), big, r, None, n)
    at = lambda rad, theta: prim(np.array([[rad * np.sin(theta), 0.0, rad * np.cos(theta)]]))[0]  # noqa: E731
    hole = big - r
    for k in range(n):
        corner, middle = (2 * k + 1) * np.pi / n, 2 * k * np.pi / n
        assert abs(at(hole, corner)) < 1e-9
        assert abs(at(hole * np.cos(np.pi / n), middle)) < 1e-9
        assert at(hole, middle) < 0  # where the round torus has its inner surface the faceted ring is still solid


@pytest.mark.parametrize('n', [3, 4, 5, 8])
def test_a_faceted_torus_has_a_lipschitz_factor_of_one_over_cos_pi_over_n(n):
    for m in (0, 3, 4):
        prim = sdf.torus(TORUS_C, 0.5, 0.15, TILT, n, m)
        assert prim.lipschitz > 1.0
        assert prim.lipschitz == pytest.approx(1.0 / np.cos(np.pi / n))


def test_a_torus_without_sides_is_the_round_one_without_a_lipschitz_factor():
    rng = np.random.default_rng(5)
    pts = rng.uniform(-1.0, 1.0, (500, 3))
    for prim in (sdf.torus(TORUS_C, 0.5, 0.15, TILT), sdf.torus(TORUS_C, 0.5, 0.15, TILT, 0, 0)):
        assert getattr(prim, 'lipschitz', 1.0) == 1.0
        q = (pts - TORUS_C) @ TILT
        a = np.sqrt(q[:, 0] ** 2 + q[:, 2] ** 2) - 0.5
        np.testing.assert_array_equal(prim(pts), np.sqrt(a**2 + q[:, 1] ** 2) - 0.15)


def test_a_torus_with_only_a_faceted_section_keeps_a_round_ring_and_no_lipschitz_factor():
    prim = sdf.torus(np.zeros(3), 0.5, 0.15, None, 0, 4)
    assert getattr(prim, 'lipschitz', 1.0) == 1.0
    on_ring = lambda x, y: prim(np.array([[x, y, 0.0]]))[0]  # noqa: E731
    face = 0.5 + 0.15 * np.cos(np.pi / 4)  # a square section of circumradius r: its faces are at r cos(pi / 4)
    assert abs(on_ring(face, 0.0)) < 1e-9
    assert on_ring(0.65, 0.0) > 0 and on_ring(face - 0.02, 0.0) < 0


# ---------------------------------------------------------------- revolve (`sides` round the axis)

REV_OFFSET = 0.35  # larger than the profiles' half width: the solid never crosses the axis
REV_HALF = (0.1, 0.2)
REV_POLYGON = [[-0.1, -0.15], [0.12, -0.1], [0.08, 0.18], [-0.12, 0.1]]
REV_BEZIER = [[-0.1, -0.1], [0.0, -0.2], [0.12, -0.08], [0.2, 0.05], [0.05, 0.15], [-0.1, 0.2]]


def _densify(v, step=0.01):
    """A closed polyline as points, at most `step` apart."""
    v = np.asarray(v, float)
    out = []
    for a, b in zip(v, np.roll(v, -1, 0)):
        k = max(2, int(np.ceil(np.linalg.norm(b - a) / step)))
        out.append(a + (b - a) * np.linspace(0, 1, k, endpoint=False)[:, None])
    return np.vstack(out)


def _rect_border(hx, hy, chamfer=0.0, round_=0.0):
    """The border of sdf.rect from its sides: corners cut at 45 degrees by `chamfer`, or arcs of radius `round_`."""
    if chamfer:
        a, b = hx - chamfer, hy - chamfer
        return _densify([(hx, -b), (hx, b), (a, hy), (-a, hy), (-hx, b), (-hx, -b), (-a, -hy), (a, -hy)])
    arcs = []
    for sx, sy, t0 in ((1, 1, 0.0), (-1, 1, np.pi / 2), (-1, -1, np.pi), (1, -1, 1.5 * np.pi)):
        t = t0 + np.linspace(0, np.pi / 2, 40)
        arcs.append(np.stack([sx * (hx - round_) + round_ * np.cos(t), sy * (hy - round_) + round_ * np.sin(t)], -1))
    return _densify(np.vstack(arcs))


def _circle_border(r):
    t = np.linspace(0, 2 * np.pi, 400, endpoint=False)
    return r * np.stack([np.cos(t), np.sin(t)], -1)


def _interior(profile, step=0.02):
    """A grid of (radius, height) points inside a 2D profile."""
    g = np.arange(-profile.radius, profile.radius + step, step)
    rz = np.stack(np.meshgrid(g, g), -1).reshape(-1, 2)
    return rz[profile(rz) <= 0]


def _turn(c, R, rz, offset, n, span=None, steps=24):
    """Points of the faceted solid of revolution from its corners, for the profile points `rz` (radius, height):
    the ring corners at angles (2k + 1) pi / n from +z towards +x sit at the circumradius offset + radius, and a
    face is the segment between the homologous points of two corners. The border of a profile gives its surface,
    its inside gives points inside the solid; `span` = (a0, a1) keeps those within a partial turn."""
    lam = (2 * np.arange(n + 1) + 1) * np.pi / n
    out_ = np.stack([np.sin(lam), np.zeros(n + 1), np.cos(lam)], -1)
    rad = offset + rz[:, 0]
    corner = rad[None, :, None] * out_[:, None, :] + rz[None, :, 1, None] * np.array([0.0, 1.0, 0.0])
    t = np.linspace(0, 1, steps)[:, None, None]
    pts = np.concatenate([(1 - t) * corner[k] + t * corner[k + 1] for k in range(n)]).reshape(-1, 3)
    if span is not None:
        ang = np.mod(np.arctan2(pts[:, 0], pts[:, 2]), 2 * np.pi)
        pts = pts[(ang >= span[0]) & (ang <= span[1])]
    return c + pts @ R.T


def _revolve_points(seed):
    return TORUS_C + np.random.default_rng(seed).uniform(-1.1, 1.1, (300, 3))


def _assert_revolve_never_exceeds(prim, samples, seed):
    pts = _revolve_points(seed)
    d = prim(pts)
    out = d > 0
    assert out.sum() > 100
    near = _nearest(pts, samples)
    assert (d[out] / prim.lipschitz <= near[out] + TOL).all(), 'the revolve overestimates the distance'


@pytest.mark.parametrize('n', [3, 5])
def test_faceted_revolve_of_a_circle_never_exceeds_the_dense_sampling(n):
    border = _circle_border(0.15)
    assert np.abs(sdf.circle(0.15)(border)).max() < 1e-9
    prim = sdf.revolve(TORUS_C, TILT, sdf.circle(0.15), REV_OFFSET, None, n)
    _assert_revolve_never_exceeds(prim, _turn(TORUS_C, TILT, border, REV_OFFSET, n), 500 + n)


@pytest.mark.parametrize('n', [3, 5])
@pytest.mark.parametrize('chamfer,round_', [(0.0, 0.0), (0.04, 0.0), (0.0, 0.04)])
def test_faceted_revolve_of_a_rect_never_exceeds_the_dense_sampling(n, chamfer, round_):
    profile = sdf.rect(*REV_HALF, chamfer, round_)
    border = _rect_border(*REV_HALF, chamfer, round_)
    assert np.abs(profile(border)).max() < 1e-4  # the hand-made border is the profile's
    prim = sdf.revolve(TORUS_C, TILT, profile, REV_OFFSET, None, n)
    _assert_revolve_never_exceeds(prim, _turn(TORUS_C, TILT, border, REV_OFFSET, n), 520 + n)


@pytest.mark.parametrize('n', [3, 5])
@pytest.mark.parametrize('kind', ['polygon', 'bezier'])
def test_faceted_revolve_of_a_polygon_or_bezier_never_exceeds_the_distance_to_inside_points(n, kind):
    profile = sdf.polygon(REV_POLYGON) if kind == 'polygon' else sdf.bezier_path(REV_BEZIER)
    inside = _interior(profile)
    assert len(inside) > 50
    prim = sdf.revolve(TORUS_C, TILT, profile, REV_OFFSET, None, n)
    _assert_revolve_never_exceeds(prim, _turn(TORUS_C, TILT, inside, REV_OFFSET, n), 540 + n)


@pytest.mark.parametrize('turn', [np.pi, 1.5 * np.pi])
def test_faceted_partial_revolve_never_exceeds_the_distance_to_inside_points_with_its_wedge_faces(turn):
    profile = sdf.rect(*REV_HALF)
    prim = sdf.revolve(TORUS_C, TILT, profile, REV_OFFSET, [0.0, turn], 3)
    inside = _turn(TORUS_C, TILT, _interior(profile), REV_OFFSET, 3, span=(0.0, turn))
    assert len(inside) > 1000
    _assert_revolve_never_exceeds(prim, inside, 560 + int(turn))


def test_a_faceted_partial_revolve_keeps_the_exact_wedge():
    prim = sdf.revolve(np.zeros(3), None, sdf.rect(*REV_HALF), REV_OFFSET, [0.0, np.pi], 3)
    rho = REV_OFFSET * np.cos(np.pi / 3) / np.cos(0.3)  # on the ring, 0.3 rad before the wedge's first face
    p = np.array([[rho * np.sin(-0.3), 0.0, rho * np.cos(-0.3)]])
    assert prim(p)[0] == pytest.approx(rho * np.sin(0.3), abs=1e-9)  # the distance to that face's half-plane


def test_the_raw_faceted_revolve_distance_overestimates_so_the_lipschitz_factor_is_needed():
    profile = sdf.rect(*REV_HALF)
    prim = sdf.revolve(TORUS_C, TILT, profile, REV_OFFSET, None, 3)
    pts = _revolve_points(580)
    raw = prim(pts)
    out = raw > 0
    near = _nearest(pts, _turn(TORUS_C, TILT, _rect_border(*REV_HALF), REV_OFFSET, 3))
    assert (raw[out] > near[out] + TOL).any()


def _revolve_profiles():
    return {
        'circle': sdf.circle(0.15),
        'rect': sdf.rect(*REV_HALF),
        'chamfer': sdf.rect(*REV_HALF, chamfer=0.04),
        'round': sdf.rect(*REV_HALF, round_=0.04),
        'polygon': sdf.polygon(REV_POLYGON),
        'bezier': sdf.bezier_path(REV_BEZIER),
    }


def test_faceted_revolve_matches_between_numpy_and_numba():
    fast = _fast()
    from spritekiln.render import Scene
    from spritekiln.scene_ir import compile_scene

    pts = np.random.default_rng(61).uniform(-1.0, 1.0, (1500, 3))
    for name, profile in _revolve_profiles().items():
        for n in (3, 4, 5, 8):
            for angle in (None, [0.4, 2.5]):
                prim = sdf.revolve(TORUS_C, TILT, profile, REV_OFFSET, angle, n)
                np.testing.assert_allclose(
                    fast.distances(prim, pts), prim(pts), rtol=0, atol=TOL, err_msg=f'{name}, sides {n}, {angle}'
                )
    prim = sdf.revolve(TORUS_C, TILT, sdf.rect(*REV_HALF), REV_OFFSET, [0.4, 2.5], 5)
    group = sdf.Group('ring', 'm', [prim])
    ir = compile_scene(Scene([group], 0.0))
    assert group.lipschitz == pytest.approx(prim.lipschitz)
    for p in pts[:40]:
        want = group(p[None, :], exact_within=1e9)[0]
        got = fast.group(0, p[0], p[1], p[2], 1e9, ir.codes, ir.offs, ir.data, ir.gp, ir.gc, ir.gblend, ir.gb, ir.glip)
        assert abs(got - want) < TOL, f'at {p}'


def test_a_revolve_of_many_sides_is_close_to_the_round_one_and_of_three_is_not():
    profile = sdf.rect(*REV_HALF)
    pts = np.random.default_rng(67).uniform(-1.0, 1.0, (2000, 3))
    round_ = sdf.revolve(TORUS_C, TILT, profile, REV_OFFSET)(pts)
    q = (pts - TORUS_C) @ TILT
    rho = np.sqrt(q[:, 0] ** 2 + q[:, 2] ** 2)  # the error grows with the distance to the axis
    many = sdf.revolve(TORUS_C, TILT, profile, REV_OFFSET, None, 64)(pts)
    assert (np.abs(many - round_) <= rho * (1.0 / np.cos(np.pi / 64) - 1.0) + TOL).all()
    assert np.abs(sdf.revolve(TORUS_C, TILT, profile, REV_OFFSET, None, 3)(pts) - round_).max() > 0.05


@pytest.mark.parametrize('n', [3, 4, 5, 8])
def test_a_faceted_revolve_has_a_lipschitz_factor_of_one_over_cos_pi_over_n(n):
    profile = sdf.rect(*REV_HALF)
    for angle in (None, [0.0, np.pi]):
        prim = sdf.revolve(TORUS_C, TILT, profile, REV_OFFSET, angle, n)
        assert prim.lipschitz > 1.0
        assert prim.lipschitz == pytest.approx(1.0 / np.cos(np.pi / n))  # a partial turn does not change it


def test_a_revolve_without_sides_is_the_round_one_without_a_lipschitz_factor():
    profile = sdf.rect(*REV_HALF)
    for prim in (
        sdf.revolve(TORUS_C, TILT, profile, REV_OFFSET),
        sdf.revolve(TORUS_C, TILT, profile, REV_OFFSET, None, 0),
    ):
        assert getattr(prim, 'lipschitz', 1.0) == 1.0


# ---------------------------------------------------------------- torus and revolve in a spec, and the ceilings

SEVEN = {**PRIMS, **ROUNDS}  # every primitive `sides` facets


def _errors(tmp_path, body, sides):
    path = _write(tmp_path, f'  a:\n    material: steel\n    prims:\n      - {body % f"sides: {sides}"}\n')
    return S.check(S.load(path))[0]


@pytest.mark.parametrize('kind', list(SEVEN))
def test_sides_over_the_maximum_is_an_error_that_names_the_path(tmp_path, kind):
    errors = _errors(tmp_path, SEVEN[kind], 65)
    assert any(f'{kind}.sides' in e and 'maximum of 64' in e for e in errors), errors
    assert _errors(tmp_path, SEVEN[kind], 64) == []


@pytest.mark.parametrize('kind', list(ROUNDS))
def test_rings_over_the_maximum_is_an_error(tmp_path, kind):
    errors = _errors(tmp_path, ROUNDS[kind], '[8, 33]')
    assert any(f'{kind}.sides' in e and 'rings 33' in e and 'maximum of 32' in e for e in errors), errors
    assert _errors(tmp_path, ROUNDS[kind], '[8, 32]') == []


def test_the_tube_sides_of_a_torus_have_a_maximum_and_a_minimum(tmp_path):
    errors = _errors(tmp_path, PRIMS['torus'], '[8, 65]')
    assert any('torus.sides' in e and 'tube sides 65' in e and 'maximum of 64' in e for e in errors), errors
    assert _errors(tmp_path, PRIMS['torus'], '[8, 64]') == []
    for bad in ('2', '3.5', 'true', '"4"', '0'):
        errors = _errors(tmp_path, PRIMS['torus'], f'[8, {bad}]')
        assert any('torus.sides' in e and 'tube sides' in e and 'at least 3' in e for e in errors), (bad, errors)
    assert any('torus.sides' in e and 'exactly 2' in e for e in _errors(tmp_path, PRIMS['torus'], '[8]'))


@pytest.mark.parametrize('kind', list(SEVEN))
def test_a_huge_sides_is_refused_before_anything_is_built(tmp_path, monkeypatch, kind):
    import tracemalloc

    from spritekiln import rig

    def spy(*args, **kwargs):
        raise AssertionError('a primitive was built for a spec that is over the ceiling')

    monkeypatch.setattr(sdf, 'facet_planes', spy)
    for name in ('sphere', 'ellipsoid', 'round_cone', 'cylinder', 'torus', 'revolve'):
        monkeypatch.setattr(rig, name, spy)
    huge = 10**9
    options = [huge]
    if kind in ROUNDS:
        options += [f'[{huge}, 4]', f'[8, {huge}]']
    if kind == 'torus':
        options += [f'[{huge}, 4]', f'[8, {huge}]']
    specs = [  # loaded as written: every variant goes to the same file
        S.load(_write(tmp_path, f'  a:\n    material: steel\n    prims:\n      - {SEVEN[kind] % f"sides: {o}"}\n'))
        for o in options
    ]
    tracemalloc.start()
    try:
        results = [S.check(s)[0] for s in specs]
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert peak < 50 * 1024 * 1024
    for errors in results:
        assert any(f'{kind}.sides' in e and 'maximum' in e for e in errors), errors


def test_torus_takes_a_pair_revolve_does_not_and_the_round_ones_keep_theirs(tmp_path):
    assert _errors(tmp_path, PRIMS['torus'], '[6, 4]') == []
    assert _errors(tmp_path, PRIMS['torus'], '6') == []
    errors = _errors(tmp_path, PRIMS['revolve'], '[6, 4]')
    assert any('revolve.sides' in e and 'one whole number' in e for e in errors), errors
    for kind, body in ROUNDS.items():
        assert _errors(tmp_path, body, '[8, 2]') == [], kind
        errors = _errors(tmp_path, body, '[8, 1]')
        assert any(f'{kind}.sides' in e and 'rings' in e and 'at least 2' in e for e in errors), errors


def test_the_schema_refuses_what_the_ceilings_refuse():
    defs = schema.schema()['$defs']
    for name, ok, bad in (
        ('sides', [3, 64], [65, 2, 3.5]),
        ('sides_round', [64, [8, 32], [3, 2]], [65, [8, 33], [65, 2], [8, 1]]),
        ('sides_torus', [3, 64, [8, 64], [3, 3]], [65, [8, 65], [65, 4], [8, 2], [8], [8, 3.5], 2]),
    ):
        ref = {'$defs': defs, '$ref': f'#/$defs/{name}'}
        for value in ok:
            jsonschema.validate(value, ref)
        for value in bad:
            with pytest.raises(jsonschema.ValidationError):
                jsonschema.validate(value, ref)


def test_the_schema_takes_sides_on_a_torus_and_a_revolve_and_a_pair_on_the_torus_only():
    validator = jsonschema.Draft202012Validator({'$defs': schema.schema()['$defs'], '$ref': '#/$defs/prim'})
    torus = lambda sides: {'torus': {'c': [0, 0, 0], 'R': 0.3, 'r': 0.05, 'sides': sides}}  # noqa: E731
    revolve = lambda sides: {'revolve': {'profile': {'circle': 0.05}, 'sides': sides}}  # noqa: E731
    for doc in (torus(6), torus([6, 4]), revolve(6)):
        assert not list(validator.iter_errors(doc)), doc
    for doc in (torus(65), torus([8, 65]), revolve([6, 4]), revolve(65)):
        assert list(validator.iter_errors(doc)), doc


def test_the_no_sides_message_lists_torus_and_revolve(tmp_path):
    from spritekiln import rig

    assert 'torus' in rig.SIDES_KINDS and 'revolve' in rig.SIDES_KINDS
    errors = _errors(tmp_path, '{box: {c: [0, 0, 0], half: [0.1, 0.1, 0.1], %s}}', 4)
    assert any('a box has no sides' in e and 'torus, revolve' in e for e in errors), errors
    assert 'torus' not in OTHERS and 'revolve' not in OTHERS


def _ring_group(tmp_path, name, prim, cut=''):
    """The group of a one-part spec, as the rig builds it."""
    folder = tmp_path / name
    folder.mkdir()
    parts = f'  a:\n    material: steel\n    prims:\n      - {prim}\n' + (f'    cut:\n      - {cut}\n' if cut else '')
    spec = S.load(_write(folder, parts))
    return build(spec, rest_env(spec, 0.0))[0][0]


RING_BODY = {  # (the primitive with a hole for modifiers, its faces round the axis)
    'torus': ('{torus: {c: [0.05, 0.02, 0], R: 0.25, r: 0.08, sides: [6, 4]%s}}', 6),
    'revolve': ('{revolve: {profile: {circle: 0.08}, offset: 0.25, sides: 5%s}}', 5),
}
MODIFIERS_OF_A_RING = {
    'shell': [', shell: 0.01'],
    'twist': [', twist: 0.8'],
    'bend': [', bend: 0.4'],
    'elongate': [', elongate: [0.1, 0, 0.05]'],
    'rot and align': [', rot: [0.3, 0.2, 0.4]', ', align: [[0, 0, 0], [0.2, 0.5, 0.1]]'],
}


def _numba_equals_numpy(group, seed):
    fast = _fast()
    from spritekiln.render import Scene
    from spritekiln.scene_ir import compile_scene

    pts = np.random.default_rng(seed).uniform(-0.7, 0.7, (300, 3))
    ir = compile_scene(Scene([group], 0.0))
    numba = [fast.group(0, *p, 1e9, ir.codes, ir.offs, ir.data, ir.gp, ir.gc, ir.gblend, ir.gb, ir.glip) for p in pts]
    np.testing.assert_allclose(numba, group(pts, exact_within=1e9), rtol=0, atol=TOL)


@pytest.mark.parametrize('modifier', list(MODIFIERS_OF_A_RING))
def test_a_faceted_ring_keeps_its_lipschitz_and_matches_between_numpy_and_numba_under_a_modifier(tmp_path, modifier):
    for kind, (body, n) in RING_BODY.items():
        plain = _ring_group(tmp_path, f'{kind}_plain', body % '')
        assert plain.lipschitz == pytest.approx(1.0 / np.cos(np.pi / n))
        for i, extra in enumerate(MODIFIERS_OF_A_RING[modifier]):
            group = _ring_group(tmp_path, f'{kind}_{i}', body % extra)
            assert group.lipschitz >= plain.lipschitz - 1e-12, (kind, extra)
            if modifier in ('twist', 'bend'):
                assert group.lipschitz > plain.lipschitz, (kind, extra)  # they multiply the factor
            _numba_equals_numpy(group, 71 + i)


def test_a_faceted_ring_cutting_and_cut_matches_between_numpy_and_numba(tmp_path):
    for kind, (body, n) in RING_BODY.items():
        bite = '{sphere: {c: [0.3, 0.05, 0.1], r: 0.12}}'
        cut_ring = _ring_group(tmp_path, f'{kind}_cut', body % '', bite)
        assert cut_ring.lipschitz == pytest.approx(1.0 / np.cos(np.pi / n))
        _numba_equals_numpy(cut_ring, 73)
        slab = '{box: {c: [0, 0, 0], half: [0.4, 0.1, 0.4]}}'
        cutter = _ring_group(tmp_path, f'{kind}_cutter', slab, body % '')  # the group takes the cut's factor too
        assert cutter.lipschitz >= 1.0 / np.cos(np.pi / n) - 1e-12
        _numba_equals_numpy(cutter, 79)


@pytest.mark.parametrize('kind', list(RING_BODY))
def test_the_mirrored_twin_of_a_faceted_ring_is_the_mirror_image(tmp_path, kind):
    body, _ = RING_BODY[kind]
    prim = body % ', rot: [0.3, 0.2, 0.4]'
    parts = f'  ring_L:\n    material: steel\n    space: hips\n    prims:\n      - {prim}\n'
    spec = S.load(_write(tmp_path, parts))
    groups = {g.name: g for g in build(spec, rest_env(spec, 0.0))[0]}
    gl, gr = groups['ring_L'], groups['ring_R']
    p = gl.bc + np.random.default_rng(3).uniform(-1, 1, (3000, 3)) * gl.br
    np.testing.assert_allclose(gr(p * [-1, 1, 1], exact_within=10), gl(p, exact_within=10), atol=TOL)


@pytest.mark.parametrize('kind', list(RING_BODY))
def test_a_smooth_blend_on_a_faceted_ring_warns_and_blend_zero_does_not(tmp_path, kind):
    body, _ = RING_BODY[kind]

    def warnings_of(blend):
        path = _write(tmp_path, f'  a:\n    material: steel\n    blend: {blend}\n    prims:\n      - {body % ""}\n')
        errors, warnings = S.check(S.load(path))
        assert errors == []
        return [w for w in warnings if 'sides' in w]

    assert any(f'{kind}.sides' in w and 'blend 0.05' in w and 'blend: 0' in w for w in warnings_of(0.05))
    assert warnings_of(0) == []
