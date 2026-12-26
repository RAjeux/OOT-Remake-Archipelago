//! New rooms choose a replacement for every compatible, independent spawn.
//! Older manifests still go through the original 80% algorithm in swap.rs.
use super::*;
use std::collections::BTreeSet;

pub const RESPAWNS: &str = "Archipelago/enemies-v1.txt";
const SKELETON: &str = "Enemy_Stalfos_Weak";
const NO_DROP: &str = "Drop__DropTable";

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Mode {
    Legacy,
    PerSpawn,
    ByType,
    OnRespawn,
}

impl Mode {
    pub fn note(self) -> &'static str {
        match self {
            Self::Legacy => NOTE,
            Self::ByType => "One seeded replacement per compatible enemy species across maps.",
            Self::PerSpawn => "A seeded replacement at every compatible ordinary spawn point.",
            Self::OnRespawn => "Seeded spawn points with native rotation among compatible loaded enemies on respawn.",
        }
    }
}

// The horde placement catalogue omits these existing enemy spawns.
const fn simple(gyaml: &'static str, class: Class, lift: f32) -> Kind {
    Kind { gyaml, class, lift, fun: 1, group: 1, away: false }
}
// The weak Stalfos uses the game's standalone form, without the linked
// resurrection and camera events of the dungeon fights.
const EXTRA_DONORS: &[Kind] = &[simple(SKELETON, Class::Gentle, 0.0), simple("Enemy_Gibdo", Class::Gentle, 0.0)];
const EXTRA_SOURCES: &[Kind] = &[
    simple("Enemy_Freezard_Fixed", Class::Flat, 0.0),
    simple("Enemy_Beamos", Class::Flat, 0.0),
    simple("Enemy_Beamos_For_High_Place", Class::Any, 0.0),
    simple("Enemy_Peahat", Class::Flat, 0.0),
    simple("Enemy_Peahat_AircraftCarrier", Class::Flat, 0.0),
    simple("Enemy_Floormaster_Truth", Class::Flat, 0.0),
    simple("Enemy_Skulltula_Truth", Class::Ceiling, 4.5),
    simple("Enemy_Dekubaba_Withered", Class::Gentle, 0.0),
    simple("Enemy_Stinger", Class::Water, 0.0),
    simple("Enemy_Tailpasaran", Class::Fly, 2.0),
];

fn source(name: &str) -> Option<&'static Kind> {
    class(name)
        .or_else(|| EXTRA_SOURCES.iter().chain(EXTRA_DONORS).find(|k| k.gyaml == name))
        .or_else(|| horde::kind(name).filter(|k| k.gyaml == "Enemy_Tektite_Blue"))
}

// A suppressed drop is safe to preserve. Keep all other drop, event,
// named, group, counter and externally referenced actors out of the pool.
fn independent(actor: &Node, seen: &Map<u64, u32>) -> bool {
    if actor.get("Dynamic").and_then(|d| d.get(NO_DROP)).and_then(Node::as_str) != Some("None") {
        return free(actor, seen);
    }
    let mut plain = actor.clone();
    plain.get_mut("Dynamic").unwrap().remove(NO_DROP);
    free(&plain, seen)
}

fn compatible(from: &Kind, to: &Kind) -> bool {
    if from.gyaml == to.gyaml || beat(to.gyaml) != Beat::Blade {
        return false;
    }
    match (from.class, to.class) {
        // Allow hovering enemies over water, sand, slopes and open air. A
        // perching bat cannot use an arbitrary ceiling or water anchor.
        (Class::Water | Class::Ceiling | Class::Any | Class::Sand, Class::Fly) => {
            !horde::percher(to.gyaml) && to.lift >= 1.5
        }
        // The blue Tektite may be over water and the elevated Beamos may
        // be perched on a tiny platform. A red Tektite needs dry land.
        (Class::Any, _) => false,
        (Class::Flat, Class::Gentle) => true,
        (a, b) => a == b && (!horde::percher(to.gyaml) || horde::percher(from.gyaml)),
    }
}

fn replacement(a: &Node, from: &Kind, to: &Kind, pool: &Pool, dungeon: bool) -> Node {
    let shape = pool.shape(to.gyaml).expect("only pool entries can be selected");
    let mut copy = swapped(a, from, to, shape, dungeon);
    if let Some(no_drop) = a.get("Dynamic").and_then(|d| d.get(NO_DROP)) {
        if copy.get("Dynamic").is_none() {
            copy.set("Dynamic", Node::Map(Vec::new()));
        }
        copy.get_mut("Dynamic").unwrap().set(NO_DROP, no_drop.clone());
    }
    copy
}

type Choices = Vec<&'static Kind>;
type Species = BTreeMap<&'static str, &'static str>;

pub(super) struct Planner<'a> {
    mode: Mode,
    seed: &'a str,
    seen: &'a Map<u64, u32>,
    protected: &'a BTreeMap<String, Set<u64>>,
    pool: Pool,
}

impl<'a> Planner<'a> {
    pub fn new(
        mode: Mode,
        seed: &'a str,
        seen: &'a Map<u64, u32>,
        protected: &'a BTreeMap<String, Set<u64>>,
        mut all: BTreeMap<&'static str, Vec<(String, Node)>>,
        every: &[Node],
    ) -> Self {
        // Never import a donor's assigned loot, quest flags or room settings.
        for shape in all.values_mut() {
            shape.retain(|(key, _)| !key.contains("Drop__") && !key.contains("CustomTerritoryName"));
        }
        for kind in EXTRA_DONORS {
            if every.iter().any(|a| gyaml(a) == kind.gyaml) {
                all.insert(kind.gyaml, Vec::new());
            }
        }
        Self { mode, seed, seen, protected, pool: Pool { all, here: BTreeMap::new() } }
    }

    pub(super) fn eligible(&self, map: &str, a: &Node, g: &Guard) -> Option<&'static Kind> {
        let k = source(gyaml(a))?;
        let n = k.gyaml;
        if g.protected.contains(&hash_of(a)?)
            || !independent(a, self.seen)
            || g.barred(a)
            || (kept(map, n) && n != BABY)
            || (g.child && n.starts_with("Enemy_Dekubaba"))
        {
            return None;
        }
        Some(k)
    }

    pub(super) fn choices(&self, map: &str, from: &Kind, g: &Guard) -> Choices {
        self.pool
            .all
            .keys()
            .filter_map(|name| source(name))
            .filter(|to| compatible(from, to) && fits(map, to, g) && (to.gyaml == SKELETON || !kept(map, to.gyaml)))
            .collect()
    }

    pub(super) fn map_guard(&self, map: &str, files: &[String], van: &[Node]) -> Guard {
        let mut g = guard(map, van, self.seen);
        for f in files {
            if let Some(hashes) = self.protected.get(f) {
                g.protected.extend(hashes);
            }
        }
        g
    }

    // Prefer a species available at every occurrence. If restrictions
    // conflict, cover the largest possible number without rerolling by map.
    pub(super) fn species(&self, by: &BTreeMap<String, Vec<String>>, vans: &BTreeMap<String, Vec<Node>>) -> Species {
        if self.mode != Mode::ByType {
            return Species::new();
        }
        let mut scores = BTreeMap::<_, BTreeMap<_, usize>>::new();
        for (map, files) in by {
            let g = self.map_guard(map, files, &vans[map]);
            for actor in &vans[map] {
                let Some(from) = self.eligible(map, actor, &g) else {
                    continue;
                };
                for to in self.choices(map, from, &g) {
                    *scores.entry(from.gyaml).or_default().entry(to.gyaml).or_default() += 1;
                }
            }
        }
        let mut out = Species::new();
        for (name, counts) in scores {
            let best = counts.values().max().unwrap();
            let candidates: Vec<_> = counts.iter().filter(|(_, n)| *n == best).map(|(&k, _)| k).collect();
            let mut rng = Rng::from_text(&format!("{}|{SALT}|species|{name}", self.seed));
            out.insert(name, candidates[rng.below(candidates.len() as u64) as usize]);
        }
        out
    }

    pub fn make(
        &self,
        rf: &mut Romfs,
        have: Have,
        by: &BTreeMap<String, Vec<String>>,
        vans: &BTreeMap<String, Vec<Node>>,
    ) -> Res<Vec<(Out, Vec<Swap>)>> {
        let species = self.species(by, vans);
        let mut out = Vec::new();
        let mut respawns = String::new();
        for (map, files) in by {
            let van = &vans[map];
            let g = self.map_guard(map, files, van);
            let vanilla: Map<_, _> = van.iter().filter_map(|a| Some((hash_of(a)?, gyaml(a)))).collect();
            let mut mixed = mix(van, g.dungeon);
            let mut loaded = BTreeSet::new();
            let mut variants = Vec::new();
            for f in files {
                let (b, id) = raw(rf, have, f)?;
                let mut y = Byml::parse(&b)?;
                let Some(list) = y.root.get_mut("Actors").and_then(Node::as_arr_mut) else {
                    continue;
                };
                let mut swaps = Vec::new();
                for a in list {
                    let Some(k) = self.eligible(map, a, &g) else {
                        continue;
                    };
                    let h = hash_of(a).unwrap();
                    if vanilla.get(&h) != Some(&k.gyaml) {
                        continue;
                    }
                    let choices = self.choices(map, k, &g);
                    if choices.is_empty() {
                        continue;
                    }
                    let here = mixed.entry(spot(a, g.dungeon)).or_default();
                    let mut rng = Rng::from_text(&format!("{}|{SALT}|spawn|{map}|{h}", self.seed));
                    let to = if self.mode == Mode::ByType {
                        let Some(&to) = choices.iter().find(|o| species.get(k.gyaml) == Some(&o.gyaml)) else {
                            continue;
                        };
                        to
                    } else {
                        spread(&choices, Some(here), &mut rng)
                    };
                    let new = replacement(a, k, to, &self.pool, g.dungeon);
                    if self.mode == Mode::OnRespawn {
                        // Only the name can change in the native creation call.
                        // Require identical Dynamic, height and all other fields.
                        let mut alternatives = Vec::new();
                        for alt in choices {
                            if alt == to {
                                continue;
                            }
                            let mut other = replacement(a, k, alt, &self.pool, g.dungeon);
                            other.set("Gyaml", Node::Str(to.gyaml.to_string()));
                            if new == other {
                                alternatives.push(alt.gyaml);
                            }
                        }
                        rng.shuffle(&mut alternatives);
                        loaded.insert(to.gyaml);
                        variants.push((h, to.gyaml, alternatives));
                    }
                    if let Some(n) = here.get_mut(k.gyaml) {
                        *n = n.saturating_sub(1);
                    }
                    *here.entry(to.gyaml.to_owned()).or_default() += 1;
                    *a = new;
                    swaps.push(Swap {
                        map: map.clone(),
                        file: f.clone(),
                        hash: h,
                        from: k.gyaml.to_owned(),
                        to: to.gyaml.to_owned(),
                    });
                }
                if swaps.is_empty() {
                    continue;
                }
                let new = y.write()?;
                out.push((
                    Out {
                        path: f.clone(),
                        old: b.len(),
                        new: new.len(),
                        z: zs::compress_raw(&new, Some(id.unwrap_or(BANC_DICT)))?,
                    },
                    swaps,
                ));
            }
            for (hash, first, mut others) in variants {
                others.retain(|name| loaded.contains(name));
                others.truncate(7);
                if !others.is_empty() {
                    respawns.push_str(&format!("{hash} {first} {}\n", others.join(" ")));
                }
            }
        }
        if self.mode == Mode::OnRespawn {
            if respawns.lines().count() > 512 {
                return Err(crate::error::Error::Format("Too many native enemy respawn entries"));
            }
            out.push((
                Out { path: RESPAWNS.to_owned(), old: 0, new: respawns.len(), z: respawns.into_bytes() },
                Vec::new(),
            ));
        }
        Ok(out)
    }
}
