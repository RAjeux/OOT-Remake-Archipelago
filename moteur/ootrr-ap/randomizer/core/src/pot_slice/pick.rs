use std::collections::BTreeMap as BM;

use crate::pot_slice::data::Kind;
use crate::slice::data::{Data, State};
use crate::slice::support::{Mode, Plan};
use crate::world::{LocId, World};

// Obj_BrokenBox_A_03 is a reusable switch weight. It bounces when thrown,
// so it cannot deliver a breakable's drop. Keep its catalogue and scan rows
// intact for older seed files that already have a placement here.
pub(crate) const SWITCH_CRATES: [&str; 5] = [
    "Fire Temple Flame Maze Remake Crate 1",
    "Fire Temple Hammer Staircase Small Wooden Crate 1",
    "Fire Temple Hammer Staircase Small Wooden Crate 2",
    "Jabu Jabus Belly Before Boss Remake Crate 1",
    "Jabu Jabus Belly Main Remake Crate 1",
];

pub fn why(s: State) -> &'static str {
    match s {
        State::Eligible => "shuffled",
        State::Pooled | State::Pool => "the match is only a guess inside a pool",
        State::Special => "not a plain breakable with a safe saved row",
        State::Unmapped => "its vanilla item has no world pickup in the remake",
        State::Mismatch => "the actor was not found or holds something else",
        State::Event | State::Check => "not a plain breakable",
    }
}

fn mode_of(p: &Plan, k: Kind) -> Mode {
    match k {
        Kind::Crate => p.drops.crates,
        Kind::Hive => p.drops.hives,
        Kind::Rock => p.drops.rocks,
        Kind::Grass => p.drops.grass,
        Kind::Pot | Kind::Flying => p.drops.pots,
    }
}

fn cut(m: Mode, dungeon: bool) -> Option<&'static str> {
    match (m, dungeon) {
        (Mode::Overworld, true) => Some("its shuffle setting is overworld only"),
        (Mode::Dungeons, false) => Some("its shuffle setting is dungeons only"),
        _ => None,
    }
}

pub fn add(d: &Data, w: &World, p: &Plan, free: &mut Vec<LocId>, left: &mut BM<String, usize>) -> usize {
    let mut seen: usize = 0;
    for l in &d.pots.locs {
        let Some(k) = Kind::of(&l.kind) else {
            continue;
        };
        let m: Mode = mode_of(p, k);
        if m == Mode::Off {
            continue;
        }
        seen += 1;
        let st: State = d.pots.state_of(&l.name).unwrap_or(State::Mismatch);
        let id: Option<LocId> = w.loc(&l.name);
        let dungeon: bool = id.is_some_and(|i| w.regions[w.locs[i].region].dungeon.is_some());
        let why: Option<&str> = if k == Kind::Crate && SWITCH_CRATES.contains(&l.name.as_str()) {
            Some("a reusable switch weight cannot drop an item")
        } else if st != State::Eligible {
            Some(why(st))
        } else if id.is_none() {
            Some("location is not in the logic world")
        } else {
            cut(m, dungeon)
        };
        match (why, id) {
            (None, Some(i)) => free.push(i),
            (Some(r), _) => *left.entry(r.to_string()).or_insert(0) += 1,
            (None, None) => {}
        }
    }
    seen
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::settings::{Settings, Value};
    use crate::slice::logic::world;
    use crate::slice::support::plan;

    fn run(pots: &str, crates: &str) -> (usize, usize, Vec<String>) {
        let d: Data = Data::load().unwrap();
        let mut s: Settings = Settings::default();
        s.set("shuffle_pots", Value::s(pots)).unwrap();
        s.set("shuffle_crates", Value::s(crates)).unwrap();
        let p: Plan = plan(&s).unwrap();
        let w: World = world(&d).unwrap();
        let mut free: Vec<LocId> = Vec::new();
        let mut left: BM<String, usize> = BM::new();
        let seen: usize = add(&d, &w, &p, &mut free, &mut left);
        let names: Vec<String> = free.iter().map(|i| w.locs[*i].name.clone()).collect();
        (seen, free.len(), names)
    }

    #[test]
    fn nothing_is_added_while_the_settings_are_off() {
        assert_eq!(run("off", "off").0, 0);
        assert!(run("off", "off").2.is_empty());
    }

    #[test]
    fn modes_split_dungeon_pots_from_overworld_pots() {
        let d: Data = Data::load().unwrap();
        let w: World = world(&d).unwrap();
        let all: usize = run("all", "off").1;
        let dun: Vec<String> = run("dungeons", "off").2;
        let ove: Vec<String> = run("overworld", "off").2;
        assert!(all > 40, "{all}");
        assert_eq!(dun.len() + ove.len(), all);
        assert!(dun.iter().all(|n| w.regions[w.locs[w.loc(n).unwrap()].region].dungeon.is_some()));
        assert!(ove.iter().all(|n| w.regions[w.locs[w.loc(n).unwrap()].region].dungeon.is_none()));
        assert!(!dun.is_empty());
    }

    #[test]
    fn crates_follow_their_own_setting() {
        let only: (usize, usize, Vec<String>) = run("off", "all");
        assert!(only.1 >= 1);
        let d: Data = Data::load().unwrap();
        assert!(only.2.iter().all(|n| d.pots.kind_of(n) == Some(Kind::Crate)));
    }

    #[test]
    fn switch_crates_cover_exactly_the_native_portable_boxes() {
        use std::collections::BTreeSet;
        let d = Data::load().unwrap();
        let flags = crate::flags::from_json(&crate::json::parse(include_str!("../../../../data/flags.json")).unwrap()).unwrap();
        let weights: BTreeSet<_> = flags.flags.iter().filter(|f| f.how.as_deref() == Some("placement")
            && f.name.as_deref().is_some_and(|n| n.starts_with("Obj_BrokenBox_A_03@"))).map(|f| f.hash).collect();
        let covered: BTreeSet<_> = SWITCH_CRATES.iter().flat_map(|name| d.pots.get(name).unwrap().refs.iter().map(|r| r.hash)).collect();
        assert_eq!(covered, weights);
        assert_eq!(covered.len(), 6);
        for loc in d.pots.locs.iter().filter(|l| l.kind == "crate") {
            assert_eq!(SWITCH_CRATES.contains(&loc.name.as_str()), loc.refs.iter().any(|r| weights.contains(&r.hash)), "{}", loc.name);
        }
    }

    #[test]
    fn switch_crates_never_enter_plando_or_either_generator() {
        use crate::slice::generate::{generate_data, generate_data_vanilla_donor, plando_options, GenOpts};
        let d = Data::load().unwrap();
        let mut settings = Settings::default();
        settings.set("shuffle_crates", Value::s("all")).unwrap();
        let selectable = plando_options(&d, &settings).unwrap().0;
        let normal = generate_data(&d, &settings, "switch crates", &GenOpts::default()).unwrap();
        let donor = generate_data_vanilla_donor(&d, &settings, "switch crates", &GenOpts::default()).unwrap();
        for loc in d.pots.locs.iter().filter(|l| l.kind == "crate" && d.pots.state_of(&l.name) == Some(State::Eligible)) {
            let breakable = !SWITCH_CRATES.contains(&loc.name.as_str());
            assert_eq!(selectable.contains(&loc.name), breakable, "{}", loc.name);
            for seed in [&normal.seed_file, &donor.seed_file] {
                assert_eq!(seed.placements.contains_key(&loc.name), breakable, "{}", loc.name);
            }
        }
    }

    fn hive_run() -> (usize, Vec<LocId>, BM<String, usize>) {
        let d: Data = Data::load().unwrap();
        let mut s: Settings = Settings::default();
        s.set(crate::pot_slice::plan::HIVES, Value::Bool(true)).unwrap();
        let p: Plan = plan(&s).unwrap();
        let w: World = world(&d).unwrap();
        let mut free: Vec<LocId> = Vec::new();
        let mut left: BM<String, usize> = BM::new();
        let seen: usize = add(&d, &w, &p, &mut free, &mut left);
        (seen, free, left)
    }

    #[test]
    fn the_seven_beehives_follow_their_own_setting() {
        let d: Data = Data::load().unwrap();
        let w: World = world(&d).unwrap();
        let (seen, free, left): (usize, Vec<LocId>, BM<String, usize>) = hive_run();
        assert_eq!((seen, free.len()), (7, 7), "{left:?}");
        assert!(free.iter().all(|i| d.pots.kind_of(&w.locs[*i].name) == Some(Kind::Hive)));
        assert!(free.iter().all(|i| w.locs[*i].name.starts_with("Kak Hole Beehive ")));
        assert!(left.is_empty());
        assert_eq!(run("off", "off").0, 0);
        assert!(run("all", "all").2.iter().all(|n| d.pots.kind_of(n) != Some(Kind::Hive)));
    }
}
