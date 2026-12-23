#!/usr/bin/env python3
"""Sample memory while a build runs in its own cgroup.

usage: memwatch.py run <unit-cgroup-dir-file> <csv>   sample until killed
       memwatch.py report <csv>                       print a summary
The build's demand is anon + swap of its cgroup; page cache is excluded
because the kernel can drop it.
"""
import csv, os, sys, time

GB = 1 << 30


def meminfo():
    d = {}
    with open("/proc/meminfo") as f:
        for line in f:
            k, v = line.split(":")
            d[k] = int(v.split()[0]) * 1024
    return d


def read(path):
    try:
        with open(path) as f:
            return f.read()
    except OSError:
        return ""


def keyed(text, key):
    for line in text.splitlines():
        p = line.split()
        if len(p) == 2 and p[0] == key:
            return int(p[1])
    return 0


def procs(cg):
    """(rss, label) of compiler and linker processes in the cgroup, largest first."""
    out = []
    page = os.sysconf("SC_PAGE_SIZE")
    for pid in read(cg + "/cgroup.procs").split():
        comm = read(f"/proc/{pid}/comm").strip()
        statm = read(f"/proc/{pid}/statm").split()
        if not statm:
            continue
        args = read(f"/proc/{pid}/cmdline").split("\0")
        name = ""
        if comm.startswith("cc1"):
            name = next((os.path.basename(a) for a in args if a.endswith((".cpp", ".cc", ".cxx", ".c"))), "")
        elif comm.startswith(("ld", "collect2", "lld")) and "-o" in args:
            name = os.path.basename(args[args.index("-o") + 1])
        out.append((int(statm[1]) * page, f"{comm}:{name}" if name else comm))
    return sorted(out, reverse=True)


def run(cgfile, path):
    t0 = time.time()
    last = 0.0
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["sec", "avail_gb", "anon_gb", "swap_gb", "oom_kill", "cc1plus", "link", "top"])
        while True:
            cg = read(cgfile).strip()
            stat = read(cg + "/memory.stat") if cg else ""
            if stat:
                ps = procs(cg)
                row = [
                    round(time.time() - t0),
                    round(meminfo()["MemAvailable"] / GB, 2),
                    round(keyed(stat, "anon") / GB, 2),
                    round(int(read(cg + "/memory.swap.current") or 0) / GB, 2),
                    keyed(read(cg + "/memory.events"), "oom_kill"),
                    sum(p[1].startswith("cc1plus") for p in ps),
                    sum(p[1].startswith(("ld", "lld")) for p in ps),
                    " ".join(f"{r / GB:.2f}G={n}" for r, n in ps[:4]),
                ]
                w.writerow(row)
                f.flush()
                if time.time() - last >= 30:
                    last = time.time()
                    print("[mem]", *row, flush=True)
            time.sleep(1)


def report(path):
    with open(path) as f:
        rows = list(csv.DictReader(f))
    if not rows:
        sys.exit("no samples")
    need = lambda r: float(r["anon_gb"]) + float(r["swap_gb"])
    peak = max(rows, key=need)
    print(f"- samples: {len(rows)}, last at {rows[-1]['sec']} s")
    print(f"- peak demand (anon + swap): {need(peak):.2f} GiB at {peak['sec']} s, swap {peak['swap_gb']} GiB")
    print(f"- lowest MemAvailable: {min(float(r['avail_gb']) for r in rows):.2f} GiB")
    print(f"- processes killed by the OOM killer: {max(int(r['oom_kill']) for r in rows)}")
    print(f"- at the peak: {peak['cc1plus']} cc1plus, {peak['link']} linkers; {peak['top']}")


if __name__ == "__main__":
    run(*sys.argv[2:4]) if sys.argv[1] == "run" else report(sys.argv[2])
