//! Give submerged AP pickups a private copy of the moat ocarina's Always
//! effect. This runs on the effective table, including the Ice Trap patches.
use super::Result;
use ootrr_core::{frost::elink::Link, rsizetable::hash};
use std::{fs, io::Write};

const DONOR: &str = "Obj_Ocarina_Time_A_01";
const USER: &str = "Obj_AP_WaterGlint_001";

fn copy_effect(raw: &[u8]) -> Result<Vec<u8>> {
    let mut link = Link::parse(raw)?;
    let original = link.user(DONOR).ok_or("missing ocarina effect")?;
    let mut alias = link.users[original].clone();
    if link.key(original, 0) != Some("Always")
        || alias.calls.len() != 4
        || alias.boxes != [3u32, 2, 3, 0].map(u32::to_le_bytes).concat()
    {
        return Err("unsupported ocarina idle effect".into());
    }
    // Both emitters are attached to the actor without requiring a specific
    // skeleton or animation. The separate get key is never called by AP.
    for (i, effect) in [(2, "Obj_BottleLetter_Bubble_00"), (3, "Obj_Ocarina_Wait_RayShaft_00")] {
        let param = link.param_at(alias.calls[i].param_pos()).ok_or("missing idle parameters")?;
        if param.get(1).and_then(|v| link.text(v)) != Some(effect) || param.get(12).is_some() {
            return Err("unexpected ocarina attachment".into());
        }
    }
    alias.hash = hash(USER);
    let index = link.hashes.binary_search(&alias.hash).err().ok_or("duplicate underwater effect")?;
    link.hashes.insert(index, alias.hash);
    link.slots.insert(index, link.users.len());
    link.users.push(alias);
    Ok(link.write()?)
}

pub fn run() -> Result<()> {
    let raw = fs::read("/stage/links.bin")?;
    let out = copy_effect(&raw)?;
    fs::File::create_new("/stage/with-glow.bin")?.write_all(&out)?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use ootrr_core::{frost::elink::FILE, romfs::Romfs};
    use std::path::Path;

    #[test]
    fn underwater_user_is_the_only_change() -> Result<()> {
        let Some(path) = std::env::var_os("OOTRR_ROMFS") else { return Ok(()) };
        let raw = Romfs::open(Path::new(&path))?.read_zs(FILE)?;
        let before = Link::parse(&raw)?;
        let new = copy_effect(&raw)?;
        let after = Link::parse(&new)?;
        assert_eq!(after.users.len(), before.users.len() + 1);
        assert_eq!(&after.users[..before.users.len()], &before.users);
        assert_eq!(after.params, before.params);
        for (i, h) in before.hashes.iter().enumerate() {
            assert_eq!(after.slots[after.hashes.binary_search(h).unwrap()], before.slots[i]);
        }
        let mut donor = before.users[before.user(DONOR).unwrap()].clone();
        donor.hash = hash(USER);
        assert_eq!(after.users[after.user(USER).unwrap()], donor);
        assert!(copy_effect(&new).is_err());
        Ok(())
    }
}
