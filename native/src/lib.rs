//! Optional Rust acceleration for the PokeVictoria engine.
//!
//! Every function here reproduces, bit for bit, the pure-Python code it replaces
//! (engine/grid.py, engine/movement.py, engine/spatial.py): same samples, same
//! visiting order, same floating-point operations. The engine falls back to the
//! Python code when this module is missing, so it must never change a result.

use pyo3::intern;
use pyo3::prelude::*;
use pyo3::types::{PyDict, PyList};
use std::collections::HashMap;
use std::hash::{BuildHasherDefault, Hasher};

/// FxHash (rustc's): fast hasher for integer keys. Used only in maps where
/// nothing depends on the iteration order (lookups and membership).
#[derive(Default)]
struct Fx(u64);
impl Hasher for Fx {
    #[inline]
    fn write(&mut self, bytes: &[u8]) {
        for &b in bytes {
            self.write_u64(b as u64);
        }
    }
    #[inline]
    fn write_u64(&mut self, i: u64) {
        self.0 = (self.0.rotate_left(5) ^ i).wrapping_mul(0x517cc1b727220a95);
    }
    #[inline]
    fn write_i64(&mut self, i: i64) {
        self.write_u64(i as u64);
    }
    #[inline]
    fn finish(&self) -> u64 {
        self.0
    }
}
type FxBuild = BuildHasherDefault<Fx>;

const TILE_BUSH: u8 = 4;
const TILE_PILLAR: u8 = 7;
const RES: usize = 8; // fine cells per tile (engine/wall_shape.RES)
const WALL_R_MAX: f64 = 0.42; // movement._WALL_R_MAX
const SHAPE_FRACS: [f64; 5] = [0.2, 0.4, 0.6, 0.8, 1.0];
const ARRIVE_EPS: f64 = 0.02; // movement._ARRIVE_EPS

// ---------------------------------------------------------------------------
// math.hypot, exactly as CPython's vector_norm (Modules/mathmodule.c, 3.10+).

#[inline]
fn dl_mul(x: f64, y: f64) -> (f64, f64) {
    let z = x * y;
    (z, x.mul_add(y, -z))
}

#[inline]
fn dl_fast_sum(a: f64, b: f64) -> (f64, f64) {
    let x = a + b;
    let z = x - a;
    (x, b - z)
}

fn vector_norm(vec: &mut [f64], max: f64) -> f64 {
    if max.is_infinite() {
        return max;
    }
    if vec.iter().any(|v| v.is_nan()) {
        return f64::NAN;
    }
    if max == 0.0 || vec.len() <= 1 {
        return max;
    }
    let max_e = frexp_exp(max);
    if max_e < -1023 {
        for v in vec.iter_mut() {
            *v /= f64::MIN_POSITIVE;
        }
        return f64::MIN_POSITIVE * vector_norm(vec, max / f64::MIN_POSITIVE);
    }
    let scale = ldexp1(-max_e);
    let (mut csum, mut frac1, mut frac2) = (1.0f64, 0.0f64, 0.0f64);
    for &v in vec.iter() {
        let x = v * scale;
        let pr = dl_mul(x, x);
        let sm = dl_fast_sum(csum, pr.0);
        csum = sm.0;
        frac1 += pr.1;
        frac2 += sm.1;
    }
    let mut h = (csum - 1.0 + (frac1 + frac2)).sqrt();
    let pr = dl_mul(-h, h);
    let sm = dl_fast_sum(csum, pr.0);
    csum = sm.0;
    frac1 += pr.1;
    frac2 += sm.1;
    let x = csum - 1.0 + (frac1 + frac2);
    h += x / (2.0 * h);
    h / scale
}

/// Exponent e of frexp(v) (v = m * 2^e, 0.5 <= m < 1), v finite and > 0.
fn frexp_exp(v: f64) -> i32 {
    let bits = v.to_bits();
    let exp = ((bits >> 52) & 0x7ff) as i32;
    if exp == 0 {
        // subnormal
        let mant = bits & ((1u64 << 52) - 1);
        let lz = mant.leading_zeros() as i32 - 12; // zeros inside the 52-bit field
        -1022 - lz
    } else {
        exp - 1022
    }
}

/// 2^e as f64 (exact, subnormal results included).
fn ldexp1(e: i32) -> f64 {
    if e >= -1022 {
        f64::from_bits(((e + 1023) as u64) << 52)
    } else {
        f64::from_bits(1u64 << (e + 1074))
    }
}

#[inline]
fn hypot(x: f64, y: f64) -> f64 {
    let (ax, ay) = (x.abs(), y.abs());
    let mut v = [ax, ay];
    // CPython: max over the abs values; NaN handled inside.
    let m = if ay > ax { ay } else { ax };
    vector_norm(&mut v, m)
}

#[pyfunction]
fn py_hypot(x: f64, y: f64) -> f64 {
    hypot(x, y)
}

// ---------------------------------------------------------------------------

/// Read-only snapshot of a Grid with the wall shape on (Grid._shape_on True).
#[pyclass(frozen)]
struct GridView {
    w: usize,
    h: usize,
    tiles: Vec<u8>,     // row-major [y * w + x]
    fine: Vec<u8>,      // _shape_b: (h*8) x (w*8)
    any_t: Vec<u8>,     // _shape_any_b: per tile
    dirs: Vec<(f64, f64)>, // movement._SHAPE_DIRS (computed in Python: same libm)
    steer: Vec<(f64, f64)>, // cos/sin of movement._STEER_ANGLES (computed in Python)
    dir_unit: [(f64, f64); 8], // vec._DIR_UNIT
}

/// Result of movement._slide.
enum Slide {
    Same,           // returned nxt itself (`moved is target`)
    Axis(f64, f64), // slid along one axis
    Blocked,        // None
}

impl GridView {
    #[inline]
    fn tile(&self, x: usize, y: usize) -> u8 {
        self.tiles[y * self.w + x]
    }

    #[inline]
    fn in_bounds_f(&self, px: f64, py: f64) -> bool {
        0.0 <= px && px < self.w as f64 && 0.0 <= py && py < self.h as f64
    }

    #[inline]
    fn fine_at(&self, px: f64, py: f64) -> bool {
        let fy = (py * 8.0) as usize;
        let fx = (px * 8.0) as usize;
        self.fine[fy * self.w * RES + fx] != 0
    }

    #[inline]
    fn walkable_point(&self, px: f64, py: f64, bb: bool) -> bool {
        if !self.in_bounds_f(px, py) {
            return false;
        }
        let t = self.tile(px as usize, py as usize);
        if t == TILE_PILLAR || (bb && t == TILE_BUSH) {
            return false;
        }
        !self.fine_at(px, py)
    }

    #[inline]
    fn blocked(&self, px: f64, py: f64) -> bool {
        self.in_bounds_f(px, py) && self.fine_at(px, py)
    }

    fn near(&self, px: f64, py: f64, r: f64) -> bool {
        let (w, h) = (self.w as i64, self.h as i64);
        let x0 = ((px - r).floor() as i64).max(0);
        let x1 = ((px + r).floor() as i64).min(w - 1);
        let y0 = ((py - r).floor() as i64).max(0);
        let y1 = ((py + r).floor() as i64).min(h - 1);
        let mut ty = y0;
        while ty <= y1 {
            let mut tx = x0;
            while tx <= x1 {
                if self.any_t[(ty * w + tx) as usize] != 0 {
                    return true;
                }
                tx += 1;
            }
            ty += 1;
        }
        false
    }

    fn los(&self, ax: f64, ay: f64, bx: f64, by: f64, bb: bool) -> bool {
        let (dx, dy) = (bx - ax, by - ay);
        let dist = hypot(dx, dy);
        if dist < 1e-9 {
            return self.walkable_point(ax, ay, bb);
        }
        let steps = (dist * 4.0) as i64 + 1;
        let sf = steps as f64;
        let fw = self.w * RES;
        for i in 0..=steps {
            let t = i as f64 / sf;
            let x = ax + dx * t;
            let y = ay + dy * t;
            if !self.in_bounds_f(x, y) {
                return false;
            }
            if self.fine[(y * 8.0) as usize * fw + (x * 8.0) as usize] != 0 {
                return false;
            }
            let tt = self.tile(x as usize, y as usize);
            if tt == TILE_PILLAR || (bb && tt == TILE_BUSH) {
                return false;
            }
        }
        true
    }

    fn shape_push(&self, px: f64, py: f64, r: f64) -> Option<(f64, f64)> {
        if self.blocked(px, py) {
            return None;
        }
        let (mut sx, mut sy, mut deep) = (0.0f64, 0.0f64, 0.0f64);
        for &(c, s) in self.dirs.iter() {
            for &f in SHAPE_FRACS.iter() {
                if self.blocked(px + c * r * f, py + s * r * f) {
                    let d = r * (1.0 - f) + 0.2 * r;
                    sx -= c * d;
                    sy -= s * d;
                    if d > deep {
                        deep = d;
                    }
                    break;
                }
            }
        }
        if deep <= 0.0 {
            return None;
        }
        let n = hypot(sx, sy);
        if n < 1e-9 {
            return None;
        }
        Some((px + sx / n * deep, py + sy / n * deep))
    }

    /// movement._keep_off_walls with the shape on; r already = min(radius, 0.42).
    fn keep_off(&self, px0: f64, py0: f64, r: f64, bb: bool) -> (f64, f64) {
        let (mut px, mut py) = (px0, py0);
        let cx = px.floor() as i64;
        let cy = py.floor() as i64;
        let (w, h) = (self.w as i64, self.h as i64);
        for _ in 0..2 {
            let mut moved = false;
            for ty in (cy - 1)..(cy + 2) {
                for tx in (cx - 1)..(cx + 2) {
                    if 0 <= tx && tx < w && 0 <= ty && ty < h {
                        let t = self.tile(tx as usize, ty as usize);
                        if !(t == TILE_PILLAR || (bb && t == TILE_BUSH)) {
                            continue;
                        }
                    }
                    let (txf, tyf) = (tx as f64, ty as f64);
                    // min(max(px, tx), tx + 1): equal values whichever side wins.
                    let qx = px.max(txf).min(txf + 1.0);
                    let qy = py.max(tyf).min(tyf + 1.0);
                    let (dx, dy) = (px - qx, py - qy);
                    let d2 = dx * dx + dy * dy;
                    if d2 >= r * r || d2 < 1e-12 {
                        continue;
                    }
                    let d = d2.sqrt();
                    let k = (r - d) / d;
                    let (nx, ny) = (px + dx * k, py + dy * k);
                    if self.walkable_point(nx, ny, bb) {
                        px = nx;
                        py = ny;
                        moved = true;
                    }
                }
            }
            if self.near(px, py, r) {
                if let Some((nx, ny)) = self.shape_push(px, py, r) {
                    if self.walkable_point(nx, ny, bb) {
                        px = nx;
                        py = ny;
                        moved = true;
                    }
                }
            }
            if !moved {
                break;
            }
        }
        (px, py)
    }

    /// movement._in_pillar (tile_at is TILE_WALL out of bounds).
    #[inline]
    fn in_pillar(&self, px: f64, py: f64) -> bool {
        let (x, y) = (px.floor(), py.floor());
        if !(x >= 0.0 && y >= 0.0 && x < self.w as f64 && y < self.h as f64) {
            return false;
        }
        self.tile(x as usize, y as usize) == TILE_PILLAR
    }

    /// vec.direction_index.
    fn direction_index(&self, dx: f64, dy: f64) -> i64 {
        if dx == 0.0 && dy == 0.0 {
            return 0;
        }
        let inv = 1.0 / hypot(dx, dy);
        let (nx, ny) = (dx * inv, dy * inv);
        let (mut best_i, mut best_dot) = (0i64, -2.0f64);
        for (i, &(ux, uy)) in self.dir_unit.iter().enumerate() {
            let d = nx * ux + ny * uy;
            if d > best_dot {
                best_dot = d;
                best_i = i as i64;
            }
        }
        best_i
    }

    /// movement._steer.
    fn steer(&self, px: f64, py: f64, sx: f64, sy: f64) -> Option<(f64, f64)> {
        for &(ca, sa) in self.steer.iter() {
            let ax = px + (sx * ca - sy * sa);
            let ay = py + (sx * sa + sy * ca);
            if !self.in_pillar(ax, ay) && self.walkable_point(ax, ay, false) {
                return Some((ax, ay));
            }
        }
        None
    }

    /// movement._slide.
    fn slide(&self, px: f64, py: f64, nx: f64, ny: f64, bb: bool) -> Slide {
        if self.walkable_point(nx, ny, bb)
            && (px.floor() == nx.floor() || py.floor() == ny.floor()
                || self.walkable_point(nx, py, bb) || self.walkable_point(px, ny, bb)) {
            return Slide::Same;
        }
        let (ax, ay) = ((nx, py), (px, ny));
        let cand = if (nx - px).abs() >= (ny - py).abs() { [ax, ay] } else { [ay, ax] };
        for (cx, cy) in cand {
            if (cx != px || cy != py) && self.walkable_point(cx, cy, bb) {
                return Slide::Axis(cx, cy);
            }
        }
        Slide::Blocked
    }

    /// movement._move_out (+ _keep_off_walls) on index i.
    #[inline]
    fn move_out(&self, xs: &mut [f64], ys: &mut [f64], i: usize, ox: f64, oy: f64,
                kr: f64, bb: bool) {
        let nx = xs[i] + ox;
        let ny = ys[i] + oy;
        if self.walkable_point(nx, ny, bb) {
            let (px, py) = self.keep_off(nx, ny, kr, bb);
            xs[i] = px;
            ys[i] = py;
        }
    }

    /// The waypoint loop of movement.advance_unit (grid present, shape on) on n
    /// waypoints read through `wp` (in order, only as far as the loop gets).
    #[allow(clippy::too_many_arguments)]
    pub(crate) fn advance_with<F>(&self, px0: f64, py0: f64, n: usize, mut wp: F, budget0: f64,
                                  bb: bool, airborne: bool, keep_r: f64) -> PyResult<(f64, f64, usize, i64)>
    where
        F: FnMut(usize) -> PyResult<(f64, f64)>,
    {
        let (mut px, mut py) = (px0, py0);
        let mut budget = budget0;
        let mut i = 0usize;
        let mut facing = -1i64;
        let blocked = |x: f64, y: f64| !airborne && !self.walkable_point(x, y, bb);
        while budget > 1e-9 && i < n {
            let (tx, ty) = wp(i)?;
            let (tox, toy) = (tx - px, ty - py);
            let d = hypot(tox, toy);
            // Vec2.normalized
            let (ux, uy) = if d < 1e-9 { (0.0, 0.0) } else { (tox / d, toy / d) };
            if d > ARRIVE_EPS {
                let m = if d < budget { d } else { budget };
                let (sx, sy) = (ux * m, uy * m);
                let (qx, qy) = (px + sx, py + sy);
                let step_in = self.in_pillar(qx, qy);
                if step_in || self.in_pillar(tx, ty) {
                    let alt = if step_in { self.steer(px, py, sx, sy) } else { Some((qx, qy)) };
                    if let Some((ax, ay)) = alt {
                        if !blocked(ax, ay) {
                            px = ax;
                            py = ay;
                        }
                    }
                    facing = self.direction_index(tox, toy);
                    break;
                }
            }
            if d <= ARRIVE_EPS {
                if blocked(tx, ty) {
                    break;
                }
                px = tx;
                py = ty;
                i += 1;
                continue;
            }
            if d <= budget {
                if blocked(tx, ty) {
                    break;
                }
                if !airborne {
                    match self.slide(px, py, tx, ty, bb) {
                        Slide::Blocked => break,
                        Slide::Axis(mx, my) => {
                            px = mx;
                            py = my;
                            facing = self.direction_index(tox, toy);
                            break;
                        }
                        Slide::Same => {}
                    }
                }
                px = tx;
                py = ty;
                budget -= d;
                facing = self.direction_index(tox, toy);
                i += 1;
            } else {
                let (mut nx, mut ny) = (px + ux * budget, py + uy * budget);
                if !airborne {
                    match self.slide(px, py, nx, ny, bb) {
                        Slide::Blocked => {
                            facing = self.direction_index(tox, toy);
                            break;
                        }
                        Slide::Axis(mx, my) => {
                            nx = mx;
                            ny = my;
                        }
                        Slide::Same => {}
                    }
                }
                px = nx;
                py = ny;
                facing = self.direction_index(tox, toy);
                break;
            }
        }
        if !airborne {
            let (qx, qy) = self.keep_off(px, py, keep_r, bb);
            px = qx;
            py = qy;
        }
        Ok((px, py, i, facing))
    }

    /// movement.advance_unit (grid present, shape on) except the `pos` write:
    /// writes path/facing/moving like before and returns the new position, or
    /// None when the unit stands inside a wall on the ground (or its path is not
    /// a list): Python then runs its own path for it.
    fn step_core(&self, unit: &Bound<'_, PyAny>, dt: f64, a: &UnitAttrs) -> PyResult<Option<(f64, f64)>> {
        let py = unit.py();
        let (bb, px, py0) = (a.bb, a.x, a.y);
        let ground = a.air_z <= 0.0;
        if ground && !self.walkable_point(px, py0, bb) {
            return Ok(None);
        }
        let path_any = unit.getattr(intern!(py, "path"))?;
        let path = match path_any.cast::<PyList>() {
            Ok(l) => l.clone(),
            Err(_) => return Ok(None),
        };
        let keep_r: f64 = match a.radius {
            Some(r) => if r < WALL_R_MAX { r } else { WALL_R_MAX },
            None => 0.35,
        };
        if path.len() == 0 {
            unit.setattr(intern!(py, "moving"), false)?;
            if ground {
                return Ok(Some(self.keep_off(px, py0, keep_r, bb)));
            }
            return Ok(Some((px, py0)));
        }
        let airborne = a.air_z > 0.0;
        let speed: f64 = unit.getattr(intern!(py, "speed"))?.extract()?;
        let (x, y, n, f) = self.advance(px, py0, &path, speed * dt, bb, airborne, keep_r)?;
        if n > 0 {
            path.del_slice(0, n)?;
        }
        if f >= 0 {
            unit.setattr(intern!(py, "facing"), f)?;
        }
        unit.setattr(intern!(py, "moving"), path.len() > 0)?;
        Ok(Some((x, y)))
    }
}

/// The unit attributes the movement step and the collisions both need, read
/// once: bush_blocks, air_z (0 if missing), pos, radius (None if missing).
struct UnitAttrs {
    bb: bool,
    air_z: f64,
    x: f64,
    y: f64,
    radius: Option<f64>,
}

impl UnitAttrs {
    fn read(u: &Bound<'_, PyAny>) -> PyResult<Self> {
        let py = u.py();
        let bb = attr_truthy(u, intern!(py, "bush_blocks"));
        let air_z: f64 = match u.getattr(intern!(py, "air_z")) {
            Ok(v) => v.extract()?,
            Err(_) => 0.0,
        };
        let (x, y) = pos_of(u)?;
        let radius = match u.getattr(intern!(py, "radius")) {
            Ok(v) => Some(v.extract::<f64>()?),
            Err(_) => None,
        };
        Ok(UnitAttrs { bb, air_z, x, y, radius })
    }
}

#[inline]
fn cell_key(x: f64, y: f64) -> (i64, i64) {
    // SpatialHash._key with cell_size 2.0 (inv = 0.5, exact).
    ((x * 0.5).floor() as i64, (y * 0.5).floor() as i64)
}

#[pymethods]
impl GridView {
    #[new]
    fn new(w: usize, h: usize, tiles: Vec<u8>, fine: Vec<u8>, any_t: Vec<u8>,
           dirs: Vec<(f64, f64)>, steer: Vec<(f64, f64)>) -> PyResult<Self> {
        if tiles.len() != w * h || any_t.len() != w * h || fine.len() != w * h * RES * RES {
            return Err(pyo3::exceptions::PyValueError::new_err("GridView: bad buffer sizes"));
        }
        // vec._DIR_UNIT = [Vec2(dx, dy).normalized() for DIR_VECTORS]
        let raw: [(f64, f64); 8] = [(0.0, 1.0), (1.0, 1.0), (1.0, 0.0), (1.0, -1.0),
                                    (0.0, -1.0), (-1.0, -1.0), (-1.0, 0.0), (-1.0, 1.0)];
        let mut dir_unit = [(0.0, 0.0); 8];
        for (i, &(x, y)) in raw.iter().enumerate() {
            let l = hypot(x, y);
            dir_unit[i] = (x / l, y / l);
        }
        Ok(GridView { w, h, tiles, fine, any_t, dirs, steer, dir_unit })
    }

    /// direction_index (for tests against vec.direction_index).
    fn direction_index_py(&self, dx: f64, dy: f64) -> i64 {
        self.direction_index(dx, dy)
    }

    /// The waypoint loop of movement.advance_unit (grid present, shape on).
    /// path: list of Vec2 (read, not modified). Returns (x, y, waypoints
    /// consumed, last facing or -1). keep_r = min(radius, 0.42) for the final
    /// _keep_off_walls (skipped in the air).
    #[allow(clippy::too_many_arguments)]
    fn advance(&self, px0: f64, py0: f64, path: &Bound<'_, PyList>, budget0: f64,
               bb: bool, airborne: bool, keep_r: f64) -> PyResult<(f64, f64, usize, i64)> {
        let pyh = path.py();
        let (kx, ky) = (intern!(pyh, "x"), intern!(pyh, "y"));
        self.advance_with(px0, py0, path.len(), |i| {
            let t = path.get_item(i)?;
            Ok((t.getattr(kx)?.extract()?, t.getattr(ky)?.extract()?))
        }, budget0, bb, airborne, keep_r)
    }

    /// The whole movement.advance_unit (grid present, shape on), reading and
    /// writing the unit's attributes. Returns False (nothing changed) when the
    /// unit stands inside a wall on the ground: Python then runs its own path
    /// (anti-stuck search + loop).
    fn step_unit(&self, unit: &Bound<'_, PyAny>, dt: f64, vec2: &Bound<'_, PyAny>) -> PyResult<bool> {
        let py = unit.py();
        let a = UnitAttrs::read(unit)?;
        match self.step_core(unit, dt, &a)? {
            None => Ok(false),
            Some((x, y)) => {
                if x != a.x || y != a.y {
                    unit.setattr(intern!(py, "pos"), new_vec2(vec2, x, y)?)?;
                }
                Ok(true)
            }
        }
    }

    /// World.tick's whole native movement in ONE call: step_units, then (when no
    /// unit was left to Python) collide_units on the positions in memory, so each
    /// unit's attributes are read once and its `pos` written at most once.
    /// Same arithmetic, same order as the two calls. Returns (bad, hits):
    /// - bad not empty: units Python must step itself (centre inside a wall). The
    ///   stepped positions are written as step_units does, collisions NOT done:
    ///   the caller runs advance_unit on those, then collide_units as before.
    /// - bad empty: collisions done; hits as collide_units returns them.
    fn step_collide_units(&self, units: &Bound<'_, PyList>, dt: f64, vec2: &Bound<'_, PyAny>,
                          iterations: usize, obstacles: Vec<(f64, f64, f64)>)
                          -> PyResult<(Vec<usize>, Vec<usize>)> {
        let py = units.py();
        let kpos = intern!(py, "pos");
        let n = units.len();
        let mut objs = Vec::with_capacity(n);
        let mut attrs: Vec<UnitAttrs> = Vec::with_capacity(n);
        let mut stepped: Vec<(f64, f64)> = Vec::with_capacity(n);
        let mut bad = Vec::new();
        for (i, u) in units.iter().enumerate() {
            let a = UnitAttrs::read(&u)?;
            match self.step_core(&u, dt, &a)? {
                Some(p) => stepped.push(p),
                None => {
                    bad.push(i);
                    stepped.push((a.x, a.y));
                }
            }
            attrs.push(a);
            objs.push(u);
        }
        if !bad.is_empty() {
            for (k, u) in objs.iter().enumerate() {
                let (x, y) = stepped[k];
                if x != attrs[k].x || y != attrs[k].y {
                    u.setattr(kpos, new_vec2(vec2, x, y)?)?;
                }
            }
            return Ok((bad, Vec::new()));
        }
        // collide_units on the stepped positions (ground units only).
        let mut idx: Vec<usize> = Vec::with_capacity(n);
        let (mut xs, mut ys, mut rs, mut ids, mut bbs) = (Vec::new(), Vec::new(), Vec::new(), Vec::new(), Vec::new());
        for (k, a) in attrs.iter().enumerate() {
            if a.air_z > 0.0 {
                continue;
            }
            idx.push(k);
            xs.push(stepped[k].0);
            ys.push(stepped[k].1);
            rs.push(a.radius.ok_or_else(|| pyo3::exceptions::PyAttributeError::new_err("radius"))?);
            ids.push(objs[k].getattr(intern!(py, "id"))?.extract::<i64>()?);
            bbs.push(a.bb);
        }
        let rads = rs.clone();
        let (nx, ny) = self.resolve_collisions(xs, ys, rs, ids, bbs, iterations);
        let mut fin = stepped;
        for (j, &k) in idx.iter().enumerate() {
            fin[k] = (nx[j], ny[j]);
        }
        for (k, u) in objs.iter().enumerate() {
            let (x, y) = fin[k];
            if x != attrs[k].x || y != attrs[k].y {
                u.setattr(kpos, new_vec2(vec2, x, y)?)?;
            }
        }
        let mut hits = Vec::new();
        for j in 0..idx.len() {
            for &(ox, oy, r) in &obstacles {
                let dx = nx[j] - ox;
                let dy = ny[j] - oy;
                let min_d = r + rads[j];
                if dx * dx + dy * dy < min_d * min_d {
                    hits.push(idx[j]);
                    break;
                }
            }
        }
        Ok((bad, hits))
    }

    /// World.tick's loop `for u in movers: advance_unit(u, dt, grid)` in one
    /// call: step_unit on each unit, in order. Returns the indices it could not
    /// handle (centre inside a wall on the ground): Python runs those itself.
    fn step_units(&self, units: &Bound<'_, PyList>, dt: f64, vec2: &Bound<'_, PyAny>) -> PyResult<Vec<usize>> {
        let mut bad = Vec::new();
        for (i, u) in units.iter().enumerate() {
            if !self.step_unit(&u, dt, vec2)? {
                bad.push(i);
            }
        }
        Ok(bad)
    }

    /// movement.resolve_collisions on the unit objects: skips the airborne
    /// (air_z > 0), reads pos/radius/id/bush_blocks, writes back only the
    /// positions that changed (new Vec2), like the Python wrapper.
    /// Also returns, like obstacle_hits on the positions after the collisions,
    /// the indices (in `units`) of the ground units touching an obstacle.
    fn collide_units(&self, units: &Bound<'_, PyList>, vec2: &Bound<'_, PyAny>, iterations: usize,
                     obstacles: Vec<(f64, f64, f64)>) -> PyResult<Vec<usize>> {
        let py = units.py();
        let mut objs = Vec::with_capacity(units.len());
        let mut idx: Vec<usize> = Vec::with_capacity(units.len());
        let (mut xs, mut ys, mut rs, mut ids, mut bbs) = (Vec::new(), Vec::new(), Vec::new(), Vec::new(), Vec::new());
        for (i, u) in units.iter().enumerate() {
            let air_z: f64 = match u.getattr(intern!(py, "air_z")) {
                Ok(v) => v.extract()?,
                Err(_) => 0.0,
            };
            if air_z > 0.0 {
                continue;
            }
            idx.push(i);
            let (x, y) = pos_of(&u)?;
            xs.push(x);
            ys.push(y);
            rs.push(u.getattr(intern!(py, "radius"))?.extract::<f64>()?);
            ids.push(u.getattr(intern!(py, "id"))?.extract::<i64>()?);
            bbs.push(attr_truthy(&u, intern!(py, "bush_blocks")));
            objs.push(u);
        }
        let (x0, y0) = (xs.clone(), ys.clone());
        let rads = rs.clone();
        let (nx, ny) = self.resolve_collisions(xs, ys, rs, ids, bbs, iterations);
        let kpos = intern!(py, "pos");
        for (k, u) in objs.iter().enumerate() {
            if nx[k] != x0[k] || ny[k] != y0[k] {
                u.setattr(kpos, new_vec2(vec2, nx[k], ny[k])?)?;
            }
        }
        let mut hits = Vec::new();
        for k in 0..objs.len() {
            for &(ox, oy, r) in &obstacles {
                let dx = nx[k] - ox;
                let dy = ny[k] - oy;
                let min_d = r + rads[k];
                let d2 = dx * dx + dy * dy;
                if d2 < min_d * min_d {
                    hits.push(idx[k]);
                    break;
                }
            }
        }
        Ok(hits)
    }

    #[pyo3(signature = (px, py, bb=false))]
    fn is_walkable_point(&self, px: f64, py: f64, bb: bool) -> bool {
        self.walkable_point(px, py, bb)
    }

    fn shape_blocked(&self, px: f64, py: f64) -> bool {
        self.blocked(px, py)
    }

    fn shape_near(&self, px: f64, py: f64, r: f64) -> bool {
        self.near(px, py, r)
    }

    #[pyo3(signature = (ax, ay, bx, by, bb=false))]
    fn line_of_sight(&self, ax: f64, ay: f64, bx: f64, by: f64, bb: bool) -> bool {
        self.los(ax, ay, bx, by, bb)
    }

    fn keep_off_walls(&self, px: f64, py: f64, r: f64, bb: bool) -> (f64, f64) {
        self.keep_off(px, py, r, bb)
    }

    /// movement.resolve_collisions (units already filtered: not in the air).
    /// Returns the new positions; the caller writes back the changed ones.
    fn resolve_collisions(&self, mut xs: Vec<f64>, mut ys: Vec<f64>, rs: Vec<f64>,
                          _ids: Vec<i64>, bbs: Vec<bool>, iterations: usize)
                          -> (Vec<f64>, Vec<f64>) {
        let n = xs.len();
        let kr: Vec<f64> = rs.iter().map(|&r| if WALL_R_MAX < r { WALL_R_MAX } else { r }).collect();
        let mut cells: HashMap<(i64, i64), Vec<usize>, FxBuild> = HashMap::default();
        let mut nb: Vec<usize> = Vec::with_capacity(64);
        // Pairs already handled in this iteration: a bit per (unit, unit) by index
        // (ids are unique per unit, so index pairs == id pairs).
        let words = n.div_ceil(64);
        let mut seen: Vec<u64> = vec![0; n * words];
        for _ in 0..iterations {
            for v in cells.values_mut() {
                v.clear();
            }
            for i in 0..n {
                cells.entry(cell_key(xs[i], ys[i])).or_default().push(i);
            }
            seen.iter_mut().for_each(|w| *w = 0);
            for a in 0..n {
                let (kx, ky) = cell_key(xs[a], ys[a]);
                nb.clear();
                for dy in -1..=1i64 {
                    for dx in -1..=1i64 {
                        if let Some(b) = cells.get(&(kx + dx, ky + dy)) {
                            nb.extend_from_slice(b);
                        }
                    }
                }
                for j in 0..nb.len() {
                    let b = nb[j];
                    if b == a {
                        continue;
                    }
                    let (lo, hi) = if a < b { (a, b) } else { (b, a) };
                    let (wi, bit) = (lo * words + hi / 64, 1u64 << (hi % 64));
                    if seen[wi] & bit != 0 {
                        continue;
                    }
                    seen[wi] |= bit;
                    let ddx = xs[b] - xs[a];
                    let ddy = ys[b] - ys[a];
                    let dist = hypot(ddx, ddy);
                    let min_dist = rs[a] + rs[b];
                    if dist >= min_dist {
                        continue;
                    }
                    if dist < 1e-6 {
                        let px = min_dist * 0.5;
                        self.move_out(&mut xs, &mut ys, a, -px, -0.0, kr[a], bbs[a]);
                        self.move_out(&mut xs, &mut ys, b, px, 0.0, kr[b], bbs[b]);
                        continue;
                    }
                    let overlap = (min_dist - dist) * 0.5;
                    // Vec2.normalized (dist >= 1e-6 > 1e-9 here).
                    let (nx, ny) = (ddx / dist, ddy / dist);
                    let neg = -overlap;
                    self.move_out(&mut xs, &mut ys, a, nx * neg, ny * neg, kr[a], bbs[a]);
                    self.move_out(&mut xs, &mut ys, b, nx * overlap, ny * overlap, kr[b], bbs[b]);
                }
            }
        }
        (xs, ys)
    }
}

// ---------------------------------------------------------------------------

/// engine/spatial.SpatialHash: same cells, same bucket and visiting order.
#[pyclass(module = "pokemoba_native")]
struct SpatialHash {
    #[pyo3(get)]
    cell_size: f64,
    cells: HashMap<(i64, i64), Vec<Py<PyAny>>>,
}

impl SpatialHash {
    #[inline]
    fn key(&self, x: f64, y: f64) -> (i64, i64) {
        let inv = 1.0 / self.cell_size;
        ((x * inv).floor() as i64, (y * inv).floor() as i64)
    }
}

/// The Vec2 class we may build directly (validated once, see new_vec2).
static FAST_VEC2: pyo3::sync::PyOnceLock<Py<PyAny>> = pyo3::sync::PyOnceLock::new();

/// True if `cls` is a dataclass whose fields are exactly (x, y) with no
/// __post_init__: its generated __init__ then only does
/// object.__setattr__(self, "x", x); object.__setattr__(self, "y", y).
fn vec2_is_plain(cls: &Bound<'_, PyAny>) -> bool {
    let py = cls.py();
    if cls.cast::<pyo3::types::PyType>().is_err() || cls.hasattr(intern!(py, "__post_init__")).unwrap_or(true) {
        return false;
    }
    let Ok(fields) = cls.getattr(intern!(py, "__dataclass_fields__")) else { return false };
    let Ok(fields) = fields.cast::<PyDict>() else { return false };
    let keys: Vec<String> = fields.keys().iter().filter_map(|k| k.extract::<String>().ok()).collect();
    keys == ["x", "y"]
}

/// vec2(x, y), i.e. a new engine.vec.Vec2. Vec2 is a frozen dataclass, and its
/// __init__ called from Python costs ~330 ns. For that class we do exactly what
/// the generated __init__ does, from C: allocate the instance as object.__new__
/// does, then set x and y (in that order) with the generic setattr, which is
/// what object.__setattr__ calls. Same object, same __dict__. Any other
/// callable is just called.
fn new_vec2<'py>(vec2: &Bound<'py, PyAny>, x: f64, y: f64) -> PyResult<Bound<'py, PyAny>> {
    let py = vec2.py();
    let fast = match FAST_VEC2.get(py) {
        Some(c) => c.bind(py).is(vec2),
        None => {
            if vec2_is_plain(vec2) {
                let _ = FAST_VEC2.set(py, vec2.clone().unbind());
                FAST_VEC2.get(py).map_or(false, |c| c.bind(py).is(vec2))
            } else {
                false
            }
        }
    };
    if !fast {
        return vec2.call1((x, y));
    }
    unsafe {
        let tp = vec2.as_ptr() as *mut pyo3::ffi::PyTypeObject;
        let o = Bound::from_owned_ptr_or_err(py, pyo3::ffi::PyType_GenericAlloc(tp, 0))?;
        for (k, v) in [(intern!(py, "x"), x), (intern!(py, "y"), y)] {
            let fv = pyo3::types::PyFloat::new(py, v);
            if pyo3::ffi::PyObject_GenericSetAttr(o.as_ptr(), k.as_ptr(), fv.as_ptr()) < 0 {
                return Err(PyErr::fetch(py));
            }
        }
        Ok(o)
    }
}

fn pos_of(e: &Bound<'_, PyAny>) -> PyResult<(f64, f64)> {
    let py = e.py();
    let p = e.getattr(intern!(py, "pos"))?;
    Ok((p.getattr(intern!(py, "x"))?.extract()?, p.getattr(intern!(py, "y"))?.extract()?))
}

#[pymethods]
impl SpatialHash {
    #[new]
    #[pyo3(signature = (cell_size=2.0))]
    fn new(cell_size: f64) -> Self {
        SpatialHash { cell_size, cells: HashMap::new() }
    }

    fn _key(&self, x: f64, y: f64) -> (i64, i64) {
        self.key(x, y)
    }

    fn rebuild(&mut self, entities: &Bound<'_, PyAny>) -> PyResult<()> {
        for v in self.cells.values_mut() {
            v.clear();
        }
        for e in entities.try_iter()? {
            let e = e?;
            let (x, y) = pos_of(&e)?;
            let k = self.key(x, y);
            self.cells.entry(k).or_default().push(e.unbind());
        }
        Ok(())
    }

    fn query_radius<'py>(&self, py: Python<'py>, x: f64, y: f64, radius: f64)
                         -> PyResult<Bound<'py, PyList>> {
        let inv = 1.0 / self.cell_size;
        let cx0 = ((x - radius) * inv).floor() as i64;
        let cy0 = ((y - radius) * inv).floor() as i64;
        let cx1 = ((x + radius) * inv).floor() as i64;
        let cy1 = ((y + radius) * inv).floor() as i64;
        let out = PyList::empty(py);
        for cy in cy0..=cy1 {
            for cx in cx0..=cx1 {
                if let Some(b) = self.cells.get(&(cx, cy)) {
                    for e in b {
                        out.append(e.bind(py))?;
                    }
                }
            }
        }
        Ok(out)
    }

    fn neighbors<'py>(&self, entity: &Bound<'py, PyAny>) -> PyResult<Bound<'py, PyList>> {
        let py = entity.py();
        let (x, y) = pos_of(entity)?;
        let (kx, ky) = self.key(x, y);
        let out = PyList::empty(py);
        for dy in -1..=1i64 {
            for dx in -1..=1i64 {
                if let Some(b) = self.cells.get(&(kx + dx, ky + dy)) {
                    for e in b {
                        out.append(e.bind(py))?;
                    }
                }
            }
        }
        Ok(out)
    }
}

/// Prefilter of movement.resolve_obstacles: indices of the (non-flying) units whose
/// body overlaps at least one obstacle circle, with the same float operations.
/// Units not listed are left untouched by the Python loop, so it can skip them.
#[pyfunction]
fn obstacle_hits(units: &Bound<'_, PyList>, obstacles: Vec<(f64, f64, f64)>) -> PyResult<Vec<usize>> {
    let py = units.py();
    let mut out = Vec::new();
    for (i, u) in units.iter().enumerate() {
        if let Ok(z) = u.getattr(intern!(py, "air_z")) {
            let z: f64 = z.extract().unwrap_or(0.0);
            if z > 0.0 {
                continue;
            }
        }
        let (x, y) = pos_of(&u)?;
        let rad: f64 = u.getattr(intern!(py, "radius"))?.extract()?;
        for &(ox, oy, r) in &obstacles {
            let dx = x - ox;
            let dy = y - oy;
            let min_d = r + rad;
            let d2 = dx * dx + dy * dy;
            if d2 < min_d * min_d {
                out.push(i);
                break;
            }
        }
    }
    Ok(out)
}

/// Walkability grid of pathfinding.find_path (flat, with a non-walkable border).
#[pyclass(module = "pokemoba_native")]
struct WalkGrid {
    walk: Vec<u8>,
    stride: i64,
}

#[derive(PartialEq)]
struct OpenNode {
    f: f64,
    counter: u64,
    id: i64,
    x: i64,
    y: i64,
}
impl Eq for OpenNode {}
impl PartialOrd for OpenNode {
    fn partial_cmp(&self, o: &Self) -> Option<std::cmp::Ordering> {
        Some(self.cmp(o))
    }
}
impl Ord for OpenNode {
    // Reversed: BinaryHeap is a max-heap, heapq a min-heap on (f, counter).
    fn cmp(&self, o: &Self) -> std::cmp::Ordering {
        o.f.partial_cmp(&self.f).unwrap_or(std::cmp::Ordering::Equal)
            .then_with(|| o.counter.cmp(&self.counter))
    }
}

#[pymethods]
impl WalkGrid {
    #[new]
    fn new(walk: Vec<u8>, stride: i64) -> Self {
        WalkGrid { walk, stride }
    }

    /// Same A* as pathfinding.find_path (neighbour order, costs, octile
    /// heuristic, (f, counter) tie-break, no corner cutting). None = unreachable.
    fn find_path(&self, sx: i64, sy: i64, gx: i64, gy: i64) -> Option<Vec<(i64, i64)>> {
        let stride = self.stride;
        let walk = &self.walk;
        let n = walk.len();
        let sq2 = 2.0f64.sqrt();
        let sq2m2 = sq2 - 2.0;
        let nbrs: [(i64, i64, f64); 8] = [
            (1, 0, 1.0), (-1, 0, 1.0), (0, 1, 1.0), (0, -1, 1.0),
            (1, 1, sq2), (1, -1, sq2), (-1, 1, sq2), (-1, -1, sq2),
        ];
        let s_id = (sy + 1) * stride + sx + 1;
        let g_id = (gy + 1) * stride + gx + 1;
        let mut g_score = vec![f64::INFINITY; n];
        let mut came = vec![-1i64; n];
        let mut closed = vec![false; n];
        let mut heap = std::collections::BinaryHeap::new();
        g_score[s_id as usize] = 0.0;
        heap.push(OpenNode { f: 0.0, counter: 0, id: s_id, x: sx, y: sy });
        let mut counter: u64 = 0;
        while let Some(OpenNode { id: cur, x: cx, y: cy, .. }) = heap.pop() {
            if cur == g_id {
                let mut path = vec![(cx, cy)];
                let mut c = cur;
                while came[c as usize] >= 0 {
                    c = came[c as usize];
                    let (yy, xx) = (c.div_euclid(stride), c.rem_euclid(stride));
                    path.push((xx - 1, yy - 1));
                }
                path.reverse();
                return Some(path);
            }
            let cu = cur as usize;
            if closed[cu] {
                continue;
            }
            closed[cu] = true;
            let g_cur = g_score[cu];
            for &(dx, dy, cost) in &nbrs {
                let nb = cur + dy * stride + dx;
                let nbu = nb as usize;
                if walk[nbu] == 0 {
                    continue;
                }
                if dx != 0 && dy != 0
                    && (walk[(cur + dx) as usize] == 0 || walk[(cur + dy * stride) as usize] == 0) {
                    continue;
                }
                if closed[nbu] {
                    continue;
                }
                let tentative = g_cur + cost;
                if tentative < g_score[nbu] {
                    came[nbu] = cur;
                    g_score[nbu] = tentative;
                    let nx = cx + dx;
                    let ny = cy + dy;
                    let hx = (nx - gx).abs();
                    let hy = (ny - gy).abs();
                    let m = if hx < hy { hx } else { hy };
                    let f = tentative + (((hx + hy) as f64) + sq2m2 * (m as f64));
                    counter += 1;
                    heap.push(OpenNode { f, counter, id: nb, x: nx, y: ny });
                }
            }
        }
        None
    }
}

fn attr_truthy(e: &Bound<'_, PyAny>, name: &Bound<'_, pyo3::types::PyString>) -> bool {
    match e.getattr(name) {
        Ok(v) => v.is_truthy().unwrap_or(false),
        Err(_) => false,
    }
}

// ---------------------------------------------------------------------------
// IA dei minion (engine/match.py: _ai_minion, _valid_minion_target,
// _acquire_minion_target, _within_attack, _chase, _follow_lane, _move_towards).
// Stesse letture, stesse scritture, stesso ordine; il ramo A* di _move_towards
// resta in Python (passato come `astar_move`).

fn xy_of(v: &Bound<'_, PyAny>) -> PyResult<(f64, f64)> {
    let py = v.py();
    Ok((v.getattr(intern!(py, "x"))?.extract()?, v.getattr(intern!(py, "y"))?.extract()?))
}

fn attr_f64_or(e: &Bound<'_, PyAny>, name: &Bound<'_, pyo3::types::PyString>, d: f64) -> PyResult<f64> {
    match e.getattr(name) {
        Ok(v) => v.extract(),
        Err(_) => Ok(d),
    }
}

#[pyclass(module = "pokemoba_native")]
struct MinionAI {
    poke_cls: Py<PyAny>,
    minion_cls: Py<PyAny>,
    struct_cls: Py<PyAny>,
    vec2: Py<PyAny>,
    waypoint: f64,
    leash: f64,
    aggro_window: f64,
    retaliate: f64,
    tick_dt: f64,
    return_done: f64,
    chase: f64,
    champ_chase: f64,
}

struct MinionCtx<'a, 'py> {
    ai: &'a Bound<'py, PyDict>,
    entities: &'a Bound<'py, PyDict>,
    astar_move: &'a Bound<'py, PyAny>,
    hash: &'a SpatialHash,
    gv: &'a GridView,
    time: f64,
}

impl MinionAI {
    fn move_towards(&self, c: &MinionCtx, u: &Bound<'_, PyAny>, dest: &Bound<'_, PyAny>,
                    dt: f64) -> PyResult<()> {
        let py = u.py();
        let bb = attr_truthy(u, intern!(py, "bush_blocks"));
        let (ux, uy) = pos_of(u)?;
        let (dx, dy) = xy_of(dest)?;
        if c.gv.los(ux, uy, dx, dy, bb) {
            u.setattr(intern!(py, "path"), PyList::new(py, [dest])?)?;
            u.setattr(intern!(py, "moving"), true)?;
            return Ok(());
        }
        c.astar_move.call1((u, dest, dt, bb))?;
        Ok(())
    }

    fn face(&self, c: &MinionCtx, u: &Bound<'_, PyAny>, tx: f64, ty: f64) -> PyResult<()> {
        let (ux, uy) = pos_of(u)?;
        u.setattr(intern!(u.py(), "facing"), c.gv.direction_index(tx - ux, ty - uy))
    }

    fn follow_lane(&self, c: &MinionCtx, m: &Bound<'_, PyAny>) -> PyResult<()> {
        let py = m.py();
        let lp = m.getattr(intern!(py, "lane_points"))?;
        let n = lp.len()? as i64;
        if n == 0 {
            m.setattr(intern!(py, "path"), PyList::empty(py))?;
            m.setattr(intern!(py, "moving"), false)?;
            return Ok(());
        }
        let k_idx = intern!(py, "lane_idx");
        let mut idx: i64 = m.getattr(k_idx)?.extract()?;
        if idx >= n {
            idx = n - 1;
            m.setattr(k_idx, idx)?;
        }
        let mut wp = lp.get_item(idx)?;
        let (mx, my) = pos_of(m)?;
        let (wx, wy) = xy_of(&wp)?;
        if hypot(mx - wx, my - wy) <= self.waypoint && idx < n - 1 {
            idx += 1;
            m.setattr(k_idx, idx)?;
            wp = lp.get_item(idx)?;
        }
        self.move_towards(c, m, &wp, self.tick_dt)?;
        let (wx, wy) = xy_of(&wp)?;
        self.face(c, m, wx, wy)
    }

    fn acquire<'py>(&self, c: &MinionCtx<'_, 'py>, m: &Bound<'py, PyAny>, team: i64)
                    -> PyResult<(Option<Bound<'py, PyAny>>, bool)> {
        let py = m.py();
        let (k_team, k_alive, k_rad) = (intern!(py, "team"), intern!(py, "alive"), intern!(py, "radius"));
        let aggro: f64 = m.getattr(intern!(py, "aggro"))?.extract()?;
        let (mx, my) = pos_of(m)?;
        let inv = 1.0 / c.hash.cell_size;
        let cx0 = ((mx - aggro) * inv).floor() as i64;
        let cy0 = ((my - aggro) * inv).floor() as i64;
        let cx1 = ((mx + aggro) * inv).floor() as i64;
        let cy1 = ((my + aggro) * inv).floor() as i64;
        let mut cands: Vec<(Bound<'py, PyAny>, f64)> = Vec::new();
        for cy in cy0..=cy1 {
            for cx in cx0..=cx1 {
                if let Some(b) = c.hash.cells.get(&(cx, cy)) {
                    for e in b {
                        let e = e.bind(py);
                        if e.is(m) {
                            continue;
                        }
                        let et: i64 = e.getattr(k_team)?.extract()?;
                        if et == team || !attr_truthy(e, k_alive) {
                            continue;
                        }
                        let (ex, ey) = pos_of(e)?;
                        let d = hypot(mx - ex, my - ey);
                        if d <= aggro + attr_f64_or(e, k_rad, 0.0)? {
                            cands.push((e.clone(), d));
                        }
                    }
                }
            }
        }
        if cands.is_empty() {
            return Ok((None, false));
        }
        let nearest = |pick: &dyn Fn(&Bound<'py, PyAny>) -> PyResult<bool>|
                       -> PyResult<Option<Bound<'py, PyAny>>> {
            let mut best: Option<(&Bound<'py, PyAny>, f64)> = None;
            for (e, d) in cands.iter() {
                if pick(e)? && best.map_or(true, |(_, bd)| *d < bd) {
                    best = Some((e, *d));
                }
            }
            Ok(best.map(|(e, _)| e.clone()))
        };
        let poke = self.poke_cls.bind(py);
        let k_agg = intern!(py, "_minion_aggro_at");
        let time = c.time;
        let win = self.aggro_window;
        if let Some(e) = nearest(&|e| Ok(e.is_instance(poke)?
                                     && time - attr_f64_or(e, k_agg, -1e9)? <= win))? {
            return Ok((Some(e), false));
        }
        let la = m.getattr(intern!(py, "last_attacker_id"))?;
        if !la.is_none() {
            let ld: f64 = m.getattr(intern!(py, "last_damaged_at"))?.extract()?;
            if time - ld <= self.retaliate {
                if let Some(a) = c.entities.get_item(&la)? {
                    if cands.iter().any(|(e, _)| e.is(&a)) && !a.is_instance(poke)? {
                        return Ok((Some(a), false));
                    }
                }
            }
        }
        let mc = self.minion_cls.bind(py);
        if let Some(e) = nearest(&|e| e.is_instance(mc))? {
            return Ok((Some(e), false));
        }
        if let Some(e) = nearest(&|e| e.is_instance(poke))? {
            return Ok((Some(e), true));
        }
        let st = self.struct_cls.bind(py);
        let e = nearest(&|e| e.is_instance(st))?;
        let soft = e.is_some();
        Ok((e, soft))
    }

    /// Match._lane_gap: (oltre il guinzaglio?, punto della lane piu' vicino).
    fn lane_gap(&self, m: &Bound<'_, PyAny>, px: f64, py_: f64) -> PyResult<(bool, f64, f64)> {
        let lp = m.getattr(intern!(m.py(), "lane_points"))?;
        let n = lp.len()?;
        if n < 2 {
            return Ok((false, px, py_));
        }
        let mut pts: Vec<(f64, f64)> = Vec::with_capacity(n);
        for i in 0..n {
            pts.push(xy_of(&lp.get_item(i)?)?);
        }
        let (mut bd, mut bx, mut by) = (-1.0f64, px, py_);
        for i in 0..n - 1 {
            let (ax, ay) = pts[i];
            let (qx, qy) = pts[i + 1];
            let (abx, aby) = (qx - ax, qy - ay);
            let ll = abx * abx + aby * aby;
            let mut t = 0.0;
            if ll > 0.0 {
                t = ((px - ax) * abx + (py_ - ay) * aby) / ll;
                t = if t < 0.0 { 0.0 } else if t > 1.0 { 1.0 } else { t };
            }
            let (cx, cy) = (ax + abx * t, ay + aby * t);
            let d = (px - cx) * (px - cx) + (py_ - cy) * (py_ - cy);
            if bd < 0.0 || d < bd {
                bd = d;
                bx = cx;
                by = cy;
            }
        }
        Ok((bd > self.leash * self.leash, bx, by))
    }



    fn ai_minion(&self, c: &MinionCtx, m: &Bound<'_, PyAny>, dt: f64) -> PyResult<()> {
        let py = m.py();
        let (k_tid, k_chasing, k_ret, k_soft) = (intern!(py, "target_id"), intern!(py, "chasing"),
                                                 intern!(py, "ret"), intern!(py, "soft"));
        let id = m.getattr(intern!(py, "id"))?;
        let state = match c.ai.get_item(&id)? {
            Some(s) => s.cast_into::<PyDict>()?,
            None => {
                let s = PyDict::new(py);
                c.ai.set_item(&id, &s)?;
                s
            }
        };
        let team: i64 = m.getattr(intern!(py, "team"))?.extract()?;
        let (mx, my) = pos_of(m)?;
        // Rientro sulla lane: ignora i nemici finche' non arriva.
        if let Some(ret) = state.get_item(k_ret)? {
            let (rx, ry) = xy_of(&ret)?;
            let (dx, dy) = (mx - rx, my - ry);
            if dx * dx + dy * dy > self.return_done * self.return_done {
                m.setattr(k_tid, py.None())?;
                m.setattr(k_chasing, false)?;
                self.move_towards(c, m, &ret, self.tick_dt)?;
                return self.face(c, m, rx, ry);
            }
            state.del_item(k_ret)?;
        }
        let aggro: f64 = m.getattr(intern!(py, "aggro"))?.extract()?;
        let poke = self.poke_cls.bind(py);
        // _valid_minion_target
        let mut target = None;
        let tid = m.getattr(k_tid)?;
        if !tid.is_none() {
            if let Some(t) = c.entities.get_item(&tid)? {
                if attr_truthy(&t, intern!(py, "alive")) {
                    let tt: i64 = t.getattr(intern!(py, "team"))?.extract()?;
                    if tt != team {
                        let (tx, ty) = pos_of(&t)?;
                        let k = if t.is_instance(poke)? { self.champ_chase } else { self.chase };
                        let (dx, dy) = (mx - tx, my - ty);
                        let r = aggro * k;
                        if !(dx * dx + dy * dy > r * r) {
                            target = Some(t);
                        }
                    }
                }
            }
        }
        if target.is_some() && state.contains(k_soft)? {
            let (better, soft) = self.acquire(c, m, team)?;
            if let Some(b) = better {
                if !soft {
                    m.setattr(k_tid, b.getattr(intern!(py, "id"))?)?;
                    target = Some(b);
                    if state.contains(k_soft)? {
                        state.del_item(k_soft)?;
                    }
                }
            }
        }
        if target.is_none() {
            let (t, soft) = self.acquire(c, m, team)?;
            match &t {
                Some(t) => m.setattr(k_tid, t.getattr(intern!(py, "id"))?)?,
                None => m.setattr(k_tid, py.None())?,
            }
            if soft {
                state.set_item(k_soft, true)?;
            } else if state.contains(k_soft)? {
                state.del_item(k_soft)?;
            }
            target = t;
        }
        if let Some(t) = target {
            let (tx, ty) = pos_of(&t)?;
            let reach = attr_f64_or(m, intern!(py, "attack_range"), 0.0)?
                + attr_f64_or(&t, intern!(py, "radius"), 0.0)?;
            if hypot(mx - tx, my - ty) <= reach {
                m.setattr(intern!(py, "path"), PyList::empty(py))?;
                m.setattr(intern!(py, "moving"), false)?;
                self.face(c, m, tx, ty)?;
                return m.setattr(k_chasing, false);
            }
            let (far, ax, ay) = self.lane_gap(m, mx, my)?;
            if !far {
                m.setattr(k_chasing, true)?;
                let tpos = t.getattr(intern!(py, "pos"))?;
                self.move_towards(c, m, &tpos, dt)?;
                return self.face(c, m, tx, ty);
            }
            m.setattr(k_tid, py.None())?;
            if state.contains(k_soft)? {
                state.del_item(k_soft)?;
            }
            let ret = new_vec2(self.vec2.bind(py), ax, ay)?;
            state.set_item(k_ret, &ret)?;
            m.setattr(k_chasing, false)?;
            self.move_towards(c, m, &ret, self.tick_dt)?;
            return self.face(c, m, ax, ay);
        }
        m.setattr(k_chasing, false)?;
        self.follow_lane(c, m)
    }
}

#[pymethods]
impl MinionAI {
    #[new]
    #[allow(clippy::too_many_arguments)]
    fn new(poke_cls: Py<PyAny>, minion_cls: Py<PyAny>, struct_cls: Py<PyAny>, vec2: Py<PyAny>,
           waypoint: f64, leash: f64, aggro_window: f64, retaliate: f64, tick_dt: f64,
           return_done: f64, chase: f64, champ_chase: f64) -> Self {
        MinionAI { poke_cls, minion_cls, struct_cls, vec2, waypoint, leash, aggro_window,
                   retaliate, tick_dt, return_done, chase, champ_chase }
    }

    /// Match._update_ai, parte dei minion (stride compreso).
    #[allow(clippy::too_many_arguments)]
    fn run(&self, minions: &Bound<'_, PyAny>, ai: &Bound<'_, PyDict>, entities: &Bound<'_, PyDict>,
           astar_move: &Bound<'_, PyAny>, hash: PyRef<'_, SpatialHash>, gv: PyRef<'_, GridView>,
           time: f64, dt: f64, stride: i64, tick: i64) -> PyResult<()> {
        let py = ai.py();
        let c = MinionCtx { ai, entities, astar_move, hash: &hash, gv: &gv, time };
        let (k_alive, k_id) = (intern!(py, "alive"), intern!(py, "id"));
        let mdt = if stride > 1 { dt * stride as f64 } else { dt };
        for m in minions.try_iter()? {
            let m = m?;
            if !m.getattr(k_alive)?.is_truthy()? {
                continue;
            }
            if stride > 1 {
                let id: i64 = m.getattr(k_id)?.extract()?;
                if (id + tick).rem_euclid(stride) != 0 {
                    continue;
                }
            }
            self.ai_minion(&c, &m, mdt)?;
        }
        Ok(())
    }
}

// ---------------------------------------------------------------------------
// Aiutanti dell'IA dei bot (engine/match.py: _has_allied_minion_near,
// _unsafe_dive, _threatened_structure; engine/smite.py: _under_enemy_tower,
// _count_champs). Stesse letture e stesso risultato; nessuna scrittura.

#[pyclass(module = "pokemoba_native")]
struct BotHelpers {
    poke_cls: Py<PyAny>,
    minion_cls: Py<PyAny>,
}

impl BotHelpers {
    #[allow(clippy::too_many_arguments)]
    fn unsafe_dive_impl(&self, structures: &Bound<'_, PyList>, hash: &SpatialHash, team: i64,
                        x: f64, y: f64, margin: f64, smr: f64) -> PyResult<bool> {
        let py = structures.py();
        let (k_kind, k_alive, k_team, k_range) =
            (intern!(py, "kind"), intern!(py, "alive"), intern!(py, "team"), intern!(py, "attack_range"));
        for e in structures.iter() {
            if e.getattr(k_kind)?.extract::<&str>()? != "tower" || !e.getattr(k_alive)?.is_truthy()? {
                continue;
            }
            let et: i64 = e.getattr(k_team)?.extract()?;
            if et == team {
                continue;
            }
            let (ex, ey) = pos_of(&e)?;
            let ar: f64 = e.getattr(k_range)?.extract()?;
            if hypot(x - ex, y - ey) <= ar + margin && !self.minion_near_impl(py, hash, team, ex, ey, smr)? {
                return Ok(true);
            }
        }
        Ok(false)
    }

    fn minion_near_impl(&self, py: Python<'_>, hash: &SpatialHash, team: i64, x: f64, y: f64,
                        r: f64) -> PyResult<bool> {
        let (k_team, k_alive) = (intern!(py, "team"), intern!(py, "alive"));
        let mcls = self.minion_cls.bind(py);
        let inv = 1.0 / hash.cell_size;
        let cx0 = ((x - r) * inv).floor() as i64;
        let cy0 = ((y - r) * inv).floor() as i64;
        let cx1 = ((x + r) * inv).floor() as i64;
        let cy1 = ((y + r) * inv).floor() as i64;
        for cy in cy0..=cy1 {
            for cx in cx0..=cx1 {
                if let Some(b) = hash.cells.get(&(cx, cy)) {
                    for e in b {
                        let e = e.bind(py);
                        if !e.is_instance(mcls)? {
                            continue;
                        }
                        let et: i64 = e.getattr(k_team)?.extract()?;
                        if et != team || !e.getattr(k_alive)?.is_truthy()? {
                            continue;
                        }
                        let (ex, ey) = pos_of(e)?;
                        if hypot(x - ex, y - ey) <= r {
                            return Ok(true);
                        }
                    }
                }
            }
        }
        Ok(false)
    }
}

#[pymethods]
impl BotHelpers {
    #[new]
    fn new(poke_cls: Py<PyAny>, minion_cls: Py<PyAny>) -> Self {
        BotHelpers { poke_cls, minion_cls }
    }

    /// _has_allied_minion_near(p, pos, r) con team = p.team.
    fn minion_near(&self, hash: PyRef<'_, SpatialHash>, team: i64, x: f64, y: f64, r: f64)
                   -> PyResult<bool> {
        self.minion_near_impl(hash.py(), &hash, team, x, y, r)
    }

    /// _unsafe_dive(p, point).
    #[allow(clippy::too_many_arguments)]
    fn unsafe_dive(&self, structures: &Bound<'_, PyList>, hash: PyRef<'_, SpatialHash>, team: i64,
                   x: f64, y: f64, margin: f64, smr: f64) -> PyResult<bool> {
        self.unsafe_dive_impl(structures, &hash, team, x, y, margin, smr)
    }

    /// Match._follow_bot_lane_safe senza le scritture: avanza l'indice della lane
    /// e decide la mossa. Ritorna (idx, code): 0 = fermati (dive non sicuro),
    /// 1 = passo diretto verso pts[idx] (linea di vista libera), 2 = A* verso
    /// pts[idx], 3 = linea di vista da chiedere a Python (gv assente).
    #[allow(clippy::too_many_arguments)]
    #[pyo3(signature = (structures, hash, gv, team, px, py_, pts, idx, reach, look, margin, smr, bb))]
    fn lane_safe(&self, structures: &Bound<'_, PyList>, hash: PyRef<'_, SpatialHash>,
                 gv: Option<PyRef<'_, GridView>>, team: i64, px: f64, py_: f64, pts: Vec<f64>,
                 idx: i64, reach: f64, look: f64, margin: f64, smr: f64, bb: bool)
                 -> PyResult<(i64, i64)> {
        let n = (pts.len() / 2) as i64;
        let mut idx = idx.min(n - 1);
        let (mut wx, mut wy) = (pts[2 * idx as usize], pts[2 * idx as usize + 1]);
        if hypot(px - wx, py_ - wy) <= reach && idx < n - 1 {
            idx += 1;
            wx = pts[2 * idx as usize];
            wy = pts[2 * idx as usize + 1];
        }
        let (sx, sy) = (wx - px, wy - py_);
        let sl = hypot(sx, sy);
        let (ax, ay) = if sl > 1e-6 {
            let m = if look < sl { look } else { sl };
            (px + (sx / sl) * m, py_ + (sy / sl) * m)
        } else {
            (px, py_)
        };
        if self.unsafe_dive_impl(structures, &hash, team, ax, ay, margin, smr)?
            || self.unsafe_dive_impl(structures, &hash, team, px, py_, margin, smr)? {
            return Ok((idx, 0));
        }
        Ok(match gv {
            Some(g) => (idx, if g.los(px, py_, wx, wy, bb) { 1 } else { 2 }),
            None => (idx, 3),
        })
    }

    /// _under_enemy_tower(p, pos).
    fn under_tower(&self, structures: &Bound<'_, PyList>, team: i64, x: f64, y: f64, margin: f64)
                   -> PyResult<bool> {
        let py = structures.py();
        let (k_kind, k_alive, k_team, k_range) =
            (intern!(py, "kind"), intern!(py, "alive"), intern!(py, "team"), intern!(py, "attack_range"));
        for e in structures.iter() {
            if e.getattr(k_kind)?.extract::<&str>()? != "tower" || !e.getattr(k_alive)?.is_truthy()? {
                continue;
            }
            let et: i64 = e.getattr(k_team)?.extract()?;
            if et == team {
                continue;
            }
            let (ex, ey) = pos_of(&e)?;
            let ar: f64 = e.getattr(k_range)?.extract()?;
            if hypot(x - ex, y - ey) <= ar + margin {
                return Ok(true);
            }
        }
        Ok(false)
    }

    /// _threatened_structure(p).
    #[allow(clippy::too_many_arguments)]
    fn threatened<'py>(&self, structures: &Bound<'py, PyList>, hash: PyRef<'_, SpatialHash>,
                       team: i64, px: f64, py_: f64, r: f64, maxd: f64)
                       -> PyResult<Option<Bound<'py, PyAny>>> {
        let py = structures.py();
        let (k_alive, k_team) = (intern!(py, "alive"), intern!(py, "team"));
        let (pcls, mcls) = (self.poke_cls.bind(py), self.minion_cls.bind(py));
        let inv = 1.0 / hash.cell_size;
        let mut best: Option<Bound<'py, PyAny>> = None;
        let mut bestd = 1e9_f64;
        for e in structures.iter() {
            let et: i64 = e.getattr(k_team)?.extract()?;
            if et != team || !e.getattr(k_alive)?.is_truthy()? {
                continue;
            }
            let (ex, ey) = pos_of(&e)?;
            let cx0 = ((ex - r) * inv).floor() as i64;
            let cy0 = ((ey - r) * inv).floor() as i64;
            let cx1 = ((ex + r) * inv).floor() as i64;
            let cy1 = ((ey + r) * inv).floor() as i64;
            let mut found = false;
            'scan: for cy in cy0..=cy1 {
                for cx in cx0..=cx1 {
                    if let Some(b) = hash.cells.get(&(cx, cy)) {
                        for x in b {
                            let x = x.bind(py);
                            let xt: i64 = x.getattr(k_team)?.extract()?;
                            if xt == team || !attr_truthy(x, k_alive) {
                                continue;
                            }
                            if x.is_instance(pcls)? || x.is_instance(mcls)? {
                                found = true;
                                break 'scan;
                            }
                        }
                    }
                }
            }
            if !found {
                continue;
            }
            let d = hypot(px - ex, py_ - ey);
            if d < bestd {
                bestd = d;
                best = Some(e);
            }
        }
        Ok(if best.is_some() && bestd < maxd { best } else { None })
    }

    /// _count_champs(pos, r, team, exclude).
    #[pyo3(signature = (pokemons, x, y, r, team, exclude=None))]
    fn count_champs(&self, pokemons: &Bound<'_, PyList>, x: f64, y: f64, r: f64, team: i64,
                    exclude: Option<&Bound<'_, PyAny>>) -> PyResult<i64> {
        let py = pokemons.py();
        let (k_alive, k_team) = (intern!(py, "alive"), intern!(py, "team"));
        let mut n = 0;
        for e in pokemons.iter() {
            if let Some(ex) = exclude {
                if e.is(ex) {
                    continue;
                }
            }
            if !e.getattr(k_alive)?.is_truthy()? {
                continue;
            }
            let et: i64 = e.getattr(k_team)?.extract()?;
            if et != team {
                continue;
            }
            let (ex, ey) = pos_of(&e)?;
            if hypot(x - ex, y - ey) <= r {
                n += 1;
            }
        }
        Ok(n)
    }
}

mod sim;

#[pymodule]
fn pokemoba_native(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(py_hypot, m)?)?;
    m.add_class::<GridView>()?;
    m.add_class::<SpatialHash>()?;
    m.add_class::<WalkGrid>()?;
    m.add_class::<MinionAI>()?;
    m.add_class::<BotHelpers>()?;
    m.add_function(wrap_pyfunction!(obstacle_hits, m)?)?;
    sim::register(m)?;
    Ok(())
}
