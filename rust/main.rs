//! Conservative exchange-clock replay of one-second, passive quote decisions.
//! The Python driver sends little-endian i64 rows. Prices are in micro-USDT,
//! sizes in satoshis, and all timestamps in UTC microseconds.
use std::env;
use std::fs::File;
use std::io::{self, BufReader, BufWriter, Read, Write};

type Quote = [i64; 5]; // event, bid, ask, bid size, ask size
type Trade = [i64; 3]; // event, price, signed taker quantity
type Decision = [i64; 3]; // time, bid limit, ask limit. Zero disables the side.

const LOT: i64 = 200_000;
const MAX_AGE: i64 = 2_000_000;
const LIFE: i64 = 750_000;
const STALE: i64 = -2;
const CROSS: i64 = -1;
const UNFILLED: i64 = 0;
const SCENARIOS: [(i64, bool); 4] = [
    (100_000, false),
    (25_000, false),
    (250_000, false),
    (100_000, true),
];

fn invalid(reason: &str) -> io::Error {
    io::Error::new(io::ErrorKind::InvalidData, reason)
}

fn read_rows<const N: usize>(path: &str) -> io::Result<Vec<[i64; N]>> {
    let file = File::open(path)?;
    let bytes = file.metadata()?.len() as usize;
    if bytes == 0 || !bytes.is_multiple_of(N * 8) {
        return Err(invalid("invalid input row boundary"));
    }
    let mut reader = BufReader::with_capacity(1024 * 1024, file);
    let mut rows = Vec::with_capacity(bytes / (N * 8));
    let mut previous = 0;
    for _ in 0..bytes / (N * 8) {
        let mut row = [0_i64; N];
        for field in &mut row {
            let mut raw = [0_u8; 8];
            reader.read_exact(&mut raw)?;
            *field = i64::from_le_bytes(raw);
        }
        if row[0] < previous || row[0] <= 0 {
            return Err(invalid("unsorted or invalid timestamp"));
        }
        previous = row[0];
        rows.push(row);
    }
    Ok(rows)
}

fn order(
    side: i64,
    limit: i64,
    arrival: i64,
    top: Option<&Quote>,
    prints: &[Trade],
    queue: bool,
) -> i64 {
    let Some(q) = top else { return STALE };
    if limit <= 0 || arrival - q[0] > MAX_AGE || arrival < q[0] {
        return STALE;
    }
    let (same, opposite, ahead) = if side > 0 {
        (q[1], q[2], q[3])
    } else {
        (q[2], q[1], q[4])
    };
    if (side > 0 && limit >= opposite) || (side < 0 && limit <= opposite) {
        return CROSS;
    }
    let mut through = 0;
    let mut at_limit = 0;
    for &[ts, px, signed_qty] in prints {
        if ts <= arrival {
            continue;
        }
        if ts >= arrival + LIFE {
            break;
        }
        if signed_qty.signum() != -side {
            continue;
        }
        let quantity = signed_qty.abs();
        if (side > 0 && px < limit) || (side < 0 && px > limit) {
            through += quantity;
        } else if queue && px == limit && same == limit {
            at_limit += quantity;
        }
        // Either side of the OR is sufficient on its own. No partial fills.
        if through >= LOT || at_limit >= ahead + LOT {
            return ts;
        }
    }
    UNFILLED
}

fn simulate(
    books: &[Quote],
    trades: &[Trade],
    decisions: &[Decision],
    mut out: impl Write,
) -> io::Result<()> {
    if books
        .iter()
        .any(|q| q[1] <= 0 || q[2] <= q[1] || q[3] <= 0 || q[4] <= 0)
        || trades
            .iter()
            .any(|t| t[1] <= 0 || t[2] == 0 || t[2] == i64::MIN)
    {
        return Err(invalid("crossed book, invalid price or size"));
    }
    let mut qi = [0_usize; 4];
    let mut ti = [0_usize; 4];
    let mut previous = None;
    for &[ts, bid, ask] in decisions {
        if previous.is_some_and(|p| ts - p < 1_000_000) {
            return Err(invalid("overlapping decisions"));
        }
        previous = Some(ts);
        for (s, &(delay, queue)) in SCENARIOS.iter().enumerate() {
            let arrival = ts + delay;
            while qi[s] < books.len() && books[qi[s]][0] <= arrival {
                qi[s] += 1;
            }
            while ti[s] < trades.len() && trades[ti[s]][0] <= arrival {
                ti[s] += 1;
            }
            let top = qi[s].checked_sub(1).map(|k| &books[k]);
            for (side, limit) in [(1, bid), (-1, ask)] {
                let value = order(side, limit, arrival, top, &trades[ti[s]..], queue);
                out.write_all(&value.to_le_bytes())?;
            }
        }
    }
    out.flush()
}

fn main() -> io::Result<()> {
    let args: Vec<String> = env::args().collect();
    if args.len() != 5 {
        return Err(invalid(
            "expected: match-orders quotes.bin trades.bin decisions.bin output.bin",
        ));
    }
    let quotes = read_rows::<5>(&args[1])?;
    let trades = read_rows::<3>(&args[2])?;
    let decisions = read_rows::<3>(&args[3])?;
    let file = BufWriter::new(File::create(&args[4])?);
    simulate(&quotes, &trades, &decisions, file)
}

#[cfg(test)]
mod tests {
    use super::*;

    const T: i64 = 3_000_000;
    const B: Quote = [T, 100, 102, LOT * 2, LOT * 4];

    #[test]
    fn excludes_arrival_expiry_and_wrong_aggressor() {
        let trades = [[T, 98, -LOT], [T + 1, 98, LOT], [T + LIFE, 98, -LOT]];
        assert_eq!(order(1, 100, T, Some(&B), &trades, false), UNFILLED);
    }

    #[test]
    fn accumulates_only_excess_volume() {
        let trades = [
            [T + 1, 100, -5 * LOT],
            [T + 2, 99, -1],
            [T + 3, 99, -LOT + 1],
        ];
        assert_eq!(order(1, 100, T, Some(&B), &trades, false), T + 3);
        assert_eq!(order(1, 100, T, Some(&B), &trades, true), T + 1);
    }

    #[test]
    fn ask_and_bid_are_symmetric() {
        assert_eq!(
            order(-1, 102, T, Some(&B), &[[T + 1, 103, LOT]], false),
            T + 1
        );
        assert_eq!(
            order(1, 100, T, Some(&B), &[[T + 1, 99, -LOT]], false),
            T + 1
        );
    }

    #[test]
    fn post_only_rejects_crosses_and_locks() {
        assert_eq!(order(1, 102, T, Some(&B), &[], false), CROSS);
        assert_eq!(order(-1, 99, T, Some(&B), &[], false), CROSS);
    }

    #[test]
    fn stale_and_missing_do_not_fill() {
        assert_eq!(order(1, 100, T + MAX_AGE + 1, Some(&B), &[], false), STALE);
        assert_eq!(order(1, 100, T, None, &[], false), STALE);
        assert_eq!(order(-1, 0, T, Some(&B), &[], false), STALE);
    }

    #[test]
    fn does_not_guess_queue_off_top() {
        let tape = [[T + 1, 99, -20 * LOT]];
        assert_eq!(order(1, 99, T, Some(&B), &tape, true), UNFILLED);
    }

    #[test]
    fn exact_queue_boundary_and_no_cancellations() {
        let tape = [[T + 1, 102, 5 * LOT - 1], [T + 2, 102, 1]];
        assert_eq!(order(-1, 102, T, Some(&B), &tape, true), T + 2);
        assert_eq!(order(-1, 102, T, Some(&B), &tape, false), UNFILLED);
    }

    #[test]
    fn slower_arrival_sees_new_book_and_misses_print() {
        let q = [B, [T + 120_000, 99, 100, LOT, LOT]];
        let t = [[T + 112_000, 99, -LOT]];
        let mut out = Vec::new();
        simulate(&q, &t, &[[T, 100, 102]], &mut out).unwrap();
        let result: Vec<_> = out
            .chunks_exact(8)
            .map(|b| i64::from_le_bytes(b.try_into().unwrap()))
            .collect();
        assert_eq!(
            result,
            vec![T + 112_000, 0, T + 112_000, 0, CROSS, 0, T + 112_000, 0]
        );
    }

    #[test]
    fn rejects_crossed_books_and_overlapping_decisions() {
        assert!(simulate(&[[T, 102, 100, 1, 1]], &[], &[], Vec::new()).is_err());
        assert!(simulate(&[B], &[], &[[T, 1, 3], [T + 2, 1, 3]], Vec::new()).is_err());
    }
}
