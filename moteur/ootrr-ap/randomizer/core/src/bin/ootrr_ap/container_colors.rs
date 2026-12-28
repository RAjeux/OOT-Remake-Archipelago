//! Separate albedos for the staged AP container models. The caller owns model
//! references, actor variants and resource allocations.
use super::{Result, field};
use ootrr_core::{
    json::Json,
    song_models,
    tex::{astc, bntx, repaint, shift, surface},
    zs,
};
use std::{collections::BTreeSet, fs, io::Write, path::Path};

struct Texture<'a> {
    source: &'a str,
    target: &'a str,
    old: &'a str,
    new: &'a str,
}

fn textures(request: &Json) -> Result<Vec<Texture<'_>>> {
    let rows = request.get("textures").and_then(Json::as_arr).ok_or("missing container textures")?;
    if rows.len() > 32 {
        return Err("too many container textures".into());
    }
    let mut names = BTreeSet::new();
    let mut jobs = Vec::new();
    for row in rows {
        let source = field(row, "source")?;
        let target = field(row, "target")?;
        let old = field(row, "old")?;
        let new = field(row, "new")?;
        // Derive both complete paths from one ASCII basename. This also excludes
        // Windows drive prefixes, alternate streams, slashes and relative paths.
        if !(7..=96).contains(&old.len())
            || !old.bytes().all(|c| c.is_ascii_alphanumeric() || c == b'_')
            || !old.ends_with("_Alb")
            || old[..2].eq_ignore_ascii_case("AP")
            || new != format!("AP{}", &old[2..])
            || source != song_models::tex_file(old)
            || target != song_models::tex_file(new)
            || !names.insert(new.to_ascii_lowercase())
        {
            return Err("invalid or duplicate AP container albedo".into());
        }
        jobs.push(Texture { source, target, old, new });
    }
    Ok(jobs)
}

// Work in the texture's encoded sRGB range. Lift dark clay and wood into blue
// shadows, then let highlights approach white without clipping the grain.
fn turquoise(rgb: [u8; 3]) -> [u8; 3] {
    let y = shift::luma(rgb.map(f32::from));
    let (a, b, t) = if y < 155.0 {
        ([0.0, 27.0, 64.0], [5.0, 247.0, 236.0], y / 155.0)
    } else {
        ([5.0, 247.0, 236.0], [171.0, 255.0, 253.0], (y - 155.0) / 100.0)
    };
    std::array::from_fn(|i| (a[i] + t * (b[i] - a[i])).round() as u8)
}

fn recolor(raw: &[u8], job: &Texture<'_>) -> Result<Vec<u8>> {
    let entries = bntx::parse(raw)?;
    let [tex] = entries.as_slice() else {
        return Err("expected a single container albedo".into());
    };
    if tex.name != job.old || tex.comp != [2, 3, 4, 5] || tex.fmt & 0xff != 6 {
        return Err("unexpected container albedo name or channels".into());
    }
    let kind = match surface::kind(tex.fmt) {
        Some(k @ (surface::Kind::Bc1 | surface::Kind::Astc(..))) => k,
        _ => return Err("unsupported container albedo format".into()),
    };
    let mut out = raw.to_vec();
    // repaint works over the entire tiled payload, including every mip level.
    let count = repaint::repaint(&mut out, &turquoise)?;
    let range = tex.off..tex.off + tex.size;
    if let surface::Kind::Astc(w, h) = kind {
        // Refitting ASTC endpoints can quantize alpha. Retain the native block
        // whenever even one decoded texel would change its opacity.
        let mut a = [[0; 4]; astc::MAX_TEXELS];
        let mut b = a;
        for (src, dst) in raw[range.clone()].chunks_exact(16).zip(out[range.clone()].chunks_exact_mut(16)) {
            if src != dst && (!astc::decode_block(src.try_into()?, w, h, true, &mut a)
                || !astc::decode_block((&*dst).try_into()?, w, h, true, &mut b)
                || (0..w * h).any(|i| a[i][3] != b[i][3]))
            {
                dst.copy_from_slice(src);
            }
        }
    }
    if count.changed == 0 || raw[range.clone()] == out[range] {
        return Err("no container albedo blocks could be recolored".into());
    }
    if song_models::rename(&mut out[..tex.off], job.old, job.new)? != 1 {
        return Err("unexpected container texture name table".into());
    }
    Ok(out)
}

fn stage(request: &Json, game: &Path, overlay: &Path) -> Result<usize> {
    let jobs = textures(request)?;
    if jobs.is_empty() {
        return Ok(0);
    }
    let mut decoder = zs::Zs::new();
    let mut outputs = Vec::new();
    for job in &jobs {
        let dest = overlay.join(job.target);
        if dest.try_exists()? || game.join(job.target).try_exists()? {
            return Err("container texture already exists".into());
        }
        // Native albedo frames are independent of Pack/ZsDic.pack.zs.
        let frame = fs::read(game.join(job.source))?;
        let raw = decoder.decompress(&frame)?;
        let painted = recolor(&raw, job)?;
        outputs.push((dest, zs::compress_raw(&painted, zs::dict_of(&frame))?));
    }
    // Validate the entire batch before creating anything in the private mod.
    let dir = overlay.join("Tex");
    if !dir.try_exists()? {
        fs::create_dir(&dir)?;
    }
    if !dir.symlink_metadata()?.is_dir() {
        return Err("expected a normal mod texture directory".into());
    }
    for (dest, data) in outputs {
        fs::File::create_new(dest)?.write_all(&data)?;
    }
    Ok(jobs.len())
}

pub fn run(request: &Json) -> Result<()> {
    let count = stage(request, Path::new("/game"), Path::new("/mod"))?;
    println!("Prepared {count} AP container albedos.");
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use bntx::fixture::{Fake, build};

    fn row(old: &str) -> Json {
        let new = format!("AP{}", &old[2..]);
        Json::obj().with("source", song_models::tex_file(old).into())
            .with("target", song_models::tex_file(&new).into())
            .with("old", old.into()).with("new", new.into())
    }

    fn request(rows: Vec<Json>) -> Json {
        Json::obj().with("textures", Json::Arr(rows))
    }

    #[test]
    fn paths_must_match_unique_container_aliases() {
        let valid = row("Rock_Pot_A_Alb");
        assert!(textures(&request(vec![valid.clone()])).is_ok());
        for invalid in [
            row("APck_Pot_A_Alb"), row("Rock_Pot_A_Nrm"), row("Ro../Pot_Alb"),
            row("Ro\\Pot_Alb"), row("Ro:Pot_Alb"),
            valid.clone().with("source", "../Tex/Rock_Pot_A_Alb.bntx.zs".into()),
            valid.clone().with("target", "Tex/../APck_Pot_A_Alb.bntx.zs".into()),
            valid.clone().with("new", "APother_Alb".into()),
        ] {
            assert!(textures(&request(vec![invalid])).is_err());
        }
        assert!(textures(&request(vec![valid.clone(), row("rock_pot_A_Alb")])).is_err());
        assert!(textures(&request(vec![valid.clone(), valid])).is_err());
    }

    #[test]
    fn astc_tint_keeps_shadows_highlights_opacity_and_size() {
        let raw = build(&[Fake {
            name: "Rock_Pot_A_Alb", fmt: bntx::ASTC_4X4_SRGB, w: 12, h: 8, layout: 0,
            comp: [2, 3, 4, 5], rgba: |x, y| [50 + x as u8 * 80, 60 + x as u8 * 60, 10, y as u8 * 175],
        }]);
        let jobs = request(vec![row("Rock_Pot_A_Alb"), row("Rock_Pot_A_02_Alb")]);
        let jobs = textures(&jobs).unwrap();
        assert!(recolor(&raw, &jobs[1]).is_err());
        let output = recolor(&raw, &jobs[0]).unwrap();
        assert_eq!(output.len(), raw.len());
        let mut tex = bntx::parse(&raw).unwrap().remove(0);
        tex.name = jobs[0].new.into();
        assert_eq!(bntx::parse(&output).unwrap(), [tex.clone()]);
        let image = surface::decode(&output, &tex).unwrap();
        for y in 0..image.h {
            for x in 0..image.w {
                let [r, g, b, a] = image.at(x, y);
                assert!(r < g && r < b);
                assert_eq!(a, (y / 4) as u8 * 175);
            }
        }
        assert!(image.at(8, 0)[1] > image.at(0, 0)[1] + 100);
    }

    #[test]
    fn native_container_albedos_keep_their_silhouettes_when_available() {
        let Some(game) = std::env::var_os("OOTRR_ROMFS") else { return };
        let mut rows = vec![row("Rock_Pot_A_Alb"), row("Obj_BrokenBox_A_04_Alb"),
            row("Stone_BrokenBox_A_Alb"), row("MT_Rock_LiftRock_A_01_Alb"),
            row("Plant_LiftGrass_A_02_Alb"), row("Obj_Plant_A_BillBoard_Alb")];
        rows.extend((2..=8).map(|n| row(&format!("Rock_Pot_A_0{n}_Alb"))));
        let mut decoder = zs::Zs::new();
        for job in textures(&request(rows)).unwrap() {
            let frame = fs::read(Path::new(&game).join(job.source)).unwrap();
            let raw = decoder.decompress(&frame).unwrap();
            let output = recolor(&raw, &job).unwrap();
            let mut tex = bntx::parse(&raw).unwrap().remove(0);
            tex.name = job.new.into();
            assert_eq!(bntx::parse(&output).unwrap(), [tex.clone()]);
            // Read the native level offsets independently of repaint's block loop.
            let offset = |at: usize| u64::from_le_bytes(raw[at..at + 8].try_into().unwrap()) as usize;
            let brti = offset(offset(0x28));
            let levels = u16::from_le_bytes(raw[brti + 0x16..brti + 0x18].try_into().unwrap()) as usize;
            let table = offset(brti + 0x70);
            assert!(levels > 1);
            let mut end = tex.off + tex.size;
            for level in (0..levels).rev() {
                let start = offset(table + level * 8);
                assert!(output[start..end] != raw[start..end], "{} mip {level}", job.old);
                end = start;
            }
            assert_eq!(end, tex.off);
            let before = surface::decode(&raw, &tex).unwrap();
            let after = surface::decode(&output, &tex).unwrap();
            let mut cyan = 0;
            let mut visible = 0;
            for (p, q) in before.px.chunks_exact(4).zip(after.px.chunks_exact(4)) {
                assert_eq!(p[3], q[3], "opacity of {}", job.old);
                if q[3] > 127 {
                    visible += 1;
                    if q[0] < q[1] && q[0] < q[2] {
                        cyan += 1;
                    }
                }
            }
            assert!(cyan * 5 > visible * 4, "insufficient cyan pixels in {}: {cyan}/{visible}", job.old);
        }
    }
}
