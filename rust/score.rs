//! Stream little-endian f32 feature rows to f64 probabilities for a numeric ensemble.
//! Reader and writer are buffered. No Python runtime is required for scoring.
use std::env;
use std::fs::File;
use std::io::{self, BufReader, BufWriter, Read, Write};

struct Node {
    feature: usize,
    left: usize,
    right: usize,
    threshold: f64,
    value: f64,
    leaf: bool,
}

struct Forest {
    width: usize,
    base: f64,
    trees: Vec<Vec<Node>>,
}

fn invalid(msg: &str) -> io::Error {
    io::Error::new(io::ErrorKind::InvalidData, msg)
}

fn bytes<const N: usize>(r: &mut impl Read) -> io::Result<[u8; N]> {
    let mut result = [0_u8; N];
    r.read_exact(&mut result)?;
    Ok(result)
}

fn index(r: &mut impl Read) -> io::Result<usize> {
    Ok(u32::from_le_bytes(bytes(r)?) as usize)
}

impl Forest {
    fn load(mut r: impl Read) -> io::Result<Self> {
        if &bytes::<4>(&mut r)? != b"MM01" {
            return Err(invalid("unsupported model version"));
        }
        let width = index(&mut r)?;
        let count = index(&mut r)?;
        let base = f64::from_le_bytes(bytes(&mut r)?);
        if !(1..=512).contains(&width) || !(1..=1024).contains(&count) || !base.is_finite() {
            return Err(invalid("invalid model header"));
        }
        let mut trees = Vec::new();
        for _ in 0..count {
            let n = index(&mut r)?;
            if !(1..=1023).contains(&n) {
                return Err(invalid("invalid tree size"));
            }
            let mut nodes = Vec::with_capacity(n);
            for i in 0..n {
                let node = Node {
                    feature: index(&mut r)?,
                    left: index(&mut r)?,
                    right: index(&mut r)?,
                    threshold: f64::from_le_bytes(bytes(&mut r)?),
                    value: f64::from_le_bytes(bytes(&mut r)?),
                    leaf: match bytes::<1>(&mut r)?[0] {
                        0 => false,
                        1 => true,
                        _ => return Err(invalid("invalid node type")),
                    },
                };
                if !node.value.is_finite()
                    || !node.threshold.is_finite()
                    || (!node.leaf
                        && (node.feature >= width
                            || node.left <= i
                            || node.left >= n
                            || node.right <= i
                            || node.right >= n))
                {
                    return Err(invalid("bad node, child index or feature"));
                }
                nodes.push(node);
            }
            trees.push(nodes);
        }
        if r.read(&mut [0])? != 0 {
            return Err(invalid("trailing model data"));
        }
        Ok(Self { width, base, trees })
    }

    fn score(&self, features: &[f32]) -> f64 {
        let mut logit = self.base;
        for tree in &self.trees {
            let mut i = 0;
            loop {
                let n = &tree[i];
                if n.leaf {
                    logit += n.value;
                    break;
                }
                i = if f64::from(features[n.feature]) <= n.threshold {
                    n.left
                } else {
                    n.right
                };
            }
        }
        1.0 / (1.0 + (-logit).exp())
    }

    fn stream(
        &self,
        mut reader: impl Read,
        mut writer: impl Write,
        interactive: bool,
    ) -> io::Result<()> {
        let mut raw = vec![0_u8; self.width * 4];
        let mut row = vec![0_f32; self.width];
        while reader.read(&mut raw[..1])? == 1 {
            reader.read_exact(&mut raw[1..])?;
            for (dst, b) in row.iter_mut().zip(raw.chunks_exact(4)) {
                *dst = f32::from_le_bytes(b.try_into().unwrap());
                if !dst.is_finite() {
                    return Err(invalid("nonfinite feature"));
                }
            }
            writer.write_all(&self.score(&row).to_le_bytes())?;
            if interactive {
                writer.flush()?;
            }
        }
        writer.flush()
    }
}

fn main() -> io::Result<()> {
    let file = env::args()
        .nth(1)
        .ok_or_else(|| invalid("expected: score-quotes MODEL"))?;
    let forest = Forest::load(BufReader::new(File::open(file)?))?;
    let input = BufReader::with_capacity(1 << 20, io::stdin().lock());
    let output = BufWriter::with_capacity(1 << 16, io::stdout().lock());
    forest.stream(
        input,
        output,
        env::args().nth(2).as_deref() == Some("--interactive"),
    )
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn rejects_incomplete_and_unknown_model() {
        assert!(Forest::load(&b"MM01"[..]).is_err());
        assert!(Forest::load(&b"junk"[..]).is_err());
    }

    #[test]
    fn checks_frame_boundaries_and_finiteness() {
        let f = Forest {
            width: 1,
            base: 0.0,
            trees: vec![],
        };
        assert_eq!(f.score(&[1.0]), 0.5);
        assert!(f.stream(&[0, 0][..], Vec::new(), true).is_err());
        assert!(f
            .stream(&f32::NAN.to_le_bytes()[..], Vec::new(), false)
            .is_err());
    }
}
