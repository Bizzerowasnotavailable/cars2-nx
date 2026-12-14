//! cars2ctl - inspect and extract the user's own Xbox 360 disc image.
//!
//! The port never ships a game file. This tool reads the XDVDFS file system of
//! an XGD1/XGD2/XGD3 image, checks default.xex, and extracts the files the
//! build needs. It is native code so a 7-8 GB image is read at disk speed.
//!
//! Usage:
//!   cars2ctl verify  "path/to/Cars 2.iso"
//!   cars2ctl list    "path/to/Cars 2.iso"
//!   cars2ctl extract "path/to/Cars 2.iso" game
//!   cars2ctl manifest "path/to/Cars 2.iso" assets.json

use std::collections::HashSet;
use std::env;
use std::fs::{self, File};
use std::io::{self, BufReader, BufWriter, Read, Seek, SeekFrom, Write};
use std::path::{Path, PathBuf};

const SECTOR: u64 = 2048;
const MAGIC: &[u8; 20] = b"MICROSOFT*XBOX*MEDIA";
const ATTR_DIRECTORY: u8 = 0x10;
const MAX_DIR_BYTES: u32 = 256 << 20;

/// Start of the game partition for the known disc layouts.
const KNOWN_BASES: &[(u64, &str)] = &[
    (0x0FD90000, "XGD2 (most Xbox 360 discs)"),
    (0x02080000, "XGD3 (late titles)"),
    (0x18300000, "XGD1 (original Xbox layout)"),
    (0, "raw partition / trimmed image"),
];

struct Entry {
    path: String,
    sector: u32,
    size: u32,
    is_dir: bool,
}

struct Disc {
    file: File,
    base: u64,
    label: &'static str,
    root_sector: u32,
    root_size: u32,
}

fn read_at(file: &mut File, offset: u64, len: usize) -> io::Result<Vec<u8>> {
    file.seek(SeekFrom::Start(offset))?;
    let mut buf = vec![0u8; len];
    file.read_exact(&mut buf)?;
    Ok(buf)
}

fn u32_le(buf: &[u8], off: usize) -> u32 {
    u32::from_le_bytes([buf[off], buf[off + 1], buf[off + 2], buf[off + 3]])
}

fn u32_be(buf: &[u8], off: usize) -> u32 {
    u32::from_be_bytes([buf[off], buf[off + 1], buf[off + 2], buf[off + 3]])
}

impl Disc {
    fn open(path: &Path) -> Result<Disc, String> {
        let mut file = File::open(path).map_err(|e| format!("cannot open {}: {e}", path.display()))?;
        let size = file.metadata().map_err(|e| e.to_string())?.len();
        for &(base, label) in KNOWN_BASES {
            if base + 32 * SECTOR + MAGIC.len() as u64 > size {
                continue;
            }
            let head = read_at(&mut file, base + 32 * SECTOR, MAGIC.len()).map_err(|e| e.to_string())?;
            if head == MAGIC {
                let vd = read_at(&mut file, base + 32 * SECTOR, SECTOR as usize).map_err(|e| e.to_string())?;
                if vd.len() < SECTOR as usize {
                    continue;
                }
                let root_sector = u32_le(&vd, 0x14);
                let root_size = u32_le(&vd, 0x18);
                return Ok(Disc { file, base, label, root_sector, root_size });
            }
        }
        Err("no XDVDFS file system found: the image is not a plain Xbox 360 .iso".into())
    }

    fn read_dir(&mut self, sector: u32, size: u32, prefix: &str) -> Result<Vec<Entry>, String> {
        if size == 0 || size > MAX_DIR_BYTES {
            return Ok(Vec::new());
        }
        let table = read_at(&mut self.file, self.base + sector as u64 * SECTOR, size as usize)
            .map_err(|e| format!("directory at sector {sector}: {e}"))?;
        let mut entries = Vec::new();
        let mut seen = HashSet::new();
        let mut stack = vec![0usize];
        while let Some(off) = stack.pop() {
            if !seen.insert(off) || off + 14 > table.len() {
                continue;
            }
            let left = u16::from_le_bytes([table[off], table[off + 1]]) as usize;
            let right = u16::from_le_bytes([table[off + 2], table[off + 3]]) as usize;
            let sec = u32_le(&table, off + 4);
            let sz = u32_le(&table, off + 8);
            let attrs = table[off + 12];
            let name_len = table[off + 13] as usize;
            for child in [left, right] {
                if child != 0 && child != 0xFFFF {
                    stack.push(child * 4);
                }
            }
            let end = off + 14 + name_len;
            if name_len == 0 || end > table.len() {
                continue;
            }
            let name = String::from_utf8_lossy(&table[off + 14..end]).to_string();
            let path = if prefix.is_empty() { name } else { format!("{prefix}/{name}") };
            entries.push(Entry {
                path,
                sector: sec,
                size: sz,
                is_dir: attrs & ATTR_DIRECTORY != 0,
            });
        }
        Ok(entries)
    }

    fn walk(&mut self) -> Result<Vec<Entry>, String> {
        let mut all = Vec::new();
        let mut queue = vec![(self.root_sector, self.root_size, String::new())];
        while let Some((sector, size, prefix)) = queue.pop() {
            let entries = self.read_dir(sector, size, &prefix)?;
            for entry in entries {
                if entry.is_dir {
                    queue.push((entry.sector, entry.size, entry.path.clone()));
                }
                all.push(entry);
            }
        }
        all.sort_by(|a, b| a.path.cmp(&b.path));
        Ok(all)
    }

    fn copy_file(&mut self, entry: &Entry, out: &Path) -> Result<(), String> {
        let dest = out.join(&entry.path);
        if let Some(parent) = dest.parent() {
            fs::create_dir_all(parent).map_err(|e| format!("{}: {e}", parent.display()))?;
        }
        self.file
            .seek(SeekFrom::Start(self.base + entry.sector as u64 * SECTOR))
            .map_err(|e| e.to_string())?;
        let mut reader = BufReader::new((&mut self.file).take(entry.size as u64));
        let mut writer = BufWriter::new(File::create(&dest).map_err(|e| format!("{}: {e}", dest.display()))?);
        io::copy(&mut reader, &mut writer).map_err(|e| format!("{}: {e}", entry.path))?;
        writer.flush().map_err(|e| e.to_string())
    }
}

fn safe_parts(path: &str) -> bool {
    !path.is_empty()
        && path.split('/').all(|p| !p.is_empty() && p != "." && p != ".." && !p.contains('\\') && !p.contains(':'))
}

fn xex_info(path: &Path) -> Result<(), String> {
    let mut file = File::open(path).map_err(|e| format!("{}: {e}", path.display()))?;
    let mut header = [0u8; 0x1000];
    file.read_exact(&mut header).map_err(|e| e.to_string())?;
    if &header[..4] != b"XEX2" {
        return Err(format!("{} does not start with XEX2", path.display()));
    }
    let security_off = u32_be(&header, 0x10) as u64;
    let optional_count = u32_be(&header, 0x14) as usize;
    let mut info = std::collections::HashMap::new();
    for i in 0..optional_count {
        let off = 0x18 + i * 8;
        if off + 8 > header.len() {
            break;
        }
        info.insert(u32_be(&header, off), u32_be(&header, off + 4));
    }
    println!("== default.xex ==");
    println!("  file            : {} ({} bytes)", path.display(), file.metadata().map(|m| m.len()).unwrap_or(0));
    if let Some(&off) = info.get(&0x0004_0006) {
        let mut exec = [0u8; 24];
        file.seek(SeekFrom::Start(off as u64)).map_err(|e| e.to_string())?;
        file.read_exact(&mut exec).map_err(|e| e.to_string())?;
        let media_id = u32_be(&exec, 0);
        let version = u32_be(&exec, 4);
        let title_id = u32_be(&exec, 12);
        println!("  title ID        : {title_id:08X}");
        println!("  media ID        : {media_id:08X}");
        println!("  version         : {}.{}.{}.{}", version >> 28, (version >> 16) & 0xFFF, (version >> 8) & 0xFF, version & 0xFF);
    }
    if let Some(&base) = info.get(&0x0001_0201) {
        println!("  image base      : 0x{base:08X}");
    }
    if let Some(&entry) = info.get(&0x0001_0100) {
        println!("  entry point     : 0x{entry:08X}");
    }
    file.seek(SeekFrom::Start(security_off + 4)).map_err(|e| e.to_string())?;
    let mut image_size = [0u8; 4];
    file.read_exact(&mut image_size).map_err(|e| e.to_string())?;
    println!("  image size      : {} bytes", u32_be(&image_size, 0));
    Ok(())
}

const SHA256_K: [u32; 64] = [
    0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
    0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
    0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
    0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
    0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
    0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
    0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
    0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
];

fn sha256(data: &[u8]) -> [u8; 32] {
    let mut h: [u32; 8] = [
        0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19,
    ];
    let mut msg = data.to_vec();
    let bits = (data.len() as u64) * 8;
    msg.push(0x80);
    while msg.len() % 64 != 56 {
        msg.push(0);
    }
    msg.extend_from_slice(&bits.to_be_bytes());
    for chunk in msg.chunks_exact(64) {
        let mut w = [0u32; 64];
        for i in 0..16 {
            w[i] = u32::from_be_bytes([chunk[i * 4], chunk[i * 4 + 1], chunk[i * 4 + 2], chunk[i * 4 + 3]]);
        }
        for i in 16..64 {
            let s0 = w[i - 15].rotate_right(7) ^ w[i - 15].rotate_right(18) ^ (w[i - 15] >> 3);
            let s1 = w[i - 2].rotate_right(17) ^ w[i - 2].rotate_right(19) ^ (w[i - 2] >> 10);
            w[i] = w[i - 16].wrapping_add(s0).wrapping_add(w[i - 7]).wrapping_add(s1);
        }
        let (mut a, mut b, mut c, mut d, mut e, mut f, mut g, mut hh) =
            (h[0], h[1], h[2], h[3], h[4], h[5], h[6], h[7]);
        for i in 0..64 {
            let s1 = e.rotate_right(6) ^ e.rotate_right(11) ^ e.rotate_right(25);
            let ch = (e & f) ^ (!e & g);
            let t1 = hh.wrapping_add(s1).wrapping_add(ch).wrapping_add(SHA256_K[i]).wrapping_add(w[i]);
            let s0 = a.rotate_right(2) ^ a.rotate_right(13) ^ a.rotate_right(22);
            let maj = (a & b) ^ (a & c) ^ (b & c);
            let t2 = s0.wrapping_add(maj);
            hh = g; g = f; f = e;
            e = d.wrapping_add(t1);
            d = c; c = b; b = a;
            a = t1.wrapping_add(t2);
        }
        h[0] = h[0].wrapping_add(a); h[1] = h[1].wrapping_add(b);
        h[2] = h[2].wrapping_add(c); h[3] = h[3].wrapping_add(d);
        h[4] = h[4].wrapping_add(e); h[5] = h[5].wrapping_add(f);
        h[6] = h[6].wrapping_add(g); h[7] = h[7].wrapping_add(hh);
    }
    let mut out = [0u8; 32];
    for (i, word) in h.iter().enumerate() {
        out[i * 4..i * 4 + 4].copy_from_slice(&word.to_be_bytes());
    }
    out
}

fn sha256_file(path: &Path) -> Result<String, String> {
    let data = fs::read(path).map_err(|e| format!("{}: {e}", path.display()))?;
    Ok(sha256(&data).iter().map(|b| format!("{b:02x}")).collect())
}

fn main() {
    let args: Vec<String> = env::args().skip(1).collect();
    if args.len() < 2 {
        eprintln!("usage: cars2ctl <verify|list|extract|manifest> <iso> [out]");
        std::process::exit(2);
    }
    let command = args[0].as_str();
    let iso = PathBuf::from(&args[1]);
    let result = (|| -> Result<(), String> {
        let mut disc = Disc::open(&iso)?;
        let entries = disc.walk()?;
        let files: Vec<&Entry> = entries.iter().filter(|e| !e.is_dir).collect();
        let total: u64 = files.iter().map(|e| e.size as u64).sum();
        println!("partition: 0x{:08X} ({})", disc.base, disc.label);
        println!("{} files, {} directories, {} bytes", files.len(), entries.len() - files.len(), total);
        match command {
            "list" => {
                for entry in &entries {
                    if entry.is_dir {
                        println!("[dir] {}", entry.path);
                    } else {
                        println!("{:12}  {}", entry.size, entry.path);
                    }
                }
            }
            "verify" => {
                if let Some(entry) = files.iter().find(|e| e.path.eq_ignore_ascii_case("default.xex")) {
                    let tmp = std::env::temp_dir().join("cars2ctl-verify");
                    let _ = fs::remove_dir_all(&tmp);
                    fs::create_dir_all(&tmp).map_err(|e| e.to_string())?;
                    disc.copy_file(entry, &tmp)?;
                    let extracted = tmp.join("default.xex");
                    xex_info(&extracted)?;
                    println!("  sha256          : {}", sha256_file(&extracted)?);
                    let _ = fs::remove_dir_all(&tmp);
                } else {
                    println!("warning: no default.xex at the disc root");
                }
            }
            "extract" => {
                let out = PathBuf::from(args.get(2).ok_or("extract needs an output folder")?);
                fs::create_dir_all(&out).map_err(|e| e.to_string())?;
                for entry in &entries {
                    if entry.is_dir {
                        fs::create_dir_all(out.join(&entry.path)).map_err(|e| e.to_string())?;
                        continue;
                    }
                    if !safe_parts(&entry.path) {
                        return Err(format!("unsafe name in image: {}", entry.path));
                    }
                    disc.copy_file(entry, &out)?;
                }
                println!("extracted into {}", out.display());
            }
            "manifest" => {
                let out = PathBuf::from(args.get(2).ok_or("manifest needs an output file")?);
                let json = format!(
                    "{{\"title_id\":\"425607FE\",\"files\":{},\"bytes\":{}}}",
                    files.len(),
                    total
                );
                fs::write(&out, json).map_err(|e| e.to_string())?;
                println!("wrote {}", out.display());
            }
            other => return Err(format!("unknown command {other}")),
        }
        Ok(())
    })();
    if let Err(error) = result {
        eprintln!("error: {error}");
        std::process::exit(1);
    }
}
